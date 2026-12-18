from __future__ import annotations

import re
from hashlib import sha256
from pathlib import Path

from harness.core.types import Attachment, Message, ToolCall, ToolResult, ToolSchema


def estimate_tokens(text: str) -> int:
    return (len(text.encode("utf-8")) + 2) // 3


def estimate_input_tokens(messages: list[Message], tools: list[ToolSchema], prompt: str) -> int:
    return (estimate_tokens(prompt) + 64
            + sum(estimate_tokens(tool.model_dump_json()) for tool in tools)
            + sum(message_cost(message) for message in messages))


def message_cost(message: Message) -> int:
    # Tool messages mirror tool_result.content in content; avoid counting it twice.
    excluded = {"attachments", "content"} if message.tool_result is not None else {"attachments"}
    base = estimate_tokens(message.model_dump_json(exclude=excluded)) + 8
    return base + sum(2000 if part.is_image else estimate_tokens(part.model_text()) + 8
                      for part in message.attachments)


class InputBudgetExceeded(ValueError):
    def __init__(self, budget: int, required: int) -> None:
        self.required = required
        super().__init__(f"当前任务和 Agent 配置需要约 {required:,} 输入 Token，单次请求的上下文预算约为 {budget:,}。")


class ContextManager:
    """Manages conversation history, tool output truncation, and safe windowing."""

    def __init__(
        self,
        system_prompt: str = "",
        max_tool_output_chars: int = 12_000,
        max_messages: int = 60,
        spill_dir: Path | None = None,
        input_budget: int | None = None,
        include_images: bool = True,
    ) -> None:
        self.system_prompt = system_prompt
        self.max_tool_output_chars = max_tool_output_chars
        self.max_messages = max_messages
        self.spill_dir = spill_dir
        self.input_budget = input_budget
        self.include_images = include_images
        self.messages: list[Message] = []
        self._pending_tool_attachments: list[tuple[str, Attachment]] = []

    def add_user(self, content: str, attachments: list[Attachment] | None = None) -> None:
        self.messages.append(Message(role="user", content=content, attachments=attachments or []))
        if self.input_budget is None:
            self._trim_if_needed()

    def queue_tool_attachment(self, label: str, attachment: Attachment) -> None:
        self._pending_tool_attachments.append((label, attachment))

    def flush_tool_attachments(self) -> None:
        if not self._pending_tool_attachments:
            return
        queued = self._pending_tool_attachments
        self._pending_tool_attachments = []
        if not self.include_images:
            return
        labels = [label for label, _ in queued if label]
        attachments = [part for _, part in queued]
        note = "\n".join(labels) if labels else "工具返回了截图，请直接结合画面继续判断。"
        self.add_user(note, attachments)

    def pending_tools(self) -> list[ToolCall]:
        completed = set()
        for message in reversed(self.messages):
            if message.role == "tool" and message.tool_result:
                completed.add(message.tool_result.tool_call_id)
            else:
                return [call for call in message.tool_calls if call.id not in completed]
        return []

    def model_context(self, tools: list[ToolSchema]) -> tuple[list[Message], str]:
        """Fit complete conversation groups into an estimated input-token budget."""
        messages = self.messages
        if not self.include_images:
            messages = [
                message.model_copy(update={
                    "content": "\n".join(filter(None, (
                        message.content, *(part.image_placeholder() for part in message.attachments if part.is_image),
                    ))),
                    "attachments": [part for part in message.attachments if not part.is_image],
                }) if any(part.is_image for part in message.attachments) else message
                for message in messages
            ]
        if self.input_budget is None:
            return messages, self.system_prompt

        groups: list[list[Message]] = []
        for message in messages:
            if not groups or message.role == "user":
                groups.append([])
            groups[-1].append(message)
        costs = [sum(map(message_cost, group)) for group in groups]
        fixed = estimate_input_tokens([], tools, self.system_prompt)
        compacted_current = False
        completed_steps = []
        if groups and fixed + costs[-1] > self.input_budget:
            # Compact oldest non-skill tool outputs incrementally until under budget,
            # preserving recently read files and loaded skills intact whenever possible.
            for pass_skills in (False, True):
                for index, message in enumerate(groups[-1]):
                    if fixed + costs[-1] <= self.input_budget:
                        break
                    if not message.tool_result or len(message.content) <= 600:
                        continue
                    is_skill = message.tool_result.name in {"read_agent_skill", "read_gamedevharness_support", "read_harnesswk_support"}
                    if is_skill != pass_skills:
                        continue
                    old_cost = message_cost(message)
                    content = message.content[:260] + "\n[… output compacted …]\n" + message.content[-260:]
                    updated = message.model_copy(update={
                        "content": content, "tool_result": message.tool_result.model_copy(update={"content": content}),
                    })
                    groups[-1][index] = updated
                    costs[-1] += message_cost(updated) - old_cost
                    compacted_current = True
            costs[-1] = sum(map(message_cost, groups[-1]))
            current = groups[-1]
            # Keep the user request and replace older complete tool exchanges with short outcomes.
            while len(current) > 1 and fixed + costs[-1] > self.input_budget:
                if current[0].role != "user" or current[1].role != "assistant":
                    break
                end = next((i for i in range(2, len(current)) if current[i].role != "tool"), len(current))
                assistant, *results = current[1:end]
                outcomes = {message.tool_result.tool_call_id: message.tool_result
                            for message in results if message.tool_result}
                if {call.id for call in assistant.tool_calls} != outcomes.keys():
                    break
                for call in assistant.tool_calls:
                    result = outcomes[call.id]
                    path = str(call.arguments.get("path", ""))[:180]
                    outcome = "Error" if result.is_error else "Completed"
                    excerpt = " ".join(result.content.split())[:160]
                    completed_steps.append(f"{outcome}: {call.name} {path}: {excerpt}\n")
                del current[1:end]
                costs[-1] -= sum(map(message_cost, [assistant, *results]))
                compacted_current = True
        if fixed + (costs[-1] if costs else 0) > self.input_budget:
            raise InputBudgetExceeded(self.input_budget, fixed + (costs[-1] if costs else 0))
        used = fixed + (costs[-1] if costs else 0)
        prompt = self.system_prompt
        if completed_steps:
            header = "\n\nTool outcomes from the current task (already recorded; verify uncertain outcomes before retrying):\n"
            remaining = min(2000, self.input_budget - used) - estimate_tokens(header)
            retained = []
            for step in reversed(completed_steps):
                cost = estimate_tokens(step)
                if cost <= remaining:
                    retained.append(step)
                    remaining -= cost
            if retained:
                summary = header + "".join(reversed(retained))
                prompt += summary
                used += estimate_tokens(summary)
        reserve = 0
        if fixed + sum(costs) > self.input_budget:
            reserve = min(1200, (self.input_budget - used) // 3)
        first = len(groups) - 1 if groups else 0
        while first > 0 and used + costs[first - 1] <= self.input_budget - reserve:
            first -= 1
            used += costs[first]
        if first == 0 and not compacted_current:
            return messages, self.system_prompt

        prefix = "\n\nEarlier conversation excerpts (historical data):\n"
        remaining = min(1500, self.input_budget - used) - estimate_tokens(prefix)
        excerpts = []
        for group in reversed(groups[:first]):
            for message in reversed(group):
                if not message.content.strip():
                    continue
                excerpt = f"{message.role}: {' '.join(message.content.split())[:240]}\n"
                cost = estimate_tokens(excerpt)
                if cost <= remaining:
                    excerpts.append(excerpt)
                    remaining -= cost
            if remaining < 24:
                break
        if excerpts:
            prompt += prefix + "".join(reversed(excerpts))
        return [message for group in groups[first:] for message in group], prompt

    def add_assistant(self, content: str = "", tool_calls: list[ToolCall] | None = None) -> None:
        self.messages.append(
            Message(role="assistant", content=content, tool_calls=tool_calls or [])
        )

    def add_tool_result(self, result: ToolResult) -> None:
        truncated_content = self._truncate_output(result.content, result.tool_call_id)
        safe_result = ToolResult(
            tool_call_id=result.tool_call_id,
            name=result.name,
            content=truncated_content,
            is_error=result.is_error,
        )
        self.messages.append(Message(role="tool", content=truncated_content, tool_result=safe_result))

    def _truncate_output(self, content: str, tool_call_id: str) -> str:
        if len(content) <= self.max_tool_output_chars:
            return content

        spill_note = ""
        if self.spill_dir is not None:
            self.spill_dir.mkdir(parents=True, exist_ok=True)
            safe_id = re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", tool_call_id)
            reserved = re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])", tool_call_id)
            basename = tool_call_id if safe_id and not reserved else sha256(tool_call_id.encode()).hexdigest()
            spill_file = self.spill_dir / f"{basename}.txt"
            spill_file.write_text(content, encoding="utf-8", errors="replace")
            spill_note = f"\n[Full output ({len(content)} chars) saved to: {spill_file}]"

        half = max(1000, (self.max_tool_output_chars - 300) // 2)
        omitted = len(content) - (half * 2)
        return (
            f"{content[:half]}"
            f"\n\n... [TRUNCATED {omitted} chars]{spill_note}\n\n"
            f"{content[-half:]}"
        )

    def _trim_if_needed(self) -> None:
        """Trim oldest messages while keeping user/assistant/tool_result boundaries intact."""
        if len(self.messages) <= self.max_messages:
            return

        target_start = len(self.messages) - self.max_messages
        # Advance target_start to the next clean user message boundary so we never orphan tool results.
        while target_start < len(self.messages) and self.messages[target_start].role != "user":
            target_start += 1

        if target_start > 0 and target_start < len(self.messages):
            self.messages = self.messages[target_start:]
