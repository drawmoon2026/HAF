"""
RDP 远程控制 Phase R1 冒烟验证脚本

典型用法:
  1) 挂接你已经手动连上的 mstsc 窗口（无破坏性，不影响远端正在进行的下载）:
     python tools/rdp_smoke_test.py --host 8.149.233.20 --attach-only

  2) 自动拉起新 mstsc 窗口并固定 1280x720 排版（通过环境变量传密码）:
     set RDP_PASS_01=你的密码
     python tools/rdp_smoke_test.py --host 8.149.233.20 --password-env RDP_PASS_01

  3) 测试移动光标到远端中心（只移动不点击，安全）:
     python tools/rdp_smoke_test.py --host 8.149.233.20 --attach-only --test-move

  4) 测试在远端指定逻辑坐标点击并验证画面是否响应变化:
     python tools/rdp_smoke_test.py --host 8.149.233.20 --attach-only --test-click 640 360
"""
from __future__ import annotations

import argparse
import ctypes
import logging
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))

from agent.execution.input_driver import Win32InputDriver
from agent.logic.bezier import BezierPath
from agent.logic.delay import DelayManager
from agent.remote import (
    FrameHub,
    InputArbiter,
    RdpSession,
    ScopedInputDriver,
    ViewportCapture,
    act_and_wait_change,
    find_rdp_windows,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("rdp_smoke_test")


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="HAF RDP Phase R1 Smoke Test")
    parser.add_argument("--host", default="8.149.233.20", help="Remote host IP or IP:port")
    parser.add_argument("--user", default="Administrator", help="RDP username")
    parser.add_argument("--password-env", default="RDP_PASS_01", help="Env var name holding password")
    parser.add_argument("--width", type=int, default=1280, help="Remote logical width")
    parser.add_argument("--height", type=int, default=720, help="Remote logical height")
    parser.add_argument("--layout-x", type=int, default=None, help="Optional window X")
    parser.add_argument("--layout-y", type=int, default=None, help="Optional window Y")
    parser.add_argument("--attach-only", action="store_true", help="Only attach to existing mstsc window")
    parser.add_argument("--out", default="runs/rdp_smoke_capture.png", help="Output screenshot path")
    parser.add_argument("--test-move", action="store_true", help="Move cursor to remote center (no click)")
    parser.add_argument("--test-click", nargs=2, type=int, metavar=("X", "Y"), help="Click logical (X, Y)")
    parser.add_argument("--test-key", type=lambda v: int(v, 0), default=None, help="Press VK code (e.g. 0x09 for Tab)")
    args = parser.parse_args()

    # 1. 列出当前已打开的 mstsc 窗口
    existing = find_rdp_windows(include_minimized=True)
    logger.info(f"Detected {len(existing)} mstsc window(s):")
    for w in existing:
        logger.info(
            f"  hwnd={w.hwnd} pid={w.pid} visible={w.visible} min={w.minimized} "
            f"rect={w.client_rect} title='{w.title}'"
        )

    session = RdpSession(
        session_id="smoke-pc-01",
        host=args.host,
        username=args.user,
        password_env=args.password_env,
        remote_width=args.width,
        remote_height=args.height,
        local_x=args.layout_x,
        local_y=args.layout_y,
    )

    if args.attach_only:
        ok = session.attach_existing()
        if not ok:
            logger.error(
                f"未找到标题包含 '{args.host}' 的 mstsc 窗口。"
                f"请确认远程桌面窗口已打开且未被其他程序替代。"
            )
            sys.exit(1)
    else:
        ok = session.launch(attach_first=True)
        if not ok:
            logger.error("启动/绑定 RDP 会话失败。")
            sys.exit(1)

    rect = session.viewport.screen_rect(refresh=True)
    if rect is None:
        logger.error("无法读取 RDP 客户区坐标（窗口可能被最小化）。")
        sys.exit(1)
    cw, ch = rect[2] - rect[0], rect[3] - rect[1]
    logger.info(
        f"Viewport ready: client_rect={rect} ({cw}x{ch}) | "
        f"logical={session.viewport.logical_size}"
    )

    # 2. 抓帧测试（验证非黑屏与采集延迟）
    hub = FrameHub(fps=20)
    hub.start()
    try:
        cap = ViewportCapture(hub=hub, viewport=session.viewport, normalize_to_logical=True)
        t0 = time.monotonic()
        frame = cap.get_frame()
        dt_ms = (time.monotonic() - t0) * 1000.0
        if frame is None:
            logger.error("抓帧返回 None！")
            sys.exit(1)

        mean_val = float(np.mean(frame))
        std_val = float(np.std(frame))
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out_path), frame)
        logger.info(
            f"Capture OK: shape={frame.shape} mean={mean_val:.1f} std={std_val:.1f} "
            f"latency={dt_ms:.1f}ms -> saved {out_path}"
        )
        if mean_val < 1.0 and std_val < 1.0:
            logger.warning("警告：画面接近纯黑，请确认 mstsc 未最小化且远端已解锁桌面。")

        # 3. 可选输入测试（显式传参才执行，避免误触远端下载）
        if args.test_move or args.test_click or args.test_key is not None:
            arbiter = InputArbiter(focus_settle_ms=100)
            base_driver = Win32InputDriver(
                bezier=BezierPath(jitter_intensity=0.8),
                delay=DelayManager(poisson_lambda_scale=1.0),
            )
            scoped = ScopedInputDriver(
                base_driver=base_driver,
                arbiter=arbiter,
                viewport=session.viewport,
                post_action_delay_ms=80,
            )

            if args.test_move:
                cx, cy = args.width // 2, args.height // 2
                sx, sy = session.viewport.to_screen(cx, cy)
                logger.info(f"Testing smooth move -> logical=({cx},{cy}) screen=({sx},{sy})")
                scoped.move_to(cx, cy, smooth=True)
                logger.info("Move test OK.")

            if args.test_click:
                tx, ty = args.test_click
                sx, sy = session.viewport.to_screen(tx, ty)
                logger.info(f"Testing click -> logical=({tx},{ty}) screen=({sx},{sy})")
                changed = act_and_wait_change(
                    action_fn=lambda: scoped.click(tx, ty),
                    capture=cap,
                    diff_threshold=1.5,
                    timeout_ms=1500,
                    retries=0,
                )
                logger.info(f"Click test done (screen_changed={changed}).")

            if args.test_key is not None:
                logger.info(f"Testing key_press -> vk=0x{args.test_key:02X}")
                scoped.key_press(args.test_key)
                logger.info("Key test OK.")
    finally:
        hub.stop()


if __name__ == "__main__":
    main()
