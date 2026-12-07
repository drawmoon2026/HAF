"""
远程操作状态确认原语（适配网络 RTT 与偶发抖动）
避免仅靠固定 sleep 假设点击已生效，提供基于画面反馈的确认闭环与重试。
"""
from __future__ import annotations

import logging
import time
from typing import Callable, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

ROI = Tuple[int, int, int, int]  # (x, y, w, h)


def frame_diff_score(
    frame_a: Optional[np.ndarray],
    frame_b: Optional[np.ndarray],
    roi: Optional[ROI] = None,
) -> float:
    """计算两帧（或指定 ROI）的平均绝对像素差（0.0 ~ 255.0）。"""
    if frame_a is None or frame_b is None:
        return 0.0
    if frame_a.shape != frame_b.shape:
        return 255.0

    if roi is not None:
        x, y, w, h = roi
        a = frame_a[y : y + h, x : x + w]
        b = frame_b[y : y + h, x : x + w]
    else:
        a, b = frame_a, frame_b

    if a.size == 0 or b.size == 0:
        return 0.0
    return float(np.mean(np.abs(a.astype(np.int16) - b.astype(np.int16))))


def wait_for_condition(
    capture,
    predicate: Callable[[np.ndarray], bool],
    timeout_ms: int = 3000,
    poll_interval_ms: int = 80,
) -> bool:
    """轮询抓帧直到 predicate(frame) 为 True，超时返回 False。"""
    deadline = time.monotonic() + timeout_ms / 1000.0
    sleep_s = max(0.01, poll_interval_ms / 1000.0)
    while time.monotonic() < deadline:
        frame = capture.get_frame()
        if frame is not None and predicate(frame):
            return True
        time.sleep(sleep_s)
    return False


def act_and_confirm(
    action_fn: Callable[[], None],
    capture,
    predicate: Callable[[np.ndarray], bool],
    timeout_ms: int = 2000,
    retries: int = 2,
    poll_interval_ms: int = 80,
) -> bool:
    """执行动作并等待目标条件成立；超时则自动重试。"""
    for attempt in range(retries + 1):
        action_fn()
        if wait_for_condition(capture, predicate, timeout_ms, poll_interval_ms):
            return True
        logger.debug(f"act_and_confirm attempt {attempt + 1} timed out")
    return False


def act_and_wait_change(
    action_fn: Callable[[], None],
    capture,
    roi: Optional[ROI] = None,
    diff_threshold: float = 3.0,
    timeout_ms: int = 2000,
    retries: int = 2,
    poll_interval_ms: int = 80,
) -> bool:
    """执行动作并等待画面（或 ROI）产生显著变化，常用于点击按钮/切页后的 RTT 确认。"""
    for attempt in range(retries + 1):
        before = capture.get_frame()
        action_fn()

        def _changed(frame: np.ndarray) -> bool:
            return frame_diff_score(before, frame, roi=roi) >= diff_threshold

        if wait_for_condition(capture, _changed, timeout_ms, poll_interval_ms):
            return True
        logger.debug(f"act_and_wait_change attempt {attempt + 1} saw no change")
    return False
