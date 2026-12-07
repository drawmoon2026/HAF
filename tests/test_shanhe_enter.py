"""
山河画境进入测试脚本
用途: 从长安城任意位置 → 打开大地图 → 移动到女娲精魄 → 点击NPC → 进入山河画境

必须以管理员权限运行:
  1. 右键 cmd → 以管理员身份运行
  2. cd D:\project\HAF
  3. python tests/test_shanhe_enter.py

前提:
  - 梦幻西游窗口已打开且角色在长安城
  - 窗口大小 812x663
"""

import ctypes
import ctypes.wintypes as wt
import time
import sys
import struct
from PIL import Image


# ============================================================
# Win32 输入工具
# ============================================================

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_KEYUP = 0x0002


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", INPUT_UNION)]


user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

SM_CXSCREEN = 0
SM_CYSCREEN = 1
screen_w = user32.GetSystemMetrics(SM_CXSCREEN)
screen_h = user32.GetSystemMetrics(SM_CYSCREEN)


def find_game_window():
    """查找梦幻西游窗口"""
    result = {"hwnd": None}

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
    return result.get("hwnd"), result.get("title", "")


def get_window_client_origin(hwnd):
    """获取窗口客户区在屏幕上的左上角坐标"""
    pt = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y


def click(hwnd, client_x, client_y, delay=0.3):
    """在窗口客户区坐标处点击"""
    ox, oy = get_window_client_origin(hwnd)
    abs_x = ox + client_x
    abs_y = oy + client_y

    # 转为绝对坐标 (0~65535)
    nx = int(abs_x * 65535 / screen_w)
    ny = int(abs_y * 65535 / screen_h)

    # 移动
    inp_move = INPUT()
    inp_move.type = INPUT_MOUSE
    inp_move.union.mi.dx = nx
    inp_move.union.mi.dy = ny
    inp_move.union.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE
    user32.SendInput(1, ctypes.byref(inp_move), ctypes.sizeof(INPUT))
    time.sleep(0.05)

    # 按下
    inp_down = INPUT()
    inp_down.type = INPUT_MOUSE
    inp_down.union.mi.dx = nx
    inp_down.union.mi.dy = ny
    inp_down.union.mi.dwFlags = MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_ABSOLUTE
    user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))
    time.sleep(0.05)

    # 抬起
    inp_up = INPUT()
    inp_up.type = INPUT_MOUSE
    inp_up.union.mi.dx = nx
    inp_up.union.mi.dy = ny
    inp_up.union.mi.dwFlags = MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE
    user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))

    print(f"  Click: client({client_x}, {client_y}) → screen({abs_x}, {abs_y})")
    time.sleep(delay)


def key_press(hwnd, vk_code, delay=0.3):
    """按键"""
    # 先确保游戏窗口在前台
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.1)

    inp_down = INPUT()
    inp_down.type = INPUT_KEYBOARD
    inp_down.union.ki.wVk = vk_code
    user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))
    time.sleep(0.05)

    inp_up = INPUT()
    inp_up.type = INPUT_KEYBOARD
    inp_up.union.ki.wVk = vk_code
    inp_up.union.ki.dwFlags = KEYEVENTF_KEYUP
    user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))

    print(f"  Key: VK=0x{vk_code:02X}")
    time.sleep(delay)


def type_text(hwnd, text, delay=0.05):
    """逐字符输入文本（用 SendInput 模拟键盘）"""
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.1)
    for ch in text:
        # 用 VkKeyScanW 获取虚拟键码
        vk_result = user32.VkKeyScanW(ord(ch))
        vk = vk_result & 0xFF
        shift = (vk_result >> 8) & 0x01

        if shift:
            inp = INPUT()
            inp.type = INPUT_KEYBOARD
            inp.union.ki.wVk = 0x10  # VK_SHIFT
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

        inp_down = INPUT()
        inp_down.type = INPUT_KEYBOARD
        inp_down.union.ki.wVk = vk
        user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))
        time.sleep(0.02)

        inp_up = INPUT()
        inp_up.type = INPUT_KEYBOARD
        inp_up.union.ki.wVk = vk
        inp_up.union.ki.dwFlags = KEYEVENTF_KEYUP
        user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))

        if shift:
            inp = INPUT()
            inp.type = INPUT_KEYBOARD
            inp.union.ki.wVk = 0x10
            inp.union.ki.dwFlags = KEYEVENTF_KEYUP
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

        time.sleep(delay)
    print(f"  Typed: '{text}'")


def capture_window(hwnd, save_path="data/test_capture.jpg"):
    """截取窗口画面"""
    rect = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    w, h = rect.right, rect.bottom

    hdc = user32.GetDC(hwnd)
    memdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(memdc, bmp)

    # PrintWindow with PW_CLIENTONLY | PW_RENDERFULLCONTENT
    PW_CLIENTONLY = 1
    PW_RENDERFULLCONTENT = 2
    user32.PrintWindow(hwnd, memdc, PW_CLIENTONLY | PW_RENDERFULLCONTENT)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
            ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
            ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
            ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
            ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
            ("biClrImportant", ctypes.c_uint32),
        ]

    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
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
# 大地图坐标映射
# ============================================================

# 实测校准数据 (test_map_calibrate.py 2026-03-13)
# 4组有效标定点:
#   像素(340, 290) → 游戏[231, 218]
#   像素(580, 290) → 游戏[531, 218]
#   像素(340, 430) → 游戏[231,  84]
#   像素(580, 430) → 游戏[531,  84]
#
# X方向: (531-231)/(580-340) = 300/240 = 1.25 game_coord/px
# Y方向: (84-218)/(430-290) = -134/140 = -0.957 game_coord/px (Y轴反向)
#
# 参考点: 像素(340, 290) ↔ 游戏[231, 218]

# 参考像素点
REF_PX_X, REF_PX_Y = 340, 290
# 对应的游戏坐标
REF_GAME_X, REF_GAME_Y = 231, 218
# 比例系数: 游戏坐标 / 像素
GAME_PER_PX_X = 1.25     # game_x 增大 → px_x 增大
GAME_PER_PX_Y = -0.957   # game_y 增大 → px_y 减小（Y轴反向）


def game_coord_to_map_pixel(game_x, game_y):
    """游戏坐标 → 大地图面板上的客户区像素坐标"""
    px = REF_PX_X + (game_x - REF_GAME_X) / GAME_PER_PX_X
    py = REF_PX_Y + (game_y - REF_GAME_Y) / GAME_PER_PX_Y
    return int(px), int(py)


# ============================================================
# 主流程
# ============================================================

VK_TAB = 0x09
VK_ESCAPE = 0x1B
VK_F9 = 0x78

# 女娲精魄 NPC 位置（游戏坐标）
NPC_GAME_X = 153
NPC_GAME_Y = 203


def step_pause(msg, seconds=2):
    print(f"\n{'='*50}")
    print(f"  {msg}")
    print(f"  等待 {seconds} 秒...")
    print(f"{'='*50}")
    time.sleep(seconds)


def main():
    # 检查管理员权限
    if not ctypes.windll.shell32.IsUserAnAdmin():
        print("错误: 请以管理员身份运行此脚本！")
        print("右键 cmd → 以管理员身份运行 → python tests/test_shanhe_enter.py")
        sys.exit(1)

    # 查找游戏窗口
    hwnd, title = find_game_window()
    if not hwnd:
        print("错误: 未找到梦幻西游窗口")
        sys.exit(1)
    print(f"找到游戏窗口: {title}")
    print(f"HWND: {hwnd}")

    # 激活窗口
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.5)

    # ---- Step 1: 截图确认当前状态 ----
    step_pause("Step 1: 截图确认当前状态", 1)
    path = capture_window(hwnd, "data/test_step1_before.jpg")
    print(f"  截图已保存: {path}")

    # ---- Step 2: 打开大地图 (Tab) ----
    step_pause("Step 2: 按 Tab 打开大地图", 1)
    key_press(hwnd, VK_TAB, delay=2.0)

    # 截图确认大地图已打开
    path = capture_window(hwnd, "data/test_step2_map_open.jpg")
    print(f"  截图已保存: {path}")

    # ---- Step 3: 计算目标像素坐标并在地图上点击 ----
    target_px, target_py = game_coord_to_map_pixel(NPC_GAME_X, NPC_GAME_Y)
    print(f"  目标: 游戏坐标 [{NPC_GAME_X}, {NPC_GAME_Y}]")
    print(f"  映射: 面板像素 ({target_px}, {target_py})")

    # 先移动鼠标到目标位置确认坐标显示
    step_pause(f"Step 3a: 移动鼠标到地图 ({target_px}, {target_py}) 确认坐标", 1)
    # 复用 move_mouse 逻辑
    ox, oy = get_window_client_origin(hwnd)
    ax, ay = ox + target_px, oy + target_py
    nx = int(ax * 65535 / screen_w)
    ny = int(ay * 65535 / screen_h)
    inp_move = INPUT()
    inp_move.type = INPUT_MOUSE
    inp_move.union.mi.dx = nx
    inp_move.union.mi.dy = ny
    inp_move.union.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE
    user32.SendInput(1, ctypes.byref(inp_move), ctypes.sizeof(INPUT))
    time.sleep(1.5)  # 等待游戏坐标显示更新

    # 截图确认鼠标位置显示的游戏坐标
    path = capture_window(hwnd, "data/test_step3a_hover.jpg")
    print(f"  截图已保存: {path} (查看地图上显示的坐标是否接近目标)")

    # 点击该位置触发自动寻路
    step_pause("Step 3b: 点击地图触发自动寻路", 0.5)
    click(hwnd, target_px, target_py, delay=0.5)

    # 截图确认
    path = capture_window(hwnd, "data/test_step3b_clicked.jpg")
    print(f"  截图已保存: {path}")

    # ---- Step 4: 关闭大地图 (Tab) ----
    step_pause("Step 4: 关闭大地图", 1)
    key_press(hwnd, VK_TAB, delay=0.5)

    # ---- Step 5: 等待角色移动到目标位置 ----
    step_pause("Step 5: 等待角色移动（10秒）", 10)

    # 截图确认移动后位置
    path = capture_window(hwnd, "data/test_step5_arrived.jpg")
    print(f"  截图已保存: {path}")

    # ---- Step 6: F9 屏蔽其他玩家 ----
    step_pause("Step 6: 按 F9 屏蔽其他玩家", 1)
    key_press(hwnd, VK_F9, delay=0.5)

    # ---- Step 7: 点击女娲精魄 NPC ----
    # 女娲精魄在角色到达后应该在屏幕中央偏上的位置
    # 根据视频 frame_008 (15.7s) 中 NPC 对话框位置推测
    # NPC 大约在客户区 (350, 250) 附近（屏幕中央偏上）
    # 注: 这个坐标是估计值，实际可能需要微调
    step_pause("Step 7: 点击女娲精魄 NPC（屏幕中央区域）", 1)

    # 截图看看NPC在哪
    path = capture_window(hwnd, "data/test_step7_before_click.jpg")
    print(f"  截图已保存: {path}")
    print("  第一轮测试到此结束 — 先看截图确认地图点击和移动是否正确")
    print("  如果位置正确，下一步再点击 NPC")

    print("\n" + "=" * 50)
    print("测试完成！请检查 data/ 目录下的截图:")
    print("  test_step1_before.jpg      - 初始状态")
    print("  test_step2_map_open.jpg    - 大地图打开")
    print("  test_step3_map_click.jpg   - 地图上点击目标")
    print("  test_step5_arrived.jpg     - 移动完成")
    print("  test_step7_before_click.jpg - NPC点击前")
    print("  test_step7_after_click.jpg  - NPC点击后")
    print("=" * 50)


if __name__ == "__main__":
    main()
