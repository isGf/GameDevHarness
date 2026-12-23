from __future__ import annotations

from typing import Any, Literal, Union
from pydantic import BaseModel, Field

Role = Literal["system", "user", "assistant", "tool"]


class ToolCall(BaseModel):
    """Represents a model-requested tool invocation."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    """Represents the output of executing a tool."""

    tool_call_id: str
    name: str
    content: str
    is_error: bool = False


class Attachment(BaseModel):
    id: str = ""
    name: str
    media_type: Literal["text/plain", "image/png", "image/jpeg", "image/webp"]
    data: str

    @property
    def is_image(self) -> bool:
        return self.media_type.startswith("image/")

    def model_text(self) -> str:
        return f"Attached text file {self.name!r} (reference data):\n{self.data}"

    def image_placeholder(self) -> str:
        return f"[Historical image {self.name!r} unavailable to the current model.]"


class Message(BaseModel):
    """Unified internal conversation message across all model providers."""

    role: Role
    content: str = ""
    attachments: list[Attachment] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_result: ToolResult | None = None


class ToolSchema(BaseModel):
    """JSON Schema definition of a tool exposed to the model."""

    name: str
    description: str
    parameters: dict[str, Any]


class Usage(BaseModel):
    """Token usage statistics for a model call or full run."""

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cached_input_tokens: int | None = None
    cache_reported_input_tokens: int = 0
    reported_calls: int = 0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.total_tokens += other.total_tokens
        self.reported_calls += other.reported_calls or int(
            bool(other.total_tokens or other.input_tokens or other.output_tokens)
        )
        if other.cached_input_tokens is not None:
            self.cached_input_tokens = (self.cached_input_tokens or 0) + other.cached_input_tokens
            self.cache_reported_input_tokens += other.cache_reported_input_tokens or other.input_tokens


class ModelResponse(BaseModel):
    """Normalized response from any ModelProvider."""

    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    stop_reason: str = ""


class TextDeltaEvent(BaseModel):
    type: Literal["text_delta"] = "text_delta"
    text: str


class ThinkingDeltaEvent(BaseModel):
    type: Literal["thinking_delta"] = "thinking_delta"
    text: str


class StatusEvent(BaseModel):
    type: Literal["status"] = "status"
    message: str


class ContextCompactedEvent(BaseModel):
    type: Literal["context_compacted"] = "context_compacted"
    auto: bool = True
    mid_run: bool = False
    before_tokens: int
    after_tokens: int
    before_messages: int
    after_messages: int
    summary: str


class SteeringMessageEvent(BaseModel):
    type: Literal["steering_message"] = "steering_message"
    text: str
    attachments: list[Attachment] = Field(default_factory=list)


class ToolCallEvent(BaseModel):
    type: Literal["tool_call"] = "tool_call"
    tool_call: ToolCall


class ToolResultEvent(BaseModel):
    type: Literal["tool_result"] = "tool_result"
    tool_result: ToolResult


class TurnCompleteEvent(BaseModel):
    type: Literal["turn_complete"] = "turn_complete"
    turn: int
    usage: Usage
    task_tokens: int = 0
    latency_ms: int | None = None
    ttft_ms: int | None = None
    output_tps: float | None = None


class RunCompleteEvent(BaseModel):
    type: Literal["run_complete"] = "run_complete"
    final_text: str
    total_usage: Usage
    turns: int


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    error: str
    required_input_budget: int | None = None
    task_limit_reached: bool = False


AgentEvent = Union[
    TextDeltaEvent,
    ThinkingDeltaEvent,
    StatusEvent,
    ContextCompactedEvent,
    SteeringMessageEvent,
    ToolCallEvent,
    ToolResultEvent,
    TurnCompleteEvent,
    RunCompleteEvent,
    ErrorEvent,
]
