"""Colab GPU training script: lightweight closed-set CNN for top-left scene names -> ONNX.

Usage on Colab (via `colab run --gpu L4` or notebook):
  1. Upload HAF_Colab/datasets/closed_set_ocr/scenes_dataset.zip to /content/scenes_dataset.zip
     (or mount Google Drive at /content/drive/MyDrive/HAF_Colab/datasets/closed_set_ocr/scenes)
  2. Run this script -> produces /content/output/scenes/{model.onnx, labels.json, preprocess.json, manifest.json}
  3. Download to local HAF_Colab/artifacts/closed_set_ocr/scenes/ and run verify_and_promote.py.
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
from PIL import Image, ImageDraw, ImageFont
from torch.utils.data import DataLoader, Dataset

INPUT_W = 128
INPUT_H = 32
MEAN = [0.5, 0.5, 0.5]
STD = [0.5, 0.5, 0.5]


class TinySceneCNN(nn.Module):
    """~250KB lightweight CNN designed for < 3ms CPU ONNX inference on 128x32 crops."""

    def __init__(self, num_classes: int) -> None:
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(3, 32, kernel_size=3, stride=1, padding=1, bias=False),
            nn.BatchNorm2d(32),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2),  # 64x16
            nn.Conv2d(32, 64, kernel_size=3, stride=1, padding=1, bias=False),
            nn.BatchNorm2d(64),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2),  # 32x8
            nn.Conv2d(64, 128, kernel_size=3, stride=1, padding=1, bias=False),
            nn.BatchNorm2d(128),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2),  # 16x4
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
        feat = self.features(x).flatten(1)
        return self.classifier(feat)


def _find_cjk_font() -> str | None:
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "C:/Windows/Fonts/simsun.ttc",
        "C:/Windows/Fonts/msyh.ttc",
    ]
    for cand in candidates:
        if Path(cand).is_file():
            return cand
    return None


def _render_synthetic_scene_crop(scene_name: str, font_path: str | None, rng: random.Random) -> np.ndarray:
    """Synthesize a 134x20 top-left coord_bar crop with random coords, dark UI bg, and JPEG/4:2:0 noise."""
    w, h = 134, 20
    bg_r = rng.randint(12, 48)
    bg_g = rng.randint(18, 56)
    bg_b = rng.randint(24, 68)
    arr = np.full((h, w, 3), (bg_r, bg_g, bg_b), dtype=np.uint8)
    noise = rng.randint(0, 8)
    if noise > 0:
        delta = np.random.randint(-noise, noise + 1, size=arr.shape, dtype=np.int16)
        arr = np.clip(arr.astype(np.int16) + delta, 0, 255).astype(np.uint8)

    pil = Image.fromarray(arr, mode="RGB")
    draw = ImageDraw.Draw(pil)
    font = ImageFont.truetype(font_path, size=rng.choice([12, 13])) if font_path else ImageFont.load_default()
    rx, ry = rng.randint(1, 350), rng.randint(1, 250)
    text = f"{scene_name}[{rx},{ry}]"
    ox, oy = rng.randint(1, 5), rng.randint(1, 4)
    color = (rng.randint(220, 255), rng.randint(220, 255), rng.randint(200, 255))
    draw.text((ox + 1, oy + 1), text, fill=(10, 10, 10), font=font)
    draw.text((ox, oy), text, fill=color, font=font)
    rgb = np.array(pil, dtype=np.uint8)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    # Simulate HDMI 4:2:0 / JPEG compression artifacts
    q = rng.randint(65, 95)
    ok, enc = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), q])
    if ok:
        dec = cv2.imdecode(enc, cv2.IMREAD_COLOR)
        if dec is not None:
            bgr = dec
    return bgr


def _preprocess_bgr(img_bgr: np.ndarray, *, augment: bool, rng: random.Random) -> np.ndarray:
    img = img_bgr
    if augment:
        if rng.random() < 0.5:
            alpha = rng.uniform(0.85, 1.15)
            beta = rng.uniform(-12.0, 12.0)
            img = np.clip(img.astype(np.float32) * alpha + beta, 0, 255).astype(np.uint8)
        if rng.random() < 0.35:
            dx = rng.randint(-2, 2)
            dy = rng.randint(-1, 1)
            mat = np.float32([[1, 0, dx], [0, 1, dy]])
            img = cv2.warpAffine(img, mat, (img.shape[1], img.shape[0]), borderMode=cv2.BORDER_REPLICATE)
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    resized = cv2.resize(rgb, (INPUT_W, INPUT_H), interpolation=cv2.INTER_AREA)
    arr = resized.astype(np.float32) / 255.0
    arr = (arr - np.asarray(MEAN, dtype=np.float32)) / np.asarray(STD, dtype=np.float32)
    return np.transpose(arr, (2, 0, 1)).astype(np.float32)


class SceneCropDataset(Dataset):
    def __init__(
        self,
        samples: list[tuple[np.ndarray, int]],
        *,
        augment: bool = False,
        seed: int = 42,
    ) -> None:
        self.samples = samples
        self.augment = augment
        self.rng = random.Random(seed)

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int) -> tuple[torch.Tensor, int]:
        img_bgr, label_idx = self.samples[idx]
        tensor = _preprocess_bgr(img_bgr, augment=self.augment, rng=self.rng)
        return torch.from_numpy(tensor), label_idx


def _load_real_split(data_dir: Path, split_name: str, name_to_idx: dict[str, int]) -> list[tuple[np.ndarray, int]]:
    jsonl = data_dir / f"{split_name}.jsonl"
    if not jsonl.is_file():
        return []
    out: list[tuple[np.ndarray, int]] = []
    for line in jsonl.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        lbl = row["label"]
        if lbl not in name_to_idx:
            continue
        img_path = data_dir / row["image"]
        raw = np.fromfile(str(img_path), dtype=np.uint8)
        img = cv2.imdecode(raw, cv2.IMREAD_COLOR) if raw.size else None
        if img is not None:
            out.append((img, name_to_idx[lbl]))
    return out


@torch.no_grad()
def evaluate_model(
    model: nn.Module,
    loader: DataLoader,
    device: str,
    min_confidence: float = 0.85,
) -> dict[str, float]:
    model.eval()
    total = 0
    correct = 0
    accepted = 0
    false_accept = 0
    for x, y in loader:
        x, y = x.to(device), y.to(device)
        logits = model(x)
        probs = F.softmax(logits, dim=-1)
        confs, preds = probs.max(dim=-1)
        total += int(y.size(0))
        correct += int((preds == y).sum().item())
        mask = confs >= min_confidence
        accepted += int(mask.sum().item())
        false_accept += int((mask & (preds != y)).sum().item())
    return {
        "total": total,
        "top1_acc": round(correct / max(total, 1), 4),
        "coverage": round(accepted / max(total, 1), 4),
        "false_accept_rate": round(false_accept / max(accepted, 1), 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Train lightweight closed-set scene CNN and export ONNX")
    parser.add_argument("--data-dir", type=Path, default=Path("/content/scenes_data"))
    parser.add_argument("--zip-path", type=Path, default=Path("/content/scenes_dataset.zip"))
    parser.add_argument("--out-dir", type=Path, default=Path("/content/output/scenes"))
    parser.add_argument("--epochs", type=int, default=25)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--lr", type=float, default=1.5e-3)
    parser.add_argument("--synth-per-class", type=int, default=40)
    parser.add_argument("--min-confidence", type=float, default=0.85)
    args = parser.parse_args()

    t0 = time.perf_counter()
    if not (args.data_dir / "manifest.json").is_file() and args.zip_path.is_file():
        args.data_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(args.zip_path, "r") as zf:
            zf.extractall(args.data_dir)
        print(f"Extracted {args.zip_path} -> {args.data_dir}")

    manifest_in = json.loads((args.data_dir / "manifest.json").read_text(encoding="utf-8"))
    classes = json.loads((args.data_dir / "lexicon_classes.json").read_text(encoding="utf-8"))
    ordered_names = [c["name"] for c in classes]
    name_to_idx = {name: i for i, name in enumerate(ordered_names)}

    train_samples = _load_real_split(args.data_dir, "train", name_to_idx)
    val_samples = _load_real_split(args.data_dir, "val", name_to_idx)
    test_samples = _load_real_split(args.data_dir, "test", name_to_idx)
    print(f"Real splits: train={len(train_samples)}, val={len(val_samples)}, test={len(test_samples)}")

    # Synthetic 12px pixel-font augmentation to guarantee 100% lexicon coverage
    rng = random.Random(2026)
    font_path = _find_cjk_font()
    print(f"Synthetic CJK font: {font_path}")
    for name, idx in name_to_idx.items():
        for _ in range(args.synth_per_class):
            train_samples.append((_render_synthetic_scene_crop(name, font_path, rng), idx))
    if not val_samples:
        for name, idx in name_to_idx.items():
            for _ in range(4):
                val_samples.append((_render_synthetic_scene_crop(name, font_path, rng), idx))

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = TinySceneCNN(num_classes=len(ordered_names)).to(device)
    train_loader = DataLoader(SceneCropDataset(train_samples, augment=True), batch_size=args.batch_size, shuffle=True)
    val_loader = DataLoader(SceneCropDataset(val_samples, augment=False), batch_size=args.batch_size)
    test_loader = DataLoader(SceneCropDataset(test_samples, augment=False), batch_size=args.batch_size) if test_samples else None

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs)

    best_acc = -1.0
    best_state = None
    for ep in range(1, args.epochs + 1):
        model.train()
        total_loss = 0.0
        for x, y in train_loader:
            x, y = x.to(device), y.to(device)
            opt.zero_grad()
            loss = F.cross_entropy(model(x), y, label_smoothing=0.05)
            loss.backward()
            opt.step()
            total_loss += float(loss.item())
        sched.step()
        val_metrics = evaluate_model(model, val_loader, device, min_confidence=args.min_confidence)
        if val_metrics["top1_acc"] >= best_acc:
            best_acc = val_metrics["top1_acc"]
            best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}
        if ep == 1 or ep % 5 == 0 or ep == args.epochs:
            print(f"Epoch {ep:02d}/{args.epochs} loss={total_loss/max(len(train_loader),1):.4f} val={val_metrics}")

    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval().cpu()

    val_final = evaluate_model(model, val_loader, "cpu", min_confidence=args.min_confidence)
    test_final = evaluate_model(model, test_loader, "cpu", min_confidence=args.min_confidence) if test_loader else None

    args.out_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = args.out_dir / "model.onnx"
    dummy = torch.randn(1, 3, INPUT_H, INPUT_W, dtype=torch.float32)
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
        "input_width": INPUT_W,
        "input_height": INPUT_H,
        "rgb": True,
        "mean": MEAN,
        "std": STD,
        "min_confidence": args.min_confidence,
        "ink_tolerance_px": 5.0,
        "coord_bar_roi": manifest_in.get("coord_bar_roi", [12, 22, 134, 20]),
    }
    out_manifest = {
        "schema_version": 1,
        "domain": "scenes",
        "model_version": time.strftime("scenes-cnn-%Y%m%d-%H%M%S"),
        "lexicon_sha256": manifest_in["lexicon_sha256"],
        "num_classes": len(ordered_names),
        "val_metrics": val_final,
        "test_metrics": test_final,
        "train_sec": round(time.perf_counter() - t0, 1),
    }

    (args.out_dir / "labels.json").write_text(json.dumps(labels_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (args.out_dir / "preprocess.json").write_text(json.dumps(preprocess_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (args.out_dir / "manifest.json").write_text(json.dumps(out_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Exported ONNX artifact -> {args.out_dir} ({onnx_path.stat().st_size / 1024:.1f} KB)")

    drive_out = Path("/content/drive/MyDrive/HAF_Colab/artifacts/closed_set_ocr/scenes")
    if drive_out.parent.parent.parent.exists():
        if drive_out.exists():
            shutil.rmtree(drive_out)
        shutil.copytree(args.out_dir, drive_out)
        print(f"Synced to Google Drive -> {drive_out}")


if __name__ == "__main__":
    main()
