"""
精确点击 NPC — 激活游戏 → 点击指定坐标 → 等待 → 截图
用法: python tools/click_npc_now.py <client_x> <client_y>
"""
import ctypes
import ctypes.wintypes as wintypes
import sys, os, time
import numpy as np

def is_admin():
    try: return ctypes.windll.shell32.IsUserAnAdmin()
    except: return False

def run_as_admin():
    script = os.path.abspath(sys.argv[0])
    params = ' '.join(f'"{a}"' if ' ' in a else a for a in sys.argv[1:])
    ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, f'"{script}" {params}', None, 1)
    sys.exit(0)

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]
class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]
class INPUT(ctypes.Structure):
    _anonymous_ = ("_u",)
    _fields_ = [("type", wintypes.DWORD), ("_u", _U)]

def find_game():
    result = []
    CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if '梦幻' in buf.value and 'ONLINE' in buf.value:
                result.append(hwnd)
        return True
    user32.EnumWindows(CB(cb), 0)
    return result[0] if result else None

def click_client(hwnd, cx, cy):
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    tx, ty = pt.x + cx, pt.y + cy
    sw = user32.GetSystemMetrics(0)
    sh = user32.GetSystemMetrics(1)

    # 当前鼠标位置
    cur = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(cur))
    sx, sy = cur.x, cur.y

    # 拟人贝塞尔移动
    dist = ((tx-sx)**2 + (ty-sy)**2)**0.5
    n = max(10, int(dist / 6))
    mx = (sx+tx)/2 + np.random.normal(0, dist*0.05)
    my = (sy+ty)/2 + np.random.normal(0, dist*0.05)
    dur = max(0.06, dist / 1300)

    for i in range(n+1):
        t = i / n
        x = (1-t)**2*sx + 2*(1-t)*t*mx + t**2*tx + np.random.normal(0, 0.3)
        y = (1-t)**2*sy + 2*(1-t)*t*my + t**2*ty + np.random.normal(0, 0.3)
        ax, ay = int(x*65535/sw), int(y*65535/sh)
        inp = INPUT(type=INPUT_MOUSE)
        inp.mi = MOUSEINPUT(dx=ax, dy=ay, mouseData=0,
                             dwFlags=MOUSEEVENTF_MOVE|MOUSEEVENTF_ABSOLUTE,
                             time=0, dwExtraInfo=None)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        spd = 1.0 - np.sin(t * np.pi)
        time.sleep((dur/n) * (spd+0.3) * np.random.uniform(0.9, 1.1))

    time.sleep(np.random.uniform(0.05, 0.12))
    # 按下
    d = INPUT(type=INPUT_MOUSE)
    d.mi = MOUSEINPUT(dx=0,dy=0,mouseData=0,dwFlags=MOUSEEVENTF_LEFTDOWN,time=0,dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(d), ctypes.sizeof(INPUT))
    time.sleep(max(0.03, min(0.18, np.random.normal(0.07, 0.02))))
    # 释放
    u = INPUT(type=INPUT_MOUSE)
    u.mi = MOUSEINPUT(dx=0,dy=0,mouseData=0,dwFlags=MOUSEEVENTF_LEFTUP,time=0,dwExtraInfo=None)
    user32.SendInput(1, ctypes.byref(u), ctypes.sizeof(INPUT))

def screenshot(hwnd, name):
    import mss, mss.tools
    cr = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(cr))
    pt = wintypes.POINT(0,0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    with mss.mss() as sct:
        img = sct.grab({'left':pt.x,'top':pt.y,'width':cr.right,'height':cr.bottom})
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'screenshots')
        os.makedirs(out, exist_ok=True)
        p = os.path.join(out, f'{name}.png')
        mss.tools.to_png(img.rgb, img.size, output=p)
        return p

def main():
    if not is_admin():
        run_as_admin(); return
    cx = int(sys.argv[1]) if len(sys.argv) > 1 else 80
    cy = int(sys.argv[2]) if len(sys.argv) > 2 else 350
    hwnd = find_game()
    if not hwnd:
        print("未找到窗口"); input(); return
    console = kernel32.GetConsoleWindow()
    if console: user32.ShowWindow(console, 0)
    time.sleep(0.3)
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.8)

    # 点击前截图
    screenshot(hwnd, "click_before")
    # 点击
    click_client(hwnd, cx, cy)
    # 等待反应
    time.sleep(1.5)
    # 点击后截图
    p = screenshot(hwnd, "click_after")

    if console: user32.ShowWindow(console, 5)
    result_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                'screenshots', 'last_result.txt')
    with open(result_path, 'w', encoding='utf-8') as f:
        f.write(f"OK: clicked ({cx},{cy})\n{p}")
    print(f"clicked ({cx},{cy})")
    input("按回车退出...")

if __name__ == "__main__":
    main()
