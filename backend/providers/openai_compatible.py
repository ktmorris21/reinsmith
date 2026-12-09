import httpx
from pydantic import BaseModel, ValidationError

from .base import ModelInfo, ProviderError


class ModelList(BaseModel):
    data: list[ModelInfo]


class OpenAICompatibleProvider:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def list_models(self) -> list[ModelInfo]:
        try:
            response = await self.client.get("models")
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise ProviderError("Inference server timed out.") from exc
        except httpx.HTTPStatusError as exc:
            raise ProviderError(
                f"Inference server returned HTTP {exc.response.status_code}."
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderError("Cannot reach inference server.") from exc

        try:
            return ModelList.model_validate(response.json()).data
        except (ValueError, ValidationError) as exc:
            raise ProviderError("Invalid model list from inference server.") from exc
