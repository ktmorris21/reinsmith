import json
import httpx
from fastapi.testclient import TestClient
from backend.config import Settings
from backend.main import create_app


def test_capture_matches_full_upstream_request():
    seen = []
    prompt = "<|start|>system<|message|>Identity\n<|end|>"
    def handler(request):
        body = json.loads(request.content)
        seen.append((request.url.path, body))
        if request.url.path == "/apply-template":
            return httpx.Response(200, json={"prompt": prompt})
        return httpx.Response(200, text="data: [DONE]\n\n")
    with TestClient(create_app(Settings(), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        result = client.post("/api/inference/chat", json={"model":"m","messages":[{"role":"system","content":"Instructions"},{"role":"user","content":"First"},{"role":"assistant","content":"Answer"},{"role":"user","content":"Second"}],"chat_template_kwargs":{"reasoning_effort":"high"},"capture_rendered_prompt":True})
        assert result.status_code == 200
        assert [path for path, _ in seen] == ["/apply-template", "/v1/chat/completions"]
        assert seen[0][1] == seen[1][1]
        assert "capture_rendered_prompt" not in seen[1][1]
        trace = client.get("/api/inspector/traces/" + result.headers["X-Reinsmith-Trace-ID"]).json()
        assert trace["rendered_prompt"] == prompt
        assert trace["prompt_capture_state"] == "reconstructed"
        assert trace["prompt_capture_ms"] >= 0
        assert trace["state"] == "completed"


def test_capture_failure_does_not_prevent_chat():
    def handler(request):
        if request.url.path == "/apply-template":
            return httpx.Response(404)
        return httpx.Response(200, text="data: [DONE]\n\n")
    with TestClient(create_app(Settings(), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        result = client.post("/api/inference/chat", json={"model":"m","messages":[{"role":"user","content":"hi"}],"capture_rendered_prompt":True})
        trace = client.get("/api/inspector/traces/" + result.headers["X-Reinsmith-Trace-ID"]).json()
        assert trace["state"] == "completed"
        assert trace["prompt_capture_state"] == "unavailable"
        assert trace["rendered_prompt"] is None
        assert "404" in trace["prompt_capture_error"]


def test_capture_disabled():
    def handler(request):
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(200, text="data: [DONE]\n\n")
    with TestClient(create_app(Settings(), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        result = client.post("/api/inference/chat", json={"model":"m","messages":[{"role":"user","content":"hi"}]})
        trace = client.get("/api/inspector/traces/" + result.headers["X-Reinsmith-Trace-ID"]).json()
        assert trace["prompt_capture_state"] == "disabled"
