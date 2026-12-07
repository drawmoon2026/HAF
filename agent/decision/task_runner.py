"""
任务执行器 (Task Runner)
- 按步骤顺序执行 Task YAML 定义的动作
- 处理 requires_confirmation：暂停并等待人工审核结果
- 失败时执行 Iterative Prompting：先让 AI 分析，再推人工审核
- 支持 retry / skip / abort / escalate 四种失败策略
- Phase 5: 集成疲劳休息（FatigueModel）+ 步骤结果上报（STEP_RESULT）
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, Callable, Dict, Optional

from shared.models import (
    AgentProfile,
    AgentState,
    OnFailure,
    ReviewDecision,
    Task,
    TaskStep,
    TriggerType,
)
from shared.protocol import ReviewRequestMessage

logger = logging.getLogger(__name__)

ActionFn = Callable[["TaskRunner", TaskStep], bool]


class StepFailed(Exception):
    pass


class TaskAborted(Exception):
    pass


class TaskRunner:
    """
    单任务执行器。
    使用方式:
        runner = TaskRunner(task, profile, capture, detector, driver, delay)
        runner.register_action("my_action", my_fn)
        await runner.run()
    """

    def __init__(
        self,
        task: Task,
        profile: AgentProfile,
        capture,                                    # ScreenCapture
        detector,                                   # Detector
        driver,                                     # Win32InputDriver
        delay,                                      # DelayManager
        ai_client=None,
        review_callback: Optional[Callable] = None,
        status_callback: Optional[Callable] = None,
        step_result_callback: Optional[Callable] = None,  # async fn(task_id, step_id, success, duration_ms)
        fatigue_model=None,                         # FatigueModel（可选）
    ):
        self.task = task
        self.profile = profile
        self.capture = capture
        self.detector = detector
        self.driver = driver
        self.delay = delay
        self.ai_client = ai_client
        self.review_callback = review_callback          # async fn(request) -> ReviewDecision
        self.status_callback = status_callback          # async fn(AgentState, step_id)
        self._step_result_callback = step_result_callback
        self._fatigue = fatigue_model

        self._action_registry: Dict[str, ActionFn] = {}
        self._state = AgentState.IDLE
        self._paused = asyncio.Event()
        self._paused.set()  # 初始不暂停
        self._failure_history: list[str] = []

        self._register_builtin_actions()

    # ------------------------------------------------------------------
    # 公开 API

    def register_action(self, name: str, fn: ActionFn):
        """注册游戏专属动作"""
        self._action_registry[name] = fn

    async def run(self):
        """执行完整任务"""
        logger.info(f"[{self.profile.agent_id}] Task start: {self.task.task_id}")
        self._set_state(AgentState.RUNNING)

        try:
            for step in self.task.steps:
                await self._paused.wait()

                # 步骤前检查疲劳休息
                if self._fatigue is not None and self._fatigue.should_take_break():
                    await self._take_break()

                await self._run_step_with_retry(step)

            logger.info(f"[{self.profile.agent_id}] Task completed: {self.task.task_id}")
        except TaskAborted:
            logger.warning(f"[{self.profile.agent_id}] Task aborted: {self.task.task_id}")
        finally:
            self._set_state(AgentState.IDLE)

    def pause(self):
        self._paused.clear()
        self._set_state(AgentState.PAUSED)

    def resume(self):
        self._paused.set()
        self._set_state(AgentState.RUNNING)

    # ------------------------------------------------------------------
    # 疲劳休息

    async def _take_break(self):
        duration = self._fatigue.break_duration_seconds
        logger.info(
            f"[{self.profile.agent_id}] Fatigue break: {duration:.0f}s "
            f"(fatigue={self._fatigue.fatigue_level():.2f})"
        )
        self._fatigue.start_break()
        self._set_state(AgentState.PAUSED)
        await asyncio.sleep(duration)
        self._fatigue.end_break()
        self._set_state(AgentState.RUNNING)

    # ------------------------------------------------------------------
    # 步骤执行

    async def _run_step_with_retry(self, step: TaskStep):
        self._failure_history.clear()
        step_start = time.time()
        step_ok = False
        last_error: Optional[Exception] = None

        try:
            for attempt in range(step.max_retry + 1):
                await self._paused.wait()

                if attempt > 0:
                    logger.info(f"  Retry {attempt}/{step.max_retry}: {step.name}")
                    await self.delay.async_wait("reaction")

                try:
                    # 人工确认门控
                    if step.requires_confirmation:
                        decision = await self._request_review(
                            step, TriggerType.PRE_CONFIRM
                        )
                        if decision == ReviewDecision.REJECT:
                            logger.info(f"  Step skipped by reviewer: {step.id}")
                            return
                        if decision == ReviewDecision.ESCALATE:
                            raise TaskAborted("Escalated by reviewer")

                    success = await self._execute_action(step)

                    if success:
                        logger.info(f"  [OK] {step.name}")
                        step_ok = True
                        return
                    else:
                        raise StepFailed(f"Action returned False: {step.action}")

                except TaskAborted:
                    raise
                except Exception as e:
                    last_error = e
                    self._failure_history.append(str(e))
                    logger.warning(f"  [FAIL] {step.name}: {e}")

                    if attempt == step.max_retry:
                        await self._handle_failure(step, last_error)
                        return
                    else:
                        # 迭代提示: AI 分析失败原因，给下一次重试参考
                        if self.ai_client and step.ai_assisted:
                            await self._iterative_prompt(step, e)

        finally:
            # 无论成功、跳过还是所有重试失败，都上报步骤结果
            if self._step_result_callback is not None:
                duration_ms = int((time.time() - step_start) * 1000)
                asyncio.create_task(self._step_result_callback(
                    task_id=self.task.task_id,
                    step_id=step.id,
                    success=step_ok,
                    duration_ms=duration_ms,
                ))

    async def _execute_action(self, step: TaskStep) -> bool:
        fn = self._action_registry.get(step.action)
        if fn is None:
            raise ValueError(f"Unregistered action: '{step.action}'")

        start = time.time()
        result = fn(self, step)
        # 支持同步和异步 action
        if asyncio.iscoroutine(result):
            result = await result
        elapsed_ms = int((time.time() - start) * 1000)
        logger.debug(f"  Action '{step.action}' took {elapsed_ms}ms")
        return bool(result)

    # ------------------------------------------------------------------
    # 失败策略

    async def _handle_failure(self, step: TaskStep, error: Exception):
        strategy = step.on_failure
        logger.warning(f"  Failure strategy '{strategy}' for step: {step.id}")

        if strategy == OnFailure.SKIP:
            logger.info(f"  Skipping step: {step.id}")
            return

        if strategy == OnFailure.ABORT:
            raise TaskAborted(f"Step {step.id} failed: {error}")

        if strategy == OnFailure.ESCALATE:
            decision = await self._request_review(
                step,
                TriggerType.EXCEPTION,
                error_detail=str(error),
            )
            if decision in (ReviewDecision.REJECT, ReviewDecision.ESCALATE):
                raise TaskAborted(f"Escalated after failure: {step.id}")

    # ------------------------------------------------------------------
    # 人工审核

    async def _request_review(
        self,
        step: TaskStep,
        trigger: TriggerType,
        error_detail: str = "",
    ) -> ReviewDecision:
        self._set_state(AgentState.WAITING_REVIEW)

        frame = self.capture.get_frame()
        screenshot_b64 = _frame_to_b64(frame) if frame is not None else None

        ai_suggestion = None
        if self.ai_client:
            ai_suggestion = await self.ai_client.suggest(
                frame=frame,
                step=step,
                failure_history=self._failure_history,
            )

        request_id = str(uuid.uuid4())
        logger.info(
            f"  Review requested [{trigger}] step={step.id} request_id={request_id}"
        )

        if self.review_callback:
            msg = ReviewRequestMessage(
                request_id=request_id,
                agent_id=self.profile.agent_id,
                task_id=self.task.task_id,
                step_id=step.id,
                trigger=trigger,
                screenshot_b64=screenshot_b64,
                ai_suggestion=ai_suggestion,
                failure_history=self._failure_history,
            )
            decision = await self.review_callback(msg)
        else:
            # 无主控连接时: 默认自动批准（本地调试模式）
            logger.warning("  No review_callback configured, auto-approving.")
            decision = ReviewDecision.APPROVE

        self._set_state(AgentState.RUNNING)
        return decision

    # ------------------------------------------------------------------
    # 迭代提示 (Voyager-style)

    async def _iterative_prompt(self, step: TaskStep, error: Exception):
        if not self.ai_client:
            return
        logger.info(f"  Iterative prompt for step: {step.id}")
        frame = self.capture.get_frame()
        analysis = await self.ai_client.analyze_failure(
            frame=frame,
            step=step,
            error=str(error),
            history=self._failure_history,
        )
        if analysis:
            logger.info(f"  AI analysis: {analysis}")
            self._failure_history.append(f"AI: {analysis}")

    # ------------------------------------------------------------------
    # 内置通用动作

    def _register_builtin_actions(self):
        self._action_registry["wait"] = _action_wait
        self._action_registry["click_label"] = _action_click_label
        self._action_registry["noop"] = lambda runner, step: True

    def _set_state(self, state: AgentState):
        self._state = state
        if self.status_callback:
            asyncio.create_task(self.status_callback(state, None))


# ------------------------------------------------------------------
# 内置动作实现

def _action_wait(runner: TaskRunner, step: TaskStep) -> bool:
    ms = step.params.get("ms", 1000)
    runner.delay.wait_ms(ms)
    return True


def _action_click_label(runner: TaskRunner, step: TaskStep) -> bool:
    """检测屏幕上指定 label 的元素并点击"""
    label = step.params.get("label")
    if not label:
        raise ValueError("click_label requires params.label")

    frame = runner.capture.get_frame()
    if frame is None:
        raise StepFailed("No frame captured")

    result = runner.detector.detect_label(frame, label)
    if result is None:
        raise StepFailed(f"Label not found: {label}")

    if result.confidence < step.params.get("min_confidence", 0.5):
        raise StepFailed(
            f"Confidence too low: {result.confidence:.2f} for {label}"
        )

    cx, cy = int(result.center[0]), int(result.center[1])
    runner.delay.wait("ui")
    runner.driver.click(cx, cy)
    return True


# ------------------------------------------------------------------
# 工具函数

def _frame_to_b64(frame) -> Optional[str]:
    try:
        import base64
        import cv2
        _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
        return base64.b64encode(buf).decode()
    except Exception:
        return None
