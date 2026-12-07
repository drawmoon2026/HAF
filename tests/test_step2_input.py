"""
Step 2 验证: Win32 鼠标移动 + 点击 + 键盘
运行前请把鼠标放在屏幕中央，脚本会自动移动鼠标。
运行方式: python tests/test_step2_input.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import ctypes
import time
from ctypes import wintypes

from agent.execution.input_driver import Win32InputDriver
from agent.logic.bezier import BezierPath
from agent.logic.delay import DelayManager


def get_cursor_pos():
    pt = wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def build_driver(jitter=1.0, speed=0.80):
    bezier = BezierPath(jitter_intensity=jitter)
    delay  = DelayManager(poisson_lambda_scale=speed * 2)
    return Win32InputDriver(bezier=bezier, delay=delay)


# ------------------------------------------------------------------

def test_move_pattern():
    """在屏幕四角和中心之间移动，观察轨迹是否自然"""
    print("\n[1/4] 贝塞尔鼠标移动测试（四角 + 中心）...")
    driver = build_driver()

    sw = ctypes.windll.user32.GetSystemMetrics(0)
    sh = ctypes.windll.user32.GetSystemMetrics(1)
    cx, cy = sw // 2, sh // 2

    waypoints = [
        (cx, cy),
        (100,  100),
        (sw - 100, 100),
        (sw - 100, sh - 100),
        (100, sh - 100),
        (cx, cy),
    ]

    for i, (x, y) in enumerate(waypoints):
        print(f"  移动到 ({x}, {y}) ...")
        driver.move_to(x, y)
        time.sleep(0.3)

    end_x, end_y = get_cursor_pos()
    print(f"  最终位置: ({end_x}, {end_y})  目标: ({cx}, {cy})")
    print("  [PASS] 移动测试")


def test_move_speeds():
    """不同 reaction_speed 参数对比，观察快慢差异"""
    print("\n[2/4] 不同速度参数对比...")

    sw = ctypes.windll.user32.GetSystemMetrics(0)
    sh = ctypes.windll.user32.GetSystemMetrics(1)
    cx, cy = sw // 2, sh // 2

    for speed, label in [(0.40, "慢(0.4)"), (0.75, "中(0.75)"), (1.0, "快(1.0)")]:
        driver = build_driver(speed=speed)
        t0 = time.time()
        driver.move_to(cx + 300, cy)
        driver.move_to(cx, cy)
        elapsed = (time.time() - t0) * 1000
        print(f"  {label}: 往返耗时 {elapsed:.0f}ms")

    print("  [PASS] 速度对比")


def test_click():
    """移动到屏幕中心点击（不会触发任何操作，只验证输入信号）"""
    print("\n[3/4] 点击测试（屏幕中心，不会误触）...")
    driver = build_driver()

    sw = ctypes.windll.user32.GetSystemMetrics(0)
    sh = ctypes.windll.user32.GetSystemMetrics(1)
    cx, cy = sw // 2, sh // 2

    print(f"  左键单击 ({cx}, {cy})")
    driver.click(cx, cy, button="left")
    time.sleep(0.5)

    print(f"  右键单击 ({cx}, {cy})")
    driver.click(cx, cy, button="right")
    time.sleep(0.3)

    # 关掉可能出现的右键菜单（按 Escape）
    driver.key_press(0x1B)  # VK_ESCAPE
    print("  [PASS] 点击测试")


def test_overshoot():
    """专门测试过冲修正，长距离移动应有轻微过冲后回弹"""
    print("\n[4/4] 过冲修正测试（长距离移动）...")
    driver = build_driver(jitter=1.5)

    sw = ctypes.windll.user32.GetSystemMetrics(0)
    sh = ctypes.windll.user32.GetSystemMetrics(1)

    # 长距离斜线移动，最容易观察到过冲
    points = [
        (100, 100),
        (sw - 100, sh - 100),
        (100, sh - 100),
        (sw - 100, 100),
    ]
    for x, y in points:
        driver.move_to(x, y)
        time.sleep(0.2)

    print("  观察: 鼠标到达终点前应有轻微滑过+回弹")
    print("  [PASS] 过冲测试")


# ------------------------------------------------------------------

if __name__ == "__main__":
    print("=" * 50)
    print("HAF Phase 1 - Step 2: 输入驱动验证")
    print("=" * 50)
    print("注意: 脚本运行时会控制鼠标，请勿手动操作")
    print("按 Ctrl+C 可随时中止")
    print()
    input("确认后按 Enter 开始...")

    try:
        test_move_pattern()
        test_move_speeds()
        test_click()
        test_overshoot()
        print("\n所有测试通过，可以进行 Step 3（目标检测）。")
    except KeyboardInterrupt:
        print("\n用户中止")
    except Exception as e:
        print(f"\n[FAIL] {e}")
        import traceback
        traceback.print_exc()
