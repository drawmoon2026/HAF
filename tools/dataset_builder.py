"""
数据集构建器
- 将 raw 图片+标签按 8:1:1 分割为 train/val/test
- 生成 data.yaml（YOLOv8 训练配置）
- 统计每类样本数量，发现不平衡问题

用法: python tools/dataset_builder.py --game mygame --classes "button_confirm,health_bar,npc"
"""
from __future__ import annotations

import argparse
import random
import shutil
import sys
from collections import Counter
from pathlib import Path

import yaml


def build(game: str, classes_str: str, train: float = 0.8, val: float = 0.1, seed: int = 42):
    classes = [c.strip() for c in classes_str.split(",")]
    base = Path(f"models/datasets/{game}")

    raw_img_dir   = base / "images" / "raw"
    raw_label_dir = base / "labels" / "raw"

    # 收集有效样本（必须同时有图片和标签）
    images = sorted(raw_img_dir.glob("*.jpg"))
    valid = []
    for img in images:
        lbl = raw_label_dir / (img.stem + ".txt")
        if lbl.exists():
            valid.append((img, lbl))

    if not valid:
        print(f"错误: {raw_img_dir} 中没有已标注的图片")
        print("请先运行 auto_labeler.py")
        sys.exit(1)

    print(f"有效样本: {len(valid)} 张")

    # 统计类别分布
    class_counts: Counter = Counter()
    for _, lbl in valid:
        with open(lbl) as f:
            for line in f:
                parts = line.strip().split()
                if parts:
                    cid = int(parts[0])
                    if cid < len(classes):
                        class_counts[classes[cid]] += 1

    print("\n类别分布:")
    for cls in classes:
        n = class_counts.get(cls, 0)
        bar = "█" * min(n, 40) + f" ({n})"
        print(f"  {cls:30s}: {bar}")

    if any(class_counts.get(c, 0) < 10 for c in classes):
        print("\n警告: 部分类别样本不足10个，建议采集更多截图")

    # 随机分割
    random.seed(seed)
    random.shuffle(valid)
    n = len(valid)
    n_train = int(n * train)
    n_val   = int(n * val)

    splits = {
        "train": valid[:n_train],
        "val":   valid[n_train:n_train + n_val],
        "test":  valid[n_train + n_val:],
    }

    # 清空旧 split 目录，避免残留
    for split in ("train", "val", "test"):
        for sub in ("images", "labels"):
            d = base / sub / split
            if d.exists():
                shutil.rmtree(d)

    # 复制文件
    for split, items in splits.items():
        img_out = base / "images" / split
        lbl_out = base / "labels" / split
        img_out.mkdir(parents=True, exist_ok=True)
        lbl_out.mkdir(parents=True, exist_ok=True)

        for img, lbl in items:
            shutil.copy2(img, img_out / img.name)
            shutil.copy2(lbl, lbl_out / lbl.name)

        print(f"\n{split}: {len(items)} 张 → {img_out}")

    # 生成 data.yaml
    data_yaml = {
        "path": str(base.resolve()),
        "train": "images/train",
        "val":   "images/val",
        "test":  "images/test",
        "nc":    len(classes),
        "names": classes,
    }
    yaml_path = base / "data.yaml"
    with open(yaml_path, "w", encoding="utf-8") as f:
        yaml.dump(data_yaml, f, allow_unicode=True, default_flow_style=False)

    print(f"\ndata.yaml 已生成: {yaml_path}")
    print(f"\n下一步: python tools/train.py --game {game}")
    return yaml_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--game",    required=True)
    parser.add_argument("--classes", required=True, help="逗号分隔的类别名")
    parser.add_argument("--train",   type=float, default=0.8)
    parser.add_argument("--val",     type=float, default=0.1)
    parser.add_argument("--seed",    type=int,   default=42)
    args = parser.parse_args()
    build(args.game, args.classes, args.train, args.val, args.seed)
