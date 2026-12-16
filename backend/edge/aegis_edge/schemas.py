from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class EnrollmentRequest(BaseModel):
    enrollment_code: str = Field(min_length=20, max_length=256)
    device_code: str = Field(min_length=1, max_length=128)
    device_name: str = Field(min_length=1, max_length=160)
    platform: Literal["android", "linux", "windows", "macos"]
    app_version: str = Field(min_length=1, max_length=40)
    capabilities: dict[str, Any] = Field(default_factory=dict)


class EnrollmentResponse(BaseModel):
    device_id: str
    site_id: str
    device_token: str
    token_expires_at: datetime


class HeartbeatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_time: datetime
    battery_percent: int | None = Field(default=None, ge=0, le=100)
    temperature_c: float | None = Field(default=None, ge=-40, le=150)
    network_type: str = Field(default="unknown", max_length=32)
    camera_status: str = Field(default="unknown", max_length=32)
    ai_status: str = Field(default="unknown", max_length=32)
    recording_status: str = Field(default="unknown", max_length=32)
    ptz_status: str = Field(default="not_available", max_length=32)


class EventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(min_length=1, max_length=36)
    event_type: str = Field(min_length=1, max_length=64)
    severity: Literal["info", "low", "medium", "high", "critical"]
    confidence: float | None = Field(default=None, ge=0, le=1)
    started_at: datetime
    ended_at: datetime | None = None
    model_id: str | None = Field(default=None, max_length=128)
    model_version: str | None = Field(default=None, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EventResponse(BaseModel):
    event_id: str
    accepted: bool
    duplicate: bool = False


class PtzCommandRequest(BaseModel):
    """Pan/tilt command issued by the tracking controller.

    Angle bounds mirror the shared PTZ schema: the executor still applies slew limiting and
    a deadman timeout, so these bounds are a first gate, not the safety mechanism.
    """

    model_config = ConfigDict(extra="forbid")
    command_id: str = Field(min_length=1, max_length=64)
    mode: Literal["TRACK", "MANUAL", "HOME", "STOP"]
    track_id: str | None = Field(default=None, max_length=128)
    pan_target_deg: float | None = Field(default=None, ge=8, le=172)
    tilt_target_deg: float | None = Field(default=None, ge=35, le=145)
    valid_for_ms: int = Field(ge=1, le=1000)
    issued_at: datetime | None = None

    @model_validator(mode="after")
    def _angles_required_for_tracking_modes(self) -> "PtzCommandRequest":
        if self.mode in ("TRACK", "MANUAL"):
            if self.pan_target_deg is None or self.tilt_target_deg is None:
                raise ValueError("pan_target_deg and tilt_target_deg are required for TRACK and MANUAL")
        return self


class PtzCommandResponse(BaseModel):
    command_id: str
    accepted: bool
    duplicate: bool = False
    expires_at: datetime


class PtzCommandDelivery(BaseModel):
    command_id: str
    mode: str
    track_id: str | None = None
    pan_target_deg: float | None = None
    tilt_target_deg: float | None = None
    valid_for_ms: int
    issued_at: datetime
    expires_at: datetime
    # Epoch milliseconds let a clock-less ESP32 compute the remaining lifetime without NTP/RTC.
    server_now_ms: int
    expires_at_ms: int


class PtzStateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: str | None = Field(default=None, max_length=64)
    mode: Literal["TRACK", "MANUAL", "HOME", "STOP"]
    pan_deg: float | None = Field(default=None, ge=0, le=180)
    tilt_deg: float | None = Field(default=None, ge=0, le=180)
    status: Literal["applied", "rejected", "stale", "fault"]


class PtzStateResponse(BaseModel):
    device_id: str
    command_id: str | None = None
    mode: str
    pan_deg: float | None = None
    tilt_deg: float | None = None
    status: str
    reported_at: datetime


class SitePtzCommandRequest(BaseModel):
    """A PTZ command issued from the site console rather than the device controller."""

    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=36)
    command_id: str | None = Field(default=None, min_length=1, max_length=64)
    mode: Literal["TRACK", "MANUAL", "HOME", "STOP"]
    pan_target_deg: float | None = Field(default=None, ge=8, le=172)
    tilt_target_deg: float | None = Field(default=None, ge=35, le=145)
    valid_for_ms: int = Field(default=800, ge=1, le=1000)

    @model_validator(mode="after")
    def _angles_required_for_tracking_modes(self) -> "SitePtzCommandRequest":
        if self.mode in ("TRACK", "MANUAL"):
            if self.pan_target_deg is None or self.tilt_target_deg is None:
                raise ValueError("pan_target_deg and tilt_target_deg are required for TRACK and MANUAL")
        return self


class PtzExecutorBindingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    executor_device_id: str = Field(min_length=1, max_length=36)


class PtzExecutorBinding(BaseModel):
    controller_device_id: str
    executor_device_id: str
    bound_at: datetime | None = None
