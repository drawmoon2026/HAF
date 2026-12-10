"""Colab L4 smoke test: Mapika/decider-2b LoRA fine-tune -> before/after eval -> merge -> GGUF export.

Inputs:
  /content/train_smoke.jsonl
  /content/test_smoke.jsonl
Outputs:
  /content/output/eval_smoke_report.json
  /content/output/decider-2b-shimen-smoke-Q8_0.gguf
  /content/output/lora_adapter/  (saved separately as backup)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import torch
import torch.nn.functional as F

MODEL_ID = "Mapika/decider-2b"
TRAIN_PATH = Path("/content/train_smoke.jsonl")
TEST_PATH = Path("/content/test_smoke.jsonl")
OUT_DIR = Path("/content/output")
MERGED_DIR = Path("/content/merged_decider_2b")


def ensure_deps() -> None:
    pkgs = []
    for mod, pkg in [("peft", "peft"), ("gguf", "gguf")]:
        try:
            __import__(mod)
        except ImportError:
            pkgs.append(pkg)
    if pkgs:
        print(f"Installing {pkgs}...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", *pkgs])


def format_prompt(state: str, question: str, options: list[str]) -> str:
    lines = [f"Context:\n{state}\n", f"Question: {question}", "Options:"]
    for i, opt in enumerate(options):
        lines.append(f"({chr(65 + i)}) {opt}")
    lines.append("Answer: (")
    return "\n".join(lines)


def get_option_token_ids(tokenizer, n_options: int) -> list[int]:
    ids = []
    for i in range(n_options):
        letter = chr(65 + i)
        toks = tokenizer.encode(letter, add_special_tokens=False)
        ids.append(toks[-1])
    return ids


@torch.no_grad()
def evaluate(model, tokenizer, rows: list[dict], device: str) -> dict:
    model.eval()
    per_cls_ok = Counter()
    per_cls_tot = Counter()
    correct = 0
    for row in rows:
        options = row["options"]
        expected = row["label"]["choice"]
        target_idx = options.index(expected)
        per_cls_tot[expected] += 1

        prompt = format_prompt(row["state"], row["question"], options)
        enc = tokenizer(prompt, return_tensors="pt", truncation=True, max_length=1024).to(device)
        logits = model(**enc).logits[0, -1, :]
        opt_ids = get_option_token_ids(tokenizer, len(options))
        opt_logits = logits[opt_ids]
        pred_idx = int(torch.argmax(opt_logits).item())
        if pred_idx == target_idx:
            correct += 1
            per_cls_ok[expected] += 1

    total = len(rows)
    return {
        "total": total,
        "correct": correct,
        "accuracy": round(correct / max(total, 1), 4),
        "by_class": {
            cls: {
                "correct": per_cls_ok[cls],
                "total": per_cls_tot[cls],
                "acc": round(per_cls_ok[cls] / per_cls_tot[cls], 4),
            }
            for cls in sorted(per_cls_tot)
        },
    }


def main() -> None:
    t0 = time.perf_counter()
    ensure_deps()

    from huggingface_hub import hf_hub_download
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Device: {torch.cuda.get_device_name(0) if device == 'cuda' else 'CPU'}")

    train_rows = [json.loads(l) for l in TRAIN_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    test_rows = [json.loads(l) for l in TEST_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    print(f"Loaded train={len(train_rows)}, test={len(test_rows)}")

    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    dtype = (
        torch.bfloat16
        if (device == "cuda" and torch.cuda.is_bf16_supported())
        else (torch.float16 if device == "cuda" else torch.float32)
    )
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_ID,
        dtype=dtype,
        device_map="auto",
        trust_remote_code=True,
    )
    print(f"Loaded {MODEL_ID} in {time.perf_counter() - t0:.1f}s")

    # 1. Baseline eval BEFORE LoRA
    before_eval = evaluate(model, tokenizer, test_rows, device)
    print(f"[BEFORE LoRA] acc={before_eval['accuracy']} ({before_eval['correct']}/{before_eval['total']})")

    # 2. Attach LoRA and run targeted option-logit cross-entropy training
    lora_cfg = LoraConfig(
        r=16,
        lora_alpha=32,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, lora_cfg)
    model.print_trainable_parameters()

    optimizer = torch.optim.AdamW(model.parameters(), lr=2e-4, weight_decay=0.01)
    epochs = 3
    grad_accum = 8

    import random
    rng = random.Random(42)

    t_train = time.perf_counter()
    for ep in range(1, epochs + 1):
        model.train()
        order = list(range(len(train_rows)))
        rng.shuffle(order)
        optimizer.zero_grad()
        ep_loss = 0.0
        for step, idx in enumerate(order, start=1):
            row = train_rows[idx]
            options = row["options"]
            target_idx = options.index(row["label"]["choice"])
            prompt = format_prompt(row["state"], row["question"], options)
            enc = tokenizer(prompt, return_tensors="pt", truncation=True, max_length=1024).to(device)
            logits = model(**enc).logits[0, -1, :]
            opt_ids = get_option_token_ids(tokenizer, len(options))
            opt_logits = logits[opt_ids].unsqueeze(0)
            target = torch.tensor([target_idx], device=device)
            loss = F.cross_entropy(opt_logits, target) / grad_accum
            loss.backward()
            ep_loss += float(loss.item()) * grad_accum
            if step % grad_accum == 0 or step == len(order):
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
                optimizer.zero_grad()
        print(f"Epoch {ep}/{epochs} avg_loss={ep_loss / len(order):.4f}")

    train_sec = round(time.perf_counter() - t_train, 1)
    print(f"LoRA training finished in {train_sec}s")

    # 3. Eval AFTER LoRA
    after_eval = evaluate(model, tokenizer, test_rows, device)
    print(f"[AFTER LoRA]  acc={after_eval['accuracy']} ({after_eval['correct']}/{after_eval['total']})")

    # 4. Save LoRA adapter + merge into standalone HF model
    adapter_dir = OUT_DIR / "lora_adapter"
    model.save_pretrained(adapter_dir)
    merged = model.merge_and_unload()
    if MERGED_DIR.exists():
        shutil.rmtree(MERGED_DIR)
    merged.save_pretrained(MERGED_DIR, safe_serialization=True)
    tokenizer.save_pretrained(MERGED_DIR)

    # Copy decider_config.json from base repo if available
    try:
        cfg_file = hf_hub_download(repo_id=MODEL_ID, filename="decider_config.json")
        shutil.copy(cfg_file, MERGED_DIR / "decider_config.json")
        shutil.copy(cfg_file, OUT_DIR / "decider_config.json")
    except Exception as exc:
        print(f"Note: decider_config.json not copied ({exc})")

    # 5. Export merged HF -> GGUF (Q8_0 via llama.cpp convert_hf_to_gguf.py, zero C++ compile)
    llama_dir = Path("/content/llama.cpp")
    if not llama_dir.exists():
        subprocess.check_call(
            ["git", "clone", "--depth", "1", "https://github.com/ggml-org/llama.cpp.git", str(llama_dir)],
            stdout=subprocess.DEVNULL,
        )
    gguf_out = OUT_DIR / "decider-2b-shimen-smoke-Q8_0.gguf"
    t_gguf = time.perf_counter()
    subprocess.check_call([
        sys.executable,
        str(llama_dir / "convert_hf_to_gguf.py"),
        str(MERGED_DIR),
        "--outfile",
        str(gguf_out),
        "--outtype",
        "q8_0",
    ])
    gguf_mb = round(gguf_out.stat().st_size / (1024 * 1024), 1)
    print(f"Exported GGUF in {time.perf_counter() - t_gguf:.1f}s -> {gguf_out} ({gguf_mb} MB)")

    report = {
        "base_model": MODEL_ID,
        "train_rows": len(train_rows),
        "test_rows": len(test_rows),
        "epochs": epochs,
        "train_sec": train_sec,
        "before_lora": before_eval,
        "after_lora": after_eval,
        "gguf_file": gguf_out.name,
        "gguf_size_mb": gguf_mb,
        "total_sec": round(time.perf_counter() - t0, 1),
    }
    report_path = OUT_DIR / "eval_smoke_report.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    # Persist large GGUF & report directly to Google Drive if mounted (seconds vs slow CLI tunnel)
    drive_out = Path("/content/drive/MyDrive/HAF_Colab/artifacts/decider_2b")
    if drive_out.parent.parent.exists():
        drive_out.mkdir(parents=True, exist_ok=True)
        shutil.copy2(gguf_out, drive_out / gguf_out.name)
        shutil.copy2(report_path, drive_out / report_path.name)
        print(f"Synced GGUF + report to Google Drive -> {drive_out}")

    print("SUMMARY:", json.dumps({
        "before_acc": before_eval["accuracy"],
        "after_acc": after_eval["accuracy"],
        "gguf_size_mb": gguf_mb,
        "total_sec": report["total_sec"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
