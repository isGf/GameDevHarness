from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hmac
import os
import platform
import sqlite3
import sys
import time
from contextlib import AsyncExitStack, aclosing, suppress
from pathlib import Path
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from harness import __version__
from harness.core.provider import OPENAI_COMPATIBLE_PROVIDERS, SUPPORTED_PROVIDERS, reasoning_effort_options
from harness.core.types import (
    Attachment,
    ContextCompactedEvent,
    ErrorEvent,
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
)
from harness.desktop.agents import (
    AGENT_MEMORY_FILE,
    AGENT_MEMORY_LIMIT,
    MAX_ATTACHED_SKILLS,
    Agent,
    AgentPermissions,
    agent_skill_updates,
    copy_skill,
    list_skills,
    replace_skill,
    skill_descriptions,
    skill_digest,
    skill_pool_updates,
    workspace_from_message,
)
from harness.desktop.approval_preview import FILE_WRITE_TOOLS, file_approval_preview
from harness.desktop.credentials import encrypt_key, mask_encrypted_key
from harness.desktop.file_review import file_review, record_file_change
from harness.desktop.memory import (
    add_memory_entry,
    delete_memory_entry,
    load_memory_entries,
    search_memory_entries,
    sync_memory_from_raw,
    update_memory_entry,
)
from harness.desktop.runtime import (
    AUTO_COMPACT_MAX_TOKENS,
    AUTO_COMPACT_THRESHOLD,
    BUILTIN_BLENDER_SKILL,
    BUILTIN_SKILLS,
    BUILTIN_UNITY_SKILL,
    MARKDOWN,
    REASONING_EFFORT,
    DesktopContext,
    DesktopRun,
    api_key_for,
    build_session_loop,
    compact_mid_run_messages,
    compact_session_messages,
    display_api_base_url,
    display_transcript,
    estimate_session_context,
    fork_session_snapshot,
    load_attached_skills,
    parse_attachments,
    profile_is_current,
    profile_supports_images,
    recall_session_message,
    save_display_image,
    should_auto_compact,
    trim_dangling_tool_calls,
)
from harness.desktop.sessions import (
    ModelProfile,
    RunCheckpoint,
    Session,
    SessionConflict,
    SessionStore,
    infer_workspace_name,
    normalize_workspace_key,
)
from harness.desktop.trace_review import cache_analytics, trace_review
from harness.desktop.blender_mcp import BLENDER_MCP_ID, BlenderMcp, blender_connection
from harness.desktop.blender_project import blender_plugin_status, install_blender_plugin, launch_blender
from harness.desktop.unity_mcp import UNITY_APPLY_TOOL, UNITY_MCP_ID, UnityMcp, unity_connection
from harness.desktop.unity_project import install_unity_plugin, unity_editor_version, unity_plugin_status, unity_project_context
from harness.desktop.unity_worklog import LEGACY_WORKLOG_FILENAME, WORKLOG_FILENAME, read_unity_worklog_preview, record_unity_worklog
from harness.mcp import blender_relay, unity_relay
from harness.mcp.client import McpError
from harness.mcp.config import load_mcp_config
from harness.mcp.tools import attach_mcp_tools
from harness.safety.policy import RiskLevel, SafetyPolicy
from harness.tools.fs import FileVersion


class DesktopWebSocketSession:
    @staticmethod
    def _now_ts() -> str:
        return datetime.now(timezone.utc).isoformat()

    def __init__(self, ws: WebSocket, ctx: DesktopContext) -> None:
        self.ws = ws
        self.ctx = ctx
        self.agent: Agent | None = None
        self.session_store: SessionStore = ctx.store
        self.session: Session = ctx.new_session()
        self.auto_approve = False
        self.full_auto = ctx.store.full_auto()
        self.runs: dict[str, DesktopRun] = {}
        self._compact_tasks: set[asyncio.Task[None]] = set()
        self._handlers = {
            "create_agent": self._handle_create_or_select_agent,
            "select_agent": self._handle_create_or_select_agent,
            "inspect_agent": self._handle_inspect_agent,
            "rename_agent": self._handle_rename_agent,
            "remove_agent": self._handle_remove_agent,
            "save_agent": self._handle_save_agent,
            "save_agent_mcp": self._handle_save_agent,
            "open_session": self._handle_open_session,
            "rename_session": self._handle_rename_or_delete_session,
            "delete_session": self._handle_rename_or_delete_session,
            "clear": self._handle_clear_or_new_session,
            "new_session": self._handle_clear_or_new_session,
            "search_sessions": self._handle_search_sessions,
            "export_session": self._handle_export_session,
            "fork_session": self._handle_fork_session,
            "recall_message": self._handle_recall_message,
            "compact_conversation": self._handle_compact_conversation,
            "add_memory_entry": self._handle_add_memory_entry,
            "update_memory_entry": self._handle_update_memory_entry,
            "delete_memory_entry": self._handle_delete_memory_entry,
            "search_memory": self._handle_search_memory,
            "install_pool_skill": self._handle_install_pool_skill,
            "update_pool_skill": self._handle_update_pool_skill,
            "import_agent_skill": self._handle_agent_skill,
            "update_agent_skill": self._handle_agent_skill,
            "remove_agent_skill": self._handle_agent_skill,
            "open_skill_directory": self._handle_open_skill_directory,
            "open_unity_worklog": self._handle_open_unity_worklog,
            "check_unity_connection": self._handle_check_unity_connection,
            "refresh_unity_assets": self._handle_refresh_unity_assets,
            "audit_unity_missing": self._handle_audit_unity_missing,
            "find_unity_references": self._handle_find_unity_references,
            "install_unity_plugin": self._handle_install_unity_plugin,
            "check_blender_connection": self._handle_check_blender_connection,
            "audit_blender_mesh": self._handle_audit_blender_mesh,
            "install_blender_plugin": self._handle_install_blender_plugin,
            "launch_blender": self._handle_launch_blender,
            "set_workspace": self._handle_set_workspace,
            "rename_workspace": self._handle_rename_workspace,
            "open_workspace_folder": self._handle_open_workspace_folder,
            "user_message": self._handle_user_message_or_resume,
            "resume_run": self._handle_user_message_or_resume,
            "update_permissions": self._handle_update_permissions,
            "set_full_auto": self._handle_set_full_auto,
            "delete_profile": self._handle_delete_profile,
            "update_config": self._handle_config_or_profile,
            "save_profile": self._handle_config_or_profile,
            "select_profile": self._handle_config_or_profile,
            "set_reasoning_effort": self._handle_set_reasoning_effort,
        }

    def _init_active_agent(self) -> None:
        requested_agent = self.ws.query_params.get("agent")
        if requested_agent is None:
            requested_agent = self.ctx.library.active()
        if requested_agent:
            with suppress(OSError, ValueError):
                candidate = self.ctx.library.load(requested_agent)
                if candidate.session_store.path.is_file():
                    candidate.session_store.initialize()
                    self.agent = candidate
        self.session_store = self.agent.session_store if self.agent else self.ctx.store
        self.session = self.ctx.new_session(agent=self.agent)

    def _enrich_session_items(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        aliases = self.ctx.store.workspace_aliases()
        inferred_cache: dict[str, str] = {}
        enriched: list[dict[str, Any]] = []
        for item in items:
            ws = str(item.get("workspace") or "")
            ws_key = normalize_workspace_key(ws)
            if ws_key and ws_key not in inferred_cache:
                inferred_cache[ws_key] = infer_workspace_name(ws)
            default_name = inferred_cache.get(ws_key, "")
            alias = aliases.get(ws_key, "") if ws_key else ""
            enriched.append({
                **item,
                "workspace": ws,
                "workspace_key": ws_key,
                "workspace_name": alias or default_name,
                "workspace_alias": alias,
                "workspace_default_name": default_name,
                "run_status": (
                    "approval" if active.approval else "running"
                ) if (active := self.runs.get(item["id"])) else (
                    "external" if item["id"] in self.ctx.active_sessions else item["run_status"]
                ),
            })
        return enriched

    def session_list(self, current_store: SessionStore) -> list[dict[str, Any]]:
        return self._enrich_session_items(current_store.list())

    def agent_activity(self) -> dict[str, dict[str, int]]:
        activity: dict[str, dict[str, int]] = {}
        for run in self.runs.values():
            status = activity.setdefault(run.agent.id if run.agent else "", {"running": 0, "approval": 0})
            status["approval" if run.approval else "running"] += 1
        return activity

    async def send_run(self, run: DesktopRun, data: dict[str, Any]) -> None:
        if data["type"] in {"checkpoint_started", "approval_request", "tool_result", "run_complete", "run_stopped", "error"}:
            data = {**data, "agent_activity": self.agent_activity()}
        await self.ws.send_json({
            **data,
            "conversation_id": run.session.id,
            "agent_id": run.agent.id if run.agent else "",
        })

    def checkpoint_status(self, current: Session, owner: Agent | None) -> dict[str, Any]:
        saved = current.checkpoint
        if saved is None:
            return {}
        limit = owner.task_token_limit if owner else None
        limit_reached = saved.task_limit_reached and limit is not None and saved.task_tokens >= limit
        return {
            "required_input_budget": saved.required_input_budget,
            "task_limit_reached": limit_reached,
            "pause_reason": "用量上限已调整，可以继续任务。"
            if saved.task_limit_reached and not limit_reached else saved.pause_reason,
        }

    def _builtin_skills(self) -> dict[str, Path]:
        return {path.name: path for path in BUILTIN_SKILLS if (path / "SKILL.md").is_file()}

    async def send_session(self, *, show_history: bool = False, config_applied: bool = False) -> None:
        live = self.runs.get(self.session.id)
        pool_skills = list_skills(self.ctx.skill_pool)
        builtins = self._builtin_skills()
        agent_skills = self.agent.skills() if self.agent else {}
        pool_updates = skill_pool_updates(pool_skills, builtins)
        agent_updates = agent_skill_updates(agent_skills, pool_skills, builtins) if self.agent else {}
        profiles = self.ctx.store.profiles()
        _, default_model_id, default_profile_id = self.ctx.store.model_defaults() or ("", "", None)
        if self.agent and any(
            profile.id == self.agent.default_profile_id and self.agent.default_model in profile.models
            for profile in profiles
        ):
            default_model_id, default_profile_id = self.agent.default_model, self.agent.default_profile_id
        settings = self.session.model_dump(
            include={"provider", "model", "base_url", "api_key_env", "encrypted_key", "reasoning_effort", "context_budget"}
        )
        active_profile = next((profile for profile in profiles if profile.id == self.session.profile_id), None)
        profile_current = profile_is_current(self.session, active_profile)
        workspace_str = str(self.session.workspace) if self.session.workspace else ""
        workspace_aliases = self.ctx.store.workspace_aliases()
        workspace_key = normalize_workspace_key(workspace_str)
        workspace_default_name = infer_workspace_name(workspace_str) if workspace_key else ""
        workspace_alias = workspace_aliases.get(workspace_key, "") if workspace_key else ""
        data: dict[str, Any] = {
            "type": "session_info",
            "id": self.session.id if self.session.revision else None,
            "conversation_id": self.session.id,
            "running": live is not None,
            "approval": live.approval if live else None,
            "workspace": workspace_str,
            "workspace_key": workspace_key,
            "workspace_name": workspace_alias or workspace_default_name,
            "workspace_alias": workspace_alias,
            "workspace_default_name": workspace_default_name,
            "workspace_aliases": workspace_aliases,
            "unity_available": os.name == "nt",
            "unity_plugin_status": (
                unity_plugin_status(SafetyPolicy(self.session.workspace, excluded_roots=self.ctx.private_roots()))
                if os.name == "nt" and self.session.workspace and self.session.workspace.is_dir()
                else ""
            ),
            "blender_available": True,
            "blender_mcp_id": BLENDER_MCP_ID,
            "blender_plugin": await asyncio.to_thread(blender_plugin_status),
            "data_path": str(self.session_store.path),
            "app_info": {
                "name": "GameDevHarness",
                "version": __version__,
                "runtime": "Windows 独立包" if getattr(sys, "frozen", False) else "源码模式",
                "python": platform.python_version(),
                "platform": f"{platform.system()} {platform.release()}",
                "storage_root": str(self.ctx.storage_root),
                "log_file": str(self.ctx.storage_root / "desktop.log") if getattr(sys, "frozen", False) else "",
                "unity_tool_count": len(unity_relay.TOOLS),
                "blender_tool_count": len(blender_relay.TOOLS),
            },
            "agents": self.ctx.library.list(),
            "agent_id": self.agent.id if self.agent else "",
            "agent_activity": self.agent_activity(),
            "agent_parent": str(self.ctx.agent_parent),
            "skill_pool": list(pool_skills),
            "skill_pool_descriptions": skill_descriptions(pool_skills),
            "skill_pool_updates": pool_updates,
            "max_attached_skills": MAX_ATTACHED_SKILLS,
            "can_resume": self.session.checkpoint is not None,
            **self.checkpoint_status(self.session, self.agent),
            "agent": {
                **self.agent.model_dump(mode="json"),
                "instructions": self.agent.read_text("instructions.md"),
                "memory": self.agent.read_text(AGENT_MEMORY_FILE),
                "memory_entries": [entry.model_dump(mode="json") for entry in load_memory_entries(self.agent)],
                "memory_directory": str(self.agent.file("memory")),
                "skills": list(agent_skills),
                "skill_descriptions": skill_descriptions(agent_skills),
                "skill_updates": agent_updates,
            } if self.agent else None,
            **{key: value for key, value in settings.items() if key != "encrypted_key"},
            "reasoning_effort_options": reasoning_effort_options(self.session.provider, self.session.model),
            "has_saved_key": bool(self.session.encrypted_key),
            "saved_key_hint": mask_encrypted_key(self.session.encrypted_key),
            "api_base_url": display_api_base_url(self.session),
            "profiles": [
                {
                    **profile.model_dump(exclude={"encrypted_key"}),
                    "model_reasoning_options": {
                        model_name: reasoning_effort_options(profile.provider, model_name)
                        for model_name in profile.models
                    },
                    "has_saved_key": bool(profile.encrypted_key),
                    "saved_key_hint": mask_encrypted_key(profile.encrypted_key),
                }
                for profile in profiles
            ],
            "profile_id": self.session.profile_id,
            "profile_current": profile_current,
            "vision_enabled": profile_supports_images(self.session, active_profile),
            "default_profile_id": default_profile_id,
            "default_model": default_model_id,
            "auto_approve": self.auto_approve,
            "full_auto": self.full_auto,
            "context_status": estimate_session_context(
                live.session if live else self.session,
                self.agent,
                running=live is not None,
                reported_input_tokens=live.last_input_tokens if live else 0,
            ),
            "trace_file": str(self.session_store.path.parent / "traces" / f"{self.session.id}.jsonl"),
            "sessions": self.session_list(self.session_store),
            "config_applied": config_applied,
        }
        if show_history:
            saved = live.session if live else self.session
            history = display_transcript(live.transcript if live else saved.transcript, saved.messages)
            if live and history and history[-1]["type"] == "text_delta":
                history[-1]["live_tail"] = True
            data["transcript"] = history
        await self.ws.send_json(data)

    async def approval_callback(
        self, run: DesktopRun, tc: ToolCall, risk: RiskLevel, policy: SafetyPolicy, source: str | None,
        unity: UnityMcp,
    ) -> bool:
        unity_preview = None
        if tc.name == UNITY_APPLY_TOOL:
            unity_preview = unity.approval_preview(tc.arguments)
            if unity_preview is None:
                return False
        if run.full_auto:
            return True
        if run.agent and run.agent.permissions.unity_edits == "allow" and tc.name.startswith("unity_"):
            return True
        if run.agent and run.agent.permissions.blender_edits == "allow" and tc.name.startswith("blender_"):
            return True
        can_batch = risk == "write" and tc.name in FILE_WRITE_TOOLS
        if can_batch and run.approve_file_writes:
            return True
        changed = False
        while True:
            version, preview = file_approval_preview(tc, policy) if can_batch else (None, {})
            if tc.name == "run_command":
                preview["workspace"] = str(policy.workspace_root)
            if unity_preview:
                preview["unity"] = unity_preview
            if changed:
                preview["changed"] = True
            future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
            run.decision = future
            run.approval = {
                "type": "approval_request", "id": tc.id, "name": tc.name,
                "risk": risk, "arguments": tc.arguments, "can_batch": can_batch, "preview": preview,
            }
            if source:
                run.approval["source"] = source
            try:
                await self.send_run(run, run.approval)
                if not await future:
                    if unity_preview:
                        unity.discard(tc.arguments["preview_id"])
                    return False
                if version is None:
                    return True
                try:
                    if FileVersion.read(policy.resolve_path(tc.arguments["path"])) == version:
                        return True
                except (OSError, RuntimeError, ValueError):
                    pass
                run.approve_file_writes = False
                changed = True
            finally:
                run.approval = None
                run.decision = None

    def finish_run(self, run: DesktopRun) -> None:
        if self.runs.get(run.session.id) is not run:
            return
        self.runs.pop(run.session.id, None)
        self.ctx.active_sessions.discard(run.session.id)
        if self.session.id == run.session.id:
            self.session = run.session

    def interrupted_state(self, run: DesktopRun) -> dict[str, Any]:
        current = run.session
        if current.checkpoint is None:
            return {}
        return {
            "id": current.id,
            "sessions": self.session_list(run.store),
            "transcript": display_transcript(current.transcript, current.messages),
            "can_resume": True,
            **self.checkpoint_status(current, run.agent),
        }

    async def run_turn(
        self, run: DesktopRun, user_text: str | None, *, workspace_changed: bool,
        attached_skills: dict[str, str], attachments: list[Attachment],
        vision_enabled: bool, announce_checkpoint: bool = False,
    ) -> None:
        current = run.session
        transcript = run.transcript
        checkpoint_state = current.checkpoint if user_text is None else RunCheckpoint(skills=list(attached_skills))
        assert checkpoint_state is not None
        checkpoint_state = checkpoint_state.model_copy(update={
            "required_input_budget": None, "task_limit_reached": False, "pause_reason": "",
        })
        if not checkpoint_state.task_tokens:
            usage = checkpoint_state.usage
            checkpoint_state.task_tokens = usage.total_tokens or usage.input_tokens + usage.output_tokens
        if user_text is not None:
            entry: dict[str, Any] = {"type": "user_message", "text": user_text, "ts": self._now_ts()}
            if attached_skills:
                entry["skills"] = list(attached_skills)
            if attachments:
                entry["attachments"] = [part.model_dump(exclude={"data"}) for part in attachments]
            transcript.append(entry)

        async def emit(data: dict[str, Any], *, save_result: bool = False, **display: Any) -> None:
            if data["type"] == transcript[-1]["type"] == "text_delta":
                transcript[-1]["text"] += data["text"]
            else:
                if data["type"] in {"text_delta", "tool_call"} and "ts" not in data:
                    data = {**data, "ts": self._now_ts()}
                transcript.append(data)
            if save_result:
                save_checkpoint(None)
            await self.send_run(run, {**{key: value for key, value in data.items() if key != "file_change"}, **display})

        cleanup = AsyncExitStack()
        file_change = None

        def record_write(before: FileVersion, after: FileVersion) -> None:
            nonlocal file_change
            file_change = record_file_change(before, after)

        try:
            if workspace_changed:
                plugin_status = (
                    unity_plugin_status(SafetyPolicy(current.workspace, excluded_roots=self.ctx.private_roots()))
                    if os.name == "nt" and current.workspace and current.workspace.is_dir()
                    else ""
                )
                ws_str = str(current.workspace)
                ws_key = normalize_workspace_key(ws_str)
                ws_alias = self.ctx.store.workspace_aliases().get(ws_key, "") if ws_key else ""
                ws_default = infer_workspace_name(ws_str) if ws_key else ""
                await self.send_run(run, {
                    "type": "workspace_updated",
                    "workspace": ws_str,
                    "workspace_key": ws_key,
                    "workspace_name": ws_alias or ws_default,
                    "workspace_alias": ws_alias,
                    "workspace_default_name": ws_default,
                    "unity_plugin_status": plugin_status,
                })
            if current.workspace and not current.workspace.is_dir():
                self.finish_run(run)
                await self.send_run(
                    run,
                    {"type": "error", "error": "之前的工作目录已不可用，请在对话顶部重新选择。", **self.interrupted_state(run)},
                )
                return

            if user_text is not None and current.checkpoint is None:
                need_compact, before_status = should_auto_compact(
                    current,
                    run.agent,
                    incoming_text=user_text,
                    incoming_attachments=attachments,
                )
                if need_compact:
                    clean_messages = trim_dangling_tool_calls(current.messages)
                    pct = int(round(AUTO_COMPACT_THRESHOLD * 100))
                    await self.send_run(
                        run,
                        {"type": "run_status", "message": f"上下文已达 {pct}% 上限，正在自动压缩早期对话…"},
                    )
                    try:
                        compact_kwargs: dict[str, Any] = {
                            "provider_name": current.provider,
                            "model": current.model,
                            "base_url": current.base_url or None,
                            "api_key": api_key_for(current),
                        }
                        if current.reasoning_effort:
                            compact_kwargs["reasoning_effort"] = "low"
                        compact_provider = self.ctx.provider_factory(**compact_kwargs)
                        new_messages, summary = await compact_session_messages(
                            clean_messages,
                            provider=compact_provider,
                        )
                    except Exception as exc:
                        new_messages, summary = None, ""
                        await self.send_run(
                            run,
                            {"type": "run_status", "message": f"自动压缩失败（{exc}），已改用本地裁剪继续本轮…"},
                        )
                    if new_messages is not None:
                        updated_draft = current.model_copy(update={"messages": new_messages, "checkpoint": None})
                        after_status = estimate_session_context(updated_draft, run.agent, running=False)
                        notice = {
                            "type": "context_compacted",
                            "auto": True,
                            "ts": self._now_ts(),
                            "before_tokens": before_status["used_tokens"],
                            "after_tokens": after_status["used_tokens"],
                            "before_messages": len(clean_messages),
                            "after_messages": len(new_messages),
                            "summary": summary,
                        }
                        transcript.append(notice)
                        current = current.model_copy(update={
                            "messages": new_messages,
                            "transcript": [dict(ev) for ev in transcript],
                            "checkpoint": None,
                        })
                        run.session = run.store.save(current) if current.revision else current
                        current = run.session
                        await self.send_run(run, {**notice, "context_status": after_status})

            unity = UnityMcp()
            blender = BlenderMcp()
            pending_images: list[dict[str, Any]] = []
            run_ttft_samples: list[int] = []
            run_tps_samples: list[float] = []
            media_dir = run.store.path.parent / "media"
            agent_id_for_media = run.agent.id if run.agent else ""

            def record_image(
                source: Path,
                *,
                caption: str = "",
                source_path: str = "",
                width: int = 0,
                height: int = 0,
            ) -> dict[str, Any]:
                meta = save_display_image(
                    media_dir,
                    source,
                    caption=caption,
                    source_path=source_path,
                    width=width,
                    height=height,
                    agent_id=agent_id_for_media,
                )
                pending_images.append(meta)
                return meta

            effective_title = current.title or (
                (" ".join(user_text.split())[:40]) if user_text and user_text.strip() else "附件任务"
            )
            loop = build_session_loop(
                current, run.auto_approve, lambda call, risk: self.approval_callback(
                    run, call, risk, loop.policy,
                    spec.approval_source if (spec := loop.registry.get(call.name)) else None,
                    unity,
                ),
                data_dir=run.store.path.parent, agent=run.agent, private_roots=self.ctx.private_roots(),
                attached_skills=attached_skills, record_write=record_write,
                record_image=record_image,
                session_title=effective_title,
                provider_factory=self.ctx.provider_factory,
            )

            async def _mid_run_compact(messages_snapshot: list) -> tuple[list, str] | None:
                compact_kwargs: dict[str, Any] = {
                    "provider_name": current.provider,
                    "model": current.model,
                    "base_url": current.base_url or None,
                    "api_key": api_key_for(current),
                }
                if current.reasoning_effort:
                    compact_kwargs["reasoning_effort"] = "low"
                compact_provider = self.ctx.provider_factory(**compact_kwargs)
                return await compact_mid_run_messages(messages_snapshot, provider=compact_provider)

            loop.mid_run_compactor = _mid_run_compact
            loop.auto_compact_threshold = AUTO_COMPACT_THRESHOLD
            loop.auto_compact_max_tokens = AUTO_COMPACT_MAX_TOKENS

            def _pop_steering() -> tuple[str, list[Attachment]] | None:
                if not run.steering_queue:
                    return None
                return run.steering_queue.pop(0)

            loop.steering_provider = _pop_steering
            loop.context.include_images = vision_enabled
            replaced_message = False
            if user_text is not None and current.checkpoint:
                if loop.context.messages and loop.context.messages[-1].role == "user":
                    loop.context.messages.pop()
                    if len(transcript) > 1 and transcript[-2]["type"] == "user_message":
                        transcript.pop(-2)
                        replaced_message = True
                for call in loop.context.pending_tools():
                    loop.context.add_tool_result(ToolResult(
                        tool_call_id=call.id, name=call.name, is_error=True,
                        content="Previous run interrupted; tool outcome may be unknown. Verify before repeating.",
                    ))
            title = current.title or " ".join((user_text or "").split())[:80]
            if not title and attachments:
                title = attachments[0].name[:80]
            resume_calls = {call.id for call in loop.context.pending_tools()} if user_text is None else set()
            last_user = next(
                (i for i in range(len(transcript) - 1, -1, -1) if transcript[i]["type"] == "user_message"),
                len(transcript),
            )
            shown_calls = {item["id"] for item in transcript[last_user:] if item["type"] == "tool_call"}

            def save_checkpoint(inside_tool: str | None) -> None:
                run.session = run.store.save(run.session.model_copy(update={
                    "title": title,
                    "messages": list(loop.context.messages),
                    "transcript": [dict(event) for event in transcript],
                    "checkpoint": checkpoint_state.model_copy(update={"inside_tool": inside_tool}),
                }))

            mcp_grants = run.agent.mcp_tools if run.agent else {}
            if user_text is not None and (announce_checkpoint or mcp_grants):
                loop.context.add_user(user_text, attachments)
                save_checkpoint(None)
                loop.context.messages.pop()
                if announce_checkpoint:
                    await self.send_run(run, {
                        "type": "checkpoint_started",
                        "id": current.id,
                        "message": display_transcript([entry], run.session.messages)[0],
                        "replaced_message": replaced_message,
                        "sessions": self.session_list(run.store),
                    })

            if mcp_grants:
                try:
                    configs = load_mcp_config(self.ctx.mcp_path)
                    if configs.pop(UNITY_MCP_ID, None) is not None:
                        await unity.attach(
                            loop.registry,
                            mcp_grants.get(UNITY_MCP_ID, []),
                            cleanup,
                            current.workspace,
                            on_capture=loop.context.queue_tool_attachment,
                            on_display_image=record_image,
                            vision_enabled=vision_enabled,
                            auto_apply_check=lambda: bool(
                                run.full_auto or (run.agent and run.agent.permissions.unity_edits == "allow")
                            ),
                        )
                        if loop.registry.get(UNITY_APPLY_TOOL):
                            loop.context.system_prompt += (
                                "\n\nFor requests to attach a component in Unity: "
                                "if the user refers to the currently selected object, call unity_selection, "
                                "unity_preview_add_component(selection=...), and unity_apply_edit in order; "
                                "if the user names a scene object without selecting it, locate its object_id via "
                                "unity_hierarchy(name_contains=...) and call unity_preview_add_component(scope, path, object_id, ...) "
                                "followed by unity_apply_edit. Never hand-edit open .unity or .prefab YAML files with edit_file. "
                                "If any Unity preview tool returns \"auto_applied\": true, the edit is already applied—do NOT call unity_apply_edit again. "
                                "Otherwise the apply tool waits for user approval. If the user declines, stop the edit. "
                                "If execution was interrupted, ask the user to inspect Unity before trying again."
                            )
                    if configs.pop(BLENDER_MCP_ID, None) is not None and mcp_grants.get(BLENDER_MCP_ID):
                        await blender.attach(
                            loop.registry,
                            mcp_grants.get(BLENDER_MCP_ID, []),
                            cleanup,
                            current.workspace,
                            on_capture=loop.context.queue_tool_attachment,
                            on_display_image=record_image,
                            vision_enabled=vision_enabled,
                        )
                        loop.context.system_prompt += (
                            "\n\nBlender MCP tools are connected for live 3D modeling, PBR materials, visual inspection, "
                            "mesh auditing/fixing, and Unity export. After major modeling or material changes, "
                            "call blender_capture_view(view='multi_angle') to inspect all 4 angles before exporting. "
                            "Before exporting to Unity, run blender_audit_mesh and fix errors via blender_fix_mesh, "
                            "then export via blender_export_unity (default FBX). "
                            "If Unity MCP tools are also enabled in this Agent, you can export directly into the Unity "
                            "workspace Assets/ folder and immediately follow up with unity_refresh / unity_asset_import."
                        )
                    await attach_mcp_tools(loop.registry, configs, mcp_grants, cleanup)
                except (McpError, ValueError, OSError) as exc:
                    checkpoint_state.pause_reason = f"MCP 连接不可用。{exc}"
                    if loop.trace:
                        loop.trace.log("error", error=checkpoint_state.pause_reason)
                    if user_text is not None:
                        loop.context.add_user(user_text, attachments)
                    save_checkpoint(checkpoint_state.inside_tool)
                    self.finish_run(run)
                    await self.send_run(
                        run,
                        {"type": "error", "error": checkpoint_state.pause_reason, **self.interrupted_state(run)},
                    )
                    return

            response_started = False
            next_preview = 0.0
            preceding_html = None
            pending_live_meta: dict[str, Any] = {}
            run_started_at = time.monotonic()
            async with aclosing(loop.run(
                user_text, checkpoint=save_checkpoint, interrupted_tool=checkpoint_state.inside_tool,
                spent_task_tokens=checkpoint_state.task_tokens, attachments=attachments,
                skills=list(checkpoint_state.skills),
            )) as events:
                async for event in events:
                    if isinstance(event, ThinkingDeltaEvent):
                        await self.send_run(run, {"type": "thinking_delta", "text": event.text})
                    elif isinstance(event, StatusEvent):
                        await self.send_run(run, {"type": "run_status", "message": event.message})
                    elif isinstance(event, ContextCompactedEvent):
                        run.last_input_tokens = event.after_tokens
                        notice = {
                            "type": "context_compacted",
                            "auto": event.auto,
                            "mid_run": event.mid_run,
                            "ts": self._now_ts(),
                            "before_tokens": event.before_tokens,
                            "after_tokens": event.after_tokens,
                            "before_messages": event.before_messages,
                            "after_messages": event.after_messages,
                            "summary": event.summary,
                        }
                        transcript.append(notice)
                        save_checkpoint(None)
                        after_status = estimate_session_context(
                            run.session, run.agent, running=True, reported_input_tokens=run.last_input_tokens,
                        )
                        await self.send_run(run, {**notice, "context_status": after_status})
                    elif isinstance(event, SteeringMessageEvent):
                        steer_entry: dict[str, Any] = {
                            "type": "user_message",
                            "text": event.text,
                            "steered": True,
                            "ts": self._now_ts(),
                        }
                        if event.attachments:
                            steer_entry["attachments"] = [part.model_dump(exclude={"data"}) for part in event.attachments]
                        transcript.append(steer_entry)
                        save_checkpoint(None)
                        await self.send_run(run, display_transcript([steer_entry], list(loop.context.messages))[0])
                    elif isinstance(event, TextDeltaEvent):
                        response_started = True
                        preview = {}
                        now = time.monotonic()
                        if now >= next_preview:
                            previous = transcript[-1]
                            prefix = previous["text"] if previous["type"] == "text_delta" else ""
                            preview["html"] = MARKDOWN.render(prefix + event.text)
                            next_preview = now + 0.15
                        await emit({"type": "text_delta", "text": event.text}, **preview)
                    elif isinstance(event, TurnCompleteEvent):
                        checkpoint_state.usage.add(event.usage)
                        checkpoint_state.task_tokens += event.task_tokens
                        checkpoint_state.turns += 1
                        if event.usage.input_tokens:
                            run.last_input_tokens = event.usage.input_tokens
                        if event.ttft_ms is not None:
                            run_ttft_samples.append(event.ttft_ms)
                        if event.output_tps is not None:
                            run_tps_samples.append(event.output_tps)
                        reply = loop.context.messages[-1].content
                        if reply and not response_started:
                            await emit({"type": "text_delta", "text": reply})
                        preceding_html = MARKDOWN.render(transcript[-1]["text"]) if response_started or reply else None
                        response_started = False
                        next_preview = 0.0
                        live_snap = run.session.model_copy(update={"messages": list(loop.context.messages)})
                        pending_live_meta = {
                            "context_status": estimate_session_context(
                                live_snap, run.agent, running=True, reported_input_tokens=run.last_input_tokens,
                            ),
                            "live_ttft_ms": event.ttft_ms,
                            "live_output_tps": event.output_tps,
                        }
                    elif isinstance(event, ToolCallEvent):
                        run.in_tool = True
                        call = {"type": "tool_call", **event.tool_call.model_dump(mode="json")}
                        if (spec := loop.registry.get(event.tool_call.name)) and spec.approval_source:
                            call["source"] = spec.approval_source
                        if call["id"] in resume_calls and call["id"] in shown_calls:
                            resume_calls.discard(call["id"])
                            continue
                        resume_calls.discard(call["id"])
                        extra_display = dict(pending_live_meta)
                        pending_live_meta = {}
                        await emit(call, preceding_html=preceding_html, **extra_display)
                        preceding_html = None
                    elif isinstance(event, ToolResultEvent):
                        run.in_tool = bool(loop.context.pending_tools())
                        result = event.tool_result
                        data = {
                            "type": "tool_result", "id": result.tool_call_id,
                            "name": result.name, "content": result.content, "is_error": result.is_error,
                        }
                        if file_change is not None:
                            data["file_change"] = file_change
                            file_change = None
                        live_snap = run.session.model_copy(update={"messages": list(loop.context.messages)})
                        await emit(
                            data,
                            save_result=True,
                            context_status=estimate_session_context(
                                live_snap, run.agent, running=True, reported_input_tokens=run.last_input_tokens,
                            ),
                        )
                        while pending_images:
                            image_meta = pending_images.pop(0)
                            await emit({"type": "assistant_image", **image_meta})
                    elif isinstance(event, RunCompleteEvent):
                        if current.workspace and unity_project_context(loop.policy):
                            last_user_idx = max(
                                (i for i, item in enumerate(transcript) if item.get("type") == "user_message"),
                                default=0,
                            )
                            task_events = transcript[last_user_idx:]
                            task_text = str(transcript[last_user_idx].get("text") or "") if transcript else ""
                            try:
                                record_unity_worklog(
                                    current.workspace,
                                    user_task=task_text,
                                    assistant_reply=event.final_text,
                                    model=current.model,
                                    agent_name=run.agent.name if run.agent else "默认 Agent",
                                    session_title=title,
                                    run_events=task_events,
                                )
                            except OSError:
                                pass
                        complete = {
                            "type": "run_complete",
                            "ts": self._now_ts(),
                            "turns": checkpoint_state.turns,
                            "total_tokens": checkpoint_state.usage.total_tokens,
                            "duration_ms": int((time.monotonic() - run_started_at) * 1000),
                            "usage": checkpoint_state.usage.model_dump(),
                            "ttft_ms": run_ttft_samples[-1] if run_ttft_samples else None,
                            "output_tps": run_tps_samples[-1] if run_tps_samples else None,
                        }
                        transcript.append(complete)
                        run.session = run.store.save(run.session.model_copy(update={
                            "title": title,
                            "messages": loop.context.messages,
                            "transcript": transcript,
                            "checkpoint": None,
                        }))
                        self.finish_run(run)
                        await self.send_run(run, {
                            **complete,
                            "id": current.id,
                            "sessions": self.session_list(run.store),
                            "preceding_html": preceding_html,
                            "context_status": estimate_session_context(
                                run.session, run.agent, running=False, reported_input_tokens=run.last_input_tokens,
                            ),
                        })
                    elif isinstance(event, ErrorEvent):
                        checkpoint_state.required_input_budget = event.required_input_budget
                        checkpoint_state.task_limit_reached = event.task_limit_reached
                        checkpoint_state.pause_reason = event.error
                        if run.session.checkpoint is not None:
                            save_checkpoint(run.session.checkpoint.inside_tool)
                        self.finish_run(run)
                        await self.send_run(run, {"type": "error", "error": event.error, **self.interrupted_state(run)})
        except WebSocketDisconnect:
            raise
        except (sqlite3.Error, SessionConflict) as exc:
            self.finish_run(run)
            await self.send_run(run, {"type": "error", "error": f"保存会话失败。{exc}", **self.interrupted_state(run)})
        except Exception as exc:
            self.finish_run(run)
            await self.send_run(run, {"type": "error", "error": f"{type(exc).__name__}: {exc}", **self.interrupted_state(run)})
        finally:
            await cleanup.aclose()

    async def serve(self) -> None:
        origin = self.ws.headers.get("origin")
        scheme = "https" if self.ws.url.scheme == "wss" else "http"
        if origin is not None and (
            self.ws.url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or origin != f"{scheme}://{self.ws.url.netloc}"
        ):
            await self.ws.close(code=1008)
            return
        await self.ws.accept()
        self._init_active_agent()

        try:
            await self.send_session(show_history=True)
            while True:
                msg = await self.ws.receive_json()
                msg_type = msg.get("type")

                if msg_type == "file_review":
                    await self._handle_file_review(msg)
                    continue
                if msg_type == "trace_review":
                    await self._handle_trace_review(msg)
                    continue
                if msg_type == "cache_review":
                    await self._handle_cache_review(msg)
                    continue
                if msg_type == "unity_status":
                    await self._handle_unity_status()
                    continue
                if msg_type == "blender_status":
                    await self._handle_blender_status()
                    continue
                if msg_type == "unity_worklog_preview":
                    await self._handle_unity_worklog_preview()
                    continue
                if msg_type == "stop_run":
                    await self._handle_stop_run(msg)
                    continue
                if msg_type == "steer_run":
                    await self._handle_steer_run(msg)
                    continue
                if msg_type == "approval_response":
                    self._handle_approval_response(msg)
                    continue

                handler = self._handlers.get(msg_type)
                if handler is None:
                    continue
                try:
                    await handler(msg_type, msg)
                except ValidationError as exc:
                    error = exc.errors(include_input=False)[0]["msg"].removeprefix("Value error, ")
                    error_type = "error" if msg_type in {"user_message", "resume_run"} else "session_error"
                    await self.ws.send_json({"type": error_type, "error": error})
                except (OSError, sqlite3.Error, SessionConflict, ValueError) as exc:
                    error_type = "error" if msg_type in {"user_message", "resume_run"} else "session_error"
                    await self.ws.send_json({"type": error_type, "error": str(exc)})
        except WebSocketDisconnect:
            pass
        finally:
            remaining = list(self.runs.values())
            for run in remaining:
                if run.task:
                    run.task.cancel()
            for task in list(self._compact_tasks):
                task.cancel()
            for run in remaining:
                with suppress(asyncio.CancelledError, WebSocketDisconnect, OSError):
                    if run.task:
                        await run.task
                self.finish_run(run)
            for task in list(self._compact_tasks):
                with suppress(asyncio.CancelledError, WebSocketDisconnect, OSError):
                    await task

    # -- Fast-path handlers --

    async def _handle_file_review(self, msg: dict[str, Any]) -> None:
        if msg.get("conversation_id") != self.session.id:
            return
        live = self.runs.get(self.session.id)
        saved = live.session if live else self.session
        task_id, file_index = msg.get("task"), msg.get("file")
        review = file_review(
            saved.transcript,
            task_id if type(task_id) is int else None,
            file_index if type(file_index) is int else None,
        )
        await self.ws.send_json({
            "type": "file_review", "conversation_id": self.session.id,
            "request_id": msg.get("request_id"), **review,
        })

    async def _handle_trace_review(self, msg: dict[str, Any]) -> None:
        if msg.get("conversation_id") != self.session.id:
            return
        run_id = msg.get("run")
        trace_path = self.session_store.path.parent / "traces" / f"{self.session.id}.jsonl"
        review = trace_review(trace_path, run_id if type(run_id) is int else None)
        await self.ws.send_json({
            "type": "trace_review", "conversation_id": self.session.id,
            "request_id": msg.get("request_id"), **review,
        })

    async def _handle_cache_review(self, msg: dict[str, Any]) -> None:
        if msg.get("conversation_id") != self.session.id:
            return
        live = self.runs.get(self.session.id)
        current = live.session if live else self.session
        trace_path = self.session_store.path.parent / "traces" / f"{self.session.id}.jsonl"
        analytics = cache_analytics(trace_path)
        await self.ws.send_json({
            "type": "cache_review",
            "conversation_id": self.session.id,
            "request_id": msg.get("request_id"),
            "context_status": estimate_session_context(current, self.agent, running=live is not None),
            **analytics,
        })

    async def _handle_unity_status(self) -> None:
        workspace = self.session.workspace
        if os.name != "nt" or workspace is None or not workspace.is_dir():
            await self.ws.send_json({"type": "unity_status", "workspace": "", "is_unity": False, "connected": False})
            return
        try:
            folder = self.ctx.working_directory(workspace.resolve())
            is_unity = bool(unity_project_context(SafetyPolicy(folder, excluded_roots=self.ctx.private_roots())))
        except ValueError:
            is_unity = False
        if not is_unity:
            await self.ws.send_json({
                "type": "unity_status", "workspace": str(workspace), "is_unity": False, "connected": False,
            })
            return
        status = await asyncio.to_thread(self.ctx.probe_unity_status_fn, folder)
        await self.ws.send_json({
            "type": "unity_status",
            "workspace": str(folder),
            "is_unity": True,
            "unity_version": unity_editor_version(folder),
            **status,
        })

    async def _handle_unity_worklog_preview(self) -> None:
        workspace = self.session.workspace
        if workspace is None or not workspace.is_dir():
            await self.ws.send_json({"type": "unity_worklog_preview", "workspace": "", "exists": False, "total_entries": 0, "entries": []})
            return
        try:
            folder = self.ctx.working_directory(workspace.resolve())
        except ValueError:
            await self.ws.send_json({"type": "unity_worklog_preview", "workspace": "", "exists": False, "total_entries": 0, "entries": []})
            return
        preview = await asyncio.to_thread(read_unity_worklog_preview, folder)
        await self.ws.send_json({"type": "unity_worklog_preview", "workspace": str(folder), **preview})

    async def _handle_stop_run(self, msg: dict[str, Any]) -> None:
        run = self.runs.get(str(msg.get("conversation_id", self.session.id)))
        if run and run.task and not run.task.done():
            run.task.cancel()
            with suppress(asyncio.CancelledError):
                await run.task
            self.finish_run(run)
            await self.send_run(run, {
                "type": "run_stopped",
                "context_status": estimate_session_context(
                    run.session, run.agent, running=False, reported_input_tokens=run.last_input_tokens,
                ),
                **self.interrupted_state(run),
            })

    async def _handle_steer_run(self, msg: dict[str, Any]) -> None:
        text = str(msg.get("text", "")).strip()
        try:
            attachments = await asyncio.to_thread(parse_attachments, msg.get("attachments", []))
        except (ValidationError, ValueError) as exc:
            await self.ws.send_json({"type": "error", "error": str(exc)})
            return
        if not text and not attachments:
            return
        target_id = str(msg.get("conversation_id", self.session.id))
        run = self.runs.get(target_id)
        if run is None or not run.task or run.task.done():
            await self._handle_user_message_or_resume("user_message", {
                "text": text,
                "skills": msg.get("skills", []),
                "attachments": msg.get("attachments", []),
                "checkpoint_updates": True,
            })
            return

        if run.in_tool and run.approval is None:
            run.steering_queue.append((text, attachments))
            await self.send_run(run, {
                "type": "steering_queued",
                "text": text,
            })
            return

        # Currently thinking/streaming LLM (no tool in flight): cancel cleanly and immediately redirect.
        run.task.cancel()
        with suppress(asyncio.CancelledError):
            await run.task
        self.finish_run(run)
        await self.send_run(run, {
            "type": "run_stopped",
            "steered": True,
            "context_status": estimate_session_context(
                run.session, run.agent, running=False, reported_input_tokens=run.last_input_tokens,
            ),
            **self.interrupted_state(run),
        })
        await self._handle_user_message_or_resume("user_message", {
            "text": text,
            "skills": msg.get("skills", []),
            "attachments": msg.get("attachments", []),
            "checkpoint_updates": True,
        })

    def _handle_approval_response(self, msg: dict[str, Any]) -> None:
        run = self.runs.get(str(msg.get("conversation_id", self.session.id)))
        approval_id = str(msg.get("id", ""))
        if run and run.approval and run.approval["id"] == approval_id and run.decision and not run.decision.done():
            approved = msg.get("approved") is True
            if approved and msg.get("batch") is True and run.approval["can_batch"]:
                run.approve_file_writes = True
            enable_full_auto = approved and msg.get("full_auto") is True
            if enable_full_auto:
                self.full_auto = True
                self.ctx.store.save_full_auto(True)
                run.full_auto = True
            run.approval = None
            run.decision.set_result(approved)
            if enable_full_auto:
                asyncio.create_task(self.ws.send_json({
                    "type": "full_auto_updated",
                    "full_auto": True,
                    "conversation_id": run.session.id,
                }))

    # -- Agent handlers --

    def _apply_unity_agent_preset(self, agent: Agent) -> None:
        pool_skills = list_skills(self.ctx.skill_pool)
        skill_source = pool_skills.get(BUILTIN_UNITY_SKILL.name)
        if skill_source is None and BUILTIN_UNITY_SKILL.is_dir():
            skill_source = BUILTIN_UNITY_SKILL
        if skill_source is not None:
            agent.import_skill(skill_source)
        agent.permissions = AgentPermissions(
            read_files=True,
            write_files="allow",
            shell="allow",
            unity_edits="allow",
        )
        if os.name == "nt":
            connection = self.ctx.add_unity_connection(load_mcp_config(self.ctx.mcp_path))
            agent.mcp_tools[connection.id] = [tool.name for tool in connection.tools]
        agent.write_text("agent.json", agent.model_dump_json(indent=2))

    def _apply_blender_agent_preset(self, agent: Agent) -> None:
        pool_skills = list_skills(self.ctx.skill_pool)
        skill_source = pool_skills.get(BUILTIN_BLENDER_SKILL.name)
        if skill_source is None and BUILTIN_BLENDER_SKILL.is_dir():
            skill_source = BUILTIN_BLENDER_SKILL
        if skill_source is not None:
            agent.import_skill(skill_source)
        agent.permissions = AgentPermissions(
            read_files=True,
            write_files="allow",
            shell="allow",
            unity_edits="ask",
            blender_edits="allow",
        )
        connection = self.ctx.add_blender_connection(load_mcp_config(self.ctx.mcp_path))
        agent.mcp_tools[connection.id] = [tool.name for tool in connection.tools]
        agent.write_text("agent.json", agent.model_dump_json(indent=2))

    async def _handle_create_or_select_agent(self, msg_type: str, msg: dict[str, Any]) -> None:
        if msg_type == "create_agent":
            name = msg.get("name")
            if not isinstance(name, str):
                raise ValueError("请输入 Agent 名称。")
            preset = str(msg.get("preset", "") or "").strip().lower()
            if preset not in {"", "unity", "blender"}:
                raise ValueError("不支持的 Agent 模板。")
            next_agent = self.ctx.library.create(name.strip(), self.ctx.checked_directory(msg.get("parent")))
            if preset == "unity":
                self._apply_unity_agent_preset(next_agent)
                next_agent = self.ctx.library.load(next_agent.id)
            elif preset == "blender":
                self._apply_blender_agent_preset(next_agent)
                next_agent = self.ctx.library.load(next_agent.id)
        else:
            agent_id = str(msg.get("id", ""))
            next_agent = self.ctx.library.load(agent_id) if agent_id else None
        next_store = next_agent.session_store if next_agent else self.ctx.store
        if not next_store.path.is_file():
            raise ValueError("找不到这个 Agent 的会话库。")
        if next_agent:
            next_store.initialize()
        self.ctx.library.activate(next_agent.id if next_agent else "")
        self.agent, self.session_store = next_agent, next_store
        self.session, self.auto_approve = self.ctx.new_session(agent=self.agent), False
        await self.send_session(show_history=True)

    async def _handle_inspect_agent(self, _msg_type: str, _msg: dict[str, Any]) -> None:
        if self.agent is None:
            raise ValueError("请先选择自建 Agent。")
        self.agent = self.ctx.library.load(self.agent.id)
        await self.send_session()

    async def _handle_rename_agent(self, _msg_type: str, msg: dict[str, Any]) -> None:
        if self.agent is None:
            raise ValueError("请先选择自建 Agent。")
        name = msg.get("name")
        if not isinstance(name, str):
            raise ValueError("请输入 Agent 名称。")
        self.agent = self.ctx.library.rename(self.agent.id, name)
        await self.send_session()

    async def _handle_remove_agent(self, _msg_type: str, msg: dict[str, Any]) -> None:
        if self.agent is None:
            raise ValueError("请先选择自建 Agent。")
        if any(run.agent and run.agent.id == self.agent.id for run in self.runs.values()):
            raise ValueError("请在当前 Agent 的任务结束后再移除。")
        delete_files = msg.get("delete_files") is True
        self.ctx.library.remove(self.agent.id, delete_files=delete_files)
        self.agent, self.session_store = None, self.ctx.store
        self.session, self.auto_approve = self.ctx.new_session(agent=None), False
        await self.send_session(show_history=True)

    async def _handle_save_agent(self, _msg_type: str, msg: dict[str, Any]) -> None:
        if self.agent is None:
            raise ValueError("请先选择自建 Agent。")
        if "memory" in msg and any(run.agent and run.agent.id == self.agent.id for run in self.runs.values()):
            raise ValueError("请在任务结束后编辑长期记忆。")
        updated_agent = self.ctx.library.load(self.agent.id)
        text_files = {"instructions": "instructions.md", "memory": AGENT_MEMORY_FILE}
        edits = {path: msg[field] for field, path in text_files.items() if field in msg}
        if any(not isinstance(value, str) or len(value) > AGENT_MEMORY_LIMIT for value in edits.values()):
            raise ValueError("提示词和长期记忆各最多 65536 个字符。")
        if "permissions" in msg:
            updated_agent.permissions = AgentPermissions.model_validate(msg["permissions"])
        if "mcp_tools" in msg:
            configs = load_mcp_config(self.ctx.mcp_path)
            if UNITY_MCP_ID in configs:
                configs[UNITY_MCP_ID] = unity_connection()
            if BLENDER_MCP_ID in configs:
                configs[BLENDER_MCP_ID] = blender_connection()
            grants = msg["mcp_tools"]
            if not isinstance(grants, dict) or any(
                connection_id not in configs or not isinstance(names, list)
                or any(not isinstance(name, str) for name in names)
                or not set(names).issubset(tool.name for tool in configs[connection_id].tools)
                for connection_id, names in grants.items()
            ):
                raise ValueError("请先测试连接，再选择工具。")
            updated_agent.mcp_tools = {
                connection_id: list(dict.fromkeys(names)) for connection_id, names in grants.items() if names
            }
        if "task_token_limit" in msg:
            updated_agent = Agent.model_validate({
                **updated_agent.model_dump(), "task_token_limit": msg["task_token_limit"],
            })
        default = msg.get("default")
        if isinstance(default, list) and len(default) == 2 and all(isinstance(item, str) for item in default):
            profile_id, model = default
            profile = self.ctx.store.profile(profile_id)
            if profile is None or model not in profile.models:
                raise ValueError("请选择已保存的渠道模型。")
            updated_agent.default_profile_id = profile.id
            updated_agent.default_model = model
        elif default == "global":
            updated_agent.default_profile_id = None
            updated_agent.default_model = ""
        elif "default" in msg:
            raise ValueError("请选择新会话模型。")
        for path, value in edits.items():
            if path == AGENT_MEMORY_FILE:
                sync_memory_from_raw(updated_agent, value)
            else:
                updated_agent.write_text(path, value)
        if {"default", "permissions", "task_token_limit", "mcp_tools"} & msg.keys():
            updated_agent.write_text("agent.json", updated_agent.model_dump_json(indent=2))
        self.agent = updated_agent
        await self.send_session()

    # -- Session handlers --

    async def _handle_search_sessions(self, _msg_type: str, msg: dict[str, Any]) -> None:
        query = str(msg.get("query", ""))
        aliases = self.ctx.store.workspace_aliases()
        found = self._enrich_session_items(self.session_store.search(query, aliases=aliases))
        await self.ws.send_json({
            "type": "session_search_results",
            "agent_id": self.agent.id if self.agent else "",
            "request_id": msg.get("request_id"),
            "query": query,
            "sessions": found,
        })

    async def _handle_export_session(self, _msg_type: str, msg: dict[str, Any]) -> None:
        sid = str(msg.get("id", ""))
        if not sid:
            raise ValueError("请选择要导出的会话。")
        filename, content = self.session_store.export_markdown(sid)
        export_dir = self.session_store.path.parent / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        export_path = export_dir / filename
        export_path.write_text(content, encoding="utf-8")
        if msg.get("reveal", True):
            self.ctx.reveal_file_fn(export_path)
        await self.ws.send_json({
            "type": "session_exported",
            "id": sid,
            "filename": filename,
            "path": str(export_path),
            "content": content,
        })

    async def _handle_open_session(self, _msg_type: str, msg: dict[str, Any]) -> None:
        session_id = str(msg.get("id", ""))
        live = self.runs.get(session_id)
        saved = live.session if live and live.store.path == self.session_store.path else self.session_store.load(session_id)
        if saved is None:
            raise SessionConflict("找不到这条会话。")
        self.session, self.auto_approve = saved, False
        await self.send_session(show_history=True)

    async def _handle_rename_or_delete_session(self, msg_type: str, msg: dict[str, Any]) -> None:
        target = str(msg.get("id", ""))
        if target in self.ctx.active_sessions:
            raise SessionConflict("请先暂停或结束该会话的任务。")
        selected = self.session.id == target
        if msg_type == "rename_session":
            title = msg.get("title")
            if not isinstance(title, str) or not 1 <= len(title.strip()) <= 120:
                raise ValueError("会话名称应为 1 到 120 个字符。")
            renamed = self.session_store.rename(target, title.strip())
            if selected:
                self.session = renamed
        else:
            self.session_store.delete(target)
            if selected:
                self.session, self.auto_approve = self.ctx.new_session(agent=self.agent), False
        await self.send_session(show_history=selected and msg_type == "delete_session")

    async def _handle_clear_or_new_session(self, msg_type: str, msg: dict[str, Any]) -> None:
        if self.agent:
            self.agent = self.ctx.library.load(self.agent.id)
        fresh = self.ctx.new_session(agent=self.agent)
        if msg_type == "new_session":
            raw_ws = msg.get("workspace")
            if isinstance(raw_ws, str) and raw_ws.strip():
                folder = self.ctx.working_directory(self.ctx.checked_directory(raw_ws.strip()))
                fresh = fresh.model_copy(update={"workspace": folder})
        self.session = fresh
        self.auto_approve = False
        if msg_type == "clear":
            await self.ws.send_json({"type": "cleared"})
        await self.send_session(show_history=True)

    async def _handle_fork_session(self, _msg_type: str, msg: dict[str, Any]) -> None:
        target_id = msg.get("id")
        if target_id and target_id != self.session.id:
            if not isinstance(target_id, str):
                raise ValueError("请指定要创建分支的会话。")
            live = self.runs.get(target_id)
            if live is not None:
                source = live.session.model_copy(update={"transcript": list(live.transcript)})
            else:
                source = self.session_store.load(target_id)
                if source is None:
                    raise ValueError("找不到要创建分支的会话。")
        else:
            live = self.runs.get(self.session.id)
            source = (
                live.session.model_copy(update={"transcript": list(live.transcript)})
                if live is not None
                else self.session
            )

        after_run = msg.get("after_run")
        if after_run is not None and type(after_run) is not int:
            raise ValueError("分支轮次参数无效。")

        forked = fork_session_snapshot(source, after_run=after_run)
        self.session = self.session_store.save(forked)
        self.auto_approve = False
        await self.send_session(show_history=True)

    async def _handle_recall_message(self, _msg_type: str, msg: dict[str, Any]) -> None:
        if self.session.id in self.ctx.active_sessions or self.session.id in self.runs:
            raise SessionConflict("请先停止当前任务再撤回消息。")
        user_index = msg.get("user_index")
        if type(user_index) is not int:
            raise ValueError("撤回消息参数无效。")
        updated, draft = recall_session_message(self.session, user_index=user_index)
        self.session = self.session_store.save(updated) if updated.revision else updated
        self.auto_approve = False
        await self.send_session(show_history=True)
        await self.ws.send_json({
            "type": "message_recalled",
            "conversation_id": self.session.id,
            **draft,
        })

    async def _handle_compact_conversation(self, _msg_type: str, _msg: dict[str, Any]) -> None:
        if self.session.id in self.ctx.active_sessions or self.session.id in self.runs:
            raise SessionConflict("请等待当前任务结束后再压缩对话。")
        clean_messages = trim_dangling_tool_calls(self.session.messages)
        if len(clean_messages) < 4:
            raise ValueError("当前对话内容较少，暂不需要压缩。")

        target_session = self.session
        target_store = self.session_store
        target_agent = self.agent
        target_id = target_session.id
        before_status = estimate_session_context(target_session, target_agent, running=False)
        self.ctx.active_sessions.add(target_id)

        async def _run_compact() -> None:
            try:
                provider_kwargs: dict[str, Any] = {
                    "provider_name": target_session.provider,
                    "model": target_session.model,
                    "base_url": target_session.base_url or None,
                    "api_key": api_key_for(target_session),
                }
                if target_session.reasoning_effort:
                    provider_kwargs["reasoning_effort"] = "low"
                provider = self.ctx.provider_factory(**provider_kwargs)

                async def _on_progress(chars: int, stage: str) -> None:
                    with suppress(WebSocketDisconnect, OSError, RuntimeError):
                        await self.ws.send_json({
                            "type": "compact_progress",
                            "conversation_id": target_id,
                            "stage": stage,
                            "chars": chars,
                        })

                new_messages, summary = await compact_session_messages(
                    clean_messages,
                    provider=provider,
                    on_progress=_on_progress,
                )
                updated_draft = target_session.model_copy(update={"messages": new_messages, "checkpoint": None})
                after_status = estimate_session_context(updated_draft, target_agent, running=False)
                notice = {
                    "type": "context_compacted",
                    "ts": self._now_ts(),
                    "before_tokens": before_status["used_tokens"],
                    "after_tokens": after_status["used_tokens"],
                    "before_messages": len(clean_messages),
                    "after_messages": len(new_messages),
                    "summary": summary,
                }
                updated_transcript = [*target_session.transcript, notice]
                updated = target_session.model_copy(update={
                    "messages": new_messages,
                    "transcript": updated_transcript,
                    "checkpoint": None,
                })
                saved = target_store.save(updated) if updated.revision else updated
                self.ctx.active_sessions.discard(target_id)
                if self.session.id == target_id:
                    self.session = saved
                    await self.send_session(show_history=True)
                with suppress(WebSocketDisconnect, OSError, RuntimeError):
                    await self.ws.send_json({
                        "type": "compact_finished",
                        "conversation_id": target_id,
                        "before_tokens": before_status["used_tokens"],
                        "after_tokens": after_status["used_tokens"],
                    })
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                err_msg = str(exc) if isinstance(exc, ValueError) else f"压缩对话失败：{exc}"
                with suppress(WebSocketDisconnect, OSError, RuntimeError):
                    await self.ws.send_json({
                        "type": "compact_error",
                        "conversation_id": target_id,
                        "error": err_msg,
                    })
            finally:
                self.ctx.active_sessions.discard(target_id)

        task = asyncio.create_task(_run_compact())
        self._compact_tasks.add(task)
        task.add_done_callback(self._compact_tasks.discard)

    # -- Memory handlers --

    def _require_idle_agent_for_memory(self) -> Agent:
        if self.agent is None:
            raise ValueError("请先选择自建 Agent。")
        if any(run.agent and run.agent.id == self.agent.id for run in self.runs.values()):
            raise ValueError("请在任务结束后编辑长期记忆。")
        return self.ctx.library.load(self.agent.id)

    async def _handle_add_memory_entry(self, _msg_type: str, msg: dict[str, Any]) -> None:
        updated_agent = self._require_idle_agent_for_memory()
        text = msg.get("text")
        if not isinstance(text, str):
            raise ValueError("请输入记忆内容。")
        _, created = add_memory_entry(updated_agent, text, source="manual")
        if not created:
            raise ValueError("已存在相同内容的记忆。")
        self.agent = updated_agent
        await self.send_session()

    async def _handle_update_memory_entry(self, _msg_type: str, msg: dict[str, Any]) -> None:
        updated_agent = self._require_idle_agent_for_memory()
        entry_id, text = msg.get("id"), msg.get("text")
        if not isinstance(entry_id, str) or not isinstance(text, str):
            raise ValueError("请提供有效的记忆条目。")
        update_memory_entry(updated_agent, entry_id, text)
        self.agent = updated_agent
        await self.send_session()

    async def _handle_delete_memory_entry(self, _msg_type: str, msg: dict[str, Any]) -> None:
        updated_agent = self._require_idle_agent_for_memory()
        entry_id = msg.get("id")
        if not isinstance(entry_id, str):
            raise ValueError("请提供有效的记忆条目。")
        delete_memory_entry(updated_agent, entry_id)
        self.agent = updated_agent
        await self.send_session()

    async def _handle_search_memory(self, _msg_type: str, msg: dict[str, Any]) -> None:
        if self.agent is None:
            raise ValueError("请先选择自建 Agent。")
        query = str(msg.get("query", ""))
        entries = load_memory_entries(self.ctx.library.load(self.agent.id))
        results = search_memory_entries(entries, query)
        await self.ws.send_json({
            "type": "memory_search_results",
            "agent_id": self.agent.id,
            "request_id": msg.get("request_id"),
            "query": query,
            "total": len(entries),
            "entries": results,
        })

    # -- Skill handlers --

    async def _handle_install_pool_skill(self, _msg_type: str, msg: dict[str, Any]) -> None:
        source = msg.get("source")
        if not isinstance(source, str):
            raise ValueError("请输入技能文件夹的完整路径。")
        copy_skill(Path(source.strip()), self.ctx.skill_pool, "技能池已有同名技能。")
        pool_skills = list_skills(self.ctx.skill_pool)
        await self.ws.send_json({
            "type": "skill_pool_updated",
            "skills": list(pool_skills),
            "descriptions": skill_descriptions(pool_skills),
        })

    async def _handle_update_pool_skill(self, _msg_type: str, msg: dict[str, Any]) -> None:
        name = msg.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("请选择要更新的技能。")
        builtins = self._builtin_skills()
        source = builtins.get(name)
        if source is None:
            raise ValueError("只有内置技能支持自动同步更新。")
        replace_skill(source, self.ctx.skill_pool, name)
        await self.send_session()

    async def _handle_agent_skill(self, msg_type: str, msg: dict[str, Any]) -> None:
        if self.agent is None:
            raise ValueError("请先选择自建 Agent。")
        name = msg.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("请选择一个技能。")
        if msg_type == "remove_agent_skill":
            self.agent.remove_skill(name)
        elif msg_type == "update_agent_skill":
            agent_skills = self.agent.skills()
            local_path = agent_skills.get(name)
            if local_path is None:
                raise ValueError("此 Agent 没有该技能。")
            pool_skills = list_skills(self.ctx.skill_pool)
            builtins = self._builtin_skills()
            pool_match = next((p for k, p in pool_skills.items() if k.casefold() == name.casefold()), None)
            builtin_match = next((p for k, p in builtins.items() if k.casefold() == name.casefold()), None)
            local_hash = skill_digest(local_path)
            if pool_match is not None and skill_digest(pool_match) != local_hash:
                self.agent.update_skill(pool_match, name)
            elif builtin_match is not None:
                if pool_match is None or skill_digest(pool_match) != skill_digest(builtin_match):
                    replace_skill(builtin_match, self.ctx.skill_pool, builtin_match.name)
                self.agent.update_skill(builtin_match, name)
            elif pool_match is not None:
                self.agent.update_skill(pool_match, name)
            else:
                raise ValueError("技能池和内置技能中均找不到同名来源，无法更新。")
        else:
            source = list_skills(self.ctx.skill_pool).get(name)
            if source is None:
                raise ValueError("请从技能池选择一个已安装的技能。")
            self.agent.import_skill(source)
        await self.send_session()

    async def _handle_open_skill_directory(self, _msg_type: str, msg: dict[str, Any]) -> None:
        target = msg.get("target")
        if target == "pool":
            folder = self.ctx.skill_pool
            if folder.resolve() != self.ctx.storage_root.resolve() / "skill-pool":
                raise ValueError("技能池目录已被重定向。")
            folder.mkdir(exist_ok=True)
        elif target == "storage":
            folder = self.ctx.storage_root
            if folder.resolve() != folder:
                raise ValueError("数据目录已被重定向。")
            folder.mkdir(exist_ok=True)
        elif self.agent and target in ("agent", "agent_skills"):
            folder = self.agent.folder if target == "agent" else self.agent.folder / "skills"
            if folder.resolve() != folder or not self.agent.folder.is_dir():
                raise ValueError("Agent 存放目录已不可用。")
            if target == "agent_skills":
                folder.mkdir(exist_ok=True)
        else:
            raise ValueError("无法定位存放目录。")
        self.ctx.open_directory_fn(folder)
        await self.ws.send_json({"type": "skill_directory_opened"})

    # -- Unity handlers --

    async def _handle_open_unity_worklog(self, _msg_type: str, _msg: dict[str, Any]) -> None:
        if self.session.workspace is None or not self.session.workspace.is_dir():
            raise ValueError("请先在对话顶部应用 Unity 项目根目录。")
        folder = self.ctx.working_directory(self.session.workspace.resolve())
        log_path = folder / WORKLOG_FILENAME
        if not log_path.is_file():
            legacy_log = folder / LEGACY_WORKLOG_FILENAME
            if legacy_log.is_file():
                log_path = legacy_log
            else:
                raise ValueError(f"当前项目尚未生成 {WORKLOG_FILENAME}。完成一次代码或场景改动后会自动记录。")
        self.ctx.reveal_file_fn(log_path)
        await self.ws.send_json({"type": "unity_worklog_opened", "path": str(log_path)})

    async def _handle_check_unity_connection(self, _msg_type: str, _msg: dict[str, Any]) -> None:
        if os.name != "nt" or self.session.workspace is None:
            raise ValueError("请先在 Windows 上应用 Unity 项目根目录。")
        folder = self.ctx.working_directory(self.session.workspace.resolve())
        if UNITY_MCP_ID not in load_mcp_config(self.ctx.mcp_path):
            raise ValueError("Unity MCP 尚未添加。请先安装 Unity MCP。")
        grants = self.ctx.library.load(self.agent.id).mcp_tools.get(UNITY_MCP_ID, ()) if self.agent else ()
        if "unity_selection" not in grants:
            raise ValueError("当前 Agent 尚未授权读取 Unity。请选择自建 Agent，再启用 Unity 工具。")
        try:
            await self.ctx.check_unity_connection_fn(folder)
        except McpError as exc:
            raise ValueError(f"Unity 未连接。{exc}") from exc
        await self.ws.send_json({"type": "unity_connection_checked", "workspace": str(folder)})

    async def _handle_refresh_unity_assets(self, _msg_type: str, _msg: dict[str, Any]) -> None:
        if os.name != "nt" or self.session.workspace is None or not self.session.workspace.is_dir():
            raise ValueError("请先在 Windows 上应用 Unity 项目根目录。")
        folder = self.ctx.working_directory(self.session.workspace.resolve())
        if not unity_project_context(SafetyPolicy(folder, excluded_roots=self.ctx.private_roots())):
            raise ValueError("当前工作目录不是 Unity 项目根目录。")
        status = await asyncio.to_thread(self.ctx.refresh_unity_assets_fn, folder)
        await self.ws.send_json({
            "type": "unity_refreshed",
            "workspace": str(folder),
            "is_unity": True,
            "unity_version": unity_editor_version(folder),
            **status,
        })

    async def _handle_audit_unity_missing(self, _msg_type: str, msg: dict[str, Any]) -> None:
        if os.name != "nt" or self.session.workspace is None or not self.session.workspace.is_dir():
            raise ValueError("请先在 Windows 上应用 Unity 项目根目录。")
        folder = self.ctx.working_directory(self.session.workspace.resolve())
        if not unity_project_context(SafetyPolicy(folder, excluded_roots=self.ctx.private_roots())):
            raise ValueError("当前工作目录不是 Unity 项目根目录。")
        scope = msg.get("scope", "all")
        if scope not in {"scene", "prefabs", "all"}:
            raise ValueError("扫描范围仅支持 scene、prefabs 或 all。")
        report = await asyncio.to_thread(self.ctx.audit_unity_missing_fn, folder, scope)
        await self.ws.send_json({"type": "unity_audit_result", "workspace": str(folder), "scope": scope, **report})

    async def _handle_find_unity_references(self, _msg_type: str, msg: dict[str, Any]) -> None:
        if self.session.workspace is None or not self.session.workspace.is_dir():
            raise ValueError("请先应用 Unity 项目根目录。")
        folder = self.ctx.working_directory(self.session.workspace.resolve())
        if not unity_project_context(SafetyPolicy(folder, excluded_roots=self.ctx.private_roots())):
            raise ValueError("当前工作目录不是 Unity 项目根目录。")
        asset_path = msg.get("asset_path")
        if not isinstance(asset_path, str) or not asset_path.strip():
            raise ValueError("请输入以 Assets/ 开头的资源路径。")
        result = await asyncio.to_thread(self.ctx.find_unity_references_fn, folder, asset_path.strip())
        await self.ws.send_json({"type": "unity_references_result", "workspace": str(folder), **result})

    async def _handle_install_unity_plugin(self, _msg_type: str, msg: dict[str, Any]) -> None:
        if os.name != "nt":
            raise ValueError("Unity MCP 插件目前支持 Windows。")
        if self.session.id in self.ctx.active_sessions or not self.session_store.is_current(self.session):
            raise SessionConflict("会话正在使用或已更新，请稍后重新打开。")
        if self.session.workspace is None:
            raise ValueError("请先应用 Unity 项目根目录。")
        enable_tools = msg.get("enable_tools") is True
        if enable_tools and self.agent is None:
            raise ValueError("请先选择自建 Agent，再启用 Unity 工具。")
        folder = self.ctx.working_directory(self.session.workspace.resolve())
        installed = await asyncio.to_thread(
            install_unity_plugin, SafetyPolicy(folder, excluded_roots=self.ctx.private_roots()),
        )
        if enable_tools and self.agent is not None:
            updated = self.ctx.library.load(self.agent.id)
            connection = self.ctx.add_unity_connection(load_mcp_config(self.ctx.mcp_path))
            names = [tool.name for tool in connection.tools]
            if updated.mcp_tools.get(connection.id) != names:
                updated.mcp_tools[connection.id] = names
                updated.write_text("agent.json", updated.model_dump_json(indent=2))
            self.agent = updated
        await self.ws.send_json({
            "type": "unity_plugin_installed", "installed": installed, "tools_enabled": enable_tools,
        })

    # -- Blender handlers --

    async def _handle_blender_status(self) -> None:
        plugin = await asyncio.to_thread(blender_plugin_status)
        live = await asyncio.to_thread(self.ctx.probe_blender_status_fn)
        await self.ws.send_json({
            "type": "blender_status",
            "plugin": plugin,
            **live,
        })

    async def _handle_check_blender_connection(self, _msg_type: str, _msg: dict[str, Any]) -> None:
        if BLENDER_MCP_ID not in load_mcp_config(self.ctx.mcp_path):
            raise ValueError("Blender MCP 尚未添加。请先安装 Blender 插件或在「设置 → MCP」添加 Blender。")
        grants = self.ctx.library.load(self.agent.id).mcp_tools.get(BLENDER_MCP_ID, ()) if self.agent else ()
        if not grants:
            raise ValueError("当前 Agent 尚未授权 Blender 工具。请选择自建 Agent，再启用 Blender 工具。")
        try:
            info = await self.ctx.check_blender_connection_fn(self.session.workspace)
        except McpError as exc:
            raise ValueError(f"Blender 未连接。{exc}") from exc
        await self.ws.send_json({"type": "blender_connection_checked", **info})

    async def _handle_audit_blender_mesh(self, _msg_type: str, msg: dict[str, Any]) -> None:
        raw_max = msg.get("max_triangles", 50_000)
        try:
            max_triangles = max(100, int(raw_max))
        except (TypeError, ValueError):
            max_triangles = 50_000
        report = await asyncio.to_thread(self.ctx.audit_blender_mesh_fn, max_triangles)
        await self.ws.send_json({"type": "blender_audit_result", **report})

    async def _handle_install_blender_plugin(self, _msg_type: str, msg: dict[str, Any]) -> None:
        custom_exe = str(msg.get("custom_exe") or "").strip() or None
        enable_tools = msg.get("enable_tools") is True
        if enable_tools and self.agent is None:
            raise ValueError("请先选择自建 Agent，再启用 Blender 工具。")
        result = await asyncio.to_thread(install_blender_plugin, custom_exe)
        configs = load_mcp_config(self.ctx.mcp_path)
        connection = self.ctx.add_blender_connection(configs)
        if enable_tools and self.agent is not None:
            updated = self.ctx.library.load(self.agent.id)
            names = [tool.name for tool in connection.tools]
            if updated.mcp_tools.get(connection.id) != names:
                updated.mcp_tools[connection.id] = names
                updated.write_text("agent.json", updated.model_dump_json(indent=2))
            self.agent = updated
        plugin = await asyncio.to_thread(blender_plugin_status, custom_exe)
        await self.ws.send_json({
            "type": "blender_plugin_installed",
            **result,
            "plugin": plugin,
            "tools_enabled": enable_tools,
        })
        if enable_tools and self.agent is not None:
            await self.send_session()

    async def _handle_launch_blender(self, _msg_type: str, msg: dict[str, Any]) -> None:
        custom_exe = str(msg.get("custom_exe") or "").strip() or None
        result = await asyncio.to_thread(launch_blender, custom_exe)
        await self.ws.send_json({"type": "blender_launched", **result})

    # -- Workspace & Run handlers --

    async def _handle_set_workspace(self, _msg_type: str, msg: dict[str, Any]) -> None:
        if self.session.id in self.ctx.active_sessions:
            raise SessionConflict("会话正在使用，请等待任务完成。")
        raw = msg.get("workspace")
        folder = None if raw == "" else self.ctx.working_directory(self.ctx.checked_directory(raw))
        if self.session.checkpoint and folder != self.session.workspace:
            raise ValueError("请先继续当前任务，或新建会话后再更换工作目录。")
        if folder is not None and "alias" in msg and isinstance(msg.get("alias"), str):
            self.ctx.store.set_workspace_alias(folder, msg["alias"])
        updated = self.session.model_copy(update={"workspace": folder})
        self.session = self.session_store.save(updated) if updated.revision else updated
        self.auto_approve = False
        await self.send_session()

    async def _handle_rename_workspace(self, _msg_type: str, msg: dict[str, Any]) -> None:
        raw_ws = msg.get("workspace")
        if not isinstance(raw_ws, str) or not raw_ws.strip():
            raise ValueError("请指定要重命名的项目目录。")
        alias = msg.get("alias")
        if not isinstance(alias, str):
            alias = ""
        self.ctx.store.set_workspace_alias(raw_ws.strip(), alias)
        await self.send_session()

    async def _handle_open_workspace_folder(self, _msg_type: str, msg: dict[str, Any]) -> None:
        raw_ws = msg.get("workspace")
        if not isinstance(raw_ws, str) or not raw_ws.strip():
            raise ValueError("请指定要打开的项目目录。")
        folder = self.ctx.working_directory(self.ctx.checked_directory(raw_ws.strip()))
        self.ctx.open_directory_fn(folder)
        await self.ws.send_json({"type": "workspace_folder_opened"})

    async def _handle_user_message_or_resume(self, msg_type: str, msg: dict[str, Any]) -> None:
        resuming = msg_type == "resume_run"
        user_text = None if resuming else str(msg.get("text", "")).strip()
        attachments = [] if resuming else await asyncio.to_thread(
            parse_attachments, msg.get("attachments", []),
        )
        if not resuming and not user_text and not attachments:
            return
        if resuming and self.session.checkpoint is None:
            raise ValueError("当前会话没有可继续的任务。")
        if self.session.id in self.ctx.active_sessions or not self.session_store.is_current(self.session):
            raise SessionConflict("会话正在使用或已更新，请稍后重新打开。")
        if not self.session.model.strip():
            raise ValueError("当前未配置模型，请先前往「设置 → 模型」添加并应用模型。")
        profile = next((item for item in self.ctx.store.profiles() if item.id == self.session.profile_id), None)
        vision_enabled = profile_supports_images(self.session, profile)
        if resuming:
            last_user = next((message for message in reversed(self.session.messages) if message.role == "user"), None)
            task_attachments = last_user.attachments if last_user else []
        else:
            task_attachments = attachments
        if not vision_enabled and any(part.is_image for part in task_attachments):
            raise ValueError("当前任务含有图片，请使用已通过「测试识图」的模型。")
        if self.agent:
            self.agent = self.ctx.library.load(self.agent.id)
        if resuming:
            attached_skills: dict[str, str] = {}
            for name in self.session.checkpoint.skills:
                if self.agent and name in self.agent.skills():
                    attached_skills.update(load_attached_skills(self.agent, [name]))
            self.auto_approve = False
        else:
            attached_skills = load_attached_skills(self.agent, msg.get("skills", []))
        folder = workspace_from_message(user_text) if user_text and self.session.workspace is None else None
        if folder is not None:
            self.session = self.session.model_copy(update={"workspace": self.ctx.working_directory(folder)})
            self.auto_approve = False
        self.ctx.active_sessions.add(self.session.id)
        run = DesktopRun(
            self.session, self.session_store, self.agent, self.auto_approve,
            transcript=[dict(event) for event in self.session.transcript],
            full_auto=self.full_auto,
        )
        self.runs[self.session.id] = run
        run.task = asyncio.create_task(
            self.run_turn(
                run, user_text, workspace_changed=folder is not None, attached_skills=attached_skills,
                attachments=attachments, vision_enabled=vision_enabled,
                announce_checkpoint=msg.get("checkpoint_updates") is True,
            )
        )

    # -- Permissions & Profile handlers --

    async def _handle_update_permissions(self, _msg_type: str, msg: dict[str, Any]) -> None:
        if self.agent:
            raise ValueError("请在 Agent 配置中修改此 Agent 的权限。")
        self.auto_approve = msg.get("auto_approve") is True
        await self.ws.send_json({"type": "permissions_updated", "auto_approve": self.auto_approve})

    async def _handle_set_full_auto(self, _msg_type: str, msg: dict[str, Any]) -> None:
        enabled = msg.get("enabled") is True
        self.full_auto = enabled
        self.ctx.store.save_full_auto(enabled)
        live = self.runs.get(self.session.id)
        if live is not None:
            live.full_auto = enabled
            if enabled and live.decision is not None and not live.decision.done():
                live.approval = None
                live.decision.set_result(True)
        await self.ws.send_json({
            "type": "full_auto_updated",
            "full_auto": self.full_auto,
            "conversation_id": self.session.id,
        })

    async def _handle_delete_profile(self, _msg_type: str, msg: dict[str, Any]) -> None:
        if self.session.id in self.ctx.active_sessions:
            raise SessionConflict("会话正在使用，请等待任务完成。")
        profile_id = str(msg.get("profile_id", "")).strip()
        if not profile_id:
            raise ValueError("请选择要删除的模型配置。")
        self.ctx.store.delete_profile(profile_id)
        for agent_id in list(self.ctx.library.locations()):
            try:
                item = self.ctx.library.load(agent_id)
            except (OSError, ValueError):
                continue
            if item.default_profile_id == profile_id:
                cleared = item.model_copy(update={"default_profile_id": None, "default_model": ""})
                cleared.write_text("agent.json", cleared.model_dump_json(indent=2))
                if self.agent and self.agent.id == agent_id:
                    self.agent = cleared
        if not self.session.revision and self.session.profile_id == profile_id:
            self.session = self.ctx.new_session(agent=self.agent)
        await self.send_session()

    async def _handle_config_or_profile(self, msg_type: str, msg: dict[str, Any]) -> None:
        if self.session.id in self.ctx.active_sessions:
            raise SessionConflict("会话正在使用，请等待任务完成。")
        new_workspace = (
            self.ctx.working_directory(self.ctx.checked_directory(msg["workspace"]))
            if msg.get("workspace") else self.session.workspace
        )
        workspace_changed = new_workspace != self.session.workspace
        if self.session.checkpoint and workspace_changed:
            raise ValueError("请先继续当前任务，或新建会话后再更换工作目录。")
        current = self.ctx.new_session(agent=self.agent) if workspace_changed else self.session
        profile = None
        if msg_type != "update_config":
            profile_id = msg.get("profile_id")
            existing = self.ctx.store.profile(str(profile_id)) if profile_id else None
            if (profile_id or msg_type == "select_profile") and existing is None:
                raise ValueError("找不到这套模型配置。")
            if msg_type == "save_profile":
                connection, entered_key = self.ctx.model_connection(msg)
                profile_fields: dict[str, Any] = {
                    **connection.model_dump(),
                    "name": msg.get("name", ""),
                    "model": msg.get("model", ""),
                }
                if entered_key:
                    profile_fields["encrypted_key"] = encrypt_key(entered_key)
                if "models" in msg:
                    profile_fields["models"] = msg["models"]
                if existing:
                    profile_fields["id"] = existing.id
                profile_fields["model_reasoning"] = msg.get(
                    "model_reasoning", existing.model_reasoning if existing else {},
                )
                if "model_context_budgets" in msg:
                    raw_budgets = msg.get("model_context_budgets")
                    if not isinstance(raw_budgets, dict):
                        raise ValueError("上下文预算格式无效。")
                    parsed_budgets: dict[str, int] = {}
                    for m_name, raw_val in raw_budgets.items():
                        if raw_val in (None, ""):
                            continue
                        try:
                            val = int(raw_val)
                        except (TypeError, ValueError) as exc:
                            raise ValueError("上下文预算请输入整数 Token 数。") from exc
                        parsed_budgets[str(m_name)] = val
                    profile_fields["model_context_budgets"] = parsed_budgets
                elif existing:
                    profile_fields["model_context_budgets"] = existing.model_context_budgets
                profile = ModelProfile.model_validate(profile_fields)
                proofs = msg.get("vision_proofs")
                if isinstance(proofs, dict):
                    profile.vision_models = [
                        model for model in profile.models
                        if isinstance(proof := proofs.get(model), str)
                        and proof.isascii()
                        and hmac.compare_digest(
                            proof, self.ctx.vision_proof(connection, entered_key, str(profile_id or ""), model)
                        )
                    ]
            else:
                profile = existing
            selected_model = msg.get("model") if msg_type == "select_profile" else None
            settings = profile.settings(selected_model)
            if msg_type == "select_profile" and "reasoning_effort" in msg:
                raw_effort = msg.get("reasoning_effort")
                effort = None if raw_effort in (None, "") else REASONING_EFFORT.validate_python(raw_effort)
                target_model = settings["model"]
                opts = reasoning_effort_options(profile.provider, target_model)
                if effort is not None and opts and effort not in opts:
                    raise ValueError(f"当前模型不支持思考强度「{effort}」。")
                new_reasoning = dict(profile.model_reasoning)
                if effort is None:
                    new_reasoning.pop(target_model, None)
                else:
                    new_reasoning[target_model] = effort
                profile = profile.model_copy(update={"model_reasoning": new_reasoning})
                settings["reasoning_effort"] = effort
        else:
            provider = str(msg.get("provider", self.session.provider)).strip().lower()
            model = str(msg.get("model", self.session.model)).strip()
            if provider not in SUPPORTED_PROVIDERS:
                raise ValueError("请选择支持的模型服务商。")
            if not model:
                raise ValueError("请输入模型名称。")
            settings = {
                "provider": provider, "model": model, "base_url": "",
                "api_key_env": "", "encrypted_key": "", "reasoning_effort": None, "context_budget": None,
            }
        updated = current.model_copy(update={
            "workspace": new_workspace,
            "profile_id": profile.id if profile else None,
            **settings,
        })
        saved_profile = profile if (
            msg_type == "save_profile" or (msg_type == "select_profile" and "reasoning_effort" in msg)
        ) else None
        if self.agent:
            if saved_profile:
                self.ctx.store.configure(
                    updated.model_copy(update={"revision": 0}), profile=saved_profile, update_default=False
                )
            self.session = self.session_store.save(updated) if updated.revision else updated
        else:
            self.session = self.ctx.store.configure(
                updated, profile=saved_profile,
                make_default=msg_type == "update_config" or msg.get("make_default") is True,
            )
        if "auto_approve" in msg:
            self.auto_approve = msg["auto_approve"] is True
        elif workspace_changed or msg_type == "select_profile":
            self.auto_approve = False
        await self.send_session(show_history=workspace_changed, config_applied=True)

    async def _handle_set_reasoning_effort(self, _msg_type: str, msg: dict[str, Any]) -> None:
        if self.runs.get(self.session.id):
            raise ValueError("当前对话正在运行，请等待本轮完成后再切换思考强度。")
        raw = msg.get("reasoning_effort")
        effort = None if raw in (None, "") else REASONING_EFFORT.validate_python(raw)
        options = reasoning_effort_options(self.session.provider, self.session.model)
        if effort is not None and options and effort not in options:
            raise ValueError(f"当前模型不支持思考强度「{effort}」。")
        updated = self.session.model_copy(update={"reasoning_effort": effort})
        if self.session.profile_id:
            profile = self.ctx.store.profile(self.session.profile_id)
            if profile and self.session.model in profile.models:
                new_reasoning = dict(profile.model_reasoning)
                if effort is None:
                    new_reasoning.pop(self.session.model, None)
                else:
                    new_reasoning[self.session.model] = effort
                updated_profile = profile.model_copy(update={"model_reasoning": new_reasoning})
                self.ctx.store.configure(
                    updated.model_copy(update={"revision": 0}),
                    profile=updated_profile,
                    update_default=False,
                )
        self.session = self.session_store.save(updated) if updated.revision else updated
        await self.send_session(show_history=False)
