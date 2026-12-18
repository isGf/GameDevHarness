from __future__ import annotations

import base64
import inspect
import json
import os
import re
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from harness.core.types import Message, ModelResponse, ToolCall, ToolSchema, Usage

StreamCallback = Callable[[str], Awaitable[None] | None]
ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh"]

_NON_REASONING_RE = re.compile(
    r"(?:^|[-_/])("
    r"gpt-4o|gpt-4\.1|gpt-4-turbo|gpt-4(?:$|[-_](?:0|32k|vision))|gpt-3\.5|"
    r"deepseek-chat|deepseek-v3(?![-_]r)|"
    r"qwen-turbo|qwen-plus|qwen-max|qwen2(?:\.5)?(?![-_]qwq)|"
    r"claude-3-(?:haiku|sonnet|opus)|claude-3-5-|"
    r"gemini-1\.5|gemini-2\.0-flash(?!.*thinking)|"
    r"text-embedding|embedding|whisper|tts|dall-e"
    r")(?:$|[-_.])",
    re.IGNORECASE,
)
_OPENAI_O_SERIES_RE = re.compile(r"(?:^|[-_/])o[134](?:$|[-_.])", re.IGNORECASE)
_OPENAI_GPT56_RE = re.compile(r"(?:^|[-_/])(?:gpt-[56]|codex)", re.IGNORECASE)
_ANTHROPIC_THINKING_RE = re.compile(
    r"(?:^|[-_/])(?:claude-(?:3-7|3\.7|4|sonnet-4|opus-4|haiku-4-5|haiku-4\.5)|.*thinking)",
    re.IGNORECASE,
)
_GEMINI_THINKING_RE = re.compile(r"(?:^|[-_/])gemini-(?:2\.5|3)", re.IGNORECASE)
_COMPAT_STD_REASONING_RE = re.compile(
    r"(?:^|[-_/])(?:deepseek-r1|deepseek-reasoner|qwq|qwen3|claude-(?:3-7|3\.7|4|sonnet-4|opus-4)|gemini-(?:2\.5|3))",
    re.IGNORECASE,
)


def reasoning_effort_options(provider: str, model: str) -> list[str]:
    """Return supported reasoning_effort options for (provider, model), or [] when unsupported."""
    p = (provider or "").strip().lower()
    raw_model = (model or "").strip()
    if not raw_model:
        return []
    base = raw_model.rsplit("/", 1)[-1].lower()
    if _NON_REASONING_RE.search(base):
        return []
    if p == "anthropic":
        if _ANTHROPIC_THINKING_RE.search(base):
            return ["low", "medium", "high"]
        return []
    if p == "gemini":
        if _GEMINI_THINKING_RE.search(base):
            return ["none", "low", "medium", "high"]
        return []
    if p in OPENAI_COMPATIBLE_PROVIDERS:
        if _OPENAI_O_SERIES_RE.search(base):
            return ["low", "medium", "high"]
        if _OPENAI_GPT56_RE.search(base):
            return ["none", "low", "medium", "high", "xhigh"]
        if _COMPAT_STD_REASONING_RE.search(base):
            return ["low", "medium", "high"]
        # Custom/aliased models behind OpenAI-compatible gateways
        return ["none", "low", "medium", "high", "xhigh"]
    return []


async def _emit_delta(callback: StreamCallback | None, text: str) -> None:
    if callback is None or not text:
        return
    result = callback(text)
    if inspect.isawaitable(result):
        await result


def _safe_parse_json(raw: str) -> dict[str, Any]:
    if not raw or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except json.JSONDecodeError:
        return {"_raw": raw, "_parse_error": "Invalid JSON arguments from model"}


_REASONING_FALLBACK: dict[str, ReasoningEffort | None] = {
    "xhigh": "high",
    "minimal": "low",
    "none": None,
    "low": None,
    "medium": None,
    "high": None,
}
_REASONING_LABELS: dict[str | None, str] = {
    None: "模型默认",
    "none": "关闭",
    "minimal": "极低",
    "low": "低",
    "medium": "中",
    "high": "高",
    "xhigh": "极高",
}


def _is_reasoning_param_error(exc: Exception, effort: str | None) -> bool:
    if not effort:
        return False
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if status is not None and status not in {400, 422}:
        return False
    msg = str(exc).lower()
    if any(token in msg for token in ("reasoning_effort", "reasoning effort", "thinking_budget", "thinking_config", "thinkingconfig")):
        return True
    if "thinking" in msg and any(token in msg for token in ("unsupported", "not support", "invalid", "unknown", "unrecognized", "not allowed", "budget")):
        return True
    if effort.lower() in msg and any(token in msg for token in ("effort", "reasoning", "invalid", "unsupported", "not support", "allowed", "enum", "expected")):
        return True
    return False


class ModelProvider(ABC):
    """Abstract base class for unified LLM provider adapters."""

    context_window: int | None = None

    def __init__(self, model: str) -> None:
        self.model = model
        self._pending_notice: str | None = None
        self._first_chunk_at: float | None = None

    def _reset_turn_timing(self) -> None:
        self._first_chunk_at = None

    def _mark_first_chunk(self) -> None:
        if self._first_chunk_at is None:
            self._first_chunk_at = time.perf_counter()

    def consume_first_chunk_at(self) -> float | None:
        ts = self._first_chunk_at
        self._first_chunk_at = None
        return ts

    def consume_status_notice(self) -> str | None:
        notice = self._pending_notice
        self._pending_notice = None
        return notice

    @abstractmethod
    async def generate(
        self,
        messages: list[Message],
        tools: list[ToolSchema] | None = None,
        system_prompt: str = "",
        stream_callback: StreamCallback | None = None,
        thinking_callback: StreamCallback | None = None,
    ) -> ModelResponse:
        """Generate a response, optionally streaming text deltas via stream_callback."""


class OpenAIProvider(ModelProvider):
    """Adapter for OpenAI and OpenAI-compatible APIs (NewAPI, DeepSeek, Qwen, vLLM, Ollama)."""

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
        reasoning_effort: ReasoningEffort | None = None,
    ) -> None:
        super().__init__(model)
        self.reasoning_effort = reasoning_effort
        from openai import AsyncOpenAI

        self.client = AsyncOpenAI(
            api_key=api_key or os.getenv("OPENAI_API_KEY", ""),
            base_url=provider_base_url("openai", base_url),
        )

    @staticmethod
    def _to_openai_messages(messages: list[Message], system_prompt: str) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        if system_prompt:
            result.append({"role": "system", "content": system_prompt})

        for msg in messages:
            if msg.role == "tool" and msg.tool_result is not None:
                result.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.tool_result.tool_call_id,
                        "content": msg.tool_result.content,
                    }
                )
            elif msg.role == "assistant" and msg.tool_calls:
                entry: dict[str, Any] = {
                    "role": "assistant",
                    "content": msg.content or None,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                        for tc in msg.tool_calls
                    ],
                }
                result.append(entry)
            elif msg.role == "user" and any(part.is_image for part in msg.attachments):
                parts = [{"type": "text", "text": msg.content}] if msg.content else []
                for part in msg.attachments:
                    if part.is_image:
                        parts.append({"type": "image_url", "image_url": {
                            "url": f"data:{part.media_type};base64,{part.data}",
                        }})
                    else:
                        parts.append({"type": "text", "text": part.model_text()})
                result.append({"role": "user", "content": parts})
            elif msg.role == "user" and msg.attachments:
                content = "\n\n".join(filter(None, (msg.content, *(part.model_text() for part in msg.attachments))))
                result.append({"role": "user", "content": content})
            else:
                result.append({"role": msg.role, "content": msg.content})
        return result

    @staticmethod
    def _to_openai_tools(tools: list[ToolSchema] | None) -> list[dict[str, Any]] | None:
        if not tools:
            return None
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in tools
        ]

    async def generate(
        self,
        messages: list[Message],
        tools: list[ToolSchema] | None = None,
        system_prompt: str = "",
        stream_callback: StreamCallback | None = None,
        thinking_callback: StreamCallback | None = None,
    ) -> ModelResponse:
        from openai import APIStatusError

        self._reset_turn_timing()
        oai_messages = self._to_openai_messages(messages, system_prompt)
        oai_tools = self._to_openai_tools(tools)

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": oai_messages,
            "stream": True,
        }
        if oai_tools:
            kwargs["tools"] = oai_tools

        text_parts: list[str] = []
        tool_buffers: dict[int, dict[str, str]] = {}
        usage = Usage()
        stop_reason = ""
        include_stream_options = True
        original_effort = self.reasoning_effort

        while True:
            req_kwargs = dict(kwargs)
            if self.reasoning_effort:
                req_kwargs["extra_body"] = {"reasoning_effort": self.reasoning_effort}
            else:
                req_kwargs.pop("extra_body", None)
            if include_stream_options:
                req_kwargs["stream_options"] = {"include_usage": True}
            try:
                stream = await self.client.chat.completions.create(**req_kwargs)
                break
            except APIStatusError as exc:
                if include_stream_options and exc.status_code in {400, 422} and any(
                    field in str(exc).lower() for field in ("stream_options", "include_usage")
                ):
                    include_stream_options = False
                    continue
                if self.reasoning_effort and _is_reasoning_param_error(exc, self.reasoning_effort):
                    next_effort = _REASONING_FALLBACK.get(self.reasoning_effort)
                    self.reasoning_effort = next_effort
                    from_label = _REASONING_LABELS.get(original_effort, str(original_effort))
                    to_label = _REASONING_LABELS.get(next_effort, str(next_effort))
                    self._pending_notice = f"当前模型接口不支持思考强度「{from_label}」，已自动降级为「{to_label}」继续请求。"
                    continue
                raise
        async for chunk in stream:
            if getattr(chunk, "usage", None):
                stats = chunk.usage
                details = getattr(stats, "prompt_tokens_details", None)
                cached = getattr(details, "cached_tokens", None)
                input_tokens = stats.prompt_tokens or 0
                output_tokens = stats.completion_tokens or 0
                usage = Usage(
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=stats.total_tokens or input_tokens + output_tokens,
                    cached_input_tokens=cached if cached is not None else getattr(stats, "prompt_cache_hit_tokens", None),
                    reported_calls=1,
                )

            if not chunk.choices:
                continue

            choice = chunk.choices[0]
            if choice.finish_reason:
                stop_reason = choice.finish_reason

            delta = choice.delta
            if not delta:
                continue

            reasoning = getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
            if isinstance(reasoning, str) and reasoning:
                self._mark_first_chunk()
                await _emit_delta(thinking_callback, reasoning)

            if delta.content:
                self._mark_first_chunk()
                text_parts.append(delta.content)
                await _emit_delta(stream_callback, delta.content)

            if delta.tool_calls:
                self._mark_first_chunk()
                for tc_delta in delta.tool_calls:
                    idx = tc_delta.index
                    buf = tool_buffers.setdefault(
                        idx, {"id": "", "name": "", "arguments": ""}
                    )
                    if tc_delta.id:
                        buf["id"] = tc_delta.id
                    if tc_delta.function:
                        if tc_delta.function.name:
                            buf["name"] += tc_delta.function.name
                        if tc_delta.function.arguments:
                            buf["arguments"] += tc_delta.function.arguments

        tool_calls = [
            ToolCall(
                id=buf["id"] or f"call_{uuid.uuid4().hex[:12]}",
                name=buf["name"],
                arguments=_safe_parse_json(buf["arguments"]),
            )
            for _, buf in sorted(tool_buffers.items())
            if buf["name"]
        ]

        return ModelResponse(
            content="".join(text_parts),
            tool_calls=tool_calls,
            usage=usage,
            stop_reason=stop_reason,
        )


class AnthropicProvider(ModelProvider):
    """Adapter for Anthropic Messages API."""

    _THINKING_BUDGETS: dict[str, int] = {
        "minimal": 1024,
        "low": 2048,
        "medium": 6144,
        "high": 16384,
        "xhigh": 32000,
    }

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
        max_tokens: int = 8192,
        reasoning_effort: ReasoningEffort | None = None,
    ) -> None:
        super().__init__(model)
        from anthropic import AsyncAnthropic

        self.max_tokens = max_tokens
        self.reasoning_effort = reasoning_effort
        self.client = AsyncAnthropic(
            api_key=api_key or os.getenv("ANTHROPIC_API_KEY", ""),
            base_url=provider_base_url("anthropic", base_url),
        )

    @staticmethod
    def _to_anthropic_messages(messages: list[Message]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for msg in messages:
            if msg.role == "system":
                continue
            if msg.role == "tool" and msg.tool_result is not None:
                block = {
                    "type": "tool_result",
                    "tool_use_id": msg.tool_result.tool_call_id,
                    "content": msg.tool_result.content,
                    "is_error": msg.tool_result.is_error,
                }
                previous = result[-1]["content"] if result and result[-1]["role"] == "user" else None
                if isinstance(previous, list) and previous and previous[0]["type"] == "tool_result":
                    previous.append(block)
                else:
                    result.append({"role": "user", "content": [block]})
            elif msg.role == "assistant" and msg.tool_calls:
                blocks: list[dict[str, Any]] = []
                if msg.content:
                    blocks.append({"type": "text", "text": msg.content})
                for tc in msg.tool_calls:
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": tc.id,
                            "name": tc.name,
                            "input": tc.arguments,
                        }
                    )
                result.append({"role": "assistant", "content": blocks})
            elif msg.role == "user" and msg.attachments:
                blocks = [{"type": "text", "text": msg.content}] if msg.content else []
                for part in msg.attachments:
                    if part.is_image:
                        blocks.append({"type": "image", "source": {
                            "type": "base64", "media_type": part.media_type, "data": part.data,
                        }})
                    else:
                        blocks.append({"type": "text", "text": part.model_text()})
                result.append({"role": "user", "content": blocks})
            else:
                result.append({"role": msg.role, "content": msg.content})
        return result

    @staticmethod
    def _to_anthropic_tools(tools: list[ToolSchema] | None) -> list[dict[str, Any]] | None:
        if not tools:
            return None
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.parameters,
            }
            for t in tools
        ]

    async def generate(
        self,
        messages: list[Message],
        tools: list[ToolSchema] | None = None,
        system_prompt: str = "",
        stream_callback: StreamCallback | None = None,
        thinking_callback: StreamCallback | None = None,
    ) -> ModelResponse:
        self._reset_turn_timing()
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": self._to_anthropic_messages(messages),
        }
        if system_prompt:
            kwargs["system"] = system_prompt
        ant_tools = self._to_anthropic_tools(tools)
        if ant_tools:
            kwargs["tools"] = ant_tools

        text_parts: list[str] = []
        original_effort = self.reasoning_effort
        while True:
            req_kwargs = dict(kwargs)
            if self.reasoning_effort and self.reasoning_effort in self._THINKING_BUDGETS:
                budget = self._THINKING_BUDGETS[self.reasoning_effort]
                req_kwargs["thinking"] = {"type": "enabled", "budget_tokens": budget}
                req_kwargs["max_tokens"] = max(self.max_tokens, budget + 4096)
            else:
                req_kwargs.pop("thinking", None)
                req_kwargs["max_tokens"] = self.max_tokens
            try:
                async with self.client.messages.stream(**req_kwargs) as stream:
                    async for event in stream:
                        if getattr(event, "type", "") == "content_block_delta":
                            delta = getattr(event, "delta", None)
                            delta_type = getattr(delta, "type", "")
                            if delta_type == "text_delta" and getattr(delta, "text", ""):
                                self._mark_first_chunk()
                                text_parts.append(delta.text)
                                await _emit_delta(stream_callback, delta.text)
                            elif delta_type == "thinking_delta" and getattr(delta, "thinking", ""):
                                self._mark_first_chunk()
                                await _emit_delta(thinking_callback, delta.thinking)
                            elif delta_type == "input_json_delta":
                                self._mark_first_chunk()
                    final_msg = await stream.get_final_message()
                break
            except Exception as exc:
                if not text_parts and self.reasoning_effort and _is_reasoning_param_error(exc, self.reasoning_effort):
                    next_effort = _REASONING_FALLBACK.get(self.reasoning_effort)
                    self.reasoning_effort = next_effort
                    from_label = _REASONING_LABELS.get(original_effort, str(original_effort))
                    to_label = _REASONING_LABELS.get(next_effort, str(next_effort))
                    self._pending_notice = f"当前模型接口不支持思考强度「{from_label}」，已自动降级为「{to_label}」继续请求。"
                    continue
                raise

        tool_calls: list[ToolCall] = []
        for block in final_msg.content:
            if block.type == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=block.id,
                        name=block.name,
                        arguments=block.input if isinstance(block.input, dict) else {},
                    )
                )

        stats = final_msg.usage
        cached = getattr(stats, "cache_read_input_tokens", None)
        cache_written = getattr(stats, "cache_creation_input_tokens", None)
        input_tokens = stats.input_tokens + (cached or 0) + (cache_written or 0)
        usage = Usage(
            input_tokens=input_tokens,
            output_tokens=stats.output_tokens,
            total_tokens=input_tokens + stats.output_tokens,
            cached_input_tokens=cached if cached is not None or cache_written is None else 0,
            reported_calls=1,
        )
        return ModelResponse(
            content="".join(text_parts),
            tool_calls=tool_calls,
            usage=usage,
            stop_reason=final_msg.stop_reason or "",
        )


class GeminiProvider(ModelProvider):
    """Adapter for Google Gemini API via google-genai SDK."""

    _THINKING_BUDGETS: dict[str, int] = {
        "none": 0,
        "minimal": 512,
        "low": 1024,
        "medium": 4096,
        "high": 12288,
        "xhigh": 24576,
    }

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
        reasoning_effort: ReasoningEffort | None = None,
    ) -> None:
        super().__init__(model)
        from google import genai

        from google.genai import types

        self.reasoning_effort = reasoning_effort
        self.client = genai.Client(
            api_key=api_key or os.getenv("GEMINI_API_KEY", ""),
            http_options=types.HttpOptions(base_url=base_url) if base_url else None,
        )

    @staticmethod
    def _to_gemini_contents(messages: list[Message]) -> list[Any]:
        from google.genai import types

        contents: list[types.Content] = []
        for msg in messages:
            if msg.role == "system":
                continue
            if msg.role == "tool" and msg.tool_result is not None:
                part = types.Part.from_function_response(
                    name=msg.tool_result.name,
                    response={"result": msg.tool_result.content, "is_error": msg.tool_result.is_error},
                )
                if contents and contents[-1].role == "user":
                    contents[-1].parts.append(part)
                else:
                    contents.append(types.Content(role="user", parts=[part]))
            elif msg.role == "assistant":
                parts: list[types.Part] = []
                if msg.content:
                    parts.append(types.Part.from_text(text=msg.content))
                for tc in msg.tool_calls:
                    parts.append(types.Part.from_function_call(name=tc.name, args=tc.arguments))
                contents.append(types.Content(role="model", parts=parts))
            else:
                parts = [types.Part.from_text(text=msg.content)] if msg.content or not msg.attachments else []
                for attachment in msg.attachments:
                    if attachment.is_image:
                        parts.append(types.Part.from_bytes(
                            data=base64.b64decode(attachment.data), mime_type=attachment.media_type,
                        ))
                    else:
                        parts.append(types.Part.from_text(text=attachment.model_text()))
                contents.append(types.Content(role="user", parts=parts))
        return contents

    @staticmethod
    def _to_gemini_tools(tools: list[ToolSchema] | None) -> list[Any] | None:
        if not tools:
            return None
        from google.genai import types

        declarations = [
            types.FunctionDeclaration(
                name=t.name,
                description=t.description,
                **({"parameters_json_schema": t.parameters}
                   if t.name.startswith("mcp_") and "parameters_json_schema" in types.FunctionDeclaration.model_fields
                   else {"parameters": t.parameters}),
            )
            for t in tools
        ]
        return [types.Tool(function_declarations=declarations)]

    async def generate(
        self,
        messages: list[Message],
        tools: list[ToolSchema] | None = None,
        system_prompt: str = "",
        stream_callback: StreamCallback | None = None,
        thinking_callback: StreamCallback | None = None,
    ) -> ModelResponse:
        from google.genai import types

        self._reset_turn_timing()
        contents = self._to_gemini_contents(messages)

        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        usage = Usage()
        original_effort = self.reasoning_effort

        while True:
            req_config_kwargs: dict[str, Any] = {
                "system_instruction": system_prompt or None,
                "tools": self._to_gemini_tools(tools),
            }
            if self.reasoning_effort and self.reasoning_effort in self._THINKING_BUDGETS:
                budget = self._THINKING_BUDGETS[self.reasoning_effort]
                if hasattr(types, "ThinkingConfig"):
                    req_config_kwargs["thinking_config"] = types.ThinkingConfig(
                        thinking_budget=budget,
                        include_thoughts=budget > 0,
                    )
            req_config = types.GenerateContentConfig(**req_config_kwargs)
            try:
                stream = await self.client.aio.models.generate_content_stream(
                    model=self.model,
                    contents=contents,
                    config=req_config,
                )
                break
            except Exception as exc:
                if self.reasoning_effort and _is_reasoning_param_error(exc, self.reasoning_effort):
                    next_effort = _REASONING_FALLBACK.get(self.reasoning_effort)
                    self.reasoning_effort = next_effort
                    from_label = _REASONING_LABELS.get(original_effort, str(original_effort))
                    to_label = _REASONING_LABELS.get(next_effort, str(next_effort))
                    self._pending_notice = f"当前模型接口不支持思考强度「{from_label}」，已自动降级为「{to_label}」继续请求。"
                    continue
                raise
        async for chunk in stream:
            emitted_parts = False
            candidates = getattr(chunk, "candidates", None) or []
            if candidates:
                content_obj = getattr(candidates[0], "content", None)
                parts_list = getattr(content_obj, "parts", None) or []
                for part in parts_list:
                    part_text = getattr(part, "text", None)
                    if not part_text:
                        continue
                    emitted_parts = True
                    self._mark_first_chunk()
                    if getattr(part, "thought", False):
                        await _emit_delta(thinking_callback, part_text)
                    else:
                        text_parts.append(part_text)
                        await _emit_delta(stream_callback, part_text)
            if not emitted_parts and chunk.text:
                self._mark_first_chunk()
                text_parts.append(chunk.text)
                await _emit_delta(stream_callback, chunk.text)

            if chunk.function_calls:
                self._mark_first_chunk()
                for fc in chunk.function_calls:
                    tool_calls.append(
                        ToolCall(
                            id=f"call_{uuid.uuid4().hex[:12]}",
                            name=fc.name,
                            arguments=dict(fc.args) if fc.args else {},
                        )
                    )

            if chunk.usage_metadata:
                stats = chunk.usage_metadata
                input_tokens = (stats.prompt_token_count or 0) + (getattr(stats, "tool_use_prompt_token_count", None) or 0)
                output_tokens = (stats.candidates_token_count or 0) + (getattr(stats, "thoughts_token_count", None) or 0)
                usage = Usage(
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=stats.total_token_count or input_tokens + output_tokens,
                    cached_input_tokens=getattr(stats, "cached_content_token_count", None),
                    reported_calls=1,
                )

        return ModelResponse(
            content="".join(text_parts),
            tool_calls=tool_calls,
            usage=usage,
            stop_reason="tool_use" if tool_calls else "stop",
        )


OPENAI_COMPATIBLE_PROVIDERS = ("openai", "openai-compatible", "newapi", "deepseek", "qwen")
SUPPORTED_PROVIDERS = (*OPENAI_COMPATIBLE_PROVIDERS, "anthropic", "gemini")


def provider_base_url(provider: str, configured: str | None = None) -> str | None:
    if configured:
        return configured
    if provider in OPENAI_COMPATIBLE_PROVIDERS:
        return os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1"
    if provider == "anthropic":
        return os.getenv("ANTHROPIC_BASE_URL") or "https://api.anthropic.com"
    if provider == "gemini":
        vertex_mode = any(
            os.getenv(name, "").lower() == "true"
            for name in ("GOOGLE_GENAI_USE_ENTERPRISE", "GOOGLE_GENAI_USE_VERTEXAI")
        )
        if vertex_mode:
            return os.getenv("GOOGLE_VERTEX_BASE_URL") or None
        return os.getenv("GOOGLE_GEMINI_BASE_URL") or "https://generativelanguage.googleapis.com"
    return None


def create_provider(
    provider_name: str,
    model: str,
    api_key: str | None = None,
    base_url: str | None = None,
    reasoning_effort: ReasoningEffort | None = None,
) -> ModelProvider:
    """Factory to instantiate a ModelProvider by name."""
    name = provider_name.strip().lower()
    if name in OPENAI_COMPATIBLE_PROVIDERS:
        return OpenAIProvider(model=model, api_key=api_key, base_url=base_url, reasoning_effort=reasoning_effort)
    if name == "anthropic":
        return AnthropicProvider(model=model, api_key=api_key, base_url=base_url, reasoning_effort=reasoning_effort)
    if name == "gemini":
        return GeminiProvider(model=model, api_key=api_key, base_url=base_url, reasoning_effort=reasoning_effort)
    raise ValueError(f"Unsupported provider: {provider_name}")
