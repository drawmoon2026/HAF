---
trigger: glob
globs: "biz_center/config/*.yaml"
description: HAF YAML 配置与视觉资产规范
---

# HAF 配置与视觉资产规范

修改 `biz_center/config/*.yaml` 前，同步遵守 [biz_center/config/DESIGN.md](../../biz_center/config/DESIGN.md)。

## 1. 实机标定保护（不可破坏）

- **严禁覆写已有实机标定字段**：同步离线数据（如 `map_parser` catalog）时，绝对不能覆写已存在的 `stands`、`anchors`、`roi`、`template` 或 `landing_verified: true` 字段。
- **未实机验证坐标必须显式打标**：来自客户端导表（如 `client_guide`）的新增 NPC 坐标，必须标记 `landing_verified: false`，严禁伪装成已验证落脚点。

## 2. 模板与物品目录契约

- `biz_center/config/ui/` 与 `biz_center/config/anchors/` 下的所有 PNG 文件必须在 `biz_center/config/ui_templates.yaml` 中登记；模板 ID 统一 `^[a-z0-9]+(?:_[a-z0-9]+)+$`。
- `biz_center/config/items_51x51/` 下的物品图标必须严格保持 `51x51` 尺寸并在 `catalog.yaml` 中登记。
- 键名统一 `snake_case`，保留原有注释与幂等结构，禁止大面积重排导致无意义 diff。

## 3. 必跑离线校验

- 任何配置或视觉资产变更后，**必须**通过 `python -X utf8 -m pytest -q biz_center/tests/test_offline_resources.py`（`PostToolUse` Hook 也会在改写 `.yaml` 后自动触发）。
