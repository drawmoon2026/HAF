"""
拟人化延迟模型
使用泊松过程（指数分布间隔）模拟人类反应时间。
不同场景使用不同参数: UI点击 / 战斗反应 / 阅读停顿 / 普通操作
"""
from __future__ import annotations

import asyncio
import time
from typing import Literal

import numpy as np

Context = Literal["ui", "combat", "read", "reaction", "idle"]

# 各场景的 (base_ms, lambda) 参数
# base: 最低延迟(ms), lambda: 泊松参数(越大均值越小)
_CONTEXT_PARAMS: dict[str, tuple[float, float]] = {
    "ui":       (80,  2.5),   # UI点击: 80~200ms
    "combat":   (50,  4.0),   # 战斗反应: 50~150ms
    "reaction": (150, 1.5),   # 普通反应: 150~500ms
    "read":     (800, 0.5),   # 阅读停顿: 800~3000ms
    "idle":     (500, 0.3),   # 空闲等待: 500~5000ms
}


class DelayManager:
    def __init__(self, poisson_lambda_scale: float = 1.0, fatigue_model=None):
        """
        poisson_lambda_scale: Agent个性参数，越大反应越快（来自 AgentBehavior.reaction_speed）
        fatigue_model: 可选 FatigueModel，设置后自动将疲劳放大系数应用到延迟
        """
        self.lambda_scale = max(0.1, poisson_lambda_scale)
        self._fatigue = fatigue_model

    def set_fatigue(self, fatigue_model):
        """运行时挂载 FatigueModel（Phase 5）"""
        self._fatigue = fatigue_model

    def sample_ms(self, context: Context = "reaction") -> float:
        """返回随机延迟毫秒数（不阻塞），已应用疲劳放大"""
        base, lam = _CONTEXT_PARAMS.get(context, _CONTEXT_PARAMS["reaction"])
        lam_scaled = lam * self.lambda_scale
        extra = np.random.exponential(1000.0 / lam_scaled)
        ms = base + extra
        if self._fatigue is not None:
            ms = self._fatigue.apply_delay(ms)
        return ms

    def wait(self, context: Context = "reaction") -> float:
        """阻塞等待一个随机延迟，返回实际等待毫秒数"""
        ms = self.sample_ms(context)
        time.sleep(ms / 1000.0)
        return ms

    def wait_ms(self, ms: float):
        """等待固定毫秒（带微小抖动）"""
        jitter = np.random.normal(0, ms * 0.05)
        actual = max(0, ms + jitter)
        time.sleep(actual / 1000.0)

    async def async_wait(self, context: Context = "reaction") -> float:
        """异步等待随机延迟（不阻塞事件循环），返回实际等待毫秒数"""
        ms = self.sample_ms(context)
        await asyncio.sleep(ms / 1000.0)
        return ms

    async def async_wait_ms(self, ms: float):
        """异步等待固定毫秒（带微小抖动，不阻塞事件循环）"""
        jitter = np.random.normal(0, ms * 0.05)
        actual = max(0, ms + jitter)
        await asyncio.sleep(actual / 1000.0)
