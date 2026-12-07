"""
HAF RDP 集中宿主机入口（单台控制机管理 1~N 台远程电脑与子窗口槽位）

用法:
  # 设置远端密码环境变量（如果已经手动连上 mstsc，attach_existing=true 时可省略）
  set RDP_PASS_01=你的密码
  python -m agent.rdp_host --cluster rdp_cluster
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import logging
import os
import sys
from pathlib import Path
from typing import List, Tuple

sys.path.insert(0, str(Path(__file__).parent.parent))

from agent.ai_client import AIClient
from agent.decision.task_runner import TaskRunner
from agent.execution.input_driver import Win32InputDriver
from agent.logic.bezier import BezierPath
from agent.logic.delay import DelayManager
from agent.logic.error_model import ErrorModel
from agent.logic.fatigue import FatigueModel
from agent.master_client import MasterClient
from agent.perception.detector import Detector
from agent.remote import (
    FrameHub,
    InputArbiter,
    RdpSession,
    RdpWatchdog,
    ScopedInputDriver,
    ViewportCapture,
)
from shared.config_loader import ConfigLoader
from shared.models import AgentState, RdpClusterConfig

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("agent.rdp_host")


def _enable_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per-Monitor DPI Aware
    except Exception:
        pass


async def run_cluster(
    cluster_name: str = "rdp_cluster",
    profiles_dir: str = "profiles",
    master_url: str = "",
):
    _enable_dpi_awareness()
    loader = ConfigLoader(profiles_dir=profiles_dir)
    cfg: RdpClusterConfig = loader.load_rdp_cluster(cluster_name)
    logger.info(
        f"Loading RDP cluster '{cfg.cluster_id}' with {len(cfg.sessions)} session(s)"
    )

    arbiter = InputArbiter(focus_settle_ms=cfg.focus_settle_ms)
    frame_hub = FrameHub(fps=cfg.capture_fps)
    sessions: List[RdpSession] = []
    runners: List[Tuple[str, TaskRunner]] = []
    master_clients: List[MasterClient] = []

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    ai_client = AIClient(api_key=api_key) if api_key else None

    # 1. 启动或挂接所有 RDP 会话
    for s_spec in cfg.sessions:
        sess = RdpSession(
            session_id=s_spec.session_id,
            host=s_spec.host,
            username=s_spec.username,
            password_env=s_spec.password_env,
            remote_width=s_spec.remote_width,
            remote_height=s_spec.remote_height,
            local_x=s_spec.local_layout.x if s_spec.local_layout else None,
            local_y=s_spec.local_layout.y if s_spec.local_layout else None,
            window_title_hint=s_spec.window_title_hint,
            rdp_dir=cfg.rdp_dir,
            auto_reconnect=s_spec.auto_reconnect,
            max_reconnect_attempts=s_spec.max_reconnect_attempts,
        )
        ok = sess.launch(attach_first=s_spec.attach_existing)
        if not ok:
            logger.error(f"Failed to prepare RDP session '{s_spec.session_id}', skipping")
            continue
        sessions.append(sess)

        # 2. 为该远程会话下的每个槽位组装独立感知与执行器
        for slot_spec in s_spec.slots:
            profile = loader.load_agent_profile(slot_spec.agent_id)
            task = loader.load_task(slot_spec.task_id)

            if slot_spec.roi and len(slot_spec.roi) == 4:
                roi = tuple(slot_spec.roi)
                viewport = sess.viewport.sub_slot(slot_spec.slot_id, roi)  # type: ignore[arg-type]
            else:
                viewport = sess.viewport

            capture = ViewportCapture(hub=frame_hub, viewport=viewport)

            detector = None
            if slot_spec.model_path and Path(slot_spec.model_path).exists():
                detector = Detector(model_path=slot_spec.model_path, confidence_threshold=0.50)
                detector.load()

            behavior = profile.behavior
            bezier = BezierPath(jitter_intensity=behavior.mouse_jitter)
            fatigue = FatigueModel.from_profile(profile.schedule)
            error_model = ErrorModel(error_rate=behavior.error_rate)
            delay = DelayManager(
                poisson_lambda_scale=behavior.reaction_speed * 2,
                fatigue_model=fatigue,
            )
            base_driver = Win32InputDriver(
                bezier=bezier,
                delay=delay,
                error_model=error_model,
            )
            scoped_driver = ScopedInputDriver(
                base_driver=base_driver,
                arbiter=arbiter,
                viewport=viewport,
                post_action_delay_ms=cfg.default_rtt_margin_ms,
            )

            mc: MasterClient | None = None
            runner_holder: list = [None]
            if master_url:
                mc = MasterClient(
                    agent_id=profile.agent_id,
                    master_url=master_url,
                    on_control=lambda cmd, rh=runner_holder: _handle_control(rh, cmd),
                )
                asyncio.create_task(mc.connect_and_run())
                master_clients.append(mc)

            async def _status_cb(state: AgentState, step_id, _mc=mc, _tid=task.task_id, _sid=slot_spec.slot_id):
                logger.info(f"[{_sid}] State -> {state} (step={step_id})")
                if _mc:
                    _mc.update_state(state, task_id=_tid, step_id=step_id)

            async def _step_cb(task_id: str, step_id: str, success: bool, duration_ms: int, _mc=mc):
                if _mc:
                    await _mc.send_step_result(task_id, step_id, success, duration_ms)

            runner = TaskRunner(
                task=task,
                profile=profile,
                capture=capture,
                detector=detector,
                driver=scoped_driver,
                delay=delay,
                ai_client=ai_client,
                review_callback=mc.review_callback if mc else None,
                status_callback=_status_cb,
                step_result_callback=_step_cb if mc else None,
                fatigue_model=fatigue,
            )
            runner_holder[0] = runner
            runners.append((slot_spec.slot_id, runner))

    if not sessions or not runners:
        logger.warning("No active RDP sessions or task slots ready, exiting.")
        return

    # 3. 启动共享采集中心与健康巡检
    frame_hub.start()
    watchdog = RdpWatchdog(
        sessions=sessions,
        interval_sec=cfg.watchdog_interval_sec,
        on_alert=lambda sid, reason: logger.error(f"[ALERT][{sid}] {reason}"),
    )
    watchdog_task = asyncio.create_task(watchdog.run())

    try:
        logger.info(f"Running {len(runners)} worker(s) across {len(sessions)} RDP session(s)...")
        await asyncio.gather(*(r.run() for _, r in runners))
    finally:
        watchdog.stop()
        watchdog_task.cancel()
        frame_hub.stop()
        for mc in master_clients:
            mc.update_state(AgentState.OFFLINE)
        logger.info("RDP host stopped.")


def _handle_control(runner_holder: list, command: str):
    runner = runner_holder[0]
    if runner is None:
        return
    if command == "PAUSE":
        runner.pause()
    elif command == "RESUME":
        runner.resume()
    elif command in ("ABORT", "RESTART"):
        runner.pause()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="HAF RDP Cluster Host")
    parser.add_argument("--cluster", default="rdp_cluster", help="profiles/remote/<name>.yaml")
    parser.add_argument("--profiles", default="profiles", help="Profiles directory")
    parser.add_argument("--master", default="", help="Optional Master WebSocket URL")
    args = parser.parse_args()

    asyncio.run(
        run_cluster(
            cluster_name=args.cluster,
            profiles_dir=args.profiles,
            master_url=args.master,
        )
    )
