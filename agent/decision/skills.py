"""
技能层（第2层 / Skills）—— 可复用的游戏无关 UI 小逻辑

把 mhxy_actions 里反复内联的模式收成单一实现，让每个 action 退化成"堆砌"：
  - press_key            按名字发按键（tab/f9/esc...）
  - grab                 截图（失败抛错）
  - detect_and_click     检测到指定 label 就点中心（瞬时）
  - click_center         点一个检测结果的中心
  - wait_for_label       轮询等某个 label 出现（异步，不阻塞事件循环）
  - close_dialog         找关闭按钮，没有就 ESC，并验证对话框消失
  - ai_locate_and_click  Claude Vision 定位目标并点击（收掉 ~10 处临时 TaskStep 重建）

所有函数以 runner 为入口，复用 runner.capture / detector / driver / delay / ai_client。
潜在等待的技能为 async（用 asyncio.sleep），瞬时技能为同步。
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

# 常用游戏按键 → Win32 虚拟键码（driver._send_key 内部会优先转扫描码）
_VK = {
    "tab": 0x09, "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
    "1": 0x31, "2": 0x32, "3": 0x33, "4": 0x34, "5": 0x35,
    "w": 0x57, "a": 0x41, "s": 0x53, "d": 0x44, "b": 0x42, "e": 0x45,
}


def press_key(runner, key: str):
    """按名字发单个按键（如 'tab' / 'f9' / 'esc'）。"""
    vk = _VK.get(key.lower())
    if vk is None:
        raise ValueError(f"未知按键名: {key}")
    runner.driver.key_press(vk)


def grab(runner):
    """截图，失败抛错。"""
    frame = runner.capture.get_frame()
    if frame is None:
        raise RuntimeError("截图失败（capture 返回 None）")
    return frame


def click_center(runner, det, offset_y: int = 0) -> Tuple[int, int]:
    """点击一个检测结果的中心（offset_y 可把头顶标记偏到身体）。"""
    cx, cy = int(det.center[0]), int(det.center[1]) + offset_y
    runner.driver.click(cx, cy)
    return cx, cy


def detect_and_click(
    runner, label: str, min_conf: float = 0.5, offset_y: int = 0
) -> bool:
    """检测一次，命中（且置信度达标）就点中心。瞬时，不等待。返回是否点了。"""
    if runner.detector is None:
        return False
    det = runner.detector.detect_label(grab(runner), label)
    if det is None or det.confidence < min_conf:
        return False
    cx, cy = click_center(runner, det, offset_y)
    logger.info(f"detect_and_click '{label}' -> ({cx},{cy}) conf={det.confidence:.2f}")
    return True


async def wait_for_label(
    runner,
    label: str,
    timeout: float = 5.0,
    min_conf: float = 0.5,
    interval: float = 0.3,
):
    """轮询等某个 label 出现，返回 DetectionResult 或 None（超时）。"""
    if runner.detector is None:
        return None
    start = time.time()
    while time.time() - start < timeout:
        det = runner.detector.detect_label(grab(runner), label)
        if det is not None and det.confidence >= min_conf:
            return det
        await asyncio.sleep(interval)
    return None


async def close_dialog(
    runner,
    dialog_label: str = "quest_dialog",
    close_label: str = "btn_close",
    timeout: float = 3.0,
) -> bool:
    """
    关闭对话框：优先点关闭按钮，没有就按 ESC，并验证对话框已消失。
    返回是否确认关闭。
    """
    if detect_and_click(runner, close_label):
        runner.delay.wait("ui")
    else:
        press_key(runner, "esc")
        runner.delay.wait("ui")
    # 验证对话框消失（等不到 = 已关闭）
    still_there = await wait_for_label(runner, dialog_label, timeout=timeout)
    closed = still_there is None
    logger.info(f"close_dialog: {'已关闭' if closed else '仍存在'}")
    return closed


async def ai_locate_and_click(
    runner, instruction: str, name: str = "ai_locate", min_conf: float = 0.6
) -> bool:
    """
    用 Claude Vision 在当前画面定位目标并点击。
    instruction: 给 AI 的自然语言指令（描述要找/点什么）。
    收掉 actions 里 ~10 处"重建临时 TaskStep + suggest + 点 target"的重复。
    """
    if runner.ai_client is None:
        return False
    from shared.models import TaskStep

    frame = grab(runner)
    suggestion = await runner.ai_client.suggest(
        frame=frame,
        step=TaskStep(id=name, name=name, action="click", params={}),
        failure_history=[instruction],
    )
    if suggestion and suggestion.target and suggestion.confidence >= min_conf:
        tx, ty = int(suggestion.target[0]), int(suggestion.target[1])
        runner.driver.click(tx, ty)
        runner.delay.wait("ui")
        logger.info(f"ai_locate_and_click '{name}' -> ({tx},{ty}) conf={suggestion.confidence:.2f}")
        return True
    return False
