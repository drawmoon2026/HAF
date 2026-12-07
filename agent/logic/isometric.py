"""
等轴测坐标转换 (Isometric Coordinate Mapping)

梦幻西游使用等轴测（2.5D）投影:
  - 游戏世界坐标 (game_x, game_y) 是正交网格
  - 屏幕显示为菱形地砖的斜视角
  - 玩家角色始终在屏幕固定位置（通常接近中央）

核心公式:
  screen_x = anchor_x + (dx - dy) * tile_w
  screen_y = anchor_y + (dx + dy) * tile_h

  dx = target_x - player_x   (游戏坐标差)
  dy = target_y - player_y
  anchor_x, anchor_y = 玩家角色在屏幕上的固定位置
  tile_w, tile_h = 每个游戏坐标对应的像素偏移量（需校准）

校准方法:
  1. 站在已知坐标 A，记录某固定 NPC 的屏幕像素位置 p1
  2. 走到已知坐标 B，记录同一 NPC 的屏幕像素位置 p2
  3. 解方程:
     p2.x - p1.x = (-(B.x - A.x) + (B.y - A.y)) * tile_w  (注意符号：玩家移动，NPC反向偏移)
     p2.y - p1.y = (-(B.x - A.x) - (B.y - A.y)) * tile_h
  或者更简单:
     站在 NPC 正上方 (same coords)，NPC 在屏幕中央
     走开几格，测量 NPC 的屏幕位移，除以坐标差
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple


@dataclass
class IsometricConfig:
    """等轴测投影参数"""
    # 每个游戏坐标单位对应的屏幕像素偏移
    tile_w: float = 18.0   # 水平方向（需校准，初始估计值）
    tile_h: float = 9.0    # 垂直方向（需校准，初始估计值）
    # 玩家角色在屏幕上的锚点（客户区像素坐标）
    anchor_x: float = 406.0  # 812 / 2
    anchor_y: float = 300.0  # 略高于中央（角色在场景中偏上）
    # NPC 名字在头顶，点击需要偏移到身体
    click_offset_y: float = 15.0


class IsometricMapper:
    """游戏坐标 ↔ 屏幕像素坐标转换器"""

    def __init__(self, config: IsometricConfig = None):
        self.cfg = config or IsometricConfig()

    def game_to_screen(
        self,
        player_x: int, player_y: int,
        target_x: int, target_y: int,
    ) -> Tuple[int, int]:
        """
        将目标的游戏坐标转换为屏幕客户区像素坐标。

        Args:
            player_x, player_y: 玩家当前游戏坐标
            target_x, target_y: 目标（NPC等）的游戏坐标

        Returns:
            (screen_x, screen_y): 目标在屏幕上的像素坐标（客户区）
        """
        dx = target_x - player_x
        dy = target_y - player_y
        sx = self.cfg.anchor_x + (dx - dy) * self.cfg.tile_w
        sy = self.cfg.anchor_y + (dx + dy) * self.cfg.tile_h
        return int(round(sx)), int(round(sy))

    def game_to_click(
        self,
        player_x: int, player_y: int,
        target_x: int, target_y: int,
    ) -> Tuple[int, int]:
        """
        转换为可点击的屏幕坐标（带 NPC 身体偏移）。
        NPC 名字在头顶，实际点击位置需要向下偏移。
        """
        sx, sy = self.game_to_screen(player_x, player_y, target_x, target_y)
        return sx, int(sy + self.cfg.click_offset_y)

    def is_on_screen(
        self,
        player_x: int, player_y: int,
        target_x: int, target_y: int,
        screen_w: int = 812, screen_h: int = 663,
        margin: int = 50,
    ) -> bool:
        """判断目标是否在屏幕可见范围内"""
        sx, sy = self.game_to_screen(player_x, player_y, target_x, target_y)
        return (margin < sx < screen_w - margin and
                margin < sy < screen_h - margin)

    def calibrate(
        self,
        samples: list,
    ) -> IsometricConfig:
        """
        通过多组观测数据校准参数。

        samples: 列表，每项为:
            {
                "player": (px, py),      # 玩家游戏坐标
                "target": (tx, ty),      # 目标游戏坐标
                "screen": (sx, sy),      # 目标在屏幕上的实际像素坐标
            }

        至少需要 2 组不同的观测数据。
        """
        if len(samples) < 2:
            raise ValueError("至少需要 2 组观测数据进行校准")

        # 最小二乘法求解 tile_w, tile_h, anchor_x, anchor_y
        # 方程: sx = anchor_x + (dx - dy) * tile_w
        #       sy = anchor_y + (dx + dy) * tile_h
        import numpy as np

        n = len(samples)
        # 构建方程组 Ax = b
        # x = [anchor_x, tile_w, anchor_y, tile_h]
        A = []
        b = []
        for s in samples:
            px, py = s["player"]
            tx, ty = s["target"]
            sx, sy = s["screen"]
            dx = tx - px
            dy = ty - py
            # sx = anchor_x + (dx - dy) * tile_w
            A.append([1.0, float(dx - dy), 0.0, 0.0])
            b.append(float(sx))
            # sy = anchor_y + (dx + dy) * tile_h
            A.append([0.0, 0.0, 1.0, float(dx + dy)])
            b.append(float(sy))

        A = np.array(A)
        b = np.array(b)
        # 最小二乘求解
        result, _, _, _ = np.linalg.lstsq(A, b, rcond=None)
        anchor_x, tile_w, anchor_y, tile_h = result

        new_cfg = IsometricConfig(
            tile_w=round(tile_w, 2),
            tile_h=round(tile_h, 2),
            anchor_x=round(anchor_x, 1),
            anchor_y=round(anchor_y, 1),
            click_offset_y=self.cfg.click_offset_y,
        )
        self.cfg = new_cfg
        return new_cfg

    def __repr__(self):
        c = self.cfg
        return (f"IsometricMapper(tile_w={c.tile_w}, tile_h={c.tile_h}, "
                f"anchor=({c.anchor_x}, {c.anchor_y}))")
