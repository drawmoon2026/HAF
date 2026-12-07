"""
点击女娲精魄NPC — 简化版
不做地图状态检测，用固定序列: ESC清场 → Tab开 → 点击 → Tab关
"""

import ctypes
import ctypes.wintypes as wt
import time
import sys
import os
from PIL import Image

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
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

def move_mouse(hwnd, cx, cy):
    ox, oy = get_client_origin(hwnd)
    nx = int((ox + cx) * 65535 / screen_w)
    ny = int((oy + cy) * 65535 / screen_h)
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.union.mi.dx = nx
    inp.union.mi.dy = ny
    inp.union.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

def click(hwnd, cx, cy, delay=0.3):
    ox, oy = get_client_origin(hwnd)
    ax, ay = ox + cx, oy + cy
    nx = int(ax * 65535 / screen_w)
    ny = int(ay * 65535 / screen_h)
    for flags in [MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE,
                  MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_ABSOLUTE,
                  MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE]:
        inp = INPUT()
        inp.type = INPUT_MOUSE
        inp.union.mi.dx = nx
        inp.union.mi.dy = ny
        inp.union.mi.dwFlags = flags
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.05)
    print(f"  Click ({cx}, {cy})")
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

VK_ESC = 0x1B
VK_TAB = 0x09
VK_F9 = 0x78

# 大地图坐标映射（实测校准）
REF_PX_X, REF_PX_Y = 340, 290
REF_GAME_X, REF_GAME_Y = 231, 218
GAME_PER_PX_X = 1.25
GAME_PER_PX_Y = -0.957

def game_to_map_pixel(gx, gy):
    px = REF_PX_X + (gx - REF_GAME_X) / GAME_PER_PX_X
    py = REF_PX_Y + (gy - REF_GAME_Y) / GAME_PER_PX_Y
    return int(px), int(py)


def main():
    if not ctypes.windll.shell32.IsUserAnAdmin():
        print("need admin")
        sys.exit(1)

    hwnd, title = find_game_window()
    if not hwnd:
        print("no game window")
        sys.exit(1)
    print(f"Window: {title}")

    os.makedirs("data", exist_ok=True)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.5)

    # === Step 0: 清理所有面板 (ESC不取消寻路，因为当前没有寻路) ===
    print("Step 0: Clear all panels")
    for _ in range(5):
        key_press(hwnd, VK_ESC, delay=0.3)
    time.sleep(0.5)

    # 点击游戏场景中央确保焦点在游戏上
    click(hwnd, 400, 300, delay=0.5)
    time.sleep(0.5)

    # === Step 1: 导航到 [153, 203] ===
    print("\nStep 1: Navigate to [153, 203]")
    # Tab 打开地图 (面板已清理，Tab一定是打开)
    key_press(hwnd, VK_TAB, delay=2.0)
    capture_window(hwnd, "data/nvwa4_map_open.jpg")
    print("  Map should be open (check nvwa4_map_open.jpg)")

    # 点击目标坐标
    px, py = game_to_map_pixel(153, 203)
    print(f"  Click map at ({px}, {py})")
    click(hwnd, px, py, delay=1.5)

    # Tab 关闭地图 (Tab是toggle, 一定是关闭)
    key_press(hwnd, VK_TAB, delay=1.0)
    capture_window(hwnd, "data/nvwa4_map_closed.jpg")
    print("  Map should be closed (check nvwa4_map_closed.jpg)")

    # 等待角色移动
    print("  Waiting 10s for movement...")
    time.sleep(10)

    # === Step 2: F9 屏蔽玩家 + 截图确认到达 ===
    print("\nStep 2: F9 + screenshot")
    key_press(hwnd, VK_F9, delay=1.0)
    move_mouse(hwnd, 750, 50)
    time.sleep(0.5)
    capture_window(hwnd, "data/nvwa4_arrived.jpg")
    print("  Check nvwa4_arrived.jpg for character position")

    # === Step 3: 单次点击NPC ===
    # 角色左边约100px (角色大约在屏幕x=310)
    cx, cy = 210, 370
    print(f"\nStep 3: Click NPC at ({cx}, {cy})")
    click(hwnd, cx, cy, delay=3.0)
    capture_window(hwnd, "data/nvwa4_click_result.jpg")
    print("  Check nvwa4_click_result.jpg")

    # 恢复 F9
    key_press(hwnd, VK_F9, delay=0.5)

    print("\nDone! Check data/nvwa4_*.jpg files")


if __name__ == "__main__":
    main()
