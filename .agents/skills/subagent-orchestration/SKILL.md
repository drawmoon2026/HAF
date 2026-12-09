---
name: subagent-orchestration
description: >-
  Runbook for orchestrating native AGY subagents in HAF across its 4 nested git
  repositories (HAF root, biz_center core, learning_center, rdp_center). Use whenever
  the main window delegates parallel research, core framework work, solo/party campaign
  development, command-center updates, or auxiliary repo tasks.
---

# HAF 多仓与原生子代理编排 SOP（`subagent-orchestration`）

本剧本定义「单主窗口总指挥 + 原生多子代理并行」的分工边界、多仓隔离与精简回报契约，防止并发写冲突与跨层飘逸。

## 1. 四仓隔离铁律（核心：`biz_center/`）

HAF 存在 4 个独立嵌套 `.git` 仓：`HAF/.git`（顶层仓）、`biz_center/.git`（核心仓）、`learning_center/.git` 与 `rdp_center/.git`（辅助仓）。

1. **根目录默认一律使用 `workspace: "inherit"` + 单写者目录切分**：
   - 在 `D:\project\HAF` 下派发子代理时，**禁止**对嵌套子仓盲目使用 `workspace: "branch"` / `"share"`（顶层仓 worktree 不会带出被 `.gitignore` 忽略的 `biz_center/` 子仓）。
   - 同一时间，同一文件或同一子目录只允许 **1 个写代理** 持有写权。
2. **共享契约文件统一收口给主窗口**：
   - `biz_center/constants.py`、各模块 `DESIGN.md` / `INTERACTION_DESIGN.md`、`AGENTS.md`、`.agents/` 统一由**主窗口**修改，子代理只提修改建议，不直接写入。
3. **重度重构逃生舱**：
   - 仅当必须在 `biz_center/` 内对同一核心文件做双线重度重构时，才把 `agy` 直接启动在 `D:\project\HAF\biz_center` 目录下，此时 `biz_center/.git` 为顶层仓，可安全启用原生 `workspace: "branch"`（Git worktree）。

## 2. 角色矩阵与单/多人分层边界

| 角色 | 调用方式 / 模型建议 | 独占写权范围 | 核心红线 |
| :--- | :--- | :--- | :--- |
| **主窗口（总指挥）** | 用户唯一交互入口 | `DESIGN.md`、`biz_center/constants.py`、`.agents/` | 判 L1/L2/L3、先写规划确认、分配目录写权、审批框架需求、跑全量回归与服务重载 |
| **`code-researcher`** | 内置 `research`（`flash` / `inherit`，只读） | **无写权**（全仓可读） | 查调用链、翻 `runs/` 日志、审 Diff 与根因排查；随时可并行 |
| **`biz-framework-dev`** | 静态角色 `biz-framework-dev`（或 `define_subagent`，`inherit`） | `biz_center/perception/`、`scene/`、`capabilities/`、`observability/`、`store/`、`tools/`、公共 `config/`、`campaigns/{base,progress,timing,verification,stall_monitor}.py` | 维护横向公共能力与**单人/多人模式公共底座**（未来组队/跟队/队长队员同步统一沉淀于此） |
| **`<玩法>-dev`（如 `shimen-dev`）** | 正式玩法专职子代理（`inherit`）；孵化期新玩法暂用 `campaign-dev` | **仅限本玩法独占白名单**：如师门 `campaigns/shimen*.py`、`run_shimen.py`、`tests/test_shimen*.py` | 负责具体玩法剧本（单人：师门/山河画境；多人：抓鬼/铃铛）；**严禁越权改底座**，缺公共能力向主窗口提需求单 |
| **`biz-ops-dev`** | 静态角色 `biz-ops-dev`（`inherit`） | `biz_center/dashboard/`、`biz_center/api/`、`biz_center/control.py`、`master/server.py` | 仅改 `biz_center/dashboard/`，严禁碰根旧副本 `dashboard/` |
| **`aux-dev`** | 静态角色 `aux-dev`（`inherit` / `flash`） | 每次仅授权 `learning_center/` 或 `rdp_center/` 或 `capture_center/` 或 `map_parser/` 之一 | 严格隔离对应子仓，严禁触碰 `biz_center/` 运行态 |

## 2.1 新玩法扩展标准（方案 B，适用 `≤20` 个主力玩法）

每当一个新玩法（如抓鬼 `zhuagui`、山河画境 `shanhe`、铃铛 `lingdang`）进入正式研发，直接按**师门标杆**复制以下两件套（平时规则 **0 token**、代理仅占 ~40 tokens 摘要，20 个玩法合计 `<1K tokens`）：

1. 复制 [CAMPAIGN_RULE_TEMPLATE.md](./resources/CAMPAIGN_RULE_TEMPLATE.md) → `.agents/rules/campaign-<玩法>.md`（`trigger: glob`，任何代理摸到该玩法代码自动注入红线）；
2. 复制 [CAMPAIGN_AGENT_TEMPLATE.md](./resources/CAMPAIGN_AGENT_TEMPLATE.md) → `.agents/agents/<玩法>-dev.md`（写死该玩法文件白名单、`solo/party` 模式与定向测试）。

## 3. 主窗口派活检查清单（每次 `invoke_subagent` 必填）

主窗口下发的 `Prompt` 必须包含以下 4 项，避免子代理猜边界：
1. **角色与任务目标**：一句话明确本次要解决的问题或里程碑。
2. **写权白名单（Owned Paths）与禁区**：明确允许改哪些目录/文件，明确禁止碰公共共享文件与其他代理目录。
3. **关联控制文档与技能**：指定必读的 `DESIGN.md` / `INTERACTION_DESIGN.md` / `SKILL.md`（子代理自行读取，主窗口不复制长文）。
4. **定向验收命令**：明确子代理完成后只跑哪条定向离线测试。

## 4. 并行安全、三大共享服务托管与测试纪律

- **严禁破坏性 Git 清盘**：代理会话禁止执行 `git reset --hard`、`git checkout -- .`、`git restore .`、`git clean -f`（已由 `PreToolUse` Hook 硬拦截）。
- **三大常驻共享服务单点托管（`:8800` / `:8811` / `:8765`）**：
  - `8800`（`uvicorn rdp_center.core.app:app` 操控层底座）：**强烈推荐在 AGY 外部的独立宿主机终端常驻**，避免重启/关闭 `agy` 会话时断开游戏采集连接；
  - `8811`（`biz_center.perception.telemetry_service` 遥测服务）与 `8765`（`master.server` 指挥中心主控）：统一由**宿主机终端或当前唯一活跃的总指挥（主窗口）单点托管与重载**；
  - **严禁任何子代理启停或重启 `:8800` / `:8811` / `:8765`**，严禁子代理触发实机 RDP 或无影窗口操控；子代理改完后端/遥测代码后只在回报第 4 段写明“需主窗口重载 `:8811` / `:8765`”。
  - **主窗口重开/切换交接规程**：若旧主窗口托管了后台服务，先关闭旧主窗口；新主窗口启动后必须先检查 `8800`/`8811`/`8765` 端口存活状态，仅对未存活端口按需拉起（严禁盲起抢端口）。
- **测试分工（离线 vs 实机）**：
  - 离线单测：Windows 下文件锁严格，子代理仅跑本模块定向离线 pytest（临时文件必须走 `tmp_path`），全量回归由主窗口收尾跑一次；
  - 开发期实机联调：统一通过**指挥中心 Web 面板（`:8765`）+ 总指挥（主窗口）**操作启停、看进度与小地图，异常时由总指挥派 `research` 查 `runs/` 日志。
- **会话隔离收尾**：`Stop` Hook 按 `conversationId` 仅校验本会话改过的 `biz_center/` 生产 `.py` 文件，只读及无关代理不互相打断。

## 5. 子代理精简 4 段回报契约（严格 ≤30 行）

子代理每次向主窗口汇报必须按以下 4 段返回，禁止倾倒大段原始终端日志：

```markdown
1. **状态与结论**：done / blocked + 一句话总结
2. **改动文件**：`path/to/file.py` — 一句话说明变更
3. **已跑验证**：执行的定向命令与结果（pass / fail）
4. **需主窗口处理的共享/框架项**：无 / 需框架层新增能力、需补 `constants.py` 或更新 `DESIGN.md`
```
