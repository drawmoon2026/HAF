"""
YOLOv8 游戏模型训练脚本
- 自动选择 GPU/CPU
- 训练完后复制 best.pt 到 models/ 供 Agent 使用
- 支持从上次检查点继续训练

用法:
  python tools/train.py --game mygame
  python tools/train.py --game mygame --epochs 100 --base yolov8s.pt
  python tools/train.py --game mygame --resume  # 继续上次训练
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))


def train(
    game: str,
    base_model: str = "yolov8n.pt",
    epochs: int = 50,
    imgsz: int = 640,
    batch: int = 16,
    resume: bool = False,
    project: str = "models/runs",
):
    data_yaml = Path(f"models/datasets/{game}/data.yaml")
    if not data_yaml.exists():
        print(f"错误: {data_yaml} 不存在，请先运行 dataset_builder.py")
        sys.exit(1)

    try:
        from ultralytics import YOLO
        import torch
    except ImportError:
        print("请先安装: pip install ultralytics")
        sys.exit(1)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"训练设备: {device}")
    print(f"基础模型: {base_model}")
    print(f"数据集:   {data_yaml}")
    print(f"Epochs:   {epochs}")
    print(f"Batch:    {batch}")
    print(f"ImgSize:  {imgsz}\n")

    if resume:
        # 找最近的 last.pt
        runs_dir = Path(project)
        checkpoints = sorted(runs_dir.glob(f"**/last.pt"), key=lambda p: p.stat().st_mtime)
        if not checkpoints:
            print("未找到检查点，从头开始训练")
            resume = False
        else:
            last_ckpt = checkpoints[-1]
            print(f"继续训练: {last_ckpt}")
            model = YOLO(str(last_ckpt))

    if not resume:
        model = YOLO(base_model)

    results = model.train(
        data=str(data_yaml),
        epochs=epochs,
        imgsz=imgsz,
        batch=batch,
        device=device,
        project=project,
        name=game,
        exist_ok=True,
        patience=15,           # 15轮无改善则早停
        save=True,
        save_period=10,        # 每10轮保存一次
        plots=True,            # 生成训练曲线图
        verbose=True,
    )

    # 复制 best.pt 到 models/
    best_src = Path(project) / game / "weights" / "best.pt"
    if best_src.exists():
        dest = Path("models") / f"{game}_best.pt"
        dest.parent.mkdir(exist_ok=True)
        shutil.copy2(best_src, dest)

        # 同时更新通用 best.pt
        shutil.copy2(best_src, Path("models/best.pt"))
        print(f"\n模型已保存:")
        print(f"  {dest}")
        print(f"  models/best.pt (主模型)")
    else:
        print(f"\n警告: {best_src} 不存在，请检查训练日志")

    # 打印验证指标
    try:
        metrics = results.results_dict
        print("\n训练结果:")
        print(f"  mAP50:    {metrics.get('metrics/mAP50(B)', 0):.4f}")
        print(f"  mAP50-95: {metrics.get('metrics/mAP50-95(B)', 0):.4f}")
        print(f"  Precision:{metrics.get('metrics/precision(B)', 0):.4f}")
        print(f"  Recall:   {metrics.get('metrics/recall(B)', 0):.4f}")
    except Exception:
        pass

    print(f"\n下一步: python tools/validate_model.py --game {game}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--game",   required=True)
    parser.add_argument("--base",   default="yolov8n.pt", help="基础模型(n/s/m/l/x)")
    parser.add_argument("--epochs", type=int,   default=50)
    parser.add_argument("--imgsz",  type=int,   default=640)
    parser.add_argument("--batch",  type=int,   default=16)
    parser.add_argument("--resume", action="store_true", help="从上次检查点继续")
    args = parser.parse_args()
    train(args.game, args.base, args.epochs, args.imgsz, args.batch, args.resume)
