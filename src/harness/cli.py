from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel

from harness.core.context import ContextManager
from harness.core.loop import AgentLoop
from harness.core.provider import create_provider
from harness.core.types import (
    ErrorEvent,
    RunCompleteEvent,
    TextDeltaEvent,
    ToolCall,
    ToolCallEvent,
    ToolResultEvent,
)
from harness.observability.trace import TraceLogger
from harness.safety.policy import RiskLevel, SafetyPolicy
from harness.storage import data_directory
from harness.tools.fs import register_fs_tools
from harness.tools.registry import ToolRegistry
from harness.tools.shell import register_shell_tools

DEFAULT_SYSTEM_PROMPT = (
    "You are GameDevHarness, a precise, transparent AI coding and game development assistant. "
    "Use the provided tools to inspect files, edit code, and run commands when needed. "
    "Never fabricate file contents or command results. Keep responses concise and accurate."
)


def build_agent(
    workspace: Path,
    provider_name: str,
    model: str,
    auto_approve: bool = False,
) -> tuple[AgentLoop, TraceLogger]:
    harness_dir = data_directory(workspace)
    policy = SafetyPolicy(
        workspace_root=workspace,
        auto_approve_read=True,
        auto_approve_write=auto_approve,
        auto_approve_exec=auto_approve,
    )
    registry = ToolRegistry()
    register_fs_tools(registry, policy)
    register_shell_tools(registry, policy)

    context = ContextManager(
        system_prompt=DEFAULT_SYSTEM_PROMPT,
        spill_dir=harness_dir / "spill",
    )
    trace = TraceLogger(trace_dir=harness_dir / "traces")
    provider = create_provider(provider_name=provider_name, model=model)
    console = Console()

    def approve_prompt(tc: ToolCall, risk: RiskLevel) -> bool:
        args_str = json.dumps(tc.arguments, ensure_ascii=False, indent=2)
        console.print(
            Panel(
                f"[bold yellow]Tool:[/] {tc.name} ([red]{risk}[/])\n{args_str}",
                title="Approval Required",
                border_style="yellow",
            )
        )
        answer = console.input("[bold yellow]Allow execution? [y/N]: [/]").strip().lower()
        return answer in ("y", "yes")

    loop = AgentLoop(
        provider=provider,
        context=context,
        registry=registry,
        policy=policy,
        trace=trace,
        approval_callback=approve_prompt,
    )
    return loop, trace


async def interactive_chat(loop: AgentLoop, trace: TraceLogger) -> None:
    console = Console()
    console.print(
        Panel(
            f"[bold green]GameDevHarness[/] ready.\n"
            f"Model: [cyan]{loop.provider.model}[/] | Workspace: [cyan]{loop.policy.workspace_root}[/]\n"
            f"Trace: [dim]{trace.file_path}[/]\n"
            f"Commands: [bold]/clear[/], [bold]/trace[/], [bold]/exit[/]",
            border_style="green",
        )
    )

    while True:
        try:
            user_input = console.input("\n[bold blue]You>[/] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\nBye!")
            break

        if not user_input:
            continue
        if user_input in ("/exit", "/quit"):
            break
        if user_input == "/clear":
            loop.context.messages.clear()
            console.print("[dim]Conversation context cleared.[/]")
            continue
        if user_input == "/trace":
            console.print(f"[dim]Trace file: {trace.file_path}[/]")
            continue

        console.print("[bold green]Assistant>[/] ", end="")
        streaming_line = False
        async for event in loop.run(user_input):
            if isinstance(event, TextDeltaEvent):
                console.print(event.text, end="", markup=False, highlight=False)
                streaming_line = True
            elif isinstance(event, ToolCallEvent):
                if streaming_line:
                    console.print()
                    streaming_line = False
                console.print(
                    f"[cyan]→ Tool:[/] {event.tool_call.name}({json.dumps(event.tool_call.arguments, ensure_ascii=False)})",
                    markup=False,
                )
            elif isinstance(event, ToolResultEvent):
                status = "[red]ERR[/]" if event.tool_result.is_error else "[green]OK[/]"
                preview = event.tool_result.content.splitlines()[0][:120] if event.tool_result.content else ""
                console.print(f"  [{status}] {preview}", markup=True)
            elif isinstance(event, RunCompleteEvent):
                if streaming_line:
                    console.print()
                console.print(
                    f"[dim](turns={event.turns}, tokens={event.total_usage.total_tokens})[/]"
                )
            elif isinstance(event, ErrorEvent):
                if streaming_line:
                    console.print()
                console.print(f"[bold red]Error:[/] {event.error}")


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="GameDevHarness CLI")
    parser.add_argument(
        "--provider",
        default=os.getenv("HARNESS_PROVIDER", "openai"),
        help="Model provider: openai | anthropic | gemini",
    )
    parser.add_argument(
        "--model",
        default=os.getenv("HARNESS_MODEL", ""),
        help="Model name",
    )
    parser.add_argument(
        "--workspace",
        default=".",
        help="Workspace directory path",
    )
    parser.add_argument(
        "--auto-approve",
        action="store_true",
        help="Auto-approve write and shell execution tools",
    )
    args = parser.parse_args()
    if not str(args.model or "").strip():
        parser.error("Model name is required. Pass --model or set HARNESS_MODEL.")

    loop, trace = build_agent(
        workspace=Path(args.workspace).resolve(),
        provider_name=args.provider,
        model=args.model,
        auto_approve=args.auto_approve,
    )
    asyncio.run(interactive_chat(loop, trace))


if __name__ == "__main__":
    main()
