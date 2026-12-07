from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class OnFailure(str, Enum):
    RETRY = "retry"
    SKIP = "skip"
    ABORT = "abort"
    ESCALATE = "escalate"


class TriggerType(str, Enum):
    PRE_CONFIRM = "PRE_CONFIRM"
    AI_UNCERTAIN = "AI_UNCERTAIN"
    EXCEPTION = "EXCEPTION"
    MANUAL = "MANUAL"
    SCHEDULED = "SCHEDULED"


class ReviewDecision(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    CORRECT = "CORRECT"
    ESCALATE = "ESCALATE"


class AgentState(str, Enum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    WAITING_REVIEW = "WAITING_REVIEW"
    ERROR = "ERROR"
    OFFLINE = "OFFLINE"


class SkillSource(str, Enum):
    AI_GENERATED = "ai_generated"
    RECORDING = "recording"
    MANUAL = "manual"


# ---------- Task ----------

class TaskStep(BaseModel):
    id: str
    name: str
    action: str
    params: Dict[str, Any] = Field(default_factory=dict)
    requires_confirmation: bool = False
    confirmation_reason: Optional[str] = None
    ai_assisted: bool = False
    on_failure: OnFailure = OnFailure.RETRY
    max_retry: int = 3
    timeout_seconds: int = 60
    depends_on: List[str] = Field(default_factory=list)


class Task(BaseModel):
    task_id: str
    name: str
    description: str = ""
    priority: int = 2
    max_retry: int = 3
    timeout_minutes: int = 60
    steps: List[TaskStep]


# ---------- Agent ----------

class AgentBehavior(BaseModel):
    reaction_speed: float = 0.75    # 0~1, 越高越快
    error_rate: float = 0.02        # 偶发误操作概率
    mouse_jitter: float = 1.0       # 鼠标抖动强度
    poisson_lambda: float = 0.4     # 泊松延迟参数


class AgentSchedule(BaseModel):
    active_hours: str = "09:00-23:00"
    break_interval_minutes: int = 90
    break_duration_minutes: int = 10


class AgentProfile(BaseModel):
    agent_id: str
    display_name: str
    behavior: AgentBehavior = Field(default_factory=AgentBehavior)
    schedule: AgentSchedule = Field(default_factory=AgentSchedule)


# ---------- Detection ----------

class DetectionResult(BaseModel):
    label: str
    confidence: float
    bbox: List[float]       # [x1, y1, x2, y2]
    center: List[float]     # [cx, cy]


# ---------- AI ----------

class AISuggestion(BaseModel):
    action: str
    target: Optional[List[float]] = None
    confidence: float
    reasoning: str
    params: Dict[str, Any] = Field(default_factory=dict)


# ---------- Intervention ----------

class InterventionRecord(BaseModel):
    id: str
    timestamp: datetime
    agent_id: str
    task_id: str
    step_id: str
    trigger_type: TriggerType
    screenshot_path: Optional[str] = None
    game_state: Dict[str, Any] = Field(default_factory=dict)
    ai_suggestion: Optional[AISuggestion] = None
    human_decision: Optional[ReviewDecision] = None
    corrected_action: Optional[Dict[str, Any]] = None
    reviewer_id: Optional[str] = None
    review_latency_ms: Optional[int] = None


# ---------- Agent Status ----------

class AgentStatus(BaseModel):
    agent_id: str
    state: AgentState
    task_id: Optional[str] = None
    step_id: Optional[str] = None
    step_name: Optional[str] = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    error_message: Optional[str] = None


# ---------- Skill Library ----------

class Skill(BaseModel):
    id: str
    name: str
    description: str
    code: str
    tags: List[str] = Field(default_factory=list)
    success_rate: float = 0.0
    used_count: int = 0
    approved_by: Optional[str] = None
    created_from: SkillSource = SkillSource.MANUAL
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    version: int = 1


# ---------- Remote RDP Cluster ----------

class RdpLocalLayout(BaseModel):
    x: int = 0
    y: int = 0


class RdpSlotSpec(BaseModel):
    slot_id: str
    agent_id: str
    task_id: str
    model_path: str = "models/best.pt"
    roi: Optional[List[int]] = None   # 远端桌面内的 [x, y, w, h]，None 表示整幅远端桌面


class RdpSessionSpec(BaseModel):
    session_id: str
    host: str
    username: str = "Administrator"
    password_env: str = ""            # 从环境变量读取密码，禁止明文入库
    remote_width: int = 1280
    remote_height: int = 720
    window_title_hint: str = ""
    local_layout: Optional[RdpLocalLayout] = None
    attach_existing: bool = True
    auto_reconnect: bool = True
    max_reconnect_attempts: int = 5
    slots: List[RdpSlotSpec] = Field(default_factory=list)


class RdpClusterConfig(BaseModel):
    cluster_id: str = "rdp-cluster-01"
    capture_fps: int = 20
    focus_settle_ms: int = 80
    default_rtt_margin_ms: int = 120
    watchdog_interval_sec: float = 5.0
    rdp_dir: str = "runs/rdp_profiles"
    sessions: List[RdpSessionSpec] = Field(default_factory=list)
