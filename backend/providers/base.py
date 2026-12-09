from typing import Protocol

from pydantic import BaseModel


class ModelInfo(BaseModel):
    id: str


class ProviderError(Exception):
    """A safe, user-facing inference provider failure."""


class InferenceProvider(Protocol):
    async def list_models(self) -> list[ModelInfo]: ...
