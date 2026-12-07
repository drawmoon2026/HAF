"""
任务调度器
- 加载 assignment YAML，维护 agent → task 映射
- Agent 上线时自动下发任务
- 跟踪任务状态
"""
from __future__ import annotations

import logging
from typing import Dict, List, Optional

from shared.config_loader import ConfigLoader
from shared.models import Task

logger = logging.getLogger(__name__)


class TaskScheduler:
    def __init__(self, loader: ConfigLoader):
        self.loader = loader
        # agent_id → task_id
        self._assignments: Dict[str, str] = {}
        # task_id → Task
        self._tasks: Dict[str, Task] = {}

    def load_assignment(self, assignment_id: str):
        """加载分配方案，建立 agent→task 映射"""
        data = self.loader.load_assignment(assignment_id)
        for entry in data.get("assignments", []):
            task_id = entry["task_id"]
            agents: List[str] = entry.get("agents", [])

            # 预加载 task
            if task_id not in self._tasks:
                try:
                    self._tasks[task_id] = self.loader.load_task(task_id)
                    logger.info(f"Task loaded: {task_id}")
                except FileNotFoundError:
                    logger.error(f"Task YAML not found: {task_id}")
                    continue

            for agent_id in agents:
                self._assignments[agent_id] = task_id
                logger.info(f"Assigned: {agent_id} → {task_id}")

        logger.info(
            f"Assignment loaded: {len(self._assignments)} agents, "
            f"{len(self._tasks)} tasks"
        )

    def get_task_for_agent(self, agent_id: str) -> Optional[Task]:
        task_id = self._assignments.get(agent_id)
        if task_id is None:
            return None
        return self._tasks.get(task_id)

    def assign_manually(self, agent_id: str, task_id: str):
        """运行时手动分配（Dashboard 用）"""
        if task_id not in self._tasks:
            self._tasks[task_id] = self.loader.load_task(task_id)
        self._assignments[agent_id] = task_id
        logger.info(f"Manual assign: {agent_id} → {task_id}")

    def build_task_assign_payload(self, agent_id: str) -> Optional[dict]:
        """构造发给 Agent 的 TASK_ASSIGN 消息体"""
        task = self.get_task_for_agent(agent_id)
        if task is None:
            return None

        profile_data = {}
        try:
            profile = self.loader.load_agent_profile(agent_id)
            profile_data = profile.model_dump()
        except FileNotFoundError:
            logger.warning(f"Agent profile not found: {agent_id}, using defaults")

        return {
            "type": "TASK_ASSIGN",
            "task_id": task.task_id,
            "task_config": task.model_dump(),
            "agent_profile": profile_data,
        }

    def summary(self) -> dict:
        return {
            "total_agents": len(self._assignments),
            "total_tasks": len(self._tasks),
            "assignments": dict(self._assignments),
        }
