"""
大地图坐标校准脚本
在大地图上移动鼠标到多个位置并截图，用来建立 像素↔游戏坐标 的映射。

流程:
  1. Tab 打开大地图
  2. 鼠标依次移到地图上的9个网格点
  3. 每个位置停留1秒+截图（地图上会显示鼠标位置对应的游戏坐标）
  4. Tab 关闭大地图

必须管理员权限运行。
"""

import ctypes
import ctypes.wintypes as wt
import time
import sys
import os
from PIL import Image


# ============================================================
# Win32 工具（复用）
# ============================================================

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
KEYEVENTF_KEYUP = 0x0002

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", INPUT_UNION)]

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
screen_w = user32.GetSystemMetrics(0)
screen_h = user32.GetSystemMetrics(1)


def find_game_window():
    result = {"hwnd": None, "title": ""}
    def callback(hwnd, _):
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if "梦幻西游 ONLINE" in buf.value:
                result["hwnd"] = hwnd
                result["title"] = buf.value
        return True
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return result["hwnd"], result["title"]


def get_client_origin(hwnd):
    pt = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y


def move_mouse(hwnd, cx, cy):
    """移动鼠标到客户区坐标 (cx, cy)"""
    ox, oy = get_client_origin(hwnd)
    ax, ay = ox + cx, oy + cy
    nx = int(ax * 65535 / screen_w)
    ny = int(ay * 65535 / screen_h)
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.union.mi.dx = nx
    inp.union.mi.dy = ny
    inp.union.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def click_at(hwnd, cx, cy):
    """点击客户区坐标"""
    ox, oy = get_client_origin(hwnd)
    ax, ay = ox + cx, oy + cy
    nx = int(ax * 65535 / screen_w)
    ny = int(ay * 65535 / screen_h)
    for flags in [MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_ABSOLUTE,
                  MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE]:
        inp = INPUT()
        inp.type = INPUT_MOUSE
        inp.union.mi.dx = nx
        inp.union.mi.dy = ny
        inp.union.mi.dwFlags = flags
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.05)


def key_press(hwnd, vk, delay=0.3):
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.1)
    for flags in [0, KEYEVENTF_KEYUP]:
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.union.ki.wVk = vk
        inp.union.ki.dwFlags = flags
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.05)
    time.sleep(delay)


def capture_window(hwnd, save_path):
    rect = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    w, h = rect.right, rect.bottom
    hdc = user32.GetDC(hwnd)
    memdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(memdc, bmp)
    user32.PrintWindow(hwnd, memdc, 1 | 2)

    class BMI(ctypes.Structure):
        _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                     ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                     ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                     ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                     ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                     ("biClrImportant", ctypes.c_uint32)]
    bmi = BMI()
    bmi.biSize = ctypes.sizeof(BMI)
    bmi.biWidth = w
    bmi.biHeight = -h
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(memdc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
    img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    img.save(save_path, quality=90)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(memdc)
    user32.ReleaseDC(hwnd, hdc)
    return save_path


# ============================================================
# 主流程
# ============================================================

# 大地图面板的地图可点击区域（从截图估算）
# 左上角约 (55, 105), 右下角约 (625, 470)
# 用 3x3 网格采样
MAP_LEFT = 100
MAP_TOP = 150
MAP_RIGHT = 580
MAP_BOTTOM = 430

VK_TAB = 0x09

def check_map_open(img_path):
    """简单检测大地图是否打开：检查面板标题区域像素颜色"""
    img = Image.open(img_path)
    # 大地图标题 "长安城" 在客户区约 (300, 90) 处
    # 如果大地图打开，该区域有深色标题栏背景
    # 如果没打开，是普通游戏场景
    # 检查 (300, 90) 到 (400, 100) 区域的平均亮度
    region = img.crop((250, 85, 450, 100))
    pixels = list(region.getdata())
    avg_r = sum(p[0] for p in pixels) / len(pixels)
    avg_g = sum(p[1] for p in pixels) / len(pixels)
    avg_b = sum(p[2] for p in pixels) / len(pixels)
    avg_brightness = (avg_r + avg_g + avg_b) / 3
    print(f"  标题区域平均亮度: {avg_brightness:.1f} (R={avg_r:.0f} G={avg_g:.0f} B={avg_b:.0f})")
    # 大地图标题栏通常较暗(褐色/深色)，亮度<120；游戏场景通常更亮
    return avg_brightness < 140


def main():
    if not ctypes.windll.shell32.IsUserAnAdmin():
        print("请以管理员身份运行！")
        sys.exit(1)

    hwnd, title = find_game_window()
    if not hwnd:
        print("未找到梦幻西游窗口")
        sys.exit(1)
    print(f"窗口: {title}")

    os.makedirs("data/calibrate", exist_ok=True)

    user32.SetForegroundWindow(hwnd)
    time.sleep(0.5)

    # Step 0: 先截图看当前状态
    print("\n--- Step 0: 截图检查当前状态 ---")
    capture_window(hwnd, "data/calibrate/step0_before.jpg")

    # 打开大地图
    print("\n--- 按 Tab 打开大地图 ---")
    key_press(hwnd, VK_TAB, delay=2.0)

    # 验证大地图是否打开
    verify_path = "data/calibrate/step1_after_tab.jpg"
    capture_window(hwnd, verify_path)
    if not check_map_open(verify_path):
        print("  大地图似乎没有打开，可能之前已经打开被Tab关掉了")
        print("  再按一次 Tab...")
        key_press(hwnd, VK_TAB, delay=2.0)
        capture_window(hwnd, "data/calibrate/step1_after_tab2.jpg")
    else:
        print("  大地图已打开 OK")

    # 3x3 网格采样
    cols = 3
    rows = 3
    idx = 0
    for r in range(rows):
        for c in range(cols):
            cx = MAP_LEFT + int(c * (MAP_RIGHT - MAP_LEFT) / (cols - 1))
            cy = MAP_TOP + int(r * (MAP_BOTTOM - MAP_TOP) / (rows - 1))

            print(f"\n  Point {idx}: 移动鼠标到客户区 ({cx}, {cy})")
            move_mouse(hwnd, cx, cy)
            time.sleep(1.5)  # 等待坐标显示更新（增加等待时间）

            path = capture_window(hwnd, f"data/calibrate/point_{idx}_{cx}_{cy}.jpg")
            print(f"  截图: {path}")
            idx += 1

    # 关闭大地图
    print("\n--- 按 Tab 关闭大地图 ---")
    key_press(hwnd, VK_TAB, delay=0.5)

    print(f"\n完成！共 {idx} 个校准点截图保存在 data/calibrate/")
    print("请查看截图中鼠标位置对应的游戏坐标，用于建立映射。")


if __name__ == "__main__":
    main()
