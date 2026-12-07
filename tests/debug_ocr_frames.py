"""采集移动中的 coord_current 帧，保存原始+白色过滤图用于分析 OCR 错误"""
import ctypes
import ctypes.wintypes
import cv2
import mss
import numpy as np
import time
import re
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from ultralytics import YOLO
import easyocr

# ─── 参数 ───
SCALE_X, OFFSET_X = 1.1841, -164.14
SCALE_Y, OFFSET_Y = -1.0891, 558.00
TARGET_X, TARGET_Y = 300, 50  # 导航目标

OUT_DIR = "tests/nav_ocr_debug2"
os.makedirs(OUT_DIR, exist_ok=True)


def find_window():
    result = [None]
    def cb(hwnd, _):
        if ctypes.windll.user32.IsWindowVisible(hwnd):
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
                if "ONLINE" in buf.value:
                    rect = ctypes.wintypes.RECT()
                    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
                    result[0] = (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
        return True
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    ctypes.windll.user32.EnumWindows(WNDENUMPROC(cb), 0)
    return result[0]


def capture(wx, wy, ww, wh):
    with mss.mss() as sct:
        img = np.array(sct.grab({"left": wx, "top": wy, "width": ww, "height": wh}))
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)


def send_click(sx, sy):
    ctypes.windll.user32.SetCursorPos(sx, sy)
    time.sleep(0.1)
    extra = ctypes.c_ulong(0)

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                     ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                     ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class INPUT(ctypes.Structure):
        class _II(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT)]
        _fields_ = [("type", ctypes.c_ulong), ("ii", _II)]

    inp = INPUT()
    inp.type = 0
    inp.ii.mi.dwExtraInfo = ctypes.pointer(extra)
    inp.ii.mi.dwFlags = 0x0002
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
    time.sleep(0.05)
    inp.ii.mi.dwFlags = 0x0004
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


def send_key(vk):
    extra = ctypes.c_ulong(0)

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                     ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                     ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class INPUT(ctypes.Structure):
        class _II(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]
        _fields_ = [("type", ctypes.c_ulong), ("ii", _II)]

    inp = INPUT()
    inp.type = 1
    inp.ii.ki.wVk = vk
    inp.ii.ki.dwExtraInfo = ctypes.pointer(extra)
    inp.ii.ki.dwFlags = 0
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
    time.sleep(0.05)
    inp.ii.ki.dwFlags = 0x0002
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


def ocr_coord_current(crop, reader):
    """白色过滤 + 方括号正则"""
    if crop is None or crop.size == 0:
        return None, ""
    big = cv2.resize(crop, (crop.shape[1] * 3, crop.shape[0] * 3), interpolation=cv2.INTER_LINEAR)
    hsv = cv2.cvtColor(big, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 0, 160), (180, 60, 255))
    white_only = cv2.bitwise_and(big, big, mask=mask)
    results = reader.readtext(white_only, allowlist="0123456789[], ")
    text = " ".join(r[1] for r in results).strip()
    return white_only, text


def main():
    tx, ty = TARGET_X, TARGET_Y
    win = find_window()
    if not win:
        print("未找到窗口")
        return
    wx, wy, ww, wh = win
    print(f"窗口: ({wx},{wy}) {ww}x{wh}")

    model = YOLO("models/mhxy_nav_best.pt")
    reader = easyocr.Reader(["en"], gpu=False, verbose=False)
    print("模型+OCR已加载")

    # 检测地图
    img = capture(wx, wy, ww, wh)
    dets = {}
    for box in model(img, verbose=False)[0].boxes:
        cls_id = int(box.cls[0])
        conf = float(box.conf[0])
        x1, y1, x2, y2 = [int(v) for v in box.xyxy[0]]
        if cls_id not in dets or conf > dets[cls_id][4]:
            dets[cls_id] = (x1, y1, x2, y2, conf)

    if not (1 in dets and dets[1][4] > 0.5):
        print("地图未打开，按Tab...")
        send_key(0x09)
        time.sleep(1.0)

    # 计算目标像素 + 移动 + tooltip + 微调 + 点击
    tpx = int((tx - OFFSET_X) / SCALE_X)
    tpy = int((ty - OFFSET_Y) / SCALE_Y)
    ctypes.windll.user32.SetCursorPos(wx + tpx, wy + tpy)
    time.sleep(0.5)

    # 读tooltip
    img2 = capture(wx, wy, ww, wh)
    crop_t = img2[tpy:tpy + 40, max(0, tpx - 20):tpx + 120]
    big_t = cv2.resize(crop_t, (crop_t.shape[1] * 3, crop_t.shape[0] * 3), interpolation=cv2.INTER_LINEAR)
    hsv_t = cv2.cvtColor(big_t, cv2.COLOR_BGR2HSV)
    mask_t = cv2.inRange(hsv_t, (15, 80, 150), (45, 255, 255))
    yellow_t = cv2.bitwise_and(big_t, big_t, mask=mask_t)
    ocr_t = reader.readtext(yellow_t, allowlist="0123456789, ")
    text_t = " ".join(r[1] for r in ocr_t).strip()
    nums_t = re.findall(r"(\d+)", text_t)
    print(f"Tooltip: {text_t!r} -> {nums_t}")

    # 微调
    cur_sx, cur_sy = wx + tpx, wy + tpy
    if len(nums_t) >= 2:
        ttx, tty = int(nums_t[0]), int(nums_t[1])
        apx = int((tx - ttx) / SCALE_X)
        apy = int((ty - tty) / SCALE_Y)
        cur_sx += apx
        cur_sy += apy
        ctypes.windll.user32.SetCursorPos(cur_sx, cur_sy)
        time.sleep(0.5)
        print(f"微调: ({ttx},{tty})->目标({tx},{ty}), 像素偏移({apx},{apy})")

    # 点击
    print("点击触发寻路...")
    send_click(cur_sx, cur_sy)
    time.sleep(0.3)

    # 采集移动中的帧
    print(f"\n=== 采集移动帧 (目标 {tx},{ty}) ===")
    for i in range(20):
        time.sleep(1.0)
        img_f = capture(wx, wy, ww, wh)

        for box in model(img_f, verbose=False)[0].boxes:
            cls_id = int(box.cls[0])
            if cls_id == 0:
                x1, y1, x2, y2 = [int(v) for v in box.xyxy[0]]
                conf = float(box.conf[0])
                crop_c = img_f[y1:y2, x1:x2]

                # 保存原始6x
                big_raw = cv2.resize(crop_c, (crop_c.shape[1] * 6, crop_c.shape[0] * 6),
                                     interpolation=cv2.INTER_NEAREST)
                cv2.imwrite(f"{OUT_DIR}/frame_{i:02d}_raw.png", big_raw)

                # 白色过滤
                white_img, text_c = ocr_coord_current(crop_c, reader)
                big_wh = cv2.resize(white_img, (white_img.shape[1] * 2, white_img.shape[0] * 2),
                                    interpolation=cv2.INTER_NEAREST)
                cv2.imwrite(f"{OUT_DIR}/frame_{i:02d}_white.png", big_wh)

                # 解析
                m = re.search(r"\[(\d+),\s*(\d+)\]", text_c)
                if m:
                    cx, cy = int(m.group(1)), int(m.group(2))
                    method = "bracket"
                else:
                    nums = re.findall(r"(\d+)", text_c)
                    if len(nums) >= 2:
                        cx, cy = int(nums[-2]), int(nums[-1])
                        method = "fallback"
                    else:
                        cx, cy = -1, -1
                        method = "FAIL"

                d = abs(cx - tx) + abs(cy - ty) if cx >= 0 else -1
                ok = "OK" if d >= 0 and d < 50 else "BAD" if d >= 50 else "FAIL"
                print(f"  [{i:02d}] bbox({x1},{y1})-({x2},{y2}) "
                      f"OCR={text_c!r} -> ({cx},{cy}) [{method}] dist={d} {ok}")

                if d >= 0 and d < 10:
                    print(f"\n=== 到达! ({cx},{cy}) ===")
                    return
                break
        else:
            print(f"  [{i:02d}] 未检测到coord_current")

    print("\n采集完成，帧图保存在", OUT_DIR)


if __name__ == "__main__":
    main()
