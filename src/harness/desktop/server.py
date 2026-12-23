from __future__ import annotations

import secrets
import shutil
from pathlib import Path
from typing import Callable

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket

from harness import __version__
from harness.core.loop import AgentLoop, ApprovalCallback
from harness.core.provider import create_provider
from harness.desktop.agents import Agent, AgentLibrary, copy_skill
from harness.desktop.http_routes import register_http_routes
from harness.desktop.model_checks import check_model
from harness.desktop.runtime import (
    BUILTIN_BLENDER_SKILL,
    BUILTIN_SKILLS,
    BUILTIN_SUPPORT_SKILL,
    BUILTIN_UNITY_SKILL,
    MARKDOWN,
    STATIC_DIR,
    DesktopContext,
    DesktopRun,
    build_session_loop as _build_session_loop,
    display_api_base_url,
    display_transcript,
    highlight_code,
    load_attached_skills,
    open_directory,
    open_file,
    parse_attachments,
    profile_is_current,
    profile_supports_images,
    reveal_file,
)
from harness.desktop.sessions import Session, SessionStore
from harness.desktop.updater import DesktopUpdater
from harness.desktop.blender_mcp import (
    audit_blender_mesh,
    check_blender_connection,
    probe_blender_status,
)
from harness.desktop.unity_mcp import (
    audit_unity_missing,
    check_unity_connection,
    find_unity_references,
    probe_unity_status,
    refresh_unity_assets,
)
from harness.desktop.ws_handler import DesktopWebSocketSession
from harness.storage import LEGACY_DATA_DIRECTORY_NAME, LEGACY_DATA_DIRECTORY_NAMES, data_directory
from harness.tools.fs import FileVersion

__all__ = [
    "BUILTIN_BLENDER_SKILL",
    "BUILTIN_SKILLS",
    "BUILTIN_SUPPORT_SKILL",
    "BUILTIN_UNITY_SKILL",
    "MARKDOWN",
    "STATIC_DIR",
    "DesktopContext",
    "DesktopRun",
    "audit_blender_mesh",
    "audit_unity_missing",
    "build_session_loop",
    "check_blender_connection",
    "check_model",
    "check_unity_connection",
    "create_app",
    "create_provider",
    "display_api_base_url",
    "display_transcript",
    "find_unity_references",
    "highlight_code",
    "load_attached_skills",
    "open_directory",
    "open_file",
    "parse_attachments",
    "probe_blender_status",
    "profile_is_current",
    "profile_supports_images",
    "probe_unity_status",
    "refresh_unity_assets",
    "reveal_file",
]


def build_session_loop(
    session: Session, auto_approve: bool, approval_callback: ApprovalCallback,
    *, data_dir: Path, agent: Agent | None, private_roots: tuple[Path, ...],
    attached_skills: dict[str, str] | None = None,
    record_write: Callable[[FileVersion, FileVersion], None] | None = None,
    record_image: Callable[..., dict] | None = None,
    session_title: str | None = None,
) -> AgentLoop:
    return _build_session_loop(
        session, auto_approve, approval_callback,
        data_dir=data_dir, agent=agent, private_roots=private_roots,
        attached_skills=attached_skills, record_write=record_write,
        record_image=record_image,
        session_title=session_title,
        provider_factory=lambda **kwargs: create_provider(**kwargs),
    )


def create_app(
    default_workspace: Path | None = None,
    default_provider: str | None = None,
    default_model: str | None = None,
) -> FastAPI:
    workspace = (default_workspace or Path.cwd()).resolve()
    workspace_env = workspace / ".env"
    if workspace_env.is_file():
        load_dotenv(workspace_env)
    else:
        load_dotenv()
    storage_root = data_directory(workspace)
    skill_pool = storage_root / "skill-pool"
    for builtin_skill in BUILTIN_SKILLS:
        destination = skill_pool / builtin_skill.name
        if not destination.exists() and not destination.is_symlink():
            try:
                copy_skill(builtin_skill, skill_pool, "技能池已有同名技能。")
            except ValueError:
                if not destination.exists() and not destination.is_symlink():
                    raise
    # Remove unmodified legacy built-in support skill folder so the skill pool doesn't show duplicates
    legacy_support = skill_pool / "harnesswk-support"
    if legacy_support.is_dir() and not legacy_support.is_symlink() and (skill_pool / BUILTIN_SUPPORT_SKILL.name).is_dir():
        try:
            legacy_md = (legacy_support / "SKILL.md").read_text(encoding="utf-8", errors="ignore")
            if "name: harnesswk-support" in legacy_md and "产品客服" in legacy_md:
                shutil.rmtree(legacy_support, ignore_errors=True)
        except OSError:
            pass
    legacy_root = workspace / LEGACY_DATA_DIRECTORY_NAME
    legacy_roots = tuple(workspace / name for name in LEGACY_DATA_DIRECTORY_NAMES)
    store = SessionStore(storage_root / "sessions.sqlite3")
    store.initialize()
    agent_parent = store.path.parent / "agents"
    agent_parent.mkdir(exist_ok=True)
    library = AgentLibrary(store.path)
    relocation_candidates = [
        *legacy_roots,
        workspace.parent / "HarnessWK" / ".harnesswk",
        workspace.parent / "HarnessWK" / ".gamedevharness",
    ]
    for previous_root in relocation_candidates:
        library.relocate(previous_root)

    ctx = DesktopContext(
        workspace=workspace,
        storage_root=storage_root,
        legacy_root=legacy_root,
        legacy_roots=legacy_roots,
        skill_pool=skill_pool,
        store=store,
        agent_parent=agent_parent,
        library=library,
        active_sessions=set(),
        vision_proof_key=secrets.token_bytes(),
        mcp_path=storage_root / "mcp.json",
        default_provider=default_provider,
        default_model=default_model,
        provider_factory=lambda **kwargs: create_provider(**kwargs),
        check_model_fn=lambda *args, **kwargs: check_model(*args, **kwargs),
        open_directory_fn=lambda path: open_directory(path),
        open_file_fn=lambda path: open_file(path),
        reveal_file_fn=lambda path: reveal_file(path),
        check_unity_connection_fn=lambda folder: check_unity_connection(folder),
        probe_unity_status_fn=lambda folder: probe_unity_status(folder),
        audit_unity_missing_fn=lambda folder, scope="all": (
            audit_unity_missing(folder) if scope == "all" else audit_unity_missing(folder, scope=scope)
        ),
        refresh_unity_assets_fn=lambda folder: refresh_unity_assets(folder),
        find_unity_references_fn=lambda folder, asset_path: find_unity_references(folder, asset_path),
        check_blender_connection_fn=lambda folder=None: check_blender_connection(folder),
        probe_blender_status_fn=lambda: probe_blender_status(),
        audit_blender_mesh_fn=lambda max_triangles=50_000: audit_blender_mesh(max_triangles=max_triangles),
        updater=DesktopUpdater(storage_root=storage_root),
    )

    app = FastAPI(title="GameDevHarness Desktop API", version=__version__)
    app.state.updater = ctx.updater
    register_http_routes(app, ctx)

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await DesktopWebSocketSession(ws, ctx).serve()

    return app
