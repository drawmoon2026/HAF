"""
模板匹配模块 — 用于检测固定UI元素（关闭按钮、确认按钮、对话框等）

用法:
    matcher = TemplateMatcher("templates/common")
    result = matcher.find(screenshot, "close_btn")
    if result:
        x, y, w, h, confidence = result
        click(x + w//2, y + h//2)
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger(__name__)

# 匹配结果: (x, y, w, h, confidence)
MatchResult = Tuple[int, int, int, int, float]


class TemplateMatcher:
    """模板匹配器，加载模板目录中的图片用于 UI 元素检测"""

    def __init__(self, template_dir: str = "templates/common", threshold: float = 0.8):
        self.template_dir = Path(template_dir)
        self.threshold = threshold
        self._cache: Dict[str, np.ndarray] = {}
        self._load_templates()

    def _load_templates(self):
        """加载目录下所有 .png 模板"""
        if not self.template_dir.exists():
            logger.warning(f"模板目录不存在: {self.template_dir}")
            return
        for f in self.template_dir.glob("*.png"):
            name = f.stem
            tpl = cv2.imread(str(f))
            if tpl is not None:
                self._cache[name] = tpl
                logger.info(f"模板已加载: {name} ({tpl.shape[1]}x{tpl.shape[0]})")
        logger.info(f"共加载 {len(self._cache)} 个模板")

    def find(self, screenshot: np.ndarray, template_name: str,
             threshold: Optional[float] = None) -> Optional[MatchResult]:
        """在截图中查找指定模板，返回最佳匹配位置或 None"""
        tpl = self._cache.get(template_name)
        if tpl is None:
            logger.warning(f"模板未找到: {template_name}")
            return None

        th = threshold if threshold is not None else self.threshold
        result = cv2.matchTemplate(screenshot, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(result)

        if max_val >= th:
            x, y = max_loc
            h, w = tpl.shape[:2]
            logger.debug(f"匹配成功: {template_name} at ({x},{y}) {w}x{h} conf={max_val:.3f}")
            return (x, y, w, h, max_val)

        logger.debug(f"匹配失败: {template_name} best={max_val:.3f} < {th}")
        return None

    def find_center(self, screenshot: np.ndarray, template_name: str,
                    threshold: Optional[float] = None) -> Optional[Tuple[int, int, float]]:
        """查找模板并返回中心坐标 (cx, cy, confidence) 或 None"""
        result = self.find(screenshot, template_name, threshold)
        if result is None:
            return None
        x, y, w, h, conf = result
        return (x + w // 2, y + h // 2, conf)

    def find_all(self, screenshot: np.ndarray, template_name: str,
                 threshold: Optional[float] = None) -> List[MatchResult]:
        """查找所有匹配位置（用于多个相同按钮的情况）"""
        tpl = self._cache.get(template_name)
        if tpl is None:
            return []

        th = threshold if threshold is not None else self.threshold
        result = cv2.matchTemplate(screenshot, tpl, cv2.TM_CCOEFF_NORMED)
        locations = np.where(result >= th)

        h, w = tpl.shape[:2]
        matches = []
        for py, px in zip(*locations):
            conf = float(result[py, px])
            matches.append((int(px), int(py), w, h, conf))

        # 非极大值抑制：去除重叠匹配
        if len(matches) > 1:
            matches = self._nms(matches, iou_threshold=0.3)

        return matches

    def exists(self, screenshot: np.ndarray, template_name: str,
               threshold: Optional[float] = None) -> bool:
        """快速判断模板是否存在"""
        return self.find(screenshot, template_name, threshold) is not None

    def add_template(self, name: str, image: np.ndarray):
        """运行时动态添加模板"""
        self._cache[name] = image
        logger.info(f"动态添加模板: {name} ({image.shape[1]}x{image.shape[0]})")

    @staticmethod
    def _nms(matches: List[MatchResult], iou_threshold: float = 0.3) -> List[MatchResult]:
        """非极大值抑制"""
        if not matches:
            return []
        matches.sort(key=lambda m: m[4], reverse=True)
        kept = []
        for m in matches:
            mx, my, mw, mh, _ = m
            overlap = False
            for k in kept:
                kx, ky, kw, kh, _ = k
                # 计算IoU
                ix = max(mx, kx)
                iy = max(my, ky)
                ix2 = min(mx + mw, kx + kw)
                iy2 = min(my + mh, ky + kh)
                if ix < ix2 and iy < iy2:
                    inter = (ix2 - ix) * (iy2 - iy)
                    union = mw * mh + kw * kh - inter
                    if inter / union > iou_threshold:
                        overlap = True
                        break
            if not overlap:
                kept.append(m)
        return kept
