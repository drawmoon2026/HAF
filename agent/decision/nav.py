"""
导航模块（第2.5层）—— 角色移动到目标坐标
从已验证的 tests/test_nav_step1.py 等价提炼，流程逻辑未改动。
验证记录: (200,100) / (150,180) / (155,207) 三个目标均导航成功。

设计：长逻辑 = 小逻辑堆砌
  move_to_position()  ← 顶层流程，只负责"堆"
    ├─ read_current_coords()      读当前坐标（已到达则早退）
    ├─ ensure_map_open()          地图未开则按 Tab
    ├─ game_coord_to_map_pixel()  游戏坐标 → 地图像素（单一映射真相源）
    ├─ _approach_with_feedback()  移鼠标 → tooltip OCR → 迭代微调（抗漂移闭环）
    ├─ _click()                   点击寻路
    └─ _wait_arrive()             监控 coord_current 直到到达

坐标映射常数此前在测试脚本与 mhxy_actions 中各有一份且不一致，
现统一收口到本模块，作为唯一真相源。

输入控制（_move_cursor/_click/_press_key）暂用原始 SendInput，
与已验证脚本保持一致；后续统一到 Win32InputDriver / HID driver（独立步骤）。
"""
from __future__ import annotations

import ctypes
import logging
import time
from typing import Dict, Optional, Tuple

from agent.perception.ocr import find_tooltip_coords, ocr_current_pos
from agent.perception.window import capture_window, find_game_window

logger = logging.getLogger(__name__)

# ─── 长安城地图：像素 ↔ 游戏坐标线性映射（校准后，唯一真相源） ───
# game = SCALE * pixel + OFFSET   （y 轴反转）
SCALE_X = 1.1841
OFFSET_X = -164.14
SCALE_Y = -1.0891
OFFSET_Y = 558.00

# ─── 导航流程参数（与验证脚本一致） ───
ARRIVED_TOLERANCE = 5      # 起步前判断"已在目标附近"的曼哈顿距离
MATCH_THRESHOLD = 15       # tooltip 与目标的差距阈值（达到即点击）
MAX_ADJUST = 5             # tooltip 微调最大轮数
ARRIVE_TOLERANCE = 10      # 寻路后判断"已到达"的曼哈顿距离
ARRIVE_TIMEOUT = 30        # 寻路后等待到达的最大秒数


def game_coord_to_map_pixel(gx: int, gy: int) -> Tuple[int, int]:
    """游戏坐标 → 地图面板像素坐标（窗口内/客户区像素）。"""
    px = (gx - OFFSET_X) / SCALE_X
    py = (gy - OFFSET_Y) / SCALE_Y
    return int(px), int(py)


# ======================================================================
# Win32 原始输入（与验证脚本等价；MOUSEINPUT + KEYBDINPUT 必须同在 Union，
# 否则 sizeof(INPUT) 偏小导致 SendInput 静默失败）
# ======================================================================

class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long), ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]


_user32 = ctypes.windll.user32

VK_TAB = 0x09


class Navigator:
    """
    角色移动到目标坐标（同场景）。
    用法:
        nav = Navigator().attach()
        nav.move_to_position(200, 100)
    """

    def __init__(
        self,
        model_path: str = "models/mhxy_nav_best.pt",
        window_title: str = "ONLINE",
    ):
        self.model_path = model_path
        self.window_title = window_title
        self._model = None
        self.win: Optional[Tuple[int, int, int, int]] = None  # (x, y, w, h)

    # ------------------------------------------------------------------
    # 装配

    def attach(self) -> "Navigator":
        """定位游戏窗口 + 加载 YOLO 模型。"""
        hwnd, rect = find_game_window(self.window_title)
        if hwnd is None or rect is None:
            raise RuntimeError(f"未找到游戏窗口（标题含 '{self.window_title}'）")
        self.win = rect
        logger.info(f"窗口: ({rect[0]},{rect[1]}) {rect[2]}x{rect[3]}")

        from ultralytics import YOLO
        self._model = YOLO(self.model_path)
        logger.info(f"YOLO 模型已加载: {self.model_path}")
        return self

    # ------------------------------------------------------------------
    # 小逻辑：感知

    def _grab(self):
        return capture_window(self.win)

    def _detect(self, img) -> Dict[int, Tuple[int, int, int, int, float]]:
        """YOLO 检测，返回 {cls_id: (x1, y1, x2, y2, conf)}，每类取最高分。"""
        results = self._model(img, verbose=False)[0]
        dets: Dict[int, Tuple[int, int, int, int, float]] = {}
        for box in results.boxes:
            cls_id = int(box.cls[0])
            conf = float(box.conf[0])
            x1, y1, x2, y2 = [int(v) for v in box.xyxy[0]]
            if cls_id not in dets or conf > dets[cls_id][4]:
                dets[cls_id] = (x1, y1, x2, y2, conf)
        return dets

    def read_current_coords(self) -> Optional[Tuple[int, int]]:
        """读左上角当前坐标（cls 0 = coord_current）。"""
        img = self._grab()
        dets = self._detect(img)
        if 0 in dets:
            x1, y1, x2, y2, _ = dets[0]
            return ocr_current_pos(img[y1:y2, x1:x2])
        return None

    def is_map_open(self) -> bool:
        """地图面板（cls 1 = world_map_panel）是否已打开。"""
        dets = self._detect(self._grab())
        return 1 in dets and dets[1][4] > 0.5

    def read_tooltip(self, cursor_px: int, cursor_py: int) -> Optional[Tuple[int, int]]:
        """读鼠标周围 tooltip 坐标（cursor 为窗口内像素）。"""
        return find_tooltip_coords(self._grab(), cursor_px, cursor_py)

    # ------------------------------------------------------------------
    # 小逻辑：输入（窗口内像素 → 屏幕坐标后发送）

    def _to_screen(self, px: int, py: int) -> Tuple[int, int]:
        return self.win[0] + px, self.win[1] + py

    def _move_cursor(self, screen_x: int, screen_y: int):
        _user32.SetCursorPos(screen_x, screen_y)
        time.sleep(0.1)

    def _click(self, screen_x: int, screen_y: int):
        _user32.SetCursorPos(screen_x, screen_y)
        time.sleep(0.1)
        inp = _INPUT()
        inp.type = 0  # INPUT_MOUSE
        inp.union.mi.dwFlags = 0x0002  # LEFTDOWN
        _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        time.sleep(0.05)
        inp.union.mi.dwFlags = 0x0004  # LEFTUP
        _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    def _press_key(self, vk_code: int):
        hwnd, _ = find_game_window(self.window_title)
        if hwnd:
            _user32.SetForegroundWindow(hwnd)
            time.sleep(0.1)
        inp = _INPUT()
        inp.type = 1  # INPUT_KEYBOARD
        inp.union.ki.wVk = vk_code
        _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        time.sleep(0.05)
        inp.union.ki.dwFlags = 0x0002  # KEYUP
        _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    # ------------------------------------------------------------------
    # 小逻辑：开图

    def ensure_map_open(self) -> bool:
        """地图未打开则按 Tab 打开；返回是否最终处于打开状态。"""
        if self.is_map_open():
            logger.info("地图: 已打开")
            return True
        logger.info("按 Tab 打开地图...")
        self._press_key(VK_TAB)
        time.sleep(1.0)
        ok = self.is_map_open()
        logger.info("地图已打开" if ok else "无法打开地图")
        return ok

    # ------------------------------------------------------------------
    # 顶层流程：堆砌

    def move_to_position(self, target_x: int, target_y: int) -> bool:
        """
        移动角色到目标坐标（同场景）。返回是否确认到达。
        等价于已验证的 test_nav_step1 主流程。
        """
        logger.info(f"=== 导航到 ({target_x}, {target_y}) ===")

        # 1. 读当前坐标，已到达则早退
        cur = self.read_current_coords()
        if cur is not None:
            logger.info(f"当前位置: ({cur[0]}, {cur[1]})")
            if abs(cur[0] - target_x) + abs(cur[1] - target_y) < ARRIVED_TOLERANCE:
                logger.info("已在目标位置附近，无需移动")
                return True
        else:
            logger.info("当前位置: OCR 失败，继续导航")

        # 2. 确保地图打开
        if not self.ensure_map_open():
            return False

        # 3. 目标游戏坐标 → 地图像素
        target_px, target_py = game_coord_to_map_pixel(target_x, target_y)
        logger.info(f"目标像素: ({target_px}, {target_py})")

        # 4. 移动到目标 + tooltip 反馈微调，命中后点击寻路
        clicked = self._approach_with_feedback(target_x, target_y, target_px, target_py)
        if not clicked:
            return False

        # 5. 监控到达
        return self._wait_arrive(target_x, target_y)

    def _approach_with_feedback(
        self, target_x: int, target_y: int, target_px: int, target_py: int
    ) -> bool:
        """
        移鼠标到目标像素 → tooltip OCR → 迭代微调到差距 < 阈值 → 点击。
        抗漂移闭环：不信任算出来的像素，用 tooltip 读数收敛。返回是否已点击。
        """
        cur_px, cur_py = target_px, target_py
        cur_sx, cur_sy = self._to_screen(target_px, target_py)

        logger.info(f"移动鼠标到目标: 屏幕({cur_sx}, {cur_sy})")
        self._move_cursor(cur_sx, cur_sy)
        time.sleep(0.4)  # 等 tooltip 出现（原脚本移动后含 0.5s，SetCursorPos 内已含 0.1s）

        tooltip = self.read_tooltip(cur_px, cur_py)

        for attempt in range(MAX_ADJUST + 1):
            if attempt > 0:
                if tooltip is None:
                    logger.info("上轮 OCR 失败，重试截屏...")
                    time.sleep(0.5)
                    tooltip = self.read_tooltip(cur_px, cur_py)
                    if tooltip is None:
                        continue
                # 微调：根据 tooltip 偏差移动鼠标
                dx = target_x - tooltip[0]
                dy = target_y - tooltip[1]
                adjust_px = int(dx / SCALE_X)
                adjust_py = int(dy / SCALE_Y)
                cur_px += adjust_px
                cur_py += adjust_py
                cur_sx += adjust_px
                cur_sy += adjust_py
                logger.info(
                    f"微调#{attempt}: dx={dx} dy={dy} → 像素偏移({adjust_px},{adjust_py}) "
                    f"→ ({cur_sx},{cur_sy})"
                )
                self._move_cursor(cur_sx, cur_sy)
                time.sleep(0.4)
                tooltip = self.read_tooltip(cur_px, cur_py)

            if tooltip:
                diff = abs(tooltip[0] - target_x) + abs(tooltip[1] - target_y)
                logger.info(f"Tooltip 坐标: ({tooltip[0]}, {tooltip[1]})，与目标差距: {diff}")
                if diff < MATCH_THRESHOLD:
                    logger.info("坐标匹配，点击目标位置")
                    self._click(cur_sx, cur_sy)
                    logger.info("已点击，角色开始寻路")
                    return True
                logger.info(f"差距过大({diff})，继续微调...")
            else:
                logger.info(f"Tooltip OCR 失败 (attempt {attempt})")
                if attempt == MAX_ADJUST:
                    logger.info("多次尝试失败，直接点击（未验证坐标）")
                    self._click(cur_sx, cur_sy)
                    return True

        return False

    def _wait_arrive(self, target_x: int, target_y: int) -> bool:
        """寻路后监控 coord_current，直到到达或超时。"""
        logger.info("等待角色移动...")
        for i in range(ARRIVE_TIMEOUT):
            time.sleep(1.0)
            cur = self.read_current_coords()
            if cur:
                d = abs(cur[0] - target_x) + abs(cur[1] - target_y)
                logger.info(f"  [{i+1}s] 当前: ({cur[0]},{cur[1]}) 距离: {d}")
                if d < ARRIVE_TOLERANCE:
                    logger.info(f"=== 到达目标! ({cur[0]},{cur[1]}) ===")
                    return True
            else:
                logger.info(f"  [{i+1}s] OCR 失败")
        logger.info("超时，未确认到达")
        return False
