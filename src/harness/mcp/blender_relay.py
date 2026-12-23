"""Built-in Blender STDIO MCP relay communicating with the local GameDevHarness Blender Add-on."""

from __future__ import annotations

import json
import math
import os
import re
import socket
import struct
import sys
from pathlib import Path
from typing import BinaryIO

MAX_FRAME = 2 * 1024 * 1024
NAME = "Blender（本机）"
STATUS_REQUEST = "blender_status"
LIVE_STATUS_REQUEST = "blender_live_status"


class BlenderReplyError(ValueError):
    """Blender returned an explicit command error."""


def object_schema(properties: dict, *, optional: tuple[str, ...] = ()) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": [k for k in properties if k not in optional],
        "additionalProperties": False,
    }


STRING = {"type": "string"}
STRING_LIST = {"type": "array", "items": STRING}
NONNEG_INT = {"type": "integer", "minimum": 0}
BOOL = {"type": "boolean"}
NUMBER = {"type": "number"}

TOOLS: dict[str, tuple[str, dict]] = {
    "blender_scene_info": (
        "只读查询当前 Blender 场景状态：Blender 版本、.blend 工程路径、单位制、渲染引擎、选中对象、"
        "集合列表及场景对象清单（含类型、精确米制尺寸、三角面数与材质）。支持按 name_contains / type_filter 筛选和 offset 分页。",
        object_schema(
            {
                "name_contains": STRING,
                "type_filter": {"type": "string", "enum": ["MESH", "LIGHT", "CAMERA", "EMPTY", "ARMATURE", "CURVE", "FONT"]},
                "offset": NONNEG_INT,
                "max_results": {"type": "integer", "minimum": 1, "maximum": 80},
            },
            optional=("name_contains", "type_filter", "offset", "max_results"),
        ),
    ),
    "blender_inspect_object": (
        "只读查看一个或多个 Blender 对象的详细属性：位置、欧拉角旋转、缩放、精确世界尺寸（米）、世界包围盒、"
        "顶点/边/面/三角面数、UV 层、Modifier 列表与材质槽 Principled BSDF 参数。省略 name/names 时查看当前选中对象。",
        object_schema(
            {"name": STRING, "names": STRING_LIST},
            optional=("name", "names"),
        ),
    ),
    "blender_audit_mesh": (
        "只读扫描网格健康状态（导入 Unity 前必查）：检测负缩放、未应用缩放、反转法线、非流形边、缺少 UV、空材质槽、"
        "原点偏离底面及高面数告警。省略 names 时扫描当前选中网格或全部网格。",
        object_schema(
            {
                "names": STRING_LIST,
                "max_triangles": {"type": "integer", "minimum": 100, "maximum": 5000000},
            },
            optional=("names", "max_triangles"),
        ),
    ),
    "blender_run_python": (
        "在 Blender 主线程受控执行 Python（bpy / bmesh / mathutils）建模与编辑脚本，自动压入 Undo 快照（支持 Ctrl+Z 一步撤销）。"
        "脚本上下文预注入 bpy、bmesh、math、Vector、Euler、Matrix、Color、WORKSPACE，返回新建/移除对象清单与 stdout/报错行号。"
        "注意：中文界面 Blender 下着色器节点名会本地化，严禁写 nodes.get('Principled BSDF')，请按 n.type == 'BSDF_PRINCIPLED' 查找或使用 blender_material。",
        object_schema(
            {
                "code": STRING,
                "description": STRING,
            },
            optional=("description",),
        ),
    ),
    "blender_fix_mesh": (
        "一键对指定或选中网格执行游戏资产规范化修复（支持组合勾选，带 Undo 快照）："
        "apply_transforms（应用旋转与缩放）、recalculate_normals（重算外法线）、"
        "origin_mode（bottom_center 原点归底中心 / geometry_center 几何中心 / world_origin 世界原点）、"
        "merge_distance（按距离焊接重合顶点，如 0.0005）、smart_uv（智能展开 UV）、decimate_ratio（减面比例 0.02~0.99）、"
        "triangulate（三角化）、shade_smooth（平滑/硬边着色）。",
        object_schema(
            {
                "names": STRING_LIST,
                "apply_transforms": BOOL,
                "recalculate_normals": BOOL,
                "origin_mode": {"type": "string", "enum": ["bottom_center", "geometry_center", "world_origin"]},
                "merge_distance": {"type": "number", "minimum": 0},
                "smart_uv": BOOL,
                "decimate_ratio": {"type": "number", "minimum": 0.02, "maximum": 0.99},
                "triangulate": BOOL,
                "shade_smooth": BOOL,
            },
            optional=(
                "names", "apply_transforms", "recalculate_normals", "origin_mode",
                "merge_distance", "smart_uv", "decimate_ratio", "triangulate", "shade_smooth",
            ),
        ),
    ),
    "blender_material": (
        "查询、创建、修改或分配 Principled BSDF PBR 材质（action 可选 list / info / create / update / assign）。"
        "支持 base_color（#RRGGBB 或 [r,g,b,a]）、metallic、roughness、alpha、emission_color、emission_strength、"
        "贴图路径（base_color_map / normal_map / roughness_map / metallic_map，自动配置 sRGB/Non-Color 与法线节点），"
        "并可直接通过 objects 列表与可选 slot_index 赋给目标物体。",
        object_schema(
            {
                "action": {"type": "string", "enum": ["list", "info", "create", "update", "assign"]},
                "name": STRING,
                "base_color": {},
                "metallic": {"type": "number", "minimum": 0, "maximum": 1},
                "roughness": {"type": "number", "minimum": 0, "maximum": 1},
                "alpha": {"type": "number", "minimum": 0, "maximum": 1},
                "emission_color": {},
                "emission_strength": {"type": "number", "minimum": 0},
                "base_color_map": STRING,
                "normal_map": STRING,
                "roughness_map": STRING,
                "metallic_map": STRING,
                "objects": STRING_LIST,
                "slot_index": NONNEG_INT,
            },
            optional=(
                "name", "base_color", "metallic", "roughness", "alpha",
                "emission_color", "emission_strength", "base_color_map",
                "normal_map", "roughness_map", "metallic_map", "objects", "slot_index",
            ),
        ),
    ),
    "blender_capture_view": (
        "渲染当前 Blender 模型画面并自动在对话流展示（开启识图时同步回传给模型核对比例、朝向、材质与穿模）。"
        "view 可选：multi_angle（默认，自动补光渲染正/侧/背/俯 2×2 四视角带标签拼图）、camera（场景主相机渲染）、viewport（当前 3D 视口截图）。"
        "可传 objects 指定聚焦对象。",
        object_schema(
            {
                "view": {"type": "string", "enum": ["multi_angle", "camera", "viewport"]},
                "objects": STRING_LIST,
                "tile_size": {"type": "integer", "minimum": 256, "maximum": 768},
                "width": {"type": "integer", "minimum": 320, "maximum": 1920},
                "height": {"type": "integer", "minimum": 240, "maximum": 1200},
            },
            optional=("view", "objects", "tile_size", "width", "height"),
        ),
    ),
    "blender_import_asset": (
        "将本地 .fbx / .glb / .gltf / .obj 3D 资产导入当前 Blender 场景进行检查、修整或二次编辑（支持相对工作区路径或绝对路径）。",
        object_schema({"path": STRING}),
    ),
    "blender_export_unity": (
        "按 Unity 规范一键导出 FBX（默认）或 GLB 资产：自动应用 -Z Forward / Y Up 坐标系、FBX_SCALE_ALL 缩放、面平滑与可选内嵌贴图，"
        "默认仅导出 MESH/ARMATURE/EMPTY（不携带灯光和相机）。output_path 支持直接指向当前工作区 Unity 项目的 Assets/Models/...。",
        object_schema(
            {
                "output_path": STRING,
                "format": {"type": "string", "enum": ["fbx", "glb"]},
                "objects": STRING_LIST,
                "selected_only": BOOL,
                "embed_textures": BOOL,
                "apply_modifiers": BOOL,
                "bake_anim": BOOL,
            },
            optional=("format", "objects", "selected_only", "embed_textures", "apply_modifiers", "bake_anim"),
        ),
    ),
    "blender_select_object": (
        "在 Blender 中选中指定名称的对象、清空选中（clear=true），或批量切换对象显隐（visible=true/false）。",
        object_schema(
            {"name": STRING, "names": STRING_LIST, "clear": BOOL, "visible": BOOL},
            optional=("name", "names", "clear", "visible"),
        ),
    ),
    "blender_file": (
        "管理 Blender 工程文件（action 可选 new / open / save / save_as）。new 默认创建干净空场景（use_empty=true）。",
        object_schema(
            {
                "action": {"type": "string", "enum": ["new", "open", "save", "save_as"]},
                "path": STRING,
                "use_empty": BOOL,
            },
            optional=("path", "use_empty"),
        ),
    ),
}

READONLY_TOOLS = {
    "blender_scene_info",
    "blender_inspect_object",
    "blender_audit_mesh",
    "blender_capture_view",
}


def bridge_descriptor_path() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))
    return base / "GameDevHarness" / "blender_bridge.json"


def _coerce_int(raw: object) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        if math.isfinite(raw) and raw.is_integer():
            return int(raw)
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if re.fullmatch(r"-?\d+", text):
            return int(text)
        if re.fullmatch(r"-?\d+\.0+", text):
            return int(float(text))
    return None


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("与 Blender 的连接已断开。")
        buf.extend(chunk)
    return bytes(buf)


def exchange(operation: str, arguments: dict | None = None, *, timeout: float = 65.0) -> dict:
    desc_path = bridge_descriptor_path()
    if not desc_path.is_file():
        raise ValueError("Blender 尚未运行，请点击上方「启动 Blender」或在顶部 Blender 胶囊打开面板启动")
    try:
        desc = json.loads(desc_path.read_text(encoding="utf-8"))
        host = str(desc.get("host") or "127.0.0.1")
        port = int(desc["port"])
        token = str(desc["token"])
    except Exception as exc:
        raise ValueError("Blender Bridge 连接信息损坏，请在 Blender 侧栏点击 Restart Bridge 或重启 Blender。") from exc

    payload = json.dumps(
        {"token": token, "operation": operation, "arguments": arguments or {}},
        ensure_ascii=False,
    ).encode("utf-8")
    if len(payload) > MAX_FRAME:
        raise ValueError("发送给 Blender 的请求体超过 2 MiB 上限。")

    try:
        with socket.create_connection((host, port), timeout=5.0) as sock:
            sock.settimeout(timeout)
            sock.sendall(struct.pack("<I", len(payload)) + payload)
            (length,) = struct.unpack("<I", _recv_exact(sock, 4))
            if length == 0 or length > MAX_FRAME:
                raise ValueError(f"Blender 返回帧大小异常：{length}")
            reply = json.loads(_recv_exact(sock, length).decode("utf-8"))
    except (ConnectionRefusedError, TimeoutError, OSError) as exc:
        raise ValueError(
            "无法连接到本机 Blender。请确认 Blender 已打开且 GameDevHarness Bridge 插件处于启用状态。"
        ) from exc

    if reply.get("error"):
        raise BlenderReplyError(str(reply["error"]))
    return reply.get("result") or {}


def respond(method: str, params: dict, workspace: Path | None) -> dict:
    if method == "initialize":
        return {
            "protocolVersion": "2025-11-25",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": NAME, "version": "1.0.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {
            "tools": [
                {"name": name, "description": description, "inputSchema": schema}
                for name, (description, schema) in TOOLS.items()
            ]
        }
    if method != "tools/call":
        raise LookupError(method)

    try:
        name = params.get("name")
        if name not in TOOLS and name not in {STATUS_REQUEST, LIVE_STATUS_REQUEST}:
            raise ValueError("未知的 Blender 工具。")
        arguments = params.get("arguments", {})
        if not isinstance(arguments, dict):
            raise ValueError("Blender 工具参数必须是对象。")
        arguments = dict(arguments)
        for int_key in ("offset", "max_results", "max_triangles", "slot_index", "tile_size", "width", "height"):
            if int_key in arguments and arguments[int_key] is not None:
                coerced = _coerce_int(arguments[int_key])
                if coerced is not None:
                    arguments[int_key] = coerced
        if workspace is not None:
            arguments["_workspace"] = str(workspace.resolve())

        timeout = 70.0 if name in {"blender_capture_view", "blender_export_unity", "blender_run_python", "blender_import_asset"} else 25.0
        result = exchange(name, arguments, timeout=timeout)
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
    except (BlenderReplyError, ValueError, OSError) as exc:
        return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}


def serve(stdin: BinaryIO, stdout: BinaryIO, workspace: Path | None) -> None:
    while raw := stdin.readline():
        if not raw.strip():
            continue
        request = json.loads(raw.decode("utf-8"))
        req_id = request.get("id")
        if req_id is None:
            continue
        try:
            body: dict = {"result": respond(request.get("method", ""), request.get("params") or {}, workspace)}
        except LookupError as exc:
            body = {"error": {"code": -32601, "message": f"Method not found: {exc}"}}
        except Exception as exc:
            body = {"error": {"code": -32603, "message": str(exc)}}
        stdout.write((json.dumps({"jsonrpc": "2.0", "id": req_id, **body}, ensure_ascii=False) + "\n").encode("utf-8"))
        stdout.flush()


def main() -> None:
    workspace = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 and sys.argv[1].strip() else None
    serve(sys.stdin.buffer, sys.stdout.buffer, workspace)


if __name__ == "__main__":
    main()
