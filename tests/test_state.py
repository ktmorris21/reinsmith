import json
import sqlite3
import httpx
from fastapi.testclient import TestClient
from backend.config import Settings
from backend.main import create_app
from backend.providers.base import ToolCall
from backend.tools.registry import execute_call
from backend.tools.state import StateStore

A = "a" * 32
B = "b" * 32
TOOLS = ["state_set", "state_get", "state_list", "state_delete"]


def invoke(store, name, args, enabled=TOOLS):
    return execute_call(ToolCall(id="c", name=name, arguments=json.dumps(args)), enabled, store)


def test_state_lifecycle(tmp_path):
    path = tmp_path / "state.sqlite3"
    store = StateStore(path)
    value = {"steps": [1, True, None], "status": "pending"}
    assert invoke(store, "state_set", {"key": "task", "value": value})["status"] == "ok"
    store = StateStore(path)
    assert invoke(store, "state_get", {"key": "task"})["result"]["value"] == value
    assert invoke(store, "state_list", {})["result"]["keys"] == ["task"]
    assert invoke(store, "state_set", {"key": "task", "value": None})["status"] == "ok"
    assert invoke(store, "state_get", {"key": "task"})["result"] == {"key": "task", "found": True, "value": None}
    assert invoke(store, "state_delete", {"key": "task"})["result"]["deleted"]
    assert not invoke(store, "state_delete", {"key": "task"})["result"]["deleted"]


def test_state_limits_and_permissions(tmp_path):
    store = StateStore(tmp_path / "state.sqlite3")
    assert invoke(store, "state_set", {"key": "x", "value": 1}, [])["status"] == "error"
    assert invoke(store, "state_get", {"key": "x", "scope": B})["status"] == "error"
    assert invoke(store, "state_set", {"key": "x", "value": "a" * 17000})["status"] == "error"
    store.MAX_KEYS = 1
    assert invoke(store, "state_set", {"key": "x", "value": 1})["status"] == "ok"
    assert invoke(store, "state_set", {"key": "y", "value": 2})["status"] == "error"
    assert invoke(store, "state_set", {"key": "x", "value": 3})["status"] == "ok"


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

def test_legacy_migration(tmp_path):
    path = tmp_path / "state.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE working_state (
            conversation_id TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (conversation_id, key))""")
        db.executemany("INSERT INTO working_state VALUES (?, ?, ?, ?)", [
            (A, "shared", "1", "2026-01-01 00:00:00"),
            (B, "shared", "2", "2026-01-02 00:00:00"),
            (A, "unique", "null", "2026-01-01 00:00:00"),
        ])
    store = StateStore(path)
    keys = invoke(store, "state_list", {})["result"]["keys"]
    assert len(keys) == 3
    assert invoke(store, "state_get", {"key": "shared"})["result"]["value"] == 2
    alias = next(key for key in keys if key.startswith("shared.legacy."))
    assert invoke(store, "state_get", {"key": alias})["result"]["value"] == 1
    assert invoke(store, "state_get", {"key": "unique"})["result"]["found"]
    invoke(store, "state_delete", {"key": "shared"})
    assert not invoke(StateStore(path), "state_get", {"key": "shared"})["result"]["found"]
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM working_state WHERE conversation_id<>?", ("global",)).fetchone()[0] == 3


def test_global_across_requests(tmp_path):
    def handler(request):
        payload = json.loads(request.content)
        assert "conversation_id" not in payload
        name = "state_set" if payload["messages"][0]["content"] == "write" else "state_get"
        args = {"key": "shared", **({"value": 42} if name == "state_set" else {})}
        delta = {"tool_calls": [{"index": 0, "id": "c", "type": "function",
                   "function": {"name": name, "arguments": json.dumps(args)}}]}
        return httpx.Response(200, text="data: " + json.dumps({"choices": [{"delta": delta, "finish_reason": "tool_calls"}]}) + "\n\ndata: [DONE]\n\n")
    settings = Settings(state_db_path=tmp_path / "state.sqlite3")
    with TestClient(create_app(settings, httpx.MockTransport(handler)), base_url="http://localhost") as client:
        for scope, prompt, model in [(A, "write", "m1"), (B, "read", "m2"), (None, "read", "m3")]:
            response = client.post("/api/inference/chat", json={"model": model, "messages": [{"role": "user", "content": prompt}], "enabled_tools": TOOLS, "conversation_id": scope})
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
            result = next(event["tool_result"] for event in events if event["type"] == "tool_result")
            assert result["status"] == "ok"
            if prompt == "read":
                assert result["result"]["value"] == 42
