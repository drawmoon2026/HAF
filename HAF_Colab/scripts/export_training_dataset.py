"""Multi-campaign 3-track training dataset exporter (REPORT_SPEC v2.1 -> HAF_Colab/datasets/).

Strictly read-only on biz_center/runs/. Consumes audit/actions.jsonl (v2 / v2.1) and produces:
  1. vlm_grounding/{train,val,test}.jsonl   (Image + Instruction Prompt -> HitBox / Key action)
  2. spatial_nav/{train,val,test}.jsonl     (CELL map + scene/role_xy -> world/minimap navigation target)
  3. distillation/v21_hard_cases.jsonl      (failed / effect_ok=False / recovery samples for teacher distillation)
  4. manifest.json                          (counts, campaign breakdown, SHA-256 fingerprints)

Supports multi-campaign routing (shimen, shanhe, yabiao, baotu, zhuagui, lingdang, fuben, generic)
and enforces strict PII/leak sanitization matching HAF_Colab/scripts/export_shimen_dataset.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

RUNS_DIR = Path(r"D:\project\HAF\biz_center\runs")
OUT_ROOT = Path(r"D:\project\HAF\HAF_Colab\datasets")

PII_OR_LEAK_KEYS: frozenset[str] = frozenset({
    "account",
    "account_id",
    "role",
    "role_id",
    "run",
    "run_id",
    "batch",
    "batch_id",
    "slot",
    "slot_id",
    "machine_id",
    "device_id",
    "call_stack",
})


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _infer_campaign_type(batch_name: str, record: dict[str, Any]) -> str:
    explicit = str(record.get("campaign_type") or "").strip()
    if explicit:
        return explicit
    prefix = batch_name.split("-", 1)[0].lower()
    if prefix in {"shimen", "shanhe", "yabiao", "baotu", "zhuagui", "lingdang", "fuben"}:
        return prefix
    return "generic"


def _build_grounding_prompt(rec: dict[str, Any], campaign_type: str) -> str:
    parts = [f"玩法={campaign_type}", f"模式={rec.get('play_mode') or 'solo'}"]
    if rec.get("sub_type"):
        parts.append(f"子任务={rec['sub_type']}")
    if rec.get("stage"):
        parts.append(f"阶段={rec['stage']}")
    if rec.get("intent"):
        parts.append(f"意图={rec['intent']}")
    if rec.get("target_label"):
        parts.append(f"目标={rec['target_label']}")
    if rec.get("spatial_fresh", True) and rec.get("scene"):
        xy = rec.get("role_xy")
        xy_str = f"[{xy[0]},{xy[1]}]" if isinstance(xy, list) and len(xy) >= 2 and None not in xy[:2] else ""
        parts.append(f"位置={rec['scene']}{xy_str}")
    return " | ".join(parts)


def _resolve_rel_image(batch_dir: Path, rel: str | None) -> str | None:
    if not rel:
        return None
    # rel is relative to reports/ (e.g. "../audit/raw/0001_r01_before.jpg")
    resolved = (batch_dir / "reports" / rel).resolve()
    if not resolved.is_file():
        return None
    try:
        return str(resolved.relative_to(RUNS_DIR.parent.parent)).replace("\\", "/")
    except ValueError:
        return str(resolved).replace("\\", "/")


def _split_bucket(sample_key: str) -> str:
    val = int(hashlib.md5(sample_key.encode("utf-8")).hexdigest()[:8], 16) % 100
    if val < 80:
        return "train"
    if val < 90:
        return "val"
    return "test"


def export_batches(
    batch_dirs: list[Path],
    *,
    campaign_filter: str = "all",
    out_dir: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    target_root = out_dir or (OUT_ROOT / f"{campaign_filter}_v21")
    vlm_splits: dict[str, list[dict[str, Any]]] = {"train": [], "val": [], "test": []}
    nav_splits: dict[str, list[dict[str, Any]]] = {"train": [], "val": [], "test": []}
    hard_cases: list[dict[str, Any]] = []
    stats = Counter()
    campaigns_seen = Counter()

    for bdir in batch_dirs:
        act_path = bdir / "audit" / "actions.jsonl"
        if not act_path.is_file():
            continue
        for line_no, raw in enumerate(act_path.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
            raw = raw.strip()
            if not raw:
                continue
            try:
                rec = json.loads(raw)
            except json.JSONDecodeError:
                continue
            campaign_type = _infer_campaign_type(bdir.name, rec)
            if campaign_filter != "all" and campaign_type != campaign_filter:
                continue
            campaigns_seen[campaign_type] += 1
            stats["total_actions"] += 1

            before_img = _resolve_rel_image(bdir, rec.get("before_image"))
            after_img = _resolve_rel_image(bdir, rec.get("after_image"))
            cell_img = _resolve_rel_image(bdir, rec.get("cell_map_image"))
            ok = bool(rec.get("ok", False))
            effect_ok = rec.get("effect_ok")
            quality = str(rec.get("sample_quality") or ("gold" if ok and effect_ok is not False else "hard_case"))

            # Track B: VLM Grounding (Image + Prompt -> HitBox / Key)
            if before_img:
                sample = {
                    "schema_version": "2.1",
                    "track": "vlm_grounding",
                    "campaign_type": campaign_type,
                    "play_mode": str(rec.get("play_mode") or "solo"),
                    "episode_id": int(rec.get("episode_id") or rec.get("ring") or 0),
                    "sub_type": str(rec.get("sub_type") or ""),
                    "stage": str(rec.get("stage") or rec.get("category") or ""),
                    "intent": str(rec.get("intent") or ""),
                    "target_label": str(rec.get("target_label") or ""),
                    "prompt": _build_grounding_prompt(rec, campaign_type),
                    "before_image": before_img,
                    "after_image": after_img,
                    "target_action": {
                        "category": rec.get("category"),
                        "action_type": rec.get("action_type"),
                        "button": rec.get("button") or "",
                        "key": rec.get("key") or "",
                        "hitbox": rec.get("hitbox"),
                        "aim_xy": rec.get("aim_xy"),
                        "end_xy": rec.get("end_xy"),
                    },
                    "ok": ok,
                    "effect_ok": effect_ok,
                    "sample_quality": quality,
                    "reason": str(rec.get("reason") or ""),
                }
                # Ensure zero PII keys leaked
                assert not (PII_OR_LEAK_KEYS & set(sample.keys()))
                if quality == "gold" and ok and effect_ok is not False:
                    bucket = _split_bucket(f"{bdir.name}:{line_no}")
                    vlm_splits[bucket].append(sample)
                    stats["vlm_gold"] += 1
                else:
                    hard_cases.append(sample)
                    stats["hard_cases"] += 1

            # Track C: Spatial Navigation (CELL map + fresh scene/role_xy -> target)
            if (
                cell_img
                and rec.get("spatial_fresh", True)
                and rec.get("scene")
                and isinstance(rec.get("role_xy"), list)
                and len(rec["role_xy"]) >= 2
                and None not in rec["role_xy"][:2]
                and quality == "gold"
                and ok
            ):
                nav_sample = {
                    "schema_version": "2.1",
                    "track": "spatial_nav",
                    "campaign_type": campaign_type,
                    "play_mode": str(rec.get("play_mode") or "solo"),
                    "sub_type": str(rec.get("sub_type") or ""),
                    "scene": rec["scene"],
                    "role_xy": rec["role_xy"][:2],
                    "camera_xy": rec.get("camera_xy"),
                    "cell_map_image": cell_img,
                    "target_action": {
                        "action_type": rec.get("action_type"),
                        "hitbox": rec.get("hitbox"),
                        "aim_xy": rec.get("aim_xy"),
                    },
                }
                bucket = _split_bucket(f"nav:{bdir.name}:{line_no}")
                nav_splits[bucket].append(nav_sample)
                stats["nav_gold"] += 1

    manifest: dict[str, Any] = {
        "schema_version": "2.1",
        "campaign_filter": campaign_filter,
        "batches_scanned": len(batch_dirs),
        "campaigns_seen": dict(campaigns_seen),
        "counts": dict(stats),
        "vlm_splits": {k: len(v) for k, v in vlm_splits.items()},
        "nav_splits": {k: len(v) for k, v in nav_splits.items()},
        "hard_cases": len(hard_cases),
        "files": {},
    }

    if not dry_run:
        vlm_dir = target_root / "vlm_grounding"
        nav_dir = target_root / "spatial_nav"
        dist_dir = OUT_ROOT / "distillation"
        for d in (vlm_dir, nav_dir, dist_dir):
            d.mkdir(parents=True, exist_ok=True)
        for split_name, items in vlm_splits.items():
            fp = vlm_dir / f"{split_name}.jsonl"
            fp.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in items) + ("\n" if items else ""), encoding="utf-8")
            manifest["files"][f"vlm_grounding/{split_name}.jsonl"] = sha256_file(fp)
        for split_name, items in nav_splits.items():
            fp = nav_dir / f"{split_name}.jsonl"
            fp.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in items) + ("\n" if items else ""), encoding="utf-8")
            manifest["files"][f"spatial_nav/{split_name}.jsonl"] = sha256_file(fp)
        hc_path = dist_dir / f"{campaign_filter}_v21_hard_cases.jsonl"
        hc_path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in hard_cases) + ("\n" if hard_cases else ""), encoding="utf-8")
        manifest["files"][f"distillation/{hc_path.name}"] = sha256_file(hc_path)
        (target_root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Export REPORT_SPEC v2.1 multi-campaign datasets for HAF_Colab.")
    parser.add_argument("--campaign", default="all", help="Campaign type filter (shimen|shanhe|zhuagui|...|all)")
    parser.add_argument("--batch", default="", help="Optional single batch dir path to export")
    parser.add_argument("--dry-run", action="store_true", help="Scan and print stats without writing files")
    args = parser.parse_args()

    if args.batch:
        batch_dirs = [Path(args.batch)]
    else:
        batch_dirs = sorted((RUNS_DIR / "batches").glob("*"))
    manifest = export_batches(batch_dirs, campaign_filter=args.campaign, dry_run=args.dry_run)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
