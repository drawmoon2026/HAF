"""
全局输入仲裁器（InputArbiter）与视口隔离驱动（ScopedInputDriver）
- 解决多 RDP 窗口并行任务争抢唯一系统光标/焦点的问题
- 自动完成：获取锁 -> 恢复并激活目标 mstsc 窗口 -> 视口坐标映射 -> 执行输入 -> 释放锁
- ScopedInputDriver 与 Win32InputDriver 方法签名保持一致，对 TaskRunner / Actions 零侵入
"""
from __future__ import annotations

import ctypes
import logging
import threading
import time
from contextlib import contextmanager
from typing import Optional, Union

from agent.execution.input_driver import Win32InputDriver
from agent.remote.viewport import RdpViewport, SubWindowSlot

logger = logging.getLogger(__name__)

ViewportLike = Union[RdpViewport, SubWindowSlot]
SW_RESTORE = 9


def bring_window_to_foreground(hwnd: int) -> bool:
    """
    将指定窗口安全置前。
    处理 Windows 前台锁限制：先恢复最小化，必要时通过 AttachThreadInput 辅助切换焦点。
    """
    if not hwnd:
        return False
    u32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32
    if not u32.IsWindow(hwnd):
        return False

    if u32.IsIconic(hwnd):
        u32.ShowWindow(hwnd, SW_RESTORE)

    fg_hwnd = u32.GetForegroundWindow()
    if fg_hwnd == hwnd:
        return True

    if u32.SetForegroundWindow(hwnd):
        return True

    # Fallback: 临时挂接前景窗口线程输入队列再置前
    cur_tid = k32.GetCurrentThreadId()
    fg_tid = u32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
    attached = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached = bool(u32.AttachThreadInput(cur_tid, fg_tid, True))
        u32.BringWindowToTop(hwnd)
        ok = bool(u32.SetForegroundWindow(hwnd))
        return ok
    finally:
        if attached:
            u32.AttachThreadInput(cur_tid, fg_tid, False)


class InputArbiter:
    """
    本地控制机的全局输入互斥仲裁器。
    支持同一线程内可重入（RLock），便于用 batch() 锁定复合动作。
    """

    def __init__(self, focus_settle_ms: int = 80):
        self.focus_settle_ms = max(0, int(focus_settle_ms))
        self._lock = threading.RLock()
        self._active_session_id: Optional[str] = None
        self._owner_depth: int = 0

    @property
    def active_session_id(self) -> Optional[str]:
        return self._active_session_id

    @contextmanager
    def acquire(
        self,
        session_id: str,
        hwnd: Optional[int] = None,
        ensure_focus: bool = True,
        timeout: float = 15.0,
    ):
        got = self._lock.acquire(timeout=timeout)
        if not got:
            raise TimeoutError(
                f"[{session_id}] Timed out waiting for InputArbiter lock ({timeout}s)"
            )
        prev_session = self._active_session_id
        self._owner_depth += 1
        try:
            switched = (self._active_session_id != session_id)
            self._active_session_id = session_id
            if ensure_focus and hwnd:
                u32 = ctypes.windll.user32
                need_focus = switched or (u32.GetForegroundWindow() != hwnd)
                if need_focus:
                    bring_window_to_foreground(hwnd)
                    if self.focus_settle_ms > 0:
                        time.sleep(self.focus_settle_ms / 1000.0)
            yield
        finally:
            self._owner_depth -= 1
            if self._owner_depth == 0:
                self._active_session_id = prev_session
            self._lock.release()


class ScopedInputDriver:
    """
    绑定到指定 RdpViewport / SubWindowSlot 的输入驱动代理。
    调用方传入的 (x, y) 均为视口/槽位内的逻辑坐标，本类自动完成：
    1) 向 InputArbiter 申请输入锁并确保目标 mstsc 窗口置前
    2) 将逻辑坐标换算为本地虚拟桌面绝对坐标
    3) 委托底层 Win32InputDriver 执行拟人轨迹、点击与按键
    """

    def __init__(
        self,
        base_driver: Win32InputDriver,
        arbiter: InputArbiter,
        viewport: ViewportLike,
        post_action_delay_ms: int = 0,
    ):
        self.base_driver = base_driver
        self.arbiter = arbiter
        self.viewport = viewport
        self.post_action_delay_ms = max(0, int(post_action_delay_ms))

    def set_error_model(self, error_model):
        self.base_driver.set_error_model(error_model)

    @contextmanager
    def batch(self, ensure_focus: bool = True, timeout: float = 15.0):
        """将多步操作打包为原子事务，防止中途被其他远程窗口抢焦点。"""
        with self.arbiter.acquire(
            session_id=self.viewport.session_id,
            hwnd=self.viewport.hwnd,
            ensure_focus=ensure_focus,
            timeout=timeout,
        ):
            yield

    def move_to(self, x: int, y: int, smooth: bool = True):
        with self.batch():
            sx, sy = self.viewport.to_screen(x, y, refresh=True)
            self.base_driver.move_to(sx, sy, smooth=smooth)
            self._after_action()

    def click(self, x: int, y: int, button: str = "left", double: bool = False):
        with self.batch():
            sx, sy = self.viewport.to_screen(x, y, refresh=True)
            self.base_driver.click(sx, sy, button=button, double=double)
            self._after_action()

    def right_click(self, x: int, y: int):
        self.click(x, y, button="right")

    def key_press(self, vk_code: int):
        with self.batch():
            self.base_driver.key_press(vk_code)
            self._after_action()

    def key_hold(self, vk_code: int):
        with self.batch():
            self.base_driver.key_hold(vk_code)

    def key_release(self, vk_code: int):
        with self.batch():
            self.base_driver.key_release(vk_code)
            self._after_action()

    def key_press_scan(self, scan_code: int):
        with self.batch():
            self.base_driver.key_press_scan(scan_code)
            self._after_action()

    def idle_micro_move(self):
        with self.batch(ensure_focus=False):
            self.base_driver.idle_micro_move()

    def _after_action(self):
        if self.post_action_delay_ms > 0:
            time.sleep(self.post_action_delay_ms / 1000.0)
