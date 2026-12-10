"""Compatibility aliases for capture_center.hdmi_video."""

from __future__ import annotations

from capture_center.hdmi_video import (
    HdmiRawFrame,
    HdmiRawFrame as Frame,
    HdmiVideoCapture,
    HdmiVideoCapture as Capture,
    list_dshow_video_devices,
    list_dshow_video_devices as list_devices,
)

__all__ = [
    "Capture",
    "Frame",
    "HdmiRawFrame",
    "HdmiVideoCapture",
    "list_devices",
    "list_dshow_video_devices",
]
