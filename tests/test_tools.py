import json
import httpx
import pytest
from fastapi.testclient import TestClient
from backend.config import Settings
from backend.main import create_app
from backend.tools.calculator import calculate, CalculatorError


def test_calculator():
    assert calculate("827364 * 928471") == str(827364 * 928471)
    assert calculate("0.1 + 0.2") == "3/10"
    assert calculate("2 ** -3") == "1/8"


@pytest.mark.parametrize("expression", ["__import__('os')", "1/0", "2**999999", "True", "[1]", "2**(2**64)", "1e999"])
def test_calculator_rejects(expression):
    with pytest.raises(CalculatorError):
        calculate(expression)


def stream(chunks):
    return httpx.Response(200, text="".join("data: " + json.dumps({"choices":[chunk]}) + "\n\n" for chunk in chunks) + "data: [DONE]\n\n")


def test_tool_roundtrip():
    seen = []
    def handler(request):
        payload = json.loads(request.content)
        seen.append(payload)
        if request.url.path == "/apply-template":
            return httpx.Response(200, json={"prompt":"tools"})
        return stream([
            {"delta":{"tool_calls":[{"index":0,"id":"c1","type":"function","function":{"name":"calculator","arguments":"{\"expression\":"}}]}},
            {"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\"2*3\"}"}}]}},
            {"delta":{},"finish_reason":"tool_calls"},
        ])
    with TestClient(create_app(Settings(), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        response = client.post("/api/inference/chat", json={"model":"m","messages":[{"role":"user","content":"calculate"}],"enabled_tools":["calculator"],"capture_rendered_prompt":True})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert [e["type"] for e in events] == ["tool_call","tool_result","done"]
        assert events[1]["tool_result"]["result"] == "6"
        assert seen[0] == seen[1]
        assert seen[1]["tools"][0]["function"]["name"] == "calculator"
        assert "enabled_tools" not in seen[1]
        detail = client.get("/api/inspector/traces/" + response.headers["X-Reinsmith-Trace-ID"]).json()
        assert len(detail["tool_events"]) == 2


def test_disabled_tool_cannot_execute():
    def handler(request):
        assert "tools" not in json.loads(request.content)
        return stream([{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"calculator","arguments":"{\"expression\":\"2+2\"}"}}]},"finish_reason":"tool_calls"}])
    with TestClient(create_app(Settings(), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        response = client.post("/api/inference/chat", json={"model":"m","messages":[{"role":"user","content":"hi"}]})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert events[1]["tool_result"]["status"] == "error"
        assert "result" not in events[1]["tool_result"]


def test_incomplete_call_never_executes():
    def handler(request):
        return stream([{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"calculator","arguments":"{}"}}]},"finish_reason":"length"}])
    with TestClient(create_app(Settings(), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        response = client.post("/api/inference/chat", json={"model":"m","messages":[{"role":"user","content":"hi"}],"enabled_tools":["calculator"]})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert [e["type"] for e in events] == ["error"]
