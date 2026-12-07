"""
Phase 2 集成测试: 主控服务器 + Agent 多机通信
1. 启动 Master 服务（后台）
2. 2个 Agent 客户端连接，接收任务分配
3. Agent 上报状态，Master 跟踪
4. Agent 触发审核请求，通过 REST API 解决
5. 验证审核结果回到 Agent

运行方式: python tests/test_phase2_master.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import asyncio
import json
import logging
import time

import httpx
import uvicorn

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("test_phase2")

MASTER_URL  = "http://127.0.0.1:8765"
MASTER_WS   = "ws://127.0.0.1:8765"


# ------------------------------------------------------------------
# 启动 Master（同一 event loop 的异步任务）

async def start_master_async():
    from master.server import app, scheduler
    try:
        scheduler.load_assignment("session_01")
    except Exception as e:
        logger.warning(f"Assignment load skipped: {e}")

    config = uvicorn.Config(app, host="127.0.0.1", port=8765,
                            log_level="warning", loop="none")
    server = uvicorn.Server(config)
    await server.serve()


# ------------------------------------------------------------------
# 模拟 Agent 客户端

async def simulate_agent(agent_id: str, delay_start: float = 0):
    import os
    import websockets

    # 绕过代理，直连 localhost
    os.environ.pop("HTTP_PROXY", None)
    os.environ.pop("HTTPS_PROXY", None)
    os.environ.pop("http_proxy", None)
    os.environ.pop("https_proxy", None)

    await asyncio.sleep(delay_start)
    url = f"{MASTER_WS}/ws/{agent_id}"
    logger.info(f"[{agent_id}] Connecting to {url}")

    try:
        async with websockets.connect(url) as ws:
            logger.info(f"[{agent_id}] Connected")

            # 1. 上报 RUNNING 状态
            await ws.send(json.dumps({
                "type": "STATUS",
                "agent_id": agent_id,
                "state": "RUNNING",
                "task_id": "demo_task",
                "step_id": "s01",
            }))
            await asyncio.sleep(0.5)

            # 2. 触发审核请求
            import uuid
            request_id = str(uuid.uuid4())
            await ws.send(json.dumps({
                "type": "REVIEW_REQUEST",
                "request_id": request_id,
                "agent_id": agent_id,
                "task_id": "demo_task",
                "step_id": "s03",
                "trigger": "PRE_CONFIRM",
                "ai_suggestion": {
                    "action": "click",
                    "target": [320, 240],
                    "confidence": 0.73,
                    "reasoning": "检测到确认对话框",
                },
            }))
            logger.info(f"[{agent_id}] Review request sent: {request_id}")

            # 3. 等待审核结果（消息循环，直到收到 REVIEW_RESULT 或超时）
            deadline = asyncio.get_event_loop().time() + 15
            while asyncio.get_event_loop().time() < deadline:
                remaining = deadline - asyncio.get_event_loop().time()
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
                    data = json.loads(raw)
                    if data.get("type") == "REVIEW_RESULT":
                        logger.info(
                            f"[{agent_id}] Review result: "
                            f"decision={data.get('decision')} "
                            f"step={data.get('step_id')}"
                        )
                        return True, request_id
                    # 其他消息（如 TASK_ASSIGN）忽略继续等
                    logger.debug(f"[{agent_id}] Ignoring msg type={data.get('type')}")
                except asyncio.TimeoutError:
                    logger.warning(f"[{agent_id}] Timeout waiting for review result")
                    break

    except Exception as e:
        logger.error(f"[{agent_id}] Error: {e}")

    return False, None


# ------------------------------------------------------------------
# 通过 REST API 解决审核

async def resolve_pending_reviews(
    client: httpx.AsyncClient, expected: int = 2, reviewer: str = "test"
):
    """等待 expected 条审核请求全部到达后再批量解决"""
    resolved = []
    deadline = asyncio.get_event_loop().time() + 15
    seen = set()

    while asyncio.get_event_loop().time() < deadline:
        resp = await client.get(f"{MASTER_URL}/api/review/pending")
        items = resp.json()

        for item in items:
            rid = item["request_id"]
            if rid in seen:
                continue
            seen.add(rid)
            resp2 = await client.post(
                f"{MASTER_URL}/api/review/{rid}",
                json={"decision": "APPROVE", "reviewer_id": reviewer},
            )
            if resp2.status_code == 200:
                logger.info(f"Resolved review: {rid} → APPROVE")
                resolved.append(rid)
            else:
                logger.error(f"Failed to resolve: {rid} {resp2.text}")

        if len(resolved) >= expected:
            break
        await asyncio.sleep(0.3)

    if not resolved:
        logger.error("No pending reviews found!")
    return resolved


# ------------------------------------------------------------------
# 主测试流程

async def run_tests():
    # 等 Master 启动
    logger.info("Waiting for master to start...")
    import socket
    for _ in range(30):
        try:
            s = socket.create_connection(("127.0.0.1", 8765), timeout=1)
            s.close()
            break
        except OSError:
            pass
        await asyncio.sleep(0.5)
    else:
        raise RuntimeError("Master port 8765 did not open in time")
    await asyncio.sleep(0.5)  # 等 uvicorn 完全就绪

    logger.info("Master is up!")

    async with httpx.AsyncClient(trust_env=False) as client:
        # 1. 检查初始状态
        r = await client.get(f"{MASTER_URL}/api/status")
        status = r.json()
        logger.info(f"Initial status: {status}")

        # 2. 启动 2 个模拟 Agent（并行）
        agent_task1 = asyncio.create_task(simulate_agent("agent-01", delay_start=0))
        agent_task2 = asyncio.create_task(simulate_agent("agent-02", delay_start=0.3))

        # 3. 解决审核请求（等待2个Agent各发1条）
        resolved = await resolve_pending_reviews(client, expected=2)

        # 4. 等 Agent 接到审核结果
        results = await asyncio.gather(agent_task1, agent_task2, return_exceptions=True)

        # 5. 验证结果
        print("\n" + "=" * 50)
        print("Phase 2 测试结果")
        print("=" * 50)

        all_pass = True
        for i, (success, request_id) in enumerate(results):
            agent_id = f"agent-0{i+1}"
            status_str = "[PASS]" if success else "[FAIL]"
            print(f"  {status_str} {agent_id}: review_callback 正常工作")
            if not success:
                all_pass = False

        print(f"\n  解决的审核请求数: {len(resolved)}")

        # 6. 最终状态
        r = await client.get(f"{MASTER_URL}/api/agents")
        agents = r.json()
        print(f"\n  在线 Agent 数: {len(agents)}")
        for a in agents:
            print(f"    {a['agent_id']}: state={a['state']} task={a['task_id']}")

        if all_pass:
            print("\nPhase 2 通过，可进入 Phase 3 (Dashboard)。")
        else:
            print("\n部分测试失败，检查日志。")


# ------------------------------------------------------------------

async def main():
    try:
        import websockets
        import httpx
    except ImportError:
        print("请先安装: pip install websockets httpx")
        sys.exit(1)

    # Master 和测试在同一 event loop 并行运行
    master_task = asyncio.create_task(start_master_async())
    try:
        await run_tests()
    finally:
        master_task.cancel()


if __name__ == "__main__":
    asyncio.run(main())
