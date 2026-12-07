"""
人工审核队列
- Agent 推入 REVIEW_REQUEST → 返回 Future，等待决定
- Dashboard / 控制台 调用 resolve() → Future 完成，Agent 继续执行
- 审核记录自动落库（训练数据来源）
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from shared.models import ReviewDecision
from shared.protocol import ReviewRequestMessage

logger = logging.getLogger(__name__)


@dataclass
class ReviewItem:
    request: ReviewRequestMessage
    future: asyncio.Future
    created_at: float = field(default_factory=time.time)
    resolved_at: Optional[float] = None
    decision: Optional[ReviewDecision] = None
    reviewer_id: Optional[str] = None

    @property
    def pending_seconds(self) -> float:
        return time.time() - self.created_at

    @property
    def is_pending(self) -> bool:
        return self.decision is None


class ReviewQueue:
    def __init__(self):
        self._items: Dict[str, ReviewItem] = {}   # request_id → ReviewItem
        self._new_item_callbacks: list = []

    # ------------------------------------------------------------------
    # Agent 端

    async def push(self, request: ReviewRequestMessage) -> ReviewDecision:
        """
        Agent 调用：推入审核请求，挂起等待人工决定。
        返回值为最终决定（APPROVE / REJECT / CORRECT / ESCALATE）。
        """
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()

        item = ReviewItem(request=request, future=future)
        self._items[request.request_id] = item

        logger.info(
            f"Review pushed: {request.request_id} "
            f"agent={request.agent_id} step={request.step_id} "
            f"trigger={request.trigger}"
        )

        # 通知 Dashboard 有新审核项
        for cb in self._new_item_callbacks:
            await cb(item)

        # 阻塞等待 resolve()
        decision = await future
        return decision

    # ------------------------------------------------------------------
    # Dashboard / 控制台端

    def resolve(
        self,
        request_id: str,
        decision: ReviewDecision,
        reviewer_id: str = "system",
        corrected_action: Optional[dict] = None,
    ) -> bool:
        """
        审核员调用：提交决定，唤醒等待的 Agent。
        """
        item = self._items.get(request_id)
        if item is None:
            logger.warning(f"Review not found: {request_id}")
            return False
        if item.future.done():
            logger.warning(f"Review already resolved: {request_id}")
            return False

        item.decision = decision
        item.reviewer_id = reviewer_id
        item.resolved_at = time.time()
        item.future.set_result(decision)

        latency_ms = int((item.resolved_at - item.created_at) * 1000)
        logger.info(
            f"Review resolved: {request_id} "
            f"decision={decision} latency={latency_ms}ms"
        )
        return True

    # ------------------------------------------------------------------
    # 查询

    def pending(self) -> List[ReviewItem]:
        return [i for i in self._items.values() if i.is_pending]

    def get(self, request_id: str) -> Optional[ReviewItem]:
        return self._items.get(request_id)

    def history(self, limit: int = 100) -> List[ReviewItem]:
        resolved = [i for i in self._items.values() if not i.is_pending]
        return sorted(resolved, key=lambda x: x.resolved_at or 0, reverse=True)[:limit]

    def on_new_item(self, callback):
        self._new_item_callbacks.append(callback)

    def cleanup(self, max_age_hours: int = 24) -> int:
        """清理超过 max_age_hours 小时的已解决记录，防止内存无限增长。返回清理条数。"""
        cutoff = time.time() - max_age_hours * 3600
        stale = [
            rid for rid, item in self._items.items()
            if not item.is_pending
            and item.resolved_at is not None
            and item.resolved_at < cutoff
        ]
        for rid in stale:
            del self._items[rid]
        if stale:
            logger.info(f"ReviewQueue cleanup: removed {len(stale)} records older than {max_age_hours}h")
        return len(stale)
