"""
视口与两级坐标映射模型
- RdpViewport:   远端逻辑分辨率 (remote_w x remote_h) <-> 本地 mstsc 客户区绝对坐标
- SubWindowSlot: 单台远端机内子窗口 ROI (x, y, w, h) <-> 本地屏幕绝对坐标
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Callable, Optional, Tuple

Rect = Tuple[int, int, int, int]       # (left, top, right, bottom)
ROI = Tuple[int, int, int, int]        # (x, y, width, height)


def get_window_client_rect(hwnd: int) -> Optional[Rect]:
    """获取窗口客户区的屏幕绝对坐标 (left, top, right, bottom)。"""
    u32 = ctypes.windll.user32
    if not hwnd or not u32.IsWindow(hwnd):
        return None
    if u32.IsIconic(hwnd):
        return None

    rect = wintypes.RECT()
    if not u32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    if rect.right <= 0 or rect.bottom <= 0:
        return None

    pt = wintypes.POINT(0, 0)
    if not u32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None

    return (pt.x, pt.y, pt.x + rect.right, pt.y + rect.bottom)


class RdpViewport:
    """
    一级视口：映射单台远程电脑的逻辑分辨率到控制机屏幕上的 mstsc 客户区。
    """

    def __init__(
        self,
        session_id: str,
        remote_width: int,
        remote_height: int,
        hwnd: Optional[int] = None,
        client_rect: Optional[Rect] = None,
        rect_provider: Optional[Callable[[], Optional[Rect]]] = None,
    ):
        self.session_id = session_id
        self.remote_width = max(1, int(remote_width))
        self.remote_height = max(1, int(remote_height))
        self.hwnd = hwnd
        self._client_rect = client_rect
        self._rect_provider = rect_provider

    @property
    def logical_size(self) -> Tuple[int, int]:
        return (self.remote_width, self.remote_height)

    @property
    def client_rect(self) -> Optional[Rect]:
        return self._client_rect

    def set_hwnd(self, hwnd: Optional[int]):
        self.hwnd = hwnd
        if hwnd:
            self.refresh()

    def set_client_rect(self, rect: Rect):
        self._client_rect = rect

    def refresh(self) -> Optional[Rect]:
        """动态刷新客户区绝对坐标（应对窗口移动或大小微调）。"""
        if self._rect_provider is not None:
            rect = self._rect_provider()
            if rect is not None:
                self._client_rect = rect
            return self._client_rect

        if self.hwnd:
            rect = get_window_client_rect(self.hwnd)
            if rect is not None:
                self._client_rect = rect
        return self._client_rect

    def screen_rect(self, refresh: bool = True) -> Optional[Rect]:
        if refresh:
            self.refresh()
        return self._client_rect

    def to_screen(self, rx: float, ry: float, refresh: bool = True) -> Tuple[int, int]:
        """将远端逻辑坐标 (rx, ry) 映射为本地屏幕绝对坐标 (sx, sy)。"""
        rect = self.screen_rect(refresh=refresh)
        if rect is None:
            raise RuntimeError(
                f"[{self.session_id}] Viewport client_rect unavailable (hwnd={self.hwnd})"
            )
        left, top, right, bottom = rect
        cw = max(1, right - left)
        ch = max(1, bottom - top)

        # 钳制到远端逻辑边界内，防止越界点到窗口外
        clamped_rx = max(0.0, min(float(self.remote_width - 1), float(rx)))
        clamped_ry = max(0.0, min(float(self.remote_height - 1), float(ry)))

        sx = left + int(round(clamped_rx * cw / self.remote_width))
        sy = top + int(round(clamped_ry * ch / self.remote_height))

        sx = max(left, min(right - 1, sx))
        sy = max(top, min(bottom - 1, sy))
        return (sx, sy)

    def to_logical(self, sx: float, sy: float, refresh: bool = False) -> Tuple[float, float]:
        """将本地屏幕坐标 (sx, sy) 反推为远端逻辑坐标 (rx, ry)。"""
        rect = self.screen_rect(refresh=refresh)
        if rect is None:
            raise RuntimeError(
                f"[{self.session_id}] Viewport client_rect unavailable (hwnd={self.hwnd})"
            )
        left, top, right, bottom = rect
        cw = max(1, right - left)
        ch = max(1, bottom - top)

        rx = (sx - left) * self.remote_width / cw
        ry = (sy - top) * self.remote_height / ch
        return (rx, ry)

    def sub_slot(self, slot_id: str, roi: ROI) -> "SubWindowSlot":
        """在当前远端桌面内创建一个二级子窗口槽位。"""
        return SubWindowSlot(parent=self, slot_id=slot_id, roi=roi)


class SubWindowSlot:
    """
    二级视口：单台远程机内部的子窗口（如 5 开平铺的其中一个窗口）。
    提供与 RdpViewport 一致的 to_screen / screen_rect / logical_size 接口。
    """

    def __init__(self, parent: RdpViewport, slot_id: str, roi: ROI):
        self.parent = parent
        self.slot_id = slot_id
        self.roi = (int(roi[0]), int(roi[1]), max(1, int(roi[2])), max(1, int(roi[3])))

    @property
    def session_id(self) -> str:
        return self.parent.session_id

    @property
    def hwnd(self) -> Optional[int]:
        return self.parent.hwnd

    @property
    def logical_size(self) -> Tuple[int, int]:
        return (self.roi[2], self.roi[3])

    def refresh(self) -> Optional[Rect]:
        return self.screen_rect(refresh=True)

    def screen_rect(self, refresh: bool = True) -> Optional[Rect]:
        parent_rect = self.parent.screen_rect(refresh=refresh)
        if parent_rect is None:
            return None
        left, top, right, bottom = parent_rect
        cw = max(1, right - left)
        ch = max(1, bottom - top)
        rx, ry, rw, rh = self.roi

        sx1 = left + int(round(rx * cw / self.parent.remote_width))
        sy1 = top + int(round(ry * ch / self.parent.remote_height))
        sx2 = left + int(round((rx + rw) * cw / self.parent.remote_width))
        sy2 = top + int(round((ry + rh) * ch / self.parent.remote_height))

        sx1 = max(left, min(right - 1, sx1))
        sy1 = max(top, min(bottom - 1, sy1))
        sx2 = max(sx1 + 1, min(right, sx2))
        sy2 = max(sy1 + 1, min(bottom, sy2))
        return (sx1, sy1, sx2, sy2)

    def to_screen(self, lx: float, ly: float, refresh: bool = True) -> Tuple[int, int]:
        """将子窗口局部坐标 (lx, ly) 映射为本地屏幕绝对坐标 (sx, sy)。"""
        rx, ry, rw, rh = self.roi
        clamped_lx = max(0.0, min(float(rw - 1), float(lx)))
        clamped_ly = max(0.0, min(float(rh - 1), float(ly)))
        return self.parent.to_screen(rx + clamped_lx, ry + clamped_ly, refresh=refresh)

    def to_logical(self, sx: float, sy: float, refresh: bool = False) -> Tuple[float, float]:
        rx, ry = self.parent.to_logical(sx, sy, refresh=refresh)
        return (rx - self.roi[0], ry - self.roi[1])
