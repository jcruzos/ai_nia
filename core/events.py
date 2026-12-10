"""Protocolo tipado de eventos WebSocket entre clientes y el orquestador."""

from __future__ import annotations

from typing import Any, Literal, Union

from pydantic import BaseModel, Field

AssistantStateName = Literal[
    "standby",
    "activating",
    "active",
    "listening",
    "thinking",
    "speaking",
    "deactivating",
]
BackendName = Literal["antigravity", "ollama"]


# ---- Mensajes Cliente -> Servidor ----


class UserMessageEvent(BaseModel):
    type: Literal["user_message"] = "user_message"
    text: str
    backend: str | None = None
    auto_wake: bool | None = None


class ActivateEvent(BaseModel):
    type: Literal["activate"] = "activate"
    backend: str | None = None


class DeactivateEvent(BaseModel):
    type: Literal["deactivate"] = "deactivate"
    reason: str = "manual"


class SwitchBackendEvent(BaseModel):
    type: Literal["switch_backend"] = "switch_backend"
    backend: str


class SwitchModelEvent(BaseModel):
    type: Literal["switch_model"] = "switch_model"
    model: str = ""


class PingEvent(BaseModel):
    type: Literal["ping"] = "ping"


class AudioInputEvent(BaseModel):
    type: Literal["audio_input"] = "audio_input"
    audio_b64: str
    mime_type: str = "audio/webm"
    mode: Literal["ptt", "wake"] = "ptt"
    backend: str | None = None
    tts_enabled: bool | None = None


class InterruptEvent(BaseModel):
    type: Literal["interrupt"] = "interrupt"
    reason: str = "barge_in"


class VoiceConfigEvent(BaseModel):
    type: Literal["voice_config"] = "voice_config"
    tts_enabled: bool | None = None
    tts_voice: str | None = None
    wake_word: str | None = None


ClientEvent = Union[
    UserMessageEvent,
    ActivateEvent,
    DeactivateEvent,
    SwitchBackendEvent,
    SwitchModelEvent,
    AudioInputEvent,
    InterruptEvent,
    VoiceConfigEvent,
    PingEvent,
]


# ---- Mensajes Servidor -> Cliente ----


class AssistantStateEvent(BaseModel):
    type: Literal["assistant_state"] = "assistant_state"
    state: AssistantStateName
    backend: str
    model: str = ""
    reason: str = ""


class AssistantTokenEvent(BaseModel):
    type: Literal["assistant_token"] = "assistant_token"
    delta: str


class ThoughtEvent(BaseModel):
    type: Literal["thought"] = "thought"
    content: str


class ToolCallEvent(BaseModel):
    type: Literal["tool_call"] = "tool_call"
    name: str
    args: dict[str, Any] = Field(default_factory=dict)


class EmotionEvent(BaseModel):
    type: Literal["emotion"] = "emotion"
    name: str


class DoneEvent(BaseModel):
    type: Literal["done"] = "done"
    full_text: str
    backend: str


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    message: str


class PongEvent(BaseModel):
    type: Literal["pong"] = "pong"


class TranscriptEvent(BaseModel):
    type: Literal["transcript"] = "transcript"
    text: str
    accepted: bool = True
    reason: str = ""


class AudioChunkEvent(BaseModel):
    type: Literal["audio_chunk"] = "audio_chunk"
    audio_b64: str
    mime_type: str = "audio/mpeg"
    sentence: str
    seq: int


class InterruptedEvent(BaseModel):
    type: Literal["interrupted"] = "interrupted"
    reason: str = "barge_in"
