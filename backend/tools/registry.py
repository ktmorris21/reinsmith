"""Backend-owned allowlist of tool definitions and implementations."""
from dataclasses import dataclass
import json
from time import perf_counter
from typing import Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError, JsonValue
from .calculator import calculate, CalculatorError
from .state import StateError


class StateListArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class StateKeyArguments(StateListArguments):
    key: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_.-]+$")


class StateSetArguments(StateKeyArguments):
    value: JsonValue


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


# State implementations receive a backend-selected conversation scope, not model input.
for name, description, arguments in [
    ("state_set", "Store or replace a JSON value under a key in this conversation's persistent working state.", StateSetArguments),
    ("state_get", "Retrieve a saved value by key. found=false means the key does not exist.", StateKeyArguments),
    ("state_list", "List saved working-state keys in this conversation.", StateListArguments),
    ("state_delete", "Delete a saved working-state key in this conversation.", StateKeyArguments),
]:
    REGISTRY[name] = Tool(name, description, arguments, None)


def definitions(enabled):
    return [REGISTRY[name].definition() for name in sorted(set(enabled))]


def execute_call(call, enabled, state_store=None, conversation_id=None):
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
        if tool.name.startswith("state_"):
            if state_store is None:
                raise StateError("Working state is unavailable.")
            output = state_store.execute(conversation_id, tool.name[6:], args)
        else:
            output = tool.execute(args)
        result.update(status="ok", result=output)
    except (CalculatorError, StateError) as exc:
        result.update(status="error", error=str(exc))
    result["duration_ms"] = round((perf_counter() - started) * 1000, 2)
    return result
