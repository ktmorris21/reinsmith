from typing import AsyncIterator, Literal, Protocol

from pydantic import BaseModel, Field, JsonValue, field_validator
import json

from ..inspector import Trace
from ..tools.registry import definitions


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
    capture_rendered_prompt: bool = False
    enabled_tools: list[Literal["calculator", "state_set", "state_get", "state_list", "state_delete"]] = Field(default_factory=list, max_length=5)
    # Deprecated: accepted for older clients, but never selects working state.
    conversation_id: str | None = Field(default=None, min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")
    agent_loop: bool = False
    # Internal only: populated by the backend, never accepted from the browser.
    _agent_messages: list[dict] | None = None

    @field_validator("chat_template_kwargs")
    @classmethod
    def validate_kwargs(cls, value):
        if len(json.dumps(value, allow_nan=False).encode()) > 32768:
            raise ValueError("Template arguments exceed 32 KiB.")
        return value

    def upstream_payload(self):
        payload = self.model_dump(exclude={"capture_rendered_prompt", "enabled_tools", "agent_loop", "conversation_id"})
        if self._agent_messages is not None:
            payload["messages"] = self._agent_messages
        if not payload["chat_template_kwargs"]:
            del payload["chat_template_kwargs"]
        if self.enabled_tools:
            payload["tools"] = definitions(self.enabled_tools)
            payload["tool_choice"] = "auto"
        payload.update(stream=True, n=1)
        return payload


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: str


class ChatEvent(BaseModel):
    type: Literal["content", "reasoning", "tool_call", "tool_result", "step", "done", "error"]
    text: str = ""
    finish_reason: str | None = None
    tool_call: ToolCall | None = None
    tool_result: dict | None = None
    step: dict | None = None
    run: dict | None = None
