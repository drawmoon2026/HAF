"""
游戏窗口定位与采集（第1层 / Primitives）
从已验证的 tests/test_nav_step1.py 等价提炼，逻辑未改动。

- find_game_window: 按标题子串枚举可见窗口，返回 (hwnd, (x, y, w, h))
- capture_window:   按窗口 rect 用 mss 采集，返回 BGR ndarray
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
from typing import Optional, Tuple

import cv2
import numpy as np

Rect = Tuple[int, int, int, int]  # (x, y, w, h)


def find_game_window(title_substr: str = "ONLINE") -> Tuple[Optional[int], Optional[Rect]]:
    """
    枚举可见窗口，标题（大写后）包含 title_substr 的即为游戏窗口。
    返回 (hwnd, (x, y, w, h))；未找到返回 (None, None)。
    """
    result = [None, None]
    needle = title_substr.upper()

    def callback(hwnd, _):
        if ctypes.windll.user32.IsWindowVisible(hwnd):
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
                if needle in buf.value.upper():
                    rect = ctypes.wintypes.RECT()
                    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
                    result[0] = hwnd
                    result[1] = (
                        rect.left,
                        rect.top,
                        rect.right - rect.left,
                        rect.bottom - rect.top,
                    )
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(
        ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM
    )
    ctypes.windll.user32.EnumWindows(WNDENUMPROC(callback), 0)
    return result[0], result[1]


def capture_window(rect: Rect) -> np.ndarray:
    """按窗口 rect (x, y, w, h) 采集屏幕，返回 BGR ndarray。"""
    import mss

    x, y, w, h = rect
    with mss.mss() as sct:
        img = np.array(sct.grab({"left": x, "top": y, "width": w, "height": h}))
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
