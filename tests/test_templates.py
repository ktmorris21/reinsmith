import json
import httpx
from fastapi.testclient import TestClient
from backend.config import Settings
from backend.main import create_app


def test_template_discovery_preview_and_chat():
    seen = []
    def handler(request):
        assert request.headers["Authorization"] == "Bearer key"
        if request.url.path == "/proxy/props":
            return httpx.Response(200, json={"chat_template":"{{ messages }}", "secret":"not returned"})
        body = json.loads(request.content)
        seen.append(body)
        if request.url.path == "/proxy/apply-template":
            return httpx.Response(200, json={"prompt":"rendered"})
        assert request.url.path == "/proxy/v1/chat/completions"
        return httpx.Response(200, text="data: [DONE]\n\n")
    with TestClient(create_app(Settings("https://example.com/proxy/v1", "key"), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        source = client.get("/api/templates/active").json()
        assert source["source"] == "{{ messages }}"
        assert "secret" not in source
        body = {"model":"m","messages":[{"role":"system","content":"Instructions"},{"role":"user","content":"Hello"}],"chat_template_kwargs":{"reasoning_effort":"high","enable_thinking":False}}
        assert client.post("/api/templates/preview", json=body).json()["prompt"] == "rendered"
        assert client.post("/api/inference/chat", json=body).status_code == 200
        assert seen[0]["chat_template_kwargs"] == seen[1]["chat_template_kwargs"]
        assert seen[0]["messages"] == seen[1]["messages"]
        trace = client.get("/api/inspector/traces").json()[0]
        assert client.get("/api/inspector/traces/" + trace["id"]).json()["request"] == seen[1]


def test_unsupported_and_origin():
    with TestClient(create_app(Settings(), httpx.MockTransport(lambda r: httpx.Response(404))), base_url="http://localhost") as client:
        assert client.get("/api/templates/active").status_code == 502
        assert client.get("/api/templates/active", headers={"Host":"evil.example"}).status_code == 403
        assert client.post("/api/templates/preview", json={"model":"m","messages":[{"role":"user","content":"hi"}],"chat_template_kwargs":[]}).status_code == 422


def test_native_chat_omits_kwargs():
    def handler(request):
        assert "chat_template_kwargs" not in json.loads(request.content)
        return httpx.Response(200, text="data: [DONE]\n\n")
    with TestClient(create_app(Settings(), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        assert client.post("/api/inference/chat", json={"model":"m","messages":[{"role":"user","content":"hi"}]}).status_code == 200
