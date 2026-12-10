# HAF 工程代码规范（CODING_STANDARDS.md）

> **状态**：`Active` · **最后更新**：2026-12-07 · **适用范围**：全仓库 Python / JavaScript / YAML / 测试与工具脚本  
> **治理定位**：作为 [AGENTS.md](AGENTS.md) 索引下的工程编码硬标准，所有 AI 与人工变更必须遵守；与模块 `DESIGN.md` 边界冲突时以对应 `DESIGN.md` 专项契约为准。

---

## 1. 代码级命名规范（变量 / 函数 / 类 / 常量 / 错误码）

### 1.1 变量命名规则（`snake_case` + 单位/语义后缀强制）

| 类别 | 强制约定 | ✅ 规范示例 | ❌ 禁止示例 |
| :--- | :--- | :--- | :--- |
| 坐标与像素 | 区分游戏逻辑格与屏幕像素，强制带 `_xy` / `_px` / `_wh` / `_tiles` / `_rect` | `role_x, role_y`, `click_xy`, `offset_xy`, `sway_radius_px`, `distance_tiles`, `panel_rect` | `pos`, `pt`, `x1`, `r`, `d`（分不清格还是像素） |
| 时间与频率 | 强制带 `_sec` / `_ms` / `_ts` / `_hz` 单位后缀 | `wait_sec`, `hold_ms`, `timeout_sec`, `sent_at_ts`, `poll_hz` | `wait`, `t`, `delay`, `timeout`（分不清秒还是毫秒） |
| 比例与分数 | 强制带 `_pct` / `_ratio` / `_score` | `hp_pct`, `dark_ratio`, `match_score`, `min_score` | `hp`, `val`, `s`, `th` |
| 图像与切片 | 显式标明色彩空间或区域含义 | `frame_bgr`, `gray_crop`, `template_bgr`, `quest_mask` | `img`, `f`, `im1`, `arr` |
| 布尔标志 | 强制以 `is_ / has_ / can_ / need_ / allow_ / use_` 开头 | `is_open`, `has_battle_sidebar`, `need_f9`, `allow_local_ocr`, `use_cell_landing` | `open_flag`, `f9`, `battle`, `flag1` |
| 业务实体 ID | 统一全称，新代码禁止自创缩写 | `account_id`, `machine_id`, `slot_id`, `scene_name`, `npc_name`, `shop_id` | `aid`, `m`, `s`, `n`, `sc` |
| 集合与映射 | 复数名词或 `<k>_by_<v>` / `<k>_to_<v>` | `nearby_npcs`, `open_panels`, `menus_by_npc`, `item_to_shop` | `data`, `info`, `list1`, `dict2`, `tmp` |

### 1.2 函数与方法命名规则（`snake_case` + 动词语义分层）

函数名**第一动词必须准确表达是否有副作用**，调用方看名字就知道能不能放心在只读路径调用：

| 动词前缀 | 语义类别 | 副作用约束 | ✅ 规范示例 |
| :--- | :--- | :--- | :--- |
| `get_ / load_ / find_ / lookup_ / resolve_` | 查询 / 解析 / 匹配 | **纯只读**（可缓存，禁止发键鼠输入） | `get_npc`, `find_npc_by_static_anchor`, `resolve_npc_walkable_landing` |
| `is_ / has_ / can_ / should_` | 布尔谓词 | **纯只读**，必返回 `bool` | `is_shop_open`, `has_battle_sidebar`, `can_use_cell_landing` |
| `compute_ / project_ / estimate_ / shift_ / parse_ / normalize_` | 纯计算 / 坐标换算 / 文本解析 | **纯函数**（零 I/O、零副作用、毫秒级单测） | `project_npc_screen_point`, `estimate_camera_shift`, `shift_screen_point_by_camera` |
| `decide_ / plan_ / select_` | 纯决策 / 规划 | **纯决策**（读信息出方案，不直接发输入） | `decide_visibility_aids`, `select_safe_landing`, `plan_relay_path` |
| `wait_ / observe_ / poll_ / confirm_` | 等待与观测复核 | 只读采集/订阅监控，**禁止修改游戏输入** | `wait_for_snapshot`, `observe_live`, `confirm_position` |
| `open_ / close_ / click_ / send_ / interact_ / walk_ / execute_` | 操控与执行动作 | **有键鼠副作用**，必须返回 `{"ok": bool, ...}` | `open_minimap`, `interact`, `walk_to_zone`, `execute_letter` |
| `record_ / save_ / remember_ / sync_ / patch_` | 状态/配置持久化 | 写入 SQLite 或原子写盘 | `remember`, `record_letter_arrival`, `sync_npc_catalog` |

### 1.3 类、常量（集中宏定义）、模板 ID 与前端命名

| 对象 | 风格 | 强制约定与示例 |
| :--- | :--- | :--- |
| 类 / 异常 / 模型 | `PascalCase`（名词） | `TargetInteractor`、`ZoneNavigator`、`LiveTelemetrySnapshot`、`InputInterrupted` |
| 私有内部成员 | 单下划线前缀 `_` | `_resolve_target_point`、`_try_once`；禁止跨模块访问他模块 `_` 成员 |
| **集中常量（宏模块）** | `UPPER_SNAKE_CASE` + `Final` + 单位后缀 | 统一集中定义于 [biz_center/constants.py](biz_center/constants.py)（见下节 1.4） |
| 错误码 / 状态字符串 | `snake_case` 稳定语义码 | `start_not_walkable`、`give_panel_missing`、`npc_click_unconfirmed`；禁止用中文句子做 `if` 分支 |
| 视觉模板 ID | `^[a-z0-9]+(?:_[a-z0-9]+)+$` | `sign_changan_weapon`、`npc_anchor_fcs_puti`、`panel_bag_title`（离线门禁强校验） |
| YAML 配置键 | `snake_case` | `body_screen_offset`、`landing_verified`；坐标 `[x, y]`、区域 `[x_min, x_max, y_min, y_max]`、矩形 `[x, y, w, h]` |
| 前端 JS / CSS | JS `camelCase` + 常量 `UPPER_SNAKE_CASE`；CSS/DOM ID `kebab-case` | `renderMinimap()`、`MAX_POLL_MS`、`#role-card-list` |

### 1.4 常量作用域分层规则（严禁把所有局部魔数都堆进全局文件）

常量必须按**作用域与使用范围**严格分三层归位，全部使用 `typing.Final` 与不可变容器（`tuple` / `frozenset`）声明：

| 作用域层级 | 存放位置 | 命名风格 | 适用内容 | 禁止项 |
| :--- | :--- | :--- | :--- | :--- |
| **L1 全局公共常量** | [biz_center/constants.py](biz_center/constants.py) | `UPPER_SNAKE_CASE` | **仅放 ≥2 个跨模块共享的不变事实与协议标识**：经典版基准分辨率与格率（`BASE_RESOLUTION_WH`、`PX_PER_TILE`、`SCREEN_CENTER_XY`）、主视野通用安全边距（`PLAYFIELD_SAFE_*_PX`）、游戏世界公共规则（`STALL_ALLOWED_SCENES`）、跨层意图与面板 ID（`INTENT_*`、`PANEL_*`）、公共热键（`KEY_*`、`HOTKEY_*`） | **严禁把仅单模块使用的局部 ROI 半径、颜色门控阈值、轮询阶梯、按键时长塞进 `constants.py`**，避免全局文件膨胀耦合 |
| **L2 模块局部常量** | 各自 `.py` 文件顶部（`logger` 下方） | `_UPPER_SNAKE_CASE`（单下划线私有） | **仅本模块内部使用的算法参数与局部常量**：如 `scene_interact.py` 的 `_PICKER_*` / `_CAMERA_SETTLE_*` / `_OPEN_MINIMAP_POLL_DELAYS_SEC`、`npc_click_memory.py` 的 `_CLICK_MEMORY_SWAY_RADIUS_PX`、`shop_and_give.py` 的 `_UI_YELLOW_TEXT_*` | 禁止在函数体内部散落裸魔数；禁止跨模块直接 import 他模块的 `_` 私有常量（一旦被第 2 个模块复用再提升至 `constants.py`） |
| **L3 业务可配置数据** | `biz_center/config/*.yaml` | `snake_case` | 随地图/NPC/商店/模板变化的数据（坐标矩阵、`body_screen_offset`、`min_score`、模板路径与尺寸） | 严禁写死在 `.py` 常量里 |

```python
# ❌ 禁止 1：函数内散落裸魔数与硬编码字面量
def do_click(f, x, y, t=1):
    if sc in {"长安城", "建邺城", "长寿村", "傲来国"}: ...
    rdp.hotkey(mid, ["Alt", "g"])

# ❌ 禁止 2：把只在本模块用的局部阈值也塞进全局 biz_center/constants.py

# ✅ 规范：公共协议/世界常量从 biz_center.constants 引用；本模块局部阈值放在本文件顶部
from biz_center.constants import HOTKEY_GIVE, STALL_ALLOWED_SCENES

_LOCAL_RETRY_DELAY_SEC: Final[float] = 0.35

def send_give_click(frame_bgr: np.ndarray, click_xy: tuple[int, int], wait_sec: float = _LOCAL_RETRY_DELAY_SEC) -> dict[str, Any]:
    ...
```

> 离线 AST 静态门禁：[biz_center/tests/test_code_standards.py](biz_center/tests/test_code_standards.py) 自动校验 `constants.py` 命名/不可变性/体积上限（防局部常量泛滥）、公共常量单点定义、零裸 `except:`、以及受控模块命名规范。

---

## 2. 类型注解与接口契约（Typing & Return Contracts）

1. **统一开启延迟注解**：新增或重构的 Python 模块顶部统一使用 `from __future__ import annotations`。
2. **公共接口必带类型注解**：所有跨模块调用的函数、类方法、配置加载器必须标注参数与返回类型；避免滥用无约束 `Any` 掩盖结构错误。
3. **跨层数据结构模型化**：进程间/跨层传递的结构化状态（如 `CharacterTwin`、`LiveTelemetrySnapshot`）必须使用 `dataclass` 或 Pydantic `BaseModel`，禁止用超过 3 个元素的裸 `tuple` 跨层传参。
4. **动作结果统一字典语义**：操控与业务动作统一返回 `{"ok": bool, ...}`；失败时**必须**携带机器可判定 `reason`（`snake_case`）与最小现场证据（如 `scene`、`role_coords`、`click`），严禁静默返回 `None` 或空 `{}` 掩盖失败。
5. **参数显式化**：超过 3 个可选参数的函数，后续可选参数强制使用 keyword-only（`*`），防止调用端位置传参错位。

---

## 3. 分层边界、导入与模块组织（Layering & Imports）

1. **单向依赖红线**：
   - `perception/`（监控感知信息层）→ 仅依赖 `store/` 与底层图像/OCR；**禁止反向导入 `capabilities/` 或 `campaigns/`**，禁止发起任何键鼠操控。
   - `capabilities/`（通用能力与决策交互层）→ 可依赖 `perception/`、`store/`、`scene/`、`rdp_center.sdk`；**禁止硬编码具体玩法（如师门环号/特定门派名）**。
   - `campaigns/`（玩法状态机层）→ 通过 `GameCapabilities` 组合能力，**禁止在玩法文件内散写底层鼠标点击、局部 OCR、重名框或 `F9/Alt+H` 重复逻辑**。
2. **导入顺序**：按 `标准库 → 第三方库 → 仓库内部模块` 分组，组间空一行；仅在确需打破历史循环依赖或避免冷启动重加载时才允许函数内延迟导入。
3. **函数与文件复杂度控制**：单个核心函数原则上不超过 80~100 行、嵌套不超过 4 层；新增逻辑优先抽取纯函数（无副作用、易离线单测）再由编排函数组合。
4. **禁止魔法数字与硬编码路径**：阈值、像素偏移、坐标矩阵、图片路径全部收口到 `biz_center/config/*.yaml` 与 `TemplateRegistry`（`test_no_hardcoded_ui_template_paths_in_code` 硬门禁）。

---

## 4. 异常处理、日志与可观测性（Errors & Observability）

1. **禁止裸 `except:` 与静默吞错**：必须捕获明确异常类型；降级分支至少打 `logger.debug/warning` 并说明降级策略，严禁吞掉导致状态不一致的异常。
2. **统一日志通道**：业务模块统一使用 `logger = logging.getLogger("biz_center.<module>")`；关键动作/阶段通过 `progress_signal` / `response_sample` / `DecisionEvent` 记入结构化日志；**生产模块禁止使用 `print()` 调试输出**（CLI 工具 `main()` 除外）。
3. **敏感信息零落盘**：日志、快照与异常堆栈中禁止打印密码、Token 或宿主机敏感凭据。
4. **证据先于结论**：涉及扣款、购买、给予、交付、切图的状态更新，必须以动作后新帧或新快照证据为准，禁止“发了点击就算成功”。

---

## 5. 文件 I/O、Windows 兼容与安全（I/O & Platform Safety）

1. **UTF-8 显式编码**：所有 `open()`、`read_text()`、`write_text()` 必须显式传 `encoding="utf-8"`（读取外部日志兼容 `utf-8-sig`），禁止依赖 Windows 默认 GBK。
2. **Windows 中文路径图像安全**：**严禁直接调用 `cv2.imread(path)` 或 `cv2.imwrite(path, img)`** 处理可能含中文的路径；统一经 `np.fromfile + cv2.imdecode` / `cv2.imencode + tofile` 或 `TemplateRegistry`。
3. **原子写盘**：修改配置文件（YAML/JSON）、批次断点与产物文件统一使用临时文件 + 原子替换（`atomic_write_text`），防止中断写坏文件。
4. **路径安全**：解析配置中的相对路径时必须校验 `resolved.is_relative_to(base_dir.resolve())`，防止路径穿越；禁止向根目录 `data/`、`scratch/`、`work/`、`runs/` 散落临时文件（由 `PreToolUse` Hook 硬拦截）。
5. **本机服务调用绕过代理**：调用本机 `127.0.0.1` HTTP 服务（`:8765` / `:8800` / `:8811`）时必须显式禁用系统环境代理（`httpx.Client(trust_env=False)` / `urllib.request.ProxyHandler({})`）。

---

## 6. 性能、视觉识别与并发规范（Performance & Concurrency）

1. **禁止热路径固定 `≥1.0s` 盲等**：交互动作、开关面板、切图确认一律优先订阅常驻监控快照事件（`observer.wait_for_snapshot` / `telemetry.wait_until`），无新鲜遥测时降级短阶梯轮询（如 `0.14s ~ 0.35s`），禁止新增固定 `time.sleep(1)` 死等。
2. **先坐标数学、后局部视觉、最后小窗 OCR**：
   - 已知世界坐标先走 `<0.01ms` 四边钳位相对投影；
   - 静态锚点/历史纹理优先在预测点 `±120~140px` 局部 ROI 匹配（`<10ms`）；
   - OCR 必须有前置像素/模板门控且仅裁切目标局部小窗，**严禁无引导整图 OCR 或未开窗误跑 OCR**。
   - **区域框优先（`HitBox [x, y, w, h]`）与数据驱动标定**：NPC 身体、对话框选项（文字真实长度×高度）、背包/面板按钮、任务追踪栏高亮链接统一以**矩形可点区域 + 光标入框即点**交互，严禁写死单像素死点或固定点上下像素偏移；NPC 周围可交互范围默认按半径 `5` 格配置驱动（后续有实测/导表数据时按数据覆盖）。
3. **并发与锁纪律**：
   - 共享缓存（模板缓存、SQLite WAL、OCR 单例）须有轻量锁保护；
   - **禁止持锁执行网络请求、长耗时磁盘 I/O 或 `time.sleep`**；
   - OCR 推理限制 ONNX 线程数（`intra_op_num_threads=2, allow_spinning=0`），避免后台遥测与前台任务抢核导致延迟抖动。
4. **会话与时效强校验**：消费遥测快照必须校验 `(account_id, machine_id, slot_id, tab_index)` 与时间戳 `snap.ts >= action_started_at`。

---

## 7. 前端 Dashboard（JS / HTML / CSS）规范

1. **唯一编辑目录**：统一编辑 `biz_center/dashboard/`，禁止修改根目录旧 `dashboard/` 废弃副本（`PreToolUse` 硬拦截）。
2. **防 XSS 与防竞态**：展示动态文本优先 `textContent` 或显式 HTML 转义；异步拉取地图/角色详情时必须绑定请求序号或角色 ID，丢弃过期乱序回包。
3. **语法门禁**：每次修改 `biz_center/dashboard/*.js` 均须通过 `node --check`（由 `PostToolUse` 自动校验）。

---

## 8. 配置与视觉资产规范

1. **来源与核验分离**：实机已标定字段（`dialog_stands`、`approach_stands`、`static_anchor`、`body_screen_offset`、`fixed_screen_xy`）严禁被离线脚本覆盖；客户端帮助/离线解析导入的参考坐标必须标记 `coord_source: client_guide` 与 `landing_verified: false`。
2. **视觉资产全登记**：`biz_center/config/ui/` 与 `anchors/` 下全部 PNG 必须在 `ui_templates.yaml` 登记（含 `desc` 与 `expected_size`），零孤儿图；物品格图遵循 `51×51 + catalog.yaml` 统一标准。
3. **离线体检必绿**：凡改动 `biz_center/config/` 下任意 YAML 或图片，必须通过 `biz_center/tests/test_offline_resources.py`。

---

## 9. 测试与交付规范（Testing & Delivery）

1. **命名与结构**：单测命名为 `test_<模块或场景>_<预期行为>`，遵循 Arrange / Act / Assert，断言具体字段与原因码而非笼统 `assert res`。
2. **纯离线与隔离**：单元测试不得依赖实时游戏窗口、外网或宿主机正式数据库；持久化测试统一使用 pytest `tmp_path`；涉及轮询/超时的单测必须 mock `time.sleep` / `time.monotonic`，确保单测毫秒级完成。
3. **同步闭环与无测试不交付**：完成 L2/L3 改动后必须同步更新对应 `DESIGN.md` 第 6 节状态，并跑通全部相关离线回归测试后才可汇报完成；严禁跳过或弱化既有断言来凑绿灯。
4. **全局中英字段词典闭环（`biz_center/observability/glossary.py`）**：所有传给 `progress_signal`、`response_sample`、`confirm_effect` 的中文信号键或 `evidence` 中文键，必须在 `glossary.py` 完成 `CN_TO_EN_KEY` ↔ `EN_TO_CN_DISPLAY` 100% 双向注册（由 `biz_center/tests/test_code_standards.py` AST 硬门禁强制校验）。
5. **监控零 SQLite、因果水位线与样本防投毒**：监控实时快照走 `MemoryTelemetryBus` 与 `:8811` 内存接口（不再每帧写 SQLite）；动作后状态确认统一校验 `snap.ts >= issued_at`（`read_causal_snapshot`）；冷启动新采字模/图标只准落入 `biz_center/runs/staging_samples/` 经 `sample_review.py --approve` 审核晋升至 `biz_center/config/{glyphs,icons}/`。
