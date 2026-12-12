# HAF_Colab 离线算力工作区规划与使用指南

> **定位**：与 Google Drive `/content/drive/MyDrive/HAF_Colab/` 保持 **1:1 镜像结构** 的本地中转工作区，配合 **`google-colab-cli`**（`colab` 命令）将 Colab Pro GPU 作为 HAF 的**离线训练、大模型蒸馏与 VLM 批量清洗工厂**。
>
> **核心铁律**：数据单向上传，候选产物单向回传，最终验收与入库全部在本地完成（绝不让 Colab 直接改写 `biz_center/config/` 或生产模型卷）。

---

## 1. 目录结构与职责映射

```text
HAF_Colab/                                   # 本地镜像 <-> Google Drive: MyDrive/HAF_Colab/
├── README.md                                # 本规划与操作指南
├── .gitignore                               # 屏蔽大体积数据/权重，防污染 Git
├── datasets/                                # 【只读输入】本地脱敏打包上传的数据集（均带 manifest.json 指纹）
│   ├── shimen_v1/                           # 师门冻结轨迹数据集（train/val/test.jsonl）
│   ├── distillation/                        # 待大模型蒸馏/补全决策链路的疑难日志样本
│   ├── sessions_review/                     # learning_center 导出的 review_queue + keyframes
│   ├── yolo_frames/                         # 动态目标 1024×768 关键帧训练集
│   ├── closed_set_ocr/                      # 闭集名称识别切片集（scenes 已导出 817 帧 + scenes_dataset.zip）
│   └── w3_monitor_pack/                     # [Planned] W3 监控统一多区域数据包（一份数据 -> R1~R5 多结果集，由 w3_monitor_rois.yaml 驱动）
├── scripts/                                 # 【远程脚本】供 `colab run` / `colab exec` 直接跑的脚本位
│   ├── export_closed_set_dataset.py         # 只读消费 runs/batches + config/lexicon/ 导出闭集切片与 manifest
│   ├── export_w3_monitor_pack.py            # [Planned] 配置驱动的一次解码多区域打包器（生成 w3_monitor_pack.zip）
│   ├── 01_vlm_enrich_review/                # 离线 VLM 清洗 learning_center review_queue
│   ├── 02_distill_teacher/                  # 大模型（7B~32B）蒸馏决策链路与软标签
│   ├── 03_train_decider_2b_lora/            # Mapika/decider-2b LoRA 微调 + 校准 + GGUF 导出
│   ├── 04_train_yolo_dynamic/               # 动态目标小 YOLO 训练 + ONNX 导出
│   └── 05_train_closed_set_ocr/             # 地图/物品/召唤兽闭集 & W3 多头轻量 ONNX 训练 + 本地验收晋升
├── notebooks/                               # 【交互调试】浏览器打开 Colab 时使用的 .ipynb
├── artifacts/                               # 【候选产物】从 Colab 下载回本地待验收的产物
│   ├── decider_2b/                          # 候选 GGUF、LoRA 权重、decider_config.json、预评测报告
│   ├── distilled_data/                      # 大模型蒸馏产出的候选标注/软标签
│   ├── yolo/                                # 候选 ONNX / pt 权重
│   ├── vlm_reviews/                         # VLM 补全后的 review_queue JSON 报告
│   └── closed_set_ocr/                      # 候选闭集/W3 ONNX（scenes/battle_state/tracker_state/ui_mode/items/pets）
└── logs/                                    # 远程执行日志与算力记录
```

---

## 2. 本地 `haf-decider-2b` 与 Colab 协同闭环

- **当前本地基线**：Docker 容器 `haf-decider-2b`（`127.0.0.1:8812/decide`），运行 `Mapika/decider-2b`（`decider-2b-v12-Q4_K_M.gguf`，约 1.27 GB，底层为 `Qwen/Qwen3.5-2B-Base`），纯 CPU 8 线程推理。
- **Colab Pro 闭环路线（大带小、云训端跑）**：
  1. **本地打包冻结数据**：按 `training/DESIGN.md` 从 `biz_center/runs/` 重建完整任务环轨迹，剥离角色隐私与未来信息，导出至 `datasets/shimen_v1/`。
  2. **大模型蒸馏难例（按需）**：在 Colab（L4/A100）上用更强模型（7B~32B / VLM）对失败环、异常弹窗和 `review_queue` 生成结构化决策链路与软标签，回传至 `artifacts/distilled_data/` 人工抽检。
  3. **2B 底座 LoRA 微调与导出**：在 Colab 上拉取 `Mapika/decider-2b` 原始 bf16 检查点，混入真实轨迹 + 蒸馏数据（加少量 KL 回放防遗忘）做 LoRA 微调 → 合并权重 → 温度校准（`decider.calibrate`）→ 转回 `Q4_K_M.gguf` 落盘 `artifacts/decider_2b/`。
  4. **本地统一验收**：下载回本地，用同一份冻结测试集与规则基线、`training/shimen_model.py`、原版 `v12` 对比（动作 Macro-F1 提升 >= 5pp、整环完成误报 = 0），达标后再更新本地容器模型卷。

---

## 3. Colab CLI（`google-colab-cli 0.8.1`）常用命令

本机已安装 `google-colab-cli`，可直接在 PowerShell 中管理远程 GPU 会话（**首次执行任意登录相关命令会弹出浏览器完成 Google OAuth 授权**）：

```powershell
# 1. 查看版本与剩余算力单位（首次运行触发 Google 登录）
colab version
colab usage

# 2. 创建远程 GPU 会话（轻量任务用 T4/L4，大模型蒸馏/7B+ 用 A100）
colab new --gpu L4
colab status

# 3. 在远程挂载 Google Drive（若已同步到 MyDrive/HAF_Colab）
colab drivemount

# 4. 直接上传本地文件 / 远程执行脚本 / 下载产物
colab upload D:\project\HAF\HAF_Colab\datasets\shimen_v1\train.jsonl /content/train.jsonl
colab exec -f D:\project\HAF\HAF_Colab\scripts\03_train_decider_2b_lora\train.py
colab download /content/output/decider-2b-shimen-Q4_K_M.gguf D:\project\HAF\HAF_Colab\artifacts\decider_2b\

# 5. 一键跑完即释放（最省算力单位，防挂机白扣费）
colab run --gpu L4 D:\project\HAF\HAF_Colab\scripts\03_train_decider_2b_lora\train.py

# 6. 手动停止会话，释放算力
colab stop --all
```

---

## 4. Google Drive 同步说明

当前本机未检测到已挂载的 Google Drive 盘符（如 `G:\My Drive`），后续可二选一：
- **方式 A（推荐，适合大数据集持久化）**：安装 Google Drive 桌面端或 `rclone`，将本目录 `D:\project\HAF\HAF_Colab` 同步到云端 `My Drive/HAF_Colab`，远程用 `colab drivemount` 直接读写 `/content/drive/MyDrive/HAF_Colab`。
- **方式 B（零额外安装，立即可用）**：直接用 `colab upload` / `colab download` 或 `colab run` 传输中小体积文件（如几十 MB 的 jsonl 和导出后的 1.27GB GGUF）。

---

## 5. 管线 05：闭集名称识别（`05_train_closed_set_ocr` · `Active / scenes 试点就绪`）

> 对应控制契约见 `biz_center/config/DESIGN.md §9`。

### 5.1 目标与试点优先级
优先攻克游戏内**范围严格封闭、不可能出现集合外名字**的 3 类名称识别，替代高延迟/易抖动的通用 `det+rec` OCR，消除“OCR 慢导致帧与逻辑跳转冲突”：
1. **第一批试点 — `scenes`（左上角地图名）**：固定 ROI + 12px 等宽点阵字，结合 `biz_center/config/lexicon/scenes.yaml` 与字宽掩码，彻底消灭 `方寸对出`、`方对出`、`长城` 等乱码触发的假切图中断；
2. **第二批 — `items`（物品名）**：结合 `biz_center/config/lexicon/items.yaml`，覆盖货架/商会/追踪栏物品切片；
3. **第三批 — `pets`（召唤兽名）**：结合 `biz_center/config/lexicon/pets.yaml`，覆盖商会宠柜/追踪栏宠名切片（消除 `小龙女 -> 尘龙女` 等误识）。

### 5.2 数据导出与防泄漏铁律（`export_closed_set_dataset.py`）
1. **严格只读消费**：仅扫描 `biz_center/runs/batches/*/` 下的 `audit/actions.jsonl`、`audit/raw/*.jpg`、`snapshots/*.png` 与 `biz_center/config/lexicon/<domain>.yaml`；
2. **整批隔离防泄漏**：`train / val / test` 必须严格按 **`batch_id` 整批切分**（`batch_overlap_check == 0`），严禁按行号/单帧随机切分；
3. **自包含打包**：裁剪后的切片图直接落盘至 `datasets/closed_set_ocr/<domain>/` 并支持打包为单 `.zip` 上传 Colab（避免相对路径在远程失效与大量小文件慢传）；
4. **冷门类别合成增强**：对实机样本不足的闭集词条，在 Colab 训练期叠加 12px 点阵字 + 随机游戏背景 + HDMI 4:2:0 色度压缩/亮度抖动合成样本，确保名单全覆盖；
5. **中文名字数对齐**：训练与评估同步记录 `char_len` 与有效墨迹宽度，与线上字宽掩码保持一致。

### 5.3 本地验收门禁与晋升入库
Colab 产出的候选包下载至 `HAF_Colab/artifacts/closed_set_ocr/<domain>/`（含 `model.onnx`、`labels.json`、`preprocess.json`、`manifest.json`），必须通过本地验收后才可复制到 `biz_center/config/models/<domain>/`：
- `labels.json` 100% 为 `biz_center/config/lexicon/<domain>.yaml` 子集且 `lexicon_sha256` 一致；
- 独立 batch 冻结测试集 Top-1 准确率达标，且达到置信度门槛后的**高置信误判率 = 0**；
- 本机 CPU（`onnxruntime`）单次推理延迟 **< 5 ms**，且通过 `biz_center/tests/test_offline_resources.py` 与 `test_closed_set_lexicon.py`。

### 5.4 一份数据、一次上传、多头产出（`w3_monitor_pack` 可配置闭环 · `Planned / 待实施`）
- **配置驱动**：所有固定区域（`R1_coord_bar`、`R2_quest_tracker`、`R4_ui_mode`、`R5_battle_markers` 倒计时+战场中心圆圈）统一声明于 `biz_center/config/w3_monitor_rois.yaml`（契约见 `biz_center/config/DESIGN.md §10`）。
- **一次导出上传**：`export_w3_monitor_pack.py` 一次解码实机原图，按 `batch_id` 统一隔离切分，同时生成多任务索引与切片并打包为单一 `w3_monitor_pack.zip`。
- **多头产出**：Colab 统一入口 `05_train_closed_set_ocr/train_w3_pack.py --tasks scenes,battle_state,tracker_state,ui_mode` 消费同一份 zip，按配置逐一训出多个轻量 ONNX 结果集并回传 `artifacts/closed_set_ocr/<task>/`，经 `verify_and_promote.py` 本地验收后批量晋升至 `biz_center/config/models/` 作为监控 `W3` 高权重根基。

---

## 6. 已有管线审计整改备忘（2026-12-12）
在启动全量训练前，既有管线存在以下已知缺口需同步修复：
1. `export_shimen_dataset.py`（`shimen_v1`）：`state` 文本直接包含规则结论 `msg` 导致 LoRA 评测存在标签泄漏（100% 虚高），且 `DECIDER_OPTIONS` 中“采购或给予任务物品”缺失样本映射；
2. `export_training_dataset.py`：当前按 `batch:line_no` 切分存在同批次帧泄漏，且未将引用的原图自包含打包；
3. `03_train_decider_2b_lora/train_lora_smoke.py`：需补齐温度校准（`decider.calibrate`）、KL 防遗忘回放与 `Q4_K_M` 导出，并补充最新 `runs/batches` 批次数据。
