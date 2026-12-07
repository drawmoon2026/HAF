"""
YOLO 导航模型实时校验脚本
Windows Graphics Capture 截取窗口 + Win32 SendInput 操作游戏。

流程:
  1. Tab 打开大地图
  2. 鼠标在地图区域移动，触发坐标 tooltip
  3. YOLO 实时检测 coord_current / world_map_panel / map_coord_tooltip
  4. 持续循环校验，按 Q 退出

用法（管理员 cmd）:
  python tests/test_nav_model_live.py
"""

import ctypes
import ctypes.wintypes as wt
import sys
import time
import threading
from collections import Counter, deque
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))

from agent.perception.detector import Detector
from windows_capture import WindowsCapture, Frame, InternalCaptureControl

# ============================================================
# Win32 输入
# ============================================================

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
KEYEVENTF_KEYUP = 0x0002

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", INPUT_UNION)]

user32 = ctypes.windll.user32
screen_w = user32.GetSystemMetrics(0)
screen_h = user32.GetSystemMetrics(1)

VK_TAB = 0x09


def find_game_hwnd():
    found = {"hwnd": None, "title": ""}
    def callback(hwnd, _):
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if "梦幻西游 ONLINE" in buf.value:
                found["hwnd"] = hwnd
                found["title"] = buf.value
        return True
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return found["hwnd"], found["title"]


def get_client_origin(hwnd):
    pt = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y


def key_press(hwnd, vk, delay=0.3):
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.1)
    for flags in [0, KEYEVENTF_KEYUP]:
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.union.ki.wVk = vk
        inp.union.ki.dwFlags = flags
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.05)
    time.sleep(delay)


def move_mouse_to(hwnd, cx, cy):
    """移动鼠标到窗口客户区坐标 (cx, cy)"""
    ox, oy = get_client_origin(hwnd)
    ax, ay = ox + cx, oy + cy
    nx = int(ax * 65535 / screen_w)
    ny = int(ay * 65535 / screen_h)
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.union.mi.dx = nx
    inp.union.mi.dy = ny
    inp.union.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


# ============================================================
# Windows Graphics Capture 帧缓冲
# ============================================================

_frame_lock = threading.Lock()
_latest_frame: np.ndarray | None = None


# ============================================================
# 可视化
# ============================================================

COLORS = {
    "coord_current": (0, 255, 0),
    "world_map_panel": (255, 128, 0),
    "map_coord_tooltip": (0, 200, 255),
}


def draw_detections(frame, results):
    vis = frame.copy()
    for r in results:
        x1, y1, x2, y2 = [int(v) for v in r.bbox]
        cx, cy = int(r.center[0]), int(r.center[1])
        color = COLORS.get(r.label, (200, 200, 200))
        cv2.rectangle(vis, (x1, y1), (x2, y2), color, 2)
        cv2.circle(vis, (cx, cy), 4, color, -1)
        text = f"{r.label} {r.confidence:.2f}"
        (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        cv2.rectangle(vis, (x1, y1 - th - 6), (x1 + tw + 4, y1), color, -1)
        cv2.putText(vis, text, (x1 + 2, y1 - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    return vis


def draw_stats(vis, fps_buf, counts, frames, conf, phase):
    fps = sum(fps_buf) / max(len(fps_buf), 1)
    h, w = vis.shape[:2]
    overlay = vis.copy()
    panel_h = 70 + len(counts) * 22
    cv2.rectangle(overlay, (0, 0), (320, panel_h), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.5, vis, 0.5, 0, vis)

    cv2.putText(vis, f"FPS:{fps:.1f}  F:{frames}  conf:{conf:.2f}",
                (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    cv2.putText(vis, f"Phase: {phase}",
                (8, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (100, 255, 255), 1)

    for i, (label, cnt) in enumerate(counts.most_common()):
        pct = cnt / max(frames, 1) * 100
        color = COLORS.get(label, (200, 255, 200))
        cv2.putText(vis, f"{label}: {cnt} ({pct:.0f}%)",
                    (8, 62 + i * 22), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1)

    cv2.putText(vis, "Q:quit  S:save  +/-:conf  T:toggle_map  R:restart",
                (8, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (150, 150, 150), 1)


# ============================================================
# 大地图上的鼠标巡检路径
# ============================================================

# 大地图面板的地图可点击区域（从校准数据估算）
# 3x3 网格 + 中心 = 10 个点
MAP_POINTS = [
    (150, 180), (340, 180), (530, 180),  # 上排
    (150, 290), (340, 290), (530, 290),  # 中排
    (150, 400), (340, 400), (530, 400),  # 下排
    (340, 340),                           # 中心附近
]


# ============================================================
# 主流程
# ============================================================

def main():
    hwnd, title = find_game_hwnd()
    if not hwnd:
        print("未找到梦幻西游窗口")
        sys.exit(1)
    print(f"窗口: {title}")

    model_path = "models/mhxy_nav_best.pt"
    if not Path(model_path).exists():
        print(f"模型不存在: {model_path}")
        sys.exit(1)

    print(f"模型: {model_path}")
    print("加载中...")

    detector = Detector(model_path=model_path, confidence_threshold=0.30)
    detector.load()

    # Windows Graphics Capture
    capture = WindowsCapture(
        cursor_capture=False,
        draw_border=False,
        window_name="梦幻西游 ONLINE",
    )

    global _latest_frame

    @capture.event
    def on_frame_arrived(frame: Frame, capture_control: InternalCaptureControl):
        global _latest_frame
        bgr = frame.convert_to_bgr()
        with _frame_lock:
            _latest_frame = bgr.frame_buffer.copy()

    @capture.event
    def on_closed():
        print("窗口捕获已关闭")

    capture_control = capture.start_free_threaded()
    time.sleep(1.0)
    print("窗口捕获已启动")

    # --- Step 1: 按 Tab 打开大地图 ---
    print("\n按 Tab 打开大地图...")
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.3)
    key_press(hwnd, VK_TAB, delay=2.0)
    print("大地图应已打开\n")

    print("开始实时校验")
    print("  Q=退出  S=保存困难样本  +/-=置信度  T=Tab切换地图  R=重新巡检")

    counts = Counter()
    fps_buf = deque(maxlen=30)
    frame_count = 0
    conf = 0.30
    phase = "map_open"

    hard_dir = Path("models/datasets/mhxy_nav/images/hard_cases")
    hard_dir.mkdir(parents=True, exist_ok=True)

    # 鼠标巡检状态
    patrol_idx = 0
    patrol_timer = time.time()
    patrol_interval = 2.0  # 每 2 秒移动到下一个点

    try:
        while True:
            t0 = time.time()

            with _frame_lock:
                frame = _latest_frame.copy() if _latest_frame is not None else None

            if frame is None:
                time.sleep(0.05)
                continue

            # 鼠标巡检：定时移动到地图上不同位置
            if phase == "map_open" and (time.time() - patrol_timer) > patrol_interval:
                px, py = MAP_POINTS[patrol_idx % len(MAP_POINTS)]
                move_mouse_to(hwnd, px, py)
                patrol_idx += 1
                patrol_timer = time.time()
                if patrol_idx % len(MAP_POINTS) == 0:
                    print(f"  巡检完成一轮 ({len(MAP_POINTS)} 个点)")

            results = detector.detect(frame)
            elapsed = time.time() - t0
            fps_buf.append(1.0 / max(elapsed, 0.001))
            frame_count += 1

            for r in results:
                counts[r.label] += 1

            vis = draw_detections(frame, results)
            draw_stats(vis, fps_buf, counts, frame_count, conf, phase)

            cv2.imshow("MHXY Nav Model Validator", vis)
            key = cv2.waitKey(1) & 0xFF

            if key == ord("q"):
                break
            elif key == ord("s"):
                ts = int(time.time() * 1000)
                path = hard_dir / f"hard_{ts}.jpg"
                cv2.imwrite(str(path), frame)
                print(f"  已保存困难样本: {path}")
            elif key == ord("+") or key == ord("="):
                conf = min(conf + 0.05, 0.95)
                detector.conf = conf
                print(f"  置信度: {conf:.2f}")
            elif key == ord("-"):
                conf = max(conf - 0.05, 0.05)
                detector.conf = conf
                print(f"  置信度: {conf:.2f}")
            elif key == ord("t"):
                # Tab 切换大地图开关
                key_press(hwnd, VK_TAB, delay=1.0)
                phase = "map_closed" if phase == "map_open" else "map_open"
                print(f"  Tab → {phase}")
            elif key == ord("r"):
                # 重新开始巡检
                patrol_idx = 0
                patrol_timer = time.time()
                counts.clear()
                frame_count = 0
                print("  重新巡检")

            if frame_count % 60 == 0:
                fps = sum(fps_buf) / max(len(fps_buf), 1)
                detected = [r.label for r in results]
                print(f"  [F{frame_count}] FPS={fps:.1f}  当前帧: {detected}  累计: {dict(counts)}")

            if capture_control.is_finished():
                print("窗口已关闭")
                break

    except KeyboardInterrupt:
        pass
    finally:
        # 关闭大地图再退出
        if phase == "map_open":
            key_press(hwnd, VK_TAB, delay=0.5)
        capture_control.stop()
        cv2.destroyAllWindows()

    print(f"\n===== 校验报告 =====")
    print(f"总帧数: {frame_count}")
    print(f"检测统计:")
    for label, cnt in counts.most_common():
        pct = cnt / max(frame_count, 1) * 100
        status = "OK" if pct > 50 else "LOW" if pct > 10 else "MISS"
        print(f"  {label}: {cnt}/{frame_count} ({pct:.0f}%) [{status}]")

    missing = {"coord_current", "world_map_panel", "map_coord_tooltip"} - set(counts.keys())
    if missing:
        print(f"\n未检测到的类别: {missing}")
        print("建议: 补充该类别训练数据，重新训练模型")


if __name__ == "__main__":
    main()
