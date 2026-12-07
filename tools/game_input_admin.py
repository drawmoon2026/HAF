"""
游戏输入（管理员提权版）
自动检测权限不足时通过 UAC 提权重新运行自身
用法: python tools/game_input_admin.py <action> [args...]
  按键: python tools/game_input_admin.py key tab
  点击: python tools/game_input_admin.py click 400 300
  截图: python tools/game_input_admin.py screenshot
"""
import ctypes
import ctypes.wintypes as wintypes
import sys
import os
import time

# ---- 权限检查与提权 ----
def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except:
        return False

def run_as_admin():
    """通过 UAC 提权重新运行自身"""
    script = os.path.abspath(sys.argv[0])
    params = ' '.join(f'"{a}"' if ' ' in a else a for a in sys.argv[1:])
    # ShellExecuteW: runas 触发 UAC
    ret = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, f'"{script}" {params}', None, 1
    )
    if ret <= 32:
        print(f"提权失败 (错误码={ret})")
        sys.exit(1)
    sys.exit(0)


# ---- Win32 常量 ----
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_KEYUP = 0x0002

SCAN_CODES = {
    "tab": 0x0F, "esc": 0x01, "enter": 0x1C, "space": 0x39,
    "f1": 0x3B, "f2": 0x3C, "f3": 0x3D, "f4": 0x3E,
    "f5": 0x3F, "f6": 0x40, "f7": 0x41, "f8": 0x42,
    "f9": 0x43, "f10": 0x44, "f11": 0x57, "f12": 0x58,
    "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05, "5": 0x06,
    "w": 0x11, "a": 0x1E, "s": 0x1F, "d": 0x20,
}

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# ---- Win32 结构体 ----
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG), ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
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


def activate_game(hwnd):
    """激活游戏窗口（隐藏控制台 + 强制前台）"""
    console = kernel32.GetConsoleWindow()
    if console:
        user32.ShowWindow(console, 0)  # SW_HIDE
    time.sleep(0.3)
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    time.sleep(1.0)
    # 验证
    fg = user32.GetForegroundWindow()
    return fg == hwnd


def send_key(scan_code):
    """发送扫描码按键（拟人化按键时长）"""
    import numpy as np
    user32.keybd_event(0, scan_code, KEYEVENTF_SCANCODE, 0)
    # 真人按键时长: 正态分布 μ=100ms σ=30ms
    hold = max(0.04, min(0.25, np.random.normal(0.10, 0.03)))
    time.sleep(hold)
    user32.keybd_event(0, scan_code, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, 0)


def send_click(hwnd, client_x, client_y):
    """在游戏客户区坐标点击"""
    pt = wintypes.POINT(client_x, client_y)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    sx, sy = pt.x, pt.y

    sw = user32.GetSystemMetrics(0)
    sh = user32.GetSystemMetrics(1)
    ax = int(sx * 65535 / sw)
    ay = int(sy * 65535 / sh)

    # 移动
    inp = INPUT(type=INPUT_MOUSE)
    inp.mi = MOUSEINPUT(dx=ax, dy=ay, mouseData=0,
                         dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE,
                         time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    time.sleep(0.15)

    # 按下
    inp2 = INPUT(type=INPUT_MOUSE)
    inp2.mi = MOUSEINPUT(dx=ax, dy=ay, mouseData=0,
                          dwFlags=MOUSEEVENTF_LEFTDOWN,
                          time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp2), ctypes.sizeof(INPUT))
    time.sleep(0.06)

    # 释放
    inp3 = INPUT(type=INPUT_MOUSE)
    inp3.mi = MOUSEINPUT(dx=ax, dy=ay, mouseData=0,
                          dwFlags=MOUSEEVENTF_LEFTUP,
                          time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp3), ctypes.sizeof(INPUT))


def take_screenshot(hwnd):
    """截取游戏窗口"""
    try:
        import mss
        import mss.tools
    except ImportError:
        print("需要 mss: pip install mss")
        return

    cr = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(cr))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))

    with mss.mss() as sct:
        mon = {'left': pt.x, 'top': pt.y, 'width': cr.right, 'height': cr.bottom}
        img = sct.grab(mon)
        out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'screenshots')
        os.makedirs(out_dir, exist_ok=True)
        ts = time.strftime('%H%M%S')
        path = os.path.join(out_dir, f'admin_{ts}.png')
        mss.tools.to_png(img.rgb, img.size, output=path)
        print(f"截图: {path}")


def write_result(msg):
    """写结果到文件（因为控制台可能被隐藏）"""
    result_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                'screenshots', 'last_result.txt')
    os.makedirs(os.path.dirname(result_path), exist_ok=True)
    with open(result_path, 'w', encoding='utf-8') as f:
        f.write(msg)
    print(msg)


def main():
    # 权限检查
    if not is_admin():
        print("非管理员，正在请求提权...")
        run_as_admin()
        return

    print(f"管理员权限: {is_admin()}")

    if len(sys.argv) < 2:
        print("用法:")
        print("  按键: python tools/game_input_admin.py key tab")
        print("  点击: python tools/game_input_admin.py click 400 300")
        print("  截图: python tools/game_input_admin.py screenshot")
        input("按回车退出...")
        return

    action = sys.argv[1].lower()

    # 找游戏窗口
    windows = find_game_window()
    if not windows:
        write_result("ERROR: 未找到梦幻西游窗口")
        input("按回车退出...")
        return

    hwnd, title = windows[0]
    print(f"窗口: {title[:50]}... (hwnd={hwnd})")

    if action == "screenshot":
        take_screenshot(hwnd)
        write_result("OK: screenshot taken")
        input("按回车退出...")
        return

    # 激活窗口
    focused = activate_game(hwnd)
    fg = user32.GetForegroundWindow()

    if action == "key":
        key_name = sys.argv[2].lower() if len(sys.argv) > 2 else "tab"
        if key_name not in SCAN_CODES:
            write_result(f"ERROR: 不支持的按键 {key_name}")
            return
        scan = SCAN_CODES[key_name]
        send_key(scan)
        time.sleep(0.5)
        # 截图验证
        take_screenshot(hwnd)
        write_result(f"OK: key {key_name} sent, focus={fg==hwnd}")

    elif action == "click":
        cx = int(sys.argv[2]) if len(sys.argv) > 2 else 400
        cy = int(sys.argv[3]) if len(sys.argv) > 3 else 300
        send_click(hwnd, cx, cy)
        time.sleep(0.5)
        take_screenshot(hwnd)
        write_result(f"OK: click ({cx},{cy}), focus={fg==hwnd}")

    else:
        write_result(f"ERROR: 未知操作 {action}")

    # 恢复控制台
    console = kernel32.GetConsoleWindow()
    if console:
        user32.ShowWindow(console, 5)  # SW_SHOW

    input("按回车退出...")


if __name__ == "__main__":
    main()
