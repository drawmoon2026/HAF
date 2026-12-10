"""Unit and loopback HTTP integration tests for HdmiFrameVision and HdmiHidHttpServer."""

from __future__ import annotations

from contextlib import nullcontext
import threading
from types import SimpleNamespace

import cv2
import httpx
import numpy as np

from capture_center.ble_hid_input import BleHidInputController
from capture_center.frame_vision import HdmiFrameVision
from capture_center.hdmi_video import HdmiRawFrame
from capture_center.http_server import PROVIDER_HDMI_HID, create_hdmi_hid_server


def _make_nv12_frame(seq: int, width: int = 320, height: int = 240, y_val: int = 128) -> HdmiRawFrame:
    y_plane = np.full((height, width), y_val, dtype=np.uint8)
    uv_plane = np.full((height // 2, width), 128, dtype=np.uint8)
    nv12 = np.vstack([y_plane, uv_plane]).tobytes()
    return HdmiRawFrame(sequence=seq, received_ns=seq * 16_666_666, nv12=nv12)


class _StubCapture:
    def __init__(self, width: int = 320, height: int = 240) -> None:
        self.width = width
        self.height = height
        self.current: HdmiRawFrame | None = _make_nv12_frame(1, width, height, 110)

    def get_frame(self, *, after: int = 0, timeout: float = 0, max_age: float = 1) -> HdmiRawFrame | None:
        _ = (timeout, max_age)
        if self.current is not None and self.current.sequence > after:
            return self.current
        return None


def test_hdmi_frame_vision_caches_nv12_decode_by_sequence(monkeypatch):
    cap = _StubCapture(320, 240)
    vision = HdmiFrameVision(cap, roi=(20, 30, 160, 120), enable_cursor_and_anchor=False)

    cvt_calls = 0
    real_cvt = cv2.cvtColor

    def _counting_cvt(src, code, *args, **kwargs):
        nonlocal cvt_calls
        cvt_calls += 1
        return real_cvt(src, code, *args, **kwargs)

    monkeypatch.setattr(cv2, "cvtColor", _counting_cvt)

    assert cap.current is not None
    # Multiple reads of the same sequence must decode NV12 -> BGR only once
    full_1 = vision.decode_bgr(cap.current)
    crop_1 = vision.crop_slot(cap.current, "slot-a")
    full_2 = vision.decode_bgr(cap.current)
    assert cvt_calls == 1
    assert full_1 is full_2
    assert crop_1.shape == (120, 160, 3)

    # Advancing frame sequence triggers exactly one new decode
    cap.current = _make_nv12_frame(2, 320, 240, 180)
    crop_2 = vision.crop_slot(cap.current, "slot-a")
    assert cvt_calls == 2
    assert crop_2.mean() > crop_1.mean()


def test_hdmi_hid_http_server_health_machines_frame_and_batch_loopback(monkeypatch):
    monkeypatch.setattr("capture_center.ble_hid_input.time.sleep", lambda _: None)
    cap = _StubCapture(320, 240)
    vision = HdmiFrameVision(cap, roi=(10, 20, 200, 150), enable_cursor_and_anchor=False)
    vision.window_matches_roi = lambda frame=None: True  # type: ignore[method-assign]

    sent_keys: list[str] = []
    fake_dongle = SimpleNamespace(
        hosts=lambda: [SimpleNamespace(address="b8:1e:a4:94:52:3e", connected=True)],
        status=lambda: {"sec": 2},
        key=lambda combo: sent_keys.append(combo),
        move=lambda x, y: None,
        hold=lambda x, y, ms, *, button: None,
    )
    input_ctrl = BleHidInputController(
        lambda: nullcontext(fake_dongle),
        "B8:1E:A4:94:52:3E",
        (320, 240),
        (10, 20, 200, 150),
        lambda: (50, 60),
        lambda _: (50, 60),
    )

    server = create_hdmi_hid_server(
        host="127.0.0.1",
        port=0,
        capture=cap,
        vision=vision,
        machine_id="pc-01",
        slot_id="pc01-main",
        roi=(10, 20, 200, 150),
        input_controller=input_ctrl,
    )
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        with httpx.Client(base_url=base_url, trust_env=False, timeout=3.0) as client:
            health = client.get("/api/health")
            assert health.status_code == 200
            h_data = health.json()
            assert h_data["provider"] == PROVIDER_HDMI_HID
            assert h_data["video"] is True
            assert h_data["input"] is True
            assert h_data["input_state"]["window_verified"] is True

            machines = client.get("/api/machines").json()
            assert len(machines) == 1
            assert machines[0]["provider"] == PROVIDER_HDMI_HID
            assert machines[0]["gateway_state"] == "connected"

            frame_resp = client.get("/api/machines/pc-01/frame", params={"slot_id": "pc01-main", "format": "png"})
            assert frame_resp.status_code == 200
            decoded = cv2.imdecode(np.frombuffer(frame_resp.content, np.uint8), cv2.IMREAD_COLOR)
            assert decoded is not None and decoded.shape == (150, 200, 3)

            batch_resp = client.post(
                "/api/machines/pc-01/batch",
                json={"slot_id": "pc01-main", "actions": [{"type": "hotkey", "keys": ["Alt", "E"]}]},
            )
            assert batch_resp.status_code == 200
            assert batch_resp.json()["ok"] is True
            assert sent_keys == ["alt+e"]
    finally:
        server.shutdown()
        server.server_close()
        th.join(timeout=2)


def test_vision_hot_reconfigure_slot_and_crop_rect():
    cap = _StubCapture(320, 240)
    vision = HdmiFrameVision(cap, roi=None, enable_cursor_and_anchor=False)
    assert cap.current is not None
    # Before ROI calibration: slot crop returns full frame
    assert vision.crop_slot(cap.current, "pc04-main").shape == (240, 320, 3)

    # Hot-reconfigure ROI without restarting capture
    vision.configure_slot(roi=(40, 50, 120, 90))
    assert vision.crop_slot(cap.current, "pc04-main").shape == (90, 120, 3)
    # Arbitrary clamped rectangle crop
    assert vision.crop_rect(cap.current, (280, 200, 100, 100)).shape == (40, 40, 3)
