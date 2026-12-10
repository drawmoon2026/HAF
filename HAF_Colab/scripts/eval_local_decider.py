"""Small-scale balanced evaluator against local haf-decider-2b (127.0.0.1:8812/decide)."""
from __future__ import annotations

import json
import pathlib
import time
import urllib.request
from collections import Counter, defaultdict

TEST_PATH = pathlib.Path(r"D:\project\HAF\HAF_Colab\datasets\shimen_v1\test.jsonl")
OUT_PATH = pathlib.Path(r"D:\project\HAF\HAF_Colab\artifacts\decider_2b\baseline_v12_smoke.json")
ENDPOINT = "http://127.0.0.1:8812/decide"
PER_CLASS_LIMIT = 8


def query_decider(state: str, question: str, options: list[str]) -> dict:
    body = json.dumps(
        {"state": state, "questions": [{"question": question, "options": options}]},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        ENDPOINT,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    by_class: dict[str, list[dict]] = defaultdict(list)
    with TEST_PATH.open("r", encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            by_class[row["label"]["choice"]].append(row)

    selected: list[dict] = []
    for cls in sorted(by_class):
        selected.extend(by_class[cls][:PER_CLASS_LIMIT])

    t0 = time.perf_counter()
    results = []
    per_class_ok = Counter()
    per_class_tot = Counter()
    errors = []

    for idx, row in enumerate(selected, start=1):
        expected = row["label"]["choice"]
        per_class_tot[expected] += 1
        t_req = time.perf_counter()
        resp = query_decider(row["state"], row["question"], row["options"])
        ms = round((time.perf_counter() - t_req) * 1000, 1)
        ans = resp["answers"][0]
        pred = ans["choice"]
        conf = round(float(ans.get("confidence", 0.0)), 4)
        ok = pred == expected
        if ok:
            per_class_ok[expected] += 1
        item = {
            "idx": idx,
            "source": row["source"],
            "ring": row["ring"],
            "seq": row["seq"],
            "observation": row["observation"],
            "expected": expected,
            "predicted": pred,
            "confidence": conf,
            "ok": ok,
            "latency_ms": ms,
            "state": row["state"],
            "options": row["options"],
            "question": row["question"],
        }
        results.append(item)
        if not ok:
            errors.append(item)

    total = len(results)
    correct = sum(1 for r in results if r["ok"])
    elapsed = round(time.perf_counter() - t0, 2)
    avg_ms = round(sum(r["latency_ms"] for r in results) / max(total, 1), 1)

    report = {
        "model": "decider-2b-v12-Q4_K_M (local :8812)",
        "total": total,
        "correct": correct,
        "accuracy": round(correct / max(total, 1), 4),
        "elapsed_sec": elapsed,
        "avg_latency_ms": avg_ms,
        "by_class": {
            cls: {
                "correct": per_class_ok[cls],
                "total": per_class_tot[cls],
                "acc": round(per_class_ok[cls] / per_class_tot[cls], 4),
            }
            for cls in sorted(per_class_tot)
        },
        "error_count": len(errors),
        "errors": errors,
        "results": results,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps({
        "total": total,
        "correct": correct,
        "accuracy": report["accuracy"],
        "avg_latency_ms": avg_ms,
        "by_class": report["by_class"],
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
