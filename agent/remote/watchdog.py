"""
RDP 会话健康巡检与自动恢复（RdpWatchdog）
- 自动恢复被最小化的 mstsc 窗口（防止远端暂停渲染）
- 检测 mstsc 窗口异常退出并触发重连
- 连续失败超出阈值时回调告警（可对接 Master AlertManager）
"""
from __future__ import annotations

import asyncio
import logging
from typing import Callable, Dict, List, Optional

from agent.remote.rdp_session import RdpSession

logger = logging.getLogger(__name__)


class RdpWatchdog:
    def __init__(
        self,
        sessions: List[RdpSession],
        interval_sec: float = 5.0,
        on_alert: Optional[Callable[[str, str], None]] = None,
    ):
        self.sessions = sessions
        self.interval_sec = max(1.0, float(interval_sec))
        self.on_alert = on_alert
        self._running = False
        self._alerted: Dict[str, bool] = {}

    def check_once(self) -> Dict[str, str]:
        """执行一轮同步巡检，返回各 session 的状态摘要。"""
        statuses: Dict[str, str] = {}
        for session in self.sessions:
            sid = session.session_id
            if not session.is_alive():
                logger.warning(f"[Watchdog] Session '{sid}' window not alive")
                if session.auto_reconnect:
                    ok = session.reconnect()
                    if ok:
                        statuses[sid] = "reconnected"
                        self._alerted[sid] = False
                    else:
                        statuses[sid] = "dead"
                        self._notify_once(sid, "RDP 重连失败，已达最大重试次数")
                else:
                    statuses[sid] = "dead"
                    self._notify_once(sid, "RDP 会话已断开（未开启自动重连）")
                continue

            if session.is_minimized():
                session.restore_if_minimized()
                statuses[sid] = "restored"
            else:
                session.viewport.refresh()
                statuses[sid] = "ok"
                self._alerted[sid] = False
        return statuses

    async def run(self):
        self._running = True
        logger.info(
            f"[Watchdog] Started monitoring {len(self.sessions)} RDP session(s) "
            f"every {self.interval_sec}s"
        )
        while self._running:
            try:
                await asyncio.to_thread(self.check_once)
            except Exception as e:
                logger.exception(f"[Watchdog] check error: {e}")
            await asyncio.sleep(self.interval_sec)

    def stop(self):
        self._running = False

    def _notify_once(self, session_id: str, reason: str):
        if not self._alerted.get(session_id):
            self._alerted[session_id] = True
            if self.on_alert:
                try:
                    self.on_alert(session_id, reason)
                except Exception as e:
                    logger.warning(f"[Watchdog] on_alert callback failed: {e}")
