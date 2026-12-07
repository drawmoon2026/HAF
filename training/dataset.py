"""
训练数据存储（SQLite）
每条人工审核记录 = 一条训练样本
数据来源: 审核队列的 resolve() 回调
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DB_PATH = Path("training/data/interventions.db")


class TrainingDataset:
    def __init__(self, db_path: str | Path = DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    # ------------------------------------------------------------------
    # 写入

    def save(
        self,
        agent_id: str,
        task_id: str,
        step_id: str,
        trigger_type: str,
        human_decision: str,
        ai_suggestion: Optional[Dict[str, Any]] = None,
        corrected_action: Optional[Dict[str, Any]] = None,
        screenshot_path: Optional[str] = None,
        game_state: Optional[Dict[str, Any]] = None,
        reviewer_id: str = "unknown",
        review_latency_ms: Optional[int] = None,
        request_id: Optional[str] = None,
    ) -> str:
        import uuid
        record_id = request_id or str(uuid.uuid4())
        with self._conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO interventions
                (id, timestamp, agent_id, task_id, step_id, trigger_type,
                 human_decision, ai_suggestion, corrected_action,
                 screenshot_path, game_state, reviewer_id, review_latency_ms)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                record_id,
                datetime.now(timezone.utc).isoformat(),
                agent_id, task_id, step_id, trigger_type,
                human_decision,
                json.dumps(ai_suggestion) if ai_suggestion else None,
                json.dumps(corrected_action) if corrected_action else None,
                screenshot_path,
                json.dumps(game_state) if game_state else None,
                reviewer_id,
                review_latency_ms,
            ))
        logger.debug(f"Saved training record: {record_id} decision={human_decision}")
        return record_id

    # ------------------------------------------------------------------
    # 查询

    def count(self) -> int:
        with self._conn() as conn:
            return conn.execute("SELECT COUNT(*) FROM interventions").fetchone()[0]

    def count_by_decision(self) -> Dict[str, int]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT human_decision, COUNT(*) FROM interventions GROUP BY human_decision"
            ).fetchall()
        return {row[0]: row[1] for row in rows}

    def get_all(self, limit: int = 1000, offset: int = 0) -> List[Dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM interventions ORDER BY timestamp DESC LIMIT ? OFFSET ?",
                (limit, offset)
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_by_decision(self, decision: str, limit: int = 500) -> List[Dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM interventions WHERE human_decision=? ORDER BY timestamp DESC LIMIT ?",
                (decision, limit)
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def query(
        self,
        limit: int = 50,
        offset: int = 0,
        decision: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._conn() as conn:
            if decision:
                rows = conn.execute(
                    "SELECT * FROM interventions WHERE human_decision=? "
                    "ORDER BY timestamp DESC LIMIT ? OFFSET ?",
                    (decision, limit, offset),
                ).fetchall()
                total = conn.execute(
                    "SELECT COUNT(*) FROM interventions WHERE human_decision=?",
                    (decision,),
                ).fetchone()[0]
            else:
                rows = conn.execute(
                    "SELECT * FROM interventions ORDER BY timestamp DESC LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
                total = conn.execute(
                    "SELECT COUNT(*) FROM interventions"
                ).fetchone()[0]
        return {"total": total, "records": [self._row_to_dict(r) for r in rows]}

    # ------------------------------------------------------------------
    # 内部

    def _init_db(self):
        with self._conn() as conn:
            # WAL 模式：允许并发读写，避免多 Agent 同时触发审核时 "database is locked"
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS interventions (
                    id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    step_id TEXT NOT NULL,
                    trigger_type TEXT,
                    human_decision TEXT,
                    ai_suggestion TEXT,
                    corrected_action TEXT,
                    screenshot_path TEXT,
                    game_state TEXT,
                    reviewer_id TEXT,
                    review_latency_ms INTEGER
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_decision ON interventions(human_decision)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent ON interventions(agent_id)")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path), check_same_thread=False)

    def _row_to_dict(self, row) -> Dict:
        cols = ["id","timestamp","agent_id","task_id","step_id","trigger_type",
                "human_decision","ai_suggestion","corrected_action",
                "screenshot_path","game_state","reviewer_id","review_latency_ms"]
        d = dict(zip(cols, row))
        for key in ("ai_suggestion", "corrected_action", "game_state"):
            if d.get(key):
                try:
                    d[key] = json.loads(d[key])
                except Exception:
                    pass
        return d
