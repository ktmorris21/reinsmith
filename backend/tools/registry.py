"""Backend-owned allowlist of tool definitions and implementations."""
from dataclasses import dataclass
import json
from time import perf_counter
from typing import Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from .calculator import calculate, CalculatorError


class CalculatorArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expression: str = Field(min_length=1, max_length=256)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    arguments: type[BaseModel]
    execute: Callable

    def definition(self):
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": self.arguments.model_json_schema(),
        }}


REGISTRY = {"calculator": Tool(
    "calculator", "Evaluate arithmetic exactly for integers and rational numbers. "
    "Supports +, -, *, /, //, %, ** and parentheses. "
    "Use ** for exponentiation. Returns a result as text.",
    CalculatorArguments, lambda args: calculate(args.expression),
)}


def definitions(enabled):
    return [REGISTRY[name].definition() for name in sorted(set(enabled))]


def execute_call(call, enabled):
    started = perf_counter()
    result = {"id": call.id, "name": call.name, "arguments": call.arguments}
    try:
        if call.name not in enabled or call.name not in REGISTRY:
            raise CalculatorError("Tool is not enabled or registered.")
        tool = REGISTRY[call.name]
        try:
            args = tool.arguments.model_validate_json(call.arguments)
        except (ValidationError, ValueError):
            raise CalculatorError("Invalid tool arguments.") from None
        result.update(status="ok", result=tool.execute(args))
    except CalculatorError as exc:
        result.update(status="error", error=str(exc))
    result["duration_ms"] = round((perf_counter() - started) * 1000, 2)
    return result
