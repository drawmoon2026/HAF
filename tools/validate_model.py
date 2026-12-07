"""
模型实时验证工具
- 加载训练好的游戏模型
- 实时截图并显示检测结果
- 统计各类别检测频率，帮助发现漏检/误检

用法:
  python tools/validate_model.py --game mygame
  python tools/validate_model.py --game mygame --model models/mygame_best.pt --window "游戏窗口"
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import Counter, deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import cv2
import numpy as np

from agent.calibrator import calibrate
from agent.perception.capture import ScreenCapture
from agent.perception.detector import Detector


def validate(
    game: str,
    model_path: str = "",
    window: str = "",
    conf: float = 0.45,
    display: bool = True,
):
    # 选模型
    if not model_path:
        game_model = Path(f"models/{game}_best.pt")
        model_path = str(game_model) if game_model.exists() else "models/best.pt"

    if not Path(model_path).exists():
        print(f"错误: 模型不存在: {model_path}")
        sys.exit(1)

    print(f"模型: {model_path}")
    print(f"窗口: {window or '全屏'}")
    print(f"按 Q 退出\n")

    region = calibrate(window) if window else None
    cap = ScreenCapture(region=region, fps=30)
    cap.start()

    detector = Detector(model_path=model_path, confidence_threshold=conf)
    detector.load()

    # 统计
    detect_counts: Counter = Counter()
    fps_buf = deque(maxlen=30)
    frame_count = 0

    while True:
        t0 = time.time()
        frame = cap.get_frame()
        if frame is None:
            continue

        results = detector.detect(frame)
        elapsed = time.time() - t0
        fps_buf.append(1.0 / max(elapsed, 0.001))
        frame_count += 1

        for r in results:
            detect_counts[r.label] += 1

        if display:
            vis = _draw(frame, results)
            _overlay_stats(vis, fps_buf, detect_counts, frame_count)
            cv2.imshow(f"HAF Validator - {game}", vis)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord("s"):
                # 保存当前帧到 hard_cases
                out = Path(f"models/datasets/{game}/images/hard_cases")
                out.mkdir(parents=True, exist_ok=True)
                ts = int(time.time() * 1000)
                cv2.imwrite(str(out / f"hard_{ts}.jpg"), frame)
                print(f"已保存困难样本")
        else:
            # 无显示模式：打印统计
            if frame_count % 30 == 0:
                fps = sum(fps_buf) / len(fps_buf)
                print(f"FPS={fps:.1f}  检测: {dict(detect_counts)}")

    cap.stop()
    cv2.destroyAllWindows()

    print("\n验证统计:")
    print(f"  总帧数: {frame_count}")
    print(f"  检测计数: {dict(detect_counts)}")

    if detect_counts:
        print("\n建议:")
        low = [k for k, v in detect_counts.items() if v < frame_count * 0.05]
        if low:
            print(f"  以下类别检测率偏低（<5%），建议补充训练数据: {low}")
        else:
            print("  各类别检测正常")


def _draw(frame: np.ndarray, results) -> np.ndarray:
    vis = frame.copy()
    for r in results:
        x1, y1, x2, y2 = [int(v) for v in r.bbox]
        cx, cy = int(r.center[0]), int(r.center[1])
        h_val = abs(hash(r.label)) % 179
        import colorsys
        rgb = colorsys.hsv_to_rgb(h_val / 179, 0.85, 0.95)
        color = (int(rgb[2]*255), int(rgb[1]*255), int(rgb[0]*255))
        cv2.rectangle(vis, (x1, y1), (x2, y2), color, 2)
        cv2.circle(vis, (cx, cy), 4, color, -1)
        text = f"{r.label} {r.confidence:.2f}"
        (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        cv2.rectangle(vis, (x1, y1-th-6), (x1+tw+4, y1), color, -1)
        cv2.putText(vis, text, (x1+2, y1-4), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255,255,255), 1)
    return vis


def _overlay_stats(vis, fps_buf, counts, frames):
    fps = sum(fps_buf) / max(len(fps_buf), 1)
    h, w = vis.shape[:2]
    overlay = vis.copy()
    cv2.rectangle(overlay, (0, 0), (260, 30 + len(counts)*22), (0,0,0), -1)
    cv2.addWeighted(overlay, 0.5, vis, 0.5, 0, vis)
    cv2.putText(vis, f"FPS:{fps:.1f}  F:{frames}", (8, 20),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255,255,255), 1)
    for i, (label, cnt) in enumerate(counts.most_common()):
        pct = cnt / max(frames, 1) * 100
        cv2.putText(vis, f"{label}: {cnt} ({pct:.0f}%)", (8, 44+i*22),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200,255,200), 1)
    # 提示
    cv2.putText(vis, "Q:quit  S:save hard case", (w-240, h-10),
                cv2.FONT_HERSHEY_SIMPLEX, 0.4, (150,150,150), 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--game",   required=True)
    parser.add_argument("--model",  default="", help="模型路径（默认自动查找）")
    parser.add_argument("--window", default="", help="游戏窗口标题")
    parser.add_argument("--conf",   type=float, default=0.45)
    parser.add_argument("--no-display", action="store_true", help="无窗口模式")
    args = parser.parse_args()
    validate(args.game, args.model, args.window, args.conf, not args.no_display)
