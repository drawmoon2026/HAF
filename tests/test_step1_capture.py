"""
Step 1 验证: 屏幕采集 + 贝塞尔路径 + 延迟模型
运行方式: python tests/test_step1_capture.py
不需要 YOLO 模型，不需要主控服务
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import time
import cv2
import numpy as np
from agent.perception.capture import ScreenCapture
from agent.logic.bezier import BezierPath
from agent.logic.delay import DelayManager


def test_capture():
    print("\n[1/3] 测试屏幕采集...")
    cap = ScreenCapture(fps=30)
    cap.start()

    frame = cap.get_frame()
    assert frame is not None, "截图失败，frame 为 None"
    h, w = frame.shape[:2]
    print(f"  采集成功: {w}x{h} | backend={cap._backend}")

    # 保存截图供肉眼检查
    out_path = Path("tests/output/capture_test.jpg")
    out_path.parent.mkdir(exist_ok=True)
    cv2.imwrite(str(out_path), frame)
    print(f"  截图已保存: {out_path}")

    cap.stop()
    print("  [PASS] 屏幕采集")


def test_bezier():
    print("\n[2/3] 测试贝塞尔路径生成...")
    bp = BezierPath(jitter_intensity=1.0)

    start = (100.0, 100.0)
    end = (800.0, 500.0)
    path = bp.generate(start, end)

    assert len(path) > 10, "路径点数量异常"
    assert abs(path[-1][0] - end[0]) < 5, "终点X偏差过大"
    assert abs(path[-1][1] - end[1]) < 5, "终点Y偏差过大"

    print(f"  路径点数量: {len(path)}")
    print(f"  起点: {path[0]}")
    print(f"  终点: {path[-1]} (目标: {end})")

    # 可视化路径
    canvas = np.zeros((600, 900, 3), dtype=np.uint8)
    pts = np.array([[int(x), int(y)] for x, y in path], dtype=np.int32)
    for i in range(1, len(pts)):
        cv2.line(canvas, tuple(pts[i-1]), tuple(pts[i]), (0, 200, 255), 1)
    cv2.circle(canvas, (int(start[0]), int(start[1])), 6, (0, 255, 0), -1)
    cv2.circle(canvas, (int(end[0]), int(end[1])), 6, (0, 0, 255), -1)

    out_path = Path("tests/output/bezier_path.jpg")
    out_path.parent.mkdir(exist_ok=True)
    cv2.imwrite(str(out_path), canvas)
    print(f"  路径可视化已保存: {out_path}")
    print("  [PASS] 贝塞尔路径")


def test_delay():
    print("\n[3/3] 测试泊松延迟分布...")
    dm = DelayManager(poisson_lambda_scale=1.0)

    contexts = ["ui", "combat", "reaction", "read"]
    for ctx in contexts:
        samples = [dm.sample_ms(ctx) for _ in range(200)]
        mean_ms = sum(samples) / len(samples)
        min_ms = min(samples)
        max_ms = max(samples)
        print(f"  {ctx:10s}: mean={mean_ms:6.0f}ms  min={min_ms:5.0f}ms  max={max_ms:6.0f}ms")

    # 实际等待测试
    t0 = time.time()
    dm.wait("ui")
    elapsed = (time.time() - t0) * 1000
    print(f"  实际 wait('ui') 耗时: {elapsed:.0f}ms")
    print("  [PASS] 泊松延迟")


if __name__ == "__main__":
    print("=" * 50)
    print("HAF Phase 1 - Step 1 验证")
    print("=" * 50)

    try:
        test_capture()
        test_bezier()
        test_delay()
        print("\n所有测试通过，可以进行 Step 2。")
    except Exception as e:
        print(f"\n[FAIL] {e}")
        import traceback
        traceback.print_exc()
