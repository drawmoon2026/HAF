"""
Step 3 验证: 目标检测流水线
- 先用 yolov8n.pt（COCO预训练，自动下载）验证流程
- 再测试截图→检测→结果可视化完整链路
- 最后测试持续检测帧率

运行方式: python tests/test_step3_detector.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import time
import cv2
import numpy as np

from agent.perception.capture import ScreenCapture
from agent.perception.detector import Detector

OUT_DIR = Path("tests/output")
OUT_DIR.mkdir(exist_ok=True)

MODEL_PATH = "models/best.pt"          # 游戏专属模型（如有）
FALLBACK_MODEL = "yolov8n.pt"          # COCO预训练，自动下载


def _load_detector(path: str, conf: float = 0.40) -> Detector:
    p = Path(path)
    if not p.exists():
        print(f"  模型 {path} 不存在，使用预训练 {FALLBACK_MODEL}")
        path = FALLBACK_MODEL
    d = Detector(model_path=path, confidence_threshold=conf)
    d.load()
    return d


# ------------------------------------------------------------------

def test_single_frame():
    """截一帧，跑检测，保存可视化结果"""
    print("\n[1/3] 单帧检测测试...")

    cap = ScreenCapture(fps=30)
    cap.start()
    frame = cap.get_frame()
    cap.stop()

    assert frame is not None, "截图失败"
    print(f"  帧尺寸: {frame.shape[1]}x{frame.shape[0]}")

    detector = _load_detector(MODEL_PATH)
    t0 = time.time()
    results = detector.detect(frame)
    elapsed_ms = (time.time() - t0) * 1000

    print(f"  推理耗时: {elapsed_ms:.1f}ms")
    print(f"  检测到 {len(results)} 个目标:")
    for r in results:
        print(f"    [{r.label}] conf={r.confidence:.2f}  center=({r.center[0]:.0f}, {r.center[1]:.0f})")

    # 可视化
    vis = _draw_detections(frame, results)
    out = OUT_DIR / "detection_single.jpg"
    cv2.imwrite(str(out), vis)
    print(f"  可视化已保存: {out}")
    print("  [PASS] 单帧检测")
    return detector


def test_roi_detection(detector: Detector):
    """测试 ROI 裁剪后检测（减少推理面积，提升帧率）"""
    print("\n[2/3] ROI 区域检测测试...")

    cap = ScreenCapture(fps=30)
    cap.start()
    frame = cap.get_frame()
    cap.stop()

    h, w = frame.shape[:2]

    # 取屏幕中间 60% 区域
    roi = (
        int(w * 0.20), int(h * 0.20),
        int(w * 0.80), int(h * 0.80),
    )
    l, t, r, b = roi
    crop = frame[t:b, l:r]

    t0 = time.time()
    results = detector.detect(crop)
    elapsed_ms = (time.time() - t0) * 1000

    print(f"  ROI 尺寸: {r-l}x{b-t}  推理耗时: {elapsed_ms:.1f}ms")
    print(f"  检测到 {len(results)} 个目标 (ROI内)")

    # 坐标转回全屏
    for r_ in results:
        r_.center[0] += l
        r_.center[1] += t
        r_.bbox[0] += l; r_.bbox[2] += l
        r_.bbox[1] += t; r_.bbox[3] += t

    vis = _draw_detections(frame, results)
    # 画出 ROI 边框
    cv2.rectangle(vis, (l, t), (r, b), (255, 255, 0), 2)
    cv2.putText(vis, "ROI", (l + 4, t + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 0), 2)

    out = OUT_DIR / "detection_roi.jpg"
    cv2.imwrite(str(out), vis)
    print(f"  可视化已保存: {out}")
    print("  [PASS] ROI 检测")


def test_fps_benchmark(detector: Detector):
    """连续采集30帧，测试感知层实际帧率"""
    print("\n[3/3] 感知层帧率测试（30帧）...")

    cap = ScreenCapture(fps=30)
    cap.start()

    frame_times = []
    detect_times = []
    FRAMES = 30

    for i in range(FRAMES):
        t0 = time.time()
        frame = cap.get_frame()
        capture_ms = (time.time() - t0) * 1000

        if frame is None:
            continue

        t1 = time.time()
        detector.detect(frame)
        detect_ms = (time.time() - t1) * 1000

        frame_times.append(capture_ms)
        detect_times.append(detect_ms)

    cap.stop()

    avg_cap    = sum(frame_times) / len(frame_times)
    avg_det    = sum(detect_times) / len(detect_times)
    avg_total  = avg_cap + avg_det
    actual_fps = 1000 / avg_total if avg_total > 0 else 0

    print(f"  采集延迟:  avg={avg_cap:.1f}ms")
    print(f"  推理延迟:  avg={avg_det:.1f}ms")
    print(f"  合计延迟:  avg={avg_total:.1f}ms")
    print(f"  实际帧率:  {actual_fps:.1f} FPS")

    if actual_fps < 5:
        print("  [WARNING] 帧率过低，建议: 1)使用GPU  2)缩小ROI  3)换更小模型(yolov8n)")
    elif actual_fps < 15:
        print("  [OK] 帧率可用，建议启用GPU加速")
    else:
        print("  [PASS] 帧率良好")


# ------------------------------------------------------------------

def _draw_detections(frame: np.ndarray, results) -> np.ndarray:
    vis = frame.copy()
    colors = {}
    for r in results:
        if r.label not in colors:
            # 每个类别固定颜色
            h = hash(r.label) % 360
            import colorsys
            rgb = colorsys.hsv_to_rgb(h / 360, 0.8, 0.9)
            colors[r.label] = (int(rgb[2]*255), int(rgb[1]*255), int(rgb[0]*255))

        color = colors[r.label]
        x1, y1, x2, y2 = [int(v) for v in r.bbox]
        cx, cy = int(r.center[0]), int(r.center[1])

        cv2.rectangle(vis, (x1, y1), (x2, y2), color, 2)
        cv2.circle(vis, (cx, cy), 4, color, -1)

        label_text = f"{r.label} {r.confidence:.2f}"
        (tw, th), _ = cv2.getTextSize(label_text, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
        cv2.rectangle(vis, (x1, y1 - th - 6), (x1 + tw + 4, y1), color, -1)
        cv2.putText(vis, label_text, (x1 + 2, y1 - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)
    return vis


# ------------------------------------------------------------------

if __name__ == "__main__":
    print("=" * 50)
    print("HAF Phase 1 - Step 3: 目标检测验证")
    print("=" * 50)
    print("首次运行会自动下载 yolov8n.pt (~6MB)")
    print()

    try:
        detector = test_single_frame()
        test_roi_detection(detector)
        test_fps_benchmark(detector)
        print("\n所有测试通过，可以进行 Step 4（任务执行闭环）。")
    except Exception as e:
        print(f"\n[FAIL] {e}")
        import traceback
        traceback.print_exc()
