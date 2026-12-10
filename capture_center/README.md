# Capture Center

`capture_center` 提供 HDMI DirectShow 视频采集与 AirHand 蓝牙 HID 键鼠驱动，生产环境已作为 **`provider: hdmi_hid`** 直接挂载进 `:8800` 统一设备控制面（`rdp_center`），无需再单独常驻 `:8810` 服务或手工传 `--roi`。

## 1. 正式运行入口（`:8800` 统一控制面）

1. 在宿主机设置 `HAF_FFMPEG_PATH`（或在 `rdp_center/config/machines.yaml` 的 `pc-04` 填写 `ffmpeg_path`），启动 `rdp_center`（`http://127.0.0.1:8800`）；
2. 在 `:8800` 页面找到 `04 号 · HDMI + 蓝牙键鼠 (pc-04)`，点击 **「连接」** → 打开 **「实时盯屏」** → 点击 **「定位固化」**（自动识别标题栏并固化 `1024×768` 游戏窗口 ROI 至 `machines.yaml`）；
3. 需要断开采集卡调节驱动色彩属性页时，在 `:8800` 点击 **「断开」** 即刻释放采集卡与串口；
4. 业务与任务调度入口仍为 `http://127.0.0.1:8765/dashboard`，与 `rdp`、`wuying` 设备完全同构。

## 2. 离线硬件诊断 CLI（测帧率 / 枚举采集卡 / 独立排障）

```powershell
$ffmpeg = 'D:\Tools\FFmpeg\bin\ffmpeg.exe'  # 替换为实际路径
D:\pyenv\venvs\haf\Scripts\python.exe -m capture_center.cli --ffmpeg $ffmpeg list-devices
D:\pyenv\venvs\haf\Scripts\python.exe -m capture_center.cli --ffmpeg $ffmpeg probe --device 'UGREEN 25854' --seconds 30
```

### Airhand 串口诊断

设置 `CAPTURE_HID_TRACE=1` 可记录串口请求号、命令类型、结果和应答耗时。日志写到标准错误，不记录指令参数或输入文字。本机 Airhand 0.1.6 固件实测在请求号进入三位数后丢失 `status` 应答，纯查询也可复现。该版本使用两位数请求号循环，循环长度超过协议的八条应答历史。只读状态查询可恢复连接后重试，键鼠指令仍沿用协议的结果查询机制。

## 04 采集色彩记录

2026-12-09 在 **UGREEN CM716 / 25854** 上形成当前暂用设置。Windows DirectShow 采集为 `1920×1080 @ 60 FPS`、MJPEG。调节通过采集卡驱动的 `IAMVideoProcAmp` 手动控件完成。

| 驱动控件 | 驱动默认 | 04 当前暂用 |
| --- | ---: | ---: |
| 亮度 | -11 | **-16** |
| 对比度 | 148 | **142** |
| 色相 | 0 | **0** |
| 饱和度 | 180 | **150** |

**现象与定位。** 04 的 HDMI 草地、屋顶和门环比 03 无影参考更亮或更浓。角色站到同一位置后，两边的固定场景区域已对齐。相同 MJPEG 负载走 FFmpeg 直出 BGR 与 HAF 的 NV12 → OpenCV 路径，平均亮度差约 0.94/255。主要观感差异已出现在采集卡输出的原始帧，HDMI 输出与采集卡内部处理的各自贡献尚未分离。

**选值依据。** 用 03 无影原始 PNG 作参考，比较屋顶、红墙、草地和台阶四个固定区域。在饱和度 150 下实测 13 组亮度和对比度，选用亮度 -16、对比度 142。按四块区域的 8-bit Lab 差值中位向量计算，平均距离由出厂设置的 13.60 降至 6.01。最终又抓了一张帧并回读四项参数。

**应用与恢复。** 停止 HAF 和 Windows 相机等正在使用采集卡的应用后，在 25854 的 DirectShow 视频设备属性或 `IAMVideoProcAmp` 中设置上表数值，然后重新抓帧并回读确认。FFmpeg 的 DirectShow 输入选项 `-show_video_device_dialog true` 可打开驱动属性页。需要回退时，恢复上表驱动默认值。色彩保存在设备／驱动侧，BAT 当前没有自动写入这些参数。一次 USB 拔插后四项读数均保留。Windows 重启后的持久性待验证，重启后先回读再决定是否重设。

- [无影参考、采集默认和当前校准的对比图](../biz_center/runs/adhoc/hdmi-color-probe-aligned/17-driver-calibration-comparison.png)
- [当前校准的原始采集帧](../biz_center/runs/adhoc/hdmi-color-probe-aligned/16-driver-calibrated.jpg)
- [同场景三路 PNG 对照](../biz_center/runs/adhoc/hdmi-color-probe-aligned/06-three-way.png)
