"""
HAF 远程桌面（Windows RDP / mstsc）集中控制模块
"""
from .frame_hub import FrameHub, ViewportCapture
from .input_arbiter import InputArbiter, ScopedInputDriver, bring_window_to_foreground
from .rdp_session import (
    RdpSession,
    RdpWindowInfo,
    build_rdp_file_content,
    find_rdp_windows,
    register_rdp_credential,
)
from .state_waiter import (
    act_and_confirm,
    act_and_wait_change,
    frame_diff_score,
    wait_for_condition,
)
from .viewport import RdpViewport, SubWindowSlot, get_window_client_rect
from .watchdog import RdpWatchdog

__all__ = [
    "FrameHub",
    "ViewportCapture",
    "InputArbiter",
    "ScopedInputDriver",
    "bring_window_to_foreground",
    "RdpSession",
    "RdpWindowInfo",
    "build_rdp_file_content",
    "find_rdp_windows",
    "register_rdp_credential",
    "act_and_confirm",
    "act_and_wait_change",
    "frame_diff_score",
    "wait_for_condition",
    "RdpViewport",
    "SubWindowSlot",
    "get_window_client_rect",
    "RdpWatchdog",
]
