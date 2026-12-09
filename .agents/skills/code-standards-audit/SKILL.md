---
name: code-standards-audit
description: >-
  HAF workspace-wide code standards, 3-tier constant scoping, region-hitbox compliance,
  and AGY governance self-audit runbook. Use before committing or after multi-file
  changes in biz_center.
---

# Code Standards Audit 自检剧本（`/code-standards-audit`）

用于提交前或大改动后对代码级规范（命名、三层常量作用域、区域化交互、I/O、性能与治理门禁）做系统性自检。

## Step 1: 检查改动清单与作用域边界

1. 在主仓与各嵌套子仓运行 `git status --short` 盘点所有已修改或新增文件。
2. 逐项核对新增常量是否落在正确作用域：
   - **跨 ≥2 模块共享不变事实** → `biz_center/constants.py`（`UPPER_SNAKE_CASE: Final[...]`，不可变类型，全量 `<=40`）；
   - **仅单模块内部使用的局部常量/阈值** → 所属模块顶部 `_UPPER_SNAKE_CASE: Final[...]`；
   - **业务可变配置数据** → `biz_center/config/*.yaml`（UI 按钮用 4 元矩形 `[x, y, w, h]`，NPC 范围按数据/默认半径配置驱动）。
3. 核对变量名（单位后缀、布尔前缀）、函数名（7 类动词前缀）、类名（`PascalCase`）、无裸 `except:`、无新增 `cv2.imread`/`cv2.imwrite`、热路径无 `time.sleep(>=1.0)`、`perception/` 无反向导入上层业务。

## Step 2: 运行全套离线规范与治理门禁测试

执行以下命令并确保 100% 通过：

```powershell
D:\pyenv\venvs\haf\Scripts\python.exe -X utf8 -m pytest -q tests/test_agy_governance.py biz_center/tests/test_code_standards.py biz_center/tests/test_offline_resources.py
```

## Step 3: 前端语法检查（若改动指挥中心前端）

若改动了 `biz_center/dashboard/*.js`，逐一确认：

```powershell
node --check biz_center/dashboard/task-progress.js
```

## Step 4: 修复与复核

若存在任意违规或测试失败，先按规范修复源码（严禁放宽测试绕过检查），重新运行 Step 2 直到全部通过后再汇报结果。
