from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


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


class LoadForEditRequest(BaseModel):
    id: str
    kind: str  # "automation" | "script"
    session_id: Optional[str] = None
