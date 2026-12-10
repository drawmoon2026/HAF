---
name: biz-interaction
description: >-
  Runbook for modifying HAF perception monitors (biz_center/perception/), decision & interaction
  capabilities (biz_center/capabilities/), and gameplay campaigns (biz_center/campaigns/). Use
  whenever updating telemetry monitors, NPC interaction (talk/give/attack), navigation/CELL routing,
  or Shimen performance/reliability.
---

# 核心监控与决策交互研发 SOP（`biz-interaction`）

改动 `biz_center/perception/`、`biz_center/capabilities/`、`biz_center/campaigns/` 前必须按本剧本执行。

## 1. 必读唯一真相源

1. 监控基石专项（零 SQLite 六域熟数据与点阵字模引擎）：[perception/DESIGN.md](../../../biz_center/perception/DESIGN.md)
2. 架构边界与能力层交互里程碑：[INTERACTION_DESIGN.md](../../../biz_center/INTERACTION_DESIGN.md)
3. 师门 20 环分步逻辑、多源权重仲裁与 1~15 类注册表：[campaigns/shimen/DESIGN.md](../../../biz_center/campaigns/shimen/DESIGN.md)
4. 工程代码规范与全局字段词典：[CODING_STANDARDS.md](../../../CODING_STANDARDS.md) · [observability/glossary.py](../../../biz_center/observability/glossary.py)
5. 游戏客观机制与场景 CELL 总览：[GAME_RULES.md](../../../biz_center/GAME_RULES.md) · [ARCHITECTURE.md](../../../biz_center/ARCHITECTURE.md)

## 2. 硬性红线（修改前核对）

- **监控层零 SQLite、只出熟数据，不做决策**：`TelemetryService` 默认经 `MemoryTelemetryBus` 与 `:8811` `/api/telemetry/{account_id}` 零磁盘锁输出六大监控域结构化事实与 `HitBox` 矩形；新采字模/图标只准经 `sample_review.stage_candidate_sample` 写入 `runs/staging_samples/`，严禁直写 `config/` 防投毒，严禁发键鼠指令或反向导入上层。
- **因果水位线读取与多源权重仲裁**：发出输入动作（记录 `issued_at`）后，能力层与玩法层优先经 `read_causal_snapshot(..., after_ts=issued_at)` 消费因果新帧（零重抓帧、零重复前台 OCR，拒信 `ts < issued_at` 陈旧帧）；不可逆动作（付款、给予、`Alt+A` 攻击）必须通过 `StateArbitrator` `W3` 真值门禁。
- **决策交互统一收口（`HitBox` 区域优先）**：所有目标交互通过 `TargetInteractor`（`talk` / `give(Alt+G)` / `attack(Alt+A)`，默认周围半径 `5` 格数据驱动）与对话选项 `click_rect` 执行，严禁写死单像素点击点。
- **防回潮禁止项**：
  - 禁止在室内场景发送 `Alt+H`（仅 `长安城 / 建邺城 / 长寿村 / 傲来国` 室外允许），禁止同站位重复按 `F9` 反切；
  - 禁止未在 `observability/glossary.py` 双向注册的野中文键传入 `progress_signal` / `response_sample` / `confirm_effect`；
  - 禁止无引导整图 OCR、禁止热路径 `time.sleep(>=1.0)` 长盲等、禁止 `campaigns/shimen/` 内出现函数体内联 `import`。

## 3. 交付与离线验收门禁

1. 所有变更必须同步更新所属 `DESIGN.md`（`perception/DESIGN.md`、`INTERACTION_DESIGN.md` 或 `campaigns/shimen/DESIGN.md`）演进状态。
2. 交付前必跑离线回归（零 RDP、零线上打扰）：
   ```powershell
   D:\pyenv\venvs\haf\Scripts\python.exe -X utf8 -m pytest -q biz_center/tests/test_perception_p4_integration.py biz_center/tests/test_perception_monitors_v2.py biz_center/tests/test_shimen_phase_d.py biz_center/tests/test_offline_resources.py biz_center/tests/test_b2_capabilities.py biz_center/tests/test_code_standards.py tests/test_agy_governance.py
   ```
3. 修改影响遥测或主控接口时，提示总指挥重载 `:8811` 与 `:8765` 服务。
