"""
Phase 5 测试: 告警管理器 + 故障恢复 + 疲劳模型 + 误操作模型
运行: python -m pytest tests/test_phase5_recovery.py -v
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))


# ===========================================================================
# AlertManager 测试
# ===========================================================================

class TestAlertManager:

    def test_level_order_filter(self):
        """低于 min_level 的告警不入队"""
        from master.alert_manager import AlertConfig, AlertLevel, AlertManager

        cfg = AlertConfig(min_level=AlertLevel.CRITICAL)
        mgr = AlertManager(cfg)

        async def run():
            await mgr.alert(AlertLevel.INFO, "low", "body")
            await mgr.alert(AlertLevel.WARN, "medium", "body")
            await mgr.alert(AlertLevel.CRITICAL, "high", "body")
            return mgr._queue.qsize()

        size = asyncio.run(run())
        assert size == 1, f"只有 CRITICAL 应入队，实际入队 {size} 条"
        print("  ✓ 级别过滤正确")

    def test_rate_limiting(self):
        """相同 key 在 rate_limit_seconds 内只发一次"""
        from master.alert_manager import AlertConfig, AlertLevel, AlertManager

        cfg = AlertConfig(rate_limit_seconds=999)
        mgr = AlertManager(cfg)

        async def run():
            await mgr.alert(AlertLevel.WARN, "重复告警", "body", key="test-key")
            await mgr.alert(AlertLevel.WARN, "重复告警", "body", key="test-key")
            await mgr.alert(AlertLevel.WARN, "重复告警", "body", key="test-key")
            return mgr._queue.qsize()

        size = asyncio.run(run())
        assert size == 1, f"频率限制应只入队 1 条，实际 {size} 条"
        print("  ✓ 频率限制正确")

    def test_different_keys_not_limited(self):
        """不同 key 互不限制"""
        from master.alert_manager import AlertConfig, AlertLevel, AlertManager

        cfg = AlertConfig(rate_limit_seconds=999)
        mgr = AlertManager(cfg)

        async def run():
            await mgr.alert(AlertLevel.WARN, "t", "b", key="key-1")
            await mgr.alert(AlertLevel.WARN, "t", "b", key="key-2")
            await mgr.alert(AlertLevel.WARN, "t", "b", key="key-3")
            return mgr._queue.qsize()

        size = asyncio.run(run())
        assert size == 3
        print("  ✓ 不同 key 不互相限制")

    def test_no_channels_logs_warning(self, capfd):
        """无渠道配置时，dispatch 记录警告而不崩溃"""
        from master.alert_manager import AlertConfig, AlertLevel, AlertManager

        mgr = AlertManager(AlertConfig())  # 所有渠道为 None

        async def run():
            await mgr._dispatch(AlertLevel.WARN, "无渠道", "body")

        asyncio.run(run())
        print("  ✓ 无渠道配置不崩溃")

    def test_load_from_env(self, monkeypatch):
        """从环境变量加载配置"""
        from master.alert_manager import _load_config_from_env

        monkeypatch.setenv("ALERT_MIN_LEVEL", "INFO")
        monkeypatch.setenv("ALERT_RATE_LIMIT", "30")
        monkeypatch.setenv("ALERT_WEBHOOK", "http://example.com/webhook")
        monkeypatch.setenv("ALERT_SMTP_TO", "a@b.com, c@d.com")

        cfg = _load_config_from_env()
        assert cfg.min_level.value == "INFO"
        assert cfg.rate_limit_seconds == 30
        assert cfg.generic_webhook == "http://example.com/webhook"
        assert len(cfg.smtp_to) == 2
        print("  ✓ 环境变量配置加载正确")


# ===========================================================================
# RecoveryManager 测试
# ===========================================================================

class TestRecoveryManager:

    def _make_recovery(self, crash_timeout=60, stuck=300, review_timeout=120,
                       max_fail=5, check_interval=15):
        from master.alert_manager import AlertManager, AlertConfig
        from master.recovery_manager import RecoveryConfig, RecoveryManager

        agent_mgr = MagicMock()
        agent_mgr.get = MagicMock(return_value=MagicMock())  # agent is online
        agent_mgr.control = AsyncMock()

        alert = AlertManager(AlertConfig(rate_limit_seconds=0))
        alert._dispatch = AsyncMock()

        cfg = RecoveryConfig(
            crash_timeout_seconds=crash_timeout,
            stuck_running_seconds=stuck,
            review_timeout_seconds=review_timeout,
            max_consecutive_failures=max_fail,
            check_interval_seconds=check_interval,
        )
        rec = RecoveryManager(agent_mgr, alert, cfg)
        return rec, agent_mgr, alert

    def test_crash_detection(self):
        """断线超时应向告警队列推入 CRITICAL 条目"""
        rec, agent_mgr, alert = self._make_recovery(crash_timeout=1)

        async def run():
            rec.notify_disconnect("agent-01")
            # 伪造断线时间 2 秒前
            rec._health["agent-01"].disconnected_at = time.time() - 2
            await rec._check_all()

        asyncio.run(run())
        # alert() 将条目放入队列，worker 未启动时通过 qsize 验证
        assert alert._queue.qsize() == 1, "崩溃告警应入队 1 条"
        level, title, _ = alert._queue.get_nowait()
        assert level.value == "CRITICAL"
        assert "agent-01" in title
        print("  ✓ 崩溃检测正确触发 CRITICAL 告警")

    def test_stuck_detection_sends_restart(self):
        """RUNNING 卡死应发送 RESTART 控制指令"""
        from shared.models import AgentState

        rec, agent_mgr, alert = self._make_recovery(stuck=1)

        async def run():
            from shared.models import AgentStatus
            status = AgentStatus(agent_id="agent-02", state=AgentState.RUNNING)
            await rec.notify_state_change_async(status)
            # 伪造状态时间 2 秒前
            rec._health["agent-02"].state_since = time.time() - 2
            await rec._check_all()

        asyncio.run(run())
        agent_mgr.control.assert_awaited_once()
        cmd = agent_mgr.control.call_args[0][1]
        assert cmd == "RESTART"
        print("  ✓ 卡死检测正确发送 RESTART")

    def test_consecutive_failures_pause(self):
        """连续失败达上限应 PAUSE"""
        rec, agent_mgr, alert = self._make_recovery(max_fail=3)

        async def run():
            for _ in range(3):
                rec.notify_step_failure("agent-03")
            await rec._check_all()

        asyncio.run(run())
        agent_mgr.control.assert_awaited_once()
        cmd = agent_mgr.control.call_args[0][1]
        assert cmd == "PAUSE"
        # 失败计数应重置
        assert rec._health["agent-03"].consecutive_failures == 0
        print("  ✓ 连续失败检测正确 PAUSE + 计数重置")

    def test_reconnect_resets_state(self):
        """重连后失败计数清零、断线时间清除"""
        rec, _, _ = self._make_recovery()
        rec.notify_disconnect("agent-04")
        rec.notify_step_failure("agent-04")
        rec.notify_step_failure("agent-04")
        assert rec._health["agent-04"].disconnected_at is not None
        assert rec._health["agent-04"].consecutive_failures == 2

        rec.notify_reconnect("agent-04")
        assert rec._health["agent-04"].disconnected_at is None
        assert rec._health["agent-04"].consecutive_failures == 0
        print("  ✓ 重连状态正确重置")

    def test_health_summary(self):
        """health_summary 返回所有 Agent 摘要"""
        rec, _, _ = self._make_recovery()
        rec.notify_disconnect("agent-05")
        rec.notify_step_failure("agent-05")
        summary = rec.health_summary()
        assert len(summary) == 1
        assert summary[0]["agent_id"] == "agent-05"
        assert summary[0]["disconnected"] is True
        assert summary[0]["consecutive_failures"] == 1
        print("  ✓ health_summary 正确")


# ===========================================================================
# FatigueModel 测试
# ===========================================================================

class TestFatigueModel:

    def test_initial_fatigue_low(self):
        """刚启动时疲劳应接近 0（sigmoid 起始端）"""
        from agent.logic.fatigue import FatigueModel
        f = FatigueModel()
        level = f.fatigue_level()
        assert level < 0.3, f"初始疲劳应 < 0.3，实际 {level:.3f}"
        print(f"  ✓ 初始疲劳 = {level:.3f}")

    def test_fatigue_increases_over_time(self):
        """会话时间越长，疲劳越高"""
        from agent.logic.fatigue import FatigueConfig, FatigueModel
        cfg = FatigueConfig(peak_minutes=10)
        f = FatigueModel(cfg, session_start=time.time() - 600)  # 已过 10 分钟
        level = f.fatigue_level()
        assert level > 0.5, f"10分钟后疲劳应 > 0.5，实际 {level:.3f}"
        print(f"  ✓ 10分钟后疲劳 = {level:.3f}")

    def test_apply_delay_increases_with_fatigue(self):
        """高疲劳时 apply_delay 应显著大于基础值"""
        from agent.logic.fatigue import FatigueConfig, FatigueModel
        cfg = FatigueConfig(peak_minutes=1, max_delay_multiplier=3.0)
        f_fresh = FatigueModel(cfg, session_start=time.time())
        f_tired = FatigueModel(cfg, session_start=time.time() - 3600)  # 1小时

        # 多次采样取均值，排除随机波动
        base = 500.0
        fresh_delays = [f_fresh.apply_delay(base) for _ in range(50)]
        tired_delays = [f_tired.apply_delay(base) for _ in range(50)]
        assert sum(tired_delays) / 50 > sum(fresh_delays) / 50
        print(f"  ✓ 疲劳延迟放大: fresh_avg={sum(fresh_delays)/50:.0f}ms"
              f" tired_avg={sum(tired_delays)/50:.0f}ms")

    def test_break_logic(self):
        """should_take_break / start_break / end_break 逻辑"""
        from agent.logic.fatigue import FatigueConfig, FatigueModel
        cfg = FatigueConfig(break_interval_minutes=0.001)  # 极短间隔，立即触发
        f = FatigueModel(cfg, session_start=time.time() - 1)
        assert f.should_take_break()
        f.start_break()
        assert not f.should_take_break()  # 休息中不再触发
        f.end_break()
        # 刚结束休息，计时重置
        assert not f.should_take_break()
        print("  ✓ 休息逻辑正确")

    def test_extra_error_rate_range(self):
        """extra_error_rate 应在 [0, max_extra_error_rate] 范围内"""
        from agent.logic.fatigue import FatigueConfig, FatigueModel
        cfg = FatigueConfig(max_extra_error_rate=0.05)
        f = FatigueModel(cfg)
        rate = f.extra_error_rate()
        assert 0.0 <= rate <= 0.05
        print(f"  ✓ extra_error_rate = {rate:.4f}")

    def test_from_profile(self):
        """from_profile 正确读取 schedule 参数"""
        from agent.logic.fatigue import FatigueModel

        class FakeSchedule:
            break_interval_minutes = 60
            break_duration_minutes = 15

        f = FatigueModel.from_profile(FakeSchedule())
        assert f._cfg.break_interval_minutes == 60.0
        assert f._cfg.break_duration_seconds == 900.0
        print("  ✓ from_profile 正确")


# ===========================================================================
# ErrorModel 测试
# ===========================================================================

class TestErrorModel:

    def test_should_inject_probability(self):
        """error_rate=1.0 时每次都触发"""
        from agent.logic.error_model import ErrorModel
        em = ErrorModel(error_rate=1.0)
        assert all(em.should_inject() for _ in range(20))
        print("  ✓ error_rate=1.0 必触发")

    def test_zero_error_rate(self):
        """error_rate=0 时永不触发"""
        from agent.logic.error_model import ErrorModel
        em = ErrorModel(error_rate=0.0)
        assert not any(em.should_inject() for _ in range(100))
        print("  ✓ error_rate=0.0 不触发")

    def test_effective_rate_capped(self):
        """effective_rate 不超过 1.0"""
        from agent.logic.error_model import ErrorModel
        em = ErrorModel(error_rate=0.8, extra_error_rate=0.8)
        assert em.effective_rate == 1.0
        print("  ✓ effective_rate 上限 1.0")

    def test_generate_error_click_context(self):
        """click context 不产生 KEY_TYPO"""
        from agent.logic.error_model import ErrorModel, ErrorType
        em = ErrorModel(error_rate=1.0)
        types = {em.generate_error("click").error_type for _ in range(100)}
        assert ErrorType.KEY_TYPO not in types
        print("  ✓ click context 不产生 KEY_TYPO")

    def test_generate_error_key_context(self):
        """key context 不产生 MOUSE_DRIFT / DOUBLE_CLICK"""
        from agent.logic.error_model import ErrorModel, ErrorType
        em = ErrorModel(error_rate=1.0)
        types = {em.generate_error("key").error_type for _ in range(100)}
        assert ErrorType.MOUSE_DRIFT not in types
        assert ErrorType.DOUBLE_CLICK not in types
        print("  ✓ key context 不产生鼠标错误")

    def test_mouse_drift_small(self):
        """apply_mouse_drift 偏移量应在合理范围内（< 50px）"""
        from agent.logic.error_model import ErrorModel
        em = ErrorModel(error_rate=0.1)
        for _ in range(50):
            nx, ny = em.apply_mouse_drift(500.0, 300.0)
            assert abs(nx - 500) < 50 and abs(ny - 300) < 50
        print("  ✓ apply_mouse_drift 偏移量合理")

    def test_all_error_types_generated(self):
        """所有 ErrorType 均可生成"""
        from agent.logic.error_model import ErrorModel, ErrorType
        em = ErrorModel(error_rate=1.0)
        generated = set()
        for _ in range(500):
            e = em.generate_error("any")
            generated.add(e.error_type)
        for et in ErrorType:
            assert et in generated, f"ErrorType.{et} 未被生成"
        print(f"  ✓ 所有错误类型均可生成: {[e.value for e in generated]}")

    def test_update_extra_rate(self):
        """update_extra_rate 正确更新 extra_error_rate"""
        from agent.logic.error_model import ErrorModel
        em = ErrorModel(error_rate=0.02)
        em.update_extra_rate(0.03)
        assert abs(em.effective_rate - 0.05) < 1e-9
        print("  ✓ update_extra_rate 正确")


# ===========================================================================
# 集成：FatigueModel + DelayManager
# ===========================================================================

class TestFatigueDelayIntegration:

    def test_delay_with_fatigue(self):
        """挂载 FatigueModel 后 DelayManager 延迟应增大"""
        from agent.logic.delay import DelayManager
        from agent.logic.fatigue import FatigueConfig, FatigueModel

        cfg = FatigueConfig(peak_minutes=1, max_delay_multiplier=3.0)
        fatigued = FatigueModel(cfg, session_start=time.time() - 3600)

        d_normal = DelayManager(poisson_lambda_scale=1.0)
        d_tired  = DelayManager(poisson_lambda_scale=1.0, fatigue_model=fatigued)

        normal_samples = [d_normal.sample_ms("ui") for _ in range(100)]
        tired_samples  = [d_tired.sample_ms("ui")  for _ in range(100)]

        avg_normal = sum(normal_samples) / len(normal_samples)
        avg_tired  = sum(tired_samples)  / len(tired_samples)

        assert avg_tired > avg_normal, "疲劳后延迟均值应大于正常"
        print(f"  ✓ 延迟均值: 正常={avg_normal:.0f}ms 疲劳={avg_tired:.0f}ms")

    def test_set_fatigue_runtime(self):
        """运行时通过 set_fatigue 挂载 FatigueModel"""
        from agent.logic.delay import DelayManager
        from agent.logic.fatigue import FatigueModel

        d = DelayManager()
        assert d._fatigue is None
        d.set_fatigue(FatigueModel())
        assert d._fatigue is not None
        print("  ✓ set_fatigue 运行时挂载正常")


# ===========================================================================
# 主入口
# ===========================================================================

if __name__ == "__main__":
    import traceback

    suites = [
        TestAlertManager,
        TestRecoveryManager,
        TestFatigueModel,
        TestErrorModel,
        TestFatigueDelayIntegration,
    ]

    total = passed = failed = 0
    for cls in suites:
        print(f"\n{'='*60}")
        print(f"  {cls.__name__}")
        print(f"{'='*60}")
        instance = cls()
        for name in [m for m in dir(cls) if m.startswith("test_")]:
            total += 1
            try:
                method = getattr(instance, name)
                # 简单 monkeypatch 支持
                import inspect
                sig = inspect.signature(method)
                if len(sig.parameters) > 0:
                    # 跳过需要 pytest fixture 的测试（在直接运行时）
                    print(f"  [SKIP] {name} (需要 pytest fixture)")
                    total -= 1
                    continue
                method()
                passed += 1
            except Exception as e:
                failed += 1
                print(f"  [FAIL] {name}: {e}")
                traceback.print_exc()

    print(f"\n{'='*60}")
    print(f"结果: {passed}/{total} 通过, {failed} 失败")
    print(f"{'='*60}")
    sys.exit(0 if failed == 0 else 1)
