"""
Voyager 风格技能生成器
- Claude 生成技能代码
- 沙箱验证可执行性
- 审核通过后入库
"""
from __future__ import annotations

import ast
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from shared.models import Skill, SkillSource
from .store import SkillStore

logger = logging.getLogger(__name__)


class SkillGenerator:
    def __init__(self, store: SkillStore, ai_client=None):
        self.store = store
        self.ai_client = ai_client  # agent/ai_client.py:AIClient

    async def generate_and_stage(
        self,
        name: str,
        description: str,
        context: str = "",
        tags: list = None,
    ) -> Optional[Skill]:
        """
        用 Claude 生成技能代码，语法校验后存为未审核状态（approved_by=None）
        需要人工在 Dashboard 审核批准后才生效
        """
        if self.ai_client is None:
            logger.warning("No AI client, cannot generate skill")
            return None

        code = await self.ai_client.generate_skill(description, context)
        if not code:
            return None

        # 基本语法检查
        if not _validate_syntax(code):
            logger.warning(f"Generated skill has syntax error: {name}")
            return None

        skill = Skill(
            id=f"skill_{uuid.uuid4().hex[:8]}",
            name=name,
            description=description,
            code=code,
            tags=tags or [],
            created_from=SkillSource.AI_GENERATED,
            created_at=datetime.now(timezone.utc),
            approved_by=None,   # 等人工审核
        )
        self.store.save(skill)
        logger.info(f"Skill staged for review: {skill.id} ({name})")
        return skill

    def approve(self, skill_id: str, reviewer_id: str) -> bool:
        """人工审核批准"""
        skill = self.store.get(skill_id)
        if skill is None:
            return False
        skill.approved_by = reviewer_id
        self.store.save(skill)
        logger.info(f"Skill approved: {skill_id} by {reviewer_id}")
        return True

    def create_from_recording(
        self,
        name: str,
        description: str,
        code: str,
        tags: list = None,
        auto_approve: bool = False,
    ) -> Skill:
        """从录制数据手动创建技能"""
        skill = Skill(
            id=f"skill_{uuid.uuid4().hex[:8]}",
            name=name,
            description=description,
            code=code,
            tags=tags or [],
            created_from=SkillSource.RECORDING,
            created_at=datetime.now(timezone.utc),
            approved_by="system" if auto_approve else None,
        )
        self.store.save(skill)
        return skill


def _validate_syntax(code: str) -> bool:
    try:
        tree = ast.parse(code)
        # 检查是否包含 execute 函数
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "execute":
                return True
        logger.warning("Generated code missing 'execute' function")
        return False
    except SyntaxError as e:
        logger.warning(f"Syntax error: {e}")
        return False
