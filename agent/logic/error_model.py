"""
误操作注入模型 (Phase 5)

模拟人类偶发操作失误，使自动化行为更难被检测：
  MOUSE_DRIFT   — 点击坐标轻微偏移（手部抖动）
  DOUBLE_CLICK  — 无意双击
  KEY_TYPO      — 键盘误触相邻键后自我纠正
  EXTRA_PAUSE   — 意外停顿（走神/分心）
  MISS_CLICK    — 点偏了较多，需纠正

接入方式:
    error_model = ErrorModel(
        error_rate=profile.behavior.error_rate,
        extra_error_rate=fatigue.extra_error_rate(),   # 可选，疲劳叠加
    )
    driver.set_error_model(error_model)   # Win32InputDriver 在 click/key 时自动调用

注意:
    KEY_TYPO / MISS_CLICK 事件仅生成事件描述，
    实际的纠正动作由 Win32InputDriver 在 click/key_press 内执行。
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Tuple

import numpy as np


class ErrorType(str, Enum):
    MOUSE_DRIFT  = "mouse_drift"    # 坐标轻微偏移（±几像素）
    DOUBLE_CLICK = "double_click"   # 无意双击
    KEY_TYPO     = "key_typo"       # 误触相邻键再纠正
    EXTRA_PAUSE  = "extra_pause"    # 意外停顿
    MISS_CLICK   = "miss_click"     # 点偏较多再纠正


# 相邻按键映射（QWERTY 布局，小写）
_ADJACENT: dict[str, list[str]] = {
    "q": ["w", "a"],       "w": ["q", "e", "s"],   "e": ["w", "r", "d"],
    "r": ["e", "t", "f"],  "t": ["r", "y", "g"],   "y": ["t", "u", "h"],
    "u": ["y", "i", "j"],  "i": ["u", "o", "k"],   "o": ["i", "p", "l"],
    "a": ["q", "s", "z"],  "s": ["a", "d", "w", "x"], "d": ["s", "f", "e", "c"],
    "f": ["d", "g", "r"],  "g": ["f", "h", "t"],   "h": ["g", "j", "y"],
    "z": ["a", "x"],       "x": ["z", "c", "s"],   "c": ["x", "v", "d"],
    "v": ["c", "b", "f"],  "b": ["v", "n", "g"],   "n": ["b", "m", "h"],
    "1": ["2", "q"],       "2": ["1", "3", "w"],   "3": ["2", "4", "e"],
    "4": ["3", "5", "r"],  "5": ["4", "6", "t"],
}

# 各场景的错误类型权重 [MOUSE_DRIFT, DOUBLE_CLICK, KEY_TYPO, EXTRA_PAUSE, MISS_CLICK]
_CLICK_WEIGHTS = [0.50, 0.25, 0.00, 0.15, 0.10]
_KEY_WEIGHTS   = [0.00, 0.00, 0.65, 0.25, 0.10]
_ANY_WEIGHTS   = [0.30, 0.20, 0.25, 0.15, 0.10]

_ERROR_TYPES = [
    ErrorType.MOUSE_DRIFT,
    ErrorType.DOUBLE_CLICK,
    ErrorType.KEY_TYPO,
    ErrorType.EXTRA_PAUSE,
    ErrorType.MISS_CLICK,
]


@dataclass
class ErrorEvent:
    error_type: ErrorType
    # MOUSE_DRIFT / MISS_CLICK: 坐标偏移量 (dx, dy) px
    drift: Optional[Tuple[float, float]] = None
    # DOUBLE_CLICK: 两次点击的间隔 ms
    double_click_delay_ms: float = 80.0
    # KEY_TYPO: 误触键 / 正确键 / 纠正前等待 ms
    typo_key: Optional[str] = None
    correct_key: Optional[str] = None
    typo_delay_ms: float = 300.0
    # EXTRA_PAUSE: 停顿时长 ms
    pause_ms: float = 0.0


class ErrorModel:
    """
    根据 error_rate 决定是否为本次操作注入误操作事件。

    error_rate: 每次操作触发错误的基础概率（来自 AgentBehavior.error_rate）
    extra_error_rate: 疲劳叠加概率（来自 FatigueModel.extra_error_rate()）
    """

    def __init__(
        self,
        error_rate: float = 0.02,
        extra_error_rate: float = 0.0,
    ):
        self.error_rate = float(np.clip(error_rate, 0.0, 1.0))
        self.extra_error_rate = float(np.clip(extra_error_rate, 0.0, 1.0))

    def update_extra_rate(self, rate: float):
        """由 FatigueModel 实时更新疲劳叠加错误率"""
        self.extra_error_rate = float(np.clip(rate, 0.0, 1.0))

    @property
    def effective_rate(self) -> float:
        return min(1.0, self.error_rate + self.extra_error_rate)

    def should_inject(self) -> bool:
        """本次操作是否触发误操作"""
        return random.random() < self.effective_rate

    def generate_error(self, context: str = "click") -> ErrorEvent:
        """
        生成一个随机误操作事件。
        context: "click" | "key" | "any"
        """
        weights = {
            "click": _CLICK_WEIGHTS,
            "key":   _KEY_WEIGHTS,
        }.get(context, _ANY_WEIGHTS)

        chosen = random.choices(_ERROR_TYPES, weights=weights, k=1)[0]
        return self._build_event(chosen)

    # ------------------------------------------------------------------
    # 便捷方法（供 Win32InputDriver 直接调用）

    def apply_mouse_drift(self, x: float, y: float) -> Tuple[float, float]:
        """
        为坐标添加随机轻微漂移（模拟手部抖动，不触发完整错误逻辑）。
        sigma 随 effective_rate 增大。
        """
        sigma = 2.0 + self.effective_rate * 6.0
        dx = float(np.random.normal(0, sigma))
        dy = float(np.random.normal(0, sigma))
        return x + dx, y + dy

    def get_adjacent_key(self, key: str) -> str:
        """返回一个相邻键（用于 KEY_TYPO 事件）"""
        adjacents = _ADJACENT.get(key.lower(), [])
        return random.choice(adjacents) if adjacents else key

    # ------------------------------------------------------------------

    def _build_event(self, error_type: ErrorType) -> ErrorEvent:
        if error_type == ErrorType.MOUSE_DRIFT:
            sigma = 5.0
            return ErrorEvent(
                error_type=error_type,
                drift=(float(np.random.normal(0, sigma)),
                       float(np.random.normal(0, sigma))),
            )

        if error_type == ErrorType.DOUBLE_CLICK:
            return ErrorEvent(
                error_type=error_type,
                double_click_delay_ms=float(np.random.uniform(60, 130)),
            )

        if error_type == ErrorType.KEY_TYPO:
            key = random.choice(list(_ADJACENT.keys()))
            typo = self.get_adjacent_key(key)
            return ErrorEvent(
                error_type=error_type,
                typo_key=typo,
                correct_key=key,
                typo_delay_ms=float(np.random.uniform(200, 500)),
            )

        if error_type == ErrorType.EXTRA_PAUSE:
            return ErrorEvent(
                error_type=error_type,
                pause_ms=float(np.random.exponential(800) + 300),
            )

        # MISS_CLICK: 偏移量较大
        return ErrorEvent(
            error_type=error_type,
            drift=(float(np.random.uniform(-35, 35)),
                   float(np.random.uniform(-35, 35))),
        )
