"""
Agent 端主控通信客户端
- 连接主控 WebSocket，自动重连
- 定期上报 STATUS
- 处理 TASK_ASSIGN / REVIEW_RESULT / CONTROL 消息
- 为 TaskRunner 提供 review_callback
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable, Dict, Optional

from shared.models import AgentState, ReviewDecision, Task
from shared.protocol import ReviewRequestMessage, ReviewResultMessage, parse_master_message

logger = logging.getLogger(__name__)

RECONNECT_DELAY = 5      # 秒
STATUS_INTERVAL = 5      # 秒


class MasterClient:
    def __init__(
        self,
        agent_id: str,
        master_url: str = "ws://127.0.0.1:8765",
        on_task_assign: Optional[Callable[[dict], None]] = None,
        on_control: Optional[Callable[[str], None]] = None,
    ):
        self.agent_id = agent_id
        self.ws_url = f"{master_url}/ws/{agent_id}"
        self.on_task_assign = on_task_assign
        self.on_control = on_control

        self._ws = None
        self._connected = False
        self._state = AgentState.IDLE
        self._task_id: Optional[str] = None
        self._step_id: Optional[str] = None

        # request_id → Future[ReviewDecision]
        self._pending_reviews: Dict[str, asyncio.Future] = {}

    # ------------------------------------------------------------------
    # 连接管理

    async def connect_and_run(self):
        """主循环：连接断线后自动重连"""
        while True:
            try:
                await self._run_session()
            except Exception as e:
                logger.warning(f"Connection lost: {e}, retry in {RECONNECT_DELAY}s")
            self._connected = False
            await asyncio.sleep(RECONNECT_DELAY)

    async def _run_session(self):
        import websockets  # type: ignore

        logger.info(f"Connecting to master: {self.ws_url}")
        async with websockets.connect(self.ws_url) as ws:
            self._ws = ws
            self._connected = True
            logger.info("Connected to master")

            status_task = asyncio.create_task(self._status_loop())
            try:
                async for raw in ws:
                    import json
                    data = json.loads(raw)
                    await self._handle_master_message(data)
            finally:
                status_task.cancel()
                self._ws = None

    async def _handle_master_message(self, data: dict):
        msg_type = data.get("type")
        try:
            msg = parse_master_message(data)
        except Exception as e:
            logger.warning(f"Unknown master message: {e}")
            return

        if msg_type == "TASK_ASSIGN":
            logger.info(f"Task assigned: {msg.task_id}")
            if self.on_task_assign:
                self.on_task_assign(data)

        elif msg_type == "REVIEW_RESULT":
            future = self._pending_reviews.pop(msg.request_id, None)
            if future and not future.done():
                future.set_result(msg.decision)
            else:
                logger.warning(f"No pending review for: {msg.request_id}")

        elif msg_type == "CONTROL":
            logger.info(f"Control command: {msg.command} reason={msg.reason}")
            if self.on_control:
                self.on_control(msg.command)

    # ------------------------------------------------------------------
    # 状态上报

    async def _status_loop(self):
        while True:
            await asyncio.sleep(STATUS_INTERVAL)
            await self.send_status()

    async def send_status(self, screenshot_b64: Optional[str] = None):
        if not self._connected or self._ws is None:
            return
        payload = {
            "type": "STATUS",
            "agent_id": self.agent_id,
            "state": self._state,
            "task_id": self._task_id,
            "step_id": self._step_id,
        }
        if screenshot_b64:
            payload["screenshot_b64"] = screenshot_b64
        await self._send_raw(payload)

    def update_state(self, state: AgentState, task_id: Optional[str] = None,
                     step_id: Optional[str] = None):
        self._state = state
        if task_id is not None:
            self._task_id = task_id
        if step_id is not None:
            self._step_id = step_id

    # ------------------------------------------------------------------
    # 审核回调（TaskRunner 使用）

    async def review_callback(self, msg: ReviewRequestMessage) -> ReviewDecision:
        """
        推送 REVIEW_REQUEST 给主控，等待主控返回 REVIEW_RESULT。
        """
        if not self._connected or self._ws is None:
            logger.warning("Not connected to master, auto-approving review")
            return ReviewDecision.APPROVE

        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._pending_reviews[msg.request_id] = future

        await self._send_raw(msg.model_dump(mode="json"))
        logger.info(f"Review request sent: {msg.request_id}")

        try:
            decision = await asyncio.wait_for(future, timeout=300)
            return decision
        except asyncio.TimeoutError:
            logger.warning(f"Review timeout: {msg.request_id}, auto-approving")
            self._pending_reviews.pop(msg.request_id, None)
            return ReviewDecision.APPROVE

    # ------------------------------------------------------------------
    # 步骤结果上报

    async def send_step_result(
        self,
        task_id: str,
        step_id: str,
        success: bool,
        duration_ms: int,
    ):
        payload = {
            "type": "STEP_RESULT",
            "agent_id": self.agent_id,
            "task_id": task_id,
            "step_id": step_id,
            "success": success,
            "duration_ms": duration_ms,
        }
        await self._send_raw(payload)

    # ------------------------------------------------------------------
    # 异常上报

    async def send_exception(self, error_code: str, detail: str,
                             task_id: Optional[str] = None,
                             step_id: Optional[str] = None):
        payload = {
            "type": "EXCEPTION",
            "agent_id": self.agent_id,
            "task_id": task_id,
            "step_id": step_id,
            "error_code": error_code,
            "error_detail": detail,
        }
        await self._send_raw(payload)

    async def _send_raw(self, data: dict):
        if self._ws is None:
            return
        import json
        try:
            await self._ws.send(json.dumps(data, default=str))
        except Exception as e:
            logger.error(f"Send error: {e}")
