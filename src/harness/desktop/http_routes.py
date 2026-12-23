from __future__ import annotations

import json
import os
import re
import sqlite3
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from harness.core.provider import OPENAI_COMPATIBLE_PROVIDERS
from harness.desktop.model_catalog import fetch_model_ids
from harness.desktop.runtime import (
    REASONING_EFFORT,
    STATIC_DIR,
    DesktopContext,
    is_blocked_open_file,
    resolve_chat_link_target,
    valid_local_origin,
)
from harness.desktop.blender_mcp import BLENDER_MCP_ID, blender_connection
from harness.desktop.sessions import AppearancePreferences
from harness.desktop.unity_mcp import UNITY_MCP_ID, unity_connection
from harness.mcp.client import McpError
from harness.mcp.config import McpConnection, McpServerConfig, load_mcp_config, save_mcp_config
from harness.mcp.tools import discover_tools


def register_http_routes(app: FastAPI, ctx: DesktopContext) -> None:
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.middleware("http")
    async def no_cache_ui(request: Request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    async def health() -> JSONResponse:
        initial = ctx.new_session()
        return JSONResponse({
            "status": "ok",
            "workspace": str(ctx.workspace),
            "provider": initial.provider,
            "model": initial.model,
        })

    @app.post("/api/mcp")
    async def configure_mcp(request: Request, payload: dict[str, Any]) -> JSONResponse:
        if request.url.hostname not in {"127.0.0.1", "localhost", "::1"} or not valid_local_origin(request):
            return JSONResponse({"error": "此操作仅限本地 GameDevHarness 界面。"}, status_code=403)
        try:
            configs = load_mcp_config(ctx.mcp_path)
            action = payload.get("action")
            connection_id = payload.get("id")
            if connection_id is not None and (not isinstance(connection_id, str) or connection_id not in configs):
                raise ValueError("找不到这个 MCP 连接，请刷新列表。")
            existing = configs.get(connection_id)
            if action == "list":
                pass
            elif action == "add_unity" and os.name == "nt":
                ctx.add_unity_connection(configs)
            elif action == "add_blender":
                ctx.add_blender_connection(configs)
            elif action == "save":
                if connection_id == UNITY_MCP_ID:
                    raise ValueError("Unity MCP 使用内置连接。")
                if connection_id == BLENDER_MCP_ID:
                    raise ValueError("Blender MCP 使用内置连接。")
                settings = McpConnection.model_validate(payload.get("connection"))
                if any(
                    item.id != connection_id and item.name.casefold() == settings.name.casefold()
                    for item in configs.values()
                ):
                    raise ValueError("已有同名 MCP 连接。")
                # Keep grants for cosmetic edits. A changed destination needs fresh tool selections.
                cosmetic = {"name", "timeout_seconds"}
                same_target = existing and (
                    existing.model_dump(exclude=cosmetic | {"id", "tools", "server_name"})
                    == settings.model_dump(exclude=cosmetic)
                )
                if existing and same_target:
                    config = existing.model_copy(update=settings.model_dump())
                else:
                    config = McpServerConfig(**settings.model_dump())
                    if existing:
                        del configs[existing.id]
                configs[config.id] = config
                save_mcp_config(ctx.mcp_path, configs)
            elif action == "delete" and existing:
                del configs[existing.id]
                save_mcp_config(ctx.mcp_path, configs)
            elif action == "test" and existing:
                if connection_id == UNITY_MCP_ID:
                    await discover_tools(unity_connection())
                elif connection_id == BLENDER_MCP_ID:
                    await discover_tools(blender_connection())
                else:
                    server_name, tools = await discover_tools(existing)
                    configs = load_mcp_config(ctx.mcp_path)
                    if configs.get(existing.id) != existing:
                        raise ValueError("测试期间连接配置已更改，请重新测试。")
                    updated = McpServerConfig.model_validate({
                        **existing.model_dump(), "server_name": server_name, "tools": tools,
                    })
                    configs[existing.id] = updated
                    save_mcp_config(ctx.mcp_path, configs)
            else:
                raise ValueError("无效的 MCP 操作。")
            if UNITY_MCP_ID in configs:
                configs[UNITY_MCP_ID] = unity_connection()
            if BLENDER_MCP_ID in configs:
                configs[BLENDER_MCP_ID] = blender_connection()
            return JSONResponse({
                "connections": [config.model_dump() for config in configs.values()],
                "config_path": str(ctx.mcp_path),
                "unity_available": os.name == "nt",
                "unity_id": UNITY_MCP_ID,
                "blender_available": True,
                "blender_id": BLENDER_MCP_ID,
            })
        except ValidationError as exc:
            error = exc.errors(include_input=False)[0]["msg"].removeprefix("Value error, ")
        except (ValueError, McpError, TimeoutError) as exc:
            error = str(exc) or "MCP 连接超时。"
        except OSError:
            error = "无法读取或保存 MCP 配置。"
        return JSONResponse({"error": error}, status_code=400)

    @app.get("/api/appearance")
    def get_appearance() -> AppearancePreferences:
        return ctx.store.appearance()

    @app.put("/api/appearance", response_model=None)
    def put_appearance(request: Request, preferences: AppearancePreferences) -> AppearancePreferences | JSONResponse:
        if not valid_local_origin(request):
            return JSONResponse({"error": "请求来源无效。"}, status_code=403)
        ctx.store.save_appearance(preferences)
        return preferences

    @app.post("/api/models")
    async def list_models(request: Request, payload: dict[str, Any]) -> JSONResponse:
        if not valid_local_origin(request):
            return JSONResponse({"error": "请求来源无效。"}, status_code=403)
        try:
            connection, key = ctx.model_connection(payload)
            return JSONResponse({"models": await fetch_model_ids(connection, key)})
        except ValidationError as exc:
            message = exc.errors(include_input=False)[0]["msg"].removeprefix("Value error, ")
        except httpx.HTTPStatusError as exc:
            message = f"获取失败（HTTP {exc.response.status_code}），请检查接口地址和密钥。"
        except (httpx.TimeoutException, TimeoutError):
            message = "获取模型列表超时，请检查接口是否可访问。"
        except (httpx.HTTPError, sqlite3.Error):
            message = "无法获取模型列表，请检查接口地址和网络。"
        except json.JSONDecodeError:
            message = "服务端返回了无法识别的模型列表。"
        except ValueError as exc:
            message = str(exc)
        return JSONResponse({"error": message}, status_code=400)

    @app.post("/api/models/check")
    async def model_check(request: Request, payload: dict[str, Any]) -> JSONResponse:
        if not valid_local_origin(request):
            return JSONResponse({"error": "请求来源无效。"}, status_code=403)
        model = payload.get("model")
        kind = payload.get("kind")
        if not isinstance(model, str) or not model.strip():
            return JSONResponse({"error": "请填写模型名称。"}, status_code=400)
        if kind not in ("connectivity", "vision"):
            return JSONResponse({"error": "无效的测试类型。"}, status_code=400)
        try:
            connection, key = ctx.model_connection(payload)
            model = model.strip()
            effort = REASONING_EFFORT.validate_python(payload.get("reasoning_effort"))
            result = await ctx.check_model_fn(
                connection, model, vision=kind == "vision", entered_key=key,
                reasoning_effort=effort,
            )
            if kind == "vision":
                profile_id = str(payload.get("profile_id") or "")
                saved = not key and bool(profile_id) and ctx.store.record_vision_check(
                    profile_id, connection, model, result["passed"]
                )
                result["vision_saved"] = saved
                if result["passed"] and not saved:
                    result["vision_proof"] = ctx.vision_proof(connection, key, profile_id, model)
            return JSONResponse(result)
        except ValidationError as exc:
            message = exc.errors(include_input=False)[0]["msg"].removeprefix("Value error, ")
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            hint = {
                401: "请检查 API 密钥。",
                403: "请检查 API 密钥及模型权限。",
                404: "请检查接口地址和模型名称。",
                429: "请检查服务商的请求频率或额度限制。",
            }.get(status, "请检查接口地址和模型配置。")
            message = f"服务商拒绝了请求（HTTP {status}）。{hint}"
        except (httpx.TimeoutException, TimeoutError):
            return JSONResponse({"error": "测试超时，请检查接口是否可访问。"}, status_code=504)
        except (httpx.HTTPError, httpx.InvalidURL, sqlite3.Error):
            message = "无法完成测试，请检查接口地址和网络。"
        except (json.JSONDecodeError, UnicodeDecodeError):
            message = "服务端返回了无法识别的响应。"
        except ValueError as exc:
            message = str(exc)
        return JSONResponse({"error": message}, status_code=400)

    def _is_local_request(request: Request, *, require_origin: bool = False) -> bool:
        if request.url.hostname not in {"127.0.0.1", "localhost", "::1"}:
            return False
        if require_origin and not valid_local_origin(request):
            return False
        return True

    _MEDIA_FILE_RE = re.compile(r"^[0-9a-f]{32}\.(png|jpg|jpeg|webp|gif)$")
    _MEDIA_MIME = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }

    @app.get("/api/media/{filename}", response_model=None)
    async def get_media(request: Request, filename: str, agent: str = "") -> FileResponse | JSONResponse:
        if not _is_local_request(request):
            return JSONResponse({"error": "此操作仅限本地 GameDevHarness 界面。"}, status_code=403)
        if not _MEDIA_FILE_RE.fullmatch(filename):
            return JSONResponse({"error": "无效的媒体文件名。"}, status_code=400)
        if agent:
            try:
                loaded = ctx.library.load(agent)
            except (OSError, ValueError):
                return JSONResponse({"error": "找不到媒体资源。"}, status_code=404)
            media_root = (loaded.folder / "media").resolve()
        else:
            media_root = (ctx.storage_root / "media").resolve()
        target = (media_root / filename).resolve()
        if not target.is_relative_to(media_root) or not target.is_file():
            return JSONResponse({"error": "找不到媒体资源。"}, status_code=404)
        return FileResponse(
            target,
            media_type=_MEDIA_MIME.get(target.suffix.lower(), "application/octet-stream"),
            headers={"Cache-Control": "private, max-age=86400"},
        )

    @app.post("/api/chat/link")
    async def handle_chat_link(request: Request, payload: dict[str, Any]) -> JSONResponse:
        if not _is_local_request(request, require_origin=True):
            return JSONResponse({"error": "此操作仅限本地 GameDevHarness 界面。"}, status_code=403)
        action = str(payload.get("action") or "").strip().lower()
        href = str(payload.get("href") or "").strip()
        if action == "external":
            parsed = urlsplit(href)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                return JSONResponse({"error": "仅支持打开 HTTP 或 HTTPS 网页链接。"}, status_code=400)
            webbrowser.open(href)
            return JSONResponse({"ok": True})
        if action not in {"open", "reveal"}:
            return JSONResponse({"error": "无效的链接操作。"}, status_code=400)
        raw_workspace = str(payload.get("workspace") or "").strip()
        try:
            workspace = ctx.working_directory(Path(raw_workspace).resolve()) if raw_workspace else None
            target = resolve_chat_link_target(href, workspace, private_roots=ctx.private_roots())
            if action == "reveal":
                ctx.reveal_file_fn(target)
            elif target.is_dir():
                ctx.open_directory_fn(target)
            else:
                if is_blocked_open_file(target):
                    raise ValueError("出于安全限制，暂不支持直接运行脚本或可执行文件，请使用「打开文件目录」查看。")
                ctx.open_file_fn(target)
            return JSONResponse({"ok": True, "path": str(target)})
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        except OSError as exc:
            return JSONResponse({"error": f"无法打开目标：{exc}"}, status_code=400)

    @app.get("/api/update/check")
    async def check_update(request: Request) -> JSONResponse:
        if not _is_local_request(request):
            return JSONResponse({"error": "此操作仅限本地 GameDevHarness 界面。"}, status_code=403)
        if ctx.updater is None:
            return JSONResponse({"error": "更新模块未初始化。"}, status_code=500)
        try:
            info = await ctx.updater.check()
            return JSONResponse({**info, "status": ctx.updater.status()})
        except httpx.TimeoutException:
            return JSONResponse({"error": "连接 GitHub 超时，请检查网络或系统代理。"}, status_code=504)
        except httpx.HTTPStatusError as exc:
            return JSONResponse({"error": f"GitHub 接口返回 HTTP {exc.response.status_code}。"}, status_code=502)
        except httpx.HTTPError:
            return JSONResponse({"error": "无法连接 GitHub，请检查网络或系统代理。"}, status_code=502)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.get("/api/update/status")
    async def update_status(request: Request) -> JSONResponse:
        if not _is_local_request(request):
            return JSONResponse({"error": "此操作仅限本地 GameDevHarness 界面。"}, status_code=403)
        if ctx.updater is None:
            return JSONResponse({"error": "更新模块未初始化。"}, status_code=500)
        return JSONResponse(ctx.updater.status())

    @app.post("/api/update/start")
    async def start_update(request: Request) -> JSONResponse:
        if not _is_local_request(request, require_origin=True):
            return JSONResponse({"error": "此操作仅限本地 GameDevHarness 界面。"}, status_code=403)
        if ctx.updater is None:
            return JSONResponse({"error": "更新模块未初始化。"}, status_code=500)
        try:
            state = await ctx.updater.start_download(active_runs=len(ctx.active_sessions))
            return JSONResponse(state)
        except httpx.TimeoutException:
            return JSONResponse({"error": "连接 GitHub 超时，请检查网络或系统代理。"}, status_code=504)
        except httpx.HTTPError:
            return JSONResponse({"error": "无法连接 GitHub，请检查网络或系统代理。"}, status_code=502)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.post("/api/update/apply")
    async def apply_update(request: Request) -> JSONResponse:
        if not _is_local_request(request, require_origin=True):
            return JSONResponse({"error": "此操作仅限本地 GameDevHarness 界面。"}, status_code=403)
        if ctx.updater is None:
            return JSONResponse({"error": "更新模块未初始化。"}, status_code=500)
        try:
            state = ctx.updater.apply_and_schedule_exit(active_runs=len(ctx.active_sessions))
            return JSONResponse(state)
        except (ValueError, OSError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.post("/api/update/open-release")
    async def open_release_page(request: Request, payload: dict[str, Any]) -> JSONResponse:
        if not _is_local_request(request, require_origin=True):
            return JSONResponse({"error": "此操作仅限本地 GameDevHarness 界面。"}, status_code=403)
        raw_url = str(payload.get("url") or "").strip()
        parsed = urlsplit(raw_url)
        if parsed.scheme != "https" or (parsed.hostname or "").lower() != "github.com":
            return JSONResponse({"error": "无效的 GitHub 链接。"}, status_code=400)
        webbrowser.open(raw_url)
        return JSONResponse({"opened": True})
