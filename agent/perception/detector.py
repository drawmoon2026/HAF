"""
目标检测模块
使用 YOLOv8 推理，返回 DetectionResult 列表
支持 GPU (CUDA) 和 CPU fallback
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional

import numpy as np

from shared.models import DetectionResult

logger = logging.getLogger(__name__)


class Detector:
    def __init__(
        self,
        model_path: str,
        confidence_threshold: float = 0.50,
        device: str = "auto",  # "auto" | "cuda" | "cpu"
    ):
        self.model_path = model_path
        self.conf = confidence_threshold
        self.device = device
        self._model = None

    def load(self):
        """加载模型（启动时调用一次）"""
        try:
            from ultralytics import YOLO  # type: ignore
            self._model = YOLO(self.model_path)
            if self.device == "auto":
                import torch  # type: ignore
                self.device = "cuda" if torch.cuda.is_available() else "cpu"
            logger.info(f"YOLO model loaded: {self.model_path} on {self.device}")
        except ImportError:
            raise RuntimeError("ultralytics not installed. Run: pip install ultralytics")

    def detect(self, frame: np.ndarray) -> List[DetectionResult]:
        """对一帧图像执行推理，返回检测结果列表"""
        if self._model is None:
            raise RuntimeError("Detector not loaded. Call load() first.")

        results = self._model(
            frame,
            conf=self.conf,
            device=self.device,
            verbose=False,
        )

        detections: List[DetectionResult] = []
        for r in results:
            boxes = r.boxes
            if boxes is None:
                continue
            for box in boxes:
                x1, y1, x2, y2 = box.xyxy[0].tolist()
                cx = (x1 + x2) / 2
                cy = (y1 + y2) / 2
                detections.append(DetectionResult(
                    label=r.names[int(box.cls[0])],
                    confidence=float(box.conf[0]),
                    bbox=[x1, y1, x2, y2],
                    center=[cx, cy],
                ))
        return detections

    def detect_label(
        self,
        frame: np.ndarray,
        label: str,
    ) -> Optional[DetectionResult]:
        """返回置信度最高的指定 label 检测结果"""
        results = [d for d in self.detect(frame) if d.label == label]
        if not results:
            return None
        return max(results, key=lambda d: d.confidence)
