---
description: HAF 全仓代码级规范与三层常量作用域自检工作流
---

# Code Standards Audit 工作流

用于提交前或大改动后对代码级规范（命名、三层常量作用域、I/O、性能与治理门禁）做系统性自检。

## Step 1: 检查改动清单与常量作用域

1. 运行 `git status --short` 盘点所有已修改或新增文件。
2. 逐项核对新增常量是否落在正确作用域：
   - **跨 ≥2 模块共享不变事实** → `biz_center/constants.py`（`UPPER_SNAKE_CASE: Final[...]`，不可变类型，全量 `<=40`）；
   - **仅单模块内部使用的局部常量/阈值** → 所属模块顶部 `_UPPER_SNAKE_CASE: Final[...]`；
   - **业务可变配置数据** → `biz_center/config/*.yaml`。
3. 核对变量名（单位后缀、布尔前缀）、函数名（7 类动词前缀）、类名（`PascalCase`）及无裸 `except:`、无新增 `cv2.imread`/`cv2.imwrite`。

## Step 2: 运行全套离线规范与治理门禁测试

执行以下命令并确保 100% 通过：

```powershell
python -X utf8 -m pytest -q tests/test_agy_governance.py biz_center/tests/test_code_standards.py biz_center/tests/test_offline_resources.py
```

## Step 3: 前端语法检查（若改动指挥中心前端）

若改动了 `biz_center/dashboard/*.js`，逐一确认：

```powershell
node --check biz_center/dashboard/task-progress.js
```

## Step 4: 修复与复核

若存在任意违规或测试失败，先按规范修复源码（严禁放宽测试绕过检查），重新运行 Step 2 直到全部通过后再汇报结果。
