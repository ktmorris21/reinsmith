"""Bounded, in-memory inference traces. No credentials or HTTP headers captured."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import perf_counter
from uuid import uuid4
import json

from .telemetry import normalize_statistics


@dataclass
class Trace:
    id: str = field(default_factory=lambda: uuid4().hex)
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    clock: float = field(default_factory=perf_counter)
    model: str = ""
    run_id: str | None = None
    step_index: int | None = None
    state: str = "running"
    request: dict | None = None
    request_truncated: bool = False
    rendered_prompt: str | None = None
    prompt_capture_state: str = "disabled"
    prompt_capture_error: str | None = None
    prompt_capture_ms: float | None = None
    http_status: int | None = None
    first_event_ms: float | None = None
    first_output_ms: float | None = None
    first_content_ms: float | None = None
    duration_ms: float | None = None
    usage: dict | None = None
    timings: dict | None = None
    finish_reason: str | None = None
    error: str | None = None
    raw: list = field(default_factory=list)
    normalized: list = field(default_factory=list)
    tool_events: list = field(default_factory=list)
    raw_count: int = 0
    normalized_count: int = 0
    raw_bytes: int = 0
    normalized_bytes: int = 0

    def elapsed(self):
        return round((perf_counter() - self.clock) * 1000, 2)

    def capture_request(self, payload):
        encoded = json.dumps(payload, ensure_ascii=False)
        if len(encoded.encode("utf-8")) <= 512 * 1024:
            self.request = payload
        else:
            self.request_truncated = True

    def record_raw(self, data):
        if self.first_event_ms is None:
            self.first_event_ms = self.elapsed()
        self.raw_count += 1
        size = len(data.encode("utf-8"))
        if len(self.raw) < 5000 and self.raw_bytes + size <= 512 * 1024:
            self.raw.append({"ms": self.elapsed(), "data": data})
            self.raw_bytes += size

    def record_event(self, event):
        elapsed = self.elapsed()
        if event.type in {"reasoning", "content"} and self.first_output_ms is None:
            self.first_output_ms = elapsed
        if event.type == "content" and self.first_content_ms is None:
            self.first_content_ms = elapsed
        self.normalized_count += 1
        data = event.model_dump()
        if event.type in {"tool_call", "tool_result"}:
            self.tool_events.append({"ms": elapsed, **data})
        size = len(json.dumps(data).encode("utf-8"))
        if len(self.normalized) < 5000 and self.normalized_bytes + size <= 512 * 1024:
            self.normalized.append({"ms": elapsed, **data})
            self.normalized_bytes += size
        if event.type == "done":
            self.state = "completed"
            self.finish_reason = event.finish_reason
        elif event.type == "error":
            self.state = "failed"
            self.error = event.text

    def finish(self):
        if self.state == "running":
            self.state = "interrupted"
        self.duration_ms = self.elapsed()

    def summary(self):
        return {**{key: getattr(self, key) for key in (
            "id", "started_at", "model", "state", "http_status", "run_id", "step_index",
            "first_event_ms", "first_output_ms", "first_content_ms", "duration_ms",
            "usage", "timings", "finish_reason", "error", "raw_count", "normalized_count"
        )}, "statistics": normalize_statistics(self.usage, self.timings)}

    def detail(self):
        return {**self.summary(), "request": self.request,
                "request_truncated": self.request_truncated,
                "rendered_prompt": self.rendered_prompt,
                "prompt_capture_state": self.prompt_capture_state,
                "prompt_capture_error": self.prompt_capture_error,
                "prompt_capture_ms": self.prompt_capture_ms,
                "raw": self.raw, "normalized": self.normalized, "tool_events": self.tool_events,
                "raw_truncated": self.raw_count > len(self.raw),
                "normalized_truncated": self.normalized_count > len(self.normalized)}


class TraceStore:
    def __init__(self, limit=20):
        self.limit = limit
        self.traces = {}

    def begin(self, model):
        while len(self.traces) >= self.limit:
            oldest = next((key for key, trace in self.traces.items()
                           if trace.duration_ms is not None), None)
            if oldest is None:
                return None
            del self.traces[oldest]
        trace = Trace(model=model)
        self.traces[trace.id] = trace
        return trace

    def clear(self):
        self.traces = {key: trace for key, trace in self.traces.items()
                       if trace.duration_ms is None}
