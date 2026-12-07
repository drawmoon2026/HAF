"""
技能库存储（SQLite）
Voyager 风格: 技能 = 可复用的 Python 函数 + 元数据
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from shared.models import Skill, SkillSource

logger = logging.getLogger(__name__)

DB_PATH = Path("skill_library/skills.db")


class SkillStore:
    def __init__(self, db_path: str | Path = DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    # ------------------------------------------------------------------
    # 写入

    def save(self, skill: Skill) -> str:
        with self._conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO skills
                (id, name, description, code, tags, success_rate,
                 used_count, approved_by, created_from, created_at, version)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """, (
                skill.id, skill.name, skill.description, skill.code,
                json.dumps(skill.tags),
                skill.success_rate, skill.used_count,
                skill.approved_by,
                str(skill.created_from.value),
                skill.created_at.isoformat(),
                skill.version,
            ))
        logger.info(f"Skill saved: {skill.id} ({skill.name})")
        return skill.id

    def update_stats(self, skill_id: str, success: bool):
        """执行后更新成功率和使用次数"""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT used_count, success_rate FROM skills WHERE id=?",
                (skill_id,)
            ).fetchone()
            if row is None:
                return
            used, rate = row
            new_used = used + 1
            new_rate = (rate * used + (1.0 if success else 0.0)) / new_used
            conn.execute(
                "UPDATE skills SET used_count=?, success_rate=? WHERE id=?",
                (new_used, new_rate, skill_id)
            )

    # ------------------------------------------------------------------
    # 查询

    def get(self, skill_id: str) -> Optional[Skill]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM skills WHERE id=?", (skill_id,)
            ).fetchone()
        return self._row_to_skill(row) if row else None

    def search(self, query: str, tags: List[str] = None, limit: int = 10) -> List[Skill]:
        """文本搜索 + 标签过滤"""
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT * FROM skills
                   WHERE (name LIKE ? OR description LIKE ?)
                   ORDER BY success_rate DESC, used_count DESC
                   LIMIT ?""",
                (f"%{query}%", f"%{query}%", limit)
            ).fetchall()
        results = [self._row_to_skill(r) for r in rows]
        if tags:
            results = [s for s in results if any(t in s.tags for t in tags)]
        return results

    def find_for_action(self, action: str) -> Optional[Skill]:
        """根据 action 名称找最佳匹配技能"""
        with self._conn() as conn:
            row = conn.execute(
                """SELECT * FROM skills
                   WHERE name=? OR description LIKE ?
                   AND approved_by IS NOT NULL
                   ORDER BY success_rate DESC LIMIT 1""",
                (action, f"%{action}%")
            ).fetchone()
        return self._row_to_skill(row) if row else None

    def list_all(self, approved_only: bool = True) -> List[Skill]:
        query = "SELECT * FROM skills"
        if approved_only:
            query += " WHERE approved_by IS NOT NULL"
        query += " ORDER BY used_count DESC"
        with self._conn() as conn:
            rows = conn.execute(query).fetchall()
        return [self._row_to_skill(r) for r in rows]

    def count(self) -> int:
        with self._conn() as conn:
            return conn.execute("SELECT COUNT(*) FROM skills").fetchone()[0]

    # ------------------------------------------------------------------
    # 内部

    def _init_db(self):
        with self._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS skills (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT,
                    code TEXT NOT NULL,
                    tags TEXT,
                    success_rate REAL DEFAULT 0.0,
                    used_count INTEGER DEFAULT 0,
                    approved_by TEXT,
                    created_from TEXT,
                    created_at TEXT,
                    version INTEGER DEFAULT 1
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_name ON skills(name)")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path))

    def _row_to_skill(self, row) -> Skill:
        cols = ["id","name","description","code","tags","success_rate",
                "used_count","approved_by","created_from","created_at","version"]
        d = dict(zip(cols, row))
        d["tags"] = json.loads(d["tags"] or "[]")
        d["created_from"] = SkillSource(d["created_from"])
        d["created_at"] = datetime.fromisoformat(d["created_at"])
        return Skill(**d)
