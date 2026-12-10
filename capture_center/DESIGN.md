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
    - `http_server.py`：`HdmiHidHttpServer`、`create_hdmi_hid_server`（新增 `GET /api/machines` 标准机器列表接口，支持完整离线 HTTP 集成单测）；
    - `cli.py`（瘦身至 `<130` 行）：支持 `--config` YAML 配置与环境变量，正式运行环境统一收口至 `D:\pyenv\venvs\haf\Scripts\python.exe`（内置 `airhand==0.1.7`），摆脱 `%TEMP%` 易失路径依赖；
  - **业务适配与前端展示（`biz_center/`）**：
    - 新建标准模块 `biz_center/api/hdmi_hid_device.py`（`HdmiHidControlClient`、`HdmiHidFrameReader`、`DEFAULT_HDMI_MACHINE_ID`、`DEFAULT_HDMI_SLOT_ID`、`DEFAULT_HDMI_CAPTURE_URL`，复用持久连接池并接入零 SQLite V2 `TelemetryService`；原 `external_capture.py` 收缩为模块级透明别名兼容既有单测桩）；
    - `biz_center/dashboard/task-progress.js` DOM 属性与变量从 `data-external04-* / externalPreview` 统一规范为 `data-hdmi-* / hdmiPreview`；`task_progress.py` 退游等接口按 `dispatch_blocker(device_health())` 动态放行已就绪的 `hdmi_hid` 设备；`start-biz-capture.bat` 移除遗留的 `capture_center\biz-telemetry.sqlite3` 参数。
- **验收映射**：
  - `capture_center/tests/test_input.py`（`1024/768` 贴边矩形框点击、`precise=True` 衔接框点击纠偏、键名别名归一）
  - `capture_center/tests/test_server_and_vision.py`（NV12 同序号解码缓存、窗口锚点校验、光标定位及 `/api/health` + `/api/machines` + `/frame` + `/batch` HTTP 完整闭环）
  - `biz_center/tests/test_dashboard_shimen_control.py`（`hdmi_hid_device`、`provider="hdmi_hid"`、零 SQLite 监控兼容与键鼠就绪态动态放行）
