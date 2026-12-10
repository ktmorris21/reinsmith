"""Bounded native tool execution loop; one trace per inference, one run per turn."""
import asyncio
import json
from dataclasses import dataclass, field
from time import perf_counter
from uuid import uuid4

from .providers.base import ChatEvent, ProviderError
from .tools.registry import execute_call

MAX_STEPS = 5
MAX_CALLS = 12
MAX_TEXT = 256 * 1024


@dataclass
class Run:
    id: str = field(default_factory=lambda: uuid4().hex)
    started: float = field(default_factory=perf_counter)
    state: str = "running"
    steps: list = field(default_factory=list)
    tool_calls: int = 0
    duration_ms: float | None = None
    error: str | None = None

    def summary(self):
        stats = [step.get("statistics", {}) for step in self.steps]
        def total(key):
            values = [s.get(key) for s in stats]
            return sum(values) if values and all(v is not None for v in values) else None
        return {"id": self.id, "state": self.state, "steps": self.steps,
                "inference_calls": len(self.steps), "tool_calls": self.tool_calls,
                "duration_ms": self.duration_ms, "error": self.error,
                "prompt_tokens": total("prompt_tokens"),
                "completion_tokens": total("completion_tokens"),
                "engine_ms": total("engine_ms")}


class RunStore:
    def __init__(self, limit=20):
        self.limit = limit
        self.runs = {}

    def begin(self):
        while len(self.runs) >= self.limit:
            oldest = next((key for key, run in self.runs.items() if run.state != "running"), None)
            if oldest is None:
                raise ProviderError("Too many active runs.")
            del self.runs[oldest]
        run = Run()
        self.runs[run.id] = run
        return run

    def clear(self):
        self.runs = {key: run for key, run in self.runs.items() if run.state == "running"}


async def capture_prompt(templates, payload, trace):
    if not trace or not payload.capture_rendered_prompt:
        return
    trace.prompt_capture_state = "rendering"
    started = perf_counter()
    try:
        trace.rendered_prompt = await asyncio.wait_for(
            templates.render_payload(payload.upstream_payload(), timeout=5.0), timeout=5.0)
        trace.prompt_capture_state = "reconstructed"
    except (ProviderError, TimeoutError) as exc:
        trace.prompt_capture_state = "unavailable"
        trace.prompt_capture_error = str(exc) or "Prompt rendering timed out."
    finally:
        trace.prompt_capture_ms = round((perf_counter() - started) * 1000, 2)
        if trace.prompt_capture_state == "rendering":
            trace.prompt_capture_state = "interrupted"
        trace.clock = perf_counter()


async def execute_run(payload, provider, templates, traces, run, state_store=None):
    messages = [message.model_dump() for message in payload.messages]
    seen_ids = set()
    active_trace = None
    try:
        for index in range(1, MAX_STEPS + 1):
            active_trace = traces.begin(payload.model)
            if active_trace is None:
                raise ProviderError("Trace capacity exhausted; run stopped.")
            trace = active_trace
            trace.run_id = run.id
            trace.step_index = index
            run.steps.append({"id": trace.id, "step": index})
            current = payload.model_copy()
            current._agent_messages = list(messages)
            calls = []
            content = ""
            reasoning = ""
            finish = None
            received_done = False
            yield ChatEvent(type="step", step={"index": index, "trace_id": trace.id})
            await capture_prompt(templates, current, trace)
            stream = provider.stream_chat(current, trace)
            try:
                async for event in stream:
                    trace.record_event(event)
                    if event.type == "done":
                        received_done = True
                        finish = event.finish_reason
                        break
                    if event.type == "tool_call":
                        calls.append(event.tool_call)
                    elif event.type == "content":
                        content += event.text
                    elif event.type == "reasoning":
                        reasoning += event.text
                    if len(content) + len(reasoning) > MAX_TEXT:
                        raise ProviderError("Inference output exceeds run limit.")
                    yield event
            finally:
                await stream.aclose()
            if not received_done:
                raise ProviderError("Inference step ended without completion.")
            trace.finish()
            if not calls:
                run.steps[-1] = {"step": index, **trace.summary()}
                run.state = "completed"
                run.duration_ms = round((perf_counter() - run.started) * 1000, 2)
                yield ChatEvent(type="done", finish_reason=finish, run=run.summary())
                return
            if index == MAX_STEPS or run.tool_calls + len(calls) > MAX_CALLS:
                raise ProviderError("Agent execution limit reached; no further tools executed.")
            if any(call.id in seen_ids for call in calls):
                raise ProviderError("Repeated tool call ID across inference steps.")
            seen_ids.update(call.id for call in calls)
            # Native OpenAI-style tool messages. Never insert tool output as a system message.
            assistant = {"role": "assistant", "content": content or None,
                         "tool_calls": [{"id": call.id, "type": "function",
                                         "function": {"name": call.name, "arguments": call.arguments}}
                                        for call in calls]}
            if reasoning:
                assistant["reasoning_content"] = reasoning
            messages.append(assistant)
            for call in calls:
                await asyncio.sleep(0)
                result = execute_call(call, payload.enabled_tools, state_store, payload.conversation_id)
                run.tool_calls += 1
                result_event = ChatEvent(type="tool_result", tool_result=result)
                trace.record_event(result_event)
                messages.append({"role": "tool", "tool_call_id": call.id,
                                 "content": json.dumps({"status": result["status"],
                                    **({"result": result["result"]} if result["status"] == "ok"
                                       else {"error": result["error"]})})})
                yield result_event
            run.steps[-1] = {"step": index, **trace.summary()}
            active_trace = None
        raise ProviderError("Agent execution limit reached.")
    except ProviderError as exc:
        run.state = "failed"
        run.error = str(exc)
        event = ChatEvent(type="error", text=str(exc))
        if active_trace:
            # A completed inference can still be part of a failed run.
            if active_trace.duration_ms is None:
                active_trace.record_event(event)
                active_trace.finish()
            run.steps[-1] = {"step": active_trace.step_index, **active_trace.summary()}
        run.duration_ms = round((perf_counter() - run.started) * 1000, 2)
        event.run = run.summary()
        yield event
    finally:
        if active_trace:
            if active_trace.duration_ms is None:
                active_trace.finish()
            run.steps[-1] = {"step": active_trace.step_index, **active_trace.summary()}
        if run.state == "running":
            run.state = "interrupted"
        if run.duration_ms is None:
            run.duration_ms = round((perf_counter() - run.started) * 1000, 2)
