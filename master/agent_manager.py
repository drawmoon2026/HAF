"""
Agent 连接管理器
负责: WebSocket 连接注册/注销、心跳检测、消息广播
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Dict, Optional

from fastapi import WebSocket

from shared.models import AgentState, AgentStatus
from shared.protocol import ControlMessage

logger = logging.getLogger(__name__)

HEARTBEAT_TIMEOUT = 30  # 秒，超时标记 OFFLINE


@dataclass
class AgentConnection:
    agent_id: str
    websocket: WebSocket
    state: AgentState = AgentState.IDLE
    task_id: Optional[str] = None
    step_id: Optional[str] = None
    last_seen: float = field(default_factory=time.time)
    connected_at: float = field(default_factory=time.time)

    def touch(self):
        self.last_seen = time.time()

    @property
    def is_alive(self) -> bool:
        return (time.time() - self.last_seen) < HEARTBEAT_TIMEOUT


class AgentManager:
    def __init__(self):
        self._agents: Dict[str, AgentConnection] = {}
        self._lock = asyncio.Lock()
        self._status_callbacks: list = []
        self._connect_callbacks: list = []    # Phase 5: RecoveryManager
        self._disconnect_callbacks: list = []  # Phase 5: RecoveryManager

    # ------------------------------------------------------------------
    # 连接管理

    async def connect(self, agent_id: str, websocket: WebSocket):
        await websocket.accept()
        async with self._lock:
            self._agents[agent_id] = AgentConnection(
                agent_id=agent_id,
                websocket=websocket,
            )
        logger.info(f"Agent connected: {agent_id}  (total={len(self._agents)})")
        for cb in self._connect_callbacks:
            cb(agent_id)

    async def disconnect(self, agent_id: str):
        async with self._lock:
            self._agents.pop(agent_id, None)
        logger.info(f"Agent disconnected: {agent_id}  (total={len(self._agents)})")
        for cb in self._disconnect_callbacks:
            cb(agent_id)

    # ------------------------------------------------------------------
    # 状态更新

    async def update_status(self, agent_id: str, state: AgentState,
                            task_id: Optional[str] = None,
                            step_id: Optional[str] = None):
        async with self._lock:
            conn = self._agents.get(agent_id)
            if conn is None:
                return
            conn.touch()
            conn.state = state
            conn.task_id = task_id
            conn.step_id = step_id

        status = AgentStatus(
            agent_id=agent_id, state=state,
            task_id=task_id, step_id=step_id,
        )
        for cb in self._status_callbacks:
            await cb(status)

    def on_status_change(self, callback):
        self._status_callbacks.append(callback)

    def on_connect(self, callback):
        """callback(agent_id: str)"""
        self._connect_callbacks.append(callback)

    def on_disconnect(self, callback):
        """callback(agent_id: str)"""
        self._disconnect_callbacks.append(callback)

    # ------------------------------------------------------------------
    # 消息发送

    async def send(self, agent_id: str, data: dict) -> bool:
        conn = self._agents.get(agent_id)
        if conn is None:
            logger.warning(f"Send failed: agent not connected: {agent_id}")
            return False
        try:
            await conn.websocket.send_json(data)
            return True
        except Exception as e:
            logger.error(f"Send error to {agent_id}: {e}")
            await self.disconnect(agent_id)
            return False

    async def broadcast(self, data: dict, state_filter: Optional[AgentState] = None):
        agents = list(self._agents.keys())
        for agent_id in agents:
            conn = self._agents.get(agent_id)
            if conn and (state_filter is None or conn.state == state_filter):
                await self.send(agent_id, data)

    async def control(self, agent_id: str, command: str, reason: str = "") -> bool:
        msg = ControlMessage(command=command, reason=reason)
        return await self.send(agent_id, msg.model_dump())

    # ------------------------------------------------------------------
    # 查询

    def get_all(self) -> Dict[str, AgentConnection]:
        return dict(self._agents)

    def get(self, agent_id: str) -> Optional[AgentConnection]:
        return self._agents.get(agent_id)

    def online_count(self) -> int:
        return len(self._agents)

    # ------------------------------------------------------------------
    # 心跳监控（后台任务）

    async def heartbeat_monitor(self):
        while True:
            await asyncio.sleep(10)
            stale = [
                aid for aid, conn in self._agents.items()
                if not conn.is_alive
            ]
            for agent_id in stale:
                logger.warning(f"Heartbeat timeout: {agent_id}")
                await self.disconnect(agent_id)
