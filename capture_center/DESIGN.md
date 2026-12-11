# Capture Center 控制文档

> 状态 视频直采、AirHand 蓝牙键鼠与 `hdmi_hid` 模块化已落地（实机长跑/坐标精度待验收） · 2026-12-10 · 受控目录 `capture_center/`

## 1. 定位与非目标

`capture_center` 是面向 `biz_center` 的物理采集与硬件键鼠操控后端，与现有 RDP、无影（`wuying`）路径并列。它提供两个独立服务：视频服务（HDMI 采集卡 DirectShow）向业务交付实时画面，键鼠服务（AirHand BLE HID）接收业务指令并通过蓝牙 HID 向目标设备发送输入。对外统一使用 **`hdmi_hid`** 作为通道标识（Provider，替代早期过渡期的 `external`）。录像、会话文件、音频和业务决策在本模块职责之外。

## 2. 模块边界与依赖

| 归属 | 契约 |
| --- | --- |
| `capture_center` 视频服务 | 管理设备枚举、格式协商、FFmpeg 进程、读帧、诊断计数和重连。首版使用 FFmpeg DirectShow。 |
| `capture_center` 键鼠服务 | 管理目标绑定、可配置的输入后端、键鼠指令投递及状态。按目标单独配置启用状态、后端和连接参数。具体支持的输入后端以实机链路为准。 |
| `biz_center` | 经操控层客户端接收画面、发送鼠标键盘指令及读取对应结果。设备发现、帧转换、坐标校准、连接管理及重试归操控层。 |
| 操控层适配器 | 联调时核对 `RdpCenterClient` 与无影 Gateway 的取帧和输入语义。以同一目标 ID 关联视频配置、坐标映射和独立的键鼠配置。分别报告视频与输入状态。 |
| `learning_center` | 可选消费方。将来如果需要录制外部画面，再单独设计会话和键鼠对齐。 |
| 本机 FFmpeg | 由调用方提供 `ffmpeg.exe` 的绝对路径。首版 CLI 使用 `--ffmpeg`，调用方可从自己的本地配置传入。模块禁止自动下载、安装、修改 PATH、探测临时目录或将二进制纳入 Git。 |

## 3. 接口、数据与性能

- 独立 HTTP 服务通过 `serve` 启动，首版监听本机回环地址。兼容现有客户端的 `GET /api/machines/{machine_id}/frame`，支持 `slot_id`、`format`、`quality`、`scale`；目标或槽位错误返回 404，当前帧不可用返回 503。启动时显式绑定目标和可选槽位及 ROI。业务通过既有 `--rdp-url` 指向该服务。此阶段只开放取帧和健康探测。

- 诊断入口为 `python -m capture_center.cli --ffmpeg <绝对路径> list-devices` 和 `python -m capture_center.cli --ffmpeg <绝对路径> probe --device <设备ID> --seconds 30`。设备列表返回名称和 DirectShow 标识，优先使用备用设备名消除同名歧义。试采打印输入模式、输出格式、首帧耗时、实际 FPS、帧间隔和缓冲覆盖计数。
- Python 接口拟支持设备枚举、按设备 ID 打开、限时读取最新帧和关闭。每帧包含流内序号、宽高、像素格式、完整像素字节和单调时钟的 `received_ns`。原始视频管道没有逐帧 PTS，时间戳在读完整帧时生成，供消费者计算相对会话时间；画面从信号源到达的延迟单独实测。
- `biz_center` 联调以现有取帧调用为入口。适配器处理 NV12 到业务图像格式的转换以及游戏区域坐标映射；过期、断流或映射失效的画面须显式报不可用。设备源序号和接收时间供消费者识别旧帧；动作后画面是否已反映输入仍需验证，不能仅由接收时间推断。只读视频会话可用于感知，具备可用输入通道并通过坐标校准后才开放需要键鼠的业务流程。
- 取帧与输入使用独立接口。视频接口按目标返回最新有效帧或明确的不可用状态。输入接口按目标接收鼠标移动、按键、滚轮和键盘事件，返回投递结果；投递成功仅表示输入后端已接收指令，画面反馈由业务按需观察。坐标事件使用统一的目标坐标，由输入侧映射至设备坐标。
- 键鼠首个后端拟采用蓝牙 HID。被控电脑作为 HID Host，接收已配对的键盘与鼠标报告。若使用独立 HID 桥接器，链路为 `capture_center → 桥接器控制接口 → 蓝牙 HID → 被控电脑`。桥接器型号、控制协议与配对能力确认后再定配置字段。首轮验收验证键盘按下与释放、鼠标相对移动、点击、滚轮及断线重连。若设备仅提供相对鼠标报告，绝对坐标点击依赖另行验证的光标定位与校准能力。
- 首个实机基线为 UGREEN 25854 的 1920×1080、60 FPS、MJPEG 输入，FFmpeg 解码为 NV12 后输出管道。实际输入与输出格式分别报告。调用者可以请求经验证的其他模式。FFmpeg 端使用与设备匹配的输入参数，禁止隐式改帧率或补帧，便于统计实际取到的帧。

## 4. 进程与并发不变量

- 同一设备在当前进程内由一个采集会话持有。FFmpeg 使用参数数组直接启动，标准错误持续消费并保留有限诊断，完整帧才可发布。后台持续读管道，交付队列容量为一，消费者变慢时以最新帧覆盖旧帧。
- 首帧超时、持续无完整帧及进程退出须报告状态。关闭时停止读帧并限时回收自己启动的子进程。重连仅对原设备标识进行，有限重试，切断旧帧与新会话。黑帧和占位图是否代表 HDMI 无信号需要独立识别。
- 视频与键鼠各自持有连接、队列、超时和恢复状态。按目标保持键鼠事件顺序，禁用、离线或坐标失效时明确拒绝相应输入。发送结果未知的点击或按键禁止自动重放。用画面驱动的鼠标动作在画面或坐标映射失效时暂停，由适配器报告原因。

## 5. 验收与测试映射

| 验收项 | 验证方式 |
| --- | --- |
| 显式 FFmpeg 路径、同名设备、空格路径和设备 ID | `capture_center/tests/test_video.py` 覆盖同名设备，实机覆盖显式路径和设备标识 |
| 短读重组、半帧舍弃、缓冲覆盖、时间单调 | `capture_center/tests/test_video.py` 覆盖短读与半帧，实机试采报告覆盖计数 |
| 超时、占用、关闭、原设备重连 | 离线模拟子进程；实机验证设置预览占用、拔插和重开 |
| `biz_center` 取帧兼容、坐标映射与只读会话 | 联调时验证正常帧、断流、旧帧、坐标失效和无输入通道；用现有感知入口做实机冒烟 |
| 键鼠后端按目标配置、事件顺序、投递状态及独立恢复 | 离线使用模拟输入后端；实机确认鼠标与键盘分别可用，并验证输入故障时视频可继续取帧 |
| 长跑和端到端延迟 | 同一张卡验证 30 分钟吞吐、CPU 与到达抖动；用信号源可重复画面变化测中位数和 P95。额外延迟约一帧（60 Hz 下 16.7 ms）作为待确认的参考线。 |

## 6. 演进状态

- **04 色彩基线（暂用，2026-12-09）**：UGREEN CM716 / 25854 的 DirectShow 手动控件当前为亮度 -16、对比度 142、色相 0、饱和度 150。参数实机写入并在抓帧后回读，一次 USB 拔插后读数均保留。色差证据、默认值、对照图和恢复步骤见 [04 采集色彩记录](README.md#04-采集色彩记录)。Windows 重启后的持久性待验证。

- **已验证**：本机 FFmpeg 9.1 通过 DirectShow 连续交付 1800 个完整 NV12 帧，59.87 FPS，帧间隔 P95 34.22 ms。PyAV 为第二候选，短测 59.90 FPS，P95 27.01 ms。临时 C++ Media Foundation 探针保留作对照，59.65 FPS，P95 17.58 ms。以上 P95 均为帧到达间隔。
- **已落地**：独立视频服务、设备枚举和试采。UGREEN 25854 实机试采 30 秒，59.87 FPS。现有 `RdpCenterClient` 通过 HTTP 成功读取 1024×768 的槽位 BGR 帧，错误目标和槽位返回 404。治理及采集离线测试见 `python -m pytest -q capture_center/tests tests/test_agy_governance.py`。
- **待实施**：实机标定游戏 ROI、长跑与拔插验收后迁移临时诊断职责。键鼠路线为蓝牙 HID，输入实施前确认具体设备、控制协议和坐标映射。现有探针在迁移验收前继续保留。
- **展示入口**：`biz_center` 通过既有取帧客户端读取配置的 `capture_center` 地址（本机默认 `8810`）。`8800` 与 `8765/dashboard` 将本机采集预览显示为 04 号设备，取帧沿用本机采集目标 `pc-01`。见 [展示契约](../rdp_center/ARCHITECTURE.md#外部采集画面展示)。
- **04 业务接入**：业务目标 `pc-04 / pc04-main` 与采集侧标识独立。采集健康接口提供实际目标、槽位和标定 ROI。业务侧核验当前登录身份后更新采集归属，并沿用与 03 相同的账号和任务契约。蓝牙键鼠接通前，04 发送输入的操作返回明确的能力不可用状态。

### 04 键鼠接入（实现已落地，坐标实机待验收）

- **设备绑定**：在现有本机回环 HTTP 服务内加入独立的键鼠服务。按配置将业务目标 `pc-04 / pc04-main` 映射到当前 HDMI 采集目标与槽位，并绑定 Airhand 的 USB 序列号和 04 的 BLE 配对地址。串口由序列号定位，允许 COM 号变化。每次执行前核对当前加密连接的主机。04 通过 Windows 自带 BLE HID 配对。04 实机已验证键盘和鼠标指令投递，坐标精度、轨迹和重连仍需验收。
- **接口**：沿用现有操控客户端的输入事件和目标/槽位语义。输入健康状态分别报告 BLE 连接、绑定校验和坐标校准。首批支持移动、点击、滚轮、按键和文本。点击前先执行带轨迹的移动，再发送按下与释放。返回值表示投递结果，画面产生的业务结果由调用方按原流程核验。
- **轨迹与位置估计**：将槽位坐标通过已校准的 ROI 映射为整个目标桌面坐标。复用现有 MotionEngine 的路径点和点间延时，在服务端逐点发送 Airhand 移动报告。鼠标坐标操作始终使用多点移动，包括现有调用中传入 `smooth=False` 的情况。以最近一次有效光标观测为起点，移动中用已投递的点更新估计。优先复用现有光标定位能力，实机验证 HDMI 画面能识别光标。手动接管、重连、分辨率变化、反馈失效或发送结果不明后废止估计。无法取得可信起点或校准失效时拒绝坐标操作，避免跳点或误点。
- **事件顺序和恢复**：同一目标串行执行整条轨迹与其后的点击。断线或途中失败时停止后续点和点击，清理可释放的按键和按钮状态，禁止自动重放结果未知的操作。输入故障不影响视频取帧。
- **验收**：离线模拟 Airhand 和光标观测，覆盖绑定错误主机、多点及延时顺序、ROI 映射、未知起点拒绝、途中断线不点击和视频可用。实机在 04 分别验收文字、可见轨迹、多个校准点落点、点击、滚轮、拔插重连和重新获取光标。
- **桌面使用**：本机 `start-local.bat` 绑定 HDMI 和 Airhand，可选加载桌面光标模板。无 ROI 时以完整 HDMI 帧像素为坐标；配置 ROI 后，槽位坐标按该区域映射。设备绑定与业务角色确认独立。`capture_center/tests/test_input.py` 验证轨迹、ROI 映射、主机绑定及缺失光标时拒绝。
- **师门运行器接入**：输入协议版本 2 支持同批按下与释放、悬停、边界点击、拖动、落点报告和动作后取帧。自动输入先复核游戏窗口锚点和 ROI。分支在 `capture_center/tests/test_input.py` 覆盖，04 实机可验证槽位帧和输入请求。完整师门批次仍待实机验收。

### 7. HDMI + AirHand 蓝牙键鼠工程化整理与去 `external` 语义命名契约（L2 · 已落地 2026-12-10）

- **去 `external` 全链路语义化命名规范**：
  - **通道标识（Provider）**：废除含糊的 `provider="external"`，统一命名为 **`provider="hdmi_hid"`**（展示名：`HDMI + 蓝牙键鼠`，与 `rdp`、`wuying` 并列；前端过渡期兼容识别旧值）；
  - **采集操控包（`capture_center/`）**：
    - `hdmi_video.py`：`HdmiRawFrame`、`HdmiVideoCapture`、`list_dshow_video_devices`（`video.py` 保留薄重导出兼容）；
    - `ble_dongle.py`：`AirhandBleDongle`、`BleDongleSession`（`0.1.6` 固件两位数请求 ID 循环补丁、串口长会话复用防 Reset、只读 `status()` 断连自愈、`CAPTURE_HID_TRACE` 耗时追踪）；
    - `frame_vision.py`：`HdmiFrameVision`（**按 `frame.sequence` 单帧缓存 `1920×1080 NV12 -> BGR` 解码图像**，消除同帧重复全屏转码；封装 `crop_slot`、`find_cursor`、`wait_for_cursor`、`window_matches_roi`）；
    - `ble_hid_input.py`：`BleHidInputController`、`BleHidUnavailable`、`CursorOutsideBounds`、`normalize_ble_hid_key`（修复 `1024/768` 右/下开区间端点误判越界、保留 `move(precise=True)` 收敛 `command_xy` 支持近距纠偏、补齐 X11/RDP → `airhand.KEYS` 键名归一表；`input.py` 保留薄重导出兼容）；
    - `http_server.py`：`HdmiHidHttpServer`、`create_hdmi_hid_server`（支持离线 HTTP 集成单测与单卡独立调试）；
    - `cli.py`：支持 `--config` YAML 配置与环境变量，正式运行环境统一收口至 `D:\pyenv\venvs\haf\Scripts\python.exe`（内置 `airhand==0.1.7`），摆脱 `%TEMP%` 易失路径依赖。

### 8. 方案 A 并入 `:8800` 统一设备控制面驱动层契约（L2 `Active / 已落地` · 2026-12-10）

#### 8.1 定位收敛与模块职责边界
- **定位变更**：生产链路统一收口至 `:8800`（见 [操控层架构 §8](../rdp_center/ARCHITECTURE.md#8-hdmi_hid-进程内直嵌网关架构与接口契约方案-a--l2-draft--待人工确认--2026-12-10)），`capture_center/` 收敛为 **纯 Python 硬件驱动库 + 离线硬件诊断探针 CLI**：
  - **允许**：被 `rdp_center/core/hdmi_hid.py` 在 `:8800` 进程内直接 `import` 调用；通过 `python -m capture_center.cli` 执行离线采集卡枚举（`list-devices`）、30s 帧率/抖动探针（`probe`）及单卡排障调试（`serve`）。
  - **禁止**：反向导入 `biz_center` 任何模块；在业务生产启动流中强制要求先手工启动 `:8810` 或手填 `--roi X Y 1024 768`。

#### 8.2 驱动接口扩展与返回码对齐契约
1. **运行时 `SlotSpec` 热注入（`HdmiFrameVision.configure_slot` & `BleHidInputController.configure_slot`）**：
   - `HdmiFrameVision.configure_slot(*, roi: Sequence[int] | None, anchor_spec: AnchorSpec | None = None, cursor_spec: CursorServoSpec | None = None)`：
     - 线程安全更新当前 `roi`、`anchor_spec` 与游戏光标匹配器 `MultiCursorMatcher`，无需重启 FFmpeg 采集子进程即可使 `:8800 /calibrate` 标定结果立即生效；
     - 支持 `crop_rect(frame, rect_xywh)` 任意桌面子区域裁剪，满足 `:8800` `get_frame_bgr(..., roi=...)` 与全屏取帧双重需求。
   - `BleHidInputController.configure_slot(*, roi: Sequence[int] | None)`：在 `self.lock` 保护下热更新槽位 `roi`。
2. **失败原因码与 `:8800 ClusterManager` 100% 对齐**：
   - `click_current_if_inside` 观测光标不在目标矩形框内 → 返回 `{"ok": False, "reason": "cursor_not_inside", "executed": executed}`；
   - `click_in_bounds` 微调后落点误差仍大于 `tolerance_px` → 返回 `{"ok": False, "reason": "cursor_outside_click_area", "executed": executed, "servo": servo_reports}`（与 `ClusterManager.execute_batch` 既有返回码完全一致）；
   - `move(precise=True)` / `click` / `drag` 无法定位可信光标起点或蓝牙主机未连接/未加密 → 抛出 `BleHidUnavailable`（由 `:8800` 统一映射为 `409 InputBlocked`，严禁触发客户端重放）。
3. **安全释放接口（`BleHidInputController.release_all()`）**：
   - 供 `:8800` 全局急停、开启人工接管及 WebSocket 盯屏断开时调用；若串口与 BLE 连接在线则下发全键/鼠标按键释放（离线时静默返回 `{"ok": False}`，不抛未捕获异常）。
4. **单动作与桌面级人工接管兼容**：
   - 支持 `release_all` 动作项及 `slot_id=None` 全桌面坐标点击/移动/拖拽（当配置了 `desktop_cursor_template/mask` 或光标位于游戏客户区内时完成闭环定位）。

#### 8.3 验收清单 ↔ 离线测试映射
| 验收项 | 对应离线测试 |
| :--- | :--- |
| `HdmiFrameVision.configure_slot` 与 `crop_rect` 在不重启采集流下热切换 `ROI / anchor / cursor` | `capture_center/tests/test_server_and_vision.py::test_vision_hot_reconfigure_slot_and_crop_rect` |
| `click_in_bounds` 超容差返回 `cursor_outside_click_area`、`click_current_if_inside` 框外返回 `cursor_not_inside`、`release_all` 安全释放 | `capture_center/tests/test_input.py::test_return_reason_alignment_and_release_all` |

#### 8.4 已完成里程碑（2026-12-10）
- [x] M1：完成 `frame_vision.py` 与 `ble_hid_input.py` 热标定、`crop_rect`、`release_all` 与原因码对齐，补齐上述 2 条驱动单测；
- [x] M2：配合 `rdp_center` 落地 `HdmiHidGateway`；
- [x] M3：更新 `start-biz-capture.bat` 默认连接 `http://127.0.0.1:8800`，同步 `capture_center/README.md` 运维说明。

### 9. 细粒度硬件错误码与 3×3 网格实机精度体检（L2 `Active / 已落地` · 2026-12-10）

#### 9.1 `BleHidUnavailable` 携带结构化 `reason` 与诊断上下文
- `BleHidUnavailable(message, *, reason="ble_disconnected", diagnostics=None)`：
  - `check_host` 失败 → `reason="ble_disconnected"`；
  - `find_cursor()` 为 `None` → `reason="cursor_not_found"`；
  - `move_pointer` 闭环收敛失败 → `reason="cursor_outside_target"`，并在 `diagnostics` 中携带 `{"target_xy", "observed_xy", "dx", "dy", "tolerance_px", "iters"}`；
  - 保留 `BleHidUnavailable` 继承 `RuntimeError` 与 `CursorOutsideBounds` 继承 `BleHidUnavailable` 的向后兼容性。
- **收敛容差恢复科学基准**：`BleHidInputController` 默认单点容差由实机 `3×3` 体检数据标定（默认恢复 `click=4.0px` / `drag=5.0px` / `click_in_bounds=3.0px`），**同时支持传入 `target_hitbox`（或继续使用 `click_current_if_inside`）以“实测光标已落入合法 HitBox 内”作为直接通过条件**，不再对宽大区域死抠单点像素误差。

#### 9.2 `BleHidInputController.diagnose_grid()` 3×3 精度体检与 CLI 子命令
- 新增 `BleHidInputController.diagnose_grid(slot_id=None, *, margin_px=120, tolerance_px=3.0) -> dict[str, Any]`：
  - 仅执行光标移动与视觉观测（零点击、零按键），输出 9 点 `target_xy / observed_xy / dx / dy / error_px / iters` 及统计摘要（`max_error_px`、`mean_error_px`、`bias_xy`、`suspected_mouse_acceleration`）。
- 同步在 `capture_center/cli.py` 提供 `diagnose-pointer` 离线诊断入口（也可直接由 `:8800 POST /api/machines/{id}/diagnose-pointer` 调用）。

#### 9.3 验收清单 ↔ 离线测试映射
| 验收项 | 对应离线测试 |
| :--- | :--- |
| `BleHidUnavailable` 精确区分 `ble_disconnected` / `cursor_not_found` / `cursor_outside_target` 并携带 `diagnostics` | `capture_center/tests/test_input.py::test_ble_hid_unavailable_fine_grained_reasons` |
| `diagnose_grid()` 3×3 网格无点击测量固定偏移、最大误差与疑似加速告警 | `capture_center/tests/test_input.py::test_diagnose_grid_reports_bias_and_errors` |

#### 9.4 演进状态
- **当前状态**：`Active（已落地并通过离线回归与 pc-04 实机 3×3 体检 · 2026-12-10）`

### 10. `BleHidInputController` 原生 `click_hitbox` 矩形区域验收（L2 `Active / 已落地` · 2026-12-10）
- `BleHidInputController` 支持 `action.type == "click_hitbox"` 及可选 `action.hitbox = [x, y, w, h]`：
  - 将 `hitbox` 换算为桌面像素闭开区间 `[left_px, right_px) × [top_px, bottom_px)`；
  - 闭环验收以 `left_px <= cursor_x < right_px and top_px <= cursor_y < bottom_px` 为唯一通过标准（不再以距单点 `tolerance_px` 误杀合法框内落点）；
  - 纠偏耗尽仍落出矩形框时抛出 `CursorOutsideBounds("cursor_outside_click_area", servo=[...])`。
- **验收映射**：`capture_center/tests/test_input.py::test_click_hitbox_accepts_inside_and_rejects_outside`

## 11. 实机 HDMI 光标形态与在线线性 HID 预补偿规则（2026-12-10 已落地）

- **状态**：`Active / 已落地`
- **多态光标与隐身规则（含输入栏竖形蓝色光标）**：
  - 梦幻西游指针在搜索框/文本输入栏附近会自动切换为**竖形蓝色光标（I-beam）**，在商会蓝色选中行上则与高亮背景融为一体，导致常规蓝色箭头模板起跳前 `find_cursor()` 返回 `None`。
  - **执行规则**：由于蓝牙 HID 鼠标工作在绝对坐标模式，一旦本会话已积累有效光标样本（`_hid_cal_samples` 非空），起跳前遇到竖形光标/同色隐身**不做多余的移出恢复动作**，直接绝对跳至下一个业务目标并做落点视觉核验；仅当本会话从未观测到光标时仍硬拦截 `cursor_not_found`。
- **在线线性 HID 预补偿**：
  - `BleHidInputController` 持续记录已收敛的 `(command_xy, cursor_xy)` 样本（最多 16 组按 48px 桶去重），对 X/Y 轴做最小二乘线性拟合，在首跳起点、目标点以及 `move(precise=False) -> click_current_if_inside` 链路中同步预补偿，消除硬件绝对坐标系统性偏差与右上角血蓝条越窗。
- **局部白箭头搜索窗**：带 `expected_xy` 时局部桌面白箭头搜索窗限定为 `±128px`（严禁扫全 1920×1080 桌面防任务栏/桌面图标误匹配）。
- **F5（HID 线性预补偿持久化与标定后自动热身 · L2 `Active / 已落地`）**：
  - `BleHidInputController` 支持将已学习的 `_hid_cal_samples` 按 `host_address` 持久化到运行态 JSON 缓存（重启 `:8800` 自动加载，无需冷启动），并提供无点击 3 点 `warmup_linear_compensation(slot_id)` 方法在 `:8800` `calibrate` 完成后按需热身。
  - **验收映射**：`capture_center/tests/test_input.py` 新增线性预补偿拟合、持久化重载与无点击热身单测。

## 12. 原子化框内免移直点（`prefer_inplace`）与输入框无箭头直点（L2 `Active / 已落地` · 2026-12-11）

- **状态**：`Active / 已落地`
- **`click_hitbox(..., prefer_inplace=True)` 原子化语义**：
  - 当 `action.type == "click_hitbox"` 且 `prefer_inplace=True` 时，先检测当前可信光标是否已落于目标 HitBox 矩形内：若已在框内则原地 `dongle.hold` 直点（零额外移鼠），若不在框内则无缝退化为正常 `move_pointer` + 框内闭环验收点击，**不再向外抛 `cursor_not_inside` 伪失败**。
- **输入框 / `mouse_down` 原生支持**：
  - 完整实现 `mouse_down` / `mouse_up`（沿用 `_last_command_xy` 发送 `dongle.hold`）；
  - 当 `click_hitbox` 携带 `verify_cursor=False`（仅用于文本输入框等光标会变为青色 I 形且上层以数值变化做因果核验的场景）时，按 F5 线性预补偿直达框心点击，不因青色 I 形光标报 `cursor_not_found`。
- **验收映射**：`capture_center/tests/test_input.py` 新增 `test_click_hitbox_prefer_inplace_atomic`、`test_mouse_down_uses_last_command_xy`、`test_click_hitbox_verify_cursor_false_for_input_box`。
