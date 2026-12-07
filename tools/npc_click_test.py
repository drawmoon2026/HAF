"""
NPC 点击测试 — 完整流程:
  1. 隐藏控制台 → 截图（识别当前状态）
  2. F9 屏蔽其他玩家
  3. 点击 NPC（女娲精魄）
  4. 截图验证结果

用法: python tools/npc_click_test.py [npc_x] [npc_y]
  如果不传坐标，会先截图让你确认 NPC 位置
"""
import ctypes
import ctypes.wintypes as wintypes
import sys
import os
import time

import numpy as np

# ---- 权限检查 ----
def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except:
        return False

def run_as_admin():
    script = os.path.abspath(sys.argv[0])
    params = ' '.join(f'"{a}"' if ' ' in a else a for a in sys.argv[1:])
    ret = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, f'"{script}" {params}', None, 1
    )
    if ret <= 32:
        print(f"提权失败 (错误码={ret})")
    sys.exit(0)

# ---- Win32 ----
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_KEYUP = 0x0002

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

class INPUT(ctypes.Structure):
    _anonymous_ = ("_u",)
    _fields_ = [("type", wintypes.DWORD), ("_u", _INPUT_UNION)]


def find_game():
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
    return result[0] if result else (None, None)


def get_client_origin(hwnd):
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    cr = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(cr))
    return pt.x, pt.y, cr.right, cr.bottom


def hide_console():
    console = kernel32.GetConsoleWindow()
    if console:
        user32.ShowWindow(console, 0)
    return console


def show_console(console):
    if console:
        user32.ShowWindow(console, 5)


def activate_game(hwnd):
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.5)


def screenshot(hwnd, name):
    import mss, mss.tools
    ox, oy, w, h = get_client_origin(hwnd)
    with mss.mss() as sct:
        mon = {'left': ox, 'top': oy, 'width': w, 'height': h}
        img = sct.grab(mon)
        out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'screenshots')
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f'{name}.png')
        mss.tools.to_png(img.rgb, img.size, output=path)
        return path


def send_key(scan_code):
    """拟人化按键"""
    user32.keybd_event(0, scan_code, KEYEVENTF_SCANCODE, 0)
    hold = max(0.04, min(0.25, np.random.normal(0.10, 0.03)))
    time.sleep(hold)
    user32.keybd_event(0, scan_code, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, 0)


def move_mouse_human(hwnd, cx, cy):
    """拟人化鼠标移动到游戏客户区坐标"""
    ox, oy, _, _ = get_client_origin(hwnd)
    target_sx = ox + cx
    target_sy = oy + cy
    sw = user32.GetSystemMetrics(0)
    sh = user32.GetSystemMetrics(1)

    # 获取当前鼠标位置
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    start_x, start_y = pt.x, pt.y

    # 生成简单贝塞尔曲线
    dist = ((target_sx - start_x)**2 + (target_sy - start_y)**2) ** 0.5
    n_points = max(15, int(dist / 5))

    # 控制点（轻微弧度）
    mid_x = (start_x + target_sx) / 2 + np.random.normal(0, dist * 0.08)
    mid_y = (start_y + target_sy) / 2 + np.random.normal(0, dist * 0.08)

    duration = max(0.1, dist / 1200)

    for i in range(n_points + 1):
        t = i / n_points
        # 二次贝塞尔
        x = (1-t)**2 * start_x + 2*(1-t)*t * mid_x + t**2 * target_sx
        y = (1-t)**2 * start_y + 2*(1-t)*t * mid_y + t**2 * target_sy
        # 加微量抖动
        x += np.random.normal(0, 0.5)
        y += np.random.normal(0, 0.5)

        ax = int(x * 65535 / sw)
        ay = int(y * 65535 / sh)
        inp = INPUT(type=INPUT_MOUSE)
        inp.mi = MOUSEINPUT(dx=ax, dy=ay, mouseData=0,
                             dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE,
                             time=0, dwExtraInfo=None)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

        # ease-in-out 速度
        speed_factor = 1.0 - np.sin(t * np.pi)  # 两端慢中间快
        interval = (duration / n_points) * (speed_factor + 0.3) * np.random.uniform(0.9, 1.1)
        time.sleep(interval)


def click_at(hwnd, cx, cy):
    """拟人化点击（移动 + 按下 + 释放）"""
    move_mouse_human(hwnd, cx, cy)

    # 到达后短暂停顿（瞄准）
    time.sleep(np.random.uniform(0.05, 0.15))

    # 按下
    inp_down = INPUT(type=INPUT_MOUSE)
    inp_down.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0,
                              dwFlags=MOUSEEVENTF_LEFTDOWN,
                              time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))

    # 按住（拟人）
    hold = max(0.03, min(0.18, np.random.normal(0.07, 0.02)))
    time.sleep(hold)

    # 释放
    inp_up = INPUT(type=INPUT_MOUSE)
    inp_up.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0,
                            dwFlags=MOUSEEVENTF_LEFTUP,
                            time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))


def write_result(msg):
    result_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                'screenshots', 'last_result.txt')
    os.makedirs(os.path.dirname(result_path), exist_ok=True)
    with open(result_path, 'w', encoding='utf-8') as f:
        f.write(msg)


def main():
    if not is_admin():
        print("请求管理员权限...")
        run_as_admin()
        return

    hwnd, title = find_game()
    if not hwnd:
        write_result("ERROR: 未找到梦幻西游窗口")
        input("按回车退出...")
        return

    # 解析参数
    npc_x = int(sys.argv[1]) if len(sys.argv) > 1 else None
    npc_y = int(sys.argv[2]) if len(sys.argv) > 2 else None

    console = hide_console()
    time.sleep(0.3)
    activate_game(hwnd)
    time.sleep(0.5)

    # Step 1: 截图当前状态
    path1 = screenshot(hwnd, "npc_step1_before")

    if npc_x is None or npc_y is None:
        # 仅截图模式
        show_console(console)
        write_result(f"OK: screenshot only → {path1}\n请查看截图确认 NPC 位置后重新运行并传入坐标")
        input("按回车退出...")
        return

    # Step 2: F9 屏蔽其他玩家
    SCAN_F9 = 0x43
    send_key(SCAN_F9)
    time.sleep(np.random.uniform(0.3, 0.6))

    path2 = screenshot(hwnd, "npc_step2_after_f9")

    # Step 3: 拟人化点击 NPC
    # NPC 标记在头顶，实际点击身体位置（偏移 +15px）
    click_y = npc_y + 15
    click_at(hwnd, npc_x, click_y)

    # Step 4: 等待对话框弹出
    time.sleep(np.random.uniform(0.8, 1.5))

    path3 = screenshot(hwnd, "npc_step3_after_click")

    show_console(console)
    write_result(f"OK: NPC click done\n  1. {path1}\n  2. {path2}\n  3. {path3}")
    input("按回车退出...")


if __name__ == "__main__":
    main()
