"""
屏幕采集模块
优先使用 dxcam（DirectX游戏低延迟），fallback 到 mss（通用）
"""
from __future__ import annotations

import logging
import threading
from typing import Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

Region = Tuple[int, int, int, int]  # (left, top, right, bottom)


class ScreenCapture:
    def __init__(
        self,
        region: Optional[Region] = None,
        fps: int = 30,
        prefer_dxcam: bool = True,
        monitor_index: int = 1,
    ):
        """
        region: 采集区域 (left, top, right, bottom)，None 表示按 monitor_index 采集整屏
        fps: 目标帧率（dxcam 有效，mss 忽略）
        prefer_dxcam: 是否优先尝试 dxcam（多屏/共享采集场景建议 False 走 mss）
        monitor_index: mss 监视器索引（0=全部虚拟桌面，1=主屏）
        """
        self.region = region
        self.fps = fps
        self.prefer_dxcam = prefer_dxcam
        self.monitor_index = monitor_index
        self._backend: str = "none"
        self._cam = None
        self._mss = None
        self._mss_lock = threading.Lock()

    def start(self):
        """启动采集，自动选择最优后端"""
        if self.prefer_dxcam and self._try_dxcam():
            logger.info("Screen capture backend: dxcam")
        elif self._try_mss():
            logger.info("Screen capture backend: mss")
        else:
            raise RuntimeError("No screen capture backend available.")

    def stop(self):
        if self._backend == "dxcam" and self._cam is not None:
            self._cam.stop()
        self._cam = None
        self._mss = None
        self._backend = "none"

    def get_frame(self) -> Optional[np.ndarray]:
        """返回 BGR numpy array，失败返回 None"""
        if self._backend == "dxcam":
            return self._frame_dxcam()
        elif self._backend == "mss":
            return self._frame_mss()
        return None

    def get_roi(self, region: Region) -> Optional[np.ndarray]:
        """从当前帧裁剪指定区域"""
        frame = self.get_frame()
        if frame is None:
            return None
        left, top, right, bottom = region
        return frame[top:bottom, left:right]

    # ------------------------------------------------------------------

    def _try_dxcam(self) -> bool:
        try:
            import dxcam  # type: ignore
            self._cam = dxcam.create(output_color="BGR")
            self._cam.start(
                region=self.region,
                target_fps=self.fps,
                video_mode=True,
            )
            self._backend = "dxcam"
            return True
        except Exception as e:
            logger.debug(f"dxcam unavailable: {e}")
            return False

    def _try_mss(self) -> bool:
        try:
            import mss  # type: ignore
            self._mss = mss.mss()
            self._backend = "mss"
            return True
        except Exception as e:
            logger.debug(f"mss unavailable: {e}")
            return False

    def _frame_dxcam(self) -> Optional[np.ndarray]:
        frame = self._cam.get_latest_frame()
        if frame is None:
            return None
        if self.region:
            l, t, r, b = self.region
            expected_w = r - l
            expected_h = b - t
            # dxcam.start(region=...) 已返回裁剪后的区域，避免二次裁剪导致空帧
            if frame.shape[1] == expected_w and frame.shape[0] == expected_h:
                return frame
            return frame[t:b, l:r]
        return frame

    def _frame_mss(self) -> Optional[np.ndarray]:
        import cv2  # type: ignore

        if self.region:
            l, t, r, b = self.region
            monitor = {"left": l, "top": t, "width": r - l, "height": b - t}
        else:
            monitors = self._mss.monitors
            idx = self.monitor_index if 0 <= self.monitor_index < len(monitors) else 1
            monitor = monitors[idx]

        with self._mss_lock:
            img = np.array(self._mss.grab(monitor))
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
