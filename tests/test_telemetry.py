import json

import httpx
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.telemetry import normalize_statistics


def test_llama_native_statistics():
    stats = normalize_statistics(None, {"cache_n": 0, "prompt_n": 877,
        "prompt_ms": 1009.271, "predicted_n": 1526, "predicted_ms": 17046.116,
        "prompt_per_second": 868.944, "predicted_per_second": 89.463})
    assert stats["prompt_tokens"] == 877
    assert stats["completion_tokens"] == 1526
    assert stats["total_tokens"] == 2403
    assert stats["generation_tokens_per_second"] == 89.463
    assert abs(stats["engine_ms"] - 18055.387) < 0.001


def test_cached_tokens_and_standard_usage_precedence():
    timings = {"prompt_n": 100, "cache_n": 900, "predicted_n": 20}
    assert normalize_statistics(None, timings)["prompt_tokens"] == 1000
    stats = normalize_statistics({"prompt_tokens": 999, "completion_tokens": 21}, timings)
    assert stats["prompt_tokens"] == 999
    assert stats["completion_tokens"] == 21
    assert stats["evaluated_prompt_tokens"] == 100
    assert stats["cached_prompt_tokens"] == 900
    assert stats["prompt_tokens_source"] == "usage"


def test_missing_and_invalid_metrics():
    stats = normalize_statistics({"prompt_tokens": True}, {"prompt_n": 100, "predicted_n": -1,
        "predicted_per_second": float("inf")})
    assert stats["prompt_tokens"] is None
    assert stats["evaluated_prompt_tokens"] == 100
    assert stats["completion_tokens"] is None
    assert stats["generation_tokens_per_second"] is None
    assert stats["engine_ms"] is None


def test_trace_correlation_and_summary():
    chunk = {"choices": [{"delta": {"content": "hi"}, "finish_reason": "stop"}],
             "timings": {"prompt_n": 4, "cache_n": 1, "predicted_n": 2}}
    transport = httpx.MockTransport(lambda request: httpx.Response(200,
        text="data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n"))
    with TestClient(create_app(Settings(), transport), base_url="http://localhost") as client:
        ids = []
        for _ in range(2):
            response = client.post("/api/inference/chat", json={"model":"m","messages":[{"role":"user","content":"hi"}]})
            id = response.headers["X-Reinsmith-Trace-ID"]
            ids.append(id)
            summary = client.get("/api/inspector/traces/" + id + "/summary").json()
            assert summary["id"] == id
            assert summary["duration_ms"] is not None
            assert summary["statistics"]["prompt_tokens"] == 5
            assert summary["statistics"]["total_tokens"] == 7
            assert "raw" not in summary
        assert ids[0] != ids[1]
