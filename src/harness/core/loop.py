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
    ContextCompactedEvent,
    ErrorEvent,
    Message,
    RunCompleteEvent,
    StatusEvent,
    SteeringMessageEvent,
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
MidRunCompactor = Callable[[list[Message]], Awaitable[tuple[list[Message], str] | None]]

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
_MAX_REPEAT_STATIC_READ = 3
_REPEAT_READ_NUDGE = (
    "\n\n[提示] 该只读查询与前文完全相同且返回结果未变化。"
    "请勿重复执行相同查询，直接基于已有信息进入创建/修改阶段或给出结论。"
)
_STATIC_READ_TOOLS = {
    "list_dir",
    "search_files",
    "read_file",
    "read_agent_skill",
    "read_gamedevharness_support",
    "read_harnesswk_support",
    "unity_project_info",
    "unity_console",
    "unity_hierarchy",
    "unity_inspector",
    "unity_selection",
    "unity_find_assets",
    "unity_audit_missing",
    "unity_find_references",
    "blender_scene_info",
    "blender_inspect_object",
    "blender_audit_mesh",
}
_STATE_CHANGING_READ_TOOLS = {
    "unity_refresh",
    "unity_select_object",
    "blender_select_object",
}


def _normalize_arg_value(value: object) -> object:
    if isinstance(value, bool):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {str(k): _normalize_arg_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_arg_value(item) for item in value]
    return value


def _canonical_args(arguments: dict | None) -> str:
    return json.dumps(_normalize_arg_value(arguments or {}), sort_keys=True, ensure_ascii=False)


def _strip_repeat_nudge(content: str) -> str:
    if content.endswith(_REPEAT_READ_NUDGE):
        return content[: -len(_REPEAT_READ_NUDGE)]
    return content


def _is_active_unity_poll(tool_name: str, content: str) -> bool:
    if tool_name != "unity_console":
        return False
    return '"compiling": true' in content or '"updating": true' in content


def _is_readonly_tool(registry: ToolRegistry, tool_name: str) -> bool:
    if tool_name in _STATE_CHANGING_READ_TOOLS or tool_name.startswith("unity_preview_"):
        return False
    spec = registry.get(tool_name)
    risk = spec.risk_level if spec else "read"
    return risk == "read"


def _seed_static_read_history(
    messages: list, registry: ToolRegistry,
) -> tuple[dict[tuple[str, str], int], dict[tuple[str, str], tuple[bool, str]]]:
    """Seed repeat-read state from the trailing read-only segment when resuming from checkpoint."""
    counts: dict[tuple[str, str], int] = {}
    last_outputs: dict[tuple[str, str], tuple[bool, str]] = {}
    results_by_id: dict[str, tuple[bool, str]] = {}
    trailing_calls: list[ToolCall] = []

    for msg in reversed(messages):
        role = getattr(msg, "role", None)
        if role == "tool" and getattr(msg, "tool_result", None) is not None:
            tr = msg.tool_result
            results_by_id[tr.tool_call_id] = (bool(tr.is_error), _strip_repeat_nudge(tr.content or ""))
        elif role == "assistant":
            calls = list(getattr(msg, "tool_calls", None) or [])
            if not calls:
                continue
            if any(not _is_readonly_tool(registry, c.name) for c in calls):
                break
            trailing_calls.extend(reversed(calls))
        elif role == "user":
            break

    for call in reversed(trailing_calls):
        if call.name not in _STATIC_READ_TOOLS:
            continue
        output = results_by_id.get(call.id)
        if output is None or _is_active_unity_poll(call.name, output[1]):
            continue
        key = (call.name, _canonical_args(call.arguments))
        if last_outputs.get(key) == output:
            counts[key] = min(counts.get(key, 1) + 1, _MAX_REPEAT_STATIC_READ - 1)
        else:
            last_outputs[key] = output
            counts[key] = 1
    return counts, last_outputs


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
        mid_run_compactor: MidRunCompactor | None = None,
        auto_compact_threshold: float = 0.95,
        auto_compact_max_tokens: int | None = None,
        steering_provider: Callable[[], tuple[str, list[Attachment]] | None] | None = None,
    ) -> None:
        self.provider = provider
        self.context = context
        self.registry = registry
        self.policy = policy
        self.trace = trace
        self.approval_callback = approval_callback
        self.max_turns = max_turns
        self.task_token_limit = task_token_limit
        self.mid_run_compactor = mid_run_compactor
        self.auto_compact_threshold = auto_compact_threshold
        self.auto_compact_max_tokens = auto_compact_max_tokens
        self.steering_provider = steering_provider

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
        last_reported_input_tokens = 0
        turns_since_compact = 3
        if self.max_turns is None and user_input is None:
            static_read_counts, last_static_outputs = _seed_static_read_history(
                self.context.messages, self.registry,
            )
        else:
            static_read_counts = {}
            last_static_outputs = {}
        turns = count(1) if self.max_turns is None else range(1, self.max_turns + 1)
        for turn in turns:
            if self.task_token_limit is not None and spent_task_tokens >= self.task_token_limit:
                err_msg = f"任务用量已达上限（约 {spent_task_tokens:,} / {self.task_token_limit:,} Token）。"
                if self.trace:
                    self.trace.log("error", turn=turn, error=err_msg)
                yield ErrorEvent(error=err_msg, task_limit_reached=True)
                return
            if self.steering_provider is not None:
                steered = self.steering_provider()
                if steered is not None:
                    steer_text, steer_attachments = steered
                    self.context.add_user(steer_text, steer_attachments)
                    static_read_counts.clear()
                    last_static_outputs.clear()
                    previous_exchange = None
                    repeated_exchanges = 0
                    consecutive_readonly_turns = 0
                    if checkpoint:
                        checkpoint(None)
                    if self.trace:
                        self.trace.log("steering_injected", turn=turn, text=steer_text[:200])
                    yield SteeringMessageEvent(text=steer_text, attachments=steer_attachments)
            if (
                self.mid_run_compactor is not None
                and self.context.input_budget is not None
                and self.context.input_budget > 0
                and turns_since_compact >= 3
                and len(self.context.messages) >= 8
            ):
                est_tokens = estimate_input_tokens(
                    self.context.messages, tool_schemas, self.context.system_prompt,
                )
                before_tokens = max(est_tokens, last_reported_input_tokens)
                trigger_tokens = int(self.context.input_budget * self.auto_compact_threshold)
                if self.auto_compact_max_tokens is not None and self.auto_compact_max_tokens > 0:
                    trigger_tokens = min(trigger_tokens, self.auto_compact_max_tokens)
                if before_tokens >= trigger_tokens:
                    yield StatusEvent(message=f"上下文已达 {before_tokens:,} tok，正在任务中途自动压缩早期记录…")
                    before_count = len(self.context.messages)
                    try:
                        compacted = await self.mid_run_compactor(list(self.context.messages))
                    except Exception as exc:
                        compacted = None
                        turns_since_compact = 0
                        if self.trace:
                            self.trace.log("mid_run_compact_error", turn=turn, error=str(exc))
                        yield StatusEvent(message=f"中途自动压缩失败（{exc}），已改用本地裁剪继续本轮…")
                    if compacted is not None:
                        new_messages, summary = compacted
                        after_tokens = estimate_input_tokens(
                            new_messages, tool_schemas, self.context.system_prompt,
                        )
                        if len(new_messages) < before_count and after_tokens < before_tokens:
                            self.context.messages = list(new_messages)
                            last_reported_input_tokens = after_tokens
                            turns_since_compact = 0
                            static_read_counts.clear()
                            last_static_outputs.clear()
                            previous_exchange = None
                            repeated_exchanges = 0
                            if checkpoint:
                                checkpoint(None)
                            if self.trace:
                                self.trace.log(
                                    "context_compacted",
                                    turn=turn,
                                    mid_run=True,
                                    before_tokens=before_tokens,
                                    after_tokens=after_tokens,
                                    before_messages=before_count,
                                    after_messages=len(new_messages),
                                )
                            yield ContextCompactedEvent(
                                auto=True,
                                mid_run=True,
                                before_tokens=before_tokens,
                                after_tokens=after_tokens,
                                before_messages=before_count,
                                after_messages=len(new_messages),
                                summary=summary,
                            )
                        else:
                            turns_since_compact = 0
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
            if response.usage.input_tokens:
                last_reported_input_tokens = int(response.usage.input_tokens)
            turns_since_compact += 1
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
            raw_exchange: list[tuple[str, str, bool, str]] = []
            repeat_hit: str | None = None
            track_repeats = self.max_turns is None
            call_by_id = {call.id: call for call in response.tool_calls}
            async for event in self._run_tools(
                response.tool_calls,
                checkpoint=checkpoint,
                turn=turn,
                static_read_counts=static_read_counts if track_repeats else None,
                last_static_outputs=last_static_outputs if track_repeats else None,
            ):
                if isinstance(event, ToolResultEvent):
                    tr = event.tool_result
                    call_obj = call_by_id.get(tr.tool_call_id)
                    cargs = _canonical_args(call_obj.arguments) if call_obj else "{}"
                    raw_content = _strip_repeat_nudge(tr.content)
                    raw_exchange.append((tr.name, cargs, tr.is_error, raw_content))
                    if track_repeats and tr.name in _STATIC_READ_TOOLS:
                        key = (tr.name, cargs)
                        if static_read_counts.get(key, 0) >= _MAX_REPEAT_STATIC_READ:
                            repeat_hit = tr.name
                yield event
            self.context.flush_tool_attachments()
            if track_repeats:
                is_compile_poll = bool(raw_exchange) and all(
                    _is_active_unity_poll(name, content) for name, _, _, content in raw_exchange
                )
                if is_compile_poll:
                    repeated_exchanges = 0
                    previous_exchange = None
                else:
                    signature = sorted(raw_exchange)
                    repeated_exchanges = repeated_exchanges + 1 if signature == previous_exchange else 1
                    previous_exchange = signature
                    if repeated_exchanges >= 3:
                        err_msg = "连续三轮执行了相同的工具操作并得到相同结果。任务已暂停。"
                        if self.trace:
                            self.trace.log("error", turn=turn, error=err_msg)
                        yield ErrorEvent(error=err_msg)
                        return

                turn_is_readonly = all(_is_readonly_tool(self.registry, call.name) for call in response.tool_calls)
                if turn_is_readonly:
                    consecutive_readonly_turns += 1
                else:
                    consecutive_readonly_turns = 0
                    static_read_counts.clear()
                    last_static_outputs.clear()
                    repeat_hit = None

                if repeat_hit is not None:
                    err_msg = f"检测到反复重复执行相同的只读查询（{repeat_hit} 已连续重复 {_MAX_REPEAT_STATIC_READ} 次且结果未变化），已自动暂停以防死循环。可补充指令或点击「从断点继续」。"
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
        static_read_counts: dict[tuple[str, str], int] | None = None,
        last_static_outputs: dict[tuple[str, str], tuple[bool, str]] | None = None,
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
            if (
                static_read_counts is not None
                and last_static_outputs is not None
                and call.name in _STATIC_READ_TOOLS
                and not _is_active_unity_poll(call.name, result.content)
            ):
                key = (call.name, _canonical_args(call.arguments))
                val_sig = (bool(result.is_error), result.content)
                if last_static_outputs.get(key) == val_sig:
                    static_read_counts[key] = static_read_counts.get(key, 1) + 1
                else:
                    last_static_outputs[key] = val_sig
                    static_read_counts[key] = 1
                if (
                    static_read_counts[key] == _MAX_REPEAT_STATIC_READ - 1
                    and _REPEAT_READ_NUDGE not in result.content
                ):
                    result = result.model_copy(update={"content": result.content + _REPEAT_READ_NUDGE})
            self.context.add_tool_result(result)
            if self.trace:
                self.trace.log(
                    "tool_result", turn=turn, tool_call_id=result.tool_call_id, name=result.name,
                    is_error=result.is_error, latency_ms=latency_ms, output_preview=result.content[:500],
                )
            yield ToolResultEvent(tool_result=result)
