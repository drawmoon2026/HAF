"""
共享帧采集中心（FrameHub）与视口采集适配器（ViewportCapture）
- 单采集源抓取本地虚拟桌面（或按需抓取局部区域），避免多窗口重复初始化采集后端
- ViewportCapture 暴露与 ScreenCapture 一致的 start/stop/get_frame/get_roi 接口，
  可直接无缝传给 TaskRunner 与 Detector
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Optional, Tuple, Union

import cv2
import numpy as np

from agent.remote.viewport import RdpViewport, Rect, SubWindowSlot

logger = logging.getLogger(__name__)

ViewportLike = Union[RdpViewport, SubWindowSlot]
Region = Tuple[int, int, int, int]  # (left, top, right, bottom)


class FrameHub:
    """
    本地控制机的共享屏幕采集中心。
    支持：
    - 后台定时刷帧（start()）：多 Worker 高频并发读取同一帧缓冲，零重复抓屏开销
    - 按需直抓（未 start() 时）：直接按目标 rect 单次抓屏，适合轻量脚本与冒烟测试
    """

    def __init__(self, fps: int = 20):
        self.fps = max(1, int(fps))
        self._lock = threading.Lock()
        self._latest_frame: Optional[np.ndarray] = None
        self._latest_ts: float = 0.0
        self._origin: Tuple[int, int] = (0, 0)  # 虚拟桌面左上角 (vx, vy)
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._capture_loop,
            name="haf-frame-hub",
            daemon=True,
        )
        self._thread.start()
        # 等待首帧就绪（最多 1s）
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            if self._latest_frame is not None:
                break
            time.sleep(0.02)

    def stop(self):
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._thread = None

    @property
    def latest_timestamp(self) -> float:
        return self._latest_ts

    def grab_rect(self, rect: Rect) -> Optional[np.ndarray]:
        """按本地屏幕绝对坐标 (left, top, right, bottom) 获取 BGR 图像。"""
        left, top, right, bottom = rect
        w = right - left
        h = bottom - top
        if w <= 0 or h <= 0:
            return None

        # 后台线程运行时直接从缓存切片
        if self._thread is not None and self._thread.is_alive():
            with self._lock:
                frame = self._latest_frame
                vx, vy = self._origin
            if frame is None:
                return None
            fh, fw = frame.shape[:2]
            x1 = max(0, min(fw, left - vx))
            y1 = max(0, min(fh, top - vy))
            x2 = max(0, min(fw, right - vx))
            y2 = max(0, min(fh, bottom - vy))
            if x2 <= x1 or y2 <= y1:
                return None
            return frame[y1:y2, x1:x2].copy()

        # 未启动后台线程时按需单次抓屏（每调用独立 mss 上下文，线程安全）
        import mss  # type: ignore

        with mss.mss() as sct:
            raw = np.array(
                sct.grab({"left": left, "top": top, "width": w, "height": h})
            )
            return cv2.cvtColor(raw, cv2.COLOR_BGRA2BGR)

    def _capture_loop(self):
        import mss  # type: ignore

        interval = 1.0 / self.fps
        with mss.mss() as sct:
            while not self._stop_event.is_set():
                t0 = time.monotonic()
                try:
                    mon = sct.monitors[0]  # 0 = 全部虚拟桌面（含多显示器）
                    raw = np.array(sct.grab(mon))
                    bgr = cv2.cvtColor(raw, cv2.COLOR_BGRA2BGR)
                    with self._lock:
                        self._latest_frame = bgr
                        self._origin = (int(mon["left"]), int(mon["top"]))
                        self._latest_ts = time.monotonic()
                except Exception as e:
                    logger.warning(f"FrameHub grab error: {e}")

                elapsed = time.monotonic() - t0
                sleep_sec = interval - elapsed
                if sleep_sec > 0:
                    self._stop_event.wait(sleep_sec)


class ViewportCapture:
    """
    绑定到单个 RdpViewport 或 SubWindowSlot 的采集适配器。
    与 ScreenCapture 保持相同接口，输出固定匹配 logical_size 的 BGR ndarray。
    """

    def __init__(
        self,
        hub: FrameHub,
        viewport: ViewportLike,
        normalize_to_logical: bool = True,
    ):
        self.hub = hub
        self.viewport = viewport
        self.normalize_to_logical = normalize_to_logical

    def start(self):
        # 生命周期由外部 FrameHub 统一管理，保留兼容方法
        pass

    def stop(self):
        pass

    def get_frame(self) -> Optional[np.ndarray]:
        rect = self.viewport.screen_rect(refresh=True)
        if rect is None:
            return None
        frame = self.hub.grab_rect(rect)
        if frame is None:
            return None

        if self.normalize_to_logical:
            target_w, target_h = self.viewport.logical_size
            if frame.shape[1] != target_w or frame.shape[0] != target_h:
                frame = cv2.resize(
                    frame,
                    (target_w, target_h),
                    interpolation=cv2.INTER_LINEAR,
                )
        return frame

    def get_roi(self, region: Region) -> Optional[np.ndarray]:
        frame = self.get_frame()
        if frame is None:
            return None
        left, top, right, bottom = region
        return frame[top:bottom, left:right]
