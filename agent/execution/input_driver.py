"""
输入驱动模块
接收路径点列表（来自 bezier.py）并通过 Win32 SendInput 发送
软件路线: ctypes SendInput（用户态，兼容性好）
硬件路线: 预留 HID serial 接口（方案B，彻底消除 INJECTED 标志）

拟人化策略:
  - 鼠标移动: 贝塞尔曲线 + ease-in-out 速度曲线（起步慢→中间快→减速）
  - 点击: 按住时长正态分布 μ=70ms σ=20ms
  - 按键: 按住时长正态分布 μ=100ms σ=30ms, 优先使用扫描码
  - 误操作: ErrorModel 注入漂移/双击/停顿（Phase 5）
  - 空闲微动: idle 时随机微移鼠标模拟手持抖动
"""
from __future__ import annotations

import ctypes
import logging
import time
from ctypes import wintypes
from typing import List, Tuple

import numpy as np

from agent.logic.bezier import BezierPath
from agent.logic.delay import DelayManager

logger = logging.getLogger(__name__)

Point = Tuple[float, float]

# Win32 常量
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

# 常用按键扫描码（硬件级，游戏兼容性更好）
SCAN_CODE_MAP = {
    0x09: 0x0F,   # VK_TAB → scan 0x0F
    0x0D: 0x1C,   # VK_RETURN → scan 0x1C
    0x1B: 0x01,   # VK_ESCAPE → scan 0x01
    0x20: 0x39,   # VK_SPACE → scan 0x39
    0x70: 0x3B,   # VK_F1
    0x71: 0x3C,   # VK_F2
    0x72: 0x3D,   # VK_F3
    0x73: 0x3E,   # VK_F4
    0x74: 0x3F,   # VK_F5
    0x75: 0x40,   # VK_F6
    0x76: 0x41,   # VK_F7
    0x77: 0x42,   # VK_F8
    0x78: 0x43,   # VK_F9
    0x79: 0x44,   # VK_F10
    0x7A: 0x57,   # VK_F11
    0x7B: 0x58,   # VK_F12
    0x31: 0x02,   # '1'
    0x32: 0x03,   # '2'
    0x33: 0x04,   # '3'
    0x34: 0x05,   # '4'
    0x35: 0x06,   # '5'
    0x57: 0x11,   # 'W'
    0x41: 0x1E,   # 'A'
    0x53: 0x1F,   # 'S'
    0x44: 0x20,   # 'D'
}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_u",)
    _fields_ = [("type", wintypes.DWORD), ("_u", _INPUT_UNION)]


class Win32InputDriver:
    """
    通过 ctypes SendInput 发送鼠标和键盘事件。
    所有移动使用屏幕绝对坐标（基于主显示器分辨率）。
    """

    def __init__(self, bezier: BezierPath, delay: DelayManager, error_model=None):
        self.bezier = bezier
        self.delay = delay
        self._error = error_model   # Phase 5: ErrorModel（可选）
        self._screen_w = ctypes.windll.user32.GetSystemMetrics(0)
        self._screen_h = ctypes.windll.user32.GetSystemMetrics(1)

    def set_error_model(self, error_model):
        """运行时挂载 ErrorModel（Phase 5）"""
        self._error = error_model

    # ------------------------------------------------------------------
    # 鼠标移动

    def move_to(self, x: int, y: int, smooth: bool = True):
        """移动鼠标到绝对坐标，smooth=True 使用贝塞尔路径 + 拟人速度曲线"""
        if smooth:
            start = self._get_cursor_pos()
            path = self.bezier.generate(start, (float(x), float(y)))
            n = len(path)
            if n <= 1:
                self._send_mouse_move(x, y)
                return
            dist = ((x - start[0]) ** 2 + (y - start[1]) ** 2) ** 0.5
            duration = max(0.08, dist / (1500 * self.bezier.jitter_intensity * 0.8 + 0.1))
            # 拟人速度曲线: 加速→匀速→减速 (ease-in-out)
            intervals = self._human_speed_intervals(n, duration)
            for i, (px, py) in enumerate(path):
                self._send_mouse_move(int(px), int(py))
                if i < len(intervals):
                    time.sleep(intervals[i])
        else:
            self._send_mouse_move(x, y)

    @staticmethod
    def _human_speed_intervals(n: int, total_duration: float) -> list:
        """
        生成拟人速度分布的时间间隔列表。
        真人鼠标移动: 起步慢(加速) → 中间快(匀速) → 接近目标慢(减速)
        使用 sin 曲线模拟 ease-in-out。
        """
        t = np.linspace(0, np.pi, n)
        # sin 在 0 和 pi 处值为 0(间隔大=慢), 中间为 1(间隔小=快)
        raw = 1.0 - np.sin(t)  # 反转: 两端大中间小
        raw = raw + 0.3  # 保底，避免中间过快
        # 微量随机扰动（±5~15%）
        noise = np.random.uniform(0.95, 1.15, n)
        raw = raw * noise
        # 归一化到总时长
        raw = raw / raw.sum() * total_duration
        return raw.tolist()

    def idle_micro_move(self):
        """空闲时微移鼠标（模拟手持鼠标的自然抖动，1~3px）"""
        pos = self._get_cursor_pos()
        dx = float(np.random.normal(0, 1.5))
        dy = float(np.random.normal(0, 1.5))
        self._send_mouse_move(int(pos[0] + dx), int(pos[1] + dy))

    # ------------------------------------------------------------------
    # 鼠标点击

    def click(self, x: int, y: int, button: str = "left", double: bool = False):
        """移动到目标并点击（Phase 5: 可能注入 ErrorModel 误操作）"""
        fx, fy = float(x), float(y)

        if self._error is not None and self._error.should_inject():
            from agent.logic.error_model import ErrorType
            event = self._error.generate_error(context="click")
            et = event.error_type

            if et == ErrorType.MOUSE_DRIFT and event.drift:
                fx += event.drift[0]
                fy += event.drift[1]

            elif et == ErrorType.MISS_CLICK and event.drift:
                # 先点偏，短暂停顿，再点正确位置
                self.move_to(int(fx + event.drift[0]), int(fy + event.drift[1]))
                self._mouse_button(button, down=True)
                self.delay.wait_ms(40)
                self._mouse_button(button, down=False)
                self.delay.wait("reaction")
                logger.debug(f"ErrorModel: MISS_CLICK at ({x},{y}), correcting")

            elif et == ErrorType.EXTRA_PAUSE:
                self.delay.wait_ms(event.pause_ms)

            elif et == ErrorType.DOUBLE_CLICK:
                double = True  # 强制双击

        self.move_to(int(fx), int(fy))
        self.delay.wait("ui")
        self._mouse_button(button, down=True)
        # 真人鼠标按住时长: 正态分布 μ=70ms σ=20ms
        click_hold = max(30, min(180, np.random.normal(70, 20)))
        self.delay.wait_ms(click_hold)
        self._mouse_button(button, down=False)
        if double:
            # 双击间隔: 真人 60~150ms
            gap = max(50, min(200, np.random.normal(100, 25)))
            self.delay.wait_ms(gap)
            self._mouse_button(button, down=True)
            click_hold2 = max(30, min(180, np.random.normal(70, 20)))
            self.delay.wait_ms(click_hold2)
            self._mouse_button(button, down=False)

    def right_click(self, x: int, y: int):
        self.click(x, y, button="right")

    # ------------------------------------------------------------------
    # 键盘

    def key_press(self, vk_code: int):
        """按下并释放虚拟键码（拟人化按键时长）"""
        self._send_key(vk_code, down=True)
        # 真人按键时长: 正态分布 μ=100ms σ=30ms, 范围约 50~200ms
        hold_ms = max(40, min(250, np.random.normal(100, 30)))
        self.delay.wait_ms(hold_ms)
        self._send_key(vk_code, down=False)

    def key_hold(self, vk_code: int):
        self._send_key(vk_code, down=True)

    def key_release(self, vk_code: int):
        self._send_key(vk_code, down=False)

    def key_press_scan(self, scan_code: int):
        """直接用扫描码按键（跳过 VK 映射，拟人化按键时长）"""
        inp_down = INPUT(type=INPUT_KEYBOARD)
        inp_down.ki = KEYBDINPUT(
            wVk=0, wScan=scan_code, dwFlags=KEYEVENTF_SCANCODE,
            time=0, dwExtraInfo=None,
        )
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))
        hold_ms = max(40, min(250, np.random.normal(100, 30)))
        self.delay.wait_ms(hold_ms)
        inp_up = INPUT(type=INPUT_KEYBOARD)
        inp_up.ki = KEYBDINPUT(
            wVk=0, wScan=scan_code,
            dwFlags=KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP,
            time=0, dwExtraInfo=None,
        )
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))

    # ------------------------------------------------------------------
    # 内部实现

    def _send_mouse_move(self, x: int, y: int):
        vx, vy, vw, vh = self._get_virtual_screen()
        clamped_x = max(vx, min(vx + vw - 1, int(x)))
        clamped_y = max(vy, min(vy + vh - 1, int(y)))
        ax = int(round((clamped_x - vx) * 65535 / max(1, vw - 1)))
        ay = int(round((clamped_y - vy) * 65535 / max(1, vh - 1)))
        inp = INPUT(type=INPUT_MOUSE)
        inp.mi = MOUSEINPUT(
            dx=ax, dy=ay,
            mouseData=0,
            dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
            time=0,
            dwExtraInfo=None,
        )
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    @staticmethod
    def _get_virtual_screen() -> Tuple[int, int, int, int]:
        """返回虚拟桌面边界 (left, top, width, height)，兼容多显示器及负坐标。"""
        u32 = ctypes.windll.user32
        vx = u32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = u32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = u32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        vh = u32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        if vw <= 0 or vh <= 0:
            vx, vy = 0, 0
            vw = u32.GetSystemMetrics(0)
            vh = u32.GetSystemMetrics(1)
        return vx, vy, vw, vh

    def _mouse_button(self, button: str, down: bool):
        flags = {
            ("left",   True):  MOUSEEVENTF_LEFTDOWN,
            ("left",   False): MOUSEEVENTF_LEFTUP,
            ("right",  True):  MOUSEEVENTF_RIGHTDOWN,
            ("right",  False): MOUSEEVENTF_RIGHTUP,
            ("middle", True):  MOUSEEVENTF_MIDDLEDOWN,
            ("middle", False): MOUSEEVENTF_MIDDLEUP,
        }
        flag = flags.get((button, down))
        if flag is None:
            return
        inp = INPUT(type=INPUT_MOUSE)
        inp.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=flag, time=0, dwExtraInfo=None)
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def _send_key(self, vk_code: int, down: bool):
        """发送按键 — 优先使用扫描码（硬件级，游戏兼容性更好）"""
        scan = SCAN_CODE_MAP.get(vk_code, 0)
        if scan:
            # 扫描码模式：wVk=0，通过扫描码发送（更接近真实键盘）
            flags = KEYEVENTF_SCANCODE
            if not down:
                flags |= KEYEVENTF_KEYUP
            inp = INPUT(type=INPUT_KEYBOARD)
            inp.ki = KEYBDINPUT(
                wVk=0, wScan=scan, dwFlags=flags,
                time=0, dwExtraInfo=None,
            )
        else:
            # 未知扫描码的键：回退到虚拟键码
            inp = INPUT(type=INPUT_KEYBOARD)
            inp.ki = KEYBDINPUT(
                wVk=vk_code, wScan=0,
                dwFlags=0 if down else KEYEVENTF_KEYUP,
                time=0, dwExtraInfo=None,
            )
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    @staticmethod
    def _get_cursor_pos() -> Point:
        pt = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return (float(pt.x), float(pt.y))
