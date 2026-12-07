# Humanoid Agent Framework (HAF) — 项目规范（历史归档）

> **⚠️ 治理入口提示**：本文件为早期 Phase 1~5（2026-03-15，YOLO/Claude Vision 阶段）的历史记录归档，**不再作为现行开发规范**。  
> 当前唯一现行 AGY 治理纲领与各模块控制文档索引请一律查阅根目录 [AGENTS.md](AGENTS.md)。

业务中心维护遵循[代码规则](biz_center/AGENTS.md)、[监控与交互控制文档](biz_center/INTERACTION_DESIGN.md)和[游戏逻辑规则](biz_center/GAME_RULES.md)。

> 最后更新: 2026-03-15
> 当前状态: Phase 1~5 全部完成，梦幻西游导航模型首轮训练完成(mAP50=0.93)

---

## 项目定位

基于视觉识别的游戏自动化平台。纯图像流驱动，不注入进程、不读内存。
支持 1 个主控服务端管理多台 Agent 节点，集成 AI 决策、人工审核、任务编排与训练数据闭环。

---

## 完成状态总览

| Phase | 内容 | 状态 |
|-------|------|------|
| Phase 1 | 单机闭环（感知→决策→执行） | ✅ 已完成并测试通过 |
| Phase 2 | 主控服务器 + 多机 WebSocket | ✅ 已完成并测试通过 |
| Phase 3 | Dashboard 实时监控 + 人工审核 | ✅ 已完成并测试通过 |
| Phase 4 | Claude AI 接入 + 训练数据闭环 | ✅ 已完成并测试通过 |
| 游戏模型 | YOLO 训练工具链 | ✅ 工具已就绪，等待真实游戏数据 |
| Phase 5 | 运营能力（告警/故障恢复/疲劳模型/误操作注入/容器化） | ✅ 已完成并测试通过 |
| 梦幻西游 | 游戏配置 + 3 大任务模块 + 18 个 Action | 🔧 导航模型已训练(mAP50=0.93) |
| Dashboard | 训练数据管理标签页 | ✅ 已完成 |

---

## 架构总览

```
[Dashboard: dashboard/index.html]
         ↕ WebSocket /dash/ws
[Master Server: master/server.py :8765]
    ├── AlertManager      告警（钉钉/企微/邮件/Webhook）
    ├── RecoveryManager   故障检测与自动恢复
    ├── ReviewQueue       人工审核队列
    ├── TaskScheduler     任务分配
    ├── DataCollector     训练数据收集
    └── AgentManager      连接/心跳/状态
         ↕ WebSocket /ws/{agent_id}
  ┌──────┬──────┬──────┬──────┐
Agent01 Agent02 Agent03 Agent04
  ├── FatigueModel    疲劳/休息节奏
  ├── ErrorModel      误操作注入
  ├── DelayManager    泊松分布延迟（含疲劳放大）
  └── Win32InputDriver 鼠标/键盘（含误操作注入）
         ↕ HTTP
[Claude Vision API: agent/ai_client.py]
         ↓ 审核记录自动保存
[SQLite: training/data/interventions.db]
[SQLite: skill_library/skills.db]
```

---

## 实际项目文件结构

```
HAF/
├── CLAUDE.md                        # 本文件（项目规范与进度）
├── requirements.txt
├── Dockerfile                       # ✅ Phase 5: Python 3.11-slim 镜像
├── docker-compose.yml               # ✅ Phase 5: master 容器化部署
│
├── shared/                          # ✅ Agent 与 Master 共用
│   ├── models.py                    # 所有 Pydantic 数据模型
│   ├── protocol.py                  # WebSocket 消息格式
│   └── config_loader.py             # YAML 配置加载
│
├── agent/                           # ✅ 部署到每台 Windows PC
│   ├── main.py                      # 启动入口: python -m agent.main
│   ├── calibrator.py                # 窗口自校准
│   ├── ai_client.py                 # Claude Vision API（suggest/analyze/generate_skill）
│   ├── master_client.py             # WebSocket 连接主控 + review_callback
│   ├── perception/
│   │   ├── capture.py               # dxcam(优先)/mss 屏幕采集
│   │   └── detector.py              # YOLOv8 推理
│   ├── logic/
│   │   ├── bezier.py                # 贝塞尔路径生成（只生成点列表）
│   │   ├── delay.py                 # 泊松分布延迟 + FatigueModel 放大
│   │   ├── fatigue.py               # ✅ Phase 5: 疲劳/会话节奏模型
│   │   └── error_model.py           # ✅ Phase 5: 误操作注入（5种类型）
│   ├── execution/
│   │   └── input_driver.py          # Win32 SendInput + ErrorModel 注入
│   └── decision/
│       ├── task_runner.py           # 核心执行器（重试/审核/迭代提示）
│       └── mhxy_actions.py          # 🔧 梦幻西游专属 Action（18个动作函数）
│
├── master/                          # ✅ 主控服务器
│   ├── server.py                    # FastAPI + WebSocket，端口 8765
│   ├── agent_manager.py             # Agent 连接/心跳/广播 + on_connect/on_disconnect 回调
│   ├── task_scheduler.py            # 任务分配（读 assignment YAML）
│   ├── review_queue.py              # 审核队列（push/resolve/pending）
│   ├── dashboard_manager.py         # Dashboard WebSocket 推送
│   ├── data_collector.py            # 挂接 review_queue，自动保存训练数据
│   ├── alert_manager.py             # ✅ Phase 5: 告警（钉钉/企微/邮件/Webhook）
│   └── recovery_manager.py          # ✅ Phase 5: 故障检测与自动恢复
│
├── dashboard/
│   └── index.html                   # ✅ 单文件 Dashboard（Tailwind+Alpine.js）
│                                    # 连接: ws://127.0.0.1:8765/dash/ws
│                                    # 标签页: 监控 | 训练数据
│
├── training/                        # ✅ 训练数据闭环
│   ├── dataset.py                   # SQLite 存储（interventions.db）
│   └── exporter.py                  # 导出 JSONL / Anthropic 微调格式
│
├── skill_library/                   # ✅ Voyager 风格技能库
│   ├── store.py                     # SQLite 技能存储（skills.db）
│   └── generator.py                 # Claude 生成技能代码 + 语法校验 + 审核
│
├── tools/                           # ✅ 游戏模型训练工具链
│   ├── screenshot_collector.py      # 采集游戏截图（感知哈希去重）
│   ├── auto_labeler.py              # Claude Vision 自动标注 → YOLO 格式
│   ├── dataset_builder.py           # 构建 train/val/test + data.yaml
│   ├── train.py                     # YOLOv8 微调训练
│   └── validate_model.py            # 实时检测验证（按 S 保存困难样本）
│
├── profiles/
│   ├── agents/agent-01.yaml         # agent-02.yaml 已创建
│   ├── agents/agent-mhxy-01.yaml    # 🔧 梦幻西游龙宫 Agent
│   ├── tasks/demo_task.yaml         # 演示任务（4步）
│   ├── tasks/mhxy_navigate.yaml     # 🔧 梦幻西游: 角色导航（6步）
│   ├── tasks/mhxy_quest.yaml        # 🔧 梦幻西游: 接取任务（5步）
│   ├── tasks/mhxy_battle.yaml       # 🔧 梦幻西游: 战斗处理（8步）
│   ├── assignments/session_01.yaml  # agent-01/02→demo_task, 03/04→demo_task
│   ├── assignments/mhxy_daily.yaml  # 🔧 梦幻西游日常任务分配
│   ├── games/template.yaml          # 游戏配置模板
│   ├── games/mhxy.yaml              # 🔧 梦幻西游配置（46检测类/10门派策略）
│   └── alert_config.yaml            # ✅ Phase 5: 告警渠道配置模板
│
├── models/
│   └── best.pt                      # 训练完成后的游戏专属模型放这里
│
└── tests/
    ├── test_step1_capture.py        # ✅ 采集+贝塞尔+延迟
    ├── test_step2_input.py          # 鼠标移动（需手动运行）
    ├── test_step3_detector.py       # ✅ YOLO检测 7.8FPS(CPU)
    ├── test_step4_task_loop.py      # ✅ TaskRunner 闭环
    ├── test_phase2_master.py        # ✅ 多机 WebSocket 审核闭环
    ├── test_phase3_dashboard.py     # ✅ Dashboard 推送验证
    ├── test_phase4_ai_data.py       # ✅ 训练数据+技能库
    └── test_phase5_recovery.py      # ✅ 告警/恢复/疲劳/误操作（26个）
```

---

## 核心概念

### Task（任务）

```yaml
# profiles/tasks/daily_dungeon.yaml
task_id: daily_dungeon
name: 日常副本
steps:
  - id: s01
    name: 登录验证
    action: verify_login
    requires_confirmation: false
    on_failure: abort

  - id: s05
    name: 选择难度进入
    action: enter_dungeon
    requires_confirmation: true          # 暂停等待人工确认
    confirmation_reason: "确认难度选择"
    ai_assisted: true                    # 启用 Claude Vision
    on_failure: abort
```

`on_failure` 可选: `retry | skip | abort | escalate`

### AgentProfile（Agent 个性参数）

```yaml
# profiles/agents/agent-01.yaml
agent_id: agent-01
behavior:
  reaction_speed: 0.85   # 影响鼠标移动速度和泊松延迟
  error_rate: 0.02       # 误操作注入概率（ErrorModel）
  mouse_jitter: 1.2      # 贝塞尔抖动强度
  poisson_lambda: 0.45
schedule:
  active_hours: "09:00-23:00"
  break_interval_minutes: 90   # FatigueModel 休息间隔
  break_duration_minutes: 10   # 单次休息时长
```

### 任务分配

```yaml
# profiles/assignments/session_01.yaml
assignments:
  - task_id: daily_dungeon
    agents: [agent-01, agent-02]
  - task_id: resource_farming
    agents: [agent-03, agent-04]
```

---

## 人工介入机制

| 触发类型 | 条件 | 处理 |
|---------|------|------|
| PRE_CONFIRM | 步骤 `requires_confirmation: true` | 暂停→Dashboard 审核 |
| AI_UNCERTAIN | AI 置信度 < 0.70 | 推送审核队列 |
| EXCEPTION | 未知 UI / 状态异常 | 自动暂停 + Phase 5 告警 |
| MANUAL | Dashboard 手动按下 | 立即暂停 |
| SCHEDULED | 定时汇报 | 通知，无需响应 |

审核决定: `APPROVE / REJECT / CORRECT / ESCALATE`
→ 每条审核记录自动保存到 `training/data/interventions.db`（训练数据来源）

---

## 通信协议

```
Agent → Master: STATUS / REVIEW_REQUEST / EXCEPTION / STEP_RESULT
Master → Agent: TASK_ASSIGN / REVIEW_RESULT / CONTROL
Master → Dashboard: AGENTS_SNAPSHOT / REVIEW_NEW / REVIEW_RESOLVED / LOG
Dashboard → Master: REVIEW_DECISION / CONTROL
```

WebSocket 端点:
- Agent:     `ws://master:8765/ws/{agent_id}`
- Dashboard: `ws://master:8765/dash/ws`  （注意：不能用 /ws/dashboard，会被路由冲突）

---

## Phase 5 运营能力详述

### 告警系统（master/alert_manager.py）

支持渠道：钉钉机器人 / 企业微信机器人 / SMTP 邮件 / 通用 POST Webhook
- 频率限制：同一 key 在 `rate_limit_seconds`（默认 60s）内只发一次
- 级别过滤：低于 `min_level`（默认 WARN）的告警直接丢弃
- 非阻塞队列：`await alert_manager.alert()` 立即返回，后台异步发送

```bash
# 配置方式一：环境变量
set ALERT_DINGTALK_WEBHOOK=https://oapi.dingtalk.com/robot/send?access_token=...
set ALERT_WECOM_WEBHOOK=https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...
set ALERT_MIN_LEVEL=WARN

# 配置方式二：YAML 文件（profiles/alert_config.yaml 已有模板）
```

### 故障恢复（master/recovery_manager.py）

| 检测规则 | 阈值 | 恢复动作 |
|---------|------|---------|
| Agent 崩溃 | 断线 > 60s | CRITICAL 告警 |
| Agent 卡死 | RUNNING > 300s | RESTART 指令 + WARN 告警 |
| 审核超时 | WAITING_REVIEW > 120s | WARN 催审告警 |
| 连续失败 | 失败 >= 5 次 | PAUSE 指令 + CRITICAL 告警 |

接入点：`agent_manager.on_connect/on_disconnect/on_status_change`

### 疲劳模型（agent/logic/fatigue.py）

- sigmoid 疲劳曲线：会话 0 分钟 → 疲劳 ~0.12，peak_minutes(默认120) → ~0.73
- `apply_delay(ms)` → 延迟放大最高 2.5 倍
- `should_take_break()` → 每 90 分钟触发一次休息（由 TaskRunner 步骤间检查）
- `extra_error_rate()` → 疲劳后额外错误概率（叠加到 ErrorModel）

### 误操作模型（agent/logic/error_model.py）

| 错误类型 | 概率权重（click） | 行为 |
|---------|----------------|------|
| MOUSE_DRIFT | 50% | 坐标偏移 ±5px |
| DOUBLE_CLICK | 25% | 无意双击 |
| KEY_TYPO | 0% | 不适用 click |
| EXTRA_PAUSE | 15% | 停顿 300~2000ms |
| MISS_CLICK | 10% | 偏移 ±35px 后纠正 |

由 `AgentBehavior.error_rate`（默认 0.02）控制触发概率。

---

## 已知问题与解决方案

| 问题 | 解决方案 |
|------|---------|
| Windows 代理拦截 localhost HTTP | `httpx.AsyncClient(trust_env=False)` |
| Windows 代理拦截 localhost WS | 启动前清除 HTTP_PROXY 环境变量 |
| FastAPI 路由冲突 `/ws/{agent_id}` 匹配 `dashboard` | Dashboard 端点改用 `/dash/ws` |
| SQLite 文件在 Windows 被占用 | `unlink()` 包裹 `try/except PermissionError` |
| uvicorn 在线程中 event loop 冲突 | 改用 `asyncio.create_task(server.serve())` |
| time.sleep() 阻塞 asyncio 事件循环 | DelayManager.wait() 仅在非 async 上下文中使用；TaskRunner 内部用 asyncio.sleep |

---

## 梦幻西游适配

### 当前开发重点：导航系统（Step 1）

**目标**: 控制角色到达精确坐标

#### 操作流程

```
1. 截屏 → YOLO 检测 coord_current → OCR 读取当前坐标
2. 判断是否已到达目标坐标 → 是则结束
3. 检测 world_map_panel 是否已打开（Tab 校验）
   - 已打开 → 跳过
   - 未打开 → 按 Tab 打开实用面板中的小地图
4. (预留) 还原小地图到默认位置（小地图可被鼠标拖动偏移）
5. 鼠标移到小地图区域 → 缓慢移动寻找目标坐标
6. 检测 map_coord_tooltip → OCR 读取悬浮坐标
7. 判断悬浮坐标是否匹配目标 → 匹配则点击
8. 角色自动寻路 → 持续监控 coord_current 直到到达目标
9. 到达后关闭小地图（按 Tab）
```

#### 导航 YOLO 模型（mhxy_nav）

3 个检测类别，独立模型 `models/mhxy_nav_best.pt`：

| cls | 名称 | 说明 | 视觉特征 |
|-----|------|------|---------|
| 0 | `coord_current` | 当前坐标 | 左上角深色半透明条，显示 "长安城[151,200]" 等，**每张图都有** |
| 1 | `world_map_panel` | 小地图面板 | Tab 打开的地图面板，有标题栏"长安城"、分类按钮、"自动寻路"按钮，**仅地图打开时存在** |
| 2 | `map_coord_tooltip` | 鼠标悬浮坐标 | 鼠标在地图上悬浮时的小坐标提示（如"531, 68"），**仅地图打开+鼠标在地图上时存在** |

训练数据: `models/datasets/mhxy_nav/` — 64 张截图（6 张手工精标 + 58 张自动标注）

标注方式:
- 手工标注：Claude 对话中看图 → 裁切放大(6x)+像素网格精确测量 → YOLO `.txt`
- 自动标注：截图采集(mss) + HSV黄色文字检测(H=20-45,S>100,V>150) + 暗色背景筛选
- tooltip标注要点：框住整个深色半透明矩形背景，tooltip在鼠标指针上方~8px

**首轮训练结果 (2026-03-15)**:

| 类别 | Precision | Recall | mAP50 |
|------|-----------|--------|-------|
| coord_current | 0.887 | 1.000 | **0.995** |
| world_map_panel | 0.886 | 1.000 | **0.995** |
| map_coord_tooltip | 0.794 | 0.646 | 0.799 |
| **总体** | **0.856** | **0.882** | **0.930** |

模型文件: `models/mhxy_nav_best.pt`

```bash
# 构建数据集
python tools/dataset_builder.py --game mhxy_nav --classes "coord_current,world_map_panel,map_coord_tooltip"

# 训练（80 epochs）
python tools/train.py --game mhxy_nav --epochs 80

# 验证
python tools/validate_model.py --game mhxy_nav --window "梦幻西游 Online"
```

#### 坐标映射（长安城，校准后）

```
game_x = 1.1841 * pixel_x - 164.14
game_y = -1.0891 * pixel_y + 558.00  (y轴反转)
pixel_x = (game_x + 164.14) / 1.1841
pixel_y = (game_y - 558.00) / -1.0891
```

误差 ~5像素，通过 8 个校准点拟合。

#### Tooltip OCR

- easyocr (英文数字模式) + 3x放大
- 裁切范围: 鼠标上方 35px，左右各 80px
- 精度验证: 目标(200,100) → tooltip读到(194,100)，差距6

#### 鼠标点击方式

必须用 `SendInput` + `MOUSEEVENTF_ABSOLUTE` + 65535归一化坐标（参考 `tests/test_shanhe_enter.py`）。
**必须管理员权限运行**，否则 UIPI 拦截点击。

#### 关键设计决策

| 问题 | 方案 |
|------|------|
| Tab 可能已打开 | 操作前先 YOLO 检测 `world_map_panel`，存在则跳过打开步骤 |
| 小地图被鼠标拖动偏移 | 当前训练数据均为默认位置，后续增加"还原位置"操作（预留） |
| 坐标匹配 | tooltip 裁切(鼠标上方) → easyocr → 与目标比较 |
| 跨场景导航 | 当前仅实现同场景内导航，跨场景需飞行符（后续模块） |
| 管理员权限 | SendInput 点击需管理员终端，`net session` 验证 |

### 其他任务模块（待开发）

| 模块 | 任务文件 | 步骤数 | 核心 Action |
|------|---------|--------|------------|
| 接取任务 | `mhxy_quest.yaml` | 5 | 查任务面板 → 导航NPC → 点击NPC → 处理对话框 → 验证接取 |
| 战斗处理 | `mhxy_battle.yaml` | 8 | 检测战斗 → 读状态 → AI决策 → 执行操作 → 宠物 → 回合循环 |

### 战斗决策引擎

基于门派角色 + 当前状态的规则引擎，AI 可选覆盖：

```
规则优先级:
1. HP < 40% → 辅助门派治疗 / 其他门派用药
2. MP < 20% → 法术门派切换物理攻击
3. 敌人 >= 3 → 使用 AOE 技能
4. 常规 → 按门派默认策略（物理/法术/封印/治疗）
5. AI 置信度 > 85% 时可覆盖规则决策
```

支持 10 个门派: 大唐官府/狮驼岭/魔王寨/龙宫/方寸山/盘丝洞/普陀山/化生寺/女儿村/地府

### 启动梦幻西游 Agent

```bash
# 本地调试（无主控）
python -m agent.main --agent agent-mhxy-01 --task mhxy_battle --window "梦幻西游 Online" --model models/mhxy_best.pt

# 连接主控 + AI
set ANTHROPIC_API_KEY=sk-ant-...
python -m agent.main --agent agent-mhxy-01 --task mhxy_navigate --master ws://192.168.1.100:8765 --model models/mhxy_best.pt
```

---

## 游戏模型训练流程

```bash
# 1. 采集截图（无需 API Key）
python tools/screenshot_collector.py --game mygame --window "游戏标题" --target 200

# 2. Claude Vision 自动标注
set ANTHROPIC_API_KEY=sk-ant-...
python tools/auto_labeler.py --game mygame --classes "button_confirm,health_bar,npc"

# 3. 人工抽检（建议 20%）→ 可视化在 models/datasets/mygame/labels_vis/

# 4. 构建数据集
python tools/dataset_builder.py --game mygame --classes "button_confirm,health_bar,npc"

# 5. 训练（GPU 约 10-30 分钟）
python tools/train.py --game mygame --epochs 50

# 6. 实时验证（Q退出，S保存困难样本）
python tools/validate_model.py --game mygame --window "游戏标题"
```

训练完成后 `models/best.pt` 自动更新，Agent 重启即生效。

---

## 启动命令

```bash
# 主控服务器
python -m master.server

# Agent（本地调试，无主控、无 AI）
python -m agent.main --agent agent-01 --task demo_task --window "游戏标题"

# Agent（连接主控 + Claude AI）
set ANTHROPIC_API_KEY=sk-ant-...
python -m agent.main --agent agent-01 --task demo_task --master ws://192.168.1.100:8765

# Dashboard（浏览器直接打开）
start dashboard/index.html

# 容器化部署（master）
docker compose up -d

# 训练数据导出
curl -X POST http://127.0.0.1:8765/api/training/export?fmt=finetune

# 查询恢复状态（Phase 5）
curl http://127.0.0.1:8765/api/recovery/health
```

---

## REST API 一览

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/status | 全局状态摘要 |
| GET | /api/agents | 所有 Agent 列表 |
| GET | /api/review/pending | 待审核列表 |
| GET | /api/review/history | 已审核历史 |
| POST | /api/review/{id} | 提交审核决定 |
| POST | /api/agents/{id}/control | 发送控制指令 |
| POST | /api/assignment/{id}/load | 加载任务分配方案 |
| POST | /api/scheduler/assign | 运行时手动分配任务 |
| GET | /api/training/stats | 训练数据统计 |
| POST | /api/training/export | 导出训练数据 |
| GET | /api/recovery/health | Agent 健康状态（Phase 5） |
| GET | /api/training/records | 分页查询训练记录（?limit=&offset=&decision=） |
| GET | /api/skills | 技能库列表 |
| GET | /api/skills/stats | 技能统计 |

---

## 技术栈

| 层 | 选型 |
|---|---|
| 屏幕采集 | `dxcam`（优先）/ `mss`（fallback） |
| 目标检测 | `ultralytics` YOLOv8 |
| AI 决策 | `anthropic` claude-sonnet-4-6 Vision |
| 主控框架 | `FastAPI` + `uvicorn` + `websockets` |
| Dashboard | 单文件 HTML（Tailwind CDN + Alpine.js） |
| 训练数据 | SQLite（`training/data/interventions.db`） |
| 技能库 | SQLite（`skill_library/skills.db`） |
| 配置格式 | YAML（`profiles/` 目录） |
| 输入驱动 | Win32 `ctypes` SendInput |
| 告警 | 钉钉 / 企微 / SMTP / Webhook（Phase 5） |
| 容器化 | Docker + docker-compose（Phase 5） |

---

## 开发规范

- 消息格式统一用 `shared/protocol.py` 中的 Pydantic 模型
- 任务定义只用 YAML，不硬编码在 Python 中
- `BezierPath` 只生成点列表，`Win32InputDriver` 负责实际发送（职责分离）
- `TaskRunner` 无主控连接时（`review_callback=None`）自动批准，用于本地调试
- 新游戏支持：添加 `profiles/games/{game}.yaml` + 训练专属 YOLO 模型，不改核心代码
- 所有可调参数集中在 `profiles/`，不写死
- `ErrorModel` 触发概率由 `AgentBehavior.error_rate` + `FatigueModel.extra_error_rate()` 共同决定
- `RecoveryManager` 的所有阈值均在 `RecoveryConfig` 中集中配置，不写死在代码里

---

## 待完善事项（剩余技术债）

所有已知技术债已全部处理完毕。✅
