# HAF 工作区治理纲领（AGY Rules 根入口）

> **总纲**：边界先行、文档控代码、测试控落地；严禁无边界自由发挥或跨层飘逸。

## 一、变更分级与设计前置铁律

| 级别 | 适用场景 | 强制流程 |
| :--- | :--- | :--- |
| **L1 微调** | 不改变模块边界、接口字段或状态语义的明确 Bug 修复、日志/文案修正、补充测试 | 核对所属模块控制文档不越界 → 直接修改 → 跑对应离线测试 |
| **L2 演进** | 修改现有模块的 API/WS 字段、缓存/节流策略、并发锁、跨层数据流或核心状态机 | 先更新所属 `DESIGN.md`（写清改动边界与验收点）并经人工确认 → 改代码与测试 → 同步演进状态 |
| **L3 新建 / 缺失方案** | 新建独立子系统/玩法模块，或受控目录尚无初始化 `DESIGN.md` | **先按 `.agents/skills/spec-first/SKILL.md` 生成初始化 `DESIGN.md` 并获人工确认，严禁直接写实现代码** |

## 二、核心模块与控制文档索引（唯一真相源）

改动以下任何目录前，必须先读对应规则与控制文档：

- **工程代码规范（全仓库命名/类型/分层/异常/I/O/性能/测试硬标准）**：[工程代码规范](CODING_STANDARDS.md)
- **核心监控与决策交互（`perception/` · `capabilities/` · `campaigns/`）**：[业务中心代码规则](biz_center/AGENTS.md) · [监控基石专项蓝图](biz_center/perception/DESIGN.md) · [监控与决策交互控制文档](biz_center/INTERACTION_DESIGN.md) · [师门子业务控制蓝图](biz_center/campaigns/shimen/DESIGN.md) · [游戏逻辑规则](biz_center/GAME_RULES.md) · [场景 CELL 与架构总览](biz_center/ARCHITECTURE.md)
- **视觉资产、配置与可观测性**：[视觉资产与配置规范](biz_center/config/DESIGN.md) · [日志与输出标准控制文档](biz_center/OBSERVABILITY_DESIGN.md)
- **指挥中心（Dashboard / API / 调度）**：[指挥中心局部规则](biz_center/dashboard/AGENTS.md) · [指挥中心控制文档](biz_center/dashboard/DESIGN.md)
- **操控层（显示采集与远程输入）**：[操控层架构](rdp_center/ARCHITECTURE.md) · [外部采集与键鼠控制文档](capture_center/DESIGN.md)
- **学习与示教中心（无影宿主机素材录制与输出契约）**：[学习中心局部规则](learning_center/AGENTS.md) · [学习中心控制文档](learning_center/DESIGN.md) · [输出标准](learning_center/OUTPUT_SPEC.md)
- **AGY 治理配置**：[AGY 治理控制文档](.agents/DESIGN.md) · 模块化规则 `.agents/rules/`（`python`/`frontend`/`config-yaml`/`spec-first`/`campaign-shimen`）· 静态子代理 `.agents/agents/`（`biz-framework-dev`/`campaign-dev`/`shimen-dev`/`biz-ops-dev`/`aux-dev`/`map-cell-curator`）· 渐进技能 `.agents/skills/`（含 `subagent-orchestration` 多仓编排、`plan-and-execute`、`code-standards-audit`）· 确定性门禁 `.agents/hooks.json`（`PreToolUse` / `PostToolUse` / `Stop`）与 `.agents/governance_registry.json`（注：根 `CLAUDE.md` 为早期历史归档，以本文件为准）

## 三、防飘逸五条红线

1. **只做契约内事项**：严格遵守控制文档的「非目标（Non-Goals）」，禁止顺手重构无关模块或擅自扩大改动范围。
2. **禁止修改已废弃副本**：禁止编辑根目录旧副本 `dashboard/task-progress.js`、`dashboard/task-progress.css`、`dashboard/knowledge.html`（已由 `PreToolUse` Hook 硬拦截）；统一编辑 `biz_center/dashboard/`。
3. **禁止混淆现状与规划**：控制文档中标注 `Planned / 待实施` 的接口与能力，未落地前不得当作已存在能力调用或汇报。
4. **文档与代码同步闭环**：完成 L2/L3 改动必须同步更新对应 `DESIGN.md` 的演进状态和验收映射，防止文档腐烂。
5. **无测试不交付**：所有改动必须通过对应离线测试（资源校验、语法检查、单元测试）后才可汇报完成；配置/资产变动必跑 `biz_center/tests/test_offline_resources.py`。
