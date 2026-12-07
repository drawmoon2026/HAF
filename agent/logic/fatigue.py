"""
疲劳 / 会话节奏模型 (Phase 5)

随着会话时长增加，Agent 逐渐"疲劳"：
  - 操作延迟放大（sigmoid 曲线，peak_minutes 后接近最大倍率）
  - 偶发错误概率微增
  - 按 break_interval_minutes 触发休息

接入方式:
    fatigue = FatigueModel.from_profile(profile.schedule)
    delay_manager.set_fatigue(fatigue)   # DelayManager 在 sample_ms 中自动应用

休息流程（由 TaskRunner 在步骤间检查）:
    if fatigue.should_take_break():
        fatigue.start_break()
        await asyncio.sleep(fatigue.break_duration_seconds)
        fatigue.end_break()
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

import numpy as np


@dataclass
class FatigueConfig:
    # 疲劳 sigmoid 中心点（分钟），超过此时长后疲劳快速增长
    peak_minutes: float = 120.0
    # 最大延迟放大倍率（疲劳=1.0 时 delay × max_multiplier）
    max_delay_multiplier: float = 2.5
    # 强制休息间隔（分钟）
    break_interval_minutes: float = 90.0
    # 单次休息时长（秒）
    break_duration_seconds: float = 600.0
    # 疲劳在最大程度时额外增加的错误概率
    max_extra_error_rate: float = 0.03


class FatigueModel:
    """
    追踪 Agent 疲劳状态，提供延迟放大系数与休息决策。
    所有方法均为纯计算，不含 sleep/await。
    """

    def __init__(
        self,
        config: Optional[FatigueConfig] = None,
        session_start: Optional[float] = None,
    ):
        self._cfg = config or FatigueConfig()
        self._session_start = session_start or time.time()
        self._last_break_end: float = self._session_start
        self._in_break: bool = False

    @classmethod
    def from_profile(cls, schedule) -> "FatigueModel":
        """
        从 AgentSchedule 对象创建（读 break_interval_minutes / break_duration_minutes）
        """
        cfg = FatigueConfig(
            break_interval_minutes=float(getattr(schedule, "break_interval_minutes", 90)),
            break_duration_seconds=float(getattr(schedule, "break_duration_minutes", 10)) * 60,
        )
        return cls(config=cfg)

    # ------------------------------------------------------------------
    # 核心指标

    @property
    def session_minutes(self) -> float:
        """会话已持续分钟数"""
        return (time.time() - self._session_start) / 60.0

    @property
    def minutes_since_break(self) -> float:
        """距上次休息结束已过分钟数"""
        return (time.time() - self._last_break_end) / 60.0

    def fatigue_level(self) -> float:
        """
        疲劳等级 [0.0, 1.0]，使用 sigmoid 曲线。
        session_minutes=0 → ~0.12，= peak_minutes → ~0.73，趋向 1.0
        """
        t = self.session_minutes
        peak = self._cfg.peak_minutes
        x = (t - peak / 2.0) / (peak / 8.0)
        level = 1.0 / (1.0 + float(np.exp(-x)))
        return float(np.clip(level, 0.0, 1.0))

    # ------------------------------------------------------------------
    # 应用到延迟

    def apply_delay(self, base_ms: float) -> float:
        """
        根据疲劳程度放大延迟并加入细微抖动。
        疲劳=0 → 接近原值，疲劳=1.0 → 原值 × max_delay_multiplier
        """
        level = self.fatigue_level()
        multiplier = 1.0 + level * (self._cfg.max_delay_multiplier - 1.0)
        jitter = float(np.random.normal(0, base_ms * 0.04 * level))
        return max(0.0, base_ms * multiplier + jitter)

    def extra_error_rate(self) -> float:
        """疲劳带来的额外错误概率（叠加到 AgentBehavior.error_rate）"""
        return self.fatigue_level() * self._cfg.max_extra_error_rate

    # ------------------------------------------------------------------
    # 休息管理

    def should_take_break(self) -> bool:
        """是否到了休息时间（已在休息中则返回 False）"""
        if self._in_break:
            return False
        return self.minutes_since_break >= self._cfg.break_interval_minutes

    def start_break(self):
        """标记休息开始"""
        self._in_break = True

    def end_break(self):
        """标记休息结束，重置计时"""
        self._in_break = False
        self._last_break_end = time.time()

    @property
    def break_duration_seconds(self) -> float:
        """实际休息时长（基础时长 ±10% 随机抖动）"""
        base = self._cfg.break_duration_seconds
        jitter = float(np.random.uniform(-base * 0.1, base * 0.1))
        return base + jitter

    # ------------------------------------------------------------------
    # 状态

    def status_dict(self) -> dict:
        return {
            "session_minutes": round(self.session_minutes, 1),
            "fatigue_level": round(self.fatigue_level(), 3),
            "minutes_since_break": round(self.minutes_since_break, 1),
            "in_break": self._in_break,
            "should_take_break": self.should_take_break(),
        }
