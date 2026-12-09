---
name: plan-and-execute
description: >-
  HAF standard L2/L3 spec-first planning and execution workflow (draft DESIGN.md ->
  human confirmation -> contract-bound implementation -> offline pytest verification ->
  sync DESIGN.md status). Use when executing L2 evolutions or L3 new modules.
---

# Plan & Execute 标准闭环剧本（`/plan-and-execute`）

适用于所有 **L2 演进** 与 **L3 新建** 需求，确保代码严格按控制文档边界落地。

## Step 1: 识别受控范围与现状

1. 检查根目录 [AGENTS.md](../../../AGENTS.md) 与 [.agents/governance_registry.json](../../governance_registry.json)，定位本次改动涉及的受控目录与唯一控制文档（`DESIGN.md` / `INTERACTION_DESIGN.md` / `ARCHITECTURE.md`）。
2. 若目标模块缺少 `DESIGN.md`，先阅读 [spec-first/SKILL.md](../spec-first/SKILL.md)。
3. 只读盘点受影响的源码与现有测试，确认现状事实，严禁凭记忆猜测接口。

## Step 2: 起草或更新控制文档（Draft）

在所属模块的 `DESIGN.md` 中完整写明 6 个必备章节：
1. **定位与非目标（Scope & Non-Goals）** — 明确不做什么，防止飘逸；
2. **模块边界与目录契约** — 明确允许/禁止事项与依赖方向；
3. **接口、字段与状态契约** — 明确签名、区域框/数据驱动参数、返回结构、常量作用域分层；
4. **并发、安全与不变量** — 明确锁、防重入、失败兜底；
5. **验收清单 ↔ 离线测试映射** — 每条需求绑定具体 pytest 用例；
6. **演进状态（已落地 vs 待实施）** — 按里程碑列出待确认任务项。

## Step 3: 人工确认门禁（硬暂停）

向用户汇报控制文档链接与关键里程碑摘要，**等待用户明确回复确认（如“执行”）后再进入编码阶段**。

## Step 4: 按契约执行与编码规范校验

1. 严格按已确认里程碑顺序编码，遵守 `.agents/rules/` 中自动注入的对应规范（变量/函数命名、三层常量作用域、区域框优先禁写死单点、禁裸 `except:`、Windows 中文路径图像 I/O 等）。
2. 如触发 `PostToolUse` Hook 报错，必须当场修复后再继续下一步。

## Step 5: 离线验收与文档同步

1. 使用 `D:\pyenv\venvs\haf\Scripts\python.exe -X utf8 -m pytest` 运行对应模块的离线回归（含 `tests/test_agy_governance.py`、`biz_center/tests/test_code_standards.py`，配置变动必跑 `biz_center/tests/test_offline_resources.py`）。
2. 全部测试通过后，更新对应 `DESIGN.md` 状态为 `Active`，勾选已完成里程碑，确保无遗留违规（通过 `Stop` 门禁）。
3. 简明汇报改动文件、测试结果与验收结论。
