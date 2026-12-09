import json

import httpx
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app


def events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def request_chat(client):
    return client.post("/api/inference/chat", json={
        "model": "test-model",
        "messages": [{"role": "user", "content": "Hello"}],
    })


def test_stream_chat():
    def handler(request):
        assert str(request.url) == "https://example.com/proxy/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-key"
        payload = json.loads(request.content)
        assert payload["stream"] is True
        assert payload["model"] == "test-model"
        assert payload["messages"] == [{"role": "user", "content": "Hello"}]
        chunks = [
            {"choices": [{"delta": {"role": "assistant"}}]},
            {"choices": [{"delta": {"reasoning_content": "Thinking"}}]},
            {"choices": [{"delta": {"content": "Hello"}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        ]
        body = "".join("data: " + json.dumps(chunk) + "\n\n" for chunk in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    with TestClient(create_app(Settings("https://example.com/proxy/v1", "test-key"), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        response = request_chat(client)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        result = events(response)
        assert [e["type"] for e in result] == ["reasoning", "content", "done"]
        assert result[0]["text"] == "Thinking"
        assert result[1]["text"] == "Hello"
        assert result[2]["finish_reason"] == "stop"


def test_stream_http_error():
    transport = httpx.MockTransport(lambda request: httpx.Response(503, text="private details"))
    with TestClient(create_app(Settings(), transport), base_url="http://localhost") as client:
        result = events(request_chat(client))
        assert result[0]["type"] == "error"
        assert "503" in result[0]["text"]
        assert "private details" not in result[0]["text"]


def test_truncated_stream():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text='data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'))
    with TestClient(create_app(Settings(), transport), base_url="http://localhost") as client:
        assert [e["type"] for e in events(request_chat(client))] == ["content", "error"]


def test_invalid_stream():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text="data: invalid-json\n\n"))
    with TestClient(create_app(Settings(), transport), base_url="http://localhost") as client:
        assert events(request_chat(client))[0]["type"] == "error"


def test_chat_request_validation_and_origin():
    with TestClient(create_app(Settings()), base_url="http://localhost") as client:
        assert client.post("/api/inference/chat", json={"model": "x", "messages": []}).status_code == 422
        assert client.post("/api/inference/chat", json={"model": "x", "messages": [{"role": "user", "content": "hi"}]}, headers={"Origin": "https://evil.example"}).status_code == 403
