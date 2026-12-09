from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles

from .config import Settings
from .providers.base import InferenceProvider, ModelInfo, ProviderError
from .providers.openai_compatible import OpenAICompatibleProvider

VERSION = "0.0.2"
FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def create_app(settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        headers = {}
        if settings.inference_api_key:
            headers["Authorization"] = f"Bearer {settings.inference_api_key}"
        async with httpx.AsyncClient(
            base_url=settings.inference_base_url.rstrip("/") + "/",
            headers=headers,
            timeout=httpx.Timeout(10.0, connect=5.0),
            follow_redirects=False,
            transport=transport,
        ) as client:
            app.state.provider = OpenAICompatibleProvider(client)
            yield

    app = FastAPI(title="Reinsmith", version=VERSION, lifespan=lifespan)

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "version": VERSION}

    @app.get("/api/inference/models", response_model=list[ModelInfo])
    async def models(request: Request):
        provider: InferenceProvider = request.app.state.provider
        try:
            return await provider.list_models()
        except ProviderError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
    return app


app = create_app()
