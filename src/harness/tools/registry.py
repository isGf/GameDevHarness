from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from harness.core.types import ToolCall, ToolResult, ToolSchema
from harness.safety.policy import RiskLevel


@dataclass
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    risk_level: RiskLevel
    handler: Callable[[Any], Awaitable[str] | str]
    input_schema: dict[str, Any] | None = None
    approval_source: str | None = None


class ToolRegistry:
    """Registry that validates tool inputs with Pydantic and dispatches execution."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(
        self,
        name: str,
        description: str,
        args_model: type[BaseModel],
        risk_level: RiskLevel = "read",
        *,
        input_schema: dict[str, Any] | None = None,
        approval_source: str | None = None,
    ) -> Callable[[Callable[[Any], Awaitable[str] | str]], Callable[[Any], Awaitable[str] | str]]:
        def decorator(
            fn: Callable[[Any], Awaitable[str] | str],
        ) -> Callable[[Any], Awaitable[str] | str]:
            self._tools[name] = ToolSpec(
                name=name,
                description=description,
                args_model=args_model,
                risk_level=risk_level,
                handler=fn,
                input_schema=input_schema,
                approval_source=approval_source,
            )
            return fn

        return decorator

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def disable(self, *names: str) -> None:
        for name in names:
            self._tools.pop(name, None)

    def schemas(self) -> list[ToolSchema]:
        result: list[ToolSchema] = []
        for spec in self._tools.values():
            raw_schema = dict(spec.input_schema) if spec.input_schema is not None else spec.args_model.model_json_schema()
            # Keep schema clean for cross-provider compatibility
            raw_schema.pop("title", None)
            result.append(
                ToolSchema(
                    name=spec.name,
                    description=spec.description,
                    parameters=raw_schema,
                )
            )
        return result

    async def execute(self, tool_call: ToolCall) -> ToolResult:
        spec = self._tools.get(tool_call.name)
        if spec is None:
            return ToolResult(
                tool_call_id=tool_call.id,
                name=tool_call.name,
                content=f"Unknown tool: {tool_call.name}",
                is_error=True,
            )

        if "_parse_error" in tool_call.arguments:
            return ToolResult(
                tool_call_id=tool_call.id,
                name=tool_call.name,
                content=f"Invalid JSON arguments: {tool_call.arguments.get('_raw', '')}",
                is_error=True,
            )

        try:
            validated_args = spec.args_model.model_validate(tool_call.arguments)
        except ValidationError as exc:
            return ToolResult(
                tool_call_id=tool_call.id,
                name=tool_call.name,
                content=f"Argument validation error:\n{exc}",
                is_error=True,
            )

        try:
            output = spec.handler(validated_args)
            if inspect.isawaitable(output):
                output = await output
            return ToolResult(
                tool_call_id=tool_call.id,
                name=tool_call.name,
                content=str(output),
                is_error=False,
            )
        except Exception as exc:
            return ToolResult(
                tool_call_id=tool_call.id,
                name=tool_call.name,
                content=f"Tool execution error ({type(exc).__name__}): {exc}",
                is_error=True,
            )
