"""
游戏截图采集器
- 每隔 N 秒捕获一帧，自动去重（感知哈希），保存到 dataset 目录
- 用法: python tools/screenshot_collector.py --game mygame --interval 2 --target 200

采集完成后用 auto_labeler.py 标注
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import cv2
import numpy as np

from agent.calibrator import calibrate
from agent.perception.capture import ScreenCapture


def phash(frame: np.ndarray, size: int = 8) -> str:
    """感知哈希：相似帧会有相近的哈希值"""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    resized = cv2.resize(gray, (size, size))
    mean = resized.mean()
    bits = (resized > mean).flatten()
    return "".join("1" if b else "0" for b in bits)


def hamming(h1: str, h2: str) -> int:
    return sum(c1 != c2 for c1, c2 in zip(h1, h2))


def collect(game: str, window: str, interval: float, target: int, sim_threshold: int = 5):
    out_dir = Path(f"models/datasets/{game}/images/raw")
    out_dir.mkdir(parents=True, exist_ok=True)

    region = calibrate(window) if window else None
    cap = ScreenCapture(region=region, fps=5)
    cap.start()

    saved = 0
    hashes: list[str] = []

    print(f"采集中... 目标 {target} 张，间隔 {interval}s，保存到 {out_dir}")
    print("按 Ctrl+C 停止\n")

    try:
        while saved < target:
            frame = cap.get_frame()
            if frame is None:
                time.sleep(0.1)
                continue

            h = phash(frame)

            # 去重：与已有帧差异不够大则跳过
            too_similar = any(hamming(h, eh) < sim_threshold for eh in hashes[-20:])
            if too_similar:
                time.sleep(interval * 0.5)
                continue

            hashes.append(h)
            ts = int(time.time() * 1000)
            path = out_dir / f"frame_{ts}.jpg"
            cv2.imwrite(str(path), frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
            saved += 1

            bar = "█" * int(saved / target * 30) + "░" * (30 - int(saved / target * 30))
            print(f"\r[{bar}] {saved}/{target}", end="", flush=True)
            time.sleep(interval)

    except KeyboardInterrupt:
        print("\n手动停止")
    finally:
        cap.stop()

    print(f"\n\n采集完成: {saved} 张 → {out_dir}")
    print(f"下一步: python tools/auto_labeler.py --game {game}")
    return saved


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--game",     required=True, help="游戏名称（用于目录名）")
    parser.add_argument("--window",   default="",    help="游戏窗口标题（空=全屏）")
    parser.add_argument("--interval", type=float, default=2.0, help="采集间隔(秒)")
    parser.add_argument("--target",   type=int,   default=200,  help="目标截图数量")
    parser.add_argument("--sim",      type=int,   default=5,    help="去重相似阈值(0-64)")
    args = parser.parse_args()

    collect(args.game, args.window, args.interval, args.target, args.sim)
