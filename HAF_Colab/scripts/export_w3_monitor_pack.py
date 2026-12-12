"""Config-driven single-pass multi-ROI exporter: biz_center/runs/batches/ -> HAF_Colab/datasets/w3_monitor_pack/.

Reads biz_center/config/w3_monitor_rois.yaml and biz_center/config/lexicon/*.yaml.
Decodes each 1024x768 real frame ONCE and exports crops + split indices for all enabled W3 monitor tasks:
  - scenes        (R1_coord_bar)
  - battle_state  (R5a_battle_countdown + R5b_battle_center_ring -> hstack)
  - tracker_state (R2_quest_tracker)
  - ui_mode       (R4_ui_mode)

Guarantees:
  - Strict batch_id split isolation (batch_overlap_check == 0);
  - Self-contained crops + w3_monitor_rois.yaml snapshot + single w3_monitor_pack.zip for one-shot Colab upload.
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

from biz_center.perception.closed_set_recognizer import estimate_text_ink_width_px, extract_task_crop
from biz_center.perception.lexicon_registry import LexiconRegistry
from biz_center.perception.ui_detector import UIDetector

DEFAULT_BATCHES_DIR = REPO_ROOT / "biz_center" / "runs" / "batches"
DEFAULT_ROIS_YAML = REPO_ROOT / "biz_center" / "config" / "w3_monitor_rois.yaml"
DEFAULT_LEXICON_DIR = REPO_ROOT / "biz_center" / "config" / "lexicon"
DEFAULT_OUT_DIR = REPO_ROOT / "HAF_Colab" / "datasets" / "w3_monitor_pack"


def _read_bgr(path: Path) -> np.ndarray | None:
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None


def _write_img(path: Path, img_bgr: np.ndarray, *, ext: str = ".png") -> bool:
    params = [int(cv2.IMWRITE_JPEG_QUALITY), 90] if ext == ".jpg" else []
    ok, buf = cv2.imencode(ext, img_bgr, params)
    if not ok:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    buf.tofile(str(path))
    return True


def _split_batches(batch_ids: list[str]) -> dict[str, str]:
    ordered = sorted(set(batch_ids))
    n = len(ordered)
    if n <= 1:
        return {b: "train" for b in ordered}
    if n == 2:
        return {ordered[0]: "train", ordered[1]: "val"}
    test_count = max(1, round(n * 0.2))
    val_count = max(1, round(n * 0.2))
    train_count = max(1, n - test_count - val_count)
    out: dict[str, str] = {}
    for idx, bid in enumerate(ordered):
        if idx < train_count:
            out[bid] = "train"
        elif idx < train_count + val_count:
            out[bid] = "val"
        else:
            out[bid] = "test"
    return out


def _resolve_audit_image(batch_dir: Path, rel: str | None) -> Path | None:
    if not rel:
        return None
    for cand in ((batch_dir / "reports" / rel).resolve(), (batch_dir / rel).resolve()):
        if cand.is_file():
            return cand
    return None


def _infer_battle_and_ui_labels(frame: np.ndarray, ui: UIDetector, rec: dict[str, Any]) -> tuple[str, str]:
    """Derive weak-but-high-precision W3 labels for battle_state & ui_mode from real frame HUD markers."""
    mean_luma = float(np.mean(frame))
    if mean_luma < 10.0:
        return "not_in_battle", "TRANSITION_BLACK"

    has_sidebar = bool(ui.has_battle_sidebar(frame))
    if has_sidebar:
        return "battle_countdown", "BATTLE"

    stage = str(rec.get("stage") or "").lower()
    if "battle" in stage and not ui.has_tracker_title(frame):
        return "battle_animating", "BATTLE"

    if ui.is_map_panel_open(frame):
        return "not_in_battle", "MINIMAP"
    if any(k in stage for k in ("shop", "chamber", "buy")):
        return "not_in_battle", "SHOP"
    if any(k in stage for k in ("dialog", "master", "accept", "turn_in")):
        return "not_in_battle", "DIALOG"
    return "not_in_battle", "WORLD"


def _infer_tracker_state(rec: dict[str, Any], ui_mode: str, ui: UIDetector, frame: np.ndarray) -> str | None:
    if ui_mode != "WORLD":
        return "occluded"
    sub = str(rec.get("sub_type") or "").strip()
    if sub in ("patrol", "capture", "buy_item", "deliver", "return_master"):
        if not ui.has_tracker_title(frame):
            return "occluded"
        return sub
    if str(rec.get("stage") or "") in ("accept_next_shimen", "master_accept"):
        return "clear"
    return None


def export_w3_pack(
    batches_dir: Path,
    rois_yaml: Path,
    lexicon_dir: Path,
    out_dir: Path,
    *,
    selected_tasks: list[str] | None = None,
    max_frames_per_batch: int = 80,
    make_zip: bool = True,
) -> dict[str, Any]:
    cfg = yaml.safe_load(rois_yaml.read_text(encoding="utf-8"))
    all_tasks: dict[str, dict[str, Any]] = cfg.get("tasks") or {}
    active_tasks = {
        name: spec
        for name, spec in all_tasks.items()
        if spec.get("enabled", True) and (not selected_tasks or name in selected_tasks)
    }

    registry = LexiconRegistry(lexicon_dir)
    ui = UIDetector()

    batch_dirs = sorted(p for p in batches_dir.iterdir() if p.is_dir()) if batches_dir.is_dir() else []
    batch_splits = _split_batches([b.name for b in batch_dirs])

    task_rows: dict[str, dict[str, list[dict[str, Any]]]] = {
        tname: {"train": [], "val": [], "test": []} for tname in active_tasks
    }
    task_class_counts: dict[str, Counter[str]] = {tname: Counter() for tname in active_tasks}
    split_batches_seen: dict[str, set[str]] = {"train": set(), "val": set(), "test": set()}
    frames_processed = 0
    skipped = Counter()

    for bdir in batch_dirs:
        act_file = bdir / "audit" / "actions.jsonl"
        if not act_file.is_file():
            continue
        split = batch_splits[bdir.name]
        batch_frames = 0
        seen_img_paths: set[str] = set()

        for line_no, raw in enumerate(act_file.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
            if batch_frames >= max_frames_per_batch:
                break
            raw = raw.strip()
            if not raw:
                continue
            try:
                rec = json.loads(raw)
            except json.JSONDecodeError:
                skipped["bad_json"] += 1
                continue

            img_path = _resolve_audit_image(bdir, rec.get("before_image"))
            if img_path is None:
                skipped["missing_image"] += 1
                continue
            img_key = str(img_path)
            if img_key in seen_img_paths:
                continue
            seen_img_paths.add(img_key)

            frame = _read_bgr(img_path)
            if frame is None or frame.shape[0] < 768 or frame.shape[1] < 1024:
                skipped["bad_frame"] += 1
                continue

            frame_id = f"{bdir.name[-8:]}_{line_no:05d}"
            batch_frames += 1
            frames_processed += 1
            split_batches_seen[split].add(bdir.name)

            battle_lbl, ui_mode_lbl = _infer_battle_and_ui_labels(frame, ui, rec)
            tracker_lbl = _infer_tracker_state(rec, ui_mode_lbl, ui, frame)

            for tname, tspec in active_tasks.items():
                label: str | None = None
                extra: dict[str, Any] = {}

                if tname == "scenes":
                    if rec.get("spatial_fresh", True) and ui_mode_lbl in ("WORLD", "DIALOG", "SHOP"):
                        cand = str(rec.get("scene") or "").strip()
                        if registry.scenes().contains(cand):
                            label = cand
                            entry = registry.scenes().get(cand)
                            if entry is not None:
                                extra["char_len"] = entry.char_len
                elif tname == "battle_state":
                    label = battle_lbl
                elif tname == "ui_mode":
                    label = ui_mode_lbl
                elif tname == "tracker_state":
                    label = tracker_lbl

                if not label:
                    continue

                in_size = tuple(int(v) for v in tspec["input_size"])
                crop = extract_task_crop(
                    frame,
                    tspec["rois"],
                    combine_mode=str(tspec.get("combine_mode") or "single"),
                    input_size=in_size,
                )
                if crop is None:
                    continue

                if tname == "scenes":
                    raw_roi_crop = extract_task_crop(frame, tspec["rois"], combine_mode="single", input_size=None)
                    if raw_roi_crop is not None:
                        extra["ink_width_px"] = round(estimate_text_ink_width_px(raw_roi_crop), 1)

                ext = ".png" if tname == "scenes" else ".jpg"
                rel_img = f"crops/{tname}/{split}/{frame_id}{ext}"
                if not _write_img(out_dir / rel_img, crop, ext=ext):
                    continue

                task_class_counts[tname][label] += 1
                task_rows[tname][split].append({
                    "schema_version": 1,
                    "task": tname,
                    "image": rel_img,
                    "label": label,
                    "batch_id": bdir.name,
                    "frame_id": frame_id,
                    **extra,
                })

    out_dir.mkdir(parents=True, exist_ok=True)
    # Persist config snapshot & lexicon snapshots inside the self-contained pack
    (out_dir / "w3_monitor_rois.yaml").write_text(rois_yaml.read_text(encoding="utf-8"), encoding="utf-8")

    lex_snap_dir = out_dir / "lexicon_snapshot"
    lex_snap_dir.mkdir(parents=True, exist_ok=True)
    lex_shas: dict[str, str] = {}
    for dom in ("scenes", "items", "pets"):
        if registry.has_domain(dom):
            ld = registry.domain(dom)
            lex_shas[dom] = ld.sha256
            classes_list = [
                {"id": e.id, "name": e.name, "char_len": e.char_len, "category": e.category}
                for e in sorted(ld.entries.values(), key=lambda x: x.id)
            ]
            (lex_snap_dir / f"{dom}.json").write_text(
                json.dumps(classes_list, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

    tasks_dir = out_dir / "tasks"
    tasks_dir.mkdir(parents=True, exist_ok=True)
    task_summary: dict[str, Any] = {}
    for tname, splits in task_rows.items():
        for sp_name, rows in splits.items():
            out_jsonl = tasks_dir / f"{tname}_{sp_name}.jsonl"
            with out_jsonl.open("w", encoding="utf-8") as fh:
                for row in rows:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        task_summary[tname] = {
            "split_counts": {k: len(v) for k, v in splits.items()},
            "class_counts": dict(task_class_counts[tname].most_common(30)),
        }

    overlap = {
        "train_val": len(split_batches_seen["train"] & split_batches_seen["val"]),
        "train_test": len(split_batches_seen["train"] & split_batches_seen["test"]),
        "val_test": len(split_batches_seen["val"] & split_batches_seen["test"]),
    }
    manifest = {
        "schema_version": 1,
        "pack_name": "w3_monitor_pack",
        "frames_processed": frames_processed,
        "active_tasks": list(active_tasks.keys()),
        "lexicon_sha256": lex_shas,
        "split_batches": {k: sorted(v) for k, v in split_batches_seen.items()},
        "batch_overlap_check": overlap,
        "tasks": task_summary,
        "skipped": dict(skipped),
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    if make_zip:
        zip_path = out_dir.parent / "w3_monitor_pack.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file_path in sorted(out_dir.rglob("*")):
                if file_path.is_file():
                    zf.write(file_path, arcname=str(file_path.relative_to(out_dir)).replace("\\", "/"))
        manifest["zip_bundle"] = str(zip_path)
        manifest["zip_size_mb"] = round(zip_path.stat().st_size / (1024 * 1024), 2)

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Config-driven single-pass multi-ROI W3 monitor pack exporter")
    parser.add_argument("--batches-dir", type=Path, default=DEFAULT_BATCHES_DIR)
    parser.add_argument("--rois-yaml", type=Path, default=DEFAULT_ROIS_YAML)
    parser.add_argument("--lexicon-dir", type=Path, default=DEFAULT_LEXICON_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--tasks", type=str, default="", help="Comma-separated task subset (default: all enabled)")
    parser.add_argument("--max-frames-per-batch", type=int, default=80)
    parser.add_argument("--no-zip", action="store_true")
    args = parser.parse_args()

    selected = [t.strip() for t in args.tasks.split(",") if t.strip()] or None
    manifest = export_w3_pack(
        args.batches_dir,
        args.rois_yaml,
        args.lexicon_dir,
        args.out_dir,
        selected_tasks=selected,
        max_frames_per_batch=args.max_frames_per_batch,
        make_zip=not args.no_zip,
    )
    print(json.dumps(manifest, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
