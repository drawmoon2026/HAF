---
name: learning-center
description: >-
  Runbook for modifying, recording, validating, or consuming HAF learning_center
  (host-side Wuying Cloud screen + input recorder, OUTPUT_SPEC schema_version=1,
  timeline digest, and downstream dataset loaders).
---

# 学习与示教素材中心 SOP（`learning_center`）

## 改前必读

1. 阅读 [learning_center/DESIGN.md](../../../learning_center/DESIGN.md)、[learning_center/AGENTS.md](../../../learning_center/AGENTS.md) 与 [learning_center/OUTPUT_SPEC.md](../../../learning_center/OUTPUT_SPEC.md)。
2. 判定变更级别：
   - **L1 微调**：Bug 修复、HTML 展示优化、补充测试、不改输出字段或坐标语义 → 直接实施并跑测试。
   - **L2 演进**：修改 `schema.py` 字段/坐标系/帧索引契约、增减热键或采集架构 → 先更新 `DESIGN.md` 与 `OUTPUT_SPEC.md` 获人工确认后再改代码。

## 实施检查清单

1. **宿主机隔离**：禁止向无影云内部部署代码，禁止向无影窗口注入输入，禁止读写 `biz_center/` 运行态。
2. **Hook 安全**：低级键鼠 Hook 回调严格 `< 1ms`（只入队 `SimpleQueue` + `CallNextHookEx`），禁止在回调内做文件/图像 I/O。
3. **路径与 HTML 安全**：资源解析统一走 `resolve()` + `is_relative_to()`；`timeline.html` 所有动态文本必须经 `html.escape()` 转义；PNG 落盘走 `cv2.imencode` + `Path.write_bytes` 兼容中文路径。
4. **输出契约零漂移**：凡修改 `learning_center/schema.py`，必须运行 `python -m learning_center.recorder.cli export-schema` 刷新 `learning_center/schemas/*.schema.json`。

## 常用操作与交付验证

```powershell
# 录制与核验
python -m learning_center.recorder.cli list-windows
python -m learning_center.recorder.cli record --task <任务标签>
python -m learning_center.recorder.cli validate learning_center/sessions/<session_id>
python -m learning_center.recorder.cli digest learning_center/sessions/<session_id>
python -m learning_center.recorder.cli parse learning_center/sessions/<session_id>
python -m learning_center.recorder.cli validate-parsed learning_center/sessions/<session_id>

# 交付前必跑离线门禁
python -m pytest -q learning_center/tests tests/test_agy_governance.py
```
