"""Unity's built-in connection uses the same Agent grants as other MCP servers."""

from __future__ import annotations

import base64
import json
import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from harness.core.types import Attachment
from harness.mcp import unity_relay
from harness.mcp.client import McpClient, McpError
from harness.mcp.config import McpServerConfig, McpToolInfo
from harness.mcp.tools import McpArguments, tool_handler
from harness.tools.registry import ToolRegistry

UNITY_MCP_ID = "c8f16f04466d449b9f67f05d2a0a1ede"
UNITY_APPLY_TOOL = "unity_apply_edit"


def unity_connection() -> McpServerConfig:
    args = ["--unity-relay"] if getattr(sys, "frozen", False) else [str(Path(unity_relay.__file__).resolve())]
    return McpServerConfig(
        id=UNITY_MCP_ID, name=unity_relay.NAME, transport="stdio", command=sys.executable,
        args=args, server_name=unity_relay.NAME, timeout_seconds=45,
        tools=[McpToolInfo(name=name, description=description)
               for name, (description, _) in unity_relay.TOOLS.items()],
    )


async def check_unity_connection(workspace: Path) -> None:
    config = unity_connection().model_copy(update={"timeout_seconds": 8})
    client = McpClient(config, literal_args=(str(workspace.resolve()),))
    try:
        await client.connect()
        result = await client.call_tool(unity_relay.STATUS_REQUEST, {})
        if json.loads(result) != {"connected": True}:
            raise McpError("Unity MCP 返回了无法识别的检测结果。")
    finally:
        await client.aclose()


def probe_unity_status(workspace: Path) -> dict:
    """Fast, non-throwing live status probe over the Unity editor named pipe."""
    if os.name != "nt":
        return {"connected": False}
    project = workspace.resolve()
    try:
        data = unity_relay.exchange(project, unity_relay.LIVE_STATUS_REQUEST, {})
    except unity_relay.EditorReplyError as exc:
        if str(exc) != "Unknown Unity operation.":
            return {"connected": False}
        try:
            data = unity_relay.exchange(project, "unity_console", {"offset": 0})
        except (ValueError, OSError):
            return {"connected": False}
    except (ValueError, OSError):
        return {"connected": False}
    return {
        "connected": True,
        "compiling": bool(data.get("compiling")),
        "updating": bool(data.get("updating")),
        "playing": bool(data.get("playing")),
        "compilation_errors": int(data.get("compilation_errors") or 0),
        "compilation_warnings": int(data.get("compilation_warnings") or 0),
        "last_compilation": str(data.get("last_compilation") or "unknown"),
        "scene": str(data.get("scene") or ""),
    }


def audit_unity_missing(workspace: Path, *, scope: str = "all", max_results: int = 50) -> dict[str, Any]:
    """Direct pipe scan for Missing Scripts & broken ObjectReferences (0-token UI shortcut)."""
    if os.name != "nt":
        raise ValueError("Unity 扫描目前支持 Windows。")
    project = workspace.resolve()
    try:
        return unity_relay.exchange(project, "unity_audit_missing", {"scope": scope, "max_results": max_results})
    except unity_relay.EditorReplyError as exc:
        if str(exc) == "Unknown Unity operation.":
            raise ValueError("当前项目的 Unity 插件版本较旧，请先点击「更新 Unity MCP」并等待编译完成。") from exc
        raise ValueError(str(exc)) from exc


def refresh_unity_assets(workspace: Path) -> dict[str, Any]:
    """Trigger AssetDatabase.Refresh() directly over the Unity named pipe."""
    if os.name != "nt":
        raise ValueError("Unity 刷新目前支持 Windows。")
    project = workspace.resolve()
    try:
        data = unity_relay.exchange(project, "unity_refresh", {})
    except unity_relay.EditorReplyError as exc:
        if str(exc) == "Unknown Unity operation.":
            raise ValueError("当前项目的 Unity 插件版本较旧，请先点击「更新 Unity MCP」并等待编译完成。") from exc
        raise ValueError(str(exc)) from exc
    return {
        "connected": True,
        "compiling": bool(data.get("compiling")),
        "updating": bool(data.get("updating")),
        "playing": bool(data.get("playing")),
        "compilation_errors": int(data.get("compilation_errors") or 0),
        "compilation_warnings": int(data.get("compilation_warnings") or 0),
        "last_compilation": str(data.get("last_compilation") or "unknown"),
        "scene": str(data.get("scene") or ""),
    }


def find_unity_references(workspace: Path, asset_path: str, *, max_results: int = 50) -> dict[str, Any]:
    """Direct 0-token GUID reverse reference scan."""
    return unity_relay.find_asset_references(workspace.resolve(), asset_path, max_results=max_results)


class ApplyPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class UnityMcp:
    def __init__(self) -> None:
        self._previews: dict[str, str] = {}

    def approval_preview(self, arguments: dict) -> str | None:
        try:
            change = ApplyPreview.model_validate(arguments)
        except ValueError:
            return None
        return self._previews.get(change.preview_id)

    def discard(self, preview_id: str) -> None:
        self._previews.pop(preview_id, None)

    async def attach(
        self,
        registry: ToolRegistry,
        grants: list[str],
        cleanup: AsyncExitStack,
        workspace: Path | None,
        *,
        on_capture: Callable[[str, Attachment], None] | None = None,
        on_display_image: Callable[..., dict[str, Any]] | None = None,
        vision_enabled: bool = False,
        auto_apply_check: Callable[[], bool] | None = None,
    ) -> None:
        if os.name != "nt" or not grants:
            return
        client = McpClient(unity_connection(), literal_args=(str(workspace.resolve()),) if workspace else ())
        cleanup.push_async_callback(client.aclose)
        await client.connect()
        for name, (description, schema) in unity_relay.TOOLS.items():
            if name not in grants:
                continue
            if name == UNITY_APPLY_TOOL:
                @registry.register(name, description, ApplyPreview, "write", approval_source="Unity · 编辑审批")
                async def apply(args: ApplyPreview) -> str:
                    if self._previews.pop(args.preview_id, None) is None:
                        raise ValueError("请在当前任务重新生成 Unity 改动预览。")
                    try:
                        return await client.call_tool(UNITY_APPLY_TOOL, args.model_dump())
                    except McpError as exc:
                        raise McpError(f"{exc} 如果执行结果不明确，请先检查 Unity Inspector。") from exc
            elif name == "unity_playmode":
                registry.register(
                    name, description, McpArguments, "write",
                    input_schema=schema, approval_source="Unity · 播放控制",
                )(tool_handler(client, name))
            elif name == "unity_scene":
                registry.register(
                    name, description, McpArguments, "write",
                    input_schema=schema, approval_source="Unity · 场景管理",
                )(tool_handler(client, name))
            elif name == "unity_run_tests":
                registry.register(
                    name, description, McpArguments, "write",
                    input_schema=schema, approval_source="Unity · 单元测试",
                )(tool_handler(client, name))
            elif name == "unity_menu_item":
                registry.register(
                    name, description, McpArguments, "write",
                    input_schema=schema, approval_source="Unity · 菜单命令",
                )(tool_handler(client, name))
            elif name == "unity_capture_view":
                registry.register(name, description, McpArguments, input_schema=schema)(
                    self._capture_handler(
                        client,
                        workspace,
                        on_capture=on_capture,
                        on_display_image=on_display_image,
                        vision_enabled=vision_enabled,
                    ),
                )
            elif name in unity_relay.PREVIEW_TOOLS:
                registry.register(name, description, McpArguments, input_schema=schema)(
                    self._preview_handler(client, name, auto_apply_check=auto_apply_check),
                )
            else:
                registry.register(name, description, McpArguments, input_schema=schema)(tool_handler(client, name))

    def _capture_handler(
        self,
        client: McpClient,
        workspace: Path | None,
        *,
        on_capture: Callable[[str, Attachment], None] | None,
        on_display_image: Callable[..., dict[str, Any]] | None = None,
        vision_enabled: bool,
    ):
        async def capture(args: McpArguments) -> str:
            result = await client.call_tool("unity_capture_view", args.model_dump())
            data = json.loads(result)
            attached = False
            shown_to_user = False
            rel = data.get("path")
            capture_prefix = next(
                (p for p in ("Temp/GameDevHarness_Captures/", "Temp/HarnessWK_Captures/") if isinstance(rel, str) and rel.startswith(p)),
                "",
            )
            if workspace is not None and capture_prefix:
                root = workspace.resolve()
                captures_root = (root / capture_prefix.rstrip("/")).resolve()
                file_path = (root / rel).resolve()
                if file_path.is_relative_to(captures_root) and file_path.is_file():
                    view_kind = str(data.get("view") or "scene")
                    win_name = str(data.get("window") or "").strip()
                    view_label = {
                        "editor": "Unity 编辑器主窗口",
                        "window": f"Unity {win_name or '窗口'}",
                        "game": "Unity Game View",
                        "camera": "Unity 相机渲染",
                        "multi_angle": "Unity 四视角视图",
                        "scene": "Unity Scene View",
                    }.get(view_kind, f"Unity {view_kind}")
                    width = int(data.get("width") or 0)
                    height = int(data.get("height") or 0)
                    dims = f"{width}×{height}" if width and height else ""
                    mode_tag = " · 相机回退" if data.get("capture_mode") == "camera_fallback" else ""
                    caption = f"{view_label}{(' (' + dims + ')') if dims else ''}{mode_tag}"

                    if on_display_image is not None:
                        try:
                            on_display_image(
                                file_path,
                                caption=caption,
                                source_path=rel,
                                width=width,
                                height=height,
                            )
                            shown_to_user = True
                        except ValueError:
                            pass

                    if vision_enabled and on_capture is not None:
                        raw = file_path.read_bytes()
                        if 0 < len(raw) <= 4 * 1024 * 1024:
                            part = Attachment(
                                id=uuid4().hex,
                                kind="image",
                                name=file_path.name,
                                media_type="image/jpeg",
                                data=base64.b64encode(raw).decode("ascii"),
                            )
                            cam = data.get("camera") or ""
                            cam_suffix = f" · {cam}" if cam else ""
                            on_capture(
                                f"[{view_label} 截图 ({dims or '?'}{cam_suffix})，请直接结合画面查看效果]",
                                part,
                            )
                            attached = True
            data["shown_to_user"] = shown_to_user
            data["vision_attached"] = attached
            if not attached and not vision_enabled and isinstance(rel, str) and rel:
                data["note"] = (
                    (str(data.get("note") or "") + " ").strip()
                    + "截图已展示给用户；当前模型未启用识图（可在「设置 → 模型」通过「测试识图」开启），模型本身无法直接看到像素内容。"
                ).strip()
            return json.dumps(data, ensure_ascii=False)
        return capture

    def _preview_handler(
        self,
        client: McpClient,
        name: str,
        *,
        auto_apply_check: Callable[[], bool] | None = None,
    ):
        async def preview(args: McpArguments) -> str:
            result = await client.call_tool(name, args.model_dump())
            data = json.loads(result)
            if name in {"unity_material", "unity_asset_import"} and "preview_id" not in data:
                return result
            change = ApplyPreview.model_validate({"preview_id": data["preview_id"]})
            if not isinstance(data["preview"], str) or not data["preview"].strip():
                raise ValueError("Unity 没有返回改动预览。")
            if auto_apply_check is not None and auto_apply_check():
                try:
                    applied_raw = await client.call_tool(UNITY_APPLY_TOOL, {"preview_id": change.preview_id})
                    applied_data = json.loads(applied_raw)
                except McpError as exc:
                    raise McpError(f"{exc} 如果执行结果不明确，请先检查 Unity Inspector。") from exc
                applied_data["auto_applied"] = True
                applied_data["note"] = "当前已开启 Unity 自动批准，改动已自动应用，无需再调用 unity_apply_edit。"
                return json.dumps(applied_data, ensure_ascii=False)
            if len(self._previews) >= 64:
                self._previews.clear()
            self._previews[change.preview_id] = data["preview"]
            return result
        return preview
