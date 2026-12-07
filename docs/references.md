# 参考文献 — 游戏自动化方案

> 调研时间: 2026-03-15

---

## 1. 梦幻西游相关项目

### 1.1 mhxy_fz — 梦幻西游手游辅助脚本
- **地址**: https://github.com/haungwanjun/mhxy_fz
- **目标游戏**: 梦幻西游 **手游**
- **Stars**: 295+ / Forks: 137+
- **技术栈**: pywin32 + PIL + tkinter + PyInstaller
- **识别方案**: 哈希相似度匹配（汉明距离），非深度学习。截图 → 与预存图对比 → 超过阈值则判定事件发生
- **输入方式**: pywin32 SetCursorPos + mouse_event，配合随机延迟
- **实现功能**: 师门任务、帮派任务、宝图副本、抓鬼
- **核心思路**: 事件驱动而非定时点击 — "抓取对应位置的图像和已保存图像进行相似度计算，如果出现相似的情况就说明事件发生"
- **参考价值**: 哈希相似度方案简单有效，适合固定UI检测；图片资源用base64编码打包进代码

### 1.2 mhxy-escort — 梦幻西游手游 CNN+YOLO
- **地址**: https://github.com/wuliangyue/mhxy-escort
- **目标游戏**: 梦幻西游 **手游**
- **技术栈**: CNN + YOLOv5 + 孪生神经网络 + TensorFlow
- **识别方案**: "检测+比对"两阶段 — YOLOv5先定位区域 → 孪生网络做相似度判断
- **实现功能**:
  - 战斗弹窗: 识别四个角色中正面朝向的
  - 成语弹窗: 检测四个汉字并判断点击目标
  - 移动弹窗: 识别并点击目标位置
- **参考价值**: YOLOv5+孪生网络的两阶段方案值得参考；但未实现拟人模拟

### 1.3 mhxy — 梦幻西游手游 TensorFlow 弹窗识别
- **地址**: https://github.com/BestBurning/mhxy
- **目标游戏**: 梦幻西游 **手游**
- **技术栈**: TensorFlow 2.1.0 + OpenCV + kmclass驱动
- **识别方案**: 端到端深度学习模型识别弹窗，单次预测~4秒
- **输入方式**: kmclass 驱动库（硬件级键鼠模拟）
- **参考价值**: 使用硬件驱动库做输入模拟，避免被检测；但预测速度偏慢

---

## 2. 其他游戏自动化项目（架构参考）

### 2.1 ok-wuthering-waves — 鸣潮自动化（架构最佳参考）
- **地址**: https://github.com/ok-oldking/ok-wuthering-waves
- **Wiki**: https://deepwiki.com/ok-oldking/ok-wuthering-waves
- **目标游戏**: 鸣潮（Wuthering Waves）**端游**
- **技术栈**: ok-script框架 + PySide6 + YOLO v8 + PaddleOCR v4 + OpenVINO
- **架构**: 三层检测体系（业界最佳实践）
  - **L1 模板匹配**（最快）: 固定UI元素 — 按钮、对话框、关闭按钮，存储在 result.json 特征数据库
  - **L2 YOLO检测**（中等）: 动态目标 — 敌人、可交互物体，echo.onnx模型
  - **L3 OCR识别**（最慢）: 文字信息 — 任务描述、坐标、系统消息，PaddleOCR多语言支持
- **输入方式**: **PostMessage**（后台操作，不需要焦点），PyDirectInput 作为 fallback
- **后台截图**: BitBlt，支持HDR关闭验证
- **状态机**: 两种任务模型
  - OneTime Tasks: 单次执行（日常任务、副本）
  - Trigger Tasks: 持续监控（自动战斗、自动拾取）
- **参考价值**: ⭐⭐⭐ 架构最成熟，三层检测分工明确，任务状态机设计优秀。PostMessage后台输入方案在鸣潮可用但在梦幻西游不可用

### 2.2 Automated-Game-Bot — Albion Online 自动化
- **地址**: https://github.com/a-Fig/Automated-Game-Bot
- **目标游戏**: Albion Online **端游**
- **技术栈**: YOLOv11 + Python
- **识别方案**: YOLO检测游戏内物体（怪物、资源、玩家角色）
- **参考价值**: YOLOv11最新版本应用案例

### 2.3 autoclient — 手游MMORPG自动任务
- **地址**: https://github.com/mibho/autoclient
- **目标游戏**: 手游MMORPG（NoxPlayer模拟器）
- **技术栈**: OpenCV模板匹配 + adb
- **参考价值**: 模板匹配 + adb 控制模拟器方案

### 2.4 granblue-automation — 碧蓝幻想自动化
- **地址**: https://github.com/steve1316/granblue-automation-pyautogui
- **目标游戏**: Granblue Fantasy **手游**
- **技术栈**: OpenCV + PyAutoGUI + EasyOCR + TypeScript前端
- **参考价值**: 完整的工作流自动化框架，前后端分离

### 2.5 pyautogui-mmorpg-bot — 像素检测MMORPG机器人
- **地址**: https://github.com/MOrgacki/pyautogui-mmorpg-bot
- **目标游戏**: 通用MMORPG
- **技术栈**: PyAutoGUI + 像素检测
- **参考价值**: 简单的像素级检测方案

### 2.6 BotAQ — Adventure Quest自动化
- **地址**: https://github.com/winstxnhdw/BotAQ
- **目标游戏**: Adventure Quest **网页游戏**
- **技术栈**: PyAutoGUI + 模板匹配
- **参考价值**: 模板匹配做按钮识别和点击的参考

---

## 3. 技术博客与教程

- [Recursive Automation: Using AI to Train Better AI for Game Bots](https://jnesss.github.io/2025/03/23/recursive-automation.html) — AI训练AI的递归自动化方法
- [Automating basic tasks in games with OpenCV](https://www.tautvidas.com/blog/2018/02/automating-basic-tasks-in-games-with-opencv-and-python/) — OpenCV游戏自动化入门
- [How to Build a Game Bot using Template Matching](https://blog.seeb4coding.in/how-to-build-a-game-bot-using-template-matching-in-python/) — 模板匹配游戏机器人教程
- [梦幻西游辅助脚本CSDN](https://blog.csdn.net/silent_gods/article/details/89955166) — 计算机视觉方案详解
- [梦幻西游端游脚本开发全攻略](https://blog.csdn.net/weixin_bjzkc/article/details/107250462) — 端游脚本开发思路
- [OpenCV Game Bot Tutorials](https://github.com/learncodebygaming/opencv_tutorials) — LearnCodeByGaming 系列教程

---

## 4. 关键结论

### 手游 vs 端游
| 维度 | 手游方案 | 端游方案（我们的场景） |
|------|---------|---------------------|
| 截图 | adb/模拟器截图 | mss/dxcam/BitBlt |
| 输入 | adb tap/input | SendInput（需焦点） |
| 后台 | adb天然后台 | PostMessage(部分游戏)/硬件设备 |
| UI变化 | 分辨率固定 | 窗口可拖动，分辨率可变 |

### 最优技术选型（HAF项目）
1. **模板匹配**（新增）→ 固定UI：关闭按钮、确认取消、菜单图标
2. **YOLO**（已有）→ 动态目标：NPC、坐标条、地图面板、战斗状态
3. **OCR+颜色过滤**（已有）→ 文字：坐标数字、任务文本
4. **SendInput+焦点切换**（当前）→ 未来升级为硬件设备

### 所有梦幻西游相关项目均针对手游
端游（我们的场景）和手游的主要区别：
- 端游UI更复杂、分辨率更高
- 端游使用DirectInput，PostMessage无效
- 端游窗口位置不固定，需要动态校准
- 端游需要管理员权限运行SendInput
