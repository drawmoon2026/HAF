---
trigger: glob
globs: "**/biz_center/campaigns/<campaign_slug>*.py, **/biz_center/campaigns/<campaign_slug>/**/*.py, **/biz_center/run_<campaign_slug>.py, **/biz_center/tests/test_<campaign_slug>*.py"
description: HAF <玩法中文名>（<solo/party>）玩法专属业务规则、状态机不变量与定向验收红线
---

# HAF <玩法中文名>子业务专属规则（`<solo|party>` 模式）

> **模板使用说明**：复制本文件至 `.agents/rules/campaign-<campaign_slug>.md`，替换全部 `<...>` 占位符，并把对应规则加入 `tests/test_agy_governance.py` 校验。单文件严格控制在 `2~6KB`（平时 0 token，仅摸到本玩法代码时自动注入）。

改动本玩法代码前，同步核对 [biz_center/GAME_RULES.md](../../biz_center/GAME_RULES.md) 与 [biz_center/INTERACTION_DESIGN.md](../../biz_center/INTERACTION_DESIGN.md)。

## 1. 模块定位与文件所有权

- **模式**：`<solo 单人 | party 多人组队>`（若为 `party` 模式，显式注明队长/队员分工，通用组队与多窗同步机制必须消费框架层能力）。
- **专属文件**：
  - 入口与运行器：`biz_center/run_<campaign_slug>.py`（如有）
  - 玩法状态机：`biz_center/campaigns/<campaign_slug>*`
  - 定向离线测试：`biz_center/tests/test_<campaign_slug>*.py`
- **禁止越权改框架**：严禁修改 `biz_center/perception/`、`scene/`、`capabilities/`、`campaigns/{base,progress,timing,verification,stall_monitor}.py` 与 `biz_center/constants.py`；缺少底层能力时先向主窗口提框架需求单。

## 2. 子任务类型与任务解析红线

- 列出本玩法全部合法子类型 / 阶段（如接任务、寻路、交互、战斗、结算、异常恢复）。
- 列出必须过滤的 OCR 干扰词、重名菜单或低置信度兜底策略。

## 3. 核心状态机与防回潮不变量

1. **发令前断点与证据确认**：不可逆操作（消耗物品、提交任务、切图、解散/离队等）须先落检查点并以画面/状态证据确认完成。
2. **单/多人模式边界**：
   - `solo`：明确单窗独占锁、批次恢复与环间衔接约束；
   - `party`：明确队长领队/跟队检测、队员就绪同步、掉队拉起与队长/队员异常降级语义（通用组队机制归 `biz-framework-dev`，剧本决策归本玩法）。
3. **停滞诊断与终态保护**：明确卡死复查阈值与不可逆终态列表。

## 4. 必跑定向离线验收

```powershell
python -X utf8 -m pytest -q biz_center/tests/test_<campaign_slug>*.py biz_center/tests/test_campaign_runtime.py
```

若本次同时涉及本玩法相关 YAML 或视觉模板变更，加跑 `biz_center/tests/test_offline_resources.py`。
