"""Compatibility aliases for capture_center.ble_hid_input."""

from __future__ import annotations

import time as time  # preserved module attribute for monkeypatch in existing tests

from capture_center import ble_hid_input as _ble_hid_input
from capture_center.ble_hid_input import (
    BLE_HID_KEY_ALIASES,
    MAX_CURSOR_CORRECTION_PX,
    BleHidInputController,
    BleHidUnavailable,
    BleHidUnavailable as InputUnavailable,
    CursorOutsideBounds,
    CursorOutsideBounds as CursorNotInside,
    normalize_ble_hid_key,
)


class HidInput(BleHidInputController):
    """Compatibility subclass forwarding capture_center.input.time monkeypatches."""

    def execute(self, batch):
        orig_sleep = _ble_hid_input.time.sleep
        if time.sleep is not orig_sleep:
            _ble_hid_input.time.sleep = time.sleep
            try:
                return super().execute(batch)
            finally:
                _ble_hid_input.time.sleep = orig_sleep
        return super().execute(batch)


__all__ = [
    "BLE_HID_KEY_ALIASES",
    "BleHidInputController",
    "BleHidUnavailable",
    "CursorNotInside",
    "CursorOutsideBounds",
    "HidInput",
    "InputUnavailable",
    "MAX_CURSOR_CORRECTION_PX",
    "normalize_ble_hid_key",
]
