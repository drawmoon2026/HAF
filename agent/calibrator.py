"""
启动自我校准
自动检测游戏窗口位置、分辨率、DPI缩放，输出采集 Region
"""
from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

Region = Tuple[int, int, int, int]  # (left, top, right, bottom)


def calibrate(window_title: str) -> Optional[Region]:
    """
    查找指定标题的窗口，返回其客户区绝对坐标 Region。
    未找到时返回 None（调用方应 fallback 到全屏）。
    """
    hwnd = _find_window(window_title)
    if hwnd is None:
        logger.warning(f"Window not found: '{window_title}', using full screen")
        return None

    region = _get_client_region(hwnd)
    logger.info(f"Calibrated window '{window_title}': {region}")
    return region


def get_screen_size() -> Tuple[int, int]:
    """返回主屏幕分辨率 (width, height)，考虑 DPI 缩放"""
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    w = ctypes.windll.user32.GetSystemMetrics(0)
    h = ctypes.windll.user32.GetSystemMetrics(1)
    return w, h


# ------------------------------------------------------------------

def _find_window(title: str):
    result = ctypes.windll.user32.FindWindowW(None, title)
    return result if result else None


def _get_client_region(hwnd) -> Region:
    # 获取客户区相对坐标
    rect = wintypes.RECT()
    ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(rect))

    # 转换为屏幕绝对坐标
    pt = wintypes.POINT(0, 0)
    ctypes.windll.user32.ClientToScreen(hwnd, ctypes.byref(pt))

    left = pt.x
    top = pt.y
    right = left + rect.right
    bottom = top + rect.bottom
    return (left, top, right, bottom)
