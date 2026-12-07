---
name: spec-first
description: >-
  Enforce spec-driven development in HAF. Use when starting a new module or feature,
  changing cross-layer API/WebSocket/state contracts (L2/L3), or when a protected module
  lacks an initialized DESIGN.md before writing implementation code.
---

# HAF Spec-First Governance SOP（设计先行标准剧本）

本技能确保任何中大型变更或新模块在动代码前先完成**边界、契约、不变量与验收映射**的定义，防止 AI 飘逸或越界改动。

## 触发判定（先定级再行动）

1. **L1 微调**：明确 Bug 修复、文案/错误码补全、补充测试，不改边界与接口契约 → 核对现有 `DESIGN.md` 后直接改代码并跑测试。
2. **L2 演进**：修改接口字段、缓存/节流预算、并发锁、跨层数据流 → 先更新模块 `DESIGN.md` 并请用户确认，再写实现。
3. **L3 新建 / 缺失方案**：新建子系统或目标受控目录无 `DESIGN.md` → **必须先生成初始化 `DESIGN.md` 并获用户明确确认，严禁直接写业务实现代码**。

## 执行步骤

1. **检查登记表**：阅读仓库根 [governance_registry.json](../../governance_registry.json) 与目标目录现有 `DESIGN.md` / `ARCHITECTURE.md`。
2. **明确边界与取舍**：若需求存在关键未决设计（权限、缓存策略、失败语义、跨模块归属），先简明提问或建议用户运行 `/grill-me` 拉齐，不要自行猜测。
3. **按标准模板起草控制文档**：严格按 [DESIGN_TEMPLATE.md](./resources/DESIGN_TEMPLATE.md) 生成 6 段精简契约（控制在 1–2 页，只写硬约束，不写冗长散文）：
   - 1. 定位与非目标（Non-Goals）
   - 2. 模块边界与依赖红线
   - 3. 接口、数据与性能契约
   - 4. 安全与并发不变量
   - 5. 验收清单 ↔ 离线测试映射
   - 6. 演进状态（已落地 / 待确认 / 待实施）
4. **停下来等待确认**：向用户呈交 `DESIGN.md` 链接与关键决策点，待用户拍板后再进入代码实施阶段。
5. **同步收尾**：代码与对应测试全部绿灯后，把 `DESIGN.md` 第 6 节对应条目从「待实施」更新为「已落地」并标注测试文件。
