from typing import AsyncIterator, Literal, Protocol

from pydantic import BaseModel, Field, JsonValue, field_validator
import json

from ..inspector import Trace


class ModelInfo(BaseModel):
    id: str


class ProviderError(Exception):
    """A safe, user-facing inference provider failure."""


class InferenceProvider(Protocol):
    async def list_models(self) -> list[ModelInfo]: ...
    def stream_chat(self, request: 'ChatRequest', trace: Trace | None = None) -> AsyncIterator['ChatEvent']: ...

class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    model: str = Field(min_length=1)
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float = Field(default=0.7, ge=0, le=2)
    chat_template_kwargs: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("chat_template_kwargs")
    @classmethod
    def validate_kwargs(cls, value):
        if len(json.dumps(value, allow_nan=False).encode()) > 32768:
            raise ValueError("Template arguments exceed 32 KiB.")
        return value


class ChatEvent(BaseModel):
    type: Literal["content", "reasoning", "done", "error"]
    text: str = ""
    finish_reason: str | None = None
