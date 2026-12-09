import json

import httpx
from pydantic import BaseModel, ValidationError

from ..inspector import Trace
from .base import ChatEvent, ChatRequest, ModelInfo, ProviderError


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

    async def stream_chat(self, request: ChatRequest, trace: Trace | None = None):
        payload = request.model_dump()
        if not payload["chat_template_kwargs"]:
            del payload["chat_template_kwargs"]
        payload["stream"] = True
        payload["n"] = 1
        if trace:
            trace.capture_request(payload)
        finish_reason = None
        try:
            async with self.client.stream(
                "POST", "chat/completions", json=payload,
                timeout=httpx.Timeout(300.0, connect=5.0),
            ) as response:
                if trace:
                    trace.http_status = response.status_code
                response.raise_for_status()
                data_lines = []
                async for line in response.aiter_lines():
                    if line.startswith("data:"):
                        data_lines.append(line[5:].lstrip(" "))
                        continue
                    if line or not data_lines:
                        continue
                    data = "\n".join(data_lines)
                    data_lines.clear()
                    if trace:
                        trace.record_raw(data)
                    if data == "[DONE]":
                        yield ChatEvent(type="done", finish_reason=finish_reason)
                        return
                    chunk = json.loads(data)
                    if not isinstance(chunk, dict) or chunk.get("error"):
                        raise ProviderError("Inference server returned a streaming error.")
                    if trace:
                        for key in ("usage", "timings"):
                            value = chunk.get(key)
                            if isinstance(value, dict) and len(json.dumps(value)) <= 8192:
                                setattr(trace, key, value)
                    choices = chunk.get("choices", [])
                    if not choices:
                        continue
                    choice = choices[0]
                    delta = choice.get("delta") or {}
                    reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                    if isinstance(reasoning, str) and reasoning:
                        yield ChatEvent(type="reasoning", text=reasoning)
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        yield ChatEvent(type="content", text=content)
                    if choice.get("finish_reason") is not None:
                        finish_reason = str(choice["finish_reason"])
                raise ProviderError("Inference stream ended before completion.")
        except httpx.TimeoutException as exc:
            raise ProviderError("Inference server timed out.") from exc
        except httpx.HTTPStatusError as exc:
            raise ProviderError(f"Inference server returned HTTP {exc.response.status_code}.") from exc
        except httpx.RequestError as exc:
            raise ProviderError("Inference connection interrupted.") from exc
        except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
            raise ProviderError("Invalid inference stream.") from exc
