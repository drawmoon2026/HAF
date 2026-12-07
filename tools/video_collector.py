"""
游戏视频采集 + 自动抽帧

流程:
  1. 录制游戏窗口视频（或读取已有视频）
  2. 自动抽帧（感知哈希去重，只保留有变化的帧）
  3. 输出到训练数据目录

用法:
  # 录制游戏窗口（按 Q 停止）
  python tools/video_collector.py --game mhxy --record --window "梦幻西游"

  # 从已有视频抽帧
  python tools/video_collector.py --game mhxy --video path/to/video.mp4

  # 从视频目录批量抽帧
  python tools/video_collector.py --game mhxy --video-dir path/to/videos/
"""
import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import cv2
import numpy as np


def phash(frame, size=8):
    """感知哈希（快速去重）"""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if len(frame.shape) == 3 else frame
    resized = cv2.resize(gray, (size, size))
    mean = resized.mean()
    bits = (resized > mean).flatten()
    return "".join("1" if b else "0" for b in bits)


def hamming(h1, h2):
    return sum(c1 != c2 for c1, c2 in zip(h1, h2))


def record_game(game, window_title, out_dir, fps=10, max_seconds=300):
    """实时录制游戏窗口"""
    import ctypes
    import ctypes.wintypes as wt
    import mss

    # 找游戏窗口
    result = []
    CB = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if ctypes.windll.user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf, 256)
            if window_title and window_title in buf.value:
                result.append(hwnd)
        return True
    ctypes.windll.user32.EnumWindows(CB(cb), 0)

    if not result:
        print(f"未找到窗口: {window_title}")
        return None

    hwnd = result[0]
    cr = wt.RECT()
    ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(cr))
    pt = wt.POINT(0, 0)
    ctypes.windll.user32.ClientToScreen(hwnd, ctypes.byref(pt))
    region = {'left': pt.x, 'top': pt.y, 'width': cr.right, 'height': cr.bottom}

    video_path = out_dir / f"{game}_{time.strftime('%H%M%S')}.mp4"
    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    writer = cv2.VideoWriter(str(video_path), fourcc, fps, (region['width'], region['height']))

    print(f"录制中... 窗口 {region['width']}x{region['height']} @ {fps}fps")
    print(f"输出: {video_path}")
    print("按 Ctrl+C 停止\n")

    frame_count = 0
    interval = 1.0 / fps

    try:
        with mss.mss() as sct:
            start = time.time()
            while time.time() - start < max_seconds:
                t0 = time.time()
                img = sct.grab(region)
                frame = np.array(img)[:, :, :3]  # BGRA → BGR
                frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR) if frame.shape[2] == 4 else frame
                writer.write(frame)
                frame_count += 1

                elapsed = time.time() - start
                print(f"\r  {frame_count} 帧 | {elapsed:.0f}s", end="", flush=True)

                dt = interval - (time.time() - t0)
                if dt > 0:
                    time.sleep(dt)

    except KeyboardInterrupt:
        pass
    finally:
        writer.release()

    print(f"\n录制完成: {frame_count} 帧 → {video_path}")
    return video_path


def extract_frames(video_path, out_dir, interval_sec=1.0, sim_threshold=8, max_frames=500):
    """
    从视频中提取有变化的帧。

    interval_sec: 最小抽帧间隔（秒）
    sim_threshold: 感知哈希汉明距离阈值（越大越严格去重）
    max_frames: 最大抽帧数
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"无法打开视频: {video_path}")
        return 0

    fps = cap.get(cv2.CAP_PROP_FPS)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = total / fps if fps > 0 else 0

    print(f"视频: {video_path.name}")
    print(f"  {total} 帧, {fps:.1f} fps, {duration:.1f}s")

    frame_interval = max(1, int(fps * interval_sec))  # 每 N 帧取一帧
    saved = 0
    hashes = []
    frame_idx = 0

    while saved < max_frames:
        ret, frame = cap.read()
        if not ret:
            break

        frame_idx += 1
        if frame_idx % frame_interval != 0:
            continue

        h = phash(frame)

        # 去重
        too_similar = any(hamming(h, eh) < sim_threshold for eh in hashes[-30:])
        if too_similar:
            continue

        hashes.append(h)

        # 保存
        ts = int(frame_idx / fps * 1000)
        fname = f"{video_path.stem}_{ts:06d}ms.jpg"
        cv2.imwrite(str(out_dir / fname), frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
        saved += 1

        pct = frame_idx / total * 100 if total > 0 else 0
        print(f"\r  抽帧: {saved} 张 | 进度: {pct:.0f}%", end="", flush=True)

    cap.release()
    print(f"\n  完成: {saved} 张不重复帧")
    return saved


def main():
    parser = argparse.ArgumentParser(description="游戏视频采集 + 抽帧")
    parser.add_argument("--game", required=True, help="游戏名称")
    parser.add_argument("--record", action="store_true", help="录制游戏窗口")
    parser.add_argument("--window", default="梦幻", help="窗口标题关键字")
    parser.add_argument("--video", default="", help="已有视频文件路径")
    parser.add_argument("--video-dir", default="", help="视频文件目录（批量）")
    parser.add_argument("--fps", type=int, default=10, help="录制帧率")
    parser.add_argument("--interval", type=float, default=0.5, help="抽帧间隔(秒)")
    parser.add_argument("--sim", type=int, default=8, help="去重阈值(0-64, 越大越严格)")
    parser.add_argument("--max-frames", type=int, default=500, help="最大抽帧数")
    parser.add_argument("--max-record", type=int, default=300, help="最长录制秒数")
    args = parser.parse_args()

    out_dir = Path(f"models/datasets/{args.game}/images/raw")
    video_dir = Path(f"models/datasets/{args.game}/videos")
    out_dir.mkdir(parents=True, exist_ok=True)
    video_dir.mkdir(parents=True, exist_ok=True)

    if args.record:
        # 录制模式
        video_path = record_game(args.game, args.window, video_dir, args.fps, args.max_record)
        if video_path:
            print(f"\n开始抽帧...")
            n = extract_frames(Path(video_path), out_dir, args.interval, args.sim, args.max_frames)
            print(f"\n总计: {n} 张训练图片 → {out_dir}")

    elif args.video:
        # 单视频抽帧
        n = extract_frames(Path(args.video), out_dir, args.interval, args.sim, args.max_frames)
        print(f"\n总计: {n} 张 → {out_dir}")

    elif args.video_dir:
        # 批量视频抽帧
        vdir = Path(args.video_dir)
        videos = list(vdir.glob("*.mp4")) + list(vdir.glob("*.avi")) + list(vdir.glob("*.mkv"))
        print(f"找到 {len(videos)} 个视频文件")
        total = 0
        for vp in sorted(videos):
            n = extract_frames(vp, out_dir, args.interval, args.sim, args.max_frames - total)
            total += n
            if total >= args.max_frames:
                break
        print(f"\n总计: {total} 张 → {out_dir}")

    else:
        print("请指定 --record 或 --video 或 --video-dir")

    existing = list(out_dir.glob("*.jpg"))
    print(f"\n训练集总计: {len(existing)} 张")
    print(f"下一步: python tools/auto_labeler.py --game {args.game} --classes ...")


if __name__ == "__main__":
    main()
