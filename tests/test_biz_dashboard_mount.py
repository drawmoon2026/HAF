"""HAF 主控和原独立启动入口挂载同一组业务处理器。"""
from fastapi.testclient import TestClient
from fastapi import routing

from biz_center.api import knowledge, task_progress, tasks
from master import knowledge as legacy_knowledge
from master import server, task_progress as legacy_progress


def test_master_mounts_business_routes_once():
    resolve_routes = getattr(routing, "iter_route_contexts", iter)
    mounted_routes = list(resolve_routes(server.app.routes))
    for router in (knowledge.router, task_progress.router, tasks.router):
        for route in resolve_routes(router.routes):
            matches = [r.endpoint for r in mounted_routes
                       if r.path == route.path and getattr(r, "methods", None) == route.methods]
            assert matches == [route.endpoint]
    assert legacy_knowledge.app is knowledge.app
    assert legacy_progress.app is task_progress.app


def test_master_serves_business_assets_alongside_agent_dashboard():
    client = TestClient(server.app)
    page = client.get("/dashboard").text
    assert 'id="task-progress"' in page and 'id="biz-task-cards"' not in page
    assert "Agent 状态" in page and "训练数据" in page
    for path, standalone in [
        ("/dashboard/knowledge", legacy_knowledge.app),
        ("/dashboard/assets/task-progress.js", legacy_progress.app),
        ("/dashboard/assets/task-progress.css", legacy_progress.app),
    ]:
        response = client.get(path)
        assert response.status_code == 200
        assert response.content == TestClient(standalone).get(path).content


def test_dash_ws_origin_check_initial_push_and_progress_subscription(monkeypatch):
    import pytest
    from starlette.websockets import WebSocketDisconnect

    monkeypatch.setattr(server, "api_biz_tasks", _async_return([{"account_id": "acc-02"}]))
    monkeypatch.setattr(server, "monitor_queue", lambda: {"machines": [], "roles": [], "dispatch": {"devices": {}, "pending": []}})
    monkeypatch.setattr(
        server,
        "_read_progress_for_ws",
        lambda aid: {"account": aid, "selected": 1, "observed": {"scene": "长安城"}} if aid == "acc-02" else None,
    )

    client = TestClient(server.app)
    # 1. 非本机 Origin 握手必须被拒绝
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/dash/ws", headers={"origin": "https://evil.example"}):
            pass
    assert exc_info.value.code == 1008

    # 2. 本机 Origin 连接收到初始化快照，并支持按需订阅 SUBSCRIBE_PROGRESS
    with client.websocket_connect("/dash/ws", headers={"origin": "http://127.0.0.1:8765"}) as ws:
        init_msgs = [ws.receive_json(), ws.receive_json(), ws.receive_json()]
        assert [m["type"] for m in init_msgs] == ["AGENTS_SNAPSHOT", "BIZ_TASKS", "BIZ_QUEUE"]

        ws.send_json({"type": "SUBSCRIBE_PROGRESS", "account": "acc-02"})
        prog_msg = ws.receive_json()
        assert prog_msg["type"] == "BIZ_PROGRESS"
        assert prog_msg["account"] == "acc-02"
        assert prog_msg["progress"]["observed"]["scene"] == "长安城"

        # 退订后不再挂在订阅表
        ws.send_json({"type": "SUBSCRIBE_PROGRESS", "account": ""})
        ws.send_json({"type": "SUBSCRIBE_PROGRESS", "account": "acc-missing"})
        miss_msg = ws.receive_json()
        assert miss_msg == {"type": "BIZ_PROGRESS", "account": "acc-missing", "progress": None}


def _async_return(value):
    async def _fn(*args, **kwargs):
        return value
    return _fn


def test_dashboard_manager_drops_slow_client_without_stalling_healthy():
    import asyncio
    from master.dashboard_manager import DashboardManager

    class _FastWS:
        def __init__(self):
            self.sent = []
        async def accept(self):
            return None
        async def send_json(self, data):
            self.sent.append(data)

    class _SlowWS:
        async def accept(self):
            return None
        async def send_json(self, data):
            await asyncio.sleep(5.0)

    async def _run():
        mgr = DashboardManager(send_timeout=0.05)
        fast, slow = _FastWS(), _SlowWS()
        await mgr.connect(fast)
        await mgr.connect(slow)
        mgr.set_progress_subscription(fast, "acc-02")
        mgr.set_progress_subscription(slow, "acc-02")
        await mgr.broadcast({"type": "BIZ_QUEUE", "queue": {}})
        assert fast.sent == [{"type": "BIZ_QUEUE", "queue": {}}]
        assert mgr.subscribers_for("acc-02") == [fast]

    asyncio.run(_run())


def test_ws_queue_and_progress_comparators_ignore_timestamp_jitter():
    q1 = {"machines": [], "dispatch": {}, "roles": [
        {"account": "acc-02", "observed_at": 100.0, "position_check": {"map_id": 1001, "coords": [10, 20], "confirmed_at": 100.0}}
    ]}
    q2 = {"machines": [], "dispatch": {}, "roles": [
        {"account": "acc-02", "observed_at": 101.0, "position_check": {"map_id": 1001, "coords": [10, 20], "confirmed_at": 101.0}}
    ]}
    q3 = {"machines": [], "dispatch": {}, "roles": [
        {"account": "acc-02", "observed_at": 102.0, "position_check": {"map_id": 1001, "coords": [11, 20], "confirmed_at": 102.0}}
    ]}
    assert server._biz_queue_comparable(q1) == server._biz_queue_comparable(q2)
    assert server._biz_queue_comparable(q1) != server._biz_queue_comparable(q3)

    p1 = {"account": "acc-02", "selected": 1, "observed": {
        "observed_at": 100.0, "frame_seq": 1, "motion": {"state": "stopped", "stationary_ms": 500},
        "position_check": {"map_id": 1001, "coords": [10, 20], "confirmed_at": 100.0, "frame_seq": 1},
    }}
    p2 = {"account": "acc-02", "selected": 1, "observed": {
        "observed_at": 101.0, "frame_seq": 5, "motion": {"state": "stopped", "stationary_ms": 1500},
        "position_check": {"map_id": 1001, "coords": [10, 20], "confirmed_at": 101.0, "frame_seq": 5},
    }}
    assert server._biz_progress_comparable(p1) == server._biz_progress_comparable(p2)

    # stall_alert 5s bucketing: 5.2s vs 8.9s stays debounced; 10.1s crosses bucket and triggers push
    s1 = {**p1, "stall_alert": {"active": True, "severity": "warn", "stagnant_sec": 5.2, "stage": "商会"}}
    s2 = {**p2, "stall_alert": {"active": True, "severity": "warn", "stagnant_sec": 8.9, "stage": "商会"}}
    s3 = {**p2, "stall_alert": {"active": True, "severity": "critical", "stagnant_sec": 10.1, "stage": "商会"}}
    assert server._biz_progress_comparable(s1) == server._biz_progress_comparable(s2)
    assert server._biz_progress_comparable(s1) != server._biz_progress_comparable(s3)
