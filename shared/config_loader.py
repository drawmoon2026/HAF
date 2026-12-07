from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import yaml

from .models import AgentProfile, RdpClusterConfig, Task


class ConfigLoader:
    def __init__(self, profiles_dir: str | Path = "profiles"):
        self.profiles_dir = Path(profiles_dir)

    def load_task(self, task_id: str) -> Task:
        path = self.profiles_dir / "tasks" / f"{task_id}.yaml"
        data = self._load_yaml(path)
        return Task(**data)

    def load_agent_profile(self, agent_id: str) -> AgentProfile:
        path = self.profiles_dir / "agents" / f"{agent_id}.yaml"
        data = self._load_yaml(path)
        return AgentProfile(**data)

    def load_assignment(self, assignment_id: str) -> Dict[str, Any]:
        path = self.profiles_dir / "assignments" / f"{assignment_id}.yaml"
        return self._load_yaml(path)

    def load_game_config(self, game_name: str) -> Dict[str, Any]:
        path = self.profiles_dir / "games" / f"{game_name}.yaml"
        return self._load_yaml(path)

    def load_rdp_cluster(self, cluster_name: str = "rdp_cluster") -> RdpClusterConfig:
        path = self.profiles_dir / "remote" / f"{cluster_name}.yaml"
        data = self._load_yaml(path)
        return RdpClusterConfig(**data)

    @staticmethod
    def _load_yaml(path: Path) -> Dict[str, Any]:
        if not path.exists():
            raise FileNotFoundError(f"Config not found: {path}")
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
