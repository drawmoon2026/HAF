"""
游戏鼠标点击测试 — 使用 SendInput 绝对坐标点击
用法: python tools/game_click_test.py <client_x> <client_y>
  坐标是相对于游戏客户区的坐标（812x663）
"""
import ctypes
import ctypes.wintypes as wintypes
import time
import sys

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG), ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]

class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

class INPUT(ctypes.Structure):
    _anonymous_ = ("_u",)
    _fields_ = [("type", wintypes.DWORD), ("_u", _INPUT_UNION)]


def find_game_window():
    result = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if '梦幻' in buf.value and 'ONLINE' in buf.value:
                result.append((hwnd, buf.value))
        return True
    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return result


def client_to_screen(hwnd, cx, cy):
    """将客户区坐标转为屏幕坐标"""
    pt = wintypes.POINT(cx, cy)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y


def click_at(screen_x, screen_y):
    """在屏幕绝对坐标点击"""
    sw = user32.GetSystemMetrics(0)
    sh = user32.GetSystemMetrics(1)
    ax = int(screen_x * 65535 / sw)
    ay = int(screen_y * 65535 / sh)

    # 移动
    inp_move = INPUT(type=INPUT_MOUSE)
    inp_move.mi = MOUSEINPUT(dx=ax, dy=ay, mouseData=0,
                              dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE,
                              time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp_move), ctypes.sizeof(INPUT))
    time.sleep(0.1)

    # 按下
    inp_down = INPUT(type=INPUT_MOUSE)
    inp_down.mi = MOUSEINPUT(dx=ax, dy=ay, mouseData=0,
                              dwFlags=MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_MOVE,
                              time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))
    time.sleep(0.06)

    # 释放
    inp_up = INPUT(type=INPUT_MOUSE)
    inp_up.mi = MOUSEINPUT(dx=ax, dy=ay, mouseData=0,
                            dwFlags=MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_MOVE,
                            time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))


def main():
    if len(sys.argv) < 3:
        print("用法: python tools/game_click_test.py <client_x> <client_y>")
        return

    cx, cy = int(sys.argv[1]), int(sys.argv[2])

    windows = find_game_window()
    if not windows:
        print("未找到窗口")
        return

    hwnd, title = windows[0]
    print(f"窗口: {title[:50]}...")

    # 隐藏控制台
    console_hwnd = kernel32.GetConsoleWindow()
    if console_hwnd:
        user32.ShowWindow(console_hwnd, 0)  # SW_HIDE

    time.sleep(0.3)

    # 激活游戏
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    time.sleep(1.0)

    # 客户区坐标 → 屏幕坐标
    sx, sy = client_to_screen(hwnd, cx, cy)
    print(f"点击: 客户区({cx},{cy}) → 屏幕({sx},{sy})")

    # 点击
    click_at(sx, sy)
    time.sleep(0.3)

    # 恢复控制台
    if console_hwnd:
        user32.ShowWindow(console_hwnd, 5)

    fg = user32.GetForegroundWindow()
    print(f"完成! 焦点={fg}, 游戏={hwnd}")


if __name__ == "__main__":
    main()
