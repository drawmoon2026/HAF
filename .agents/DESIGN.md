# HAF Google AGY 官方治理体系控制文档（.agents/DESIGN.md）

> **状态**：`Active（已落地并全量验收）` · **最后更新**：2026-12-07 · **受控目录**：`.agents/`、`AGENTS.md`、`CODING_STANDARDS.md`

## 1. 定位与非目标（Scope & Non-Goals）

- **定位**：严格按照 **Google Antigravity (AGY) 官方规范**（`Rules` / `Skills` / `Workflows` / `Hooks`）重构 HAF 工作区 AI 治理体系，实现「**改什么文件自动注入什么代码规范（`trigger: glob`）、每次写盘实时 AST 拦截纠偏（`PostToolUse`）、交付前自动拦截违规交差（`Stop`）、复杂改动强制先写规划文档（`Workflows`）**」的确定性工程闭环。
- **明确非目标（严禁越界）**：
  - 不改动任何游戏业务运行时逻辑（`biz_center/perception/`、`capabilities/`、`campaigns/` 等业务行为在本规划内保持零功能变更）。
  - 不强依赖未安装的第三方外部工具（如 `ruff` / `flake8`）：默认基于 Python 标准库 `ast` 实现 `<30ms` 零依赖实时检查；仅当系统 `PATH` 已装 `ruff` 时作为可选增强，绝不因缺包阻断开发。
  - 不突破 AGY 官方上下文预算（单规则文件 `<24,000` 字节，全库 `always_on` 规则合计 `<20,000` tokens）。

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
    │   └── guard.py                       # 确定性门禁脚本（语法 + AST 代码规范 + Stop 收尾校验）
    ├── rules/                             # ★ AGY 官方模块化规则（按 trigger 自动注入上下文）
    │   ├── python-standards.md            # trigger: glob (globs: "**/*.py") — 命名/作用域常量/I/O/性能
    │   ├── frontend-standards.md          # trigger: glob (globs: "biz_center/dashboard/*.js, ...")
    │   ├── config-yaml-standards.md       # trigger: glob (globs: "biz_center/config/*.yaml")
    │   └── spec-first-planning.md         # trigger: model_decision — L2/L3 改动先写规划文档再执行
    ├── skills/                            # ★ AGY 官方按需技能剧本（Progressive Disclosure）
    │   ├── spec-first/SKILL.md
    │   ├── biz-interaction/SKILL.md
    │   ├── command-center/SKILL.md
    │   └── learning-center/SKILL.md
    └── workflows/                         # ★ AGY 官方可复用工作流模板
        ├── plan-and-execute.md            # 先规划文档 → 人工确认 → 执行 → 离线验收闭环
        └── code-standards-audit.md        # 全仓代码规范与作用域常量自检流程
```

| 维度 | 允许 | 禁止 |
| :--- | :--- | :--- |
| **规则注入** | 按文件类型写入 `.agents/rules/*.md` 并配置合法小写 `trigger` frontmatter（`glob` / `model_decision` / `always_on` / `manual`） | 禁止把几千字代码细则全塞进常驻 `AGENTS.md`；禁止使用非官方 camelCase 键（如 `alwaysOn`，AGY 会静默丢弃） |
| **常量作用域** | 跨 ≥2 模块共享不变事实放 `biz_center/constants.py`；仅单模块使用的局部阈值放该模块顶部 `_UPPER_SNAKE_CASE`；业务可变数据放 `config/*.yaml` | 禁止把单模块局部调参塞进 `biz_center/constants.py`；禁止函数内散落魔数 |
| **Hook 门禁** | 通过 `.agents/hooks/guard.py` 统一处理 `PreToolUse` / `PostToolUse` / `Stop`，严格输出官方 camelCase JSON | 禁止 Hook 产生超过 `timeout` 的长阻塞；禁止 `Stop` 钩子忽略 `continuationActive` 导致死循环 |

## 3. 接口、Frontmatter 与 Hook 契约

### 3.1 `.agents/rules/*.md` Frontmatter 契约（遵循 AGY `rules.md`）
- **`python-standards.md`**：`trigger: glob`、`globs: "**/*.py"`、`description: "HAF Python 代码级规范（变量/函数命名、常量作用域分层、类型、I/O与性能红线）"`；
  - 内容精简控制在 `3~5KB`：涵盖变量单位后缀、函数 7 类动词前缀、三层常量作用域（`constants.py` vs 模块顶部 `_UPPER_SNAKE_CASE` vs `config/*.yaml`）、禁裸 `except:`、禁中文 `cv2.imread/imwrite`、禁热路径 `sleep(>=1.0)`、禁无引导整图 OCR。
- **`frontend-standards.md`**：`trigger: glob`、`globs: "biz_center/dashboard/*.js, biz_center/dashboard/*.html, biz_center/dashboard/*.css"`、`description: "HAF 指挥中心前端 JS/HTML/CSS 规范"`。
- **`config-yaml-standards.md`**：`trigger: glob`、`globs: "biz_center/config/*.yaml"`、`description: "HAF YAML 配置与视觉资产规范"`。
- **`spec-first-planning.md`**：`trigger: model_decision`、`description: "当新增模块、重构公共接口或调整跨层架构(L2/L3)时，强制先起草规划文档并经人工确认再写代码"`。

### 3.2 `.agents/hooks.json` 与 `guard.py` 契约（遵循 AGY `hooks.md`）
1. **`PreToolUse` (`write_file|edit_file`, timeout `10s`)**：保持现有 3 重拦截（废弃旧副本、禁写目录前缀、缺 `DESIGN.md` 或缺必备章节的受控模块）。
2. **`PostToolUse` (`write_file|edit_file`, timeout `20s`)**：
   - `.py` 文件写盘后依次执行（合计 `<50ms`）：
     - ① `py_compile` 语法检查；
     - ② **实时 AST 代码规范检查**（仅对 `biz_center/` 非测试生产 `.py`）：
       - 禁裸 `except:`；
       - 禁新增 `cv2.imread(` / `cv2.imwrite(`（存量 3 处历史调用待清理前记录基线白名单，新增零容忍）；
       - 禁硬编码 `config/ui/` 或 `config/anchors/` 路径（除 `template_registry.py`）；
       - 禁在其他模块重复声明 `biz_center/constants.py` 的公共单点常量（`STALL_ALLOWED_SCENES`、`BASE_RESOLUTION_WH`、`VALID_INTERACT_INTENTS`、`HOTKEY_GIVE`、`HOTKEY_ATTACK`）；
       - 若修改的是 `biz_center/constants.py`：校验全量导出为 `UPPER_SNAKE_CASE`、不可变类型且数量 `≤40`（防止堆入局部常量）；
       - 校验顶级类名 `PascalCase`、函数名 `snake_case`；
     - ③ 任意一项失败即刻返回 `{"overwriteResult": "[AGY 代码规范实时拦截] ..."}`，驱动 AI 当场修复。
   - `biz_center/dashboard/*.js` 保持 `node --check`；`biz_center/config/*.yaml` 保持离线资源校验。
3. **`Stop`（timeout `15s`）**：
   - 仅当 `terminationReason == "NO_TOOL_CALL"` 且 `continuationActive` 不为 `true` 时生效；
   - 通过 `git status --porcelain` 检查当前工作区被修改的 `biz_center/` 生产 `.py` 文件，快速跑一遍 AST 代码规范检查（`<80ms`）；
   - 若存在违规项，返回 `{"decision": "continue", "reason": "[AGY 收尾门禁] 检测到以下文件违反代码规范，请先修复再结束：..."}`；全部合规（或无 `.py` 修改、或 `continuationActive == true`）返回 `{}` 放行。

## 4. 安全与防死循环不变量

1. **防 `Stop` 钩子死循环**：`guard.py` 处理 `Stop` 时必须首先检查 `if payload.get("continuationActive"): return {}`，确保单轮最多打回一次，绝不陷入无限重试。
2. **钩子执行快且无副作用**：`PreToolUse` / `PostToolUse` / `Stop` 全部只读检查，绝不私自修改用户源码文件，超时严格受 `hooks.json` 控制（10~20s）。
3. **存量与增量分离**：对历史遗留的个别 `cv2.imread`（`shimen.py` / `buff_and_items.py` / `snapshots.py`）先做精准基线豁免或在独立 L1 任务清理，避免误伤无关历史文件编辑。
4. **规则预算守恒**：单条 `.agents/rules/*.md` 严格 `<8KB`，所有 `always_on` `AGENTS.md` 总计 `<20KB`，确保远低于 AGY 24KB/文件与 20K tokens 预算上限。

## 5. 验收清单 ↔ 离线测试映射

| 验收项 | 对应测试 |
| :--- | :--- |
| `.agents/rules/*.md` 全部存在、具备合法 AGY frontmatter（小写 `trigger` / `globs` / `description`）且单文件 `<24KB` | `tests/test_agy_governance.py::test_workspace_rules_have_valid_agy_frontmatter` |
| `.agents/workflows/*.md` 存在且结构完整 | `tests/test_agy_governance.py::test_workspace_workflows_exist` |
| `PostToolUse` 实时拦截裸 `except:`、重复公共常量、非规范类名/函数名、`constants.py` 导出可变类型/超限，对合规 `.py` 静默返回 `{}` | `tests/test_agy_governance.py::test_post_tool_use_enforces_ast_code_standards` |
| `Stop` 钩子在存在违规修改时返回 `decision: "continue"`，且当 `continuationActive: true` 时强制放行不死循环 | `tests/test_agy_governance.py::test_stop_hook_blocks_violations_and_avoids_loop` |
| 既有全套治理门禁、AST 规范测试与离线资源测试全绿 | `tests/test_agy_governance.py`、`biz_center/tests/test_code_standards.py`、`biz_center/tests/test_offline_resources.py` |

## 6. 演进状态（已落地 vs 待实施）

- **已落地（Implemented）**：
  - [x] 分层 `AGENTS.md`（4 份）与 4 个 `.agents/skills/*/SKILL.md`
  - [x] `.agents/governance_registry.json` 与 `PreToolUse` 禁改/受控模块拦截 + `PostToolUse` 语法与 YAML 门禁
  - [x] `biz_center/constants.py`（31 个跨模块公共常量）与三层作用域规范 [CODING_STANDARDS.md](CODING_STANDARDS.md)
  - [x] **G1 官方模块化规则**：已创建 `.agents/rules/{python-standards,frontend-standards,config-yaml-standards,spec-first-planning}.md`（按官方 `trigger: glob` / `model_decision` 自动注入）
  - [x] **G2 官方可复用工作流**：已创建 `.agents/workflows/{plan-and-execute,code-standards-audit}.md`
  - [x] **G3 实时 AST `PostToolUse` + `Stop` 钩子**：已升级 `.agents/hooks.json` 与 `.agents/hooks/guard.py`，接入零依赖 AST 代码规范实时检查与防死循环 `Stop` 门禁
  - [x] **G4 治理测试与索引闭环**：已在 `tests/test_agy_governance.py` 补全全部真子进程联调单测，更新根 `AGENTS.md` 索引并同步本文档为 `Active`
- **待实施（Planned）**：
  - （当前阶段无遗留待办；后续可在独立 L1 任务中清理 3 处历史遗留 `cv2.imread`/`cv2.imwrite` 基线白名单）
