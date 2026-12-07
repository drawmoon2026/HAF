"""
Claude AI 客户端
- suggest()         : 截图 + 步骤上下文 → 建议动作（AISuggestion）
- analyze_failure() : 截图 + 错误信息  → 失败分析文字（迭代提示）
- generate_skill()  : 描述             → Python 技能代码
"""
from __future__ import annotations

import base64
import json
import logging
import os
from typing import TYPE_CHECKING, List, Optional

if TYPE_CHECKING:
    import numpy as np
    from shared.models import TaskStep

from shared.models import AISuggestion

logger = logging.getLogger(__name__)

# 默认系统提示（通用游戏自动化）
_SYSTEM_SUGGEST = """You are an AI vision agent for game automation.
You observe the current game screen and decide the next action.
Always respond with valid JSON only, no markdown or extra text."""

_SYSTEM_FAILURE = """You are an AI debugging assistant for game automation.
Analyze the screenshot and failure context, then suggest what went wrong and how to fix it.
Be concise (2-3 sentences max)."""

_SYSTEM_SKILL = """You are a Python code generator for game automation.
Generate a single Python function named `execute(runner, step) -> bool`.
Return only the Python code, no markdown, no explanation."""


class AIClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "claude-sonnet-4-6",
        max_tokens: int = 512,
        confidence_threshold: float = 0.70,
    ):
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self.model = model
        self.max_tokens = max_tokens
        self.confidence_threshold = confidence_threshold
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                import anthropic
                self._client = anthropic.Anthropic(api_key=self.api_key)
            except ImportError:
                raise RuntimeError("pip install anthropic")
        return self._client

    # ------------------------------------------------------------------
    # 主要方法

    async def suggest(
        self,
        frame,           # np.ndarray or None
        step: "TaskStep",
        failure_history: List[str] = None,
    ) -> Optional[AISuggestion]:
        """给定截图和步骤信息，返回建议动作"""
        if not self.api_key:
            return None

        failure_str = "\n".join(failure_history or []) or "None"
        prompt = f"""Current task step:
Name: {step.name}
Action: {step.action}
Params: {json.dumps(step.params)}
Previous failures: {failure_str}

Respond with JSON:
{{"action": "click|type|key|wait|scroll", "target": [x, y] or null, "confidence": 0.0-1.0, "reasoning": "brief reason"}}"""

        try:
            response = await self._call_vision(
                system=_SYSTEM_SUGGEST,
                prompt=prompt,
                frame=frame,
            )
            data = json.loads(response)
            return AISuggestion(
                action=data.get("action", "noop"),
                target=data.get("target"),
                confidence=float(data.get("confidence", 0.5)),
                reasoning=data.get("reasoning", ""),
                params=data.get("params", {}),
            )
        except Exception as e:
            logger.warning(f"AI suggest failed: {e}")
            return None

    async def analyze_failure(
        self,
        frame,
        step: "TaskStep",
        error: str,
        history: List[str] = None,
    ) -> Optional[str]:
        """分析步骤失败原因，用于迭代提示"""
        if not self.api_key:
            return None

        history_str = "\n".join(history or []) or "None"
        prompt = f"""Step: {step.name} (action={step.action})
Error: {error}
Previous attempts: {history_str}

What went wrong and what should be tried differently?"""

        try:
            return await self._call_vision(
                system=_SYSTEM_FAILURE,
                prompt=prompt,
                frame=frame,
            )
        except Exception as e:
            logger.warning(f"AI analyze_failure failed: {e}")
            return None

    async def generate_skill(
        self,
        description: str,
        context: str = "",
    ) -> Optional[str]:
        """生成技能代码（Voyager 风格）"""
        if not self.api_key:
            return None

        prompt = f"""Generate a Python skill function for:
{description}

Context: {context or 'General game automation'}

Requirements:
- Function signature: def execute(runner, step) -> bool
- Use runner.capture.get_frame() for screenshots
- Use runner.detector.detect_label(frame, label) for detection
- Use runner.driver.click(x, y) for clicking
- Use runner.delay.wait("ui") for delays
- Return True on success, False or raise on failure"""

        try:
            return await self._call_text(
                system=_SYSTEM_SKILL,
                prompt=prompt,
            )
        except Exception as e:
            logger.warning(f"AI generate_skill failed: {e}")
            return None

    # ------------------------------------------------------------------
    # 内部调用

    async def _call_vision(self, system: str, prompt: str, frame) -> str:
        import asyncio
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, self._sync_call_vision, system, prompt, frame
        )

    def _sync_call_vision(self, system: str, prompt: str, frame) -> str:
        client = self._get_client()
        content = []

        if frame is not None:
            b64 = _frame_to_b64(frame)
            if b64:
                content.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/jpeg",
                        "data": b64,
                    },
                })

        content.append({"type": "text", "text": prompt})

        resp = client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            messages=[{"role": "user", "content": content}],
        )
        return resp.content[0].text.strip()

    async def _call_text(self, system: str, prompt: str) -> str:
        import asyncio
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, self._sync_call_text, system, prompt
        )

    def _sync_call_text(self, system: str, prompt: str) -> str:
        client = self._get_client()
        resp = client.messages.create(
            model=self.model,
            max_tokens=1024,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        return resp.content[0].text.strip()


def _frame_to_b64(frame) -> Optional[str]:
    try:
        import cv2
        _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
        return base64.b64encode(buf.tobytes()).decode()
    except Exception:
        return None
