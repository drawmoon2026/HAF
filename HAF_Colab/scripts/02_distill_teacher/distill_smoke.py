"""Colab GPU smoke script: teacher distillation on Shimen hard/error cases.

Runs on Colab L4/A100 (pre-installed torch + transformers, no extra pip needed).
Input : /content/distill_input.jsonl
Output: /content/distilled_smoke.jsonl
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

MODEL_ID = "Qwen/Qwen2.5-7B-Instruct"
INPUT_PATH = Path("/content/distill_input.jsonl")
OUTPUT_PATH = Path("/content/distilled_smoke.jsonl")

SYSTEM_PROMPT = """你是梦幻西游师门自动化系统的资深裁判与决策教师模型。
给定当前现场观测（state）、问题（question）和候选选项（options），请严格输出单个 JSON 对象，不要输出任何额外文字或 Markdown 代码块。
JSON 必须包含以下字段：
- "choice": 必须精确等于 options 中的某一项字符串
- "phase": "accept" | "execute" | "turn_in" | "verify" | "unknown"
- "action": "accept" | "navigate" | "interact" | "perform_task" | "turn_in" | "verify" | "refresh_observation" | "retry" | "request_assistance" | "abstain"
- "completion": "in_progress" | "objective_done" | "ring_confirmed" | "unknown"
- "confidence": 0.0 到 1.0 之间的小数
- "reason": 30字以内中文判断依据

严格规则：
1. 只有当现场明确给出“已交付确认/原地领取下一环”证据时，completion 才能为 "ring_confirmed"，绝不误报。
2. 信息不足、连续10秒无进展、或步骤异常无法确认现场时，优先选择 "暂停并等待人工协助" 或 "复核现场并重试"。
"""


def extract_json(text: str) -> dict | None:
    text = text.strip()
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def main() -> None:
    assert INPUT_PATH.exists(), f"Missing {INPUT_PATH}"
    rows = [json.loads(line) for line in INPUT_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    print(f"Loaded {len(rows)} rows. Device: {torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'}")

    t0 = time.perf_counter()
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_ID,
        torch_dtype=torch.bfloat16 if torch.cuda.is_available() else torch.float32,
        device_map="auto",
    )
    print(f"Model {MODEL_ID} loaded in {time.perf_counter() - t0:.1f}s")

    out_rows = []
    valid_count = 0
    for idx, row in enumerate(rows, start=1):
        options = row["options"]
        user_msg = (
            f"{row['state']}\n\n"
            f"问题: {row['question']}\n"
            f"候选选项(必须原样选一个): {json.dumps(options, ensure_ascii=False)}"
        )
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ]
        prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = tokenizer([prompt], return_tensors="pt").to(model.device)
        with torch.no_grad():
            gen = model.generate(
                **inputs,
                max_new_tokens=180,
                do_sample=False,
                pad_token_id=tokenizer.eos_token_id,
            )
        reply = tokenizer.decode(gen[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)
        parsed = extract_json(reply)
        ok = bool(parsed and parsed.get("choice") in options)
        if ok:
            valid_count += 1
        out_rows.append({
            "idx": idx,
            "source": row.get("source"),
            "ring": row.get("ring"),
            "seq": row.get("seq"),
            "observation": row.get("observation"),
            "state": row.get("state"),
            "options": options,
            "expected": row.get("expected"),
            "baseline_v12_pred": row.get("predicted"),
            "teacher_model": MODEL_ID,
            "teacher_valid": ok,
            "teacher_output": parsed,
            "teacher_raw": None if ok else reply[:300],
        })
        if idx % 5 == 0 or idx == len(rows):
            print(f"[{idx}/{len(rows)}] valid={valid_count}/{idx}")

    with OUTPUT_PATH.open("w", encoding="utf-8") as f:
        for r in out_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"Done in {time.perf_counter() - t0:.1f}s. Saved {len(out_rows)} rows ({valid_count} valid) -> {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
