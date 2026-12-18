from __future__ import annotations

import asyncio
import inspect
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress
from itertools import count

from harness.core.context import ContextManager, InputBudgetExceeded, estimate_input_tokens, estimate_tokens
from harness.core.provider import ModelProvider
from harness.core.types import (
    AgentEvent,
    Attachment,
    ErrorEvent,
    RunCompleteEvent,
    StatusEvent,
    TextDeltaEvent,
    ThinkingDeltaEvent,
    ToolCall,
    ToolCallEvent,
    ToolResult,
    ToolResultEvent,
    TurnCompleteEvent,
    Usage,
)
from harness.observability.trace import TraceLogger
from harness.safety.policy import RiskLevel, SafetyPolicy
from harness.tools.registry import ToolRegistry

ApprovalCallback = Callable[[ToolCall, RiskLevel], Awaitable[bool] | bool]
CheckpointCallback = Callable[[str | None], None]

_TRANSIENT_RETRY_DELAYS = (1.5, 3.5, 6.0)
_TRANSIENT_STATUS_CODES = {408, 429, 500, 502, 503, 504}
_TRANSIENT_ERROR_HINTS = (
    "temporarily unavailable",
    "service unavailable",
    "overloaded",
    "rate limit",
    "too many requests",
    "bad gateway",
    "gateway timeout",
    "connection reset",
    "server disconnected",
    "remoteprotocolerror",
    "timed out",
    "http/2",
    "stream failed",
    "stream was interrupted",
    "stream interrupted",
    "incomplete chunked read",
    "peer closed connection",
    "eof occurred",
)
_MAX_CONSECUTIVE_READONLY_TURNS = 30
_MAX_REPEAT_STATIC_READ = 4
_STATIC_READ_TOOLS = {
    "list_dir",
    "search_files",
    "read_file",
    "read_agent_skill",
    "read_gamedevharness_support",
    "read_harnesswk_support",
}


def _is_transient_provider_error(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and status in _TRANSIENT_STATUS_CODES:
        return True
    name = type(exc).__name__.lower()
    if any(token in name for token in ("timeout", "connection", "ratelimit", "internalserver")):
        return True
    msg = str(exc).lower()
    return any(hint in msg for hint in _TRANSIENT_ERROR_HINTS)


class AgentLoop:
    """Core event-driven agent loop coordinating model calls, tools, safety, and tracing."""

    def __init__(
        self,
        provider: ModelProvider,
        context: ContextManager,
        registry: ToolRegistry,
        policy: SafetyPolicy,
        trace: TraceLogger | None = None,
        approval_callback: ApprovalCallback | None = None,
        max_turns: int | None = 20,
        task_token_limit: int | None = None,
    ) -> None:
        self.provider = provider
        self.context = context
        self.registry = registry
        self.policy = policy
        self.trace = trace
        self.approval_callback = approval_callback
        self.max_turns = max_turns
        self.task_token_limit = task_token_limit

    async def _resolve_approval(self, tool_call: ToolCall) -> tuple[bool, str, str, str | None]:
        spec = self.registry.get(tool_call.name)
        if spec is None:
            return True, "auto", "read", None
        if spec.approval_source is None and not self.policy.requires_approval(spec.risk_level, tool_call.arguments):
            return True, "auto", spec.risk_level, spec.approval_source
        if self.approval_callback is None:
            return False, "denied", spec.risk_level, spec.approval_source
        decision = self.approval_callback(tool_call, spec.risk_level)
        if inspect.isawaitable(decision):
            approved = bool(await decision)
        else:
            approved = bool(decision)
        return approved, ("approved" if approved else "denied"), spec.risk_level, spec.approval_source

    async def run(
        self, user_input: str | None, *, checkpoint: CheckpointCallback | None = None,
        interrupted_tool: str | None = None,
        spent_task_tokens: int = 0,
        attachments: list[Attachment] | None = None,
        skills: list[str] | None = None,
    ) -> AsyncIterator[AgentEvent]:
        if self.trace:
            self.trace.log(
                "run_start",
                user_input=user_input,
                model=self.provider.model,
                skills=list(skills or []),
                resumed=user_input is None,
            )
        if user_input is not None:
            self.context.add_user(user_input, attachments)
            if checkpoint:
                checkpoint(None)
        elif self.task_token_limit is None or spent_task_tokens < self.task_token_limit:
            async for event in self._run_tools(
                self.context.pending_tools(), checkpoint=checkpoint, interrupted_tool=interrupted_tool, turn=0,
            ):
                yield event
        total_usage = Usage()
        tool_schemas = self.registry.schemas()

        previous_exchange = None
        repeated_exchanges = 0
        consecutive_readonly_turns = 0
        static_read_counts: dict[tuple[str, str], int] = {}
        turns = count(1) if self.max_turns is None else range(1, self.max_turns + 1)
        for turn in turns:
            if self.task_token_limit is not None and spent_task_tokens >= self.task_token_limit:
                err_msg = f"任务用量已达上限（约 {spent_task_tokens:,} / {self.task_token_limit:,} Token）。"
                if self.trace:
                    self.trace.log("error", turn=turn, error=err_msg)
                yield ErrorEvent(error=err_msg, task_limit_reached=True)
                return
            try:
                messages, system_prompt = self.context.model_context(tool_schemas)
            except InputBudgetExceeded as exc:
                if self.trace:
                    self.trace.log("error", turn=turn, error=str(exc))
                yield ErrorEvent(error=str(exc), required_input_budget=exc.required)
                return
            supports_thinking = "thinking_callback" in inspect.signature(self.provider.generate).parameters
            response = None
            latency_ms = 0
            max_attempts = 1 + len(_TRANSIENT_RETRY_DELAYS)

            for attempt in range(1, max_attempts + 1):
                queue: asyncio.Queue[tuple[str, str] | None] = asyncio.Queue()
                emitted_visible_text = False

                async def on_delta(chunk: str) -> None:
                    await queue.put(("text", chunk))

                async def on_thinking(chunk: str) -> None:
                    await queue.put(("thinking", chunk))

                async def call_model() -> object:
                    try:
                        call_kwargs: dict[str, object] = {
                            "messages": messages,
                            "tools": tool_schemas,
                            "system_prompt": system_prompt,
                            "stream_callback": on_delta,
                        }
                        if supports_thinking:
                            call_kwargs["thinking_callback"] = on_thinking
                        return await self.provider.generate(**call_kwargs)
                    finally:
                        await queue.put(None)

                t0 = time.perf_counter()
                if self.trace and attempt == 1:
                    self.trace.log(
                        "llm_request",
                        turn=turn,
                        message_count=len(messages),
                    )

                task = asyncio.create_task(call_model())
                first_token_at: float | None = None
                try:
                    while True:
                        item = await queue.get()
                        if item is None:
                            break
                        kind, chunk = item
                        if first_token_at is None and chunk:
                            first_token_at = time.perf_counter()
                        if kind == "thinking":
                            yield ThinkingDeltaEvent(text=chunk)
                        else:
                            if chunk.strip():
                                emitted_visible_text = True
                            yield TextDeltaEvent(text=chunk)

                    candidate = await task
                except Exception as exc:
                    if not emitted_visible_text and attempt < max_attempts and _is_transient_provider_error(exc):
                        delay = _TRANSIENT_RETRY_DELAYS[attempt - 1]
                        notice = f"上游服务暂时不可用，{delay:.1f} s 后自动重试（{attempt}/{len(_TRANSIENT_RETRY_DELAYS)}）…"
                        if self.trace:
                            self.trace.log("retry", turn=turn, attempt=attempt, delay_s=delay, error=str(exc))
                        yield StatusEvent(message=notice)
                        await asyncio.sleep(delay)
                        continue
                    err_msg = f"Model error ({type(exc).__name__}): {exc}"
                    if self.trace:
                        self.trace.log("error", turn=turn, error=err_msg)
                    yield ErrorEvent(error=err_msg)
                    return
                finally:
                    if not task.done():
                        task.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await task

                t_end = time.perf_counter()
                provider_first = self.provider.consume_first_chunk_at()
                if first_token_at is None and provider_first is not None:
                    first_token_at = max(t0, min(provider_first, t_end))
                notice = self.provider.consume_status_notice()
                if notice:
                    if self.trace:
                        self.trace.log("reasoning_fallback", turn=turn, message=notice)
                    yield StatusEvent(message=notice)
                latency_ms = int((t_end - t0) * 1000)
                ttft_ms = int((first_token_at - t0) * 1000) if first_token_at is not None else None
                decode_ms = int((t_end - first_token_at) * 1000) if first_token_at is not None else None
                out_toks = int(candidate.usage.output_tokens or 0)
                output_tps: float | None = None
                if out_toks > 0:
                    # Guard against burst-flushed single-packet completions (< 500ms after hidden server-side thinking)
                    # producing artificially inflated 500+ tok/s spikes.
                    if decode_ms is not None and decode_ms >= 500:
                        output_tps = round(out_toks / (decode_ms / 1000.0), 1)
                    elif latency_ms >= 100:
                        output_tps = round(out_toks / (latency_ms / 1000.0), 1)

                if not candidate.tool_calls and not candidate.content.strip():
                    if not candidate.stop_reason and candidate.usage.total_tokens == 0 and attempt < max_attempts:
                        delay = _TRANSIENT_RETRY_DELAYS[attempt - 1]
                        notice = f"模型流式连接中途中断，{delay:.1f} s 后自动重试（{attempt}/{len(_TRANSIENT_RETRY_DELAYS)}）…"
                        if self.trace:
                            self.trace.log("retry", turn=turn, attempt=attempt, delay_s=delay, error="dropped_blank_stream")
                        yield StatusEvent(message=notice)
                        await asyncio.sleep(delay)
                        continue
                    if self.trace:
                        self.trace.log(
                            "llm_response",
                            turn=turn,
                            latency_ms=latency_ms,
                            usage=candidate.usage.model_dump(),
                            stop_reason=candidate.stop_reason,
                            tool_calls=[],
                            content_preview=candidate.content[:500],
                        )
                    if not candidate.stop_reason and candidate.usage.total_tokens == 0:
                        err_msg = f"模型流式连接中途中断，未收到完整回复（耗时 {latency_ms / 1000:.1f} s）。可点击「从断点继续」重试。"
                    else:
                        err_msg = "模型返回了空白内容（未包含正文或工具调用）。可点击「从断点继续」重试。"
                    if self.trace:
                        self.trace.log("error", turn=turn, error=err_msg)
                    yield ErrorEvent(error=err_msg)
                    return

                response = candidate
                break

            assert response is not None

            total_usage.add(response.usage)
            self.context.add_assistant(content=response.content, tool_calls=response.tool_calls)

            if self.trace:
                self.trace.log(
                    "llm_response",
                    turn=turn,
                    latency_ms=latency_ms,
                    ttft_ms=ttft_ms,
                    decode_ms=decode_ms,
                    output_tps=output_tps,
                    usage=response.usage.model_dump(),
                    stop_reason=response.stop_reason,
                    tool_calls=[tc.model_dump() for tc in response.tool_calls],
                    content_preview=response.content[:500],
                )

            task_tokens = 0
            if self.max_turns is None or self.task_token_limit is not None:
                task_tokens = response.usage.total_tokens or (
                    (response.usage.input_tokens or estimate_input_tokens(messages, tool_schemas, system_prompt))
                    + (response.usage.output_tokens or estimate_tokens(self.context.messages[-1].model_dump_json()))
                )
                spent_task_tokens += task_tokens
            yield TurnCompleteEvent(
                turn=turn,
                usage=response.usage,
                task_tokens=task_tokens,
                latency_ms=latency_ms,
                ttft_ms=ttft_ms,
                output_tps=output_tps,
            )

            if not response.tool_calls:
                if self.trace:
                    self.trace.log(
                        "run_complete",
                        turns=turn,
                        total_usage=total_usage.model_dump(),
                    )
                yield RunCompleteEvent(
                    final_text=response.content,
                    total_usage=total_usage,
                    turns=turn,
                )
                return

            if checkpoint:
                checkpoint(None)
            if self.task_token_limit is not None and spent_task_tokens >= self.task_token_limit:
                err_msg = f"任务用量已达上限（约 {spent_task_tokens:,} / {self.task_token_limit:,} Token）。"
                if self.trace:
                    self.trace.log("error", turn=turn, error=err_msg)
                yield ErrorEvent(error=err_msg, task_limit_reached=True)
                return
            exchange = []
            async for event in self._run_tools(response.tool_calls, checkpoint=checkpoint, turn=turn):
                if isinstance(event, ToolResultEvent):
                    exchange.append((event.tool_result.is_error, event.tool_result.content))
                yield event
            self.context.flush_tool_attachments()
            if self.max_turns is None:
                signature = (
                    [json.dumps(call.model_dump(exclude={"id"}), sort_keys=True) for call in response.tool_calls],
                    exchange,
                )
                repeated_exchanges = repeated_exchanges + 1 if signature == previous_exchange else 1
                previous_exchange = signature
                if repeated_exchanges >= 3:
                    err_msg = "连续三轮执行了相同的工具操作并得到相同结果。任务已暂停。"
                    if self.trace:
                        self.trace.log("error", turn=turn, error=err_msg)
                    yield ErrorEvent(error=err_msg)
                    return

                turn_is_readonly = True
                repeat_hit: str | None = None
                for call in response.tool_calls:
                    spec = self.registry.get(call.name)
                    risk = spec.risk_level if spec else "read"
                    if risk != "read" or call.name.startswith("unity_preview_"):
                        turn_is_readonly = False
                    if call.name in _STATIC_READ_TOOLS:
                        key = (call.name, json.dumps(call.arguments, sort_keys=True, ensure_ascii=False))
                        static_read_counts[key] = static_read_counts.get(key, 0) + 1
                        if static_read_counts[key] >= _MAX_REPEAT_STATIC_READ:
                            repeat_hit = call.name
                if turn_is_readonly:
                    consecutive_readonly_turns += 1
                else:
                    consecutive_readonly_turns = 0
                    static_read_counts.clear()

                if repeat_hit is not None:
                    err_msg = f"检测到反复重复执行相同的只读查询（{repeat_hit} 已重复 {_MAX_REPEAT_STATIC_READ} 次），已自动暂停以防死循环。可补充指令或点击「从断点继续」。"
                    if self.trace:
                        self.trace.log("error", turn=turn, error=err_msg)
                    yield ErrorEvent(error=err_msg)
                    return
                if consecutive_readonly_turns >= _MAX_CONSECUTIVE_READONLY_TURNS:
                    err_msg = f"已连续 {_MAX_CONSECUTIVE_READONLY_TURNS} 轮仅执行只读查询而未进入改动或结论阶段，已自动暂停以防空转。可补充更明确的指令或点击「从断点继续」。"
                    if self.trace:
                        self.trace.log("error", turn=turn, error=err_msg)
                    yield ErrorEvent(error=err_msg)
                    return

        err = f"Reached max_turns ({self.max_turns}) without final response."
        if self.trace:
            self.trace.log("error", error=err)
        yield ErrorEvent(error=err)

    async def _run_tools(
        self, calls: list[ToolCall], *, checkpoint: CheckpointCallback | None,
        interrupted_tool: str | None = None,
        turn: int = 0,
    ) -> AsyncIterator[AgentEvent]:
        for call in calls:
            yield ToolCallEvent(tool_call=call)
            if self.trace:
                self.trace.log("tool_call", turn=turn, tool_call=call.model_dump())

            t0 = time.perf_counter()
            if call.id == interrupted_tool:
                if self.trace:
                    self.trace.log(
                        "tool_approval", turn=turn, tool_call_id=call.id, name=call.name,
                        decision="interrupted", risk_level="unknown", source=None,
                    )
                result = ToolResult(
                    tool_call_id=call.id, name=call.name, is_error=True,
                    content="Interrupted during execution. Outcome unknown. Verify external state before acting. "
                            "Do not repeat this operation without explicit user confirmation.",
                )
            else:
                approved, decision, risk_level, source = await self._resolve_approval(call)
                if self.trace:
                    self.trace.log(
                        "tool_approval", turn=turn, tool_call_id=call.id, name=call.name,
                        decision=decision, risk_level=risk_level, source=source,
                    )
                if not approved:
                    result = ToolResult(
                        tool_call_id=call.id, name=call.name,
                        content="Tool execution denied by user.", is_error=True,
                    )
                else:
                    if checkpoint:
                        checkpoint(call.id)
                    result = await self.registry.execute(call)

            latency_ms = int((time.perf_counter() - t0) * 1000)
            self.context.add_tool_result(result)
            if self.trace:
                self.trace.log(
                    "tool_result", turn=turn, tool_call_id=result.tool_call_id, name=result.name,
                    is_error=result.is_error, latency_ms=latency_ms, output_preview=result.content[:500],
                )
            yield ToolResultEvent(tool_result=result)
