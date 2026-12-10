import json
import httpx
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.config import Settings


def sse(delta, finish):
    return httpx.Response(200, text="data: " + json.dumps({"choices":[{"delta":delta,"finish_reason":finish}]}) + "\n\ndata: [DONE]\n\n")


def call(id="c1"):
    return {"tool_calls":[{"index":0,"id":id,"type":"function","function":{"name":"calculator","arguments":json.dumps({"expression":"6*7"})}}]}


def body():
    return {"model":"m","messages":[{"role":"user","content":"calculate"}],"agent_loop":True,"enabled_tools":["calculator"]}


def events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_agent_round_trip():
    seen = []
    def handler(request):
        data = json.loads(request.content)
        seen.append(data)
        if len(seen) == 1:
            return sse(call(), "tool_calls")
        assert data["messages"][-2]["tool_calls"][0]["id"] == "c1"
        assert data["messages"][-1]["role"] == "tool"
        assert data["messages"][-1]["tool_call_id"] == "c1"
        assert json.loads(data["messages"][-1]["content"])["result"] == "42"
        return sse({"content":"42"}, "stop")
    with TestClient(create_app(Settings(), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        response = client.post("/api/inference/chat", json=body())
        result = events(response)
        assert [e["type"] for e in result] == ["step","tool_call","tool_result","step","content","done"]
        run = client.get("/api/inspector/runs/" + response.headers["X-Reinsmith-Run-ID"]).json()
        assert run["state"] == "completed"
        assert run["inference_calls"] == 2
        assert run["tool_calls"] == 1
        assert result[-1]["run"]["id"] == run["id"]
        assert all("agent_loop" not in p for p in seen)
        traces = client.get("/api/inspector/traces").json()
        assert {t["step_index"] for t in traces} == {1,2}


def test_run_limit():
    count = 0
    def handler(request):
        nonlocal count
        count += 1
        return sse(call(str(count)), "tool_calls")
    with TestClient(create_app(Settings(), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        response = client.post("/api/inference/chat", json=body())
        result = events(response)
        assert count == 5
        assert result[-1]["type"] == "error"
        assert result[-1]["run"]["tool_calls"] == 4
        assert result[-1]["run"]["state"] == "failed"


def test_no_tools_run():
    with TestClient(create_app(Settings(), httpx.MockTransport(lambda r: sse({"content":"hello"}, "stop"))), base_url="http://localhost") as client:
        data = body()
        data["enabled_tools"] = []
        result = events(client.post("/api/inference/chat", json=data))
        assert [e["type"] for e in result] == ["step","content","done"]
        assert result[-1]["run"]["inference_calls"] == 1
