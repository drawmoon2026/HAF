"""
WebSocket 通信协议定义
Agent → Master: STATUS, REVIEW_REQUEST, EXCEPTION, STEP_RESULT
Master → Agent: TASK_ASSIGN, REVIEW_RESULT, CONTROL
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from .models import AgentState, AISuggestion, DetectionResult, ReviewDecision, TriggerType


# ========== Agent → Master ==========

class StatusMessage(BaseModel):
    type: Literal["STATUS"] = "STATUS"
    agent_id: str
    task_id: Optional[str] = None
    step_id: Optional[str] = None
    state: AgentState
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    screenshot_b64: Optional[str] = None


class ReviewRequestMessage(BaseModel):
    type: Literal["REVIEW_REQUEST"] = "REVIEW_REQUEST"
    request_id: str
    agent_id: str
    task_id: str
    step_id: str
    trigger: TriggerType
    screenshot_b64: Optional[str] = None
    game_state: Dict[str, Any] = Field(default_factory=dict)
    ai_suggestion: Optional[AISuggestion] = None
    failure_history: List[str] = Field(default_factory=list)  # 迭代提示用
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ExceptionMessage(BaseModel):
    type: Literal["EXCEPTION"] = "EXCEPTION"
    agent_id: str
    task_id: Optional[str] = None
    step_id: Optional[str] = None
    error_code: str
    error_detail: str
    screenshot_b64: Optional[str] = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class StepResultMessage(BaseModel):
    type: Literal["STEP_RESULT"] = "STEP_RESULT"
    agent_id: str
    task_id: str
    step_id: str
    success: bool
    duration_ms: int
    detections: List[DetectionResult] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ========== Master → Agent ==========

class TaskAssignMessage(BaseModel):
    type: Literal["TASK_ASSIGN"] = "TASK_ASSIGN"
    task_id: str
    task_config: Dict[str, Any]
    agent_profile: Dict[str, Any]


class ReviewResultMessage(BaseModel):
    type: Literal["REVIEW_RESULT"] = "REVIEW_RESULT"
    request_id: str
    step_id: str
    decision: ReviewDecision
    corrected_action: Optional[Dict[str, Any]] = None


class ControlMessage(BaseModel):
    type: Literal["CONTROL"] = "CONTROL"
    command: Literal["PAUSE", "RESUME", "ABORT", "RESTART"]
    reason: Optional[str] = None


# ========== 解析入口 ==========

AGENT_MESSAGE_TYPES = {
    "STATUS": StatusMessage,
    "REVIEW_REQUEST": ReviewRequestMessage,
    "EXCEPTION": ExceptionMessage,
    "STEP_RESULT": StepResultMessage,
}

MASTER_MESSAGE_TYPES = {
    "TASK_ASSIGN": TaskAssignMessage,
    "REVIEW_RESULT": ReviewResultMessage,
    "CONTROL": ControlMessage,
}


def parse_agent_message(data: Dict[str, Any]):
    msg_type = data.get("type")
    cls = AGENT_MESSAGE_TYPES.get(msg_type)
    if cls is None:
        raise ValueError(f"Unknown agent message type: {msg_type}")
    return cls(**data)


def parse_master_message(data: Dict[str, Any]):
    msg_type = data.get("type")
    cls = MASTER_MESSAGE_TYPES.get(msg_type)
    if cls is None:
        raise ValueError(f"Unknown master message type: {msg_type}")
    return cls(**data)
