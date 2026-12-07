"""
训练数据收集器
挂接到 ReviewQueue 的 resolve 事件，自动保存每条审核记录
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from training.dataset import TrainingDataset
from training.exporter import DataExporter

logger = logging.getLogger(__name__)


class DataCollector:
    def __init__(self, db_path: Optional[str] = None):
        self.dataset = TrainingDataset(db_path or "training/data/interventions.db")
        self.exporter = DataExporter(self.dataset)

    def hook_review_queue(self, review_queue):
        """
        将 collect() 注册为 ReviewQueue 的 resolve 后置回调。
        在 server.py lifespan 中调用一次即可。
        """
        original_resolve = review_queue.resolve

        def patched_resolve(request_id, decision, reviewer_id="system",
                            corrected_action=None):
            result = original_resolve(
                request_id, decision, reviewer_id, corrected_action
            )
            if result:
                item = review_queue.get(request_id)
                if item:
                    self._save_item(item, str(decision), reviewer_id,
                                   corrected_action)
            return result

        review_queue.resolve = patched_resolve
        logger.info("DataCollector hooked into ReviewQueue")

    def _save_item(self, item, decision: str, reviewer_id: str,
                   corrected_action=None):
        req = item.request
        latency = None
        if item.resolved_at and item.created_at:
            latency = int((item.resolved_at - item.created_at) * 1000)

        ai_sug = None
        if req.ai_suggestion:
            ai_sug = req.ai_suggestion.model_dump()

        self.dataset.save(
            agent_id=req.agent_id,
            task_id=req.task_id,
            step_id=req.step_id,
            trigger_type=req.trigger.value,
            human_decision=decision,
            ai_suggestion=ai_sug,
            corrected_action=corrected_action,
            game_state=req.game_state,
            reviewer_id=reviewer_id,
            review_latency_ms=latency,
            request_id=req.request_id,
        )

    def stats(self) -> dict:
        return self.exporter.stats()

    def export(self, fmt: str = "jsonl") -> str:
        p = Path("training/exports")
        p.mkdir(parents=True, exist_ok=True)
        if fmt == "finetune":
            out = p / "finetune.jsonl"
            n = self.exporter.export_claude_finetune(out)
        else:
            out = p / "data.jsonl"
            n = self.exporter.export_jsonl(out)
        return f"Exported {n} records → {out}"
