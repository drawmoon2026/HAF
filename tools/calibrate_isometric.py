"""
等轴测投影校准工具

用法:
  1. 手动收集校准数据（站在不同位置，记录同一NPC的屏幕像素坐标）
  2. 运行本脚本自动计算 tile_w, tile_h, anchor_x, anchor_y

示例数据格式（修改下方 SAMPLES）:
  站在 (152, 197)，女娲精魄(151, 203) 在屏幕上的像素位置是 (380, 320)
  站在 (148, 200)，女娲精魄(151, 203) 在屏幕上的像素位置是 (430, 340)
"""
import sys
sys.path.insert(0, ".")

from agent.logic.isometric import IsometricMapper, IsometricConfig

# ============================================================
# 校准数据 — 请根据实际截图填写
# 每组: 玩家坐标、目标NPC坐标、NPC名字在屏幕上的像素坐标(客户区)
# ============================================================
SAMPLES = [
    # TODO: 实际校准时替换这些值
    # 组1: 站在 (152, 197)，观察女娲精魄(151, 203)
    {
        "player": (152, 197),
        "target": (151, 203),
        "screen": (0, 0),  # ← 在截图中量出 NPC 名字中心的 x,y 像素坐标
    },
    # 组2: 走到另一个位置，观察同一个 NPC
    {
        "player": (148, 200),
        "target": (151, 203),
        "screen": (0, 0),  # ← 同上
    },
]


def main():
    # 检查数据是否已填写
    if any(s["screen"] == (0, 0) for s in SAMPLES):
        print("=" * 60)
        print("校准步骤:")
        print()
        print("1. 站在已知坐标（如 152, 197），截图")
        print("2. 用画图工具量出女娲精魄名字中心的像素坐标")
        print("3. 走到另一个坐标（如 148, 200），再截图")
        print("4. 量出同一 NPC 的新像素坐标")
        print("5. 填入上方 SAMPLES 数据，重新运行")
        print()
        print("=" * 60)

        # 用默认估计值演示计算
        print("\n--- 使用默认估计值演示 ---")
        mapper = IsometricMapper()
        print(f"默认参数: {mapper}")

        # 你的场景: 站在 (152, 197)，女娲精魄在 (151, 203)
        px, py = 152, 197
        nx, ny = 151, 203
        sx, sy = mapper.game_to_screen(px, py, nx, ny)
        cx, cy = mapper.game_to_click(px, py, nx, ny)
        print(f"\n玩家({px},{py}) → NPC({nx},{ny}):")
        print(f"  坐标差: dx={nx-px}, dy={ny-py}")
        print(f"  屏幕位置(名字): ({sx}, {sy})")
        print(f"  点击位置(身体): ({cx}, {cy})")
        print(f"  在屏幕内: {mapper.is_on_screen(px, py, nx, ny)}")

        # 不同偏移测试
        print("\n--- 不同玩家位置时的 NPC 屏幕坐标 ---")
        for ppx, ppy in [(151, 203), (152, 197), (148, 200), (155, 195), (145, 210)]:
            sx2, sy2 = mapper.game_to_screen(ppx, ppy, nx, ny)
            cx2, cy2 = mapper.game_to_click(ppx, ppy, nx, ny)
            visible = mapper.is_on_screen(ppx, ppy, nx, ny)
            mark = "Y" if visible else "N"
            print(f"  玩家({ppx:3d},{ppy:3d}) -> 屏幕({sx2:4d},{sy2:4d}) 点击({cx2:4d},{cy2:4d}) [{mark}]")

        return

    # 有数据，执行校准
    mapper = IsometricMapper()
    print("校准前:", mapper)

    new_cfg = mapper.calibrate(SAMPLES)
    print("校准后:", mapper)
    print(f"\n结果:")
    print(f"  tile_w = {new_cfg.tile_w}  (每格水平像素)")
    print(f"  tile_h = {new_cfg.tile_h}  (每格垂直像素)")
    print(f"  anchor = ({new_cfg.anchor_x}, {new_cfg.anchor_y})  (玩家屏幕锚点)")
    print(f"\n将以下配置写入 profiles/games/mhxy.yaml:")
    print(f"isometric:")
    print(f"  tile_w: {new_cfg.tile_w}")
    print(f"  tile_h: {new_cfg.tile_h}")
    print(f"  anchor_x: {new_cfg.anchor_x}")
    print(f"  anchor_y: {new_cfg.anchor_y}")
    print(f"  click_offset_y: {new_cfg.click_offset_y}")


if __name__ == "__main__":
    main()
