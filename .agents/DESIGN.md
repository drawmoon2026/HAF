# HAF Google AGY 官方治理体系控制文档（.agents/DESIGN.md）

> **状态**：`Active（G1–G7 已落地并全量验收）` · **最后更新**：2026-12-09 · **受控目录**：`.agents/`、`AGENTS.md`、`CODING_STANDARDS.md`

## 1. 定位与非目标（Scope & Non-Goals）

- **定位**：严格按照 **Google Antigravity (AGY) 官方规范**（`Rules` / `Skills` / `Agents` / `Workflows` / `Hooks`）建设 HAF 工作区 AI 治理体系，实现「**改什么文件自动注入什么代码规范（`trigger: glob`）、每次写盘实时 AST 拦截纠偏（`PostToolUse`）、交付前按会话隔离校验（`Stop`）、复杂改动先写规划文档（`Spec-First`）、单主窗口统筹原生多子代理安全并行**」的确定性工程闭环。
- **明确非目标（严禁越界）**：
  - 不改动任何游戏业务运行时逻辑与目录结构（不重构现有 `campaigns/shimen*.py`，不新建抓鬼/山河画境/铃铛业务代码）。
  - 不强依赖未安装的第三方外部工具（如 `ruff` / `flake8`）：默认基于 Python 标准库 `ast` 实现 `<30ms` 零依赖实时检查；仅当系统 `PATH` 已装 `ruff` 时作为可选增强，绝不因缺包阻断开发。
  - 不突破 AGY 官方上下文预算（单规则文件 `<24,000` 字节，全库 `always_on` 规则合计 `<20,000` tokens）。
  - **本轮暂缓项（待多玩法全面铺开后再按 L2 演进）**：不触碰离线训练目录 `training/`（当前聚焦 `biz_center` 业务研发及其运行数据/录制素材纯净度）；暂不实现 `PreToolUse` 会话级目录租约硬锁，暂不编写 `run_workflow` 多玩法批量巡检脚本。

## 2. 模块边界与目录契约（Google AGY 官方标准布局）

```text
HAF/
├── AGENTS.md                              # L1 常驻总纲（always_on，极精简索引，不堆代码细则）
├── CODING_STANDARDS.md                    # 人类阅读版总览（与 .agents/rules/ 保持单一事实来源）
└── .agents/
    ├── DESIGN.md                          # 本控制文档（治理体系自身唯一真相源）
    ├── governance_registry.json           # 受控模块、禁用旧副本、禁写目录登记表
    ├── hooks.json                         # PreToolUse + PostToolUse + Stop 官方生命周期钩子配置
    ├── hooks/
    │   └── guard.py                       # 确定性门禁脚本（禁改/防撞车 + AST 规范 + 会话隔离 Stop）
    ├── agents/                            # ★ [G5/G6] AGY 静态自定义子代理角色定义（以本机 agy agents 实测为准）
    │   ├── biz-framework-dev.md           # 核心框架业务员（perception/scene/capabilities/campaigns 公共底座）
    │   ├── campaign-dev.md                # 通用子业务玩法模板（孵化期新玩法兜底）
    │   ├── shimen-dev.md                  # ★ [G6 新增] 师门专职子业务员（solo 20 环；未来抓鬼/山河/铃铛照此复制）
    │   ├── biz-ops-dev.md                 # 指挥中心员（dashboard/api/control/master mount）
    │   ├── aux-dev.md                     # 辅助子仓员（learning_center/rdp_center/map_parser 按需授权）
    │   └── map-cell-curator.md            # 地图 CELL 探查与核对专员（world_graph map_id 交叉验证与挂载）
    ├── rules/                             # ★ AGY 官方模块化规则（按 trigger 自动注入上下文）
    │   ├── python-standards.md            # trigger: glob (globs: "**/*.py") — 命名/作用域常量/I/O/性能
    │   ├── frontend-standards.md          # trigger: glob (globs: "biz_center/dashboard/*.js, ...")
    │   ├── config-yaml-standards.md       # trigger: glob (globs: "biz_center/config/*.yaml")
    │   ├── spec-first-planning.md         # trigger: model_decision — L2/L3 改动先写规划文档再执行
    │   └── campaign-shimen.md             # ★ [G6 新增] trigger: glob — 仅改师门代码时自动注入（平时 0 token）
    ├── skills/                            # ★ AGY 官方按需技能剧本（Progressive Disclosure）
    │   ├── spec-first/SKILL.md
    │   ├── biz-interaction/SKILL.md
    │   ├── command-center/SKILL.md
    │   ├── learning-center/SKILL.md
    │   └── subagent-orchestration/        # ★ [G5/G6] 多仓与原生子代理分工、隔离与回报 SOP
    │       ├── SKILL.md
    │       └── resources/
    │           ├── CAMPAIGN_RULE_TEMPLATE.md   # ★ [G6 新增] 新玩法按需 glob 规则标准模板
    │           └── CAMPAIGN_AGENT_TEMPLATE.md  # ★ [G6 新增] 新玩法专职子代理标准模板
    └── workflows/                         # ★ AGY 官方可复用工作流模板
        ├── plan-and-execute.md            # 先规划文档 → 人工确认 → 执行 → 离线验收闭环
        └── code-standards-audit.md        # 全仓代码规范与作用域常量自检流程
```

### 2.1 多仓隔离与子代理角色写权矩阵（以 `biz_center` 为核心）

HAF 存在 4 个独立嵌套 Git 仓（根仓 `HAF/.git`、核心仓 `biz_center/.git`、辅助仓 `learning_center/.git` 与 `rdp_center/.git`）。在根目录 `D:\project\HAF` 下派发子代理默认统一采用 **`workspace: "inherit"` + 单写者目录所有权切分**，避免顶层仓 `branch`/`share` 丢失被忽略的嵌套子仓；仅当必须在 `biz_center/` 内对同一核心文件做双线重度重构时，才在 `D:\project\HAF\biz_center` 目录内启动 `agy` 使用原生 `branch`（Git worktree）逃生舱。

| 角色 | 实例/权限 | 独占写权范围 | 核心职责与防越界红线 |
| :--- | :--- | :--- | :--- |
| **主窗口（总指挥）** | 用户唯一交互入口 | 各模块 `DESIGN.md`、`biz_center/constants.py`、`.agents/` | 需求定级（L1/L2/L3）、规划确认、写权切分、框架需求审批、全量回归与服务重载 |
| **`code-researcher`** | 内置 `research`（只读） | **无写权**（全仓可读） | 查调用链、翻 `runs/` 日志、审 Diff 与根因排查（可随时并行） |
| **`biz-framework-dev`** | 核心框架业务员（单写者，`inherit`） | `biz_center/perception/`、`scene/`、`capabilities/`、`observability/`、公共 `config/`、`campaigns/{base,progress,timing,verification,stall_monitor}.py` | 横向公共能力与**单人/多人模式公共底座**（未来组队/跟队/队长队员同步能力统一沉淀于此） |
| **`campaign-dev-<玩法>`** | 子业务业务员（按玩法实例化，不同玩法可并行，`inherit`） | 仅限本玩法专属文件（如师门 `campaigns/shimen*.py`、`tests/test_shimen*.py` 及玩法专属配置） | 纵向具体玩法状态机与策略（单人：师门/山河画境等；多人：抓鬼/铃铛等）；**只提框架需求，严禁越权改底座** |
| **`biz-ops-dev`** | 指挥中心员（单写者，`inherit`） | `biz_center/dashboard/`、`biz_center/api/`、`biz_center/control.py`、`master/server.py` | 看板前端、进度/调度 API、小地图与服务挂载 |
| **`aux-dev`** | 辅助子仓员（按需单仓授权，`inherit`） | 仅授权 `learning_center/` 或 `rdp_center/` 或 `map_parser/` 之一 | 宿主机示教录制解析、操控层 SDK、地图导表等辅助能力 |

| 维度 | 允许 | 禁止 |
| :--- | :--- | :--- |
| **规则注入** | 按文件类型写入 `.agents/rules/*.md` 并配置合法小写 `trigger` frontmatter（`glob` / `model_decision` / `always_on` / `manual`） | 禁止把几千字代码细则全塞进常驻 `AGENTS.md`；禁止使用非官方 camelCase 键（如 `alwaysOn`，AGY 会静默丢弃） |
| **常量作用域** | 跨 ≥2 模块共享不变事实放 `biz_center/constants.py`；仅单模块使用的局部阈值放该模块顶部 `_UPPER_SNAKE_CASE`；业务可变数据放 `config/*.yaml` | 禁止把单模块局部调参塞进 `biz_center/constants.py`；禁止函数内散落魔数 |
| **子代理边界** | 主窗口分配非重叠目录写权；子代理只跑本模块定向离线测试并按 4 段精简格式回报 | 禁止子业务代理越权改 `perception/`/`capabilities/`/`campaigns/base.py`/`constants.py`；禁止子代理自行重启 `:8811`/`:8765` 或触发实机 RDP |
| **Hook 门禁** | 通过 `.agents/hooks/guard.py` 统一处理 `PreToolUse` / `PostToolUse` / `Stop`，严格输出官方 camelCase JSON | 禁止 Hook 产生超过 `timeout` 的长阻塞；禁止 `Stop` 钩子忽略 `continuationActive` 导致死循环；禁止跨会话连坐拦截 |

## 3. 接口、Frontmatter 与 Hook 契约

### 3.1 `.agents/rules/*.md` Frontmatter 与文案契约（遵循 AGY `rules.md`）
- **`python-standards.md`**：`trigger: glob`、`globs: "**/*.py"`、`description: "HAF Python 代码级规范（变量/函数命名、常量作用域分层、类型、I/O与性能红线）"`；
  - 内容精简控制在 `3~5KB`：涵盖变量单位后缀、函数 7 类动词前缀、三层常量作用域、禁裸 `except:`、中文路径图像 I/O 统一推荐 `biz_center.image_io.read_image_bgr / write_image_bgr`（与 `guard.py` 提示对齐）、禁热路径 `sleep(>=1.0)`、禁无引导整图 OCR。
- **`frontend-standards.md`**：`trigger: glob`、`globs: "biz_center/dashboard/*.js, biz_center/dashboard/*.html, biz_center/dashboard/*.css"`、`description: "HAF 指挥中心前端 JS/HTML/CSS 规范"`；动态 HTML 转义函数统一对齐为实际实现的 `html(...)`（与 `biz_center/dashboard/AGENTS.md` 一致）。
- **`config-yaml-standards.md`**：`trigger: glob`、`globs: "biz_center/config/*.yaml"`、`description: "HAF YAML 配置与视觉资产规范"`。
- **`spec-first-planning.md`**：`trigger: model_decision`、`description: "当新增模块、重构公共接口、修改治理体系或调整跨层架构(L2/L3)时，强制先起草规划文档并经人工确认再写代码"`。
- **`campaign-shimen.md`（G6 新增）**：`trigger: glob`、`globs: "biz_center/campaigns/shimen*.py, biz_center/run_shimen.py, biz_center/tests/test_shimen*.py"`、`description: "HAF 师门 20 环单人玩法专属业务规则、状态机不变量与定向验收红线"`（平时 0 token；仅触达师门文件时自动注入）。

### 3.2 `.agents/agents/*.md` 与 `subagent-orchestration` Skill 契约（G5/G6）
- **静态子代理文件**（`.agents/agents/{biz-framework-dev,campaign-dev,shimen-dev,biz-ops-dev,aux-dev}.md`）：
  - YAML frontmatter 声明 `name`、`description`、`subagent: true`、`mainAgent`、`model`（核心框架/玩法默认 `inherit`，辅助/轻量角色可配 `inherit` 或 `flash`）、`tools`；
  - 方案 B 扩展约定（适用 `≤20` 个主力玩法，总元数据 `<1K tokens`）：每个正式落地的核心玩法统一配「1 份按需 `rules/campaign-<玩法>.md`（平时 0 token）+ 1 份静态 `agents/<玩法>-dev.md`（约 40 tokens 摘要）」，并基于 `subagent-orchestration/resources/{CAMPAIGN_RULE_TEMPLATE,CAMPAIGN_AGENT_TEMPLATE}.md` 复制生成；`campaign-dev.md` 保留给孵化期新玩法兜底；
  - 落地时通过本机 `agy agents` 实测验证发现与解析行为；若当前 CLI 版本的 frontmatter 字段或发现目录存在差异，按实测 schema 调整或无缝回退至 `subagent-orchestration` Skill + `define_subagent`，确保零损坏。
- **子代理精简 4 段回报契约**（写入 `subagent-orchestration/SKILL.md` 与各角色提示词）：
  1. `状态与结论`（done / blocked 及核心摘要）；
  2. `改动文件清单`（路径 + 一句话说明）；
  3. `已跑验证`（定向 pytest / `node --check` 命令与结果）；
  4. `需主窗口处理的共享/框架项`（如框架新能力需求、`constants.py` 常量、`DESIGN.md` 演进项）。

### 3.3 `.agents/hooks.json` 与 `guard.py` 契约（遵循 AGY `hooks.md`）
1. **`PreToolUse`（timeout `10s`）**：
   - **`write_file|edit_file`**：保持现有 3 重拦截（废弃旧副本、禁写目录前缀、缺 `DESIGN.md` 或缺必备章节的受控模块）。
   - **`run_command`（G5 新增防撞车护栏）**：检测 `CommandLine` 中的破坏性工作区清盘命令（`git reset --hard`、`git checkout -- .` / `git checkout .`、`git restore .` / `git restore --worktree .`、`git clean` 含 `-f`/`-fd`/`-fdx` 强制清理参数），直接返回 `{"decision": "deny", "reason": "[AGY 防撞车拦截] 禁止在代理会话中执行破坏性 Git 清盘命令，避免清空主窗口或其他子代理未提交改动。如确需操作请由用户在终端手动执行。"}`；普通 `git status`/`git diff`/`pytest`/`node --check` 全部放行 `{"decision": "allow"}`。
2. **`PostToolUse` (`write_file|edit_file`, timeout `20s`)**：
   - **会话写盘记账（G5 新增）**：若 `payload` 含非空 `conversationId` 且工具调用无 `error`，将本次写入的相对路径记录到系统临时目录下的会话状态文件（`tempfile.gettempdir()/haf_agy_touched/<ws_hash>/<conv_id>.json`），供 `Stop` 按会话精准校验（绝不写入仓库目录）。
   - `.py` 文件写盘后依次执行（合计 `<50ms`）：
     - ① `py_compile` 语法检查；
     - ② **实时 AST 代码规范检查**（仅对 `biz_center/` 非测试生产 `.py`）：
       - 禁裸 `except:`；
       - 禁使用 `cv2.imread(` / `cv2.imwrite(`（历史存量已清零，生产代码零容忍）；
       - 禁硬编码 `config/ui/` 或 `config/anchors/` 路径（除 `template_registry.py`）；
       - 禁在其他模块重复声明 `biz_center/constants.py` 的公共单点常量（`STALL_ALLOWED_SCENES`、`BASE_RESOLUTION_WH`、`VALID_INTERACT_INTENTS`、`HOTKEY_GIVE`、`HOTKEY_ATTACK`）；
       - 若修改的是 `biz_center/constants.py`：校验全量导出为 `UPPER_SNAKE_CASE`、不可变类型且数量 `≤40`（防止堆入局部常量）；
       - 校验顶级类名 `PascalCase`、函数名 `snake_case`；
     - ③ 任意一项失败即刻返回 `{"overwriteResult": "[AGY 代码规范实时拦截] ..."}`，驱动 AI 当场修复。
   - `biz_center/dashboard/*.js` 保持 `node --check`；`biz_center/config/*.yaml` 保持离线资源校验。
3. **`Stop`（timeout `15s`）**：
   - 仅当 `terminationReason == "NO_TOOL_CALL"` 且 `continuationActive` 不为 `true` 时生效；
   - **会话隔离扫描策略（G5 升级）**：
     - 若 `payload` 含非空 `conversationId`：仅读取该会话在 `PostToolUse` 中记录的 `biz_center/` 生产 `.py` 文件列表；若本会话未修改过任何此类文件（如只读 `research` 子代理、前端子代理、辅助仓子代理），**直接返回 `{}` 放行**，绝不因其他并行代理的未完成文件连坐打回；
     - 若 `payload` 不含 `conversationId`（兼容独立单测或无会话 ID 调用）：回退至 `git status --porcelain` 扫描当前工作区被修改的 `biz_center/` 生产 `.py` 文件；
   - 若待检文件存在 AST 违规项，返回 `{"decision": "continue", "reason": "[AGY 收尾门禁] 检测到以下文件违反代码规范，请先修复再结束：..."}`；全部合规（或 `continuationActive == true`）返回 `{}` 放行。

## 4. 安全与防死循环不变量

1. **防 `Stop` 钩子死循环**：`guard.py` 处理 `Stop` 时必须首先检查 `if payload.get("continuationActive"): return {}`，确保单轮最多打回一次，绝不陷入无限重试。
2. **钩子执行快且无源码副作用**：`PreToolUse` / `PostToolUse` / `Stop` 绝不私自修改用户源码文件，超时严格受 `hooks.json` 控制（10~20s）。
3. **生产代码 `cv2.imread/imwrite` 零容忍**：历史 3 处遗留调用已全部清理完成，当前对 `biz_center/` 生产代码统一强制拦截并引导使用 `biz_center.image_io`。
4. **规则预算守恒**：单条 `.agents/rules/*.md` 严格 `<8KB`，所有 `always_on` `AGENTS.md` 总计 `<20KB`，确保远低于 AGY 24KB/文件与 20K tokens 预算上限。
5. **会话状态零仓库污染（G5 新增）**：`PostToolUse` 写入的 `conversationId` 触达文件列表只能存于系统临时目录（`tempfile.gettempdir()`），自动清理 >24h 过期文件、单会话上限 200 条、任意 I/O 异常安全降级不阻断主流程。
6. **子代理运行边界（G5 新增）**：子代理严禁执行破坏性 Git 清盘命令、严禁自行重启 `:8811`/`:8765` 服务或触发实机 RDP、只跑本模块定向离线测试（全量回归由主窗口收尾执行）。

## 5. 验收清单 ↔ 离线测试映射

| 验收项 | 对应测试 |
| :--- | :--- |
| `.agents/rules/*.md` 全部存在、具备合法 AGY frontmatter（小写 `trigger` / `globs` / `description`）且单文件 `<24KB` | `tests/test_agy_governance.py::test_workspace_rules_have_valid_agy_frontmatter` |
| `.agents/workflows/*.md` 存在且结构完整 | `tests/test_agy_governance.py::test_workspace_workflows_exist` |
| `PostToolUse` 实时拦截裸 `except:`、重复公共常量、非规范类名/函数名、`constants.py` 导出可变类型/超限，对合规 `.py` 静默返回 `{}` | `tests/test_agy_governance.py::test_post_tool_use_enforces_ast_code_standards` |
| `Stop` 钩子在无 `conversationId` 时按 git 状态拦截违规且 `continuationActive: true` 强制放行 | `tests/test_agy_governance.py::test_stop_hook_blocks_violations_and_avoids_loop` |
| **[G5]** `Stop` 钩子按 `conversationId` 隔离：会话 A 写入违规 `.py` 时，只读/无关会话 B 放行 `{}`，仅会话 A 自身被拦截 | `tests/test_agy_governance.py::test_stop_hook_isolates_checks_by_conversation_id` |
| **[G5]** `PreToolUse (run_command)` 拦截 `git reset --hard` / `git checkout -- .` / `git clean -fd` 等破坏性清盘命令，放行正常命令 | `tests/test_agy_governance.py::test_pre_tool_use_blocks_destructive_git_commands` |
| **[G5]** `subagent-orchestration` Skill 与 `.agents/agents/*.md` 存在且 frontmatter 合法（实机执行 `agy agents` 验证发现） | `tests/test_agy_governance.py::test_subagent_orchestration_and_static_agents_valid` |
| **[G6]** 师门按需规则 `.agents/rules/campaign-shimen.md`、师门专职子代理 `.agents/agents/shimen-dev.md` 及两份新玩法复制模板结构合法 | `tests/test_agy_governance.py::test_shimen_campaign_rule_agent_and_templates_valid` |
| **[G7]** 全部 `trigger: glob` 规则与新玩法模板均携带 `**/` 前缀（匹配 AGY 1.5.26 绝对路径匹配器），师门规则/子代理纳入 `shimen_assistance.py`，Python/YAML 规则写入 `HitBox [x, y, w, h]` 区域化交互与数据驱动范围红线 | `tests/test_agy_governance.py::test_workspace_rules_have_valid_agy_frontmatter`、`test_shimen_campaign_rule_agent_and_templates_valid` |
| **[G7]** `guard.py` 优先解析 `HAF_PYTHON` / `D:\pyenv\venvs\haf` 执行 YAML 离线资源 `pytest`，并对 `biz_center/`、`capture_center/`、`rdp_center/`、`learning_center/`、`map_parser/` 全覆盖 `py_compile` | `tests/test_agy_governance.py::test_post_tool_use_checks_python_and_js_syntax` |
| **[G7]** `guard.py` 实时 AST 补齐 `biz_center` 两大防回潮红线（`perception/` 禁反向导入 `capabilities/campaigns`、`capabilities/` 与 `campaigns/` 禁 `time.sleep(>=1.0)`），并拦截子目录误写 `*/biz_center/data/`（保证 `twins.db` 与 `runs/` 数据源唯一纯净） | `tests/test_agy_governance.py::test_post_tool_use_enforces_ast_code_standards`、`test_pre_tool_use_blocks_forbidden_write_prefixes` |
| **[G7]** `biz_center/store/` 与 `capture_center/` 补齐 `governance_registry.json` / `AGENTS.md` / 子代理写权归属，5 个静态子代理补齐 `manage_task` 工具，旧 `.agents/workflows/*.md` 升级迁移为原生 Skills（`.md.bak` 归档保留） | `tests/test_agy_governance.py::test_hooks_json_and_registry_specs_are_valid`、`test_subagent_orchestration_and_static_agents_valid`、`test_workspace_workflows_exist` |
| 既有全套治理门禁、AST 规范测试与离线资源测试全绿 | `tests/test_agy_governance.py`、`biz_center/tests/test_code_standards.py`、`biz_center/tests/test_offline_resources.py` |

## 6. 演进状态（已落地 vs 暂缓）

- **已落地（Implemented，G1–G7）**：
  - [x] 分层 `AGENTS.md`（4 份）与 5 个 `.agents/skills/*/SKILL.md`
  - [x] `.agents/governance_registry.json` 与 `PreToolUse` 禁改/受控模块拦截 + `PostToolUse` 语法与 YAML 门禁
  - [x] `biz_center/constants.py`（31 个跨模块公共常量）与三层作用域规范 [CODING_STANDARDS.md](CODING_STANDARDS.md)
  - [x] **G1 官方模块化规则**：`.agents/rules/{python-standards,frontend-standards,config-yaml-standards,spec-first-planning}.md`
  - [x] **G2 官方可复用工作流**：`.agents/workflows/{plan-and-execute,code-standards-audit}.md`
  - [x] **G3 实时 AST `PostToolUse` + `Stop` 钩子**：`.agents/hooks.json` 与 `.agents/hooks/guard.py`
  - [x] **G4 治理测试与索引闭环**：`tests/test_agy_governance.py` 全量真子进程联调单测
  - [x] **G5.1 会话隔离 `Stop` + `run_command` 防撞车护栏**：已升级 `.agents/hooks.json` 与 `.agents/hooks/guard.py`（`PostToolUse` 临时目录记账、`Stop` 按 `conversationId` 隔离、`PreToolUse` 拦截含 `-C` 参数的破坏性 git 清盘命令）
  - [x] **G5.2 多仓与子代理编排 SOP**：已新增 `.agents/skills/subagent-orchestration/SKILL.md`（核心框架员 vs 按玩法子业务员、单/多人分层、4 仓 `inherit` 策略与 `biz_center/` `branch` 逃生舱、定向测试与 4 段回报契约）
  - [x] **G5.3 静态自定义子代理定义**：已新增 `.agents/agents/{biz-framework-dev,campaign-dev,biz-ops-dev,aux-dev}.md`，并在本机 `agy 1.5.24` 实测 `agy agents` 原生发现主/子代理配置生效（`biz-framework-dev`、`biz-ops-dev`）
  - [x] **G5.4 规则文案对齐与离线测试补全**：已对齐 `python-standards.md`（`biz_center.image_io`）与 `frontend-standards.md`（`html(...)`），补全 `tests/test_agy_governance.py` G5 真子进程单测并同步根 `AGENTS.md` 索引
  - [x] **G6.1 师门按需 `glob` 规则**：已新增 `.agents/rules/campaign-shimen.md`（平时 0 token；涵盖 `solo` 20 环、6 类子任务、待确认断点 `begin_effect/confirm_effect`、寻物回退、巡逻技能校验、停滞诊断与定向 pytest）
  - [x] **G6.2 师门专职子代理**：已新增 `.agents/agents/shimen-dev.md`（写死师门独占白名单、`solo` 模式、禁越权改底座与 4 段精简回报）
  - [x] **G6.3 新玩法标准复制模板**：已新增 `.agents/skills/subagent-orchestration/resources/{CAMPAIGN_RULE_TEMPLATE,CAMPAIGN_AGENT_TEMPLATE}.md` 并同步 `subagent-orchestration/SKILL.md` 方案 B 扩展流程
  - [x] **G6.4 治理单测与索引同步**：已补全 `tests/test_agy_governance.py` G6 校验用例、同步根 `AGENTS.md` 索引并通过全量 37 项离线验收
  - [x] **G7.1 修复 `biz_center` 按需规则 `glob` 失效、补入区域化交互红线与师门文件清单**：已为 `frontend-standards.md`、`config-yaml-standards.md`、`campaign-shimen.md` 及 `CAMPAIGN_RULE_TEMPLATE.md` 补齐 `**/` 前缀；在 `python-standards.md`、`config-yaml-standards.md` 与 `CODING_STANDARDS.md` 正式固化 `HitBox [x, y, w, h]` 区域点击与 NPC 默认周围半径 `5` 格（数据驱动可覆盖）规范；将 `shimen_assistance.py` / `test_shimen_assistance.py` 纳入师门规则与 `shimen-dev.md`，并在 `test_agy_governance.py` 增加 `**/` 硬断言
  - [x] **G7.2 修复 `haf` 虚拟环境 `pytest` 与 Hook 解释器解析**：已在 `D:\pyenv\venvs\haf` 安装 `pytest 9.2.0`；`guard.py` 跑 YAML 离线资源校验时优先解析 `HAF_PYTHON` / `D:\pyenv\venvs\haf\Scripts\python.exe`，实测通过 `d:\Python313` 触发 `guard.py` 零报错
  - [x] **G7.3 收口 `biz_center` 全目录受控边界与数据防串库**：已将 `biz_center/store/` 纳入 `governance_registry.json` 与 `biz-framework-dev` 写权，补齐 `exemptFilenames`（`REFACTOR_DESIGN.md`、`PARSER_SPEC.md`），将 `capture_center/DESIGN.md` 编入根 `AGENTS.md` 索引与 `aux-dev` 可授权目录，扩展 `py_compile` 至全辅助目录，拦截 `*/biz_center/data/` 嵌套误写并将历史脏目录 `map_parser/biz_center` 安全归档至 `archive/legacy-20261209/`
  - [x] **G7.4 实时 AST 门禁补齐 `biz_center` 核心防回潮检查 & 子代理/Skills 升级**：`guard.py` 已实时拦截 `perception/` 反向导入 `capabilities/campaigns` 及 `capabilities/`、`campaigns/` 热路径 `time.sleep(>=1.0)`；5 个 `.agents/agents/*.md` 补齐 `manage_task` 工具；旧 `.agents/workflows/*.md` 已按 AGY `1.5.26` 规范迁移为 `.agents/skills/{plan-and-execute,code-standards-audit}/SKILL.md`（原文件 `.md.bak` 归档）
  - [x] **G8 师门专项蓝图与监控基石专项蓝图双挂牌 + 全局字段词典 AST 硬门禁（2026-12-10）**：`governance_registry.json` 独立挂牌 `biz_center/campaigns/shimen/DESIGN.md`（1~15 类任务注册表、多源权重仲裁与三大底座组合架构）与 `biz_center/perception/DESIGN.md`（零 SQLite 内存/HTTP 总线、方式 A 明文样本防投毒审查、固定字距 DP 点阵字模引擎与六大监控域熟数据直出）；`test_code_standards.py` 新增 `observability/glossary.py` 142 中文键 ↔ 139 英文键双向对称与全仓中文信号键 100% 注册 AST 硬门禁
- **暂缓（Planned / 后续按需演进）**：
  - [ ] 离线训练目录 `training/` 治理与评测门禁（待后续正式启动模型训练时再接入）
  - [ ] `PreToolUse` 会话级目录租约硬锁（等同时开发 2~3 个并行玩法时按需开启）
  - [ ] 基于 `run_workflow` 的多玩法兼容性批量巡检脚本（等抓鬼 / 山河画境 / 铃铛落地后补充）
