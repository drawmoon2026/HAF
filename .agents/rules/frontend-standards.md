---
trigger: glob
globs: "**/biz_center/dashboard/*.js, **/biz_center/dashboard/*.html, **/biz_center/dashboard/*.css"
description: HAF 指挥中心前端 JS/HTML/CSS 规范
---

# HAF 指挥中心前端代码规范

修改指挥中心前端资产前，同步遵守 [biz_center/dashboard/DESIGN.md](../../biz_center/dashboard/DESIGN.md)。

## 1. 唯一真相源目录

- **仅编辑 `biz_center/dashboard/`**；严禁编辑根目录已废弃旧副本 `dashboard/task-progress.js`、`dashboard/task-progress.css`、`dashboard/knowledge.html`（已由 `PreToolUse` Hook 硬拦截）。

## 2. 命名与声明规范

- **JavaScript**：
  - 变量与函数：`camelCase`（布尔变量 `is`/`has`/`can` 前缀，时间常量/参数带 `Ms` 或 `Sec` 后缀）；
  - 模块级常量：`UPPER_SNAKE_CASE`；构造函数/类：`PascalCase`；
  - 优先 `const`，仅重赋值时用 `let`，**禁止 `var`**。
- **HTML / CSS**：
  - CSS 类名、自定义属性（`--haf-*`）与 DOM `id` / `data-*` 属性统一 `kebab-case`。

## 3. 安全、异步与校验硬线

- **防 XSS**：动态文本优先写入 `element.textContent`；确需拼装 HTML 时必须通过统一转义函数（`html(...)`）转义外部接口返回的字符串。
- **异步防竞态**：轮询刷新或切换筛选条件时，必须使用递增请求序号或 `AbortController` 丢弃过期响应，避免旧数据覆盖新状态。
- **语法门禁**：每次修改 `.js` 文件后必须确保 `node --check` 零报错（`PostToolUse` Hook 自动校验）。
