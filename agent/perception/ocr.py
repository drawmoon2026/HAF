"""
OCR 原语（第1层 / Primitives）
从已验证的 tests/test_nav_step1.py 等价提炼，逻辑未改动。

纯函数：输入图像 → 输出坐标，不含任何游戏状态或输入控制。
- ocr_current_pos:   读左上角 coord_current "长安城[338,189]" → (338, 189)
- find_tooltip_coords: 鼠标周围大范围搜索 tooltip 黄色坐标 → (x, y)

OCR 引擎用 easyocr（英文数字模式，已验证精度足够）。
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

import cv2
import numpy as np

# tooltip 位置不固定（鼠标上/下/左/右都可能），需在鼠标周围大范围搜索
TOOLTIP_SEARCH_RADIUS = 100

_reader = None


def get_reader():
    """惰性加载 easyocr Reader（英文数字模式）。首次调用约 1~2s。"""
    global _reader
    if _reader is None:
        import easyocr
        _reader = easyocr.Reader(["en"], gpu=False, verbose=False)
    return _reader


def ocr_current_pos(crop: Optional[np.ndarray]) -> Optional[Tuple[int, int]]:
    """
    OCR 左上角 coord_current: "长安城[338,189]" → (338, 189)

    白色文字 HSV 过滤 + 方括号正则提取。
    注意: bbox 右侧可能含小地图圆弧，裁掉右 15% 避免圆弧被误读为 "6"。
    """
    if crop is None or crop.size == 0:
        return None
    # 裁掉右侧 15%（避免小地图圆弧干扰）
    trim_right = int(crop.shape[1] * 0.85)
    crop = crop[:, :trim_right]
    big = cv2.resize(
        crop, (crop.shape[1] * 3, crop.shape[0] * 3), interpolation=cv2.INTER_LINEAR
    )
    # 白色文字过滤（低饱和度，高亮度）
    hsv = cv2.cvtColor(big, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 0, 160), (180, 60, 255))
    white_only = cv2.bitwise_and(big, big, mask=mask)
    results = get_reader().readtext(white_only, allowlist="0123456789[], ")
    text = " ".join(r[1] for r in results).strip()
    # 匹配 [x, y] 或 [x y]（OCR 有时把逗号读成空格）
    m = re.search(r"\[(\d+)[,\s]+(\d+)\]", text)
    if m:
        return int(m.group(1)), int(m.group(2))
    # fallback: 取最后两个 ≥2 位的数字（排除中文残留噪声）
    nums = re.findall(r"(\d{2,})", text)
    if len(nums) >= 2:
        return int(nums[-2]), int(nums[-1])
    return None


def find_tooltip_coords(
    img: np.ndarray,
    cursor_x: int,
    cursor_y: int,
    radius: int = TOOLTIP_SEARCH_RADIUS,
) -> Optional[Tuple[int, int]]:
    """
    在鼠标周围大范围搜索 tooltip 坐标（黄色数字，位置不固定）。
    整个搜索区域做黄色过滤 + OCR，用正则提取坐标对。
    cursor_x/cursor_y 为窗口内（客户区）像素坐标。
    """
    h, w = img.shape[:2]
    r = radius
    top = max(0, cursor_y - r)
    bottom = min(h, cursor_y + r)
    left = max(0, cursor_x - r)
    right = min(w, cursor_x + r + 40)
    region = img[top:bottom, left:right]
    if region.size == 0:
        return None

    # 黄色文字 HSV 过滤
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (15, 80, 150), (45, 255, 255))
    yellow = cv2.bitwise_and(region, region, mask=mask)

    # 放大 3x 后 OCR 整个区域
    big = cv2.resize(
        yellow,
        (yellow.shape[1] * 3, yellow.shape[0] * 3),
        interpolation=cv2.INTER_LINEAR,
    )
    results = get_reader().readtext(big, allowlist="0123456789, ")
    all_text = " ".join(r[1] for r in results).strip()

    # 提取坐标对: 2~3 位数字, 逗号/空格, 2~3 位数字
    matches = re.findall(r"(\d{2,3})\s*,?\s*(\d{2,3})", all_text)
    if matches:
        return int(matches[0][0]), int(matches[0][1])
    return None
