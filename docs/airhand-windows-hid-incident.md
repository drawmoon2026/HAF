# AirHand 在 Windows 上配对后报驱动程序错误

2026-12-09 在联想 LOQ 15IAX9（83GS）开发笔记本修复，约 13:40（UTC+8）恢复输入。

## 现象和原因

AirHand 插在另一台电脑上，通过 BLE 向笔记本发送键鼠输入。手机端已通过实际输入测试。Windows 多次完成配对后，AirHand 的 BLE HID 设备启动失败，设备管理器报代码 10，问题状态为 `0xC000009C`。本机的 Lenovo 虚拟 HID 设备也出现了同一状态。

UMDF 事件 2007 报告 `0x80070005`。Process Monitor 捕获到运行在 `LOCAL SERVICE` 下的 `WUDFHost.exe` 成功读取 `HidOverGatt` 驱动文件，但随后打开 `C:\` 根目录失败。驱动宿主请求列出根目录并同步访问，定制的根目录访问控制列表缺少用户模式驱动所需的权限。补齐权限后，启动同一个 HID 设备立即成功。是谁或哪个程序设置了原有权限尚未确认。 [微软 UMDF 访问控制文档](https://learn.microsoft.com/en-us/windows-hardware/drivers/wdf/controlling-device-access)

## 修复和验证

1. 备份 `C:\` 根目录原有访问控制列表。
2. 仅在 `C:\` 根目录为 `NT AUTHORITY\USER MODE DRIVERS`（`S-1-5-84-0-0-0-0-0`）补充列出目录和同步访问权限（`RD,S`）。验证新增规则没有继承标记，原有权限条目和所有者保持原样。 [微软 icacls 文档](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/icacls)
3. 以管理员权限启动 `WUDFRd` 和 `mshidumdf`，随后重启 AirHand 的 BLE HID 设备。Windows 确认 AirHand 已配对并连接，HID 设备状态为 `OK`，键盘与鼠标子设备启动成功。
4. 用户从插有 AirHand 的电脑向笔记本发送 `haf-test-04`，确认实际输入成功。

## 修复验证版本

| 项目 | 现场版本 |
| --- | --- |
| Windows | Windows 11 家庭版 25H2，内部版本 `26200.9974` |
| Windows BLE HID 驱动 | `hidbthle.inf`，`10.0.26100.9818` |
| Realtek 蓝牙适配器驱动 | `18.4032.0.3007` |
| AirHand 固件 | 使用设备原有固件，版本号未读取 |

这次修复在上述系统和驱动版本上通过，是笔记本的权限配置修复。现场驱动与固件未换版。
