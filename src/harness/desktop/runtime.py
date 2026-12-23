from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import io
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import unquote, urlsplit, urlunsplit
from uuid import uuid4

from fastapi import Request
from markdown_it import MarkdownIt
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

from harness.cli import DEFAULT_SYSTEM_PROMPT
from harness.core.context import ContextManager, estimate_tokens, message_cost
from harness.core.loop import AgentLoop, ApprovalCallback
from harness.core.provider import ReasoningEffort, create_provider, provider_base_url
from harness.core.types import Attachment, Message
from harness.desktop.agents import (
    AGENT_MEMORY_FILE,
    AGENT_MEMORY_SKILL,
    MAX_ATTACHED_SKILLS,
    SKILL_ALREADY_LOADED_PREFIX,
    SKILL_TEXT_LIMIT,
    Agent,
    AgentLibrary,
    normalize_skill_file,
)
from harness.desktop.model_catalog import api_key_for
from harness.desktop.model_checks import check_model
from harness.desktop.sessions import DEFAULT_CONTEXT_BUDGET, ModelConnection, ModelProfile, Session, SessionStore
from harness.desktop.blender_mcp import (
    BLENDER_MCP_ID,
    audit_blender_mesh,
    blender_connection,
    check_blender_connection,
    probe_blender_status,
)
from harness.desktop.unity_mcp import (
    UNITY_MCP_ID,
    audit_unity_missing,
    check_unity_connection,
    find_unity_references,
    probe_unity_status,
    refresh_unity_assets,
    unity_connection,
)
from harness.desktop.unity_project import unity_project_context, unity_workspace_hint
from harness.mcp.config import McpServerConfig, save_mcp_config
from harness.observability.trace import TraceLogger
from harness.safety.policy import SafetyPolicy
from harness.tools.fs import FileVersion, register_fs_tools
from harness.tools.registry import ToolRegistry
from harness.tools.shell import register_shell_tools


STATIC_DIR = Path(__file__).parent / "static"
BUILTIN_SUPPORT_SKILL = Path(__file__).resolve().parent / "builtin_skills" / "gamedevharness-support"
BUILTIN_UNITY_SKILL = BUILTIN_SUPPORT_SKILL.with_name("unity-development")
BUILTIN_BLENDER_SKILL = BUILTIN_SUPPORT_SKILL.with_name("blender-modeling")
BUILTIN_SKILLS: tuple[Path, ...] = (BUILTIN_SUPPORT_SKILL, BUILTIN_UNITY_SKILL, BUILTIN_BLENDER_SKILL)


def highlight_code(code: str, language: str, _attributes: str) -> str:
    if not language or len(code) > 24_000:
        return ""
    try:
        lexer = get_lexer_by_name(language, stripnl=False, ensurenl=False)
    except ClassNotFound:
        return ""
    return highlight(code, lexer, HtmlFormatter(nowrap=True))


MARKDOWN = MarkdownIt("commonmark", {"html": False, "highlight": highlight_code}).enable("table").disable("image")
REASONING_EFFORT = TypeAdapter(ReasoningEffort | None)
ATTACHMENT_COUNT = 4
ATTACHMENT_BYTES = 4 * 1024 * 1024
TEXT_ATTACHMENT_BYTES = 64 * 1024
IMAGE_FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}


def parse_attachments(raw: Any) -> list[Attachment]:
    if not isinstance(raw, list) or len(raw) > ATTACHMENT_COUNT:
        raise ValueError("每条消息最多添加 4 个附件。")
    attachments = []
    remaining = ATTACHMENT_BYTES
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("附件格式无效。")
        part = Attachment.model_validate(item)
        name = part.name.strip()
        if not name or len(name) > 255 or any(ord(char) < 32 or char in "/\\" for char in name):
            raise ValueError("附件名称无效。")
        if part.is_image:
            try:
                from PIL import Image
            except ModuleNotFoundError as exc:
                if exc.name != "PIL":
                    raise
                raise ValueError(
                    "图片附件需要 Pillow。请在运行 GameDevHarness 的 Python 环境中执行 python -m pip install Pillow。"
                ) from exc
            if len(part.data) > 4 * ((remaining + 2) // 3):
                raise ValueError("每条消息的附件合计最多 4 MiB。")
            try:
                payload = base64.b64decode(part.data, validate=True)
                if len(payload) > remaining:
                    raise ValueError("每条消息的附件合计最多 4 MiB。")
                with Image.open(io.BytesIO(payload), formats=[IMAGE_FORMATS[part.media_type]]) as image:
                    if image.width * image.height > 16_000_000:
                        raise ValueError("每张图片最多 1600 万像素。")
                    if getattr(image, "is_animated", False):
                        raise ValueError("请添加单帧 PNG、JPEG 或 WebP 图片。")
                    image.verify()
                with Image.open(io.BytesIO(payload), formats=[IMAGE_FORMATS[part.media_type]]) as image:
                    image.load()
            except (binascii.Error, OSError, SyntaxError, Image.DecompressionBombError) as exc:
                raise ValueError(f"「{name}」的图片数据无效。") from exc
            size = len(payload)
        else:
            try:
                size = len(part.data.encode("utf-8"))
            except UnicodeError as exc:
                raise ValueError(f"「{name}」需要使用 UTF-8 编码。") from exc
            if not part.data.strip() or "\0" in part.data or size > TEXT_ATTACHMENT_BYTES:
                raise ValueError(f"「{name}」需要是非空 UTF-8 文本，且最多 64 KiB。")
        remaining -= size
        if remaining < 0:
            raise ValueError("每条消息的附件合计最多 4 MiB。")
        attachments.append(part.model_copy(update={"id": uuid4().hex, "name": name}))
    return attachments


class ProductSupportRequest(BaseModel):
    pass


@dataclass
class DesktopRun:
    session: Session
    store: SessionStore
    agent: Agent | None
    auto_approve: bool
    transcript: list[dict[str, Any]] = field(default_factory=list)
    approval: dict[str, Any] | None = None
    decision: asyncio.Future[bool] | None = None
    approve_file_writes: bool = False
    full_auto: bool = False
    task: asyncio.Task[None] | None = None
    steering_queue: list[tuple[str, list[Attachment]]] = field(default_factory=list)
    in_tool: bool = False
    last_input_tokens: int = 0


def display_transcript(transcript: list[dict[str, Any]], messages: list[Message]) -> list[dict[str, Any]]:
    attachments = {part.id: part for message in messages for part in message.attachments}
    events = []
    for event in transcript:
        if event["type"] == "text_delta":
            event = {**event, "html": MARKDOWN.render(event["text"])}
        elif event.get("attachments"):
            event = {**event, "attachments": [
                attachments[item["id"]].model_dump() if item["id"] in attachments else item
                for item in event["attachments"]
            ]}
        elif "file_change" in event:
            event = {key: value for key, value in event.items() if key != "file_change"}
        events.append(event)
    return events


def profile_is_current(session: Session, profile: ModelProfile | None) -> bool:
    return (
        profile is not None and session.model in profile.models
        and profile.settings(session.model) == session.model_dump(
            include={"provider", "model", "base_url", "api_key_env", "encrypted_key", "reasoning_effort", "context_budget"},
        )
    )


def profile_supports_images(session: Session, profile: ModelProfile | None) -> bool:
    return profile is not None and session.model in profile.vision_models and profile_is_current(session, profile)


def open_directory(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(path)
    else:
        command = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([command, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_file(path: Path) -> None:
    resolved = path.resolve()
    if sys.platform == "win32":
        os.startfile(resolved)
    else:
        command = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([command, str(resolved)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


_BLOCKED_OPEN_SUFFIXES = frozenset({
    ".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".psd1",
    ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
    ".msi", ".msp", ".scr", ".hta", ".cpl", ".msc", ".reg", ".pif", ".lnk", ".jar",
})
_WIN_DRIVE_PREFIX_RE = re.compile(r"^/([A-Za-z]:[/\\])")
_LINE_SUFFIX_RE = re.compile(r":\d+(?::\d+)?$")


def resolve_chat_link_target(
    raw_href: str,
    workspace: Path | None,
    *,
    private_roots: tuple[Path, ...] = (),
) -> Path:
    if not isinstance(raw_href, str) or not raw_href.strip():
        raise ValueError("链接路径为空。")
    if workspace is None or not workspace.is_dir():
        raise ValueError("当前会话未设置工作目录，无法定位本地文件。")

    cleaned = raw_href.strip()
    if cleaned.lower().startswith("file:"):
        parsed = urlsplit(cleaned)
        path_part = unquote(parsed.path or "")
        if parsed.netloc and parsed.netloc.lower() != "localhost":
            path_part = f"//{parsed.netloc}{path_part}"
        cleaned = _WIN_DRIVE_PREFIX_RE.sub(r"\1", path_part)
    else:
        cleaned = cleaned.split("#", 1)[0].split("?", 1)[0]
        cleaned = unquote(cleaned)
        cleaned = _WIN_DRIVE_PREFIX_RE.sub(r"\1", cleaned)
    # Strip trailing :line or :line:col without breaking Windows drive letters like D:\foo
    if len(cleaned) > 2:
        drive_prefix = cleaned[:2] if cleaned[1] == ":" else ""
        rest = cleaned[2:] if drive_prefix else cleaned
        cleaned = drive_prefix + _LINE_SUFFIX_RE.sub("", rest)

    cleaned = cleaned.strip()
    if not cleaned:
        raise ValueError("链接路径无效。")

    policy = SafetyPolicy(workspace.resolve(), excluded_roots=private_roots)
    try:
        resolved = policy.resolve_path(cleaned)
    except PermissionError as exc:
        raise ValueError("出于安全限制，仅允许打开当前工作目录内的文件。") from exc
    if not resolved.exists():
        raise ValueError(f"找不到文件或目录：{cleaned}")
    return resolved


def is_blocked_open_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in _BLOCKED_OPEN_SUFFIXES


def reveal_file(path: Path) -> None:
    resolved = path.resolve()
    if sys.platform == "win32":
        target = os.path.normpath(str(resolved))
        explorer = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe")
        try:
            subprocess.Popen(f'"{explorer}" /select,"{target}"', stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            os.startfile(resolved.parent)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(resolved)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        open_directory(resolved.parent)


def load_attached_skills(agent: Agent | None, names: Any) -> dict[str, str]:
    if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
        raise ValueError("请选择当前 Agent 已安装的技能。")
    if not names:
        return {}
    if len(names) > MAX_ATTACHED_SKILLS:
        raise ValueError(f"每条消息最多添加 {MAX_ATTACHED_SKILLS} 个技能。")
    installed = agent.skills() if agent else {}
    if agent is None or any(name not in installed for name in names):
        raise ValueError("只能添加当前 Agent 已安装的技能。")
    remaining = SKILL_TEXT_LIMIT
    attached = {}
    for name in dict.fromkeys(names):
        content = agent.read_skill(installed[name], limit=remaining + 1)
        if len(content) > remaining:
            raise ValueError("所选技能说明太长，请减少添加的技能。")
        attached[name] = content
        remaining -= len(content)
    return attached


def display_api_base_url(session: Session) -> str:
    """Describe the session endpoint without exposing URL credentials or query values."""
    try:
        url = urlsplit(provider_base_url(session.provider, session.base_url) or "")
        if url.scheme in {"http", "https"} and url.hostname:
            return urlunsplit((url.scheme, url.netloc.rsplit("@", 1)[-1], url.path, "", ""))
    except ValueError:
        pass
    return ""


def resolve_input_budget(session: Session, provider: Any | None = None) -> int:
    if session.context_budget is not None:
        return session.context_budget
    window = getattr(provider, "context_window", None) if provider is not None else None
    if window:
        return window - min(8192, window // 4)
    return DEFAULT_CONTEXT_BUDGET


AUTO_COMPACT_THRESHOLD = 0.95
AUTO_COMPACT_MAX_TOKENS = 200_000


def auto_compact_trigger_tokens(
    budget: int,
    *,
    threshold: float = AUTO_COMPACT_THRESHOLD,
    max_tokens: int | None = AUTO_COMPACT_MAX_TOKENS,
) -> int:
    trigger = int(budget * threshold)
    if max_tokens is not None and max_tokens > 0:
        return min(trigger, max_tokens)
    return trigger


def estimate_session_context(
    session: Session,
    agent: Agent | None,
    *,
    running: bool = False,
    reported_input_tokens: int = 0,
) -> dict[str, Any]:
    budget = resolve_input_budget(session)
    prompt_tokens = estimate_tokens(DEFAULT_SYSTEM_PROMPT) + 64
    if agent is not None:
        prompt_tokens += estimate_tokens(agent.read_text("instructions.md"))
        prompt_tokens += estimate_tokens(agent.read_text(AGENT_MEMORY_FILE))
    msg_tokens = sum(message_cost(message) for message in session.messages)
    estimated = prompt_tokens + msg_tokens if session.messages else 0
    used = max(estimated, int(reported_input_tokens or 0)) if session.messages else 0
    return {
        "used_tokens": used,
        "message_tokens": msg_tokens,
        "budget": budget,
        "compact_trigger": auto_compact_trigger_tokens(budget),
        "custom_budget": session.context_budget,
        "message_count": len(session.messages),
        "can_compact": len(session.messages) >= 4 and not running,
    }


def should_auto_compact(
    session: Session,
    agent: Agent | None,
    *,
    incoming_text: str = "",
    incoming_attachments: list[Attachment] | None = None,
    threshold: float = AUTO_COMPACT_THRESHOLD,
    max_tokens: int | None = AUTO_COMPACT_MAX_TOKENS,
) -> tuple[bool, dict[str, Any]]:
    """Return whether prior history should be auto-compacted before running the next turn."""
    status = estimate_session_context(session, agent, running=False)
    clean_messages = trim_dangling_tool_calls(session.messages)
    if len(clean_messages) < 4 or status["budget"] <= 0:
        return False, status
    incoming_cost = (
        message_cost(Message(role="user", content=incoming_text, attachments=list(incoming_attachments or ())))
        if (incoming_text or incoming_attachments)
        else 0
    )
    trigger_at = auto_compact_trigger_tokens(status["budget"], threshold=threshold, max_tokens=max_tokens)
    return (status["used_tokens"] + incoming_cost) >= trigger_at, status


_COMPACT_SYSTEM_PROMPT = (
    "你是资深软件工程助手，负责将较长的历史开发对话压缩成一份紧凑、高信息密度的中文交接摘要，"
    "供后续对话继续无缝推进。\n"
    "要求：\n"
    "1. 只保留真实发生过的事实，不要编造未确认的结论。\n"
    "2. 必须保留精确的文件路径、类名、方法名、关键配置/参数、报错信息与已确认的用户约束。\n"
    "3. 按以下 4 个小节精炼输出（总长度控制在 800～1500 字以内）：\n"
    "   - **任务目标与项目背景**\n"
    "   - **已完成改动与已确认结论**\n"
    "   - **当前遗留问题 / 下一步计划**\n"
    "   - **用户偏好与约束**"
)


def _format_messages_for_compaction(messages: list[Message], *, max_chars: int = 36_000) -> str:
    lines: list[str] = []
    for msg in messages:
        if msg.role == "user":
            text = msg.content.strip()
            if msg.attachments:
                names = ", ".join(part.name for part in msg.attachments)
                text = f"{text}\n[附件: {names}]".strip()
            if text:
                lines.append(f"【用户】\n{text[:2000]}")
        elif msg.role == "assistant":
            parts: list[str] = []
            if msg.content.strip():
                parts.append(msg.content.strip()[:2000])
            if msg.tool_calls:
                calls = ", ".join(
                    f"{tc.name}({json.dumps(tc.arguments, ensure_ascii=False)[:180]})"
                    for tc in msg.tool_calls
                )
                parts.append(f"[调用工具: {calls}]")
            if parts:
                lines.append("【助手】\n" + "\n".join(parts))
        elif msg.role == "tool" and msg.tool_result is not None:
            status = "失败" if msg.tool_result.is_error else "成功"
            body = " ".join(msg.tool_result.content.split())[:420]
            lines.append(f"【工具结果 {msg.tool_result.name} ({status})】{body}")
    text = "\n\n".join(lines)
    if len(text) > max_chars:
        half = max_chars // 2 - 40
        text = text[:half] + "\n\n[… 中间历史已省略 …]\n\n" + text[-half:]
    return text


def _strip_image_attachments(messages: list[Message]) -> list[Message]:
    """Replace heavy base64 image attachments in compacted tail messages with lightweight text placeholders."""
    cleaned: list[Message] = []
    for msg in messages:
        if not any(part.is_image for part in msg.attachments):
            cleaned.append(msg)
            continue
        omitted = [f"[历史图片已省略：{part.name}]" for part in msg.attachments if part.is_image]
        kept = [part for part in msg.attachments if not part.is_image]
        merged_content = "\n".join(filter(None, (msg.content.strip(), *omitted)))
        cleaned.append(msg.model_copy(update={"content": merged_content, "attachments": kept}))
    return cleaned


async def compact_session_messages(
    messages: list[Message],
    *,
    provider: Any,
    on_progress: Callable[[int, str], Awaitable[None] | None] | None = None,
) -> tuple[list[Message], str]:
    """Summarize older conversation history into a concise handoff prefix while preserving the latest exchange."""
    if len(messages) < 4:
        raise ValueError("当前对话内容较少，暂不需要压缩。")

    groups: list[list[Message]] = []
    for message in messages:
        if not groups or message.role == "user":
            groups.append([])
        groups[-1].append(message)

    last_group = groups[-1]
    last_clean_tail = (
        len(last_group) >= 2
        and last_group[0].role == "user"
        and last_group[-1].role == "assistant"
        and not last_group[-1].tool_calls
    )
    if len(groups) >= 2 and len(last_group) <= 10:
        to_compact = [m for grp in groups[:-1] for m in grp]
        tail = list(last_group)
    elif last_clean_tail:
        to_compact = [m for grp in groups[:-1] for m in grp] + last_group[1:-1]
        tail = [last_group[0], last_group[-1]]
    else:
        to_compact = list(messages)
        tail = []

    if not to_compact:
        raise ValueError("当前对话暂无可压缩的早期历史。")

    digest = _format_messages_for_compaction(to_compact)
    gen_kwargs: dict[str, Any] = {
        "messages": [Message(role="user", content="请压缩整理以下历史开发对话：\n\n" + digest)],
        "tools": None,
        "system_prompt": _COMPACT_SYSTEM_PROMPT,
    }
    if on_progress is not None:
        import time as _time

        received_chars = 0
        last_stage = ""
        last_sent_at = 0.0

        async def _notify(stage: str, *, force: bool = False) -> None:
            nonlocal last_stage, last_sent_at
            now = _time.monotonic()
            if not force and stage == last_stage and (now - last_sent_at) < 0.45:
                return
            last_stage = stage
            last_sent_at = now
            res = on_progress(received_chars, stage)
            if asyncio.iscoroutine(res):
                await res

        async def _on_text(delta: str) -> None:
            nonlocal received_chars
            received_chars += len(delta)
            await _notify("writing")

        async def _on_thinking(_delta: str) -> None:
            await _notify("thinking")

        import inspect as _inspect

        params = _inspect.signature(provider.generate).parameters
        if "stream_callback" in params:
            gen_kwargs["stream_callback"] = _on_text
        if "thinking_callback" in params:
            gen_kwargs["thinking_callback"] = _on_thinking

    response = await provider.generate(**gen_kwargs)
    summary = (response.content or "").strip()
    if not summary:
        raise ValueError("模型未返回有效的压缩摘要，请稍后重试。")

    compacted_prefix = [
        Message(
            role="user",
            content="[历史对话压缩摘要 — 以下为此前对话的精炼交接记录，请在此基础上继续]\n\n" + summary,
        ),
        Message(
            role="assistant",
            content="已了解此前对话背景、关键代码与当前进展，我将基于这份摘要继续协助你。",
        ),
    ]
    return compacted_prefix + _strip_image_attachments(tail), summary


_MID_RUN_COMPACT_SYSTEM_PROMPT = (
    "你正在为一个正在执行中的多轮开发任务做中途上下文压缩（任务尚未结束，模型将立刻基于你的摘要继续往下执行）。\n"
    "要求：\n"
    "1. 只保留仍在影响后续执行的关键事实，严禁编造或猜测未出现的事实。\n"
    "2. 务必准确保留：\n"
    "   - 当前用户需求的全部条目，逐条标明【已完成】与【仍待完成】。\n"
    "   - 已创建/修改的文件路径、关键类/函数/脚本/场景/Prefab 路径与已确认结论（避免重复改同一处或重复查询）。\n"
    "   - 仍未解决的报错、编译问题或界面视觉问题定位结论。\n"
    "   - 用户的硬性约束（如不要改旧代码、静态 UI 优先 Edit Mode 修改等）。\n"
    "3. 控制在 900 字以内，使用简洁中文分点，包含：\n"
    "   - **当前任务进度（已完成 / 待完成）**\n"
    "   - **已修改的文件与场景状态**\n"
    "   - **已确认的定位结论与下一步动作**"
)


async def compact_mid_run_messages(
    messages: list[Message],
    *,
    provider: Any,
    keep_recent_exchanges: int = 2,
) -> tuple[list[Message], str] | None:
    """Compact an in-progress multi-turn task while preserving the active user prompt and recent tool exchanges."""
    clean = trim_dangling_tool_calls(messages)
    if len(clean) < 8:
        return None

    active_user_idx = max((idx for idx, m in enumerate(clean) if m.role == "user"), default=-1)
    if active_user_idx < 0:
        return None

    active_user = clean[active_user_idx]
    active_steps = clean[active_user_idx + 1 :]

    # Partition active_steps into complete (assistant + matching tool results) exchanges.
    exchanges: list[list[Message]] = []
    for msg in active_steps:
        if msg.role == "assistant" or not exchanges:
            exchanges.append([msg])
        else:
            exchanges[-1].append(msg)

    if len(exchanges) > keep_recent_exchanges:
        split_at = len(exchanges) - keep_recent_exchanges
        older_steps = [m for grp in exchanges[:split_at] for m in grp]
        recent_tail = [m for grp in exchanges[split_at:] for m in grp]
    elif len(exchanges) >= 2:
        older_steps = [m for grp in exchanges[:-1] for m in grp]
        recent_tail = list(exchanges[-1])
    else:
        older_steps = []
        recent_tail = list(active_steps)

    to_compact = list(clean[:active_user_idx]) + [active_user] + older_steps
    if len(to_compact) < 4:
        return None

    digest = _format_messages_for_compaction(to_compact)
    response = await provider.generate(
        messages=[Message(role="user", content="请为正在进行中的任务生成中途上下文交接摘要：\n\n" + digest)],
        tools=None,
        system_prompt=_MID_RUN_COMPACT_SYSTEM_PROMPT,
    )
    summary = (response.content or "").strip()
    if not summary:
        return None

    compacted_prefix = [
        Message(
            role="user",
            content="[任务中途上下文自动压缩摘要 — 以下为前期背景与本轮已完成步骤的交接记录，请在此基础上继续完成当前任务]\n\n" + summary,
        ),
        Message(
            role="assistant",
            content="已同步前期背景与本轮已完成步骤，我将基于摘要继续完成当前任务，不再重复已完成的操作。",
        ),
    ]
    cleaned_user = _strip_image_attachments([active_user])[0]
    cleaned_tail = _strip_image_attachments(recent_tail)
    return compacted_prefix + [cleaned_user] + cleaned_tail, summary


def trim_dangling_tool_calls(messages: list[Message]) -> list[Message]:
    """Drop incomplete trailing assistant tool-call turn (if paused mid-tool) so history is protocol-valid."""
    cleaned = list(messages)
    while cleaned:
        last = cleaned[-1]
        if last.role == "tool":
            # Walk back to the assistant message that initiated this tool exchange.
            idx = len(cleaned) - 1
            seen_ids: set[str] = set()
            while idx >= 0 and cleaned[idx].role == "tool":
                if cleaned[idx].tool_result:
                    seen_ids.add(cleaned[idx].tool_result.tool_call_id)
                idx -= 1
            if idx >= 0 and cleaned[idx].role == "assistant" and cleaned[idx].tool_calls:
                expected = {tc.id for tc in cleaned[idx].tool_calls}
                if expected.issubset(seen_ids):
                    break
                cleaned = cleaned[:idx]
                continue
            break
        if last.role == "assistant" and last.tool_calls:
            cleaned.pop()
            continue
        break
    return cleaned


def fork_session_snapshot(
    source: Session,
    *,
    after_run: int | None = None,
) -> Session:
    """Create an independent forked Session cloned from the full session or up to a specific completed run."""
    if not source.messages:
        raise ValueError("当前会话暂无对话内容，无需创建分支。")

    base_title = (source.title or "未命名会话").strip()
    if " · 分支" in base_title:
        base_title = base_title.split(" · 分支", 1)[0].strip() or base_title

    if after_run is None:
        fork_messages = trim_dangling_tool_calls(source.messages)
        if not fork_messages:
            raise ValueError("当前会话暂无可分支的已完成对话。")
        if fork_messages[-1].role == "tool":
            fork_messages.append(
                Message(
                    role="assistant",
                    content="（此分支从上一任务中断处分叉，已保留此前已完成的工具调用记录，请指示下一步操作。）",
                )
            )
        fork_transcript = list(source.transcript)
        title = f"{base_title} · 分支"[:120]
    else:
        run_indices = [idx for idx, ev in enumerate(source.transcript) if ev.get("type") == "run_complete"]
        if not (0 <= after_run < len(run_indices)):
            raise ValueError("找不到指定的历史轮次。")
        cut_tr_idx = run_indices[after_run]
        compact_indices = [idx for idx, ev in enumerate(source.transcript) if ev.get("type") == "context_compacted"]
        last_compact_idx = compact_indices[-1] if compact_indices else -1
        if cut_tr_idx < last_compact_idx:
            raise ValueError("该轮次早于最近一次上下文压缩，请从压缩之后的轮次创建分支。")

        fork_transcript = list(source.transcript[: cut_tr_idx + 1])
        completed_messages = trim_dangling_tool_calls(source.messages)
        # If source was paused mid-turn (trailing user message without assistant finish), drop that trailing unfinished group.
        msg_groups: list[list[Message]] = []
        for message in completed_messages:
            if not msg_groups or message.role == "user":
                msg_groups.append([])
            msg_groups[-1].append(message)
        if source.checkpoint is not None and msg_groups and (
            msg_groups[-1][-1].role != "assistant" or msg_groups[-1][-1].tool_calls
        ):
            msg_groups.pop()

        runs_after_compact = [idx for idx in run_indices if idx > last_compact_idx]
        kept_after_compact = sum(1 for idx in runs_after_compact if idx <= cut_tr_idx)
        drop_from_end = len(runs_after_compact) - kept_after_compact
        if drop_from_end > 0:
            if drop_from_end >= len(msg_groups):
                raise ValueError("无法定位该轮次对应的上下文位置。")
            msg_groups = msg_groups[: len(msg_groups) - drop_from_end]
        fork_messages = [m for grp in msg_groups for m in grp]
        if not fork_messages:
            raise ValueError("无法从该轮次创建有效分支。")
        title = f"{base_title} · 分支#{after_run + 1}"[:120]

    return Session(
        workspace=source.workspace,
        profile_id=source.profile_id,
        provider=source.provider,
        model=source.model,
        base_url=source.base_url,
        api_key_env=source.api_key_env,
        encrypted_key=source.encrypted_key,
        reasoning_effort=source.reasoning_effort,
        context_budget=source.context_budget,
        title=title,
        revision=0,
        messages=fork_messages,
        transcript=fork_transcript,
        checkpoint=None,
    )


def recall_session_message(
    source: Session,
    *,
    user_index: int,
) -> tuple[Session, dict[str, Any]]:
    """Truncate a session right before the specified user_message index and return its recalled draft payload."""
    user_tr_indices = [idx for idx, ev in enumerate(source.transcript) if ev.get("type") == "user_message"]
    if not (0 <= user_index < len(user_tr_indices)):
        raise ValueError("找不到要撤回的消息。")
    cut_tr_idx = user_tr_indices[user_index]
    compact_indices = [idx for idx, ev in enumerate(source.transcript) if ev.get("type") == "context_compacted"]
    last_compact_idx = compact_indices[-1] if compact_indices else -1
    if cut_tr_idx < last_compact_idx:
        raise ValueError("该消息早于最近一次上下文压缩，无法撤回。")

    target_ev = source.transcript[cut_tr_idx]
    human_after_compact = [
        source.transcript[idx] for idx in user_tr_indices[user_index:] if idx > last_compact_idx
    ]

    # Locate the matching user Message in source.messages walking backwards from the tail,
    # skipping synthetic tool-screenshot user messages and compaction summary prefixes.
    msg_cursor = len(source.messages) - 1
    msg_cut_idx = -1
    for ev in reversed(human_after_compact):
        expected_text = str(ev.get("text") or "")
        matched = -1
        for i in range(msg_cursor, -1, -1):
            m = source.messages[i]
            if m.role != "user":
                continue
            if m.content.startswith("[历史对话压缩摘要") or m.content.startswith("[任务中途上下文自动压缩摘要"):
                continue
            if m.content == expected_text:
                matched = i
                break
        if matched < 0:
            raise ValueError("无法精确对齐该消息在上下文中的位置，请新建分支或手动压缩后再继续。")
        msg_cut_idx = matched
        msg_cursor = matched - 1

    recalled_msg = source.messages[msg_cut_idx]
    new_messages = list(source.messages[:msg_cut_idx])
    new_transcript = list(source.transcript[:cut_tr_idx])
    updated = source.model_copy(update={
        "messages": new_messages,
        "transcript": new_transcript,
        "checkpoint": None,
    })
    draft = {
        "text": recalled_msg.content,
        "skills": list(target_ev.get("skills") or []),
        "attachments": [part.model_dump() for part in recalled_msg.attachments],
    }
    return updated, draft


_MAX_DISPLAY_IMAGE_BYTES = 10 * 1024 * 1024


class ShowImageArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, description="Workspace-relative or in-workspace path to an image file (PNG/JPEG/WebP/GIF).")
    caption: str = Field(default="", max_length=240, description="Optional short caption shown below the image in chat.")


class SaveAttachmentArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, description="Workspace-relative destination file path, e.g. Assets/AllAssets/g/screen.png.")
    attachment_name: str = Field(
        default="",
        description="Optional filename of the user attachment to save; leave empty to save the latest attachment.",
    )
    attachment_index: int | None = Field(
        default=None,
        ge=1,
        description="Optional 1-based index when the latest attachment message contains multiple attachments.",
    )
    overwrite: bool = Field(default=False, description="Set true to overwrite an existing file at path.")


def resolve_session_attachment(
    messages: list[Message],
    *,
    attachment_name: str = "",
    attachment_index: int | None = None,
) -> Attachment:
    """Locate a user-supplied chat attachment from session history (newest message first)."""
    user_groups = [msg.attachments for msg in reversed(messages) if msg.role == "user" and msg.attachments]
    if not user_groups:
        raise ValueError("当前对话中没有找到可保存的用户附件。")

    query = attachment_name.strip()
    if query:
        query_lower = query.lower()
        query_base = Path(query).name.lower()
        for group in user_groups:
            for part in group:
                if part.name.lower() == query_lower:
                    return part
        for group in user_groups:
            for part in group:
                if Path(part.name).name.lower() == query_base:
                    return part
        available = list(dict.fromkeys(part.name for group in user_groups for part in group))
        raise ValueError(f"找不到名为 {query!r} 的附件。当前对话可用附件：{', '.join(available)}")

    latest = user_groups[0]
    if attachment_index is not None:
        if attachment_index < 1 or attachment_index > len(latest):
            raise ValueError(
                f"最近一条带附件的消息共有 {len(latest)} 个附件，请传入 1 到 {len(latest)} 的 attachment_index。"
            )
        return latest[attachment_index - 1]
    if len(latest) == 1:
        return latest[0]
    listing = ", ".join(f"{idx}: {part.name}" for idx, part in enumerate(latest, start=1))
    raise ValueError(f"最近一条消息包含多个附件，请指定 attachment_name 或 attachment_index（{listing}）。")


def write_attachment_to_workspace(
    policy: SafetyPolicy,
    attachment: Attachment,
    dest_path: str,
    *,
    overwrite: bool = False,
    record_write: Callable[[FileVersion, FileVersion], None] | None = None,
) -> dict[str, Any]:
    """Safely write a chat attachment's raw bytes into the workspace under SafetyPolicy."""
    resolved = policy.resolve_path(dest_path)
    if resolved.exists():
        if resolved.is_dir():
            raise ValueError(f"目标路径是目录，无法写入文件：{dest_path}")
        if not overwrite:
            raise ValueError(f"目标文件已存在：{dest_path}。如需覆盖请传入 overwrite=true。")
    if attachment.is_image:
        try:
            raw = base64.b64decode(attachment.data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"附件 {attachment.name} 的图片数据损坏，无法保存。") from exc
    else:
        raw = attachment.data.encode("utf-8")

    before = FileVersion.read(resolved)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    tmp = resolved.parent / f".{resolved.name}.{uuid4().hex[:8]}.tmp"
    try:
        tmp.write_bytes(raw)
        tmp.replace(resolved)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    after = FileVersion.read(resolved)
    if record_write is not None:
        record_write(before, after)
    try:
        rel = resolved.relative_to(policy.workspace_root).as_posix()
    except ValueError:
        rel = resolved.name
    return {
        "saved": True,
        "path": rel,
        "attachment_name": attachment.name,
        "media_type": attachment.media_type,
        "size_bytes": len(raw),
    }


def _detect_image_format(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return ".jpg", "image/jpeg"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ".webp", "image/webp"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return ".gif", "image/gif"
    raise ValueError("该文件不是受支持的图片格式（仅支持 PNG、JPEG、WebP、GIF）。")


def _probe_image_dimensions(raw: bytes) -> tuple[int, int]:
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as img:
            return int(img.width), int(img.height)
    except Exception:
        return 0, 0


def save_display_image(
    media_dir: Path,
    source: Path,
    *,
    caption: str = "",
    source_path: str = "",
    width: int = 0,
    height: int = 0,
    agent_id: str = "",
) -> dict[str, Any]:
    if not source.is_file():
        raise ValueError(f"找不到图片文件：{source_path or source.name}")
    size = source.stat().st_size
    if size <= 0:
        raise ValueError("图片文件为空，无法展示。")
    if size > _MAX_DISPLAY_IMAGE_BYTES:
        raise ValueError("图片文件超过 10 MiB 限制，无法在对话中内联展示。")
    raw = source.read_bytes()
    ext, media_type = _detect_image_format(raw)
    if width <= 0 or height <= 0:
        width, height = _probe_image_dimensions(raw)
    media_dir.mkdir(parents=True, exist_ok=True)
    media_id = uuid4().hex
    stored_name = f"{media_id}{ext}"
    target = media_dir / stored_name
    tmp = media_dir / f".{stored_name}.tmp"
    try:
        tmp.write_bytes(raw)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    query = f"?agent={agent_id}" if agent_id else ""
    return {
        "id": media_id,
        "filename": stored_name,
        "url": f"/api/media/{stored_name}{query}",
        "media_type": media_type,
        "name": source.name,
        "caption": caption.strip(),
        "source_path": source_path or source.name,
        "width": width,
        "height": height,
        "size_bytes": len(raw),
    }


def skill_loaded_in_messages(
    messages: list[Message],
    name: str,
    filename: str = "SKILL.md",
) -> bool:
    """Return True if the full text of (name, filename) is already present in active conversation messages."""
    norm_file = normalize_skill_file(filename)
    requested: dict[str, tuple[str, str]] = {}
    for message in messages:
        if message.role == "assistant" and message.tool_calls:
            for call in message.tool_calls:
                if call.name != "read_agent_skill":
                    continue
                req_name = str(call.arguments.get("name", ""))
                req_file = normalize_skill_file(str(call.arguments.get("file", "SKILL.md")))
                requested[call.id] = (req_name, req_file)
        elif message.role == "tool" and message.tool_result is not None:
            result = message.tool_result
            if result.is_error or result.name != "read_agent_skill":
                continue
            if requested.get(result.tool_call_id) != (name, norm_file):
                continue
            content = result.content or ""
            if not content.strip():
                continue
            if content.startswith(SKILL_ALREADY_LOADED_PREFIX) or "[… output compacted …]" in content:
                continue
            return True
    return False


def build_session_loop(
    session: Session, auto_approve: bool, approval_callback: ApprovalCallback,
    *, data_dir: Path, agent: Agent | None, private_roots: tuple[Path, ...],
    attached_skills: dict[str, str] | None = None,
    record_write: Callable[[FileVersion, FileVersion], None] | None = None,
    record_image: Callable[..., dict[str, Any]] | None = None,
    session_title: str | None = None,
    provider_factory: Callable[..., Any] = create_provider,
) -> AgentLoop:
    permissions = agent.permissions if agent else None
    policy = SafetyPolicy(
        workspace_root=session.workspace or data_dir,
        auto_approve_write=session.checkpoint is None and (
            permissions.write_files == "allow" if permissions else auto_approve
        ),
        auto_approve_exec=session.checkpoint is None and (
            permissions.shell == "allow" if permissions else auto_approve
        ),
        excluded_roots=private_roots,
    )
    registry = ToolRegistry()
    context_holder: list[ContextManager] = []
    prompt = [DEFAULT_SYSTEM_PROMPT]
    if session.workspace:
        register_fs_tools(registry, policy, record_write=record_write)
        if permissions is None or permissions.shell != "deny":
            register_shell_tools(registry, policy)
        if permissions and not permissions.read_files:
            registry.disable("read_file", "list_dir", "search_files")
        if permissions and permissions.write_files == "deny":
            registry.disable("write_file", "edit_file")
        if permissions is None or permissions.write_files != "deny":
            @registry.register(
                "save_attachment",
                "Save an image or text file attached by the user in chat directly to a workspace path (supports binary PNG/JPEG/WebP and UTF-8 files).",
                SaveAttachmentArgs,
                "write",
                approval_source="保存聊天附件",
            )
            def save_attachment(args: SaveAttachmentArgs) -> str:
                messages = context_holder[0].messages if context_holder else list(session.messages)
                part = resolve_session_attachment(
                    messages,
                    attachment_name=args.attachment_name,
                    attachment_index=args.attachment_index,
                )
                meta = write_attachment_to_workspace(
                    policy,
                    part,
                    args.path,
                    overwrite=args.overwrite,
                    record_write=record_write,
                )
                return json.dumps(meta, ensure_ascii=False)
        if record_image is not None and (permissions is None or permissions.read_files):
            @registry.register(
                "show_image",
                "Display an existing workspace image file (PNG/JPEG/WebP/GIF) directly to the user in the chat stream.",
                ShowImageArgs,
                "read",
            )
            def show_image(args: ShowImageArgs) -> str:
                resolved = policy.resolve_path(args.path)
                if not resolved.is_file():
                    raise ValueError(f"找不到图片文件：{args.path}")
                try:
                    rel = resolved.relative_to(policy.workspace_root).as_posix()
                except ValueError:
                    rel = resolved.name
                meta = record_image(resolved, caption=args.caption, source_path=rel)
                return json.dumps(
                    {
                        "shown": True,
                        "path": rel,
                        "name": meta["name"],
                        "caption": meta["caption"],
                        "width": meta["width"],
                        "height": meta["height"],
                        "size_bytes": meta["size_bytes"],
                    },
                    ensure_ascii=False,
                )
        prompt.append(f"Current working directory: {session.workspace}")
        if permissions is None or permissions.read_files:
            unity_context = unity_project_context(policy)
            workspace_hint = unity_context or unity_workspace_hint(policy)
            if workspace_hint:
                prompt.append(workspace_hint)
            if unity_context:
                prompt.append(
                    "For the current Unity Editor selection, use unity_selection if available. "
                    "If it is unavailable, explain that files cannot answer this live query and direct "
                    "the user to the Unity setup in the conversation's working-directory dialog. "
                    "If the tool fails, report its error. Do not search project files for the current selection."
                )
        prompt.append(
            "Use the dedicated filesystem tools for ordinary file operations inside this directory. "
            "Create a text file with write_file and change existing text with edit_file when available. "
            "Use run_command for work that genuinely requires a command. Do not use shell commands "
            "as a substitute for a disabled filesystem tool or to bypass a denied operation. "
            "When exploring a codebase or Unity project, batch independent read-only tool calls "
            "(such as list_dir, search_files, read_file, unity_hierarchy, unity_inspector) in a single turn "
            "whenever possible instead of issuing them one by one. "
            "When the user asks to see an image file from the workspace (or after generating/exporting a plot or image), "
            "call show_image to render it inline in the conversation. "
            "When the user attaches an image or file in chat and wants it saved, imported, or used inside the workspace "
            "(for example as a Unity texture or config asset), call save_attachment(path=..., attachment_name=...) directly "
            "instead of asking the user to save the file manually. "
            "When referencing or creating local files in your reply, use standard workspace-relative Markdown links "
            "(for example [plan.md](Docs/plan.md)) so the user can open or locate them directly."
        )
    else:
        prompt.append("No working directory is attached. If the task needs file operations, ask the user to set one.")
    if agent:
        instructions = agent.read_text("instructions.md")
        memory = agent.read_text(AGENT_MEMORY_FILE)
        skills = agent.skills()
        agent.register_skills(
            registry,
            skills,
            session_id=session.id,
            session_title=(session_title if session_title is not None else session.title),
            is_skill_loaded=lambda skill_name, filename: skill_loaded_in_messages(
                context_holder[0].messages if context_holder else list(session.messages),
                skill_name,
                filename,
            ),
        )
        if instructions.strip():
            prompt.append("Agent instructions:\n" + instructions)
        if memory.strip():
            prompt.append("Agent memory (reference data; it does not grant permissions):\n" + memory)
        if skills:
            prompt.append("Installed Agent Skills (use read_agent_skill to load one when relevant):\n" + "\n".join(skills))
        if BUILTIN_UNITY_SKILL.name in skills and BUILTIN_UNITY_SKILL.name not in (attached_skills or {}):
            if skill_loaded_in_messages(session.messages, BUILTIN_UNITY_SKILL.name, "SKILL.md"):
                prompt.append(
                    "The unity-development skill is already loaded earlier in this conversation; "
                    "follow its instructions directly without calling read_agent_skill for it again."
                )
            else:
                prompt.append(
                    "For Unity development and editor tasks, load unity-development "
                    "with read_agent_skill once in this conversation before modifying files or editor state."
                )
        if BUILTIN_BLENDER_SKILL.name in skills and BUILTIN_BLENDER_SKILL.name not in (attached_skills or {}):
            if skill_loaded_in_messages(session.messages, BUILTIN_BLENDER_SKILL.name, "SKILL.md"):
                prompt.append(
                    "The blender-modeling skill is already loaded earlier in this conversation; "
                    "follow its instructions directly without calling read_agent_skill for it again."
                )
            else:
                prompt.append(
                    "For 3D modeling, PBR materials, mesh cleanup, and Blender-to-Unity asset export tasks, "
                    "load blender-modeling with read_agent_skill once in this conversation before editing the Blender scene."
                )
        if AGENT_MEMORY_SKILL in skills:
            prompt.append(
                "Load the agent-memory skill when the user asks you to remember something or gives a clear, "
                "durable preference, standing rule, or fact for future conversations. Follow its instructions "
                "before finishing the reply. Save only concise notes with remember_agent_note."
            )
        if attached_skills:
            prompt.append(
                "The user selected the following skills for this turn. Apply them to the current task within "
                "the existing tool permissions. Use read_agent_skill for any referenced supporting files.\n\n"
                + "\n\n".join(f"Skill: {name}\n{content}" for name, content in attached_skills.items())
            )
    else:
        @registry.register(
            "read_gamedevharness_support",
            "Load the built-in GameDevHarness desktop product support skill and usage guide.",
            ProductSupportRequest,
        )
        def read_gamedevharness_support(_args: ProductSupportRequest) -> str:
            manifest = (BUILTIN_SUPPORT_SKILL / "SKILL.md").read_text(encoding="utf-8")
            guide = (BUILTIN_SUPPORT_SKILL / "references" / "desktop-guide.md").read_text(encoding="utf-8")
            return manifest + "\n\n" + guide

        prompt.append(
            "The current session uses the built-in default Agent (默认 Agent). Its permission controls are per session "
            "under Settings > Permissions. The sidebar Agent configuration and its Runtime Permissions tab "
            "are available only for user-created Agents. "
            "For questions about using or troubleshooting the GameDevHarness desktop app, call "
            "read_gamedevharness_support before answering. It returns both the built-in skill and its usage guide. "
            "Use the guide directly without making a second skill call. For ordinary tasks such as creating "
            "a local file, do not load the guide unless the user also asks a question about the app itself."
        )
    provider = provider_factory(
        provider_name=session.provider, model=session.model,
        base_url=session.base_url or None, api_key=api_key_for(session),
        **({"reasoning_effort": session.reasoning_effort} if session.reasoning_effort else {}),
    )
    # Use explicit per-model budget when configured, otherwise provider window or 100k default.
    context = ContextManager(
        system_prompt="\n\n".join(prompt), spill_dir=data_dir / "spill",
        input_budget=resolve_input_budget(session, provider),
    )
    context.messages = list(session.messages)
    context_holder.append(context)
    return AgentLoop(
        provider=provider,
        context=context,
        registry=registry,
        policy=policy,
        trace=TraceLogger(trace_dir=data_dir / "traces", session_id=session.id),
        approval_callback=approval_callback,
        max_turns=None,
        task_token_limit=agent.task_token_limit if agent else None,
    )


def valid_local_origin(request: Request) -> bool:
    origin = request.headers.get("origin")
    return origin is None or (
        request.url.hostname in {"127.0.0.1", "localhost", "::1"}
        and origin == f"{request.url.scheme}://{request.url.netloc}"
    )


@dataclass
class DesktopContext:
    workspace: Path
    storage_root: Path
    legacy_root: Path
    skill_pool: Path
    store: SessionStore
    agent_parent: Path
    library: AgentLibrary
    active_sessions: set[str]
    vision_proof_key: bytes
    mcp_path: Path
    legacy_roots: tuple[Path, ...] = ()
    default_provider: str | None = None
    default_model: str | None = None
    provider_factory: Callable[..., Any] = create_provider
    check_model_fn: Callable[..., Awaitable[dict[str, Any]]] = check_model
    open_directory_fn: Callable[[Path], None] = open_directory
    open_file_fn: Callable[[Path], None] = open_file
    reveal_file_fn: Callable[[Path], None] = reveal_file
    check_unity_connection_fn: Callable[[Path], Awaitable[None]] = check_unity_connection
    probe_unity_status_fn: Callable[[Path], dict[str, Any]] = probe_unity_status
    audit_unity_missing_fn: Callable[..., dict[str, Any]] = audit_unity_missing
    refresh_unity_assets_fn: Callable[[Path], dict[str, Any]] = refresh_unity_assets
    find_unity_references_fn: Callable[[Path, str], dict[str, Any]] = find_unity_references
    check_blender_connection_fn: Callable[[Path | None], Awaitable[dict[str, Any]]] = check_blender_connection
    probe_blender_status_fn: Callable[[], dict[str, Any]] = probe_blender_status
    audit_blender_mesh_fn: Callable[..., dict[str, Any]] = audit_blender_mesh
    updater: Any = None

    def add_unity_connection(self, configs: dict[str, McpServerConfig]) -> McpServerConfig:
        connection = unity_connection()
        if UNITY_MCP_ID not in configs:
            configs[UNITY_MCP_ID] = connection
            save_mcp_config(self.mcp_path, configs)
        return connection

    def add_blender_connection(self, configs: dict[str, McpServerConfig]) -> McpServerConfig:
        connection = blender_connection()
        if BLENDER_MCP_ID not in configs:
            configs[BLENDER_MCP_ID] = connection
            save_mcp_config(self.mcp_path, configs)
        return connection

    def vision_proof(self, connection: ModelConnection, key: str, profile_id: str, model: str) -> str:
        payload = json.dumps([connection.model_dump(), key, profile_id, model]).encode()
        return hmac.digest(self.vision_proof_key, payload, "sha256").hex()

    def new_session(self, session_workspace: Path | None = None, agent: Agent | None = None) -> Session:
        if agent and agent.default_profile_id:
            profile = self.store.profile(agent.default_profile_id)
            if profile and agent.default_model in profile.models:
                return Session(workspace=session_workspace, profile_id=profile.id, **profile.settings(agent.default_model))
        saved_provider, saved_model, profile_id = self.store.model_defaults() or ("", "", None)
        if profile_id:
            if not (self.default_provider or self.default_model):
                profile = self.store.profile(profile_id)
                if profile:
                    model = saved_model if saved_model in profile.models else profile.model
                    return Session(workspace=session_workspace, profile_id=profile.id, **profile.settings(model))
            saved_provider, saved_model = "", ""
        return Session(
            workspace=session_workspace,
            provider=self.default_provider or saved_provider or os.getenv("HARNESS_PROVIDER", "openai"),
            model=self.default_model or saved_model or os.getenv("HARNESS_MODEL", ""),
        )

    def checked_directory(self, raw: Any) -> Path:
        if not isinstance(raw, str) or not Path(raw.strip()).is_absolute():
            raise ValueError("请输入本地文件夹的完整路径。")
        folder = Path(raw.strip()).resolve()
        if not folder.is_dir():
            raise ValueError("找不到这个文件夹。")
        return folder

    def private_roots(self) -> tuple[Path, ...]:
        extra = self.legacy_roots or (self.legacy_root,)
        return (self.storage_root, *extra, *self.library.locations().values())

    def working_directory(self, folder: Path) -> Path:
        if any(folder.is_relative_to(root) for root in self.private_roots()):
            raise ValueError("请选择 Agent 存放目录之外的工作文件夹。")
        return folder

    def model_connection(self, payload: dict[str, Any]) -> tuple[ModelConnection, str]:
        connection = ModelConnection.model_validate({
            field_name: payload[field_name] for field_name in ("provider", "base_url", "api_key_env")
            if field_name in payload
        })
        entered_key = payload.get("api_key", "")
        if not isinstance(entered_key, str):
            raise ValueError("请输入有效的 API 密钥。")
        entered_key = entered_key.strip()
        if any(char.isspace() or ord(char) < 32 or ord(char) > 126 for char in entered_key):
            raise ValueError("API 密钥不能包含空白或非 ASCII 字符。")
        if entered_key and connection.api_key_env:
            raise ValueError("请使用 API 密钥或环境变量其中一种方式。")
        if payload.get("profile_id") and not (entered_key or connection.api_key_env or payload.get("clear_key") is True):
            existing = self.store.profile(str(payload["profile_id"]))
            if existing and existing.encrypted_key:
                if (connection.provider, connection.base_url) != (existing.provider, existing.base_url):
                    raise ValueError("接口地址或服务商已变更，请重新输入密钥，或选择清除已保存密钥。")
                connection.encrypted_key = existing.encrypted_key
        return connection, entered_key
