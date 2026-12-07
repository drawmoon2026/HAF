"""
主控服务器
- WebSocket: ws://host:8765/ws/{agent_id}  ← Agent 连接
- REST API:  http://host:8765/api/...       ← Dashboard 调用
"""
from __future__ import annotations

import json
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from shared.config_loader import ConfigLoader
from shared.models import AgentState, ReviewDecision
from shared.protocol import parse_agent_message, ReviewResultMessage

from biz_center.api.knowledge import router as knowledge_router
from biz_center.api.task_progress import (
    dispatch_lifespan,
    monitor_queue,
    router as progress_router,
    task_progress,
)
from biz_center.api.tasks import api_biz_tasks, router as tasks_router
from .agent_manager import AgentManager
from .alert_manager import AlertLevel, AlertManager
from .dashboard_manager import DashboardManager
from .data_collector import DataCollector
from .recovery_manager import RecoveryManager
from .review_queue import ReviewQueue
from .task_scheduler import TaskScheduler
from skill_library.store import SkillStore

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# 全局单例

agent_manager = AgentManager()
review_queue = ReviewQueue()
dashboard = DashboardManager()
data_collector = DataCollector()
loader = ConfigLoader(profiles_dir="profiles")
scheduler = TaskScheduler(loader)
# 优先从 YAML 加载告警配置，文件不存在则退回到环境变量
_alert_yaml = Path("profiles/alert_config.yaml")
if _alert_yaml.exists():
    try:
        from .alert_manager import load_from_yaml as _load_alert_yaml
        alert_manager = _load_alert_yaml(str(_alert_yaml))
    except Exception as _e:
        logging.getLogger(__name__).warning(f"Alert YAML load failed: {_e}, using env vars")
        alert_manager = AlertManager()
else:
    alert_manager = AlertManager()

recovery_manager = RecoveryManager(agent_manager, alert_manager)  # Phase 5
skill_store = SkillStore()


# ------------------------------------------------------------------
# 生命周期

@asynccontextmanager
async def lifespan(app: FastAPI):
    import asyncio
    monitor = asyncio.create_task(agent_manager.heartbeat_monitor())
    status_push = asyncio.create_task(_periodic_status_push())
    biz_push = asyncio.create_task(_push_biz_snapshots())

    # 状态变化时推送给 Dashboard
    async def on_status(status):
        snapshot = _build_agents_snapshot()
        await dashboard.push_agents_snapshot(snapshot)
    agent_manager.on_status_change(on_status)

    # Phase 5: RecoveryManager 状态跟踪
    agent_manager.on_status_change(recovery_manager.notify_state_change_async)
    agent_manager.on_connect(recovery_manager.notify_reconnect)
    agent_manager.on_disconnect(recovery_manager.notify_disconnect)

    # 新审核请求推送给 Dashboard
    async def on_review_new(item):
        await dashboard.push_review_new(_serialize_review_item(item))
        await dashboard.push_log("warn",
            f"[{item.request.agent_id}] 审核请求: {item.request.step_id}")
    review_queue.on_new_item(on_review_new)

    # 训练数据自动收集
    data_collector.hook_review_queue(review_queue)

    # Phase 5: 启动告警与恢复管理器
    alert_manager.start()
    recovery_manager.start()

    # 启动时加载默认任务分配方案
    # 可通过环境变量 HAF_ASSIGNMENT 覆盖，默认 session_01
    _default_assignment = os.environ.get("HAF_ASSIGNMENT", "session_01")
    try:
        scheduler.load_assignment(_default_assignment)
        logger.info(f"Default assignment loaded: {_default_assignment}")
    except FileNotFoundError:
        logger.info(
            f"No default assignment file found ({_default_assignment}.yaml), "
            "use POST /api/assignment/<id>/load to assign tasks manually"
        )

    # 定期清理审核历史（每小时，保留24小时内记录）
    cleanup_task = asyncio.create_task(_periodic_review_cleanup())

    logger.info("Master server started")
    async with dispatch_lifespan(app):
        yield
    monitor.cancel()
    status_push.cancel()
    biz_push.cancel()
    cleanup_task.cancel()
    alert_manager.stop()
    recovery_manager.stop()
    logger.info("Master server stopped")


async def _periodic_status_push():
    """每3秒向 Dashboard 推送全量 Agent 状态"""
    import asyncio
    while True:
        await asyncio.sleep(3)
        await dashboard.push_agents_snapshot(_build_agents_snapshot())


def _is_allowed_ws_origin(origin: str | None) -> bool:
    if not origin:
        return True
    parsed = urlsplit(origin)
    return parsed.scheme in {"http", "https"} and parsed.hostname in {"127.0.0.1", "localhost"}


def _biz_tasks_comparable(tasks: list[dict]) -> list[dict]:
    """剥离纯时间戳与帧号递增字段，避免静止角色触发高频 BIZ_TASKS 重复广播。"""
    stripped = []
    for item in tasks:
        row = {k: v for k, v in item.items() if k not in ("observed_at", "frame_seq")}
        if isinstance(row.get("motion"), dict):
            row["motion"] = {k: v for k, v in row["motion"].items() if k != "stationary_ms"}
        if isinstance(row.get("position_check"), dict):
            row["position_check"] = {
                k: v for k, v in row["position_check"].items() if k not in ("confirmed_at", "frame_seq")
            }
        stripped.append(row)
    return stripped


def _biz_queue_comparable(queue: dict) -> dict:
    roles = []
    for r in queue.get("roles") or []:
        row = {k: v for k, v in r.items() if k != "observed_at"}
        if isinstance(row.get("position_check"), dict):
            row["position_check"] = {
                k: v for k, v in row["position_check"].items() if k != "confirmed_at"
            }
        roles.append(row)
    return {
        "machines": queue.get("machines"),
        "roles": roles,
        "dispatch": queue.get("dispatch"),
    }


def _biz_progress_comparable(progress: dict | None) -> dict | None:
    if not isinstance(progress, dict):
        return progress
    out = dict(progress)
    obs = out.get("observed")
    if isinstance(obs, dict):
        obs_clean = {k: v for k, v in obs.items() if k not in ("observed_at", "frame_seq")}
        if isinstance(obs_clean.get("motion"), dict):
            obs_clean["motion"] = {k: v for k, v in obs_clean["motion"].items() if k != "stationary_ms"}
        if isinstance(obs_clean.get("position_check"), dict):
            obs_clean["position_check"] = {
                k: v for k, v in obs_clean["position_check"].items() if k not in ("confirmed_at", "frame_seq")
            }
        out["observed"] = obs_clean
    sa = out.get("stall_alert")
    if isinstance(sa, dict):
        sa_clean = dict(sa)
        if isinstance(sa_clean.get("stagnant_sec"), (int, float)):
            sa_clean["stagnant_sec"] = int(sa_clean["stagnant_sec"] // 5) * 5
        out["stall_alert"] = sa_clean
    return out


def _read_progress_for_ws(account: str) -> dict | None:
    try:
        return task_progress(account, number=0)
    except HTTPException as exc:
        if exc.status_code == 404:
            return None
        raise


async def _push_biz_snapshots():
    prev_tasks = None
    prev_queue = None
    prev_progress: dict[str, Any] = {}
    while True:
        await asyncio.sleep(0.5)
        if not dashboard.has_connections:
            prev_tasks = None
            prev_queue = None
            prev_progress.clear()
            continue
        try:
            tasks = await api_biz_tasks()
            comp_tasks = _biz_tasks_comparable(tasks)
            if comp_tasks != prev_tasks:
                await dashboard.broadcast({"type": "BIZ_TASKS", "tasks": tasks})
                prev_tasks = comp_tasks

            queue = await asyncio.to_thread(monitor_queue)
            comp_queue = _biz_queue_comparable(queue)
            if comp_queue != prev_queue:
                await dashboard.broadcast({"type": "BIZ_QUEUE", "queue": queue})
                prev_queue = comp_queue

            active_subs = dashboard.subscribed_accounts()
            for stale_aid in list(prev_progress.keys()):
                if stale_aid not in active_subs:
                    prev_progress.pop(stale_aid, None)
            for aid in active_subs:
                prog = await asyncio.to_thread(_read_progress_for_ws, aid)
                comp_prog = _biz_progress_comparable(prog)
                if aid not in prev_progress or comp_prog != prev_progress[aid]:
                    await dashboard.push_to(
                        dashboard.subscribers_for(aid),
                        {"type": "BIZ_PROGRESS", "account": aid, "progress": prog},
                    )
                    prev_progress[aid] = comp_prog
        except Exception:
            logger.exception("读取任务监控快照失败")
            await asyncio.sleep(1)


async def _periodic_review_cleanup():
    """每小时清理24小时前已解决的审核记录，防止内存泄漏"""
    import asyncio
    while True:
        await asyncio.sleep(3600)
        review_queue.cleanup(max_age_hours=24)


def _build_agents_snapshot() -> list:
    return [
        {
            "agent_id": c.agent_id,
            "state": c.state,
            "task_id": c.task_id,
            "step_id": c.step_id,
            "last_seen": c.last_seen,
            "is_alive": c.is_alive,
        }
        for c in agent_manager.get_all().values()
    ]


def _serialize_review_item(item) -> dict:
    return {
        "request_id": item.request.request_id,
        "agent_id": item.request.agent_id,
        "task_id": item.request.task_id,
        "step_id": item.request.step_id,
        "trigger": item.request.trigger.value,
        "ai_suggestion": item.request.ai_suggestion.model_dump()
            if item.request.ai_suggestion else None,
        "failure_history": item.request.failure_history,
        "pending_seconds": item.pending_seconds,
        "screenshot_b64": item.request.screenshot_b64,
    }


# ------------------------------------------------------------------
# FastAPI App

app = FastAPI(title="HAF Master", version="1.0", lifespan=lifespan)
app.include_router(knowledge_router)
app.include_router(progress_router)
app.include_router(tasks_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8765",
        "http://localhost:8765",
        "http://127.0.0.1:8768",
        "http://localhost:8768",
        "http://127.0.0.1:8800",
        "http://localhost:8800",
    ],
    allow_origin_regex=r"^http://(127\.0\.0\.1|localhost)(:\d+)?$",
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


# ------------------------------------------------------------------
# WebSocket: Dashboard 端点（必须在 /ws/{agent_id} 之前注册）

@app.websocket("/dash/ws")
async def ws_dashboard_route(websocket: WebSocket):
    await _ws_dashboard_handler(websocket)


# ------------------------------------------------------------------
# WebSocket: Agent 连接端点

@app.websocket("/ws/{agent_id}")
async def ws_agent(websocket: WebSocket, agent_id: str):
    await agent_manager.connect(agent_id, websocket)
    try:
        # 上线后自动下发任务
        payload = scheduler.build_task_assign_payload(agent_id)
        if payload:
            await agent_manager.send(agent_id, payload)
            logger.info(f"Task assigned to {agent_id}: {payload['task_id']}")
        else:
            logger.info(f"No task assigned for {agent_id}")

        # 消息循环
        while True:
            raw = await websocket.receive_json()
            await _handle_agent_message(agent_id, raw)

    except WebSocketDisconnect:
        logger.info(f"Agent disconnected: {agent_id}")
    except Exception as e:
        logger.error(f"Agent WS error [{agent_id}]: {e}")
    finally:
        await agent_manager.disconnect(agent_id)


async def _handle_agent_message(agent_id: str, raw: dict):
    try:
        msg = parse_agent_message(raw)
    except Exception as e:
        logger.warning(f"Unknown message from {agent_id}: {e}")
        return

    msg_type = raw.get("type")

    if msg_type == "STATUS":
        await agent_manager.update_status(
            agent_id,
            state=msg.state,
            task_id=msg.task_id,
            step_id=msg.step_id,
        )

    elif msg_type == "REVIEW_REQUEST":
        # 不在消息循环中阻塞，异步处理审核请求
        import asyncio
        asyncio.create_task(_process_review(agent_id, msg))

    elif msg_type == "EXCEPTION":
        logger.error(
            f"Exception from {agent_id}: [{msg.error_code}] {msg.error_detail}"
        )
        await agent_manager.update_status(agent_id, AgentState.ERROR)
        # Phase 5: 异常告警
        import asyncio
        asyncio.create_task(alert_manager.alert(
            AlertLevel.CRITICAL,
            f"Agent 异常: {agent_id}",
            f"[{msg.error_code}] {msg.error_detail}",
            key=f"exception:{agent_id}:{msg.error_code}",
        ))

    elif msg_type == "STEP_RESULT":
        status = "OK" if msg.success else "FAIL"
        logger.info(
            f"Step result [{agent_id}] {msg.step_id}: {status} "
            f"({msg.duration_ms}ms)"
        )
        # Phase 5: 通知 RecoveryManager 步骤结果
        if msg.success:
            recovery_manager.notify_step_success(agent_id)
        else:
            recovery_manager.notify_step_failure(agent_id)


async def _process_review(agent_id: str, msg):
    """推入审核队列，等待结果，发回 Agent"""
    await agent_manager.update_status(agent_id, AgentState.WAITING_REVIEW)
    decision = await review_queue.push(msg)
    await agent_manager.update_status(agent_id, AgentState.RUNNING)

    result = ReviewResultMessage(
        request_id=msg.request_id,
        step_id=msg.step_id,
        decision=decision,
    )
    await agent_manager.send(agent_id, result.model_dump())


async def _ws_dashboard_handler(websocket: WebSocket):
    if not _is_allowed_ws_origin(websocket.headers.get("origin")):
        await websocket.close(code=1008, reason="origin_not_allowed")
        return
    await dashboard.connect(websocket)
    try:
        # 连接时推送当前快照（Agent、任务态、队列态）
        await dashboard.send_one(websocket, {"type": "AGENTS_SNAPSHOT", "agents": _build_agents_snapshot()})
        await dashboard.send_one(websocket, {"type": "BIZ_TASKS", "tasks": await api_biz_tasks()})
        await dashboard.send_one(websocket, {"type": "BIZ_QUEUE", "queue": await asyncio.to_thread(monitor_queue)})
        pending = [_serialize_review_item(i) for i in review_queue.pending()]
        for item in pending:
            await dashboard.send_one(websocket, {"type": "REVIEW_NEW", "item": item})

        # 接收 Dashboard 指令（仅允许评审/Agent 控制与只读进度订阅）
        while True:
            raw = await websocket.receive_json()
            await _handle_dashboard_message(websocket, raw)
    except WebSocketDisconnect:
        pass
    finally:
        await dashboard.disconnect(websocket)


async def _handle_dashboard_message(websocket: WebSocket, raw: dict):
    msg_type = raw.get("type")

    if msg_type == "SUBSCRIBE_PROGRESS":
        account = str(raw.get("account") or "").strip()
        dashboard.set_progress_subscription(websocket, account or None)
        if account:
            prog = await asyncio.to_thread(_read_progress_for_ws, account)
            await dashboard.send_one(
                websocket,
                {"type": "BIZ_PROGRESS", "account": account, "progress": prog},
            )
        return

    if msg_type == "REVIEW_DECISION":
        request_id = raw.get("request_id")
        decision_str = raw.get("decision", "APPROVE")
        reviewer_id = raw.get("reviewer_id", "dashboard")
        try:
            decision = ReviewDecision(decision_str)
        except ValueError:
            decision = ReviewDecision.APPROVE
        ok = review_queue.resolve(request_id, decision, reviewer_id)
        if ok:
            await dashboard.push_review_resolved(request_id, decision_str)

    elif msg_type == "CONTROL":
        agent_id = raw.get("agent_id")
        command = raw.get("command", "PAUSE")
        reason = raw.get("reason", "dashboard")
        if agent_id:
            await agent_manager.control(agent_id, command, reason)
            await dashboard.push_log("info",
                f"[{agent_id}] 控制指令: {command}")


# ------------------------------------------------------------------
# REST API: Dashboard 用

@app.get("/api/agents")
async def api_agents():
    agents = agent_manager.get_all()
    return [
        {
            "agent_id": c.agent_id,
            "state": c.state,
            "task_id": c.task_id,
            "step_id": c.step_id,
            "last_seen": c.last_seen,
        }
        for c in agents.values()
    ]


@app.get("/api/review/pending")
async def api_review_pending():
    items = review_queue.pending()
    return [
        {
            "request_id": i.request.request_id,
            "agent_id": i.request.agent_id,
            "task_id": i.request.task_id,
            "step_id": i.request.step_id,
            "trigger": i.request.trigger,
            "ai_suggestion": i.request.ai_suggestion,
            "pending_seconds": i.pending_seconds,
            "screenshot_b64": i.request.screenshot_b64,
        }
        for i in items
    ]


class ReviewPayload(BaseModel):
    decision: ReviewDecision
    reviewer_id: str = "dashboard"
    corrected_action: Dict[str, Any] = {}


@app.post("/api/review/{request_id}")
async def api_review_resolve(request_id: str, payload: ReviewPayload):
    ok = review_queue.resolve(
        request_id=request_id,
        decision=payload.decision,
        reviewer_id=payload.reviewer_id,
        corrected_action=payload.corrected_action or None,
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Review request not found")
    return {"ok": True}


@app.post("/api/agents/{agent_id}/control")
async def api_control(agent_id: str, command: str, reason: str = ""):
    ok = await agent_manager.control(agent_id, command, reason)
    return {"ok": ok}


@app.post("/api/assignment/{assignment_id}/load")
async def api_load_assignment(assignment_id: str):
    scheduler.load_assignment(assignment_id)
    return scheduler.summary()


@app.get("/api/status")
async def api_status():
    return {
        "online_agents": agent_manager.online_count(),
        "pending_reviews": len(review_queue.pending()),
        "assignments": scheduler.summary(),
        "training_data": data_collector.stats(),
    }


@app.get("/dashboard")
async def task_dashboard():
    return FileResponse(Path(__file__).resolve().parents[1] / "dashboard/index.html")


@app.get("/api/training/stats")
async def api_training_stats():
    return data_collector.stats()


@app.post("/api/training/export")
async def api_training_export(fmt: str = "jsonl"):
    msg = data_collector.export(fmt)
    return {"ok": True, "message": msg}


@app.get("/api/review/history")
async def api_review_history(limit: int = 50):
    items = review_queue.history(limit=limit)
    return [
        {
            "request_id": i.request.request_id,
            "agent_id": i.request.agent_id,
            "task_id": i.request.task_id,
            "step_id": i.request.step_id,
            "trigger": i.request.trigger.value,
            "decision": i.decision.value,
            "reviewer_id": i.reviewer_id,
            "pending_seconds": round(i.pending_seconds, 1),
            "resolved_at": i.resolved_at,
        }
        for i in items
    ]


class AssignPayload(BaseModel):
    agent_id: str
    task_id: str


@app.post("/api/scheduler/assign")
async def api_scheduler_assign(payload: AssignPayload):
    try:
        scheduler.assign_manually(payload.agent_id, payload.task_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return scheduler.summary()


@app.get("/api/recovery/health")
async def api_recovery_health():
    return recovery_manager.health_summary()


@app.get("/api/training/records")
async def api_training_records(limit: int = 50, offset: int = 0, decision: str = ""):
    return data_collector.dataset.query(
        limit=limit, offset=offset, decision=decision or None
    )


@app.get("/api/skills")
async def api_skills():
    skills = skill_store.list_all(approved_only=False)
    return [
        {
            "id": s.id,
            "name": s.name,
            "description": s.description,
            "tags": s.tags,
            "success_rate": s.success_rate,
            "used_count": s.used_count,
            "approved_by": s.approved_by,
            "created_from": s.created_from.value,
            "created_at": s.created_at.isoformat(),
            "version": s.version,
        }
        for s in skills
    ]


@app.get("/api/skills/stats")
async def api_skills_stats():
    all_skills = skill_store.list_all(approved_only=False)
    approved = [s for s in all_skills if s.approved_by]
    return {
        "total": len(all_skills),
        "approved": len(approved),
        "avg_success_rate": round(
            sum(s.success_rate for s in all_skills) / max(len(all_skills), 1), 3
        ),
        "total_used": sum(s.used_count for s in all_skills),
    }


# ------------------------------------------------------------------
# 启动入口

def run(host: str = "0.0.0.0", port: int = 8765):
    from biz_center.observability.logging_setup import configure_logging
    configure_logging("master")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    run()
