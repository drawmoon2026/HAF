"""
游戏输入测试 v3 — 先隐藏自己的控制台窗口再激活游戏
"""
import ctypes
import ctypes.wintypes as wintypes
import time
import sys

KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_KEYUP = 0x0002
SW_HIDE = 0
SW_SHOW = 5
SW_RESTORE = 9

SCAN_CODES = {
    "tab": 0x0F, "esc": 0x01, "enter": 0x1C, "space": 0x39,
    "f1": 0x3B, "f2": 0x3C, "f3": 0x3D, "f4": 0x3E,
    "f5": 0x3F, "f6": 0x40, "f7": 0x41, "f8": 0x42,
    "f9": 0x43, "f10": 0x44, "f11": 0x57, "f12": 0x58,
}

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32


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


def main():
    key_name = sys.argv[1] if len(sys.argv) > 1 else "tab"
    if key_name not in SCAN_CODES:
        print(f"支持: {', '.join(sorted(SCAN_CODES.keys()))}")
        return

    scan = SCAN_CODES[key_name]

    windows = find_game_window()
    if not windows:
        print("未找到梦幻西游窗口")
        return

    hwnd, title = windows[0]
    print(f"目标: {title[:50]}...")

    # 1. 隐藏自己的控制台窗口 — 这样不会争抢焦点
    console_hwnd = kernel32.GetConsoleWindow()
    if console_hwnd:
        user32.ShowWindow(console_hwnd, SW_HIDE)

    # 2. 短暂等待
    time.sleep(0.3)

    # 3. 激活游戏窗口
    user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetForegroundWindow(hwnd)
    time.sleep(1.0)

    # 4. 再次确认焦点
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.5)

    # 5. 发送按键（keybd_event + 扫描码）
    user32.keybd_event(0, scan, KEYEVENTF_SCANCODE, 0)
    time.sleep(0.07)
    user32.keybd_event(0, scan, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, 0)

    time.sleep(0.3)

    # 6. 恢复控制台（方便查看结果）
    if console_hwnd:
        user32.ShowWindow(console_hwnd, SW_SHOW)

    # 验证
    fg = user32.GetForegroundWindow()
    print(f"完成! 焦点={fg}, 游戏={hwnd}, 匹配={fg == hwnd}")


if __name__ == "__main__":
    main()
