"""Built-in Blender MCP registration, live status probing, and 2x2 multi-angle capture stitching."""

from __future__ import annotations

import base64
import json
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from harness.core.types import Attachment
from harness.mcp import blender_relay
from harness.mcp.client import McpClient, McpError
from harness.mcp.config import McpServerConfig, McpToolInfo
from harness.mcp.tools import McpArguments, tool_handler
from harness.tools.registry import ToolRegistry

BLENDER_MCP_ID = "7b8f9c2d4a1e4f6890c3e5a7b2d4f601"

_BLENDER_APPROVAL_SOURCES: dict[str, str] = {
    "blender_run_python": "Blender · 建模脚本",
    "blender_fix_mesh": "Blender · 网格修复",
    "blender_material": "Blender · 材质编辑",
    "blender_import_asset": "Blender · 资产导入",
    "blender_export_unity": "Blender · 导出 Unity",
    "blender_file": "Blender · 工程文件",
}


def blender_connection() -> McpServerConfig:
    args = ["--blender-relay"] if getattr(sys, "frozen", False) else [str(Path(blender_relay.__file__).resolve())]
    return McpServerConfig(
        id=BLENDER_MCP_ID,
        name=blender_relay.NAME,
        transport="stdio",
        command=sys.executable,
        args=args,
        server_name=blender_relay.NAME,
        timeout_seconds=75,
        tools=[
            McpToolInfo(name=name, description=description)
            for name, (description, _) in blender_relay.TOOLS.items()
        ],
    )


async def check_blender_connection(workspace: Path | None = None) -> dict[str, Any]:
    config = blender_connection().model_copy(update={"timeout_seconds": 10})
    literal_args = (str(workspace.resolve()),) if workspace else ()
    client = McpClient(config, literal_args=literal_args)
    try:
        await client.connect()
        raw = await client.call_tool(blender_relay.STATUS_REQUEST, {})
        data = json.loads(raw)
        if not data.get("connected"):
            raise McpError("Blender MCP 返回了无法识别的检测结果。")
        return data
    finally:
        await client.aclose()


def probe_blender_status() -> dict[str, Any]:
    """Fast, non-throwing live status probe over the localhost Blender Bridge socket."""
    try:
        data = blender_relay.exchange(blender_relay.LIVE_STATUS_REQUEST, {}, timeout=3.0)
    except (ValueError, OSError):
        return {"connected": False}
    return {
        "connected": True,
        "blender_version": str(data.get("blender_version") or ""),
        "addon_version": str(data.get("addon_version") or ""),
        "filepath": str(data.get("filepath") or ""),
        "is_dirty": bool(data.get("is_dirty")),
        "scene": str(data.get("scene") or ""),
        "render_engine": str(data.get("render_engine") or ""),
        "active_object": str(data.get("active_object") or ""),
        "object_count": int(data.get("object_count") or 0),
        "mesh_count": int(data.get("mesh_count") or 0),
        "total_triangles": int(data.get("total_triangles") or 0),
    }


def audit_blender_mesh(max_triangles: int = 50_000) -> dict[str, Any]:
    """Direct 0-token mesh health scan over the Blender Bridge socket."""
    try:
        return blender_relay.exchange("blender_audit_mesh", {"max_triangles": max_triangles}, timeout=20.0)
    except (ValueError, OSError) as exc:
        raise ValueError(str(exc)) from exc


def stitch_multi_angle_tiles(tile_entries: list[dict[str, str]], out_path: Path, tile_size: int = 512) -> tuple[Path, int, int]:
    """Stitch 4 rendered view PNGs into a crisp labeled 2x2 JPEG contact sheet using Pillow."""
    from PIL import Image, ImageDraw

    gap = 4
    w = tile_size * 2 + gap
    h = tile_size * 2 + gap
    canvas = Image.new("RGB", (w, h), (26, 29, 34))
    draw = ImageDraw.Draw(canvas)
    positions = [(0, 0), (tile_size + gap, 0), (0, tile_size + gap), (tile_size + gap, tile_size + gap)]

    for entry, (ox, oy) in zip(tile_entries[:4], positions):
        tile_path = Path(entry["path"])
        label = str(entry.get("label") or "")
        if tile_path.is_file():
            try:
                with Image.open(tile_path) as im:
                    tile = im.convert("RGB").resize((tile_size, tile_size), Image.Resampling.LANCZOS)
                canvas.paste(tile, (ox, oy))
            finally:
                try:
                    tile_path.unlink(missing_ok=True)
                except OSError:
                    pass
        if label:
            badge_w = max(56, len(label) * 9 + 16)
            draw.rectangle([ox + 8, oy + 8, ox + 8 + badge_w, oy + 30], fill=(18, 22, 28))
            draw.text((ox + 16, oy + 13), label, fill=(242, 244, 248))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="JPEG", quality=88, optimize=True)
    return out_path, w, h


class BlenderMcp:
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
    ) -> None:
        if not grants:
            return
        literal_args = (str(workspace.resolve()),) if workspace else ()
        client = McpClient(blender_connection(), literal_args=literal_args)
        cleanup.push_async_callback(client.aclose)
        await client.connect()

        for name, (description, schema) in blender_relay.TOOLS.items():
            if name not in grants:
                continue
            if name == "blender_capture_view":
                registry.register(name, description, McpArguments, input_schema=schema)(
                    self._capture_handler(
                        client,
                        workspace,
                        on_capture=on_capture,
                        on_display_image=on_display_image,
                        vision_enabled=vision_enabled,
                    )
                )
            elif name in _BLENDER_APPROVAL_SOURCES:
                registry.register(
                    name,
                    description,
                    McpArguments,
                    "write",
                    input_schema=schema,
                    approval_source=_BLENDER_APPROVAL_SOURCES[name],
                )(tool_handler(client, name))
            else:
                registry.register(name, description, McpArguments, input_schema=schema)(tool_handler(client, name))

    def _capture_handler(
        self,
        client: McpClient,
        workspace: Path | None,
        *,
        on_capture: Callable[[str, Attachment], None] | None,
        on_display_image: Callable[..., dict[str, Any]] | None,
        vision_enabled: bool,
    ):
        async def capture(args: McpArguments) -> str:
            result = await client.call_tool("blender_capture_view", args.model_dump())
            data = json.loads(result)
            view_kind = str(data.get("view") or "multi_angle")
            final_path: Path | None = None
            width = int(data.get("width") or 0)
            height = int(data.get("height") or 0)

            if view_kind == "multi_angle" and isinstance(data.get("tile_paths"), list) and data.get("out_path"):
                out_path = Path(str(data["out_path"]))
                tile_size = int(data.get("tile_size") or 512)
                final_path, width, height = stitch_multi_angle_tiles(data["tile_paths"], out_path, tile_size=tile_size)
                data.pop("tile_paths", None)
                data.pop("out_path", None)
                data["path"] = str(final_path)
                data["width"] = width
                data["height"] = height
            elif isinstance(data.get("path"), str) and data["path"]:
                src = Path(data["path"])
                if src.is_file() and src.suffix.lower() == ".png":
                    from PIL import Image

                    jpg_path = src.with_suffix(".jpg")
                    with Image.open(src) as im:
                        rgb = im.convert("RGB")
                        width, height = rgb.size
                        rgb.save(jpg_path, format="JPEG", quality=88, optimize=True)
                    try:
                        src.unlink(missing_ok=True)
                    except OSError:
                        pass
                    final_path = jpg_path
                    data["path"] = str(jpg_path)
                    data["width"] = width
                    data["height"] = height
                elif src.is_file():
                    final_path = src

            shown_to_user = False
            attached = False
            if final_path is not None and final_path.is_file():
                rel_display = str(final_path)
                if workspace is not None:
                    try:
                        rel_display = final_path.resolve().relative_to(workspace.resolve()).as_posix()
                    except ValueError:
                        pass
                view_label = {
                    "multi_angle": "Blender 四视角渲染",
                    "camera": "Blender 相机渲染",
                    "viewport": "Blender 3D 视口",
                }.get(view_kind, f"Blender {view_kind}")
                dims = f"{width}×{height}" if width and height else ""
                caption = f"{view_label}{(' (' + dims + ')') if dims else ''}"

                if on_display_image is not None:
                    try:
                        on_display_image(
                            final_path,
                            caption=caption,
                            source_path=rel_display,
                            width=width,
                            height=height,
                        )
                        shown_to_user = True
                    except ValueError:
                        pass

                if vision_enabled and on_capture is not None:
                    raw = final_path.read_bytes()
                    if 0 < len(raw) <= 4 * 1024 * 1024:
                        part = Attachment(
                            id=uuid4().hex,
                            kind="image",
                            name=final_path.name,
                            media_type="image/jpeg",
                            data=base64.b64encode(raw).decode("ascii"),
                        )
                        on_capture(
                            f"[{view_label} ({dims or '?'})，请直接结合四视角画面核对造型、比例、材质与穿模]",
                            part,
                        )
                        attached = True

            data["shown_to_user"] = shown_to_user
            data["vision_attached"] = attached
            if not attached and not vision_enabled:
                data["note"] = "渲染图已展示给用户；当前模型未启用识图（可在「设置 → 模型」通过「测试识图」开启），模型本身无法直接看到画面。"
            return json.dumps(data, ensure_ascii=False)

        return capture
