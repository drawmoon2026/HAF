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

1. 架构边界与演进里程碑：[INTERACTION_DESIGN.md](../../../biz_center/INTERACTION_DESIGN.md)
2. 工程代码规范：[CODING_STANDARDS.md](../../../CODING_STANDARDS.md)
3. 游戏客观机制与实操规则：[GAME_RULES.md](../../../biz_center/GAME_RULES.md)
4. 场景 CELL 与系统总览：[ARCHITECTURE.md](../../../biz_center/ARCHITECTURE.md)

## 2. 硬性红线（修改前核对）

- **监控层只出信息，不做决策**：`TelemetryService` / `LiveTelemetrySnapshot` 只产出客观事实（位置、`motion_state`、`nearby_npcs`、`open_panels`、`dialog_state`、`in_battle`、`quest_revision`），禁止发键鼠指令或内嵌 `F9`/`Alt+H` 业务策略。
- **决策交互统一收口**：所有目标交互通过 `TargetInteractor`（`talk` / `give(Alt+G)` / `attack(Alt+A)`）与 `decide_visibility_aids()` 执行；**先直点不预等镜头**，仅当监控反馈未打开预期窗口时才走后置摆动重算或局部小窗名牌 OCR 兜底。
- **防回潮禁止项**：
  - 禁止在室内场景发送 `Alt+H`（仅 `长安城 / 建邺城 / 长寿村 / 傲来国` 室外允许）；
  - 禁止同站位重复按 `F9` 导致反切显示；
  - 禁止无引导整图 OCR 或未开窗时误跑 OCR；
  - 禁止在热路径新增固定 `time.sleep(>=1.0)` 盲等，一律优先消费监控快照事件或短阶梯轮询。

## 3. 交付与离线验收门禁

1. 所有变更必须同步更新 [INTERACTION_DESIGN.md](../../../biz_center/INTERACTION_DESIGN.md) 第 6 节演进状态（禁止混淆已落地与待实施）。
2. 交付前必跑离线回归（零 RDP、零线上打扰）：
   ```powershell
   python -X utf8 -m pytest -q biz_center/tests/test_offline_resources.py biz_center/tests/test_shimen_batch.py biz_center/tests/test_b2_capabilities.py biz_center/tests/test_dialog_monitor.py biz_center/tests/test_scene_cell_navigation.py biz_center/tests/test_campaign_runtime.py tests/test_agy_governance.py
   ```
3. 修改影响遥测或主控接口时，重载 `:8811` 与 `:8765` 服务。
