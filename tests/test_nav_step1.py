"""
导航第一步：移动角色到目标坐标（CLI 入口）

逻辑已提炼到可复用模块，本文件仅作命令行包装：
  - agent/perception/ocr.py     OCR 原语
  - agent/perception/window.py  窗口定位/采集
  - agent/decision/nav.py       Navigator.move_to_position（验证过的流程）

用法（管理员终端）: python tests/test_nav_step1.py --target 200,100
验证记录: (200,100) / (150,180) / (155,207) 三个目标均导航成功。
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from agent.decision.nav import Navigator


def main():
    parser = argparse.ArgumentParser(description="导航到目标坐标")
    parser.add_argument("--target", required=True, help="目标坐标 x,y (如 200,100)")
    parser.add_argument("--model", default="models/mhxy_nav_best.pt")
    parser.add_argument("--window", default="ONLINE", help="游戏窗口标题子串")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    tx, ty = [int(v) for v in args.target.split(",")]

    nav = Navigator(model_path=args.model, window_title=args.window).attach()
    ok = nav.move_to_position(tx, ty)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
