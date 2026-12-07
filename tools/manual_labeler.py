"""
手动标注脚本 — 为YOLO训练创建标签
基于已知截图内容，批量生成YOLO格式的标注文件

类别:
  0: coord_current    — 左上角坐标区域 "长安城[X, Y]"
  1: world_map_panel  — 大地图面板整体
  2: map_coord_tooltip — 大地图上鼠标悬停坐标数字

YOLO格式: class_id x_center y_center width height (归一化到0~1)
"""

import os
import sys
import shutil
import random
from pathlib import Path
from PIL import Image

RAW_DIR = Path("models/datasets/mhxy/images/raw")
CALIB_DIR = Path("data/calibrate")
TEST_DIR = Path("data")

OUT_BASE = Path("models/datasets/mhxy_nav")
OUT_IMG_DIR = OUT_BASE / "images"
OUT_LBL_DIR = OUT_BASE / "labels"

CLASSES = ["coord_current", "world_map_panel", "map_coord_tooltip"]


def norm_bbox(img_w, img_h, x1, y1, x2, y2):
    xc = (x1 + x2) / 2 / img_w
    yc = (y1 + y2) / 2 / img_h
    w = (x2 - x1) / img_w
    h = (y2 - y1) / img_h
    return max(0, min(1, xc)), max(0, min(1, yc)), max(0, min(1, w)), max(0, min(1, h))


def write_label(label_path, annotations):
    with open(label_path, "w") as f:
        for cls_id, xc, yc, w, h in annotations:
            f.write(f"{cls_id} {xc:.6f} {yc:.6f} {w:.6f} {h:.6f}\n")


def get_image_size(img_path):
    with Image.open(img_path) as img:
        return img.size


def is_map_image(img_path):
    """判断是否为大地图截图（检测自动寻路按钮区域）"""
    try:
        with Image.open(img_path) as img:
            if img.width < 600 or img.height < 400:
                return False
            # 自动寻路按钮区域 (250, 475, 350, 490)
            # 大地图打开时≈93（按钮背景），普通场景≈143（游戏画面）
            region = img.crop((250, 475, 350, 490))
            pixels = list(region.getdata())
            avg = sum((p[0]+p[1]+p[2])/3 for p in pixels) / len(pixels)
            return avg < 105
    except Exception:
        return False


def label_scene(img_w, img_h):
    """标注普通游戏场景"""
    annotations = []
    # coord_current: 左上角坐标 "长安城[X, Y]"
    xc, yc, w, h = norm_bbox(img_w, img_h, 28, 62, 138, 78)
    annotations.append((0, xc, yc, w, h))
    return annotations


def label_map(img_w, img_h, tooltip_bbox=None):
    """标注大地图场景"""
    annotations = []
    # coord_current
    xc, yc, w, h = norm_bbox(img_w, img_h, 28, 62, 138, 78)
    annotations.append((0, xc, yc, w, h))
    # world_map_panel
    xc, yc, w, h = norm_bbox(img_w, img_h, 60, 82, 598, 488)
    annotations.append((1, xc, yc, w, h))
    # map_coord_tooltip
    if tooltip_bbox:
        xc, yc, w, h = norm_bbox(img_w, img_h, *tooltip_bbox)
        annotations.append((2, xc, yc, w, h))
    return annotations


def collect_images():
    """收集所有可用图片并分类标注"""
    items = []

    # 1. 校准截图（大地图 + 坐标tooltip）
    tooltips = {
        "point_4_340_290.jpg": (220, 195, 280, 212),
        "point_5_580_290.jpg": (505, 195, 570, 212),
        "point_7_340_430.jpg": (220, 330, 280, 348),
        "point_8_580_430.jpg": (505, 330, 570, 348),
    }
    for f in sorted(CALIB_DIR.glob("*.jpg")):
        w, h = get_image_size(f)
        tt = tooltips.get(f.name)
        if "step0" in f.name:
            items.append((f, label_scene(w, h)))
        else:
            items.append((f, label_map(w, h, tt)))

    # 2. 测试截图
    for f in sorted(TEST_DIR.glob("*.jpg")):
        if f.name.startswith(("test_", "nvwa", "npc_")):
            w, h = get_image_size(f)
            if is_map_image(f):
                items.append((f, label_map(w, h)))
            else:
                items.append((f, label_scene(w, h)))

    # 3. RAW 数据集 — 只用 812x663 的游戏窗口截图
    for f in sorted(RAW_DIR.glob("*.jpg")):
        try:
            w, h = get_image_size(f)
        except Exception:
            continue
        if w != 812 or h != 663:
            continue  # 跳过视频帧和非标准尺寸
        if is_map_image(f):
            items.append((f, label_map(w, h)))
        else:
            items.append((f, label_scene(w, h)))

    return items


def build_dataset(items):
    """划分数据集并写文件"""
    for split in ("train", "val"):
        os.makedirs(OUT_IMG_DIR / split, exist_ok=True)
        os.makedirs(OUT_LBL_DIR / split, exist_ok=True)

    random.seed(42)
    random.shuffle(items)
    val_n = max(1, len(items) // 10)
    splits = {"val": items[:val_n], "train": items[val_n:]}

    for split, split_items in splits.items():
        for i, (img_path, annots) in enumerate(split_items):
            name = f"{split}_{i:04d}.jpg"
            shutil.copy2(img_path, OUT_IMG_DIR / split / name)
            write_label(OUT_LBL_DIR / split / name.replace(".jpg", ".txt"), annots)

    # data.yaml
    yaml_path = OUT_BASE / "data.yaml"
    yaml_path.write_text(
        f"path: {OUT_BASE.resolve()}\n"
        f"train: images/train\nval: images/val\n\n"
        f"nc: {len(CLASSES)}\nnames: {CLASSES}\n",
        encoding="utf-8",
    )
    return splits


def main():
    print("Collecting images...")
    items = collect_images()
    print(f"Total: {len(items)} images")

    # 统计
    map_count = sum(1 for _, a in items if any(c == 1 for c, *_ in a))
    tt_count = sum(1 for _, a in items if any(c == 2 for c, *_ in a))
    print(f"  With map panel: {map_count}")
    print(f"  With tooltip: {tt_count}")

    print("\nBuilding dataset...")
    splits = build_dataset(items)
    print(f"  Train: {len(splits['train'])}, Val: {len(splits['val'])}")
    print(f"\nDataset ready at: {OUT_BASE.resolve()}")
    print(f"data.yaml: {OUT_BASE / 'data.yaml'}")


if __name__ == "__main__":
    main()
