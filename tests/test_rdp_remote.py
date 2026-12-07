"""
RDP 远程控制框架单元测试（不依赖真实网络连接或前台操作）
"""
from __future__ import annotations

import threading
import time
from unittest.mock import MagicMock

import numpy as np
import pytest

from agent.perception.capture import ScreenCapture
from agent.remote import (
    InputArbiter,
    RdpViewport,
    RdpWatchdog,
    ScopedInputDriver,
    ViewportCapture,
    act_and_confirm,
    act_and_wait_change,
    build_rdp_file_content,
    frame_diff_score,
)
from shared.config_loader import ConfigLoader


# ---------- 1. Viewport & SubWindowSlot ----------

def test_rdp_viewport_1to1_and_negative_monitor():
    # 模拟窗口位于左侧副屏（负 X 坐标）
    vp = RdpViewport(
        session_id="pc-01",
        remote_width=1280,
        remote_height=720,
        client_rect=(-1280, 100, 0, 820),
    )
    assert vp.to_screen(0, 0, refresh=False) == (-1280, 100)
    assert vp.to_screen(640, 360, refresh=False) == (-640, 460)
    assert vp.to_screen(1279, 719, refresh=False) == (-1, 819)
    # 越界坐标应安全钳制在窗口客户区内
    assert vp.to_screen(9999, -50, refresh=False) == (-1, 100)

    rx, ry = vp.to_logical(-640, 460, refresh=False)
    assert pytest.approx(rx, abs=1e-6) == 640.0
    assert pytest.approx(ry, abs=1e-6) == 360.0


def test_rdp_viewport_scaled_and_two_level_slot():
    # 远端 1600x900 缩放到本地 800x450（0.5x），起点 (100, 50)
    vp = RdpViewport(
        session_id="pc-02",
        remote_width=1600,
        remote_height=900,
        client_rect=(100, 50, 900, 500),
    )
    # 远端内部的一个子窗口槽位：起点 (800, 0)，尺寸 800x450
    slot = vp.sub_slot("slot-2", (800, 0, 800, 450))
    assert slot.screen_rect(refresh=False) == (500, 50, 900, 275)
    # 槽位中心 (400, 225) -> 远端 (1200, 225) -> 本地 (100 + 600, 50 + 112.5) = (700, 162/163)
    sx, sy = slot.to_screen(400, 225, refresh=False)
    assert sx == 700
    assert sy in (162, 163)


def test_rdp_viewport_dynamic_rect_provider():
    current_rect = [(10, 20, 1290, 740)]
    vp = RdpViewport(
        session_id="pc-dyn",
        remote_width=1280,
        remote_height=720,
        rect_provider=lambda: current_rect[0],
    )
    assert vp.to_screen(100, 100) == (110, 120)
    # 模拟用户拖动窗口后自动跟随
    current_rect[0] = (300, 200, 1580, 920)
    assert vp.to_screen(100, 100) == (400, 300)


# ---------- 2. RDP File Builder ----------

def test_build_rdp_file_content_has_standard_flags_and_no_password():
    text = build_rdp_file_content(host="8.149.233.20", username="Administrator", width=1280, height=720)
    assert "full address:s:8.149.233.20" in text
    assert "screen mode id:i:1" in text
    assert "desktopwidth:i:1280" in text
    assert "desktopheight:i:720" in text
    assert "smart sizing:i:0" in text
    assert "audiomode:i:2" in text
    assert "password 51" not in text.lower()


# ---------- 3. InputArbiter & ScopedInputDriver ----------

def test_input_arbiter_serializes_concurrent_workers():
    arbiter = InputArbiter(focus_settle_ms=0)
    active = 0
    max_concurrent = 0
    guard = threading.Lock()

    def worker(sid: str):
        nonlocal active, max_concurrent
        for _ in range(10):
            with arbiter.acquire(sid, hwnd=None, ensure_focus=False):
                with guard:
                    active += 1
                    max_concurrent = max(max_concurrent, active)
                time.sleep(0.005)
                with guard:
                    active -= 1

    threads = [threading.Thread(target=worker, args=(f"s-{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert max_concurrent == 1


def test_scoped_input_driver_maps_slot_coords_and_batches():
    vp = RdpViewport("pc-01", 1280, 720, client_rect=(200, 100, 1480, 820))
    slot = vp.sub_slot("slot-1", (100, 50, 640, 360))
    arbiter = InputArbiter(focus_settle_ms=0)
    mock_base = MagicMock()

    scoped = ScopedInputDriver(
        base_driver=mock_base,
        arbiter=arbiter,
        viewport=slot,
        post_action_delay_ms=0,
    )
    with scoped.batch(ensure_focus=False):
        scoped.click(10, 20)
        scoped.key_press(0x09)

    # (10, 20) in slot(100, 50) -> remote (110, 70) -> screen (200+110, 100+70) = (310, 170)
    mock_base.click.assert_called_once_with(310, 170, button="left", double=False)
    mock_base.key_press.assert_called_once_with(0x09)


# ---------- 4. ViewportCapture ----------

def test_viewport_capture_normalizes_to_logical_size():
    mock_hub = MagicMock()
    # 模拟本地客户区缩放为 640x360，远端逻辑为 1280x720
    mock_hub.grab_rect.return_value = np.full((360, 640, 3), 120, dtype=np.uint8)
    vp = RdpViewport("pc-01", 1280, 720, client_rect=(0, 0, 640, 360))

    cap = ViewportCapture(hub=mock_hub, viewport=vp, normalize_to_logical=True)
    frame = cap.get_frame()
    assert frame is not None
    assert frame.shape == (720, 1280, 3)


# ---------- 5. StateWaiter ----------

def test_state_waiter_act_and_wait_change_retries_until_changed():
    frames = [
        np.zeros((100, 100, 3), dtype=np.uint8),
        np.zeros((100, 100, 3), dtype=np.uint8),
        np.full((100, 100, 3), 50, dtype=np.uint8),
    ]
    idx = {"i": 0}

    class FakeCapture:
        def get_frame(self):
            f = frames[min(idx["i"], len(frames) - 1)]
            idx["i"] += 1
            return f

    calls = {"n": 0}
    ok = act_and_wait_change(
        action_fn=lambda: calls.__setitem__("n", calls["n"] + 1),
        capture=FakeCapture(),
        diff_threshold=10.0,
        timeout_ms=200,
        retries=1,
        poll_interval_ms=10,
    )
    assert ok is True
    assert calls["n"] == 1
    assert frame_diff_score(frames[0], frames[2]) == pytest.approx(50.0)


def test_act_and_confirm():
    seq = iter([
        np.zeros((10, 10, 3), dtype=np.uint8),
        np.full((10, 10, 3), 200, dtype=np.uint8),
    ])

    class FakeCap:
        def get_frame(self):
            return next(seq, np.full((10, 10, 3), 200, dtype=np.uint8))

    ok = act_and_confirm(
        action_fn=lambda: None,
        capture=FakeCap(),
        predicate=lambda f: float(np.mean(f)) > 100.0,
        timeout_ms=200,
        retries=0,
        poll_interval_ms=10,
    )
    assert ok is True


# ---------- 6. RdpWatchdog ----------

def test_watchdog_restores_minimized_and_alerts_on_dead():
    s_min = MagicMock()
    s_min.session_id = "pc-min"
    s_min.is_alive.return_value = True
    s_min.is_minimized.return_value = True

    s_dead = MagicMock()
    s_dead.session_id = "pc-dead"
    s_dead.is_alive.return_value = False
    s_dead.auto_reconnect = True
    s_dead.reconnect.return_value = False

    alerts = []
    wd = RdpWatchdog([s_min, s_dead], on_alert=lambda sid, msg: alerts.append((sid, msg)))
    res1 = wd.check_once()
    res2 = wd.check_once()

    assert res1 == {"pc-min": "restored", "pc-dead": "dead"}
    assert res2["pc-dead"] == "dead"
    s_min.restore_if_minimized.assert_called()
    # 同一故障不重复告警轰炸
    assert len(alerts) == 1
    assert alerts[0][0] == "pc-dead"


# ---------- 7. Capture dxcam double-crop regression ----------

def test_capture_dxcam_does_not_double_crop():
    cap = ScreenCapture(region=(100, 100, 500, 400))
    fake_cam = MagicMock()
    # dxcam.start(region=...) 已返回 400x300 区域帧
    fake_cam.get_latest_frame.return_value = np.ones((300, 400, 3), dtype=np.uint8)
    cap._cam = fake_cam
    cap._backend = "dxcam"

    frame = cap.get_frame()
    assert frame is not None
    assert frame.shape == (300, 400, 3)


# ---------- 8. ConfigLoader RDP Cluster ----------

def test_load_rdp_cluster_yaml():
    loader = ConfigLoader(profiles_dir="profiles")
    cfg = loader.load_rdp_cluster("rdp_cluster")
    assert cfg.cluster_id == "rdp-cluster-01"
    assert len(cfg.sessions) >= 1
    assert cfg.sessions[0].host == "8.149.233.20"
    assert cfg.sessions[0].password_env == "RDP_PASS_01"
