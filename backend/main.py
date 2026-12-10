from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter
import asyncio

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import StreamingResponse

from .config import Settings
from .agent import RunStore, execute_run
from .inspector import TraceStore
from .templates import TemplateWorkbench
from .tools.registry import REGISTRY, execute_call
from .tools.state import StateStore
from .launcher import Launcher, LauncherError, LaunchRequest
from .providers.base import ChatEvent, ChatRequest, InferenceProvider, ModelInfo, ProviderError
from .providers.openai_compatible import OpenAICompatibleProvider

VERSION = "0.0.12"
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
            app.state.launcher = Launcher(settings)
            app.state.traces = TraceStore()
            app.state.runs = RunStore()
            app.state.working_state = StateStore(settings.state_db_path)
            app.state.templates = TemplateWorkbench(client)
            try:
                yield
            finally:
                await app.state.launcher.stop()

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

    def check_local_request(request: Request):
        # Reject browser cross-origin requests and DNS-rebinding hostnames.
        if request.url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise HTTPException(403, "Local access required.")
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
            raise HTTPException(403, "Cross-origin requests are not allowed.")
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Cross-site requests are not allowed.")

    def check_launcher_request(request: Request):
        check_local_request(request)
        return request.app.state.launcher

    @app.get("/api/templates/active")
    async def active_template(request: Request):
        check_local_request(request)
        try:
            return await request.app.state.templates.discover()
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from exc

    @app.post("/api/templates/preview")
    async def preview_template(request: Request, payload: ChatRequest):
        check_local_request(request)
        try:
            return await request.app.state.templates.preview(payload)
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from exc

    @app.get("/api/tools")
    async def tools(request: Request):
        check_local_request(request)
        return [tool.definition() for tool in REGISTRY.values()]

    @app.post("/api/inference/chat")
    async def chat(request: Request, payload: ChatRequest):
        check_local_request(request)
        provider: InferenceProvider = request.app.state.provider

        if payload.agent_loop:
            try:
                run = request.app.state.runs.begin()
            except ProviderError as exc:
                raise HTTPException(503, str(exc)) from exc

            async def agent_events():
                stream = execute_run(payload, provider, request.app.state.templates, request.app.state.traces, run, request.app.state.working_state)
                try:
                    async for event in stream:
                        yield "data: " + event.model_dump_json() + "\n\n"
                finally:
                    await stream.aclose()

            return StreamingResponse(agent_events(), media_type="text/event-stream", headers={
                "Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-Reinsmith-Run-ID": run.id})

        trace = request.app.state.traces.begin(payload.model)

        async def events():
            stream = provider.stream_chat(payload, trace)
            try:
                if trace and payload.capture_rendered_prompt:
                    trace.prompt_capture_state = "rendering"
                    capture_start = perf_counter()
                    try:
                        trace.rendered_prompt = await asyncio.wait_for(
                            request.app.state.templates.render_payload(payload.upstream_payload(), timeout=5.0),
                            timeout=5.0,
                        )
                        trace.prompt_capture_state = "reconstructed"
                    except (ProviderError, TimeoutError) as exc:
                        trace.prompt_capture_state = "unavailable"
                        trace.prompt_capture_error = str(exc) or "Prompt rendering timed out."
                    finally:
                        trace.prompt_capture_ms = round((perf_counter() - capture_start) * 1000, 2)
                        if trace.prompt_capture_state == "rendering":
                            trace.prompt_capture_state = "interrupted"
                        # Keep inference telemetry independent of the diagnostic call.
                        trace.clock = perf_counter()
                async for event in stream:
                    if event.type == "tool_call":
                        if trace:
                            trace.record_event(event)
                        yield "data: " + event.model_dump_json() + "\n\n"
                        result = execute_call(event.tool_call, payload.enabled_tools, request.app.state.working_state, payload.conversation_id)
                        event = ChatEvent(type="tool_result", tool_result=result)
                    if trace:
                        trace.record_event(event)
                        if event.type == "done":
                            trace.finish()
                    yield "data: " + event.model_dump_json() + "\n\n"
            except ProviderError as exc:
                event = ChatEvent(type="error", text=str(exc))
                if trace:
                    trace.record_event(event)
                    trace.finish()
                yield "data: " + event.model_dump_json() + "\n\n"
            finally:
                if trace and trace.duration_ms is None:
                    trace.finish()
                await stream.aclose()

        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        if trace:
            headers["X-Reinsmith-Trace-ID"] = trace.id
        return StreamingResponse(events(), media_type="text/event-stream", headers=headers)

    @app.get("/api/inspector/runs/{run_id}")
    async def run_detail(request: Request, run_id: str):
        check_local_request(request)
        run = request.app.state.runs.runs.get(run_id)
        if run is None:
            raise HTTPException(404, "Run not found.")
        return run.summary()

    @app.get("/api/inspector/traces")
    async def traces(request: Request):
        check_local_request(request)
        return [trace.summary() for trace in reversed(list(request.app.state.traces.traces.values()))]

    @app.get("/api/inspector/traces/{trace_id}/summary")
    async def trace_summary(request: Request, trace_id: str):
        check_local_request(request)
        trace = request.app.state.traces.traces.get(trace_id)
        if trace is None:
            raise HTTPException(404, "Trace not found.")
        return trace.summary()

    @app.get("/api/inspector/traces/{trace_id}")
    async def trace_detail(request: Request, trace_id: str):
        check_local_request(request)
        trace = request.app.state.traces.traces.get(trace_id)
        if trace is None:
            raise HTTPException(404, "Trace not found.")
        return trace.detail()

    @app.delete("/api/inspector/traces")
    async def clear_traces(request: Request):
        check_local_request(request)
        request.app.state.traces.clear()
        request.app.state.runs.clear()
        return {"status": "ok"}

    @app.get("/api/launcher/status")
    async def launcher_status(request: Request):
        return check_launcher_request(request).status()

    @app.get("/api/launcher/models")
    async def launcher_models(request: Request):
        return check_launcher_request(request).models()

    @app.post("/api/launcher/start")
    async def launcher_start(request: Request, launch: LaunchRequest):
        launcher = check_launcher_request(request)
        try:
            return await launcher.start(launch)
        except LauncherError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/launcher/stop")
    async def launcher_stop(request: Request):
        return await check_launcher_request(request).stop()

    app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
    return app


app = create_app()
