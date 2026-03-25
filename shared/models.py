"""Shared Pydantic models for all Sentinel services."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class AudioFormat(str, Enum):
    MULAW_8K = "mulaw_8k"
    PCM_16K = "pcm_16k"


class VADConfig(str, Enum):
    PROVIDER_NATIVE = "provider_native"
    CLIENT_SIDE = "client_side"


class Action(BaseModel):
    type: str  # "transfer", "hold", etc.
    department: str | None = None
    reason: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class InferRequest(BaseModel):
    call_sid: str
    transcript: str
    stream: bool = True


class InferEvent(BaseModel):
    delta: str = ""
    done: bool = False
    action: Action | None = None


class CallSession(BaseModel):
    call_sid: str
    messages: list[dict[str, str]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class BookingData(BaseModel):
    call_sid: str
    name: str | None = None
    date: str | None = None
    time: str | None = None
    reason: str | None = None
