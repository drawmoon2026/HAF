"""
Phase 3 集成测试: Dashboard WebSocket 推送验证
1. 启动 Master
2. Dashboard 客户端连接 /ws/dashboard
3. Agent 连接并触发审核
4. 验证 Dashboard 收到 AGENTS_SNAPSHOT 和 REVIEW_NEW
5. Dashboard 发送 REVIEW_DECISION
6. 验证 Dashboard 收到 REVIEW_RESOLVED

运行方式: python tests/test_phase3_dashboard.py
"""
import sys, os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ.pop("HTTP_PROXY", None); os.environ.pop("HTTPS_PROXY", None)
os.environ.pop("http_proxy", None); os.environ.pop("https_proxy", None)

import asyncio, json, logging, socket, uuid
import uvicorn, websockets

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("test_phase3")

MASTER_WS = "ws://127.0.0.1:8765"


async def start_master_async():
    from master.server import app, scheduler
    try:
        scheduler.load_assignment("session_01")
    except Exception as e:
        logger.warning(f"Assignment skipped: {e}")
    config = uvicorn.Config(app, host="127.0.0.1", port=8765,
                            log_level="warning", loop="none")
    server = uvicorn.Server(config)
    await server.serve()


async def wait_for_port(port=8765, timeout=10):
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=1)
            s.close(); return True
        except OSError:
            await asyncio.sleep(0.3)
    return False


# ------------------------------------------------------------------

async def run_tests():
    logger.info("Waiting for master...")
    assert await wait_for_port(), "Master not up"
    await asyncio.sleep(0.3)
    logger.info("Master ready")

    results = {}

    # 1. Dashboard 连接
    async with websockets.connect(f"{MASTER_WS}/dash/ws") as dash_ws:
        logger.info("Dashboard connected")

        # 2. Agent 连接并触发审核（并行）
        async def agent_task():
            async with websockets.connect(f"{MASTER_WS}/ws/agent-01") as agent_ws:
                await asyncio.sleep(0.3)
                rid = str(uuid.uuid4())
                await agent_ws.send(json.dumps({
                    "type": "REVIEW_REQUEST",
                    "request_id": rid,
                    "agent_id": "agent-01",
                    "task_id": "demo_task",
                    "step_id": "s03",
                    "trigger": "PRE_CONFIRM",
                    "ai_suggestion": {
                        "action": "click",
                        "target": [512, 300],
                        "confidence": 0.81,
                        "reasoning": "检测到对话框确认按钮",
                    },
                    "failure_history": [],
                }))
                # 等待 REVIEW_RESULT
                while True:
                    raw = await asyncio.wait_for(agent_ws.recv(), timeout=10)
                    data = json.loads(raw)
                    if data.get("type") == "REVIEW_RESULT":
                        results["agent_got_result"] = data.get("decision")
                        return rid
                    # 忽略 TASK_ASSIGN 等其他消息

        agent_coro = asyncio.create_task(agent_task())

        # 3. Dashboard 收消息循环
        received_snapshot = False
        received_review_new = False
        review_item = None

        deadline = asyncio.get_event_loop().time() + 10
        while asyncio.get_event_loop().time() < deadline:
            try:
                raw = await asyncio.wait_for(dash_ws.recv(), timeout=2)
                data = json.loads(raw)
                t = data.get("type")

                if t == "AGENTS_SNAPSHOT":
                    received_snapshot = True
                    results["snapshot_agents"] = len(data.get("agents", []))
                    logger.info(f"Dashboard got AGENTS_SNAPSHOT: {results['snapshot_agents']} agents")

                elif t == "REVIEW_NEW":
                    received_review_new = True
                    review_item = data.get("item")
                    logger.info(f"Dashboard got REVIEW_NEW: step={review_item.get('step_id')}")
                    # 4. Dashboard 发送审核决定
                    await dash_ws.send(json.dumps({
                        "type": "REVIEW_DECISION",
                        "request_id": review_item["request_id"],
                        "decision": "APPROVE",
                        "reviewer_id": "test-reviewer",
                    }))
                    logger.info("Dashboard sent APPROVE decision")

                elif t == "REVIEW_RESOLVED":
                    results["review_resolved"] = data.get("decision")
                    logger.info(f"Dashboard got REVIEW_RESOLVED: {results['review_resolved']}")
                    break

            except asyncio.TimeoutError:
                continue

        await agent_coro

        # 5. 结果汇报
        print("\n" + "=" * 55)
        print("Phase 3 Dashboard 测试结果")
        print("=" * 55)

        checks = [
            ("Dashboard 收到 AGENTS_SNAPSHOT",  received_snapshot),
            ("Dashboard 收到 REVIEW_NEW",        received_review_new),
            ("Dashboard 发送 APPROVE 后收到 REVIEW_RESOLVED",
             results.get("review_resolved") == "APPROVE"),
            ("Agent 收到 REVIEW_RESULT=APPROVE",
             results.get("agent_got_result") == "APPROVE"),
        ]

        all_pass = True
        for label, ok in checks:
            status = "[PASS]" if ok else "[FAIL]"
            print(f"  {status} {label}")
            if not ok:
                all_pass = False

        if received_snapshot:
            print(f"\n  在线 Agent 数: {results.get('snapshot_agents', 0)}")
        if review_item and review_item.get("ai_suggestion"):
            ai = review_item["ai_suggestion"]
            print(f"  AI 建议: {ai['action']} 置信度={ai['confidence']}")

        if all_pass:
            print("\nPhase 3 通过。打开 dashboard/index.html 查看可视化界面。")
        else:
            print("\n部分测试失败，检查日志。")


async def main():
    master_task = asyncio.create_task(start_master_async())
    try:
        await run_tests()
    finally:
        master_task.cancel()


if __name__ == "__main__":
    asyncio.run(main())
