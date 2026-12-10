---
trigger: glob
globs: "**/*.py"
description: HAF Python 代码级规范（变量/函数命名、常量作用域分层、类型、I/O与性能红线）
---

# HAF Python 代码级硬规范

所有在 HAF 仓库中编写或修改的 Python 代码，必须同时满足本规范与 [CODING_STANDARDS.md](../../CODING_STANDARDS.md)（人类总览版）。

## 1. 变量、参数与函数命名

- **变量 / 参数 / 属性**：统一 `snake_case`；必须自解释并携带**物理单位或语义后缀**：
  - 坐标/像素/尺寸：`_px`、`_xy`、`_wh`、`_roi`、`_bbox`、`_tile`（例：`click_xy`、`roi_wh`、`role_tile`、`max_drift_px`）
  - 时间：`_sec`、`_ms`、`_ts`（例：`timeout_sec`、`poll_interval_ms`、`captured_ts`）
  - 阈值/比例：`_ratio`、`_score`、`_threshold`、`_count`（例：`match_score`、`min_match_ratio`）
  - 布尔值：强制 `is_` / `has_` / `can_` / `use_` / `should_` 前缀（例：`is_dialog_open`、`use_cell_landing`）
  - 集合/映射：复数或显式容器名（例：`nearby_npcs`、`scene_by_name`）
  - **禁止**：裸单字母（`a`/`b`/`d`/`l`/`O`；允许 `i`/`j` 极短循环、`x`/`y`/`w`/`h` 几何解包）、无语义缩写（`tmp`/`res`/`data2`/`flag`/`val`）。
- **函数 / 方法**：统一 `snake_case`，必须采用清晰动词前缀：
  - 纯查询（无副作用）：`get_` / `find_` / `locate_` / `resolve_` / `project_` / `estimate_` / `decide_`
  - 布尔判断：`is_` / `has_` / `can_`
  - 操控交互（有输入副作用）：`click_` / `open_` / `close_` / `walk_` / `interact_` / `send_` / `press_`
  - 状态与资源：`load_` / `save_` / `update_` / `record_` / `build_` / `parse_` / `format_`
- **类名**：严格 `PascalCase`（`^_?[A-Z][A-Za-z0-9]*$`），单数名词或角色名（例：`TargetInteractor`、`GameKnowledgeBase`）。

## 2. 常量 / 宏三层作用域铁律（严禁全堆一个文件）

| 层级 | 存放位置 | 命名与类型 | 适用范围 |
| :--- | :--- | :--- | :--- |
| **L1 跨模块公共常量** | `biz_center/constants.py` | `UPPER_SNAKE_CASE: Final[...]`（仅不可变字面量/`tuple`/`frozenset`） | **仅**存放 `>=2` 个模块共享且永不随配置变动的不变事实（如基准分辨率、交互意图、面板名、系统快捷键）；总量 `<=40` |
| **L2 单模块局部常量** | **各自模块文件顶部** | `_UPPER_SNAKE_CASE: Final[...]` | 仅本模块内部使用的算法阈值、ROI 尺寸、超时/重试上限；**严禁塞进 `constants.py`**，也**严禁在函数体内散落魔数** |
| **L3 业务可变数据** | `biz_center/config/*.yaml` | YAML 键值 | NPC 坐标/菜单、场景名、模板路径、物品目录、师门任务配置 |

- **单一真相源**：不得在 `biz_center/constants.py` 之外重复声明 `STALL_ALLOWED_SCENES`、`BASE_RESOLUTION_WH`、`VALID_INTERACT_INTENTS`、`HOTKEY_GIVE`、`HOTKEY_ATTACK` 等已导出公共常量，必须 `from biz_center.constants import ...`。

## 3. 类型标注、异常与返回契约

- 所有公开函数、方法与数据类必须补全参数与返回类型标注；模块顶部优先启用 `from __future__ import annotations`。
- 动作/交互类函数优先返回结构化 `dict`（含 `ok: bool`、`reason: str`）或 `dataclass` / `TypedDict`，避免靠隐式 `None` 或魔数表达失败原因。
- **严禁裸 `except:`**；必须捕获具体异常类型（如 `OSError`、`ValueError`），确需兜底时写 `except Exception as exc:` 并记录上下文日志。

## 4. Windows I/O、视觉与性能红线

- **中文路径图像 I/O**：严禁新增 `cv2.imread(...)` / `cv2.imwrite(...)`；`biz_center` 统一使用 `biz_center.image_io.read_image_bgr / write_image_bgr`（底层 `np.fromfile` + `cv2.imdecode` 与 `cv2.imencode` + `.tofile()`）。
- **视觉模板引用**：严禁硬编码 `config/ui/` 或 `config/anchors/` 文件路径（`template_registry.py` 除外）；统一走 `get_template_registry()`。
- **零热路径长盲等**：交互/监控热路径禁止 `time.sleep(>=1.0)` 盲等，必须改用 `observer.wait_for_snapshot()` 事件唤醒或小步状态轮询。
- **零无引导整图 OCR**：先做像素门控或局部 ROI 裁剪再调 OCR，严禁高频整屏 OCR。
- **监控/决策解耦**：`biz_center/perception/` 只输出纯事实快照，严禁在监控层执行点击、按键或业务策略决策，严禁反向导入 `biz_center.capabilities` 或 `biz_center.campaigns`。

## 5. 区域化交互与数据驱动红线（严禁写死单点像素）

- **区域框优先（`HitBox [x, y, w, h]` + 入框即点）**：禁止把 NPC 点击、对话框选项、背包/面板按钮、任务追踪栏超链接写死为单个像素坐标 `(px, py)` 或固定点上下微偏盲点：
  - **NPC 交互**：基于 NPC 周围有效半径（默认半径 `5` 格，后续拿到实测/导表数据后按配置数据驱动覆盖）及角色与 NPC 的相对方位，投影为 **NPC 躯干可点矩形框**；在有效半径且主视野无遮挡时直接按区域点击，禁止因未踩中单一死坐标而反复重走。
  - **对话框选项**：统一使用选项文字真实起点、长度与行高构成的矩形热区 `click_rect: [x, y, w, h]`。
  - **UI 按钮与面板页签**：统一使用控件矩形区域 `[x, y, w, h]` 进行点击与状态纹理判定，禁止靠单点上下像素硬判。
  - **任务追踪栏链接**：按高亮色连通域动态提取文字矩形框并结合手形光标入框点击，禁止写死固定行列像素偏移。

## 6. 全局字段双向词典与因果水位线红线

- **全局中英字段双向注册**：向 `progress_signal`、`response_sample`、`confirm_effect` 传入的任何中文关键字参数或 `evidence` 中文字典键，必须在 `biz_center/observability/glossary.py`（`CN_TO_EN_KEY` ↔ `EN_TO_CN_DISPLAY`）100% 双向对称注册，严禁落盘未注册野中文键。
- **因果水位线读取与防投毒**：输入动作发令后复核状态优先经 `read_causal_snapshot(..., after_ts=issued_at)` / `observer.read_after` 消费 `snap.ts >= issued_at` 的因果新帧；运行期新采字模/图标严禁直写 `biz_center/config/`，必须经 `sample_review.stage_candidate_sample` 投递 `runs/staging_samples/` 待审。
