"""Read-only exporter: biz_center/runs/*.jsonl -> HAF_Colab/datasets/{shimen_v1,distillation}/.

Strictly read-only on biz_center/runs/. Produces:
  1. HAF_Colab/datasets/shimen_v1/{train,val,test}.jsonl  (for decider-2b LoRA / eval)
  2. HAF_Colab/datasets/shimen_v1/manifest.json          (stats + SHA-256 fingerprints)
  3. HAF_Colab/datasets/distillation/shimen_hard_cases.jsonl (for Colab teacher distillation)
"""
from __future__ import annotations

import hashlib
import json
import pathlib
from collections import Counter, defaultdict
from typing import Any

RUNS_DIR = pathlib.Path(r"D:\project\HAF\biz_center\runs")
OUT_SHIMEN = pathlib.Path(r"D:\project\HAF\HAF_Colab\datasets\shimen_v1")
OUT_DISTILL = pathlib.Path(r"D:\project\HAF\HAF_Colab\datasets\distillation")

# Standard choice options aligned with haf-decider-2b (/decide) & training/DESIGN.md
DECIDER_OPTIONS = [
    "领取下一环",
    "点击地图落点",
    "观察坐标和到达范围",
    "与目标NPC交互",
    "向已核实的收件人交付书信",
    "向师父交付当前任务",
    "执行战斗或巡逻",
    "采购或给予任务物品",
    "复核现场并重试",
    "暂停并等待人工协助",
]

# Observable signal -> (decider_choice, phase, action, completion, action_detail)
SIGNAL_TO_TARGET: dict[str, tuple[str, str, str, str, str]] = {
    "本环已交付，原地领取下一环": ("领取下一环", "accept", "accept", "ring_confirmed", "accept_next"),
    "师父引导菜单": ("领取下一环", "accept", "accept", "in_progress", "master_menu"),
    "小地图画面已确认": ("点击地图落点", "execute", "navigate", "in_progress", "click_landing"),
    "已点地图，等待坐标变化": ("观察坐标和到达范围", "execute", "verify", "in_progress", "verify_arrival"),
    "坐标已变化，等待进入目标范围": ("观察坐标和到达范围", "execute", "verify", "in_progress", "wait_in_zone"),
    "进入可交互范围": ("与目标NPC交互", "execute", "interact", "in_progress", "interact_npc"),
    "从当前落点直接点击NPC": ("与目标NPC交互", "execute", "interact", "in_progress", "click_npc"),
    "送信到达已确认": ("向已核实的收件人交付书信", "execute", "interact", "in_progress", "give_letter"),
    "任务已完成，回师领奖": ("向师父交付当前任务", "turn_in", "turn_in", "objective_done", "turn_in"),
    "巡逻补给已就绪": ("执行战斗或巡逻", "execute", "perform_task", "in_progress", "patrol"),
    "已点巡逻落点": ("执行战斗或巡逻", "execute", "perform_task", "in_progress", "patrol_move"),
    "连续10秒无进展，复查现场": ("暂停并等待人工协助", "unknown", "request_assistance", "unknown", "wait_for_help"),
    "连续十秒无进展，自动检查现场": ("暂停并等待人工协助", "unknown", "request_assistance", "unknown", "wait_for_help"),
    "连续5秒无进展，自动检查现场": ("复核现场并重试", "verify", "refresh_observation", "in_progress", "stall_5s_check"),
}

PII_OR_LEAK_KEYS = {
    "account", "account_id", "role", "role_id", "run", "run_id",
    "batch", "batch_id", "slot", "slot_id", "machine_id", "device_id",
    "stage", "next_stage", "expected", "label", "call_stack", "phase",
}


def sanitize_context(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, Any] = {}
    for k, v in raw.items():
        lk = str(k).lower()
        if lk in PII_OR_LEAK_KEYS or "account" in lk or "role_id" in lk:
            continue
        if isinstance(v, (str, int, float, bool)) or v is None:
            clean[str(k)] = v
        elif isinstance(v, list) and len(v) <= 8:
            clean[str(k)] = v
    return clean


def format_state_text(observation: str, ctx: dict[str, Any], recent_obs: list[str]) -> str:
    parts = [f"当前观测: {observation}"]
    if recent_obs:
        parts.append("最近前置观测: " + " -> ".join(recent_obs[-3:]))
    if ctx:
        parts.append("现场字段: " + json.dumps(ctx, ensure_ascii=False, sort_keys=True))
    return "\n".join(parts)


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_file(path: pathlib.Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    is_new = "batches" in path.parts
    batch_id = path.parent.parent.name if is_new else path.parent.name
    rel_source = str(path.relative_to(RUNS_DIR.parent.parent)).replace("\\", "/")

    samples: list[dict[str, Any]] = []
    hard_cases: list[dict[str, Any]] = []
    recent_signals: list[str] = []
    rings_seen: set[int] = set()
    step_ok = 0
    step_fail = 0
    last_signal_key = ""
    repeat_suppress = 0

    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line_no, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue

            kind = str(obj.get("kind", ""))
            ring = obj.get("ring") if is_new else obj.get("task")
            if isinstance(ring, int):
                rings_seen.add(ring)
            seq = obj.get("seq", line_no)

            if kind == "signal":
                data = obj.get("data") if is_new else obj
                if not isinstance(data, dict):
                    data = {}
                msg = str(data.get("message") or data.get("msg") or obj.get("stage") or "").strip()
                if not msg:
                    continue
                ctx = sanitize_context(data.get("context") if isinstance(data.get("context"), dict) else data)
                ctx.pop("message", None)
                ctx.pop("msg", None)
                ctx.pop("kind", None)
                ctx.pop("time", None)

                # Deduplicate back-to-back identical spam signals (e.g. repeated stall polls)
                dedup_key = f"{ring}:{msg}:{json.dumps(ctx, ensure_ascii=False, sort_keys=True)}"
                if dedup_key == last_signal_key:
                    repeat_suppress += 1
                    continue
                last_signal_key = dedup_key

                if msg in SIGNAL_TO_TARGET:
                    choice, phase, action, completion, detail = SIGNAL_TO_TARGET[msg]
                    state_text = format_state_text(msg, ctx, recent_signals)
                    record = {
                        "schema_version": 1,
                        "task": "shimen",
                        "format": "new" if is_new else "legacy",
                        "batch_id": batch_id,
                        "source": rel_source,
                        "ring": ring,
                        "seq": seq,
                        "state": state_text,
                        "observation": msg,
                        "context": ctx,
                        "question": "根据当前师门现场状态，下一步最合理的决策是什么？",
                        "options": DECIDER_OPTIONS,
                        "label": {
                            "choice": choice,
                            "phase": phase,
                            "action": action,
                            "completion": completion,
                            "action_detail": detail,
                        },
                    }
                    samples.append(record)
                    if msg.startswith("连续") or msg == "停顿现场画面复核":
                        hard_cases.append(record)

                recent_signals.append(msg)
                if len(recent_signals) > 6:
                    recent_signals = recent_signals[-6:]

            elif kind == "step":
                res = (obj.get("data") or {}).get("result") if is_new else obj.get("result")
                if not isinstance(res, dict):
                    continue
                ok = bool(res.get("ok"))
                if ok:
                    step_ok += 1
                else:
                    step_fail += 1
                    fail_stage = str(res.get("stage") or "")
                    ctx = sanitize_context(res)
                    hard_cases.append({
                        "schema_version": 1,
                        "task": "shimen",
                        "format": "new" if is_new else "legacy",
                        "batch_id": batch_id,
                        "source": rel_source,
                        "ring": ring,
                        "seq": seq,
                        "state": format_state_text(f"步骤执行失败({fail_stage or 'unknown'})", ctx, recent_signals),
                        "observation": f"step_failed:{fail_stage or 'unknown'}",
                        "context": ctx,
                        "question": "当前步骤执行失败，下一步应复核重试还是暂停转人工？",
                        "options": DECIDER_OPTIONS,
                        "label": None,  # To be distilled by teacher model + human spot-check
                    })

    file_stat = {
        "source": rel_source,
        "batch_id": batch_id,
        "format": "new" if is_new else "legacy",
        "rings": len(rings_seen),
        "step_ok": step_ok,
        "step_fail": step_fail,
        "samples": len(samples),
        "hard_cases": len(hard_cases),
        "dedup_suppressed": repeat_suppress,
    }
    return samples, hard_cases, file_stat


def main() -> None:
    OUT_SHIMEN.mkdir(parents=True, exist_ok=True)
    OUT_DISTILL.mkdir(parents=True, exist_ok=True)

    all_files = sorted(RUNS_DIR.rglob("*.jsonl"))
    by_batch: dict[str, list[dict[str, Any]]] = defaultdict(list)
    all_hard: list[dict[str, Any]] = []
    file_stats: list[dict[str, Any]] = []

    for p in all_files:
        samples, hard, stat = parse_file(p)
        file_stats.append(stat)
        by_batch[stat["batch_id"]].extend(samples)
        all_hard.extend(hard)

    # Batch-level split (zero batch leakage):
    # Hold out 2 newest new-format batches as test, 2 batches as val, rest as train.
    new_batches = sorted({s["batch_id"] for s in file_stats if s["format"] == "new"})
    old_batches = sorted({s["batch_id"] for s in file_stats if s["format"] == "legacy"})

    test_batches = set(new_batches[-2:]) if len(new_batches) >= 2 else set(new_batches)
    val_batches = set(new_batches[-3:-2]) | (set(old_batches[-1:]) if old_batches else set())
    train_batches = (set(new_batches) | set(old_batches)) - test_batches - val_batches

    splits: dict[str, list[dict[str, Any]]] = {"train": [], "val": [], "test": []}
    for b, rows in by_batch.items():
        if b in test_batches:
            splits["test"].extend(rows)
        elif b in val_batches:
            splits["val"].extend(rows)
        else:
            splits["train"].extend(rows)

    fingerprints: dict[str, str] = {}
    split_counts: dict[str, int] = {}
    label_dist: dict[str, dict[str, int]] = {}

    for name, rows in splits.items():
        out_path = OUT_SHIMEN / f"{name}.jsonl"
        with out_path.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        fingerprints[f"{name}.jsonl"] = sha256_file(out_path)
        split_counts[name] = len(rows)
        label_dist[name] = dict(Counter(r["label"]["choice"] for r in rows).most_common())

    distill_path = OUT_DISTILL / "shimen_hard_cases.jsonl"
    with distill_path.open("w", encoding="utf-8") as f:
        for r in all_hard:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    fingerprints["distillation/shimen_hard_cases.jsonl"] = sha256_file(distill_path)

    manifest = {
        "schema_version": 1,
        "dataset": "shimen_v1",
        "source_root": "biz_center/runs/",
        "total_files": len(all_files),
        "total_samples": sum(split_counts.values()),
        "total_hard_cases": len(all_hard),
        "split_counts": split_counts,
        "split_batches": {
            "train": sorted(train_batches),
            "val": sorted(val_batches),
            "test": sorted(test_batches),
        },
        "batch_overlap_check": {
            "train_val": len(train_batches & val_batches),
            "train_test": len(train_batches & test_batches),
            "val_test": len(val_batches & test_batches),
        },
        "label_distribution": label_dist,
        "fingerprints_sha256": fingerprints,
        "files": file_stats,
    }
    manifest_path = OUT_SHIMEN / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps({
        "total_files": manifest["total_files"],
        "total_samples": manifest["total_samples"],
        "split_counts": split_counts,
        "total_hard_cases": manifest["total_hard_cases"],
        "batch_overlap_check": manifest["batch_overlap_check"],
        "train_labels": label_dist["train"],
        "test_labels": label_dist["test"],
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
