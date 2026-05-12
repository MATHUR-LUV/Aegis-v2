from pydantic import BaseModel
from typing import Optional, Any
from datetime import datetime


class Incident(BaseModel):
    incident_id: str
    description: str
    service: str = "unknown"
    severity: str = "HIGH"
    metrics: dict = {}
    timestamp: str = ""


class LLMAction(BaseModel):
    thought: str
    action: str
    args: dict = {}
    is_resolved: bool = False


class HistoryRecord(BaseModel):
    id: int
    incident_id: str
    attempt_number: int
    tool_name: str
    tool_args: dict
    thought: str
    result: Optional[dict] = None
    status: str
    created_at: datetime


class ApprovalRecord(BaseModel):
    id: int
    history_id: int
    incident_id: str
    tool_name: str
    tool_args: dict
    thought: str
    status: str
    created_at: datetime


class ApprovalDecision(BaseModel):
    decision: str   # "approved" | "rejected"


class ActionMessage(BaseModel):
    record_id: str
    incident_id: str
    tool_name: str
    tool_args: dict


class ResultMessage(BaseModel):
    record_id: str
    incident_id: str
    tool_name: str
    success: bool
    result: Any
