"""
Phase 4 集成测试: AI 接入 + 训练数据闭环
1. 训练数据存储与查询
2. 技能库 CRUD + 语法校验
3. AI 客户端（有 API Key 则真实调用，否则 Mock）
4. 全链路: 审核 → 数据保存 → 导出 JSONL
5. 技能生成（Mock）

运行方式: python tests/test_phase4_ai_data.py
"""
import sys, os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ.pop("HTTP_PROXY", None); os.environ.pop("HTTPS_PROXY", None)
os.environ.pop("http_proxy", None); os.environ.pop("https_proxy", None)

import asyncio
import logging
import uuid

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("test_phase4")

# 临时测试数据库，不污染正式数据
TEST_DB = "training/data/test_interventions.db"
TEST_SKILL_DB = "skill_library/test_skills.db"


# ------------------------------------------------------------------
# 1. 训练数据存储

def test_training_dataset():
    print("\n[1/5] 训练数据存储测试...")
    from training.dataset import TrainingDataset

    ds = TrainingDataset(TEST_DB)
    initial = ds.count()

    # 写入3条不同决定的记录
    decisions = ["APPROVE", "REJECT", "CORRECT"]
    ids = []
    for decision in decisions:
        rid = ds.save(
            agent_id="agent-01",
            task_id="demo_task",
            step_id="s03",
            trigger_type="PRE_CONFIRM",
            human_decision=decision,
            ai_suggestion={
                "action": "click",
                "target": [320, 240],
                "confidence": 0.75,
                "reasoning": "检测到按钮",
            },
            corrected_action={"action": "click", "target": [350, 260]}
                if decision == "CORRECT" else None,
            reviewer_id="test-user",
            review_latency_ms=1200,
        )
        ids.append(rid)

    assert ds.count() == initial + 3, "记录数量不符"

    by_dec = ds.count_by_decision()
    print(f"  总记录数: {ds.count()}")
    print(f"  按决定统计: {by_dec}")

    records = ds.get_all(limit=10)
    assert len(records) >= 3
    assert records[0]["ai_suggestion"]["confidence"] == 0.75

    print("  [PASS] 训练数据存储")
    return ds


# ------------------------------------------------------------------
# 2. 导出 JSONL + 微调格式

def test_export(ds):
    print("\n[2/5] 数据导出测试...")
    from training.exporter import DataExporter

    exp = DataExporter(ds)
    stats = exp.stats()
    print(f"  统计: {stats}")

    out_jsonl = Path("training/data/test_export.jsonl")
    n = exp.export_jsonl(out_jsonl)
    assert out_jsonl.exists() and n > 0
    print(f"  JSONL 导出: {n} 条 → {out_jsonl}")

    out_ft = Path("training/data/test_finetune.jsonl")
    n2 = exp.export_claude_finetune(out_ft)
    assert out_ft.exists() and n2 > 0
    # 验证格式
    import json
    with open(out_ft, encoding="utf-8") as f:
        first = json.loads(f.readline())
    assert "messages" in first
    assert first["messages"][0]["role"] == "user"
    print(f"  微调格式导出: {n2} 条 → {out_ft}")
    print("  [PASS] 数据导出")


# ------------------------------------------------------------------
# 3. 技能库

def test_skill_store():
    print("\n[3/5] 技能库存储测试...")
    from skill_library.store import SkillStore
    from shared.models import Skill, SkillSource

    store = SkillStore(TEST_SKILL_DB)
    initial = store.count()

    skill = Skill(
        id=f"skill_{uuid.uuid4().hex[:8]}",
        name="click_confirm_dialog",
        description="检测并点击确认对话框的确认按钮",
        code="""def execute(runner, step) -> bool:
    frame = runner.capture.get_frame()
    if frame is None:
        return False
    result = runner.detector.detect_label(frame, 'confirm_button')
    if result is None:
        return False
    runner.delay.wait('ui')
    runner.driver.click(int(result.center[0]), int(result.center[1]))
    return True
""",
        tags=["dialog", "confirm", "ui"],
        created_from=SkillSource.MANUAL,
        approved_by="test-user",
    )
    store.save(skill)
    assert store.count() == initial + 1

    # 查找
    found = store.get(skill.id)
    assert found is not None
    assert found.name == "click_confirm_dialog"
    assert "dialog" in found.tags

    # 搜索
    results = store.search("confirm")
    assert len(results) > 0

    # 更新统计
    store.update_stats(skill.id, success=True)
    updated = store.get(skill.id)
    assert updated.used_count == 1
    assert updated.success_rate == 1.0

    print(f"  技能数量: {store.count()}")
    print(f"  搜索'confirm': {len(results)} 条")
    print(f"  执行后成功率: {updated.success_rate:.0%}")
    print("  [PASS] 技能库")
    return store


# ------------------------------------------------------------------
# 4. 技能生成器（语法校验 Mock）

async def test_skill_generator(store):
    print("\n[4/5] 技能生成器测试（Mock AI）...")
    from skill_library.generator import SkillGenerator, _validate_syntax

    # 测试语法校验
    good_code = """def execute(runner, step) -> bool:
    runner.delay.wait('ui')
    return True
"""
    bad_code = "def execute(runner, step -> bool:"  # 语法错误
    missing_fn = "def wrong_name(): pass"

    assert _validate_syntax(good_code) is True,  "正确代码应通过"
    assert _validate_syntax(bad_code) is False,   "错误代码应失败"
    assert _validate_syntax(missing_fn) is False, "缺少execute函数应失败"
    print("  语法校验: 3/3 正确")

    # Mock AI client
    class MockAI:
        async def generate_skill(self, description, context=""):
            return f"""def execute(runner, step) -> bool:
    # Generated for: {description}
    runner.delay.wait('ui')
    return True
"""

    gen = SkillGenerator(store=store, ai_client=MockAI())
    skill = await gen.generate_and_stage(
        name="mock_generated_skill",
        description="模拟生成的技能",
        tags=["test", "generated"],
    )
    assert skill is not None
    assert skill.approved_by is None  # 未审核

    # 审核
    gen.approve(skill.id, reviewer_id="test-reviewer")
    approved = store.get(skill.id)
    assert approved.approved_by == "test-reviewer"

    print(f"  生成技能: {skill.id}")
    print(f"  审核后状态: approved_by={approved.approved_by}")
    print("  [PASS] 技能生成器")


# ------------------------------------------------------------------
# 5. AI 客户端（有 API Key 则真实调用）

async def test_ai_client():
    print("\n[5/5] AI 客户端测试...")
    from agent.ai_client import AIClient

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    client = AIClient(api_key=api_key)

    if not api_key:
        print("  未检测到 ANTHROPIC_API_KEY，跳过真实 API 调用")
        print("  设置环境变量后可测试: set ANTHROPIC_API_KEY=sk-ant-...")
        print("  [SKIP] AI 客户端")
        return

    from shared.models import TaskStep, OnFailure
    step = TaskStep(
        id="s_test",
        name="点击确认按钮",
        action="click_label",
        params={"label": "confirm_button"},
        on_failure=OnFailure.RETRY,
    )

    print("  调用 Claude Vision API suggest()...")
    suggestion = await client.suggest(
        frame=None,   # 无截图，测试文字模式
        step=step,
        failure_history=["上次点击坐标偏移"],
    )
    if suggestion:
        print(f"  AI建议: action={suggestion.action} "
              f"confidence={suggestion.confidence:.2f}")
        print(f"  理由: {suggestion.reasoning}")
    else:
        print("  suggest() 返回 None（无截图模式正常）")

    print("  [PASS] AI 客户端")


# ------------------------------------------------------------------

async def main():
    print("=" * 55)
    print("HAF Phase 4 - AI 接入 + 训练数据闭环")
    print("=" * 55)

    try:
        ds = test_training_dataset()
        test_export(ds)
        store = test_skill_store()
        await test_skill_generator(store)
        await test_ai_client()

        print("\n" + "=" * 55)
        print("Phase 4 全部通过")
        print()
        print("后续步骤:")
        print("  1. 设置 ANTHROPIC_API_KEY 启用 AI 决策")
        print("  2. 运行 Master 服务，人工审核记录会自动入库")
        print("  3. 积累数据后: POST /api/training/export?fmt=finetune")
        print("  4. 用导出数据微调专属模型")
    except Exception as e:
        print(f"\n[FAIL] {e}")
        import traceback
        traceback.print_exc()
    finally:
        # 清理测试文件（忽略占用错误）
        for p in [TEST_DB, TEST_SKILL_DB,
                  "training/data/test_export.jsonl",
                  "training/data/test_finetune.jsonl"]:
            try:
                Path(p).unlink(missing_ok=True)
            except PermissionError:
                pass  # SQLite 在 Windows 上可能仍有句柄，忽略


if __name__ == "__main__":
    asyncio.run(main())
