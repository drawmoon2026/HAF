"""HDMI DirectShow video capture and AirHand BLE HID hardware input backend (hdmi_hid)."""

from __future__ import annotations

from capture_center.ble_dongle import BleDongleSession
from capture_center.ble_hid_input import (
    BLE_HID_KEY_ALIASES,
    MAX_CURSOR_CORRECTION_PX,
    BleHidInputController,
    BleHidUnavailable,
    CursorOutsideBounds,
    normalize_ble_hid_key,
)
from capture_center.frame_vision import HdmiFrameVision
from capture_center.hdmi_video import HdmiRawFrame, HdmiVideoCapture, list_dshow_video_devices
from capture_center.http_server import PROVIDER_HDMI_HID, HdmiHidHttpServer, create_hdmi_hid_server

__all__ = [
    "BLE_HID_KEY_ALIASES",
    "BleDongleSession",
    "BleHidInputController",
    "BleHidUnavailable",
    "CursorOutsideBounds",
    "HdmiFrameVision",
    "HdmiHidHttpServer",
    "HdmiRawFrame",
    "HdmiVideoCapture",
    "MAX_CURSOR_CORRECTION_PX",
    "PROVIDER_HDMI_HID",
    "create_hdmi_hid_server",
    "list_dshow_video_devices",
    "normalize_ble_hid_key",
]
