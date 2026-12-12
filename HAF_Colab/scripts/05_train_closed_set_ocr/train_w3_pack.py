"""Config-driven multi-head trainer: one w3_monitor_pack.zip -> multiple lightweight ONNX artifacts.

Consumes the frozen w3_monitor_pack (exported by export_w3_monitor_pack.py) and trains one independent
lightweight TinyMonitorCNN -> ONNX artifact per configured task (scenes, battle_state, tracker_state, ui_mode).

Usage on Colab (`colab run --gpu L4`):
  python train_w3_pack.py --zip-path /content/w3_monitor_pack.zip --tasks scenes,battle_state,tracker_state,ui_mode
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
import yaml
from PIL import Image, ImageDraw, ImageFont
from torch.utils.data import DataLoader, Dataset

MEAN = [0.5, 0.5, 0.5]
STD = [0.5, 0.5, 0.5]


def _find_cjk_font() -> str | None:
    for cand in (
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "C:/Windows/Fonts/simsun.ttc",
        "C:/Windows/Fonts/msyh.ttc",
    ):
        if Path(cand).is_file():
            return cand
    return None


def _render_synthetic_scene(scene_name: str, font_path: str | None, rng: random.Random) -> np.ndarray:
    w, h = 134, 20
    arr = np.full(
        (h, w, 3),
        (rng.randint(12, 50), rng.randint(18, 58), rng.randint(24, 70)),
        dtype=np.uint8,
    )
    noise = rng.randint(0, 8)
    if noise > 0:
        delta = np.random.randint(-noise, noise + 1, size=arr.shape, dtype=np.int16)
        arr = np.clip(arr.astype(np.int16) + delta, 0, 255).astype(np.uint8)
    pil = Image.fromarray(arr, mode="RGB")
    draw = ImageDraw.Draw(pil)
    font = ImageFont.truetype(font_path, size=rng.choice([12, 13])) if font_path else ImageFont.load_default()
    text = f"{scene_name}[{rng.randint(1, 350)},{rng.randint(1, 250)}]"
    ox, oy = rng.randint(1, 5), rng.randint(1, 4)
    color = (rng.randint(215, 255), rng.randint(215, 255), rng.randint(195, 255))
    draw.text((ox + 1, oy + 1), text, fill=(10, 10, 10), font=font)
    draw.text((ox, oy), text, fill=color, font=font)
    bgr = cv2.cvtColor(np.array(pil, dtype=np.uint8), cv2.COLOR_RGB2BGR)
    ok, enc = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), rng.randint(68, 95)])
    if ok:
        dec = cv2.imdecode(enc, cv2.IMREAD_COLOR)
        if dec is not None:
            bgr = dec
    return bgr


class TinyMonitorCNN(nn.Module):
    """Lightweight CNN (~250KB) for < 3ms CPU ONNX inference across arbitrary fixed ROI sizes."""

    def __init__(self, num_classes: int) -> None:
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(3, 32, kernel_size=3, stride=1, padding=1, bias=False),
            nn.BatchNorm2d(32),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2),
            nn.Conv2d(32, 64, kernel_size=3, stride=1, padding=1, bias=False),
            nn.BatchNorm2d(64),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2),
            nn.Conv2d(64, 128, kernel_size=3, stride=1, padding=1, bias=False),
            nn.BatchNorm2d(128),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2),
            nn.Conv2d(128, 192, kernel_size=3, stride=1, padding=1, bias=False),
            nn.BatchNorm2d(192),
            nn.ReLU(inplace=True),
            nn.AdaptiveAvgPool2d((1, 1)),
        )
        self.classifier = nn.Sequential(
            nn.Dropout(0.15),
            nn.Linear(192, num_classes),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.classifier(self.features(x).flatten(1))


def _preprocess(img_bgr: np.ndarray, in_w: int, in_h: int, *, augment: bool, rng: random.Random) -> np.ndarray:
    img = img_bgr
    if augment and rng.random() < 0.5:
        alpha = rng.uniform(0.88, 1.12)
        beta = rng.uniform(-10.0, 10.0)
        img = np.clip(img.astype(np.float32) * alpha + beta, 0, 255).astype(np.uint8)
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    resized = cv2.resize(rgb, (in_w, in_h), interpolation=cv2.INTER_AREA)
    arr = resized.astype(np.float32) / 255.0
    arr = (arr - np.asarray(MEAN, dtype=np.float32)) / np.asarray(STD, dtype=np.float32)
    return np.transpose(arr, (2, 0, 1)).astype(np.float32)


class PackTaskDataset(Dataset):
    def __init__(
        self,
        samples: list[tuple[np.ndarray, int]],
        in_w: int,
        in_h: int,
        *,
        augment: bool = False,
        seed: int = 42,
    ) -> None:
        self.samples = samples
        self.in_w = in_w
        self.in_h = in_h
        self.augment = augment
        self.rng = random.Random(seed)

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int) -> tuple[torch.Tensor, int]:
        img, y = self.samples[idx]
        return torch.from_numpy(_preprocess(img, self.in_w, self.in_h, augment=self.augment, rng=self.rng)), y


def _load_task_split(
    pack_dir: Path,
    task_name: str,
    split_name: str,
    name_to_idx: dict[str, int],
) -> list[tuple[np.ndarray, int]]:
    jsonl = pack_dir / "tasks" / f"{task_name}_{split_name}.jsonl"
    if not jsonl.is_file():
        return []
    out: list[tuple[np.ndarray, int]] = []
    for line in jsonl.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        lbl = row.get("label")
        if lbl not in name_to_idx:
            continue
        raw = np.fromfile(str(pack_dir / row["image"]), dtype=np.uint8)
        img = cv2.imdecode(raw, cv2.IMREAD_COLOR) if raw.size else None
        if img is not None:
            out.append((img, name_to_idx[lbl]))
    return out


@torch.no_grad()
def _eval(model: nn.Module, loader: DataLoader, device: str, min_conf: float) -> dict[str, float]:
    model.eval()
    total = correct = accepted = false_accept = 0
    for x, y in loader:
        x, y = x.to(device), y.to(device)
        probs = F.softmax(model(x), dim=-1)
        confs, preds = probs.max(dim=-1)
        total += int(y.size(0))
        correct += int((preds == y).sum().item())
        mask = confs >= min_conf
        accepted += int(mask.sum().item())
        false_accept += int((mask & (preds != y)).sum().item())
    return {
        "total": total,
        "top1_acc": round(correct / max(total, 1), 4),
        "coverage": round(accepted / max(total, 1), 4),
        "false_accept_rate": round(false_accept / max(accepted, 1), 4),
    }


def train_single_task(
    pack_dir: Path,
    pack_manifest: dict[str, Any],
    task_name: str,
    tspec: dict[str, Any],
    out_root: Path,
    *,
    epochs: int,
    batch_size: int,
    lr: float,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    in_w, in_h = int(tspec["input_size"][0]), int(tspec["input_size"][1])
    min_conf = float(tspec.get("min_confidence", 0.85))
    label_source = str(tspec.get("label_source") or "")
    lexicon_sha = None

    if label_source.startswith("lexicon:"):
        dom = label_source.split(":", 1)[1]
        classes_meta = json.loads((pack_dir / "lexicon_snapshot" / f"{dom}.json").read_text(encoding="utf-8"))
        ordered_names = [c["name"] for c in classes_meta]
        lexicon_sha = (pack_manifest.get("lexicon_sha256") or {}).get(dom)
    else:
        ordered_names = [str(c) for c in (tspec.get("classes") or [])]

    name_to_idx = {n: i for i, n in enumerate(ordered_names)}
    train_samples = _load_task_split(pack_dir, task_name, "train", name_to_idx)
    val_samples = _load_task_split(pack_dir, task_name, "val", name_to_idx)
    test_samples = _load_task_split(pack_dir, task_name, "test", name_to_idx)

    if not train_samples:
        return {"task": task_name, "skipped": True, "reason": "no_train_samples"}

    # 对 scenes 闭集叠加 12px 像素字合成增强，确保 70 类全覆盖且真实样本权重充足
    if task_name == "scenes":
        rng = random.Random(2026)
        font_path = _find_cjk_font()
        # 适度过采样实机样本，同时为全部 70 类补齐合成样本
        real_copy = list(train_samples)
        train_samples.extend(real_copy)
        for name, idx in name_to_idx.items():
            for _ in range(24):
                train_samples.append((_render_synthetic_scene(name, font_path, rng), idx))

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = TinyMonitorCNN(num_classes=len(ordered_names)).to(device)
    train_loader = DataLoader(
        PackTaskDataset(train_samples, in_w, in_h, augment=True),
        batch_size=min(batch_size, max(1, len(train_samples))),
        shuffle=True,
    )
    val_loader = (
        DataLoader(PackTaskDataset(val_samples, in_w, in_h, augment=False), batch_size=batch_size)
        if val_samples
        else None
    )
    test_loader = (
        DataLoader(PackTaskDataset(test_samples, in_w, in_h, augment=False), batch_size=batch_size)
        if test_samples
        else None
    )

    # 轻度平滑逆频类别权重，缓解少数类样本不平衡
    counts = np.zeros(len(ordered_names), dtype=np.float32)
    for _, lbl_idx in train_samples:
        counts[lbl_idx] += 1.0
    present = counts > 0
    weights = np.ones(len(ordered_names), dtype=np.float32)
    if np.any(present):
        med = float(np.median(counts[present]))
        weights[present] = np.clip(np.sqrt(med / np.maximum(counts[present], 1.0)), 0.5, 4.0)
    class_weights = torch.from_numpy(weights).to(device)

    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs))
    best_score = -1.0
    best_state = None
    for ep in range(1, epochs + 1):
        model.train()
        for x, y in train_loader:
            x, y = x.to(device), y.to(device)
            opt.zero_grad()
            loss = F.cross_entropy(model(x), y, weight=class_weights, label_smoothing=0.03)
            loss.backward()
            opt.step()
        sched.step()
        if val_loader is not None:
            vm = _eval(model, val_loader, device, min_conf)
            score = vm["top1_acc"] + 0.15 * vm["coverage"] - 2.0 * vm["false_accept_rate"]
            if score >= best_score:
                best_score = score
                best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}

    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval().cpu()

    val_final = _eval(model, val_loader, "cpu", min_conf) if val_loader else None
    test_final = _eval(model, test_loader, "cpu", min_conf) if test_loader else None

    task_out = out_root / task_name
    task_out.mkdir(parents=True, exist_ok=True)
    onnx_path = task_out / "model.onnx"
    dummy = torch.randn(1, 3, in_h, in_w, dtype=torch.float32)
    torch.onnx.export(
        model,
        dummy,
        str(onnx_path),
        input_names=["input"],
        output_names=["logits"],
        dynamic_axes={"input": {0: "batch"}, "logits": {0: "batch"}},
        opset_version=17,
    )

    labels_json = {str(i): name for i, name in enumerate(ordered_names)}
    preprocess_json = {
        "input_width": in_w,
        "input_height": in_h,
        "rgb": True,
        "mean": MEAN,
        "std": STD,
        "min_confidence": min_conf,
        "use_length_mask": bool(tspec.get("use_length_mask", False)),
        "combine_mode": str(tspec.get("combine_mode") or "single"),
        "rois": tspec["rois"],
    }
    manifest_out = {
        "schema_version": 1,
        "domain": task_name,
        "monitor_domain": tspec.get("monitor_domain", ""),
        "model_version": time.strftime(f"{task_name}-cnn-%Y%m%d-%H%M%S"),
        "lexicon_sha256": lexicon_sha,
        "num_classes": len(ordered_names),
        "train_samples": len(train_samples),
        "val_metrics": val_final,
        "test_metrics": test_final,
        "train_sec": round(time.perf_counter() - t0, 1),
    }

    (task_out / "labels.json").write_text(json.dumps(labels_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (task_out / "preprocess.json").write_text(json.dumps(preprocess_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (task_out / "manifest.json").write_text(json.dumps(manifest_out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest_out


def main() -> None:
    parser = argparse.ArgumentParser(description="Train multiple W3 monitor ONNX heads from one w3_monitor_pack")
    parser.add_argument("--pack-dir", type=Path, default=Path("/content/w3_monitor_pack"))
    parser.add_argument("--zip-path", type=Path, default=Path("/content/w3_monitor_pack.zip"))
    parser.add_argument("--out-dir", type=Path, default=Path("/content/output/w3_monitor"))
    parser.add_argument("--tasks", type=str, default="", help="Comma-separated tasks (default: all enabled in YAML)")
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--lr", type=float, default=1.5e-3)
    args = parser.parse_args()

    if not (args.pack_dir / "manifest.json").is_file() and args.zip_path.is_file():
        args.pack_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(args.zip_path, "r") as zf:
            zf.extractall(args.pack_dir)
        print(f"Extracted {args.zip_path} -> {args.pack_dir}")

    pack_manifest = json.loads((args.pack_dir / "manifest.json").read_text(encoding="utf-8"))
    rois_cfg = yaml.safe_load((args.pack_dir / "w3_monitor_rois.yaml").read_text(encoding="utf-8"))
    all_tasks = rois_cfg.get("tasks") or {}
    requested = [t.strip() for t in args.tasks.split(",") if t.strip()]
    target_tasks = requested or [k for k, v in all_tasks.items() if v.get("enabled", True)]

    summary = []
    for tname in target_tasks:
        if tname not in all_tasks:
            print(f"[WARN] Unknown task {tname}, skipping")
            continue
        res = train_single_task(
            args.pack_dir,
            pack_manifest,
            tname,
            all_tasks[tname],
            args.out_dir,
            epochs=args.epochs,
            batch_size=args.batch_size,
            lr=args.lr,
        )
        print(f"[{tname}] -> {json.dumps(res, ensure_ascii=False)}")
        summary.append(res)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "multi_head_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
