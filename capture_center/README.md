# Capture Center

在接有采集设备的 Windows 电脑上运行。使用已安装 HAF 依赖的 Python 环境，以及支持 DirectShow 的 FFmpeg。启动参数显式指定 FFmpeg 文件。

```powershell
$ffmpeg = 'D:\Tools\FFmpeg\bin\ffmpeg.exe'  # 替换为实际路径
python -m capture_center.cli --ffmpeg $ffmpeg list-devices
python -m capture_center.cli --ffmpeg $ffmpeg probe --device 'UGREEN 25854' --seconds 30
python -m capture_center.cli --ffmpeg $ffmpeg serve --device 'UGREEN 25854' --machine-id pc-01 --slot-id pc01-main
```

本机 04 使用 `capture_center\start-local.bat` 同时启动 HDMI 和 Airhand。通用入口为 `capture_center\start-server.bat`，通过环境变量 `CAPTURE_HID_SERIAL` 和 `CAPTURE_HID_HOST` 分别绑定 USB 序列号与已配对目标的 BLE 地址。启用时使用 `airhand==0.1.7`。桌面坐标以完整 HDMI 帧为基准，传入 ROI 后槽位坐标以该区域为基准。桌面光标可通过 `CAPTURE_CURSOR_TEMPLATE` 和 `CAPTURE_CURSOR_MASK` 配置。业务角色绑定另行执行。

名称重复时，`--device` 使用设备列表输出的 `id`。游戏只占整个采集画面的一部分时，给 `serve` 传入 `--roi X Y WIDTH HEIGHT`，使用实测的游戏区域。目标和槽位需与业务账号的配置对应。

Windows 批处理入口可以从任意工作目录启动。第一个参数为 FFmpeg 的绝对路径，后面可带四个 ROI 参数。

```powershell
.\capture_center\start-server.bat $ffmpeg
```

默认使用 `UGREEN 25854`、`pc-01`、`pc01-main` 和端口 `8810`。可在当前终端通过 `CAPTURE_DEVICE`、`CAPTURE_MACHINE_ID`、`CAPTURE_SLOT_ID` 和 `CAPTURE_PORT` 覆盖。用 `CAPTURE_PYTHON` 指定已安装 HAF 依赖的 Python 可执行文件。

正式业务入口为 `http://127.0.0.1:8765/dashboard`。在 04 号设备上点击「确认当前登录角色」，按当前画面的角色身份复用原账号任务。识别时需要通过 `--roi` 指定游戏客户区，并让完整采集画面保留游戏标题栏。

服务支持健康检查与取帧。用 Ctrl+C 关闭，释放采集设备。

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
