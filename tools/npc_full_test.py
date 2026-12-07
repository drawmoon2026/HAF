"""
完整 NPC 点击测试 — 一次 UAC 提权完成全部操作
流程: 激活游戏 → 点击地面走向NPC → 等待到达 → F9屏蔽玩家 → 点击NPC → 截图验证

用法: python tools/npc_full_test.py
"""
import ctypes
import ctypes.wintypes as wintypes
import sys
import os
import time

import numpy as np

# ---- 权限 ----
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
    sys.exit(0)

# ---- Win32 ----
INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_KEYUP = 0x0002
SCAN_F9 = 0x43

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]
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


def screenshot(hwnd, name):
    import mss, mss.tools
    ox, oy, w, h = get_client_origin(hwnd)
    with mss.mss() as sct:
        mon = {'left': ox, 'top': oy, 'width': w, 'height': h}
        img = sct.grab(mon)
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'screenshots')
        os.makedirs(out, exist_ok=True)
        path = os.path.join(out, f'{name}.png')
        mss.tools.to_png(img.rgb, img.size, output=path)
        return path


def send_key(scan_code):
    user32.keybd_event(0, scan_code, KEYEVENTF_SCANCODE, 0)
    hold = max(0.04, min(0.25, np.random.normal(0.10, 0.03)))
    time.sleep(hold)
    user32.keybd_event(0, scan_code, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, 0)


def move_mouse(hwnd, cx, cy):
    """拟人化鼠标移动到客户区坐标"""
    ox, oy, _, _ = get_client_origin(hwnd)
    tx, ty = ox + cx, oy + cy
    sw = user32.GetSystemMetrics(0)
    sh = user32.GetSystemMetrics(1)

    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    sx, sy = pt.x, pt.y

    dist = ((tx - sx)**2 + (ty - sy)**2) ** 0.5
    n = max(12, int(dist / 6))
    mid_x = (sx + tx) / 2 + np.random.normal(0, dist * 0.06)
    mid_y = (sy + ty) / 2 + np.random.normal(0, dist * 0.06)
    duration = max(0.08, dist / 1200)

    for i in range(n + 1):
        t = i / n
        x = (1-t)**2 * sx + 2*(1-t)*t * mid_x + t**2 * tx
        y = (1-t)**2 * sy + 2*(1-t)*t * mid_y + t**2 * ty
        x += np.random.normal(0, 0.4)
        y += np.random.normal(0, 0.4)
        ax = int(x * 65535 / sw)
        ay = int(y * 65535 / sh)
        inp = INPUT(type=INPUT_MOUSE)
        inp.mi = MOUSEINPUT(dx=ax, dy=ay, mouseData=0,
                             dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE,
                             time=0, dwExtraInfo=None)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        speed = 1.0 - np.sin(t * np.pi)
        time.sleep((duration / n) * (speed + 0.3) * np.random.uniform(0.9, 1.1))


def click(hwnd, cx, cy):
    move_mouse(hwnd, cx, cy)
    time.sleep(np.random.uniform(0.05, 0.12))
    # down
    inp = INPUT(type=INPUT_MOUSE)
    inp.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTDOWN,
                         time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    time.sleep(max(0.03, min(0.18, np.random.normal(0.07, 0.02))))
    # up
    inp2 = INPUT(type=INPUT_MOUSE)
    inp2.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTUP,
                          time=0, dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(inp2), ctypes.sizeof(INPUT))


def log(msg):
    """写日志到文件+打印"""
    print(msg)
    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             'screenshots', 'npc_test_log.txt')
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, 'a', encoding='utf-8') as f:
        f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")


def main():
    if not is_admin():
        print("请求管理员权限...")
        run_as_admin()
        return

    hwnd, title = find_game()
    if not hwnd:
        log("ERROR: 未找到梦幻西游窗口")
        input("按回车退出...")
        return

    log(f"窗口: {title[:50]}")

    # 清空日志
    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             'screenshots', 'npc_test_log.txt')
    open(log_path, 'w').close()

    # 隐藏控制台
    console = kernel32.GetConsoleWindow()
    if console:
        user32.ShowWindow(console, 0)
    time.sleep(0.3)

    # ======== Step 1: 激活游戏 ========
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.8)

    fg = user32.GetForegroundWindow()
    log(f"Step1: 激活游戏 focus={fg == hwnd}")

    p1 = screenshot(hwnd, "npc_1_start")
    log(f"Step1: 截图 {p1}")

    # ======== Step 2: 点击地面往南走 ========
    # 当前 (151,200)，目标 (145,231)，往场景下方点击
    log("Step2: 点击地面走向南方")
    click(hwnd, 350, 430)
    time.sleep(4.0)  # 等角色走

    p2 = screenshot(hwnd, "npc_2_walking")
    log(f"Step2: 走动中截图 {p2}")

    # 再点一次走更远
    click(hwnd, 330, 450)
    time.sleep(4.0)

    p3 = screenshot(hwnd, "npc_3_arrived")
    log(f"Step3: 到达截图 {p3}")

    # ======== Step 4: F9 屏蔽其他玩家 ========
    log("Step4: F9 屏蔽玩家")
    send_key(SCAN_F9)
    time.sleep(np.random.uniform(0.5, 0.8))

    p4 = screenshot(hwnd, "npc_4_after_f9")
    log(f"Step4: F9后截图 {p4}")

    # ======== Step 5: 点击 NPC 女娲精魄 ========
    # NPC 应该在角色附近，场景中央偏位置
    # 先尝试点击场景中心区域（角色到达后 NPC 应该在附近）
    log("Step5: 尝试点击NPC区域")
    # 角色通常在屏幕中央偏上，NPC 可能在角色附近
    # 尝试点击中心偏左的位置
    click(hwnd, 370, 310)
    time.sleep(1.5)

    p5 = screenshot(hwnd, "npc_5_after_click")
    log(f"Step5: 点击后截图 {p5}")

    # 恢复控制台
    if console:
        user32.ShowWindow(console, 5)

    log("=== 测试完成 ===")
    # 写最终结果
    result_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                'screenshots', 'last_result.txt')
    with open(result_path, 'w', encoding='utf-8') as f:
        f.write(f"OK: NPC test done\n{p1}\n{p2}\n{p3}\n{p4}\n{p5}")

    input("按回车退出...")


if __name__ == "__main__":
    main()
