from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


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
