"""
贝塞尔曲线鼠标路径生成
职责: 仅生成路径点列表，不负责实际移动（由 input_driver 执行）
"""
from __future__ import annotations

import random
from typing import List, Tuple

import numpy as np

Point = Tuple[float, float]


class BezierPath:
    """
    生成从 start 到 end 的拟人化鼠标路径。
    包含: 随机弧度、过冲修正、微抖动。
    """

    def __init__(self, jitter_intensity: float = 1.0):
        self.jitter_intensity = jitter_intensity

    def generate(
        self,
        start: Point,
        end: Point,
        overshoot: bool = True,
    ) -> List[Point]:
        """返回路径点列表 [(x, y), ...]"""
        p0 = np.array(start, dtype=float)
        p3 = np.array(end, dtype=float)
        dist = float(np.linalg.norm(p3 - p0))

        if dist < 2:
            return [end]

        num_points = max(20, int(dist / 4))
        p1, p2 = self._control_points(p0, p3, dist)
        points = self._cubic_bezier(p0, p1, p2, p3, num_points)

        # 过冲修正: 滑过目标后微调回来（60% 概率，仅中远距离）
        if overshoot and dist > 80 and random.random() < 0.60:
            points = self._apply_overshoot(points, p3)

        points = self._add_jitter(points)

        return [(float(p[0]), float(p[1])) for p in points]

    # ------------------------------------------------------------------

    def _control_points(self, p0: np.ndarray, p3: np.ndarray, dist: float):
        delta = p3 - p0
        perp = np.array([-delta[1], delta[0]])
        if np.linalg.norm(perp) > 0:
            perp = perp / np.linalg.norm(perp)

        spread = dist * random.uniform(0.1, 0.25)
        side = random.choice([-1, 1])

        p1 = p0 + delta * random.uniform(0.2, 0.4) + perp * side * spread * random.uniform(0.5, 1.0)
        p2 = p0 + delta * random.uniform(0.6, 0.8) + perp * side * spread * random.uniform(0.3, 0.8)
        return p1, p2

    @staticmethod
    def _cubic_bezier(p0, p1, p2, p3, n: int) -> np.ndarray:
        t = np.linspace(0.0, 1.0, n)[:, None]
        return (
            (1 - t) ** 3 * p0
            + 3 * (1 - t) ** 2 * t * p1
            + 3 * (1 - t) * t ** 2 * p2
            + t ** 3 * p3
        )

    @staticmethod
    def _apply_overshoot(points: np.ndarray, target: np.ndarray) -> np.ndarray:
        direction = target - points[-2]
        if np.linalg.norm(direction) < 1e-6:
            return points
        direction = direction / np.linalg.norm(direction)
        overshoot_dist = random.uniform(3, 10)
        peak = target + direction * overshoot_dist
        correction = np.linspace(peak, target, 10)
        return np.vstack([points, correction])

    def _add_jitter(self, points: np.ndarray) -> np.ndarray:
        if self.jitter_intensity <= 0:
            return points
        noise = np.random.normal(0, self.jitter_intensity * 0.25, points.shape)
        return points + noise
