"""
训练数据导出
支持格式:
  JSONL  - 每行一条记录（通用格式，可用于微调）
  Claude - Anthropic 微调格式 (messages: [{role, content}])
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import List, Optional

from .dataset import TrainingDataset

logger = logging.getLogger(__name__)


class DataExporter:
    def __init__(self, dataset: TrainingDataset):
        self.dataset = dataset

    def export_jsonl(
        self,
        output_path: str | Path = "training/exports/data.jsonl",
        decision_filter: Optional[str] = None,
        limit: int = 10000,
    ) -> int:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        records = (
            self.dataset.get_by_decision(decision_filter, limit)
            if decision_filter
            else self.dataset.get_all(limit)
        )

        with open(output_path, "w", encoding="utf-8") as f:
            for record in records:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

        logger.info(f"Exported {len(records)} records → {output_path}")
        return len(records)

    def export_claude_finetune(
        self,
        output_path: str | Path = "training/exports/finetune.jsonl",
        limit: int = 5000,
    ) -> int:
        """
        导出为 Anthropic 微调格式:
        每条记录包含截图（user）和人工决定（assistant）
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        records = self.dataset.get_all(limit)
        written = 0

        with open(output_path, "w", encoding="utf-8") as f:
            for rec in records:
                decision = rec.get("human_decision")
                if not decision:
                    continue

                ai_sug = rec.get("ai_suggestion") or {}
                corrected = rec.get("corrected_action") or {}

                user_content = (
                    f"Task step: {rec['step_id']}\n"
                    f"Trigger: {rec['trigger_type']}\n"
                )
                if ai_sug:
                    user_content += (
                        f"AI suggested: action={ai_sug.get('action')} "
                        f"confidence={ai_sug.get('confidence', 0):.2f}\n"
                        f"Reasoning: {ai_sug.get('reasoning', '')}\n"
                    )

                if decision == "CORRECT" and corrected:
                    assistant_content = f"CORRECT: {json.dumps(corrected)}"
                elif decision == "APPROVE":
                    assistant_content = "APPROVE: Execute as suggested."
                elif decision == "REJECT":
                    assistant_content = "REJECT: Skip this step."
                else:
                    assistant_content = f"{decision}"

                entry = {
                    "messages": [
                        {"role": "user",      "content": user_content},
                        {"role": "assistant", "content": assistant_content},
                    ]
                }
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                written += 1

        logger.info(f"Exported {written} finetune records → {output_path}")
        return written

    def stats(self) -> dict:
        return {
            "total": self.dataset.count(),
            "by_decision": self.dataset.count_by_decision(),
        }
