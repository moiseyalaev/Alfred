from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class ActionDecision(BaseModel):
    """The user's answer on a device action that is waiting for confirmation."""

    id: str
    approve: bool


class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    confirmed: bool = False
    edited_yaml: Optional[str] = None  # user-edited YAML from the panel
    action_decision: Optional[ActionDecision] = None


class ValidateRequest(BaseModel):
    yaml: str
    kind: Literal["automation", "script", "scene"] = "automation"


class RestoreVersionRequest(BaseModel):
    version_id: int


class LoadForEditRequest(BaseModel):
    id: str
    kind: str  # "automation" | "script" | "scene"
    session_id: Optional[str] = None


class ResetDayRequest(BaseModel):
    day: int = Field(ge=1, le=31)  # shorter months use their last day


class ChooseSolutionRequest(BaseModel):
    session_id: str
    solutions_id: str
    number: int  # 1-based, as shown on the card
