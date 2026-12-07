"""
点击坐标记录器 — 采集训练数据 + 校准等轴测参数

功能:
  1. 持续监听鼠标在游戏窗口内的点击位置（屏幕像素）
  2. 同时截图保存
  3. 记录到 CSV（时间, 游戏坐标, 鼠标像素坐标, 截图文件名）
  4. 按 Q 退出

用法: python tools/click_recorder.py
  需要管理员权限（读取鼠标位置时游戏在前台）
"""
import ctypes
import ctypes.wintypes as wintypes
import csv
import os
import sys
import time
from datetime import datetime

# ---- 权限 ----
def is_admin():
    try: return ctypes.windll.shell32.IsUserAnAdmin()
    except: return False

def run_as_admin():
    script = os.path.abspath(sys.argv[0])
    params = ' '.join(f'"{a}"' if ' ' in a else a for a in sys.argv[1:])
    ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, f'"{script}" {params}', None, 1)
    sys.exit(0)

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# 鼠标按键状态检测
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
VK_Q = 0x51

def find_game():
    result = []
    CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if '梦幻' in buf.value and 'ONLINE' in buf.value:
                result.append((hwnd, buf.value))
        return True
    user32.EnumWindows(CB(cb), 0)
    return result[0] if result else (None, None)


def get_client_origin(hwnd):
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    cr = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(cr))
    return pt.x, pt.y, cr.right, cr.bottom


def screen_to_client(hwnd, sx, sy):
    """屏幕坐标 → 客户区坐标"""
    ox, oy, w, h = get_client_origin(hwnd)
    cx = sx - ox
    cy = sy - oy
    return cx, cy, (0 <= cx < w and 0 <= cy < h)


def screenshot_with_coords(hwnd, name):
    """截图并自动 OCR 读取游戏坐标"""
    import mss, mss.tools
    import numpy as np
    import re

    ox, oy, w, h = get_client_origin(hwnd)
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'recorder_data')
    os.makedirs(out_dir, exist_ok=True)

    with mss.mss() as sct:
        mon = {'left': ox, 'top': oy, 'width': w, 'height': h}
        img = sct.grab(mon)
        path = os.path.join(out_dir, f'{name}.png')
        mss.tools.to_png(img.rgb, img.size, output=path)

        # 裁剪坐标区域（左上角 ~18% 宽, 4%~12% 高）
        coord_mon = {
            'left': ox,
            'top': oy + int(h * 0.04),
            'width': int(w * 0.20),
            'height': int(h * 0.08),
        }
        coord_img = sct.grab(coord_mon)
        coord_path = os.path.join(out_dir, f'{name}_coord.png')
        mss.tools.to_png(coord_img.rgb, coord_img.size, output=coord_path)

    # 尝试 OCR 读取坐标
    scene_name, gx, gy = "", 0, 0
    try:
        import cv2
        coord_cv = cv2.imread(coord_path)
        if coord_cv is not None:
            # 转灰度 + 二值化增强文字
            gray = cv2.cvtColor(coord_cv, cv2.COLOR_BGR2GRAY)
            _, binary = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY)
            ocr_path = os.path.join(out_dir, f'{name}_ocr.png')
            cv2.imwrite(ocr_path, binary)

            # 尝试用 pytesseract OCR
            try:
                import pytesseract
                text = pytesseract.image_to_string(binary, lang='chi_sim+eng')
                # 匹配 长安城[151, 203] 或 长安城(151, 203)
                m = re.search(r'([\u4e00-\u9fff]+)\s*[\[\(]\s*(\d+)\s*[,，]\s*(\d+)\s*[\]\)]', text)
                if m:
                    scene_name = m.group(1)
                    gx, gy = int(m.group(2)), int(m.group(3))
            except ImportError:
                pass  # pytesseract 未安装，后续手动输入
    except Exception:
        pass

    return path, scene_name, gx, gy


def is_key_pressed(vk):
    return user32.GetAsyncKeyState(vk) & 0x8000 != 0


def main():
    if not is_admin():
        print("请求管理员权限...")
        run_as_admin()
        return

    hwnd, title = find_game()
    if not hwnd:
        print("未找到梦幻西游窗口")
        input("按回车退出...")
        return

    print(f"游戏窗口: {title}")
    print()
    print("=" * 60)
    print("操作说明:")
    print("  1. 切换到游戏窗口")
    print("  2. 在游戏中点击任意位置")
    print("  3. 本工具自动记录: 鼠标像素坐标 + 截图")
    print("  4. 每次记录后请手动输入当前游戏坐标和NPC信息")
    print("  5. 按 Ctrl+C 退出")
    print("=" * 60)
    print()

    # CSV 记录
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'recorder_data')
    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, 'click_records.csv')

    # 如果文件不存在，写表头
    write_header = not os.path.exists(csv_path)
    csv_file = open(csv_path, 'a', newline='', encoding='utf-8')
    writer = csv.writer(csv_file)
    if write_header:
        writer.writerow([
            'timestamp', 'screenshot',
            'click_client_x', 'click_client_y',
            'player_game_x', 'player_game_y',
            'npc_name', 'npc_game_x', 'npc_game_y',
            'note'
        ])
        csv_file.flush()

    record_count = 0
    prev_lbutton = False

    print("等待鼠标点击... (在游戏中点击)")
    print()

    try:
        while True:
            # 检查左键状态（边沿检测：按下瞬间触发）
            lbutton_now = is_key_pressed(VK_LBUTTON)
            if lbutton_now and not prev_lbutton:
                # 获取鼠标位置
                pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                cx, cy, in_window = screen_to_client(hwnd, pt.x, pt.y)

                if in_window:
                    record_count += 1
                    ts = datetime.now().strftime('%H%M%S_%f')[:10]
                    fname = f'click_{record_count:03d}_{ts}'

                    # 截图 + 自动读取坐标
                    img_path, scene, auto_gx, auto_gy = screenshot_with_coords(hwnd, fname)

                    print(f"--- 记录 #{record_count} ---")
                    print(f"  鼠标点击(客户区): ({cx}, {cy})")
                    if auto_gx > 0:
                        print(f"  自动识别坐标: {scene}[{auto_gx}, {auto_gy}]")
                    print(f"  截图: {os.path.basename(img_path)}")
                    print()

                    # 交互式补充/修正
                    try:
                        if auto_gx > 0:
                            confirm = input(f"  玩家坐标 {auto_gx},{auto_gy} 正确? (回车确认 / 输入修正 x,y): ").strip()
                            if confirm and ',' in confirm:
                                parts = confirm.split(',')
                                auto_gx, auto_gy = int(parts[0].strip()), int(parts[1].strip())
                        else:
                            game_input = input("  输入玩家坐标 (x,y 如 152,197 | 回车跳过): ").strip()
                            if game_input and ',' in game_input:
                                parts = game_input.split(',')
                                auto_gx, auto_gy = int(parts[0].strip()), int(parts[1].strip())

                        npc_input = input("  NPC信息 (名字,x,y 如 女娲精魄,151,203 | 回车跳过): ").strip()
                        npc_name, nx, ny = "", 0, 0
                        if npc_input and ',' in npc_input:
                            parts = npc_input.split(',')
                            npc_name = parts[0].strip()
                            if len(parts) >= 3:
                                nx, ny = int(parts[1].strip()), int(parts[2].strip())

                        note = input("  备注 (回车跳过): ").strip()

                    except EOFError:
                        npc_name, nx, ny = "", 0, 0
                        note = ""

                    # 写入 CSV
                    writer.writerow([
                        datetime.now().isoformat(),
                        os.path.basename(img_path),
                        cx, cy,
                        auto_gx, auto_gy,
                        npc_name, nx, ny,
                        note
                    ])
                    csv_file.flush()

                    print(f"  -> 已记录 (玩家:{auto_gx},{auto_gy} 点击:{cx},{cy})")
                    print()
                    print("继续点击... (Ctrl+C 退出)")
                    print()

            prev_lbutton = lbutton_now
            time.sleep(0.02)  # 50Hz 轮询

    except KeyboardInterrupt:
        pass
    finally:
        csv_file.close()

    print(f"\n记录完成: {record_count} 条 -> {csv_path}")
    input("按回车退出...")


if __name__ == "__main__":
    main()
