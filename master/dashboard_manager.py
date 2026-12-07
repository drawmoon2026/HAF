"""
Dashboard 连接管理器
- 维护所有 Dashboard 浏览器的 WebSocket 连接与按连接进度订阅
- 向 Dashboard 推送: 状态更新、业务队列/进度增量、新审核请求、审核结果
- 单连接发送带超时保护，慢客户端自动剔除，防止阻塞主控事件循环
"""
from __future__ import annotations

import asyncio
import logging
from typing import Dict, Iterable, Set

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class DashboardManager:
    def __init__(self, send_timeout: float = 1.0):
        self._connections: Set[WebSocket] = set()
        self._progress_subs: Dict[WebSocket, str] = {}
        self.send_timeout = float(send_timeout)

    @property
    def has_connections(self) -> bool:
        return bool(self._connections)

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self._connections.add(ws)
        logger.info(f"Dashboard connected  (total={len(self._connections)})")

    async def disconnect(self, ws: WebSocket):
        self._connections.discard(ws)
        self._progress_subs.pop(ws, None)
        logger.info(f"Dashboard disconnected  (total={len(self._connections)})")

    def set_progress_subscription(self, ws: WebSocket, account: str | None) -> None:
        if ws not in self._connections:
            return
        clean = str(account or "").strip()
        if clean:
            self._progress_subs[ws] = clean
        else:
            self._progress_subs.pop(ws, None)

    def subscribed_accounts(self) -> Set[str]:
        return set(self._progress_subs.values())

    def subscribers_for(self, account: str) -> list[WebSocket]:
        return [ws for ws, aid in list(self._progress_subs.items()) if aid == account and ws in self._connections]

    async def send_one(self, ws: WebSocket, data: dict, timeout: float | None = None) -> bool:
        limit = self.send_timeout if timeout is None else float(timeout)
        try:
            await asyncio.wait_for(ws.send_json(data), timeout=limit)
            return True
        except Exception:
            await self.disconnect(ws)
            return False

    async def push_to(self, targets: Iterable[WebSocket], data: dict, timeout: float | None = None):
        sockets = list(targets)
        if not sockets:
            return
        limit = self.send_timeout if timeout is None else float(timeout)
        results = await asyncio.gather(
            *(self._try_send(ws, data, limit) for ws in sockets),
            return_exceptions=True,
        )
        for ws, ok in zip(sockets, results):
            if ok is not True:
                await self.disconnect(ws)

    @staticmethod
    async def _try_send(ws: WebSocket, data: dict, timeout: float) -> bool:
        try:
            await asyncio.wait_for(ws.send_json(data), timeout=timeout)
            return True
        except Exception:
            return False

    async def broadcast(self, data: dict, timeout: float | None = None):
        """向所有 Dashboard 推送事件（并行带单连接超时保护）"""
        if not self._connections:
            return
        await self.push_to(list(self._connections), data, timeout=timeout)

    # ------------------------------------------------------------------
    # 便捷推送方法（由 server.py 调用）

    async def push_agents_snapshot(self, agents: list):
        await self.broadcast({"type": "AGENTS_SNAPSHOT", "agents": agents})

    async def push_review_new(self, item: dict):
        await self.broadcast({"type": "REVIEW_NEW", "item": item})

    async def push_review_resolved(self, request_id: str, decision: str):
        await self.broadcast({
            "type": "REVIEW_RESOLVED",
            "request_id": request_id,
            "decision": decision,
        })

    async def push_log(self, level: str, message: str):
        await self.broadcast({"type": "LOG", "level": level, "message": message})
