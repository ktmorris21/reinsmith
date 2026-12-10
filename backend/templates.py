"""Optional native template endpoints; never execute Jinja in Reinsmith."""
import hashlib
import httpx
from .providers.base import ChatRequest, ProviderError


class TemplateWorkbench:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def call(self, method, endpoint, **kwargs):
        base = self.client.base_url
        if not base.path.rstrip("/").endswith("/v1"):
            raise ProviderError("Template endpoints require an API base ending in /v1.")
        url = base.copy_with(path=base.path.rstrip("/")[:-3] + "/" + endpoint)
        try:
            response = await self.client.request(method, url, **kwargs)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except httpx.HTTPStatusError as exc:
            raise ProviderError(f"Template endpoint {endpoint} returned HTTP {exc.response.status_code}; it may not be supported.") from exc
        except httpx.RequestError as exc:
            raise ProviderError("Cannot reach inference server.") from exc
        except ValueError as exc:
            raise ProviderError("Invalid template endpoint response.") from exc

    async def discover(self):
        data = await self.call("GET", "props")
        source = data.get("chat_template")
        if not isinstance(source, str) or not source:
            raise ProviderError("Provider did not report an active chat template.")
        if len(source.encode()) > 512 * 1024:
            raise ProviderError("Template exceeds capture limit.")
        return {"source": source, "fingerprint": hashlib.sha256(source.encode()).hexdigest()}

    async def render_payload(self, payload: dict, timeout=10.0):
        data = await self.call("POST", "apply-template", json=payload, timeout=timeout)
        prompt = data.get("prompt")
        if not isinstance(prompt, str) or len(prompt.encode()) > 512 * 1024:
            raise ProviderError("Rendered prompt missing or exceeds capture limit.")
        return prompt

    async def preview(self, request: ChatRequest):
        payload = {"model": request.model, "messages": [m.model_dump() for m in request.messages]}
        if request.chat_template_kwargs:
            payload["chat_template_kwargs"] = request.chat_template_kwargs
        prompt = await self.render_payload(payload)
        return {"prompt": prompt, "request": payload}
