"""
Agent 启动入口

用法:
  # 本地调试（无主控、无 AI）
  python -m agent.main --agent agent-01 --task demo_task --window "游戏窗口标题"

  # 连接主控 + Claude AI
  set ANTHROPIC_API_KEY=sk-ant-...
  python -m agent.main --agent agent-01 --task demo_task --master ws://192.168.1.100:8765
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

# 确保项目根目录在 sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

from agent.ai_client import AIClient
from agent.calibrator import calibrate, get_screen_size
from agent.decision.task_runner import TaskRunner
from agent.execution.input_driver import Win32InputDriver
from agent.logic.bezier import BezierPath
from agent.logic.delay import DelayManager
from agent.logic.error_model import ErrorModel
from agent.logic.fatigue import FatigueModel
from agent.master_client import MasterClient
from agent.perception.capture import ScreenCapture
from agent.perception.detector import Detector
from shared.config_loader import ConfigLoader
from shared.models import AgentState

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("agent.main")


def _check_admin():
    """检查管理员权限（游戏可能以管理员运行，SendInput 需要同等权限）"""
    try:
        import ctypes
        if not ctypes.windll.shell32.IsUserAnAdmin():
            logger.warning(
                "当前进程非管理员权限！如果游戏以管理员运行，"
                "SendInput 将无法发送到游戏窗口。"
                "请右键→以管理员身份运行。"
            )
            return False
    except Exception:
        pass
    return True


async def main(
    agent_id: str,
    task_id: str,
    window_title: str,
    model_path: str,
    master_url: str = "",
):
    _check_admin()

    loader = ConfigLoader(profiles_dir="profiles")
    profile = loader.load_agent_profile(agent_id)
    task = loader.load_task(task_id)

    logger.info(f"Agent: {profile.display_name} | Task: {task.name}")

    # 1. 校准窗口
    region = calibrate(window_title) if window_title else None
    screen_w, screen_h = get_screen_size()
    logger.info(f"Screen: {screen_w}x{screen_h} | Region: {region}")

    # 2. 初始化感知层
    capture = ScreenCapture(region=region, fps=30)
    capture.start()

    detector = Detector(model_path=model_path, confidence_threshold=0.50)
    if Path(model_path).exists():
        detector.load()
    else:
        logger.warning(f"Model not found: {model_path}, detection will be skipped")
        detector = None

    # 3. 初始化逻辑层
    behavior = profile.behavior
    bezier = BezierPath(jitter_intensity=behavior.mouse_jitter)
    fatigue = FatigueModel.from_profile(profile.schedule)
    error_model = ErrorModel(error_rate=behavior.error_rate)
    delay = DelayManager(
        poisson_lambda_scale=behavior.reaction_speed * 2,
        fatigue_model=fatigue,
    )

    # 4. 初始化执行层
    driver = Win32InputDriver(bezier=bezier, delay=delay, error_model=error_model)

    # 5. 主控客户端（可选）
    # runner_holder 用于让 on_control 回调在 runner 创建后访问到它
    runner_holder: list = [None]
    master_client: MasterClient | None = None

    if master_url:
        master_client = MasterClient(
            agent_id=agent_id,
            master_url=master_url,
            on_control=lambda cmd: _handle_control(runner_holder, cmd),
        )
        asyncio.create_task(master_client.connect_and_run())
        logger.info(f"Master client connecting → {master_url}")
    else:
        logger.info("Standalone mode (no master connection)")

    # 6. AI 客户端（有 ANTHROPIC_API_KEY 时自动启用）
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    ai_client: AIClient | None = None
    if api_key:
        ai_client = AIClient(api_key=api_key)
        logger.info("Claude AI client enabled")
    else:
        logger.info("No ANTHROPIC_API_KEY, AI features disabled")

    # 7. 状态回调：打日志 + 同步上报主控
    async def status_callback(state: AgentState, step_id):
        logger.info(f"State → {state} (step={step_id})")
        if master_client:
            master_client.update_state(state, task_id=task.task_id, step_id=step_id)

    # 步骤结果回调：上报主控（供 RecoveryManager 连续失败检测使用）
    async def step_result_callback(task_id: str, step_id: str, success: bool, duration_ms: int):
        if master_client:
            await master_client.send_step_result(task_id, step_id, success, duration_ms)

    # 8. 构建 TaskRunner
    runner = TaskRunner(
        task=task,
        profile=profile,
        capture=capture,
        detector=detector,
        driver=driver,
        delay=delay,
        ai_client=ai_client,
        review_callback=master_client.review_callback if master_client else None,
        status_callback=status_callback,
        step_result_callback=step_result_callback if master_client else None,
        fatigue_model=fatigue,
    )
    runner_holder[0] = runner

    # 9. 执行任务
    try:
        await runner.run()
    finally:
        capture.stop()
        # 下线前通知主控
        if master_client:
            master_client.update_state(AgentState.OFFLINE)
            await asyncio.sleep(0.2)  # 给状态消息一点发送时间
        logger.info("Agent stopped.")


def _handle_control(runner_holder: list, command: str):
    """处理主控下发的 CONTROL 指令（同步回调）"""
    runner: TaskRunner | None = runner_holder[0]
    if runner is None:
        logger.warning(f"Control command ignored (runner not ready): {command}")
        return

    if command == "PAUSE":
        runner.pause()
        logger.info("Runner paused by master")
    elif command == "RESUME":
        runner.resume()
        logger.info("Runner resumed by master")
    elif command in ("ABORT", "RESTART"):
        runner.pause()
        logger.warning(f"Runner halted by master ({command}), manual restart required")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="HAF Agent")
    parser.add_argument("--agent",  default="agent-01",        help="Agent ID (profiles/agents/*.yaml)")
    parser.add_argument("--task",   default="demo_task",        help="Task ID (profiles/tasks/*.yaml)")
    parser.add_argument("--window", default="",                 help="Game window title for calibration")
    parser.add_argument("--model",  default="models/best.pt",   help="YOLO model path")
    parser.add_argument("--master", default="",                 help="Master WebSocket URL, e.g. ws://192.168.1.100:8765")
    args = parser.parse_args()

    asyncio.run(main(
        agent_id=args.agent,
        task_id=args.task,
        window_title=args.window,
        model_path=args.model,
        master_url=args.master,
    ))
