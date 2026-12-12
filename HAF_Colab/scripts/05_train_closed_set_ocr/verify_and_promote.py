"""Local acceptance gate & promoter: HAF_Colab/artifacts/closed_set_ocr/<domain>/ -> biz_center/config/models/<domain>/.

Enforces:
  1. labels.json 100% subset of biz_center/config/lexicon/<domain>.yaml;
  2. manifest.json lexicon_sha256 matches current local lexicon;
  3. Local CPU onnxruntime mean latency < 5.0 ms (configurable);
  4. Optional frozen test.jsonl accuracy & zero high-confidence false-accept verification;
  5. Only copies to biz_center/config/models/<domain>/ when --promote is explicitly passed and all gates pass.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from biz_center.perception.closed_set_recognizer import ClosedSetRecognizer
from biz_center.perception.lexicon_registry import LexiconRegistry, UNKNOWN_LABEL


def _load_task_allowed_classes(domain: str) -> list[str] | None:
    rois_yaml = REPO_ROOT / "biz_center" / "config" / "w3_monitor_rois.yaml"
    if not rois_yaml.is_file():
        return None
    cfg = yaml.safe_load(rois_yaml.read_text(encoding="utf-8")) or {}
    tspec = (cfg.get("tasks") or {}).get(domain) or {}
    classes = tspec.get("classes")
    return [str(c) for c in classes] if isinstance(classes, list) else None


def verify_artifact(
    domain: str,
    artifact_dir: Path,
    *,
    dataset_dir: Path | None = None,
    max_latency_ms: float = 5.0,
    min_test_acc: float = 0.95,
    max_false_accept: float = 0.0,
) -> dict:
    registry = LexiconRegistry()
    allowed_classes = _load_task_allowed_classes(domain)
    rec = ClosedSetRecognizer(
        domain,
        models_dir=artifact_dir.parent,
        lexicon=registry,
        allowed_classes=allowed_classes,
    )
    if not rec.ready:
        raise SystemExit(f"[FAIL] ClosedSetRecognizer failed to load artifact: {rec.load_error}")

    # Benchmark CPU latency on 30 dummy frames
    dummy = np.zeros((20, 134, 3), dtype=np.uint8)
    for _ in range(5):
        rec.predict(dummy, use_length_mask=False)
    t0 = time.perf_counter()
    iters = 30
    for _ in range(iters):
        rec.predict(dummy, use_length_mask=False)
    avg_ms = (time.perf_counter() - t0) * 1000.0 / iters

    report: dict = {
        "domain": domain,
        "artifact_dir": str(artifact_dir),
        "num_labels": len(rec.labels),
        "lexicon_sha256": rec.manifest.get("lexicon_sha256"),
        "avg_cpu_latency_ms": round(avg_ms, 3),
        "latency_ok": avg_ms <= max_latency_ms,
    }

    if dataset_dir is not None and (dataset_dir / "test.jsonl").is_file():
        rows = [
            json.loads(line)
            for line in (dataset_dir / "test.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        total = len(rows)
        correct = 0
        accepted = 0
        false_accept = 0
        for row in rows:
            raw = np.fromfile(str(dataset_dir / row["image"]), dtype=np.uint8)
            img = cv2.imdecode(raw, cv2.IMREAD_COLOR) if raw.size else None
            if img is None:
                continue
            pred = rec.predict(img)
            if pred.label != UNKNOWN_LABEL:
                accepted += 1
                if pred.label == row["label"]:
                    correct += 1
                else:
                    false_accept += 1
        acc = correct / max(accepted, 1)
        far = false_accept / max(accepted, 1)
        report["test_eval"] = {
            "total": total,
            "accepted": accepted,
            "correct": correct,
            "false_accept": false_accept,
            "accepted_acc": round(acc, 4),
            "false_accept_rate": round(far, 4),
        }
        if total > 0 and (acc < min_test_acc or far > max_false_accept):
            raise SystemExit(f"[FAIL] Test gate not met: {json.dumps(report, ensure_ascii=False)}")

    if not report["latency_ok"]:
        raise SystemExit(f"[FAIL] CPU latency {avg_ms:.2f}ms > {max_latency_ms}ms")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify local ONNX closed-set/W3 artifacts and optionally promote")
    parser.add_argument("--domain", type=str, default="scenes", help="Single task name (ignored if --tasks is set)")
    parser.add_argument("--tasks", type=str, default="", help="Comma-separated tasks for batch verify/promote")
    parser.add_argument("--artifacts-root", type=Path, default=None)
    parser.add_argument("--artifact-dir", type=Path, default=None)
    parser.add_argument("--dataset-dir", type=Path, default=None)
    parser.add_argument("--max-latency-ms", type=float, default=5.0)
    parser.add_argument("--promote", action="store_true", help="Copy verified artifact(s) into biz_center/config/models/")
    args = parser.parse_args()

    task_list = [t.strip() for t in args.tasks.split(",") if t.strip()] or [args.domain]
    artifacts_root = args.artifacts_root or (REPO_ROOT / "HAF_Colab" / "artifacts" / "closed_set_ocr")

    reports = []
    for dom in task_list:
        artifact_dir = (
            args.artifact_dir
            if (args.artifact_dir is not None and len(task_list) == 1)
            else (artifacts_root / dom)
        )
        dataset_dir = args.dataset_dir or (REPO_ROOT / "HAF_Colab" / "datasets" / "closed_set_ocr" / dom)
        report = verify_artifact(
            dom,
            artifact_dir,
            dataset_dir=dataset_dir,
            max_latency_ms=args.max_latency_ms,
        )
        reports.append(report)
        if args.promote:
            dest = REPO_ROOT / "biz_center" / "config" / "models" / dom
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(artifact_dir, dest)
            print(f"[PROMOTED] {artifact_dir} -> {dest}")

    print(json.dumps(reports[0] if len(reports) == 1 else reports, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
