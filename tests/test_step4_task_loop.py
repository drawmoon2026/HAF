"""
Step 4 验证: 任务执行完整闭环
截图 → 检测 → TaskRunner → 贝塞尔移动 → 点击

本地审核模式: requires_confirmation 时在控制台输入 y/n，
不需要主控服务器和 Dashboard。

运行方式: python tests/test_step4_task_loop.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import asyncio
import logging

from shared.config_loader import ConfigLoader
from shared.models import AgentProfile, AgentBehavior, AgentSchedule, ReviewDecision
from shared.protocol import ReviewRequestMessage
from agent.perception.capture import ScreenCapture
from agent.perception.detector import Detector
from agent.logic.bezier import BezierPath
from agent.logic.delay import DelayManager
from agent.execution.input_driver import Win32InputDriver
from agent.decision.task_runner import TaskRunner

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("test_step4")

OUT_DIR = Path("tests/output")
OUT_DIR.mkdir(exist_ok=True)


# ------------------------------------------------------------------
# 本地控制台审核回调（替代 Dashboard）

async def console_review(msg: ReviewRequestMessage) -> ReviewDecision:
    """
    在控制台显示审核请求，等待用户键入决定。
    Dashboard 接入后这里换成 WebSocket 等待即可。
    """
    print("\n" + "─" * 50)
    print(f"[人工审核请求]")
    print(f"  Agent   : {msg.agent_id}")
    print(f"  任务步骤 : {msg.step_id}")
    print(f"  触发类型 : {msg.trigger}")
    if msg.ai_suggestion:
        print(f"  AI建议   : {msg.ai_suggestion.action}  置信度={msg.ai_suggestion.confidence:.2f}")
        print(f"  AI理由   : {msg.ai_suggestion.reasoning}")
    if msg.failure_history:
        print(f"  失败历史 : {msg.failure_history}")
    print()
    print("  [y] 批准  [n] 拒绝  [s] 跳过  [a] 终止任务")

    loop = asyncio.get_event_loop()
    answer = await loop.run_in_executor(None, input, "  请输入: ")
    answer = answer.strip().lower()

    decision_map = {
        "y": ReviewDecision.APPROVE,
        "n": ReviewDecision.REJECT,
        "s": ReviewDecision.REJECT,
        "a": ReviewDecision.ESCALATE,
    }
    decision = decision_map.get(answer, ReviewDecision.APPROVE)
    print(f"  决定: {decision}")
    print("─" * 50)
    return decision


# ------------------------------------------------------------------
# 自定义游戏动作（注册示例）

def action_verify_login(runner: TaskRunner, step) -> bool:
    """示例: 检测登录状态"""
    frame = runner.capture.get_frame()
    if frame is None:
        return False
    # 实际项目: detect("login_button") or detect("main_menu")
    # 这里用截图成功作为通过条件
    logger.info("    verify_login: 截图正常，视为已登录")
    runner.delay.wait("reaction")
    return True


def action_demo_click(runner: TaskRunner, step) -> bool:
    """示例: 截图，检测，移动并点击"""
    import cv2

    frame = runner.capture.get_frame()
    if frame is None:
        return False

    label = step.params.get("label", "")
    if label and runner.detector:
        result = runner.detector.detect_label(frame, label)
        if result is None:
            logger.warning(f"    未检测到: {label}")
            return False
        cx, cy = int(result.center[0]), int(result.center[1])
        logger.info(f"    检测到 [{label}] at ({cx},{cy}) conf={result.confidence:.2f}")
        runner.delay.wait("ui")
        runner.driver.click(cx, cy)
    else:
        # 无 label 时点击屏幕中心（用于演示）
        import ctypes
        sw = ctypes.windll.user32.GetSystemMetrics(0)
        sh = ctypes.windll.user32.GetSystemMetrics(1)
        cx, cy = sw // 2, sh // 2
        logger.info(f"    无检测目标，点击屏幕中心 ({cx},{cy})")
        runner.delay.wait("ui")
        runner.driver.click(cx, cy)

    # 保存本次操作的截图
    out = OUT_DIR / f"action_{step.id}.jpg"
    cv2.imwrite(str(out), frame)
    return True


# ------------------------------------------------------------------

def build_components():
    # Agent 配置（直接构建，不依赖 YAML）
    profile = AgentProfile(
        agent_id="agent-test",
        display_name="Test Agent",
        behavior=AgentBehavior(reaction_speed=0.8, mouse_jitter=1.0),
        schedule=AgentSchedule(),
    )

    # 感知层
    capture = ScreenCapture(fps=30)
    capture.start()

    detector = None
    model_path = Path("models/best.pt")
    fallback = "yolov8n.pt"
    try:
        use_path = str(model_path) if model_path.exists() else fallback
        detector = Detector(model_path=use_path, confidence_threshold=0.45)
        detector.load()
        logger.info(f"Detector loaded: {use_path}")
    except Exception as e:
        logger.warning(f"Detector not loaded: {e}，将跳过检测步骤")

    # 逻辑层
    b = profile.behavior
    bezier = BezierPath(jitter_intensity=b.mouse_jitter)
    delay  = DelayManager(poisson_lambda_scale=b.reaction_speed * 2)

    # 执行层
    driver = Win32InputDriver(bezier=bezier, delay=delay)

    return profile, capture, detector, driver, delay


# ------------------------------------------------------------------
# 测试一：使用内置 demo_task.yaml

async def test_with_yaml():
    print("\n[1/2] 使用 demo_task.yaml 执行任务...")

    loader = ConfigLoader(profiles_dir="profiles")
    task = loader.load_task("demo_task")
    logger.info(f"Task loaded: {task.name} ({len(task.steps)} steps)")

    profile, capture, detector, driver, delay = build_components()

    runner = TaskRunner(
        task=task,
        profile=profile,
        capture=capture,
        detector=detector,
        driver=driver,
        delay=delay,
        review_callback=console_review,
    )
    runner.register_action("verify_login", action_verify_login)
    runner.register_action("demo_click",   action_demo_click)

    await runner.run()
    capture.stop()
    print("  [PASS] demo_task 执行完成")


# ------------------------------------------------------------------
# 测试二：动态构建最小任务（不依赖 YAML）

async def test_minimal_loop():
    print("\n[2/2] 最小闭环测试（无 YAML）...")
    from shared.models import Task, TaskStep, OnFailure

    task = Task(
        task_id="minimal",
        name="最小闭环",
        description="验证截图→点击链路",
        steps=[
            TaskStep(
                id="s01",
                name="截图并点击屏幕中心",
                action="demo_click",
                params={},
                requires_confirmation=False,
                on_failure=OnFailure.SKIP,
                max_retry=1,
            ),
            TaskStep(
                id="s02",
                name="需要人工确认的检查点",
                action="noop",
                requires_confirmation=True,
                confirmation_reason="验证上一步点击是否正确",
                on_failure=OnFailure.SKIP,
            ),
        ],
    )

    profile, capture, detector, driver, delay = build_components()
    runner = TaskRunner(
        task=task,
        profile=profile,
        capture=capture,
        detector=detector,
        driver=driver,
        delay=delay,
        review_callback=console_review,
    )
    runner.register_action("demo_click", action_demo_click)

    await runner.run()
    capture.stop()
    print("  [PASS] 最小闭环完成")


# ------------------------------------------------------------------

async def main():
    print("=" * 50)
    print("HAF Phase 1 - Step 4: 任务执行完整闭环")
    print("=" * 50)
    print("requires_confirmation 步骤会暂停等待你在控制台输入 y/n")
    print()
    choice = input("选择测试: [1] demo_task.yaml  [2] 最小闭环  [a] 全部  > ").strip()

    try:
        if choice in ("1", "a"):
            await test_with_yaml()
        if choice in ("2", "a"):
            await test_minimal_loop()
        print("\nStep 4 通过，Phase 1 闭环验证完成。")
        print("下一步: Phase 2 主控服务器 + 多机 WebSocket 通信")
    except KeyboardInterrupt:
        print("\n用户中止")
    except Exception as e:
        print(f"\n[FAIL] {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    asyncio.run(main())
