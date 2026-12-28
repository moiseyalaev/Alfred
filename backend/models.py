from __future__ import annotations

from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field

from .house_map import HouseMap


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
    request_id: Optional[str] = Field(None, max_length=100)  # made up by the browser, for Stop


class StopRequest(BaseModel):
    request_id: str = Field(max_length=100)


class ValidateRequest(BaseModel):
    yaml: str
    kind: Literal["automation", "script", "scene"] = "automation"


class DiffRequest(ValidateRequest):
    id: str


class RestoreVersionRequest(BaseModel):
    version_id: int


class LoadForEditRequest(BaseModel):
    id: str
    kind: str  # "automation" | "script" | "scene"
    session_id: Optional[str] = None
    request_id: Optional[str] = Field(None, max_length=100)


class HouseMapRequest(BaseModel):
    map: HouseMap
    version: int  # of the map this was made from


class DeviceRoomRequest(BaseModel):
    entity_id: str = Field(max_length=255)
    room: str = Field(max_length=100)


class ResetDayRequest(BaseModel):
    day: int = Field(ge=1, le=31)  # shorter months use their last day


class MessageLimitRequest(BaseModel):
    cents: int = Field(ge=0, le=10_000)  # 0 turns it off


class SpendingAlertRequest(BaseModel):
    """What to change. Anything left out stays as it is."""
    every: Optional[int] = Field(default=None, ge=0, le=1000)  # dollars; 0 turns it off
    phone: Optional[str] = Field(default=None, pattern=r"^(mobile_app_[a-z0-9_]+)?$", max_length=200)


class ChooseSolutionRequest(BaseModel):
    session_id: str
    solutions_id: str
    number: int  # 1-based, as shown on the card


class LoginRequest(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=1000)


class SetupRequest(LoginRequest):
    code: str = Field(max_length=100)
    name: str


class PasswordRequest(BaseModel):
    current: str = Field(max_length=1000)
    new: str = Field(max_length=1000)


class ProfileRequest(BaseModel):
    name: str
    about: str


class NewUserRequest(LoginRequest):
    name: str
    role: Literal["admin", "member"]


class UpdateUserRequest(BaseModel):
    """Only the fields that are sent change. A null ha_user_id removes the link."""

    role: Literal["admin", "member"] = "member"
    password: str = Field("", max_length=1000)
    ha_user_id: Optional[str] = None


class DeviceSettings(BaseModel, extra="forbid"):
    brightness_pct: Optional[int] = Field(None, ge=1, le=100)
    temperature: Optional[float] = Field(None, allow_inf_nan=False)


class DeviceRequest(BaseModel):
    """A press on a device's control on the home screen."""

    entity_ids: list[Annotated[str, Field(pattern=r"^[a-z_]+\.[a-z0-9_]+$", max_length=255)]] = Field(min_length=1, max_length=100)
    service: str
    data: DeviceSettings = DeviceSettings()


class ConfirmRequest(BaseModel):
    id: str = Field(max_length=100)
    approve: bool = True


class RepairRequest(BaseModel):
    """A press on a connection's repair in the workshop."""

    action: Literal["reload_integration", "enable_integration", "restart_home_assistant"]
    target: str = Field("", max_length=300)


class AdminOnlyRequest(BaseModel):
    admin_only: bool


class StartSetupRequest(BaseModel):
    """What open_setup_form put on the card."""

    kind: Literal["add", "discovered", "sign_in", "reconfigure", "repair"]
    integration: str = Field(pattern=r"^[a-z0-9_]+$", max_length=100)
    id: str = Field("", max_length=300)  # of the discovered flow, the entry or the issue


class SetupStepRequest(BaseModel):
    integration: str = Field(pattern=r"^[a-z0-9_]+$", max_length=100)
    values: dict = {}  # can hold a password, so it is never logged or saved


class WatchingRequest(BaseModel):
    on: bool


class VerdictRequest(BaseModel):
    verdict: Optional[Literal["good", "bad"]] = None
