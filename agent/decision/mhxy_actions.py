"""
梦幻西游专属 Action 模块
注册到 TaskRunner 的游戏特定动作函数集合

所有 action 签名: (runner: TaskRunner, step: TaskStep) -> bool
runner 提供:
  - runner.capture.get_frame()         截图
  - runner.detector.detect(frame)      YOLO 检测全部目标
  - runner.detector.detect_label(frame, label)  检测指定 label
  - runner.driver.click(x, y)          鼠标点击
  - runner.driver.right_click(x, y)    右键点击
  - runner.driver.double_click(x, y)   双击
  - runner.driver.key_press(key)       按键
  - runner.delay.wait("ui")            拟人延迟
  - runner.delay.wait_ms(ms)           固定延迟
  - runner.ai_client.suggest(...)      AI 视觉建议
  - runner._context                    运行时上下文（在步骤间共享数据）
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from agent.decision import skills

if TYPE_CHECKING:
    from agent.decision.task_runner import TaskRunner
    from shared.models import TaskStep

logger = logging.getLogger(__name__)


def register_mhxy_actions(runner: "TaskRunner"):
    """将所有梦幻西游动作注册到 TaskRunner"""
    # 导航
    runner.register_action("mhxy_read_coords", action_read_coords)
    runner.register_action("mhxy_decide_nav_method", action_decide_nav_method)
    runner.register_action("mhxy_use_fly_item", action_use_fly_item)
    runner.register_action("mhxy_map_click_target", action_map_click_target)
    runner.register_action("mhxy_wait_arrive", action_wait_arrive)
    # 任务
    runner.register_action("mhxy_check_quest_tracker", action_check_quest_tracker)
    runner.register_action("mhxy_navigate_to_npc", action_navigate_to_npc)
    runner.register_action("mhxy_click_npc", action_click_npc)
    runner.register_action("mhxy_handle_quest_dialog", action_handle_quest_dialog)
    runner.register_action("mhxy_close_dialog", action_close_dialog)
    runner.register_action("mhxy_verify_quest_accepted", action_verify_quest_accepted)
    # 战斗
    runner.register_action("mhxy_detect_battle", action_detect_battle)
    runner.register_action("mhxy_read_battle_state", action_read_battle_state)
    runner.register_action("mhxy_battle_decide", action_battle_decide)
    runner.register_action("mhxy_battle_execute", action_battle_execute)
    runner.register_action("mhxy_pet_action", action_pet_action)
    runner.register_action("mhxy_wait_round_end", action_wait_round_end)
    runner.register_action("mhxy_check_battle_end", action_check_battle_end)
    runner.register_action("mhxy_battle_cleanup", action_battle_cleanup)
    # 山河画境
    runner.register_action("shanhe_select_dialog_option", action_shanhe_select_dialog_option)
    runner.register_action("shanhe_select_difficulty", action_shanhe_select_difficulty)
    runner.register_action("shanhe_click_ready", action_shanhe_click_ready)
    runner.register_action("shanhe_wait_scene_enter", action_shanhe_wait_scene_enter)
    runner.register_action("shanhe_check_formation", action_shanhe_check_formation)


# ======================================================================
# 运行时上下文: 步骤间共享数据
# ======================================================================

def _ctx(runner: "TaskRunner") -> dict:
    """获取或创建运行时上下文"""
    if not hasattr(runner, "_context"):
        runner._context = {}
    return runner._context


# ======================================================================
# 模块一: 坐标识别 & 导航
# ======================================================================

def action_read_coords(runner: "TaskRunner", step: "TaskStep") -> bool:
    """
    截图 → OCR/AI 识别当前角色坐标
    梦幻西游坐标显示在屏幕左上角，格式类似 "长安城 (128,56)"
    """
    frame = runner.capture.get_frame()
    if frame is None:
        raise RuntimeError("No frame captured")

    ctx = _ctx(runner)
    save_to = step.params.get("save_to", "current_coords")

    # 策略1: YOLO 检测坐标区域 + OCR
    coords = _detect_coords_yolo(runner, frame)

    # 策略2: 如果 YOLO 失败，用 AI 视觉识别
    if coords is None and runner.ai_client:
        coords = _detect_coords_ai(runner, frame)

    if coords is None:
        raise RuntimeError("Failed to read coordinates from screen")

    scene, x, y = coords
    ctx[save_to] = {"scene": scene, "x": x, "y": y}
    logger.info(f"Current coords: {scene} ({x}, {y})")

    # 如果需要验证目标坐标
    verify_x = step.params.get("verify_target_x")
    verify_y = step.params.get("verify_target_y")
    tolerance = step.params.get("tolerance", 5)
    if verify_x is not None and verify_y is not None:
        if abs(x - verify_x) <= tolerance and abs(y - verify_y) <= tolerance:
            logger.info(f"Arrived at target ({verify_x}, {verify_y})")
            return True
        else:
            raise RuntimeError(
                f"Not at target: current=({x},{y}), target=({verify_x},{verify_y})"
            )

    return True


def _detect_coords_yolo(
    runner: "TaskRunner", frame
) -> Optional[Tuple[str, int, int]]:
    """用 YOLO 检测坐标区域，然后 OCR 识别文字"""
    if runner.detector is None:
        return None

    result = runner.detector.detect_label(frame, "coord_current")
    if result is None:
        return None

    # 裁剪坐标区域用于 OCR
    x1, y1, x2, y2 = [int(v) for v in result.bbox]
    coord_crop = frame[y1:y2, x1:x2]

    # 尝试 OCR（需要 paddleocr 或 easyocr）
    text = _ocr_text(coord_crop)
    if text:
        return _parse_coord_text(text)

    return None


def _detect_coords_ai(
    runner: "TaskRunner", frame
) -> Optional[Tuple[str, int, int]]:
    """用 Claude Vision 识别坐标"""
    import asyncio

    async def _ask_ai():
        if not runner.ai_client:
            return None
        # 构造一个临时 step 用于 AI 调用
        from shared.models import TaskStep
        temp_step = TaskStep(
            id="coord_read",
            name="识别坐标",
            action="mhxy_read_coords",
            params={},
        )
        suggestion = await runner.ai_client.suggest(
            frame=frame,
            step=temp_step,
            failure_history=[
                "请识别屏幕左上角的场景名和坐标数字，"
                "格式返回 {\"action\": \"read\", \"params\": "
                "{\"scene\": \"场景名\", \"x\": 数字, \"y\": 数字}, "
                "\"confidence\": 0.9, \"reasoning\": \"...\"}"
            ],
        )
        if suggestion and suggestion.params:
            scene = suggestion.params.get("scene", "unknown")
            x = int(suggestion.params.get("x", 0))
            y = int(suggestion.params.get("y", 0))
            return (scene, x, y)
        return None

    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # 在已运行的事件循环中创建 future
            future = asyncio.ensure_future(_ask_ai())
            # 这里需要在 async context 中 await
            # 由于 action 可能是同步调用，需要特殊处理
            return None  # 在同步上下文中暂时无法使用 AI
        else:
            return loop.run_until_complete(_ask_ai())
    except Exception as e:
        logger.warning(f"AI coord detection failed: {e}")
        return None


def _ocr_text(image) -> Optional[str]:
    """
    对裁剪的图像做 OCR，识别文字
    支持 paddleocr / easyocr / tesseract
    """
    try:
        # 优先尝试 PaddleOCR（中文识别更好）
        from paddleocr import PaddleOCR
        ocr = PaddleOCR(use_angle_cls=False, lang="ch", show_log=False)
        result = ocr.ocr(image, cls=False)
        if result and result[0]:
            texts = [line[1][0] for line in result[0]]
            return " ".join(texts)
    except ImportError:
        pass

    try:
        # 回退到 easyocr
        import easyocr
        reader = easyocr.Reader(["ch_sim", "en"], gpu=False)
        results = reader.readtext(image, detail=0)
        return " ".join(results)
    except ImportError:
        pass

    logger.warning("No OCR engine available (install paddleocr or easyocr)")
    return None


def _parse_coord_text(text: str) -> Optional[Tuple[str, int, int]]:
    """
    解析坐标文本
    梦幻西游实际格式:
      - 方括号: [1317, 889]  ← 屏幕左上角
      - 场景名在上方: 画中界·壹指画 / 黄叶(夜)
      - 也兼容圆括号: 长安城(128, 56)
    """
    # 格式1: 场景名[数字, 数字]（梦幻西游实际格式，如 "长安城[434, 215]"）
    bracket_pattern = r"([\u4e00-\u9fa5·]+)\s*\[\s*(\d+)\s*[,，]\s*(\d+)\s*\]"
    match = re.search(bracket_pattern, text)
    if match:
        return (match.group(1), int(match.group(2)), int(match.group(3)))

    # 格式1b: 只有方括号坐标，无场景名
    bare_bracket = r"\[\s*(\d+)\s*[,，]\s*(\d+)\s*\]"
    match = re.search(bare_bracket, text)
    if match:
        scene_pattern = r"([\u4e00-\u9fa5·]+)"
        scene_match = re.search(scene_pattern, text)
        scene = scene_match.group(1) if scene_match else "unknown"
        return (scene, int(match.group(1)), int(match.group(2)))

    # 格式2: 圆括号 场景名(数字, 数字)
    paren_pattern = r"([\u4e00-\u9fa5]+)\s*[\(（]\s*(\d+)\s*[,，]\s*(\d+)\s*[\)）]"
    match = re.search(paren_pattern, text)
    if match:
        return (match.group(1), int(match.group(2)), int(match.group(3)))

    return None


async def action_decide_nav_method(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """根据当前坐标和目标坐标，决定最佳导航方式"""
    ctx = _ctx(runner)
    current = ctx.get("current_coords", {})
    target_scene = step.params.get("target_scene", "")
    target_x = step.params.get("target_x", 0)
    target_y = step.params.get("target_y", 0)
    preferred = step.params.get("preferred_method", "fly_item")

    current_scene = current.get("scene", "")

    # 决策逻辑
    # 优先级: 任务追踪自动寻路 > 大地图NPC点击寻路 > 飞行符 > 大地图坐标点击
    if preferred == "quest_link":
        # 任务追踪面板点击 → 系统自动寻路（最常用）
        method = "quest_link"
        logger.info("Using quest tracker auto-pathfinding")
    elif preferred == "map_npc":
        # Tab大地图点击NPC图标 → 系统自动寻路
        method = "map_npc"
        logger.info("Using world map NPC click pathfinding")
    elif target_scene and target_scene != current_scene:
        # 跨场景: 飞行符
        method = "fly_item"
        logger.info(f"Cross-scene navigation: {current_scene} → {target_scene}, using fly_item")
    else:
        # 同场景: 根据距离选择
        cx, cy = current.get("x", 0), current.get("y", 0)
        distance = abs(cx - target_x) + abs(cy - target_y)
        if distance > 50:
            method = "fly_item"
        elif distance > 15:
            method = "world_map"
        else:
            method = "auto_walk"
        logger.info(
            f"Same-scene nav: distance={distance}, method={method}"
        )

    ctx["nav_method"] = method
    ctx["nav_target"] = {
        "scene": target_scene,
        "x": target_x,
        "y": target_y,
    }
    return True


def action_use_fly_item(runner: "TaskRunner", step: "TaskStep") -> bool:
    """
    使用飞行符或飞行棋导航到目标场景
    流程: 打开背包 → 找到飞行道具 → 使用 → 选择目标场景
    """
    ctx = _ctx(runner)
    nav_method = ctx.get("nav_method", "")
    if nav_method != "fly_item":
        logger.info(f"Skipping fly_item (method={nav_method})")
        return True

    frame = runner.capture.get_frame()
    if frame is None:
        raise RuntimeError("No frame captured")

    # 1. 按 Alt+E 或 B 打开背包
    runner.driver.key_press("alt+e")
    runner.delay.wait("ui")

    # 2. 等待背包面板出现
    for _ in range(10):
        frame = runner.capture.get_frame()
        if runner.detector and runner.detector.detect_label(frame, "bag_panel"):
            break
        runner.delay.wait_ms(300)
    else:
        raise RuntimeError("Bag panel not found")

    # 3. 检测飞行道具
    frame = runner.capture.get_frame()
    fly = runner.detector.detect_label(frame, "flying_item") if runner.detector else None
    if fly is None:
        raise RuntimeError("Flying item not found in bag")

    # 4. 双击使用飞行道具
    cx, cy = int(fly.center[0]), int(fly.center[1])
    runner.driver.double_click(cx, cy)
    runner.delay.wait("ui")

    # 5. 等待场景选择界面出现 → 由 AI 或 YOLO 定位目标场景
    target_scene = ctx.get("nav_target", {}).get("scene", "")
    if target_scene and runner.ai_client:
        # AI 协助点击目标场景名
        frame = runner.capture.get_frame()
        logger.info(f"AI will locate scene: {target_scene}")
        # 实际实现中，AI 会分析场景选择界面并返回点击位置

    return True


def _map_coord_fallback(target_x: int, target_y: int) -> tuple[int, int]:
    """实测校准映射: 游戏坐标 → 客户区像素坐标 (812x663 窗口, 长安城地图)
    校准数据: px(340,290)↔game[231,218], px(580,430)↔game[531,84]
    """
    REF_PX_X, REF_PX_Y = 340, 290
    REF_GAME_X, REF_GAME_Y = 231, 218
    GAME_PER_PX_X = 1.25     # game_x 增 → px_x 增
    GAME_PER_PX_Y = -0.957   # game_y 增 → px_y 减
    px = int(REF_PX_X + (target_x - REF_GAME_X) / GAME_PER_PX_X)
    py = int(REF_PX_Y + (target_y - REF_GAME_Y) / GAME_PER_PX_Y)
    return px, py


def action_map_click_target(runner: "TaskRunner", step: "TaskStep") -> bool:
    """
    打开大地图 → 点击目标坐标位置
    """
    ctx = _ctx(runner)
    nav_method = ctx.get("nav_method", "")
    if nav_method not in ("world_map", ""):
        logger.info(f"Skipping world_map (method={nav_method})")
        return True

    target = ctx.get("nav_target", {})
    target_x = step.params.get("target_x") or target.get("x", 0)
    target_y = step.params.get("target_y") or target.get("y", 0)

    # 1. 按 Tab 打开大地图
    runner.driver.key_press("tab")
    runner.delay.wait("ui")

    # 2. 等待大地图面板出现（Tab 大地图覆盖屏幕中央）
    map_panel = None
    for _ in range(10):
        frame = runner.capture.get_frame()
        if runner.detector:
            map_panel = runner.detector.detect_label(frame, "world_map_panel")
            if map_panel:
                break
        runner.delay.wait_ms(300)
    else:
        raise RuntimeError("World map panel not found")

    # 3. 计算地图上的点击位置
    # 坐标均为客户区内坐标，窗口屏幕位置不影响映射
    # 有 YOLO 检测时优先用面板 bbox 动态定位
    if runner.detector:
        frame = runner.capture.get_frame()
        map_panel = runner.detector.detect_label(frame, "world_map_panel")
        if map_panel:
            mx1, my1, mx2, my2 = [int(v) for v in map_panel.bbox]
            # TODO: 面板内坐标映射待更多场景标定
            map_w, map_h = mx2 - mx1, my2 - my1
            map_max_coord = 300
            click_x = mx1 + int(target_x / map_max_coord * map_w)
            click_y = my1 + int(target_y / map_max_coord * map_h)
            logger.info(f"YOLO map panel ({mx1},{my1})-({mx2},{my2}) -> click ({click_x},{click_y})")
        else:
            logger.warning("YOLO map panel not found, fallback to calibration")
            click_x, click_y = _map_coord_fallback(target_x, target_y)
    else:
        click_x, click_y = _map_coord_fallback(target_x, target_y)

    # 4. 点击目标位置
    runner.driver.click(click_x, click_y)
    runner.delay.wait("ui")

    # 5. 关闭地图
    runner.driver.key_press("tab")
    runner.delay.wait_ms(500)

    return True


async def action_wait_arrive(runner: "TaskRunner", step: "TaskStep") -> bool:
    """等待角色移动到目标坐标附近"""
    target_x = step.params.get("target_x", 0)
    target_y = step.params.get("target_y", 0)
    tolerance = step.params.get("tolerance", 3)
    timeout = step.params.get("timeout_seconds", 60)

    ctx = _ctx(runner)
    target = ctx.get("nav_target", {})
    if not target_x:
        target_x = target.get("x", 0)
    if not target_y:
        target_y = target.get("y", 0)

    start = time.time()
    while time.time() - start < timeout:
        frame = runner.capture.get_frame()
        if frame is None:
            await asyncio.sleep(1)
            continue

        coords = _detect_coords_yolo(runner, frame)
        if coords:
            _, cx, cy = coords
            if abs(cx - target_x) <= tolerance and abs(cy - target_y) <= tolerance:
                logger.info(f"Arrived at ({cx}, {cy}), target=({target_x}, {target_y})")
                return True
            logger.debug(f"Moving... current=({cx},{cy}), target=({target_x},{target_y})")

        # 检查是否被战斗打断
        if runner.detector:
            battle = runner.detector.detect_label(frame, "battle_scene")
            if battle and battle.confidence > 0.7:
                logger.warning("Battle encountered during navigation!")
                ctx["interrupted_by_battle"] = True
                return False

        # 检查是否卡住（加载画面）
        if runner.detector:
            loading = runner.detector.detect_label(frame, "loading_screen")
            if loading:
                logger.info("Loading screen detected, waiting...")
                await asyncio.sleep(3)
                continue

        await asyncio.sleep(2)

    raise RuntimeError(f"Navigation timeout ({timeout}s)")


# ======================================================================
# 模块二: 任务接取
# ======================================================================

def action_check_quest_tracker(runner: "TaskRunner", step: "TaskStep") -> bool:
    """读取右侧任务追踪面板的当前任务列表"""
    ctx = _ctx(runner)
    frame = runner.capture.get_frame()
    if frame is None:
        raise RuntimeError("No frame captured")

    # 检测任务追踪面板
    if runner.detector:
        tracker = runner.detector.detect_label(frame, "quest_tracker")
        if tracker:
            ctx["quest_tracker_visible"] = True
            ctx["quest_tracker_bbox"] = tracker.bbox
            logger.info("Quest tracker panel detected")

            # 检测面板中的 NPC 链接
            links = [
                d for d in runner.detector.detect(frame)
                if d.label == "quest_npc_link"
            ]
            ctx["quest_links"] = [
                {"center": d.center, "confidence": d.confidence}
                for d in links
            ]
            logger.info(f"Found {len(links)} quest NPC links")
        else:
            ctx["quest_tracker_visible"] = False

    return True


async def action_navigate_to_npc(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """导航到任务 NPC（优先使用任务追踪面板的自动寻路链接）"""
    ctx = _ctx(runner)
    use_quest_link = step.params.get("use_quest_link", True)

    # 方案A: 点击任务追踪面板中的 NPC 链接（自动寻路）
    if use_quest_link and ctx.get("quest_links"):
        link = ctx["quest_links"][0]  # 第一个链接
        cx, cy = int(link["center"][0]), int(link["center"][1])
        runner.driver.click(cx, cy)
        runner.delay.wait("ui")
        logger.info(f"Clicked quest NPC link at ({cx}, {cy})")

        # 等待寻路开始
        await asyncio.sleep(1)
        return True

    # 方案B: 手动导航（需要知道 NPC 坐标）
    npc_name = step.params.get("npc_name", "")
    logger.info(f"Manual navigation to NPC: {npc_name}")

    # 这里可以调用 navigate 任务的 action 或者通过 AI 协助
    if runner.ai_client:
        frame = runner.capture.get_frame()
        from shared.models import TaskStep as TS
        suggestion = await runner.ai_client.suggest(
            frame=frame,
            step=TS(
                id="find_npc", name=f"找到NPC: {npc_name}",
                action="navigate", params={"npc_name": npc_name}
            ),
            failure_history=[],
        )
        if suggestion and suggestion.target:
            tx, ty = int(suggestion.target[0]), int(suggestion.target[1])
            runner.driver.click(tx, ty)
            return True

    raise RuntimeError(f"Cannot navigate to NPC: {npc_name}")


async def action_click_npc(runner: "TaskRunner", step: "TaskStep") -> bool:
    """
    点击目标 NPC 打开对话框
    流程:
      1. F9 屏蔽其他玩家（避免误点玩家，同时角色移动失效）
      2. 检测并点击目标 NPC
      3. 等待对话框弹出
      4. F9 恢复玩家显示
    """
    npc_name = step.params.get("npc_name", "")
    max_wait = step.params.get("max_wait_seconds", 30)

    # 1. F9 屏蔽其他玩家（保持屏蔽即可，不恢复）
    skills.press_key(runner, "f9")
    runner.delay.wait("ui")
    logger.info("F9: 已屏蔽其他玩家，准备点击 NPC")

    # 2. 定位并点击 NPC：YOLO(名字→头顶标记) 优先，5s 后回退 AI 视觉
    start = time.time()
    clicked = False
    while time.time() - start < max_wait:
        if skills.detect_and_click(runner, "npc_name"):
            clicked = True
            break
        if skills.detect_and_click(runner, "npc_marker", offset_y=15):
            clicked = True
            break
        if runner.ai_client and time.time() - start > 5:
            if await skills.ai_locate_and_click(
                runner,
                f"请在屏幕上找到 NPC「{npc_name}」并返回身体点击坐标。"
                "已按 F9 屏蔽其他玩家，NPC 应更易辨认。",
                name="locate_npc",
            ):
                clicked = True
                break
        await asyncio.sleep(1)

    if not clicked:
        raise RuntimeError(f"未找到 NPC '{npc_name}'（{max_wait}s 内）")

    # 3. 等待对话框弹出（检测不到也可能已打开，类别未训练时放行）
    dialog = await skills.wait_for_label(runner, "quest_dialog", timeout=5.0)
    if dialog:
        logger.info("NPC 对话框已打开")
    else:
        logger.warning("未检测到对话框，假定已打开（quest_dialog 类别可能未训练）")
    return True


async def action_handle_quest_dialog(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """
    处理任务对话框（小逻辑堆砌）:
      wait_for_label(对话框) → ai_locate_and_click(按钮) → detect_and_click(YOLO兜底)
    """
    dialog_action = step.params.get("dialog_action", "accept")

    if await skills.wait_for_label(runner, "quest_dialog", timeout=7.5) is None:
        raise RuntimeError("任务对话框未出现")
    runner.delay.wait("ui")

    # AI 优先定位按钮
    label_cn = "接受/领取" if dialog_action == "accept" else "完成"
    if await skills.ai_locate_and_click(
        runner,
        f"请在对话框中找到'{label_cn}'相关按钮并返回点击坐标。",
        name="quest_dialog_btn",
    ):
        return True

    # YOLO 兜底
    btn_label = "quest_accept_btn" if dialog_action == "accept" else "quest_confirm_btn"
    if skills.detect_and_click(runner, btn_label):
        runner.delay.wait("ui")
        return True

    raise RuntimeError("找不到对话框按钮")


async def action_close_dialog(runner: "TaskRunner", step: "TaskStep") -> bool:
    """
    关闭对话框（小逻辑堆砌）:
      close_dialog 技能 = detect_and_click(关闭按钮) 或 ESC → 验证消失
    """
    dialog_label = step.params.get("dialog_label", "quest_dialog")
    close_label = step.params.get("close_label", "btn_close")
    closed = await skills.close_dialog(
        runner, dialog_label=dialog_label, close_label=close_label
    )
    if not closed:
        logger.warning("对话框可能未关闭（检测不确定）")
    return True


def action_verify_quest_accepted(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """验证任务是否成功接取（检查任务追踪面板）"""
    runner.delay.wait_ms(1000)

    frame = runner.capture.get_frame()
    if frame is None:
        raise RuntimeError("No frame captured")

    if runner.detector:
        tracker = runner.detector.detect_label(frame, "quest_tracker")
        if tracker:
            logger.info("Quest tracker updated, quest likely accepted")
            return True

    # 也检查是否有任务对话框关闭（说明已完成操作）
    if runner.detector:
        dialog = runner.detector.detect_label(frame, "quest_dialog")
        if dialog is None:
            logger.info("Quest dialog closed, operation completed")
            return True

    raise RuntimeError("Cannot verify quest acceptance")


# ======================================================================
# 模块三: 战斗处理
# ======================================================================

async def action_detect_battle(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """检测是否进入战斗场景"""
    timeout = step.params.get("timeout_seconds", 5)
    start = time.time()

    while time.time() - start < timeout:
        frame = runner.capture.get_frame()
        if frame is None:
            await asyncio.sleep(0.3)
            continue

        if runner.detector:
            battle = runner.detector.detect_label(frame, "battle_scene")
            if battle and battle.confidence > 0.6:
                _ctx(runner)["in_battle"] = True
                _ctx(runner)["battle_round"] = 0
                logger.info("Battle scene detected!")
                return True

        await asyncio.sleep(0.5)

    logger.info("No battle scene detected")
    return False


async def action_read_battle_state(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """
    读取当前战斗状态:
    - 己方 HP/MP
    - 敌方数量和 HP
    - 是否轮到自己操作
    - 当前回合数
    """
    frame = runner.capture.get_frame()
    if frame is None:
        raise RuntimeError("No frame captured")

    ctx = _ctx(runner)
    state: Dict = {}

    if runner.detector:
        detections = runner.detector.detect(frame)

        # 统计敌方目标数量
        enemies = [d for d in detections if d.label == "target_enemy"]
        allies = [d for d in detections if d.label == "target_ally"]
        state["enemy_count"] = len(enemies)
        state["ally_count"] = len(allies)
        state["enemies"] = [
            {"center": d.center, "confidence": d.confidence}
            for d in enemies
        ]
        state["allies"] = [
            {"center": d.center, "confidence": d.confidence}
            for d in allies
        ]

        # 检测己方血条/蓝条
        hp_bar = next(
            (d for d in detections if d.label == "hp_bar_self"), None
        )
        mp_bar = next(
            (d for d in detections if d.label == "mp_bar_self"), None
        )
        if hp_bar:
            state["hp_ratio"] = _estimate_bar_ratio(hp_bar.bbox)
        if mp_bar:
            state["mp_ratio"] = _estimate_bar_ratio(mp_bar.bbox)

        # 检测攻击按钮是否可见（判断是否轮到自己）
        btn_attack = next(
            (d for d in detections if d.label == "btn_attack"), None
        )
        state["my_turn"] = btn_attack is not None and btn_attack.confidence > 0.5

        # 检测敌方血条
        enemy_hp_bars = [d for d in detections if d.label == "hp_bar_enemy"]
        state["enemy_hp_bars"] = [
            {"center": d.center, "ratio": _estimate_bar_ratio(d.bbox)}
            for d in enemy_hp_bars
        ]

    ctx["battle_state"] = state
    ctx["battle_round"] = ctx.get("battle_round", 0) + 1
    logger.info(
        f"Battle state: round={ctx['battle_round']}, "
        f"enemies={state.get('enemy_count', '?')}, "
        f"my_turn={state.get('my_turn', '?')}, "
        f"hp={state.get('hp_ratio', '?')}, "
        f"mp={state.get('mp_ratio', '?')}"
    )
    return True


def _estimate_bar_ratio(bbox: List[float]) -> float:
    """
    根据血条/蓝条的 bbox 估算比例
    实际需要通过颜色分析计算填充比例
    这里先用宽度作为参考（后续用像素颜色统计优化）
    """
    # TODO: 用颜色分析替换简单的 bbox 宽度估算
    # 血条的实际填充比例需要分析红色/绿色/蓝色像素比例
    return 0.8  # 暂时返回默认值，待训练数据完善后用颜色分析


async def action_battle_decide(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """
    根据门派 + 当前状态决策战斗操作
    决策结果存入 ctx["battle_decision"]
    """
    ctx = _ctx(runner)
    state = ctx.get("battle_state", {})
    mhxy_class = step.params.get("mhxy_class", "")
    strategy_mode = step.params.get("strategy_mode", "auto")

    hp_ratio = state.get("hp_ratio", 1.0)
    mp_ratio = state.get("mp_ratio", 1.0)
    enemy_count = state.get("enemy_count", 1)

    hp_threshold = step.params.get("hp_heal_threshold", 0.4)
    mp_threshold = step.params.get("mp_conserve_threshold", 0.2)
    aoe_threshold = step.params.get("aoe_enemy_threshold", 3)

    # 默认决策
    decision = {
        "action_type": "attack",
        "spell_name": "",
        "target_type": "enemy",
        "target_index": 0,
    }

    # 加载门派策略（从 game config）
    strategy = _get_class_strategy(mhxy_class)
    role = strategy.get("role", "physical_dps") if strategy else "physical_dps"

    # ---- 规则引擎 ----

    # 规则1: 血量危急 → 辅助门派治疗，其他门派使用物品
    if hp_ratio < hp_threshold:
        if role == "healer":
            decision["action_type"] = "spell"
            decision["spell_name"] = strategy.get("single_heal", "")
            decision["target_type"] = "ally"
            decision["target_index"] = _find_lowest_hp_ally(state)
        else:
            decision["action_type"] = "item"
            decision["target_type"] = "self"
        logger.info(f"Low HP ({hp_ratio:.0%}), decision: {decision['action_type']}")

    # 规则2: 蓝量不足 → 切换物理攻击
    elif mp_ratio < mp_threshold and role in ("magic_dps", "sealer"):
        decision["action_type"] = "attack"
        decision["target_type"] = "enemy"
        logger.info(f"Low MP ({mp_ratio:.0%}), switching to physical attack")

    # 规则3: 多敌人 → AOE
    elif enemy_count >= aoe_threshold:
        if role == "physical_dps":
            aoe = strategy.get("aoe_skill", "")
            if aoe:
                decision["action_type"] = "skill"
                decision["spell_name"] = aoe
            else:
                decision["action_type"] = "attack"
        elif role == "magic_dps":
            aoe = strategy.get("aoe_spell", "")
            if aoe:
                decision["action_type"] = "spell"
                decision["spell_name"] = aoe
            else:
                decision["action_type"] = "spell"
                decision["spell_name"] = strategy.get("single_spell", "")
        elif role == "sealer":
            seal = strategy.get("seal_spell", "")
            if seal:
                decision["action_type"] = "spell"
                decision["spell_name"] = seal
        elif role == "healer":
            # 辅助门派: 先治疗队友，没人要治疗就普攻
            if _any_ally_needs_heal(state, hp_threshold):
                decision["action_type"] = "spell"
                decision["spell_name"] = strategy.get("heal_spell", "")
                decision["target_type"] = "ally"
                decision["target_index"] = _find_lowest_hp_ally(state)
            else:
                decision["action_type"] = "attack"
        logger.info(
            f"AOE scenario ({enemy_count} enemies), "
            f"decision: {decision['action_type']} {decision['spell_name']}"
        )

    # 规则4: 常规单体
    else:
        if role == "physical_dps":
            decision["action_type"] = "attack"
        elif role == "magic_dps":
            decision["action_type"] = "spell"
            decision["spell_name"] = strategy.get("single_spell", "")
        elif role == "sealer":
            decision["action_type"] = "spell"
            decision["spell_name"] = strategy.get("single_seal", "")
        elif role == "healer":
            if _any_ally_needs_heal(state, hp_threshold):
                decision["action_type"] = "spell"
                decision["spell_name"] = strategy.get("single_heal", "")
                decision["target_type"] = "ally"
                decision["target_index"] = _find_lowest_hp_ally(state)
            else:
                decision["action_type"] = "attack"
        elif role in ("physical_support", "debuffer"):
            decision["action_type"] = "attack"

    # AI 覆盖（如果可用且决策不够自信）
    if runner.ai_client and strategy_mode == "auto":
        frame = runner.capture.get_frame()
        from shared.models import TaskStep as TS
        suggestion = await runner.ai_client.suggest(
            frame=frame,
            step=TS(
                id="battle_decide", name="战斗决策",
                action="battle", params={
                    "class": mhxy_class, "role": role,
                    "hp": hp_ratio, "mp": mp_ratio,
                    "enemies": enemy_count,
                    "rule_decision": decision["action_type"],
                }
            ),
            failure_history=[],
        )
        if suggestion and suggestion.confidence > 0.85:
            ai_action = suggestion.params.get("action_type", "")
            if ai_action and ai_action != decision["action_type"]:
                logger.info(
                    f"AI overrides: {decision['action_type']} → {ai_action} "
                    f"(confidence={suggestion.confidence:.2f})"
                )
                decision["action_type"] = ai_action
                if suggestion.params.get("spell_name"):
                    decision["spell_name"] = suggestion.params["spell_name"]

    ctx["battle_decision"] = decision
    logger.info(f"Battle decision: {decision}")
    return True


def _get_class_strategy(mhxy_class: str) -> Optional[Dict]:
    """从 game config 加载门派战斗策略"""
    try:
        from shared.config_loader import ConfigLoader
        loader = ConfigLoader(profiles_dir="profiles")
        game_config = loader._load_yaml("profiles/games/mhxy.yaml")
        strategies = game_config.get("class_battle_strategy", {})
        return strategies.get(mhxy_class)
    except Exception:
        return None


def _find_lowest_hp_ally(state: Dict) -> int:
    """找到血量最低的队友索引"""
    # TODO: 实际实现需要分析每个队友的血条
    return 0


def _any_ally_needs_heal(state: Dict, threshold: float) -> bool:
    """检查是否有队友需要治疗"""
    # TODO: 实际实现需要分析队友血条
    return False


async def action_battle_execute(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """
    执行战斗决策:
    1. 点击对应操作按钮（攻击/法术/特技/防御/物品）
    2. 如果是法术/特技，在弹出面板中选择具体技能
    3. 选择目标
    """
    ctx = _ctx(runner)
    decision = ctx.get("battle_decision", {})
    action_type = decision.get("action_type", step.params.get("action_type", "attack"))
    spell_name = decision.get("spell_name", step.params.get("spell_name", ""))
    target_type = decision.get("target_type", step.params.get("target_type", "enemy"))
    target_index = decision.get("target_index", step.params.get("target_index", 0))

    frame = runner.capture.get_frame()
    if frame is None:
        raise RuntimeError("No frame captured")

    # ---- 1. 点击操作按钮 ----
    btn_label_map = {
        "attack": "btn_attack",
        "spell": "btn_spell",
        "skill": "btn_skill",
        "defend": "btn_defend",
        "item": "btn_item",
        "escape": "btn_escape",
    }
    btn_label = btn_label_map.get(action_type, "btn_attack")

    if runner.detector:
        btn = runner.detector.detect_label(frame, btn_label)
        if btn:
            cx, cy = int(btn.center[0]), int(btn.center[1])
            runner.driver.click(cx, cy)
            runner.delay.wait("ui")
        else:
            raise RuntimeError(f"Battle button not found: {btn_label}")
    else:
        raise RuntimeError("Detector required for battle")

    # ---- 2. 选择法术/特技（如果需要） ----
    if action_type in ("spell", "skill") and spell_name:
        await asyncio.sleep(0.5)
        frame = runner.capture.get_frame()

        # 尝试用 AI 定位具体法术图标
        if runner.ai_client:
            from shared.models import TaskStep as TS
            suggestion = await runner.ai_client.suggest(
                frame=frame,
                step=TS(
                    id="select_spell", name=f"选择法术: {spell_name}",
                    action="click", params={"spell_name": spell_name}
                ),
                failure_history=[],
            )
            if suggestion and suggestion.target:
                sx, sy = int(suggestion.target[0]), int(suggestion.target[1])
                runner.driver.click(sx, sy)
                runner.delay.wait("ui")

        # 回退: 检测 spell_icon / skill_icon 列表并点击第一个
        elif runner.detector:
            icon_label = "spell_icon" if action_type == "spell" else "skill_icon"
            icons = sorted(
                [d for d in runner.detector.detect(frame) if d.label == icon_label],
                key=lambda d: (d.center[1], d.center[0]),
            )
            if icons:
                target_icon = icons[0]  # 默认选第一个
                ix, iy = int(target_icon.center[0]), int(target_icon.center[1])
                runner.driver.click(ix, iy)
                runner.delay.wait("ui")

    # ---- 3. 选择目标 ----
    if action_type not in ("defend", "escape"):
        await asyncio.sleep(0.3)
        frame = runner.capture.get_frame()

        target_label = "target_enemy" if target_type == "enemy" else "target_ally"
        if runner.detector:
            targets = sorted(
                [d for d in runner.detector.detect(frame) if d.label == target_label],
                key=lambda d: d.center[0],
            )
            if targets:
                idx = min(target_index, len(targets) - 1)
                tx, ty = int(targets[idx].center[0]), int(targets[idx].center[1])
                runner.driver.click(tx, ty)
                runner.delay.wait("ui")
                logger.info(
                    f"Target selected: {target_label}[{idx}] at ({tx}, {ty})"
                )

    return True


async def action_pet_action(runner: "TaskRunner", step: "TaskStep") -> bool:
    """处理宠物回合操作"""
    pet_strategy = step.params.get("pet_strategy", "auto")

    # 等待宠物面板出现
    for _ in range(10):
        frame = runner.capture.get_frame()
        if runner.detector:
            pet = runner.detector.detect_label(frame, "pet_panel")
            if pet:
                break
        await asyncio.sleep(0.5)
    else:
        # 没有宠物面板出现，可能不需要操作
        logger.info("No pet panel, skipping pet action")
        return True

    frame = runner.capture.get_frame()
    if runner.detector:
        if pet_strategy in ("auto", "attack"):
            btn = runner.detector.detect_label(frame, "btn_pet_attack")
            if btn:
                cx, cy = int(btn.center[0]), int(btn.center[1])
                runner.driver.click(cx, cy)
                runner.delay.wait("ui")
                return True

        if pet_strategy == "skill":
            btn = runner.detector.detect_label(frame, "btn_pet_skill")
            if btn:
                cx, cy = int(btn.center[0]), int(btn.center[1])
                runner.driver.click(cx, cy)
                runner.delay.wait("ui")
                return True

    # 默认点击宠物攻击
    logger.info("Pet action: default attack")
    return True


async def action_wait_round_end(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """等待当前回合结算完毕（动画播放完）"""
    timeout = step.params.get("timeout_seconds", 30)
    start = time.time()

    while time.time() - start < timeout:
        frame = runner.capture.get_frame()
        if frame is None:
            await asyncio.sleep(0.5)
            continue

        if runner.detector:
            # 回合结束标志: 攻击按钮重新出现 或 战斗结束
            btn = runner.detector.detect_label(frame, "btn_attack")
            if btn and btn.confidence > 0.5:
                logger.info("Next round ready (attack button visible)")
                return True

            # 战斗结束
            battle = runner.detector.detect_label(frame, "battle_scene")
            if battle is None or battle.confidence < 0.3:
                logger.info("Battle ended during round wait")
                _ctx(runner)["in_battle"] = False
                return True

        await asyncio.sleep(1)

    raise RuntimeError(f"Round end timeout ({timeout}s)")


async def action_check_battle_end(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """
    检查战斗是否结束
    如果未结束且未超过最大回合数，设置 loop_to 标记
    """
    ctx = _ctx(runner)
    max_rounds = step.params.get("max_rounds", 30)
    loop_to = step.params.get("loop_to", "battle_s02")

    frame = runner.capture.get_frame()
    if frame is None:
        return True

    in_battle = False
    if runner.detector:
        battle = runner.detector.detect_label(frame, "battle_scene")
        in_battle = battle is not None and battle.confidence > 0.5

    current_round = ctx.get("battle_round", 0)

    if not in_battle:
        logger.info(f"Battle ended after {current_round} rounds")
        ctx["in_battle"] = False
        return True

    if current_round >= max_rounds:
        logger.warning(f"Max rounds ({max_rounds}) reached, ending battle loop")
        ctx["in_battle"] = False
        return True

    # 战斗继续: 设置循环标记
    # TaskRunner 需要支持 loop_to 机制（需要扩展）
    ctx["battle_loop_to"] = loop_to
    logger.info(f"Battle continues, round {current_round}, looping to {loop_to}")
    return True


def action_battle_cleanup(runner: "TaskRunner", step: "TaskStep") -> bool:
    """战斗结束后清理: 关闭结算界面、领取奖励等"""
    auto_close = step.params.get("auto_close_dialogs", True)
    ctx = _ctx(runner)

    if not auto_close:
        return True

    # 多次尝试关闭可能弹出的对话框
    for _ in range(5):
        frame = runner.capture.get_frame()
        if frame is None:
            break

        if runner.detector:
            # 检测弹出对话框并关闭
            popup = runner.detector.detect_label(frame, "dialog_popup")
            if popup:
                close_btn = runner.detector.detect_label(frame, "btn_close")
                if close_btn:
                    cx, cy = int(close_btn.center[0]), int(close_btn.center[1])
                    runner.driver.click(cx, cy)
                    runner.delay.wait("ui")
                    continue

                # 点击确认按钮
                confirm = runner.detector.detect_label(frame, "btn_confirm")
                if confirm:
                    cx, cy = int(confirm.center[0]), int(confirm.center[1])
                    runner.driver.click(cx, cy)
                    runner.delay.wait("ui")
                    continue
            else:
                # 没有弹窗了
                break

        runner.delay.wait_ms(500)

    ctx["in_battle"] = False
    ctx["battle_round"] = 0
    logger.info("Battle cleanup completed")
    return True


# ======================================================================
# 模块四: 山河画境
# ======================================================================

async def action_shanhe_select_dialog_option(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """
    在女娲精魄 NPC 对话框中选择目标选项。
    对话框底部有多个蓝色/黄色高亮文字选项，点击对应选项。

    视频中观察到的对话选项:
      - "我要前往山河画境·表（组队挑战）"
      - "我想看看别人山河画境·里（单人挑战）"
      - "我想看看别人的记录"
      - "我想了解一些其他..."
    """
    target_keyword = step.params.get("target_keyword", "山河画境")
    fallback_keyword = step.params.get("fallback_keyword", "")

    # 等待对话框出现
    for _ in range(15):
        frame = runner.capture.get_frame()
        if runner.detector:
            dialog = runner.detector.detect_label(frame, "quest_dialog")
            if dialog and dialog.confidence > 0.5:
                break
        await asyncio.sleep(0.5)
    else:
        raise RuntimeError("NPC dialog not appeared")

    runner.delay.wait("ui")
    frame = runner.capture.get_frame()

    # AI 分析对话框，找到包含关键词的选项并点击
    if runner.ai_client:
        from shared.models import TaskStep as TS
        suggestion = await runner.ai_client.suggest(
            frame=frame,
            step=TS(
                id="shanhe_dialog", name="选择山河画境对话选项",
                action="click", params={"target_keyword": target_keyword},
            ),
            failure_history=[
                f"请在NPC对话框中找到包含'{target_keyword}'的选项，"
                "返回该选项文字的点击坐标。对话选项通常在对话框底部，"
                "以蓝色或黄色高亮文字显示。"
            ],
        )
        if suggestion and suggestion.target and suggestion.confidence > 0.5:
            tx, ty = int(suggestion.target[0]), int(suggestion.target[1])
            runner.driver.click(tx, ty)
            runner.delay.wait("ui")
            logger.info(f"Clicked dialog option '{target_keyword}' at ({tx}, {ty})")
            return True

    # YOLO 检测对话框中的可点击选项
    if runner.detector:
        options = [
            d for d in runner.detector.detect(frame)
            if d.label in ("dialog_option", "quest_accept_btn", "btn_confirm")
        ]
        if options:
            # 点击第一个检测到的选项
            opt = options[0]
            cx, cy = int(opt.center[0]), int(opt.center[1])
            runner.driver.click(cx, cy)
            runner.delay.wait("ui")
            logger.info(f"Clicked dialog option at ({cx}, {cy})")
            return True

    raise RuntimeError(f"Dialog option '{target_keyword}' not found")


async def action_shanhe_select_difficulty(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """
    在山河画境面板中选择进阶难度和模式。

    面板结构（视频观察）:
      - 即将挑战: [进阶XX] （下拉框）
      - 敌方抗性: +XXX%
      - 敌方伤害结果: +XXX%
      - 获得奖励: +XXX%
      - [ ] 开启闯锻模式?
      - [ ] 开启军略模式?
      - [准备好了]

    难度选择下拉框: 点击后展开网格 1~40，点击目标数字。
    """
    target_diff = step.params.get("target_difficulty", 26)
    enable_chuanduan = step.params.get("enable_chuanduan", True)
    enable_junlue = step.params.get("enable_junlue", True)

    # 等待山河画境面板出现
    for _ in range(15):
        frame = runner.capture.get_frame()
        if runner.detector:
            panel = runner.detector.detect_label(frame, "shanhe_panel")
            if panel and panel.confidence > 0.5:
                break
        # 也用 AI 检测面板标题 "山河画境"
        if runner.ai_client:
            from shared.models import TaskStep as TS
            suggestion = await runner.ai_client.suggest(
                frame=frame,
                step=TS(
                    id="detect_panel", name="检测山河画境面板",
                    action="detect", params={},
                ),
                failure_history=["请确认屏幕上是否出现'山河画境'面板"],
            )
            if suggestion and suggestion.confidence > 0.7:
                break
        await asyncio.sleep(0.5)
    else:
        raise RuntimeError("山河画境 panel not appeared")

    runner.delay.wait("ui")

    # ---- 1. 点击难度下拉框 ----
    frame = runner.capture.get_frame()
    if runner.ai_client:
        from shared.models import TaskStep as TS
        suggestion = await runner.ai_client.suggest(
            frame=frame,
            step=TS(
                id="click_dropdown", name="点击进阶难度下拉框",
                action="click", params={},
            ),
            failure_history=[
                "请找到'即将挑战: 进阶XX'旁边的下拉框/下拉箭头，返回点击坐标"
            ],
        )
        if suggestion and suggestion.target:
            tx, ty = int(suggestion.target[0]), int(suggestion.target[1])
            runner.driver.click(tx, ty)
            runner.delay.wait("ui")

    # ---- 2. 在展开的难度网格中点击目标数字 ----
    await asyncio.sleep(0.5)
    frame = runner.capture.get_frame()
    if runner.ai_client:
        suggestion = await runner.ai_client.suggest(
            frame=frame,
            step=TS(
                id="select_diff", name=f"选择进阶{target_diff}",
                action="click", params={"target_difficulty": target_diff},
            ),
            failure_history=[
                f"难度选择网格已展开（数字1~40排列），请找到数字'{target_diff}'并返回点击坐标"
            ],
        )
        if suggestion and suggestion.target:
            tx, ty = int(suggestion.target[0]), int(suggestion.target[1])
            runner.driver.click(tx, ty)
            runner.delay.wait("ui")
            logger.info(f"Selected difficulty {target_diff}")

    # ---- 3. 勾选闯锻模式 ----
    await asyncio.sleep(0.3)
    if enable_chuanduan:
        frame = runner.capture.get_frame()
        if runner.ai_client:
            suggestion = await runner.ai_client.suggest(
                frame=frame,
                step=TS(
                    id="check_chuanduan", name="勾选闯锻模式",
                    action="click", params={},
                ),
                failure_history=[
                    "请找到'开启闯锻模式'旁边的勾选框，如果未勾选则返回点击坐标，"
                    "如果已勾选则返回 confidence=0 表示不需要操作"
                ],
            )
            if suggestion and suggestion.target and suggestion.confidence > 0.5:
                tx, ty = int(suggestion.target[0]), int(suggestion.target[1])
                runner.driver.click(tx, ty)
                runner.delay.wait("ui")
                logger.info("Enabled 闯锻模式")

    # ---- 4. 勾选军略模式 ----
    await asyncio.sleep(0.3)
    if enable_junlue:
        frame = runner.capture.get_frame()
        if runner.ai_client:
            suggestion = await runner.ai_client.suggest(
                frame=frame,
                step=TS(
                    id="check_junlue", name="勾选军略模式",
                    action="click", params={},
                ),
                failure_history=[
                    "请找到'开启军略模式'旁边的勾选框，如果未勾选则返回点击坐标，"
                    "如果已勾选则返回 confidence=0 表示不需要操作"
                ],
            )
            if suggestion and suggestion.target and suggestion.confidence > 0.5:
                tx, ty = int(suggestion.target[0]), int(suggestion.target[1])
                runner.driver.click(tx, ty)
                runner.delay.wait("ui")
                logger.info("Enabled 军略模式")

    ctx = _ctx(runner)
    ctx["shanhe_difficulty"] = target_diff
    ctx["shanhe_chuanduan"] = enable_chuanduan
    ctx["shanhe_junlue"] = enable_junlue
    return True


async def action_shanhe_click_ready(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """
    点击山河画境面板的"准备好了"按钮进入副本。
    按钮在面板底部，蓝色背景白色文字。
    """
    button_text = step.params.get("button_text", "准备好了")

    frame = runner.capture.get_frame()
    if frame is None:
        raise RuntimeError("No frame captured")

    # AI 定位按钮
    if runner.ai_client:
        from shared.models import TaskStep as TS
        suggestion = await runner.ai_client.suggest(
            frame=frame,
            step=TS(
                id="click_ready", name=f"点击'{button_text}'",
                action="click", params={"button_text": button_text},
            ),
            failure_history=[
                f"请在山河画境面板底部找到'{button_text}'按钮并返回点击坐标"
            ],
        )
        if suggestion and suggestion.target:
            tx, ty = int(suggestion.target[0]), int(suggestion.target[1])
            runner.driver.click(tx, ty)
            runner.delay.wait("ui")
            logger.info(f"Clicked '{button_text}' at ({tx}, {ty})")
            return True

    # YOLO 检测确认按钮
    if runner.detector:
        btn = runner.detector.detect_label(frame, "btn_confirm")
        if btn:
            cx, cy = int(btn.center[0]), int(btn.center[1])
            runner.driver.click(cx, cy)
            runner.delay.wait("ui")
            logger.info(f"Clicked confirm button at ({cx}, {cy})")
            return True

    raise RuntimeError(f"Button '{button_text}' not found")


async def action_shanhe_wait_scene_enter(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """
    等待场景切换到画中界。
    判断依据: 左上角坐标从"长安城[X,Y]"变为"画中界[20,28]"。
    """
    expected_scene = step.params.get("expected_scene", "画中界")
    timeout = step.params.get("timeout_seconds", 15)

    start = time.time()
    while time.time() - start < timeout:
        frame = runner.capture.get_frame()
        if frame is None:
            await asyncio.sleep(1)
            continue

        # 检测是否有加载画面
        if runner.detector:
            loading = runner.detector.detect_label(frame, "loading_screen")
            if loading:
                logger.info("Loading screen detected, waiting...")
                await asyncio.sleep(2)
                continue

        # 读取坐标判断场景
        coords = _detect_coords_yolo(runner, frame)
        if coords:
            scene, x, y = coords
            if expected_scene in scene:
                logger.info(f"Entered {scene} [{x}, {y}]")
                ctx = _ctx(runner)
                ctx["shanhe_current_scene"] = scene
                ctx["shanhe_coords"] = {"x": x, "y": y}
                return True

        # AI fallback
        if runner.ai_client and time.time() - start > 5:
            coords = _detect_coords_ai(runner, frame)
            if coords:
                scene, x, y = coords
                if expected_scene in scene:
                    logger.info(f"AI detected scene: {scene} [{x}, {y}]")
                    ctx = _ctx(runner)
                    ctx["shanhe_current_scene"] = scene
                    ctx["shanhe_coords"] = {"x": x, "y": y}
                    return True

        await asyncio.sleep(1)

    raise RuntimeError(f"Scene '{expected_scene}' not entered within {timeout}s")


async def action_shanhe_check_formation(
    runner: "TaskRunner", step: "TaskStep"
) -> bool:
    """
    检查/确认出战配置。
    进入画中界后自动弹出面板，有3个标签页: 试炼能力 / 出战配置 / 其文线索。
    出战配置中显示4个召唤兽位，可切换方案1/2/3。

    视频观察:
      - 180级主角 + 110级五行小夜 + 180级P卡卡 + 168级无相金蝉
      - 每个召唤兽显示: 忠诚/寿命 + [更换]按钮
      - 底部: 切换方案 [1] [2] [3] [看]
    """
    preferred_scheme = step.params.get("preferred_scheme", 1)
    close_after = step.params.get("close_panel_after", True)

    # 等待面板出现
    await asyncio.sleep(2)
    frame = runner.capture.get_frame()

    # 尝试切换到出战配置标签页
    if runner.ai_client:
        from shared.models import TaskStep as TS
        suggestion = await runner.ai_client.suggest(
            frame=frame,
            step=TS(
                id="click_formation_tab", name="点击出战配置标签",
                action="click", params={},
            ),
            failure_history=[
                "请在画中界弹出面板中找到'出战配置'标签页并点击"
            ],
        )
        if suggestion and suggestion.target and suggestion.confidence > 0.5:
            tx, ty = int(suggestion.target[0]), int(suggestion.target[1])
            runner.driver.click(tx, ty)
            runner.delay.wait("ui")

    # 确认当前方案编号
    await asyncio.sleep(0.5)
    frame = runner.capture.get_frame()
    logger.info(f"Formation check: using scheme {preferred_scheme}")

    # 关闭面板
    if close_after:
        # 点击面板关闭按钮(X) 或按 ESC
        if runner.detector:
            close_btn = runner.detector.detect_label(frame, "btn_close")
            if close_btn:
                cx, cy = int(close_btn.center[0]), int(close_btn.center[1])
                runner.driver.click(cx, cy)
                runner.delay.wait("ui")
                logger.info("Formation panel closed")
                return True

        runner.driver.key_press("escape")
        runner.delay.wait("ui")
        logger.info("Formation panel closed via ESC")

    return True
