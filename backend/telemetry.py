"""Normalize reported inference metrics without estimating missing token counts."""
import math


def number(value):
    if type(value) in (int, float) and 0 <= value <= 1e15 and math.isfinite(value):
        return value
    return None


def count(value):
    return value if type(value) is int and 0 <= value <= 10**12 else None


def normalize_statistics(usage=None, timings=None):
    usage = usage or {}
    timings = timings or {}
    evaluated = count(timings.get("prompt_n"))
    cached = count(timings.get("cache_n"))
    details = usage.get("prompt_tokens_details")
    if cached is None and isinstance(details, dict):
        cached = count(details.get("cached_tokens"))
    prompt = count(usage.get("prompt_tokens"))
    prompt_source = "usage" if prompt is not None else None
    if prompt is None and evaluated is not None and cached is not None:
        prompt = evaluated + cached
        prompt_source = "timings.prompt_n + cache_n"
    completion = count(usage.get("completion_tokens"))
    completion_source = "usage" if completion is not None else None
    if completion is None:
        completion = count(timings.get("predicted_n"))
        if completion is not None:
            completion_source = "timings.predicted_n"
    total = count(usage.get("total_tokens"))
    if total is None and prompt is not None and completion is not None:
        total = prompt + completion
    prompt_ms = number(timings.get("prompt_ms"))
    generation_ms = number(timings.get("predicted_ms"))
    engine_ms = None if prompt_ms is None or generation_ms is None else prompt_ms + generation_ms
    completion_details = usage.get("completion_tokens_details")
    reasoning = count(completion_details.get("reasoning_tokens")) if isinstance(completion_details, dict) else None
    return {
        "prompt_tokens": prompt, "prompt_tokens_source": prompt_source,
        "evaluated_prompt_tokens": evaluated, "cached_prompt_tokens": cached,
        "completion_tokens": completion, "completion_tokens_source": completion_source,
        "total_tokens": total, "reasoning_tokens": reasoning,
        "prompt_ms": prompt_ms, "generation_ms": generation_ms, "engine_ms": engine_ms,
        "prompt_tokens_per_second": number(timings.get("prompt_per_second")),
        "generation_tokens_per_second": number(timings.get("predicted_per_second")),
    }
