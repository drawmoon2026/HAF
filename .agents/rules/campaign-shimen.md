---
trigger: glob
globs: "**/biz_center/campaigns/shimen*.py, **/biz_center/campaigns/shimen/**/*.py, **/biz_center/run_shimen.py, **/biz_center/tests/test_shimen*.py"
description: HAF 师门 20 环单人玩法专属业务规则、状态机不变量与定向验收红线
---

# HAF 师门子业务专属规则（`solo` 单人 · 20 环）

改动师门代码前，必须先核对唯一分步控制蓝图 [biz_center/campaigns/shimen/DESIGN.md](../../biz_center/campaigns/shimen/DESIGN.md)，并同步对照 [biz_center/GAME_RULES.md](../../biz_center/GAME_RULES.md)（师门主循环）与 [biz_center/INTERACTION_DESIGN.md](../../biz_center/INTERACTION_DESIGN.md)。

## 1. 模块定位与文件所有权

- **模式**：单人玩法（`solo`），20 环父批次 + 子任务检查点驱动 + `StateArbitrator` 多源权重校准。
- **专属文件**：
  - 控制蓝图：`biz_center/campaigns/shimen/DESIGN.md`（多源权重、三大底座、1~6 现役分步逻辑与 7~15 预留注册表）
  - 入口与运行器：`biz_center/run_shimen.py`（窗口独占锁 `own_slot`、批次恢复、停滞监控接入）
  - 玩法子业务包：`biz_center/campaigns/shimen/`（`__init__.py`、`_compat.py`、`state_arbitrator.py`、`registry.py`、`parser.py`、`sect_nav.py`、`master_accept.py`、`turn_in_base.py`、`chamber_common.py`、6 个现役子业务 `task_{deliver,patrol,buy_npc_shop,buy_chamber_item,capture_pet,demonstrate}.py` 与极简编排器 `campaign.py`；禁止把不同子任务混回巨型单文件）
  - 人工协助联动：`biz_center/campaigns/shimen_assistance.py`
  - 批次检查点：`biz_center/campaigns/shimen_batch.py`（`ShimenBatch`、`own_slot`）
  - 定向离线测试：`biz_center/tests/test_shimen_batch.py`、`biz_center/tests/test_shimen_progress.py`、`biz_center/tests/test_shimen_assistance.py`
- **禁止越权改框架**：严禁在师门任务中顺手修改 `biz_center/perception/`、`scene/`、`capabilities/`、`campaigns/{base,progress,timing,verification,stall_monitor}.py` 与 `biz_center/constants.py`；缺少底层能力时先向主窗口提框架需求单。

## 2. 六类子任务与任务解析红线

- `parse_shimen_quest` 仅归类以下 6 类子任务：`return_master`（复命）、`patrol`（本门派巡逻）、`demonstrate`（跨门派示威）、`capture`（抓宠/商会买宠）、`buy_item`（寻物：NPC 商店 / 商会 / 二级药 / 0-20 级装备）、`deliver`（送信/拜访）。
- **防误判过滤**：必须排除低级号「引导-师门任务」（含 OCR 噪声）以及师父主菜单「师门贡献兑换」，禁止把主菜单误判为已接任务；折行重复环号（如 `第4\n4次`）与窄栏换行（`(已拥\n有)`）须先规范化再解析。
- **寻物名校准**：商品库查不到时从无损帧裁出高亮名称两次读取一致再同步标准名，保留原始 OCR；无法确认记录 `item_target_unconfirmed`，缺采购来源记录 `shop_not_configured`。

## 3. 核心状态机与防回潮不变量

1. **待确认断点（`begin_effect` / `confirm_effect`）**：购买、寻物给予、飞行符选城、导标旗选落点必须在**发令前**持久化 `pending_effect`；未拿到回执、余额变化或任务栏「已拥有」证据前，严禁登记成交或重复购买（补货尤防连买两组）。
2. **寻物「已拥有」与回退重试**：以当前任务栏「已拥有」决定是否回师交付；若给予栏找不到目标，必须作废旧格位快照并复核同环两帧，确认仍需购买后调用 `return_to_purchase()` 清除旧格位与已拥有状态（每环自动回退重试一次）。
3. **原地续领与环间衔接**：奖励确认且仍有子任务、角色仍在师父面前时原地续领（目标约 2 秒）；续领须结合站位与已标定布局复核，确认是其他 NPC 时立即停止套用。
4. **商会与福隆当铺防误入**：续跑保留已打开的列表与商品柜台；若误入福隆当铺，先关商会窗按门口栏杆走回长安城并读到坐标后再找总管；货格、数量与金额全部确认才点击购买。
5. **巡逻与战后衔接**：巡逻按门派 `auto_battle_spells` 校验技能，仅连续两张新旧画面读到非配置动作才重设技能；战后先读退出战斗画面上的师门任务块与蓝量，复命前核对场景。
6. **停滞诊断与批次终态**：非战斗连续 5 秒无进展检查、10 秒复查；批次完成严格以实际交付计数为准，终态（`done`/`daily_limit`/`archived`/`timed_out`/`cancelled`）不可覆写复活。

## 4. 必跑师门定向离线验收

```powershell
python -X utf8 -m pytest -q biz_center/tests/test_shimen_batch.py biz_center/tests/test_shimen_progress.py biz_center/tests/test_shimen_assistance.py biz_center/tests/test_campaign_runtime.py
```

若本次同时涉及师门相关 YAML 或视觉模板变更，加跑 `biz_center/tests/test_offline_resources.py`。
