---
name: command-center
description: >-
  Runbook for modifying HAF Command Center (biz_center/dashboard/, biz_center/api/,
  biz_center/control.py, master/server.py dashboard mounts). Use whenever fixing,
  auditing, or extending the dashboard UI, progress APIs, dispatch queue, or minimap views.
---

# 指挥中心研发 SOP

## 改前必读

1. 先读 [biz_center/dashboard/DESIGN.md](../../../biz_center/dashboard/DESIGN.md) 与 [biz_center/dashboard/AGENTS.md](../../../biz_center/dashboard/AGENTS.md)。
2. 核对改动级别（L1 直接修；涉及新增 API、WS 字段、缓存/Origin 策略、只读小地图属 L2，需先确认 `DESIGN.md`）。

## 实施检查清单

1. **静态资源**：只编辑 `biz_center/dashboard/`，禁止触碰根 `dashboard/task-progress.*` 与 `dashboard/knowledge.html`。
2. **后端安全与并发**：
   - 写操作统一走 `_check_origin(request)` + `dispatch.command_lock`；
   - 文件路由必须 `resolve()` + `is_relative_to()`；
   - 高频读接口不得无缓存穿透 `8800`，SQLite 统一设置 `timeout` 与 WAL。
3. **前端健壮性**：
   - 所有动态文本经 `html(...)` 转义或纯 DOM API；
   - `fetch` 响应解析兼容非 JSON 错误体（避免 502/500 抛 `SyntaxError`）；
   - 异步图片/数据请求必须带请求版本号防乱序覆盖。

## 改后必跑验证

```powershell
node --check biz_center/dashboard/task-progress.js
python -m pytest -q biz_center/tests/test_dashboard_shimen_control.py tests/test_biz_dashboard_mount.py tests/test_agy_governance.py
```
