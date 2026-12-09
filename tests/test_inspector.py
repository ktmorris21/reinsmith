import json

import httpx
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.inspector import TraceStore
from backend.main import create_app


def test_trace_capture():
    payloads = []
    def handler(request):
        payloads.append(json.loads(request.content))
        chunks = [
            {"choices": [{"delta": {"reasoning_content": "thinking"}}]},
            {"choices": [{"delta": {"content": "answer"}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 12, "completion_tokens": 5},
             "timings": {"predicted_per_second": 20}},
        ]
        return httpx.Response(200, text="".join(
            "data: " + json.dumps(chunk) + "\n\n" for chunk in chunks
        ) + "data: [DONE]\n\n")
    with TestClient(create_app(Settings("https://example.com/v1", "secret-key"), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        assert client.post("/api/inference/chat", json={"model":"m","messages":[{"role":"user","content":"hi"}]}).status_code == 200
        traces = client.get("/api/inspector/traces").json()
        assert len(traces) == 1
        trace = client.get("/api/inspector/traces/" + traces[0]["id"]).json()
        assert trace["request"] == payloads[0]
        assert trace["state"] == "completed"
        assert trace["usage"]["prompt_tokens"] == 12
        assert trace["timings"]["predicted_per_second"] == 20
        assert trace["raw"][-1]["data"] == "[DONE]"
        assert [e["type"] for e in trace["normalized"]] == ["reasoning", "content", "done"]
        assert 0 <= trace["first_output_ms"] <= trace["first_content_ms"] <= trace["duration_ms"]
        assert "secret-key" not in json.dumps(trace)
        assert client.delete("/api/inspector/traces").status_code == 200
        assert client.get("/api/inspector/traces").json() == []


def test_failed_trace():
    with TestClient(create_app(Settings(), httpx.MockTransport(lambda request: httpx.Response(503))), base_url="http://localhost") as client:
        client.post("/api/inference/chat", json={"model":"m","messages":[{"role":"user","content":"hi"}]})
        trace = client.get("/api/inspector/traces").json()[0]
        assert trace["state"] == "failed"
        assert trace["http_status"] == 503
        assert trace["duration_ms"] is not None
        assert client.get("/api/inspector/traces", headers={"Host":"evil.example"}).status_code == 403


def test_bounds_and_interruption():
    store = TraceStore(limit=1)
    trace = store.begin("m")
    assert store.begin("other") is None
    trace.record_raw("x" * (512 * 1024 + 1))
    assert trace.detail()["raw_truncated"]
    store.clear()
    assert trace.id in store.traces
    trace.finish()
    assert trace.state == "interrupted"
    assert store.begin("other") is not None
    assert trace.id not in store.traces
