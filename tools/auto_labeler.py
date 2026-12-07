"""
Claude Vision 自动标注器
- 读取 raw 截图 → 发给 Claude → 解析边界框 → 保存 YOLO 格式标签
- 支持少样本参考：前几张标注成功后自动作为参考，后续图片附带参考样例
- 标注结果需人工用 LabelImg 抽检校正（建议抽检 20%）

用法: python tools/auto_labeler.py --game mygame --classes "button_confirm,health_bar,npc"
      python tools/auto_labeler.py --game mhxy_nav --classes "coord_current,world_map_panel,map_coord_tooltip" --force
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).parent.parent))

import cv2

SYSTEM_PROMPT = """You are a precise game UI annotation assistant.
Given a game screenshot, identify and locate specific UI elements.
Return ONLY valid JSON, no markdown, no explanation."""

# 游戏专属提示词：针对特定游戏+类别组合提供详细视觉特征描述
GAME_PROMPTS: Dict[str, str] = {
    # 梦幻西游导航模型：3个类别的精确视觉特征
    "mhxy_nav:coord_current,world_map_panel,map_coord_tooltip": """You are annotating screenshots from the Chinese MMORPG "梦幻西游" (Fantasy Westward Journey).
Detect ONLY these 3 UI elements. Be very precise with bounding boxes — they must tightly fit each element.

## Class definitions with visual features:

### 1. coord_current (当前坐标条)
- **Location**: ALWAYS at the top-left corner of the screen
- **Appearance**: A small dark semi-transparent horizontal bar showing the current location and coordinates
- **Text format**: "地名[X,Y]" e.g. "长安城[151,200]" or "万界通商[182,110]"
- **Size**: Narrow bar, roughly 120-160px wide, 16-20px tall
- **ALWAYS present** in every screenshot — there should be exactly 1 per image
- **Bounding box**: Tightly wrap ONLY the dark bar with the location text, not the surrounding UI

### 2. world_map_panel (地图面板)
- **Appearance**: A large rectangular panel overlaying the game scene, showing a bird's-eye view map of a city/area
- **Key visual features**: Has a title bar (e.g. "长安城"), navigation tabs at top (e.g. "南赡部洲 > 大唐国境 > 长安城"), category buttons on the right side (全部/普通/商业/特殊/传送/任务/出口/组队/世界), and "寻人"/"自动寻路" buttons at the bottom
- **NOT always present** — only exists when the map panel is open
- **CRITICAL**: If you do NOT see this large map panel overlay, do NOT output this label. Many screenshots show just the normal game scene without any map open.
- **Bounding box**: The entire map panel from its top-left corner to bottom-right corner, including the title bar and all buttons

### 3. map_coord_tooltip (鼠标悬浮坐标提示)
- **Appearance**: A very small tooltip showing coordinates like "531, 68" that appears when the mouse cursor hovers over the map panel
- **Location**: Anywhere on the map panel surface, near the mouse cursor position
- **Size**: Very small, roughly 50-80px wide, 15-20px tall
- **NOT always present** — only exists when BOTH conditions are met: (a) the map panel is open, AND (b) the mouse cursor is hovering over the map area
- **CRITICAL**: If the map panel is not open, this tooltip CANNOT exist. If the map panel is open but there is no small coordinate tooltip visible, do NOT output this label.
- **Bounding box**: Tightly wrap only the small coordinate number text/tooltip

## Important rules:
- coord_current appears in EVERY image (exactly 1)
- world_map_panel appears ONLY when the map panel is visibly open
- map_coord_tooltip appears ONLY when map is open AND mouse hover coordinates are visible
- A screenshot without the map panel should have ONLY coord_current
- Bounding boxes must be TIGHT — no extra padding
- Each bbox is [x1, y1, x2, y2] in absolute pixel coordinates""",
}


def _get_game_prompt(game: str, classes: List[str]) -> Optional[str]:
    """查找游戏专属提示词"""
    key = f"{game}:{','.join(classes)}"
    return GAME_PROMPTS.get(key)


def _encode_image(image_path: Path, quality: int = 85) -> Optional[str]:
    """读取图片并编码为 base64"""
    img = cv2.imread(str(image_path))
    if img is None:
        return None
    _, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return base64.b64encode(buf.tobytes()).decode()


def _build_fewshot_messages(
    references: List[Tuple[Path, List[dict]]],
) -> List[dict]:
    """构建少样本参考的多轮对话消息（user+assistant 交替）"""
    messages = []
    for ref_img_path, ref_detections in references:
        b64 = _encode_image(ref_img_path)
        if b64 is None:
            continue
        # user turn: 参考图
        messages.append({
            "role": "user",
            "content": [
                {"type": "image", "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": b64,
                }},
                {"type": "text", "text": "Annotate this screenshot."},
            ],
        })
        # assistant turn: 正确标注结果
        messages.append({
            "role": "assistant",
            "content": json.dumps(ref_detections, ensure_ascii=False),
        })
    return messages


def label_image(
    image_path: Path,
    classes: List[str],
    api_key: str,
    model: str = "claude-sonnet-4-6",
    game: str = "",
    references: Optional[List[Tuple[Path, List[dict]]]] = None,
) -> Optional[List[dict]]:
    """
    返回检测结果列表:
    [{"label": "button_confirm", "bbox": [x1, y1, x2, y2], "confidence": 0.9}, ...]
    bbox 为像素绝对坐标

    references: 少样本参考 [(image_path, detections_list), ...] — 已标注的示例
    """
    img = cv2.imread(str(image_path))
    if img is None:
        return None
    h, w = img.shape[:2]

    b64 = _encode_image(image_path)
    if b64 is None:
        return None

    # 优先使用游戏专属提示词
    game_prompt = _get_game_prompt(game, classes)
    if game_prompt:
        prompt = f"""{game_prompt}

Image size: {w}x{h} pixels

Respond with JSON array only:
[{{"label": "element_name", "bbox": [x1, y1, x2, y2], "confidence": 0.0-1.0}}]"""
    else:
        classes_str = ", ".join(f'"{c}"' for c in classes)
        prompt = f"""Detect these UI elements in the game screenshot: [{classes_str}]

For each element found, provide its pixel bounding box.
Image size: {w}x{h} pixels

Respond with JSON array only:
[{{"label": "element_name", "bbox": [x1, y1, x2, y2], "confidence": 0.0-1.0}}]

Rules:
- bbox values are integer pixel coordinates
- x1,y1 = top-left corner, x2,y2 = bottom-right corner
- Only include elements you can clearly see
- If nothing found, return []"""

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)

        # 构建消息列表：system prompt → [参考样例 ...] → 当前图片
        messages = []

        # 添加少样本参考（如果有）
        if references:
            # 第一条 user 消息包含说明 + 第一张参考图
            messages.extend(_build_fewshot_messages(references))

        # 当前待标注图片
        messages.append({
            "role": "user",
            "content": [
                {"type": "image", "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": b64,
                }},
                {"type": "text", "text": prompt if not references else "Annotate this screenshot."},
            ],
        })

        # 如果有参考样例，把详细提示词放到 system prompt 里
        system = SYSTEM_PROMPT
        if references:
            system = f"{SYSTEM_PROMPT}\n\n{prompt}"

        resp = client.messages.create(
            model=model,
            max_tokens=1024,
            system=system,
            messages=messages,
        )
        text = resp.content[0].text.strip()
        # 清理可能的代码块包裹
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        return json.loads(text)
    except Exception as e:
        print(f"  API error: {e}")
        return None


def bbox_to_yolo(bbox: List[int], img_w: int, img_h: int) -> Tuple[float, float, float, float]:
    """像素绝对坐标 → YOLO 归一化格式 (cx, cy, w, h)"""
    x1, y1, x2, y2 = bbox
    cx = ((x1 + x2) / 2) / img_w
    cy = ((y1 + y2) / 2) / img_h
    bw = (x2 - x1) / img_w
    bh = (y2 - y1) / img_h
    return cx, cy, bw, bh


def save_yolo_label(
    label_path: Path,
    detections: List[dict],
    classes: List[str],
    img_w: int,
    img_h: int,
):
    lines = []
    for det in detections:
        label = det.get("label", "")
        if label not in classes:
            continue
        class_id = classes.index(label)
        bbox = det.get("bbox", [])
        if len(bbox) != 4:
            continue
        cx, cy, bw, bh = bbox_to_yolo(bbox, img_w, img_h)
        # 边界检查
        if not (0 < bw <= 1 and 0 < bh <= 1 and 0 <= cx <= 1 and 0 <= cy <= 1):
            continue
        lines.append(f"{class_id} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")

    with open(label_path, "w") as f:
        f.write("\n".join(lines))


def visualize_labels(image_path: Path, label_path: Path, classes: List[str]) -> Path:
    """生成可视化验证图（带标注框）"""
    img = cv2.imread(str(image_path))
    if img is None or not label_path.exists():
        return image_path
    h, w = img.shape[:2]

    colors = [(0,255,0),(0,0,255),(255,0,0),(255,255,0),(0,255,255),(255,0,255)]

    with open(label_path) as f:
        for line in f:
            parts = line.strip().split()
            if len(parts) != 5:
                continue
            cid, cx, cy, bw, bh = int(parts[0]), *[float(x) for x in parts[1:]]
            x1 = int((cx - bw/2) * w)
            y1 = int((cy - bh/2) * h)
            x2 = int((cx + bw/2) * w)
            y2 = int((cy + bh/2) * h)
            color = colors[cid % len(colors)]
            cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
            label = classes[cid] if cid < len(classes) else str(cid)
            cv2.putText(img, label, (x1, y1-4), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)

    vis_path = image_path.parent.parent / "labels_vis" / image_path.name
    vis_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(vis_path), img)
    return vis_path


def run(game: str, classes_str: str, limit: int = 0, delay: float = 1.0, force: bool = False):
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        print("错误: 请设置 ANTHROPIC_API_KEY 环境变量")
        sys.exit(1)

    classes = [c.strip() for c in classes_str.split(",")]
    print(f"标注类别: {classes}")

    # 检查是否有游戏专属提示词
    game_prompt = _get_game_prompt(game, classes)
    if game_prompt:
        print(f"使用游戏专属提示词: {game}")
    else:
        print("使用通用提示词")

    raw_dir   = Path(f"models/datasets/{game}/images/raw")
    label_dir = Path(f"models/datasets/{game}/labels/raw")
    label_dir.mkdir(parents=True, exist_ok=True)

    images = sorted(raw_dir.glob("*.jpg"))
    if not images:
        images = sorted(raw_dir.glob("*.png"))
    if limit > 0:
        images = images[:limit]

    if not images:
        print(f"未找到图片: {raw_dir}")
        sys.exit(1)

    # --force 模式：删除旧标签和可视化
    if force:
        old_labels = list(label_dir.glob("*.txt"))
        if old_labels:
            for f in old_labels:
                f.unlink()
            print(f"已清空 {len(old_labels)} 个旧标签文件")
        vis_dir = Path(f"models/datasets/{game}/labels_vis")
        if vis_dir.exists():
            old_vis = list(vis_dir.glob("*"))
            for f in old_vis:
                f.unlink()
            print(f"已清空 {len(old_vis)} 个旧可视化文件")

    # 少样本参考：收集已成功标注的样例（最多保留 MAX_REFS 个，
    # 优先选择包含不同数量类别的图，覆盖更多场景）
    MAX_REFS = 3
    ref_examples: List[Tuple[Path, List[dict]]] = []  # [(image_path, detections), ...]

    # 加载已有参考（从 references/ 目录或已标注的图中自动选取）
    ref_dir = Path(f"models/datasets/{game}/references")
    if ref_dir.exists():
        for ref_json in sorted(ref_dir.glob("*.json"))[:MAX_REFS]:
            ref_img = raw_dir / (ref_json.stem + ".jpg")
            if not ref_img.exists():
                ref_img = raw_dir / (ref_json.stem + ".png")
            if ref_img.exists():
                with open(ref_json) as rf:
                    ref_dets = json.load(rf)
                ref_examples.append((ref_img, ref_dets))
        if ref_examples:
            print(f"已加载 {len(ref_examples)} 个参考样例")

    print(f"开始标注 {len(images)} 张图片...\n")
    success = 0
    total_boxes = 0

    for i, img_path in enumerate(images):
        label_path = label_dir / (img_path.stem + ".txt")
        if label_path.exists():
            print(f"[{i+1}/{len(images)}] 跳过（已标注）: {img_path.name}")
            success += 1
            continue

        img = cv2.imread(str(img_path))
        h, w = img.shape[:2]

        refs = ref_examples[:MAX_REFS] if ref_examples else None
        tag = f"(+{len(refs)}ref)" if refs else ""
        print(f"[{i+1}/{len(images)}] 标注{tag}: {img_path.name} ...", end=" ", flush=True)
        detections = label_image(img_path, classes, api_key, game=game, references=refs)

        if detections is None:
            print("失败")
            continue

        # 过滤出有效检测（label 在 classes 中的）
        valid_dets = [d for d in detections if d.get("label") in classes]

        save_yolo_label(label_path, detections, classes, w, h)
        visualize_labels(img_path, label_path, classes)

        n = len(valid_dets)
        total_boxes += n
        print(f"{n} 个目标")
        success += 1

        # 自动收集参考样例：选不同场景的图（不同类别数量）
        if len(ref_examples) < MAX_REFS and valid_dets:
            existing_counts = {len(r[1]) for r in ref_examples}
            if len(valid_dets) not in existing_counts:
                ref_examples.append((img_path, valid_dets))
                # 同时保存到 references/ 目录供下次使用
                ref_dir.mkdir(parents=True, exist_ok=True)
                with open(ref_dir / (img_path.stem + ".json"), "w") as rf:
                    json.dump(valid_dets, rf, ensure_ascii=False)
                print(f"  → 已保存为参考样例 ({len(ref_examples)}/{MAX_REFS})")

        if i < len(images) - 1:
            time.sleep(delay)  # 避免 API 速率限制

    print(f"\n标注完成: {success}/{len(images)} 张，共 {total_boxes} 个边界框")
    print(f"可视化验证: models/datasets/{game}/labels_vis/")
    print(f"\n下一步: python tools/dataset_builder.py --game {game} --classes \"{classes_str}\"")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--game",    required=True, help="游戏名称")
    parser.add_argument("--classes", required=True, help="类别列表，逗号分隔")
    parser.add_argument("--limit",   type=int, default=0, help="最多标注N张（0=全部）")
    parser.add_argument("--delay",   type=float, default=1.0, help="API调用间隔(秒)")
    parser.add_argument("--force",   action="store_true", help="强制重新标注（清空旧标签）")
    args = parser.parse_args()
    run(args.game, args.classes, args.limit, args.delay, args.force)
