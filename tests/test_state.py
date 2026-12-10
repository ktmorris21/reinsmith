import json
import httpx
from fastapi.testclient import TestClient
from backend.config import Settings
from backend.main import create_app
from backend.providers.base import ChatRequest, ToolCall
from backend.tools.registry import execute_call
from backend.tools.state import StateStore

A = "a" * 32
B = "b" * 32
TOOLS = ["state_set", "state_get", "state_list", "state_delete"]


def invoke(store, scope, name, args, enabled=TOOLS):
    return execute_call(ToolCall(id="c", name=name, arguments=json.dumps(args)), enabled, store, scope)


def test_state_lifecycle(tmp_path):
    path = tmp_path / "state.sqlite3"
    store = StateStore(path)
    value = {"steps": [1, True, None], "status": "pending"}
    assert invoke(store, A, "state_set", {"key": "task", "value": value})["status"] == "ok"
    store = StateStore(path)
    assert invoke(store, A, "state_get", {"key": "task"})["result"]["value"] == value
    assert invoke(store, B, "state_get", {"key": "task"})["result"]["found"] is False
    assert invoke(store, A, "state_list", {})["result"]["keys"] == ["task"]
    assert invoke(store, A, "state_set", {"key": "task", "value": None})["status"] == "ok"
    assert invoke(store, A, "state_get", {"key": "task"})["result"] == {"key": "task", "found": True, "value": None}
    assert invoke(store, A, "state_delete", {"key": "task"})["result"]["deleted"]
    assert not invoke(store, A, "state_delete", {"key": "task"})["result"]["deleted"]


def test_state_limits_and_permissions(tmp_path):
    store = StateStore(tmp_path / "state.sqlite3")
    assert invoke(store, A, "state_set", {"key": "x", "value": 1}, [])["status"] == "error"
    assert invoke(store, None, "state_list", {})["status"] == "error"
    assert invoke(store, A, "state_get", {"key": "x", "scope": B})["status"] == "error"
    assert invoke(store, A, "state_set", {"key": "x", "value": "a" * 17000})["status"] == "error"
    store.MAX_KEYS = 1
    assert invoke(store, A, "state_set", {"key": "x", "value": 1})["status"] == "ok"
    assert invoke(store, A, "state_set", {"key": "y", "value": 2})["status"] == "error"
    assert invoke(store, A, "state_set", {"key": "x", "value": 3})["status"] == "ok"


def test_agent_state_roundtrip(tmp_path):
    calls = 0
    def handler(request):
        nonlocal calls
        payload = json.loads(request.content)
        assert "conversation_id" not in payload
        calls += 1
        if calls <= 2:
            name = "state_set" if calls == 1 else "state_get"
            args = {"key": "answer", **({"value": 42} if calls == 1 else {})}
            delta = {"tool_calls": [{"index": 0, "id": str(calls), "type": "function",
                       "function": {"name": name, "arguments": json.dumps(args)}}]}
            finish = "tool_calls"
        else:
            assert json.loads(payload["messages"][-1]["content"])["result"]["value"] == 42
            delta, finish = {"content": "42"}, "stop"
        return httpx.Response(200, text="data: " + json.dumps({"choices": [{"delta": delta, "finish_reason": finish}]}) + "\n\ndata: [DONE]\n\n")
    with TestClient(create_app(Settings(state_db_path=tmp_path / "state.sqlite3"), httpx.MockTransport(handler)), base_url="http://localhost") as client:
        response = client.post("/api/inference/chat", json={"model": "m", "messages": [{"role": "user", "content": "remember 42"}], "agent_loop": True, "enabled_tools": TOOLS, "conversation_id": A})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert events[-1]["type"] == "done"
        assert calls == 3
