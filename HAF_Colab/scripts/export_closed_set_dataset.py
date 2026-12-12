"""Read-only exporter: biz_center/runs/batches/ + config/lexicon/ -> HAF_Colab/datasets/closed_set_ocr/.

Strictly read-only on biz_center/runs/. Enforces:
  1. Labels 100% validated against biz_center/config/lexicon/<domain>.yaml;
  2. Strict batch_id split isolation (batch_overlap_check == 0);
  3. Self-contained cropped PNGs + optional single .zip bundle for fast `colab upload`;
  4. Manifest with lexicon_sha256, char_len distribution, and file fingerprints.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from biz_center.perception.closed_set_recognizer import estimate_text_ink_width_px
from biz_center.perception.lexicon_registry import LexiconRegistry

DEFAULT_BATCHES_DIR = REPO_ROOT / "biz_center" / "runs" / "batches"
DEFAULT_LEXICON_DIR = REPO_ROOT / "biz_center" / "config" / "lexicon"
DEFAULT_LAYOUT_YAML = REPO_ROOT / "biz_center" / "config" / "ui_layout_1024x768.yaml"
DEFAULT_OUT_ROOT = REPO_ROOT / "HAF_Colab" / "datasets" / "closed_set_ocr"


def _read_bgr(path: Path) -> np.ndarray | None:
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def _write_png(path: Path, img_bgr: np.ndarray) -> bool:
    ok, buf = cv2.imencode(".png", img_bgr)
    if not ok:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    buf.tofile(str(path))
    return True


def _load_coord_bar_roi(layout_yaml: Path) -> tuple[int, int, int, int]:
    if layout_yaml.is_file():
        cfg = yaml.safe_load(layout_yaml.read_text(encoding="utf-8")) or {}
        roi = (cfg.get("rois") or {}).get("coord_bar")
        if isinstance(roi, list) and len(roi) == 4:
            return int(roi[0]), int(roi[1]), int(roi[2]), int(roi[3])
    return (12, 22, 134, 20)


def _split_batches(batch_ids: list[str]) -> dict[str, str]:
    ordered = sorted(set(batch_ids))
    n = len(ordered)
    if n <= 1:
        return {b: "train" for b in ordered}
    if n == 2:
        return {ordered[0]: "train", ordered[1]: "val"}
    # Keep at least 1 val and 1 test batch when n >= 3
    test_count = max(1, round(n * 0.2))
    val_count = max(1, round(n * 0.2))
    train_count = max(1, n - test_count - val_count)
    mapping: dict[str, str] = {}
    for idx, bid in enumerate(ordered):
        if idx < train_count:
            mapping[bid] = "train"
        elif idx < train_count + val_count:
            mapping[bid] = "val"
        else:
            mapping[bid] = "test"
    return mapping


def _resolve_audit_image(batch_dir: Path, rel: str | None) -> Path | None:
    if not rel:
        return None
    cand = (batch_dir / "reports" / rel).resolve()
    if cand.is_file():
        return cand
    cand2 = (batch_dir / rel).resolve()
    if cand2.is_file():
        return cand2
    return None


def export_scenes_dataset(
    batches_dir: Path,
    lexicon_dir: Path,
    out_dir: Path,
    *,
    layout_yaml: Path = DEFAULT_LAYOUT_YAML,
    max_per_batch_scene: int = 120,
    make_zip: bool = True,
) -> dict[str, Any]:
    registry = LexiconRegistry(lexicon_dir)
    scene_lex = registry.scenes()
    rx, ry, rw, rh = _load_coord_bar_roi(layout_yaml)

    batch_dirs = sorted(p for p in batches_dir.iterdir() if p.is_dir()) if batches_dir.is_dir() else []
    batch_splits = _split_batches([b.name for b in batch_dirs])

    out_domain = out_dir / "scenes"
    img_root = out_domain / "images"
    splits_rows: dict[str, list[dict[str, Any]]] = {"train": [], "val": [], "test": []}
    class_counts: Counter[str] = Counter()
    len_counts: Counter[int] = Counter()
    split_batches_seen: dict[str, set[str]] = {"train": set(), "val": set(), "test": set()}
    skipped = Counter()

    for bdir in batch_dirs:
        act_file = bdir / "audit" / "actions.jsonl"
        if not act_file.is_file():
            continue
        split = batch_splits[bdir.name]
        per_scene_counter: Counter[str] = Counter()
        seen_hashes: set[str] = set()

        for line_no, raw in enumerate(act_file.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
            raw = raw.strip()
            if not raw:
                continue
            try:
                rec = json.loads(raw)
            except json.JSONDecodeError:
                skipped["bad_json"] += 1
                continue

            if not rec.get("spatial_fresh", True):
                skipped["stale_spatial"] += 1
                continue
            scene_raw = str(rec.get("scene") or "").strip()
            if not scene_lex.contains(scene_raw):
                skipped["outside_lexicon"] += 1
                continue
            if per_scene_counter[scene_raw] >= max_per_batch_scene:
                skipped["per_batch_cap"] += 1
                continue

            img_path = _resolve_audit_image(bdir, rec.get("before_image"))
            if img_path is None:
                skipped["missing_image"] += 1
                continue

            frame = _read_bgr(img_path)
            if frame is None or frame.shape[0] < ry + rh or frame.shape[1] < rx + rw:
                skipped["bad_frame"] += 1
                continue

            crop = frame[ry : ry + rh, rx : rx + rw]
            img_hash = hashlib.blake2s(crop.tobytes(), digest_size=8).hexdigest()
            if img_hash in seen_hashes:
                skipped["duplicate_crop"] += 1
                continue
            seen_hashes.add(img_hash)

            ink_w = estimate_text_ink_width_px(crop)
            entry = scene_lex.get(scene_raw)
            assert entry is not None

            rel_img = f"images/{split}/{entry.id:04d}_{img_hash}.png"
            if not _write_png(out_domain / rel_img, crop):
                skipped["write_failed"] += 1
                continue

            per_scene_counter[scene_raw] += 1
            class_counts[scene_raw] += 1
            len_counts[entry.char_len] += 1
            split_batches_seen[split].add(bdir.name)
            splits_rows[split].append({
                "schema_version": 1,
                "domain": "scenes",
                "image": rel_img,
                "label": scene_raw,
                "label_id": entry.id,
                "char_len": entry.char_len,
                "ink_width_px": round(ink_w, 1),
                "batch_id": bdir.name,
                "source_line": line_no,
            })

    out_domain.mkdir(parents=True, exist_ok=True)
    for split_name, rows in splits_rows.items():
        jsonl_path = out_domain / f"{split_name}.jsonl"
        with jsonl_path.open("w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    # Export full lexicon snapshot for Colab training (including zero-shot classes for synthetic augmentation)
    labels_spec = [
        {"id": e.id, "name": e.name, "char_len": e.char_len, "category": e.category}
        for e in sorted(scene_lex.entries.values(), key=lambda x: x.id)
    ]
    (out_domain / "lexicon_classes.json").write_text(
        json.dumps(labels_spec, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    overlap = {
        "train_val": len(split_batches_seen["train"] & split_batches_seen["val"]),
        "train_test": len(split_batches_seen["train"] & split_batches_seen["test"]),
        "val_test": len(split_batches_seen["val"] & split_batches_seen["test"]),
    }
    manifest = {
        "schema_version": 1,
        "domain": "scenes",
        "lexicon_sha256": scene_lex.sha256,
        "total_lexicon_classes": len(scene_lex.entries),
        "observed_real_classes": len(class_counts),
        "coord_bar_roi": [rx, ry, rw, rh],
        "split_counts": {k: len(v) for k, v in splits_rows.items()},
        "split_batches": {k: sorted(v) for k, v in split_batches_seen.items()},
        "batch_overlap_check": overlap,
        "char_len_counts": {str(k): int(v) for k, v in sorted(len_counts.items())},
        "top_classes": class_counts.most_common(30),
        "skipped": dict(skipped),
    }
    (out_domain / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    if make_zip:
        zip_path = out_dir / "scenes_dataset.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file_path in sorted(out_domain.rglob("*")):
                if file_path.is_file():
                    zf.write(file_path, arcname=str(file_path.relative_to(out_domain)).replace("\\", "/"))
        manifest["zip_bundle"] = str(zip_path)
        manifest["zip_size_mb"] = round(zip_path.stat().st_size / (1024 * 1024), 2)

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Export closed-set OCR crops from biz_center/runs/batches/")
    parser.add_argument("--domain", choices=["scenes"], default="scenes")
    parser.add_argument("--batches-dir", type=Path, default=DEFAULT_BATCHES_DIR)
    parser.add_argument("--lexicon-dir", type=Path, default=DEFAULT_LEXICON_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_ROOT)
    parser.add_argument("--max-per-batch-scene", type=int, default=120)
    parser.add_argument("--no-zip", action="store_true")
    args = parser.parse_args()

    manifest = export_scenes_dataset(
        args.batches_dir,
        args.lexicon_dir,
        args.out_dir,
        max_per_batch_scene=args.max_per_batch_scene,
        make_zip=not args.no_zip,
    )
    print(json.dumps(manifest, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
