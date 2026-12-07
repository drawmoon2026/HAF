"""
NPC 点击测试脚本
角色已在女娲精魄附近，尝试点击 NPC

必须以管理员权限运行。
"""

import ctypes
import ctypes.wintypes as wt
import time
import sys
from PIL import Image


# ============================================================
# Win32 工具（复用 test_shanhe_enter.py）
# ============================================================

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


def click(hwnd, cx, cy, delay=0.3):
    ox, oy = get_client_origin(hwnd)
    ax, ay = ox + cx, oy + cy
    nx = int(ax * 65535 / screen_w)
    ny = int(ay * 65535 / screen_h)
    # move
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.union.mi.dx = nx
    inp.union.mi.dy = ny
    inp.union.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    time.sleep(0.05)
    # down
    inp2 = INPUT()
    inp2.type = INPUT_MOUSE
    inp2.union.mi.dx = nx
    inp2.union.mi.dy = ny
    inp2.union.mi.dwFlags = MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_ABSOLUTE
    user32.SendInput(1, ctypes.byref(inp2), ctypes.sizeof(INPUT))
    time.sleep(0.05)
    # up
    inp3 = INPUT()
    inp3.type = INPUT_MOUSE
    inp3.union.mi.dx = nx
    inp3.union.mi.dy = ny
    inp3.union.mi.dwFlags = MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE
    user32.SendInput(1, ctypes.byref(inp3), ctypes.sizeof(INPUT))
    print(f"  Click: client({cx}, {cy}) -> screen({ax}, {ay})")
    time.sleep(delay)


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
# 主流程：先再次导航到更精确的位置，然后尝试点击NPC
# ============================================================

# 坐标映射（实测校准）
REF_PX_X, REF_PX_Y = 340, 290
REF_GAME_X, REF_GAME_Y = 231, 218
GAME_PER_PX_X = 1.25
GAME_PER_PX_Y = -0.957

def game_to_pixel(gx, gy):
    px = REF_PX_X + (gx - REF_GAME_X) / GAME_PER_PX_X
    py = REF_PX_Y + (gy - REF_GAME_Y) / GAME_PER_PX_Y
    return int(px), int(py)


VK_TAB = 0x09

def main():
    if not ctypes.windll.shell32.IsUserAnAdmin():
        print("need admin")
        sys.exit(1)

    hwnd, title = find_game_window()
    if not hwnd:
        print("no game window")
        sys.exit(1)
    print(f"Window: {title}")

    user32.SetForegroundWindow(hwnd)
    time.sleep(0.5)

    # Step 1: 截图看当前位置
    print("\n--- Step 1: current state ---")
    capture_window(hwnd, "data/npc_step1_before.jpg")

    # Step 2: 打开大地图，再次精确点击 [153, 203]
    print("\n--- Step 2: open map and click [153, 203] ---")
    key_press(hwnd, VK_TAB, delay=2.0)
    capture_window(hwnd, "data/npc_step2_map.jpg")

    px, py = game_to_pixel(153, 203)
    print(f"  Target pixel: ({px}, {py})")
    click(hwnd, px, py, delay=1.0)
    capture_window(hwnd, "data/npc_step2_clicked.jpg")

    # 关闭地图
    key_press(hwnd, VK_TAB, delay=0.5)

    # Step 3: 等待移动
    print("\n--- Step 3: wait 8s for movement ---")
    time.sleep(8)
    capture_window(hwnd, "data/npc_step3_arrived.jpg")

    # Step 4: 尝试点击场景中的NPC
    # 女娲精魄NPC在场景中偏屏幕中央的位置
    # 游戏角色通常在屏幕中央偏下
    # NPC如果在坐标[153,203]附近，角色到达后NPC应在屏幕中偏上区域
    # 尝试几个可能的点击位置
    print("\n--- Step 4: try clicking NPC at multiple positions ---")

    # 常见NPC位置：屏幕中央偏上和偏左
    npc_candidates = [
        (350, 280),  # 屏幕中央
        (300, 250),  # 中央偏左偏上
        (400, 300),  # 中央偏右
        (350, 250),  # 中央偏上
        (250, 300),  # 偏左
    ]

    for i, (cx, cy) in enumerate(npc_candidates):
        print(f"\n  Attempt {i}: click ({cx}, {cy})")
        click(hwnd, cx, cy, delay=1.5)
        path = capture_window(hwnd, f"data/npc_step4_attempt_{i}.jpg")
        print(f"  Screenshot: {path}")

    print("\nDone! Check data/npc_step*.jpg")


if __name__ == "__main__":
    main()
