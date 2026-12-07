"""
故障检测与自动恢复管理器 (Phase 5)

检测规则:
  1. Agent 崩溃: 断线后超过 crash_timeout_seconds 未重连 → CRITICAL 告警
  2. Agent 卡死: RUNNING 状态超过 stuck_running_seconds 步骤无进展 → RESTART
  3. 审核超时:  WAITING_REVIEW 超过 review_timeout_seconds → WARN 告警催审
  4. 连续失败:  step 连续失败 >= max_consecutive_failures → PAUSE + CRITICAL 告警

恢复动作: RESTART 控制指令 / PAUSE 控制指令 / 告警通知
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Dict, Optional

from shared.models import AgentState

from .alert_manager import AlertLevel, AlertManager

logger = logging.getLogger(__name__)


@dataclass
class RecoveryConfig:
    # 断线超过此时间视为崩溃（秒）
    crash_timeout_seconds: int = 60
    # RUNNING 状态超过此时间无步骤进展视为卡死（秒）
    stuck_running_seconds: int = 300
    # WAITING_REVIEW 超过此时间催促审核（秒）
    review_timeout_seconds: int = 120
    # 连续失败次数上限，超过则暂停
    max_consecutive_failures: int = 5
    # 健康检查轮询间隔（秒）
    check_interval_seconds: int = 15


@dataclass
class _AgentHealth:
    agent_id: str
    last_state: AgentState = AgentState.IDLE
    state_since: float = field(default_factory=time.time)
    last_step_id: Optional[str] = None
    consecutive_failures: int = 0
    disconnected_at: Optional[float] = None
    recovery_count: int = 0


class RecoveryManager:
    """
    挂接到 AgentManager，定期轮询所有 Agent 健康状态并执行自动恢复。

    接入方式（在 server.py lifespan 中）:
        recovery = RecoveryManager(agent_manager, alert_manager)
        recovery.start()
        agent_manager.on_status_change(recovery.notify_state_change_async)
        agent_manager.on_connect(recovery.notify_reconnect)
        agent_manager.on_disconnect(recovery.notify_disconnect)
    """

    def __init__(
        self,
        agent_manager,
        alert_manager: AlertManager,
        config: Optional[RecoveryConfig] = None,
    ):
        self._agents = agent_manager
        self._alert = alert_manager
        self._cfg = config or RecoveryConfig()
        self._health: Dict[str, _AgentHealth] = {}
        self._task: Optional[asyncio.Task] = None

    def start(self):
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._monitor_loop())
            logger.info("RecoveryManager started")

    def stop(self):
        if self._task:
            self._task.cancel()

    # ------------------------------------------------------------------
    # 外部事件通知（由 AgentManager 回调）

    async def notify_state_change_async(self, status):
        """AgentManager.on_status_change 回调（异步）"""
        record = self._get_or_create(status.agent_id)
        if record.last_state != status.state or record.last_step_id != status.step_id:
            record.last_state = status.state
            record.last_step_id = status.step_id
            record.state_since = time.time()

    def notify_reconnect(self, agent_id: str):
        record = self._get_or_create(agent_id)
        record.disconnected_at = None
        record.consecutive_failures = 0
        logger.info(f"[Recovery] {agent_id} reconnected")

    def notify_disconnect(self, agent_id: str):
        record = self._get_or_create(agent_id)
        record.disconnected_at = time.time()
        logger.info(f"[Recovery] {agent_id} disconnected")

    def notify_step_success(self, agent_id: str):
        record = self._get_or_create(agent_id)
        record.consecutive_failures = 0

    def notify_step_failure(self, agent_id: str):
        record = self._get_or_create(agent_id)
        record.consecutive_failures += 1

    # ------------------------------------------------------------------
    # 监控循环

    async def _monitor_loop(self):
        while True:
            await asyncio.sleep(self._cfg.check_interval_seconds)
            try:
                await self._check_all()
            except Exception as e:
                logger.error(f"RecoveryManager check error: {e}")

    async def _check_all(self):
        now = time.time()
        for agent_id, record in list(self._health.items()):
            await self._check_agent(agent_id, record, now)

    async def _check_agent(self, agent_id: str, record: _AgentHealth, now: float):
        cfg = self._cfg

        # 1. 崩溃检测：断线超时
        if record.disconnected_at is not None:
            offline_secs = now - record.disconnected_at
            if offline_secs >= cfg.crash_timeout_seconds:
                await self._handle_crash(agent_id, offline_secs)
                # 重置避免重复告警，等下次断线再触发
                record.disconnected_at = None
            return  # 已断线，跳过其他检查

        # 确认仍在线
        if self._agents.get(agent_id) is None:
            return

        state_secs = now - record.state_since

        # 2. 卡死检测：RUNNING 过久
        if (record.last_state == AgentState.RUNNING
                and state_secs >= cfg.stuck_running_seconds):
            await self._handle_stuck(agent_id, state_secs)

        # 3. 审核超时：WAITING_REVIEW 过久
        elif (record.last_state == AgentState.WAITING_REVIEW
              and state_secs >= cfg.review_timeout_seconds):
            await self._handle_review_timeout(agent_id, state_secs)

        # 4. 连续失败过多
        if record.consecutive_failures >= cfg.max_consecutive_failures:
            await self._handle_consecutive_failures(
                agent_id, record.consecutive_failures
            )

    # ------------------------------------------------------------------
    # 恢复动作

    async def _handle_crash(self, agent_id: str, offline_secs: float):
        logger.error(
            f"[Recovery] Crash detected: {agent_id} (offline {offline_secs:.0f}s)"
        )
        await self._alert.alert(
            AlertLevel.CRITICAL,
            f"Agent 崩溃: {agent_id}",
            f"Agent 已离线 {offline_secs:.0f} 秒，疑似进程崩溃，请检查并重启。",
            key=f"crash:{agent_id}",
        )

    async def _handle_stuck(self, agent_id: str, stuck_secs: float):
        logger.warning(
            f"[Recovery] Stuck detected: {agent_id} (RUNNING {stuck_secs:.0f}s)"
        )
        await self._alert.alert(
            AlertLevel.WARN,
            f"Agent 卡死: {agent_id}",
            f"Agent 在 RUNNING 状态停留 {stuck_secs:.0f} 秒无进展，已发送 RESTART 指令。",
            key=f"stuck:{agent_id}",
        )
        await self._agents.control(agent_id, "RESTART", "recovery: stuck detected")
        # 重置计时，给 RESTART 时间生效
        record = self._health.get(agent_id)
        if record:
            record.state_since = time.time()
            record.recovery_count += 1

    async def _handle_review_timeout(self, agent_id: str, wait_secs: float):
        logger.warning(
            f"[Recovery] Review timeout: {agent_id} ({wait_secs:.0f}s)"
        )
        await self._alert.alert(
            AlertLevel.WARN,
            f"审核超时: {agent_id}",
            f"Agent {agent_id} 等待人工审核已 {wait_secs:.0f} 秒，请及时处理。",
            key=f"review_timeout:{agent_id}",
        )

    async def _handle_consecutive_failures(self, agent_id: str, count: int):
        logger.error(
            f"[Recovery] Consecutive failures: {agent_id} (count={count})"
        )
        await self._alert.alert(
            AlertLevel.CRITICAL,
            f"连续失败: {agent_id}",
            f"Agent {agent_id} 连续失败 {count} 次，已暂停，请人工介入。",
            key=f"consec_fail:{agent_id}",
        )
        await self._agents.control(agent_id, "PAUSE", "recovery: too many failures")
        record = self._health.get(agent_id)
        if record:
            record.consecutive_failures = 0  # 重置，避免重复暂停

    # ------------------------------------------------------------------

    def _get_or_create(self, agent_id: str) -> _AgentHealth:
        if agent_id not in self._health:
            self._health[agent_id] = _AgentHealth(agent_id=agent_id)
        return self._health[agent_id]

    def health_summary(self) -> list:
        """返回所有 Agent 健康状态摘要（供 API 使用）"""
        return [
            {
                "agent_id": r.agent_id,
                "last_state": r.last_state.value,
                "state_since_seconds": round(time.time() - r.state_since, 1),
                "consecutive_failures": r.consecutive_failures,
                "disconnected": r.disconnected_at is not None,
                "recovery_count": r.recovery_count,
            }
            for r in self._health.values()
        ]
