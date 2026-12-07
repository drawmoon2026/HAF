"""
游戏输入测试脚本
用法: python tools/game_input_test.py --key tab --delay 2
  delay: 激活窗口后等待N秒再发送按键（给窗口切换留时间）
"""
import argparse
import ctypes
import ctypes.wintypes as wintypes
import time
import sys

# ---- Win32 常量 ----
INPUT_KEYBOARD = 1
KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_KEYUP = 0x0002

# 扫描码表（硬件级）
SCAN_CODES = {
    "tab":    0x0F,
    "f1":     0x3B,
    "f2":     0x3C,
    "f3":     0x3D,
    "f4":     0x3E,
    "f5":     0x3F,
    "f6":     0x40,
    "f7":     0x41,
    "f8":     0x42,
    "f9":     0x43,
    "f10":    0x44,
    "f11":    0x57,
    "f12":    0x58,
    "esc":    0x01,
    "enter":  0x1C,
    "space":  0x39,
    "1":      0x02,
    "2":      0x03,
    "3":      0x04,
    "4":      0x05,
    "5":      0x06,
    "w":      0x11,
    "a":      0x1E,
    "s":      0x1F,
    "d":      0x20,
}

# ---- Win32 结构体 ----
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]

class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

class INPUT(ctypes.Structure):
    _anonymous_ = ("_u",)
    _fields_ = [("type", wintypes.DWORD), ("_u", _INPUT_UNION)]


def find_game_window():
    """查找梦幻西游窗口句柄"""
    result = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _):
        if ctypes.windll.user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf, 256)
            title = buf.value
            if '梦幻' in title and 'ONLINE' in title:
                result.append((hwnd, title))
        return True

    ctypes.windll.user32.EnumWindows(WNDENUMPROC(callback), 0)
    return result


def send_scancode(scan_code: int):
    """通过扫描码发送按键（硬件级模拟）"""
    # Key down
    inp_down = INPUT(type=INPUT_KEYBOARD)
    inp_down.ki = KEYBDINPUT(
        wVk=0,  # 不用虚拟键码
        wScan=scan_code,
        dwFlags=KEYEVENTF_SCANCODE,
        time=0,
        dwExtraInfo=None,
    )
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))

    # 按住时间（拟人化）
    time.sleep(0.06 + 0.02 * (time.time() % 1))

    # Key up
    inp_up = INPUT(type=INPUT_KEYBOARD)
    inp_up.ki = KEYBDINPUT(
        wVk=0,
        wScan=scan_code,
        dwFlags=KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP,
        time=0,
        dwExtraInfo=None,
    )
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))


def main():
    parser = argparse.ArgumentParser(description="游戏输入测试")
    parser.add_argument("--key", default="tab", help="按键名称 (tab/f9/enter/...)")
    parser.add_argument("--delay", type=float, default=2.0, help="激活窗口后等待秒数")
    parser.add_argument("--repeat", type=int, default=1, help="重复次数")
    args = parser.parse_args()

    key_name = args.key.lower()
    if key_name not in SCAN_CODES:
        print(f"不支持的按键: {key_name}")
        print(f"支持: {', '.join(sorted(SCAN_CODES.keys()))}")
        sys.exit(1)

    scan_code = SCAN_CODES[key_name]

    # 1. 查找游戏窗口
    windows = find_game_window()
    if not windows:
        print("未找到梦幻西游窗口")
        sys.exit(1)

    hwnd, title = windows[0]
    print(f"找到窗口: {title} (hwnd={hwnd})")

    # 2. 激活窗口
    ctypes.windll.user32.SetForegroundWindow(hwnd)
    print(f"已激活窗口，等待 {args.delay}s ...")
    time.sleep(args.delay)

    # 3. 验证焦点
    fg = ctypes.windll.user32.GetForegroundWindow()
    if fg != hwnd:
        print(f"警告: 当前焦点窗口 ({fg}) 不是游戏窗口 ({hwnd})")
        # 再试一次
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        time.sleep(0.5)

    # 4. 发送按键
    for i in range(args.repeat):
        print(f"发送 {key_name.upper()} (扫描码 0x{scan_code:02X}) [{i+1}/{args.repeat}]")
        send_scancode(scan_code)
        if i < args.repeat - 1:
            time.sleep(0.3)

    print("完成")


if __name__ == "__main__":
    main()
