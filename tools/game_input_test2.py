"""
游戏输入测试 v2 — 使用 keybd_event + AttachThreadInput 确保焦点
"""
import ctypes
import ctypes.wintypes as wintypes
import time
import sys

KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_KEYUP = 0x0002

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


def force_foreground(hwnd):
    """强制激活窗口 — 使用 AttachThreadInput 技巧"""
    cur_thread = kernel32.GetCurrentThreadId()
    fg_hwnd = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg_hwnd, None)
    target_thread = user32.GetWindowThreadProcessId(hwnd, None)

    # 附加到前台窗口的线程
    if cur_thread != fg_thread:
        user32.AttachThreadInput(cur_thread, fg_thread, True)
    if cur_thread != target_thread:
        user32.AttachThreadInput(cur_thread, target_thread, True)

    # 多种方法组合激活
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    user32.SetFocus(hwnd)

    # 分离线程
    if cur_thread != fg_thread:
        user32.AttachThreadInput(cur_thread, fg_thread, False)
    if cur_thread != target_thread:
        user32.AttachThreadInput(cur_thread, target_thread, False)


def send_key_keybd_event(scan_code):
    """用 keybd_event 发送扫描码（比 SendInput 更旧/更底层）"""
    # Key down: vk=0, scan=code, flags=SCANCODE
    user32.keybd_event(0, scan_code, KEYEVENTF_SCANCODE, 0)
    time.sleep(0.07)
    # Key up
    user32.keybd_event(0, scan_code, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, 0)


def main():
    key_name = sys.argv[1] if len(sys.argv) > 1 else "tab"
    delay = float(sys.argv[2]) if len(sys.argv) > 2 else 2.0

    if key_name not in SCAN_CODES:
        print(f"支持按键: {', '.join(sorted(SCAN_CODES.keys()))}")
        return

    scan = SCAN_CODES[key_name]
    windows = find_game_window()
    if not windows:
        print("未找到梦幻西游窗口")
        return

    hwnd, title = windows[0]
    print(f"窗口: {title[:40]}... (hwnd={hwnd})")

    # 强制激活
    force_foreground(hwnd)
    print(f"已激活，等待 {delay}s")
    time.sleep(delay)

    # 验证焦点
    fg = user32.GetForegroundWindow()
    print(f"焦点窗口: {fg}, 目标: {hwnd}, 匹配: {fg == hwnd}")

    # 发送
    print(f"keybd_event({key_name.upper()}, scan=0x{scan:02X})")
    send_key_keybd_event(scan)
    print("done")


if __name__ == "__main__":
    main()
