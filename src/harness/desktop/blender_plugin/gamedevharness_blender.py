"""GameDevHarness Blender Bridge Add-on (compatible with Blender 4.2 ~ 5.2+ LTS).

Listens on localhost (127.0.0.1) with a per-session random token and executes
all bpy/bmesh operations safely on Blender's main thread via bpy.app.timers.
"""

from __future__ import annotations

import atexit
import contextlib
import io
import json
import math
import os
import queue
import secrets
import socket
import struct
import tempfile
import threading
import time
import traceback
from pathlib import Path

import bmesh
import bpy
from mathutils import Color, Euler, Matrix, Vector

bl_info = {
    "name": "GameDevHarness Bridge",
    "author": "GameDevHarness",
    "version": (0, 1, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > GameDevHarness",
    "description": "Local bridge connecting Blender to GameDevHarness AI Agent.",
    "category": "Development",
}

ADDON_VERSION = "0.1.0"
MAX_FRAME = 2 * 1024 * 1024  # 2 MiB

_server_lock = threading.Lock()
_server_socket: socket.socket | None = None
_server_thread: threading.Thread | None = None
_stop_event = threading.Event()
_request_queue: queue.Queue = queue.Queue()
_bridge_token: str = ""
_bridge_port: int = 0
_timer_registered = False


def _bridge_file_path() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))
    folder = base / "GameDevHarness"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "blender_bridge.json"


def _write_bridge_descriptor(port: int, token: str) -> None:
    payload = {
        "host": "127.0.0.1",
        "port": port,
        "token": token,
        "pid": os.getpid(),
        "blender_version": bpy.app.version_string,
        "addon_version": ADDON_VERSION,
        "updated_at": time.time(),
    }
    target = _bridge_file_path()
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)


def _remove_bridge_descriptor() -> None:
    target = _bridge_file_path()
    try:
        if target.is_file():
            data = json.loads(target.read_text(encoding="utf-8"))
            if data.get("pid") == os.getpid():
                target.unlink(missing_ok=True)
    except Exception:
        pass


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Connection closed while reading frame.")
        buf.extend(chunk)
    return bytes(buf)


def _read_frame(conn: socket.socket) -> dict:
    header = _recv_exact(conn, 4)
    (length,) = struct.unpack("<I", header)
    if length == 0 or length > MAX_FRAME:
        raise ValueError(f"Frame size out of bounds: {length}")
    raw = _recv_exact(conn, length)
    return json.loads(raw.decode("utf-8"))


def _write_frame(conn: socket.socket, payload: dict) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_FRAME:
        raise ValueError(f"Response exceeds max frame size ({len(raw)} bytes).")
    conn.sendall(struct.pack("<I", len(raw)) + raw)


def _safe_undo_push(message: str) -> None:
    if bpy.app.background:
        return
    try:
        bpy.ops.ed.undo_push(message=message)
    except Exception:
        pass


def _resolve_render_engine() -> str:
    items = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    for candidate in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH", "CYCLES"):
        if candidate in items:
            return candidate
    return items[0] if items else "BLENDER_EEVEE"


def _world_bbox(obj) -> tuple[Vector, Vector]:
    corners = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    xs = [c.x for c in corners]
    ys = [c.y for c in corners]
    zs = [c.z for c in corners]
    return Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs)))


def _mesh_tri_count(obj) -> int:
    if obj.type != "MESH" or obj.data is None:
        return 0
    mesh = obj.data
    mesh.calc_loop_triangles()
    return len(mesh.loop_triangles)


def _parse_color(raw) -> tuple[float, float, float, float]:
    if isinstance(raw, (list, tuple)) and len(raw) in (3, 4):
        vals = [float(x) for x in raw]
        if max(vals[:3]) > 1.001:
            vals = [v / 255.0 for v in vals]
        return (vals[0], vals[1], vals[2], vals[3] if len(vals) == 4 else 1.0)
    if isinstance(raw, str):
        s = raw.strip()
        if s.startswith("#"):
            hx = s[1:]
            if len(hx) == 6:
                return (int(hx[0:2], 16) / 255.0, int(hx[2:4], 16) / 255.0, int(hx[4:6], 16) / 255.0, 1.0)
            if len(hx) == 8:
                return (
                    int(hx[0:2], 16) / 255.0,
                    int(hx[2:4], 16) / 255.0,
                    int(hx[4:6], 16) / 255.0,
                    int(hx[6:8], 16) / 255.0,
                )
        parts = [p.strip() for p in s.strip("()[]").split(",") if p.strip()]
        if len(parts) in (3, 4):
            return _parse_color([float(p) for p in parts])
    raise ValueError(f"Invalid color value: {raw!r}. Use #RRGGBB, #RRGGBBAA, or [r, g, b[, a]].")


def _select_only(objects: list) -> None:
    for obj in list(bpy.context.view_layer.objects):
        try:
            obj.select_set(False)
        except Exception:
            pass
    for obj in objects:
        try:
            obj.select_set(True)
        except Exception:
            pass
    if objects:
        bpy.context.view_layer.objects.active = objects[0]


def _resolve_mesh_targets(names: list[str] | None, *, mesh_only: bool = False) -> list:
    if names:
        out = []
        missing = []
        for n in names:
            obj = bpy.data.objects.get(n)
            if obj is None:
                missing.append(n)
            elif not mesh_only or obj.type == "MESH":
                out.append(obj)
        if missing:
            raise ValueError("Objects not found in Blender scene: " + ", ".join(missing))
        if not out:
            raise ValueError("No matching mesh objects found.")
        return out
    selected = [o for o in bpy.context.selected_objects if (not mesh_only or o.type == "MESH")]
    if selected:
        return selected
    objs = [o for o in bpy.context.scene.objects if (not mesh_only or o.type == "MESH")]
    return objs


def _resolve_workspace_path(raw_path: str, workspace: str | None) -> Path:
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError("A non-empty file path is required.")
    p = Path(raw_path.strip())
    if p.is_absolute():
        return p.resolve()
    if workspace:
        return (Path(workspace).resolve() / p).resolve()
    return p.resolve()


# ---------------------------------------------------------------------------
# Command implementations (all run on Blender main thread)
# ---------------------------------------------------------------------------


def _cmd_live_status(_args: dict) -> dict:
    scene = bpy.context.scene
    meshes = [o for o in scene.objects if o.type == "MESH"]
    total_tris = sum(_mesh_tri_count(o) for o in meshes)
    active = bpy.context.view_layer.objects.active
    return {
        "connected": True,
        "blender_version": bpy.app.version_string,
        "addon_version": ADDON_VERSION,
        "filepath": bpy.data.filepath or "",
        "is_dirty": bool(bpy.data.is_dirty),
        "scene": scene.name,
        "render_engine": scene.render.engine,
        "active_object": active.name if active else "",
        "object_count": len(scene.objects),
        "mesh_count": len(meshes),
        "total_triangles": total_tris,
    }


def _cmd_scene_info(args: dict) -> dict:
    scene = bpy.context.scene
    name_filter = str(args.get("name_contains") or "").strip().lower()
    type_filter = str(args.get("type_filter") or "").strip().upper()
    offset = max(0, int(args.get("offset") or 0))
    limit = max(1, min(80, int(args.get("max_results") or 50)))

    matched = []
    for obj in scene.objects:
        if name_filter and name_filter not in obj.name.lower():
            continue
        if type_filter and obj.type != type_filter:
            continue
        matched.append(obj)

    page = matched[offset : offset + limit]
    items = []
    for obj in page:
        dims = obj.dimensions
        items.append({
            "name": obj.name,
            "type": obj.type,
            "visible": not obj.hide_viewport,
            "selected": obj.select_get(),
            "parent": obj.parent.name if obj.parent else "",
            "collections": [c.name for c in obj.users_collection],
            "dimensions_m": [round(dims.x, 4), round(dims.y, 4), round(dims.z, 4)],
            "triangles": _mesh_tri_count(obj),
            "materials": [slot.material.name for slot in obj.material_slots if slot.material],
        })

    active = bpy.context.view_layer.objects.active
    return {
        "blender_version": bpy.app.version_string,
        "filepath": bpy.data.filepath or "",
        "is_dirty": bool(bpy.data.is_dirty),
        "scene": scene.name,
        "unit_system": scene.unit_settings.system,
        "scale_length": scene.unit_settings.scale_length,
        "render_engine": scene.render.engine,
        "active_object": active.name if active else "",
        "selected_objects": [o.name for o in bpy.context.selected_objects],
        "collections": [c.name for c in bpy.data.collections],
        "total_count": len(matched),
        "next_offset": offset + len(items) if offset + len(items) < len(matched) else -1,
        "objects": items,
    }


def _cmd_inspect_object(args: dict) -> dict:
    names = args.get("names")
    if not names and args.get("name"):
        names = [args["name"]]
    targets = _resolve_mesh_targets(names, mesh_only=False)
    if not targets:
        raise ValueError("No objects found to inspect.")

    details = []
    for obj in targets[:16]:
        rot_deg = [round(math.degrees(a), 3) for a in obj.rotation_euler]
        bmin, bmax = _world_bbox(obj)
        bcenter = (bmin + bmax) * 0.5
        info: dict = {
            "name": obj.name,
            "type": obj.type,
            "visible": not obj.hide_viewport,
            "parent": obj.parent.name if obj.parent else "",
            "children": [c.name for c in obj.children],
            "location": [round(v, 4) for v in obj.location],
            "rotation_euler_deg": rot_deg,
            "scale": [round(v, 4) for v in obj.scale],
            "dimensions_m": [round(v, 4) for v in obj.dimensions],
            "world_bbox_min": [round(v, 4) for v in bmin],
            "world_bbox_max": [round(v, 4) for v in bmax],
            "world_bbox_center": [round(v, 4) for v in bcenter],
            "modifiers": [{"name": m.name, "type": m.type, "show_viewport": m.show_viewport} for m in obj.modifiers],
            "material_slots": [],
        }
        for idx, slot in enumerate(obj.material_slots):
            mat = slot.material
            mat_entry: dict = {"slot": idx, "name": mat.name if mat else "(empty)"}
            if mat and mat.use_nodes and mat.node_tree:
                bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
                if bsdf:
                    bc = bsdf.inputs.get("Base Color")
                    if bc and hasattr(bc, "default_value"):
                        mat_entry["base_color"] = [round(float(x), 3) for x in bc.default_value]
                    met = bsdf.inputs.get("Metallic")
                    if met and hasattr(met, "default_value"):
                        mat_entry["metallic"] = round(float(met.default_value), 3)
                    rgh = bsdf.inputs.get("Roughness")
                    if rgh and hasattr(rgh, "default_value"):
                        mat_entry["roughness"] = round(float(rgh.default_value), 3)
            info["material_slots"].append(mat_entry)
        if obj.type == "MESH" and obj.data is not None:
            mesh = obj.data
            mesh.calc_loop_triangles()
            info["vertices"] = len(mesh.vertices)
            info["edges"] = len(mesh.edges)
            info["polygons"] = len(mesh.polygons)
            info["triangles"] = len(mesh.loop_triangles)
            info["uv_layers"] = [uv.name for uv in mesh.uv_layers]
        details.append(info)
    return {"count": len(details), "objects": details}


def _cmd_audit_mesh(args: dict) -> dict:
    names = args.get("names")
    max_tris = int(args.get("max_triangles") or 50000)
    targets = _resolve_mesh_targets(names, mesh_only=True)

    issues = []
    total_tris = 0
    for obj in targets:
        mesh = obj.data
        if mesh is None:
            continue
        tris = _mesh_tri_count(obj)
        total_tris += tris
        sx, sy, sz = obj.scale
        if sx < 0 or sy < 0 or sz < 0:
            issues.append({
                "object": obj.name, "severity": "error", "code": "negative_scale",
                "detail": f"负缩放 scale=({sx:.3f}, {sy:.3f}, {sz:.3f})，导出 Unity 会导致法线反面。",
            })
        elif abs(sx - 1.0) > 0.005 or abs(sy - 1.0) > 0.005 or abs(sz - 1.0) > 0.005:
            issues.append({
                "object": obj.name, "severity": "warn", "code": "unapplied_scale",
                "detail": f"未应用缩放 scale=({sx:.3f}, {sy:.3f}, {sz:.3f})，建议执行 apply_transforms。",
            })
        if len(mesh.uv_layers) == 0:
            issues.append({
                "object": obj.name, "severity": "warn", "code": "missing_uv",
                "detail": "缺少 UV 层，导入 Unity 后贴图和光照贴图无法正常采样。",
            })
        if tris > max_tris:
            issues.append({
                "object": obj.name, "severity": "warn", "code": "high_poly",
                "detail": f"三角面数 {tris:,} 超过阈值 {max_tris:,}，建议减面或做 LOD。",
            })
        empty_slots = sum(1 for s in obj.material_slots if s.material is None)
        if empty_slots > 0:
            issues.append({
                "object": obj.name, "severity": "warn", "code": "empty_material_slot",
                "detail": f"存在 {empty_slots} 个空材质槽。",
            })
        bmin, _ = _world_bbox(obj)
        if abs(bmin.z - obj.matrix_world.translation.z) > 0.02:
            issues.append({
                "object": obj.name, "severity": "info", "code": "origin_off_bottom",
                "detail": f"原点 Z={obj.matrix_world.translation.z:.3f}m，模型底面 Z={bmin.z:.3f}m（放地面道具建议原点归底）。",
            })
        bm = bmesh.new()
        try:
            bm.from_mesh(mesh)
            non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
            if non_manifold > 0:
                issues.append({
                    "object": obj.name, "severity": "warn", "code": "non_manifold_edges",
                    "detail": f"检测到 {non_manifold} 条非流形边（开放边界或重叠面）。",
                })
            if non_manifold == 0 and len(bm.faces) >= 4:
                vol = bm.calc_volume(signed=True)
                if vol < -1e-6:
                    issues.append({
                        "object": obj.name, "severity": "error", "code": "flipped_normals",
                        "detail": "闭合网格带负体积，法线朝内，需执行 recalculate_normals。",
                    })
        finally:
            bm.free()

    error_count = sum(1 for i in issues if i["severity"] == "error")
    warn_count = sum(1 for i in issues if i["severity"] == "warn")
    return {
        "scanned_meshes": len(targets),
        "total_triangles": total_tris,
        "error_count": error_count,
        "warning_count": warn_count,
        "issue_count": len(issues),
        "issues": issues[:80],
    }


def _cmd_run_python(args: dict) -> dict:
    code = str(args.get("code") or "")
    if not code.strip():
        raise ValueError("Provide non-empty Python code.")
    label = str(args.get("description") or "GameDevHarness Script")[:80]

    before_names = set(bpy.data.objects.keys())
    _safe_undo_push("Before: " + label)

    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    ns = {
        "__name__": "__gamedevharness__",
        "bpy": bpy,
        "bmesh": bmesh,
        "math": math,
        "Vector": Vector,
        "Euler": Euler,
        "Matrix": Matrix,
        "Color": Color,
        "WORKSPACE": str(args.get("_workspace") or ""),
    }
    try:
        with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
            compiled = compile(code, "<blender_run_python>", "exec")
            exec(compiled, ns, ns)
    except Exception as exc:
        tb = traceback.format_exc()
        raise RuntimeError(
            f"Python execution error ({type(exc).__name__}): {exc}\n{tb}\n"
            f"stdout:\n{stdout_buf.getvalue()[:2000]}"
        ) from exc

    bpy.context.view_layer.update()
    _safe_undo_push("After: " + label)

    after_names = set(bpy.data.objects.keys())
    created = sorted(after_names - before_names)
    removed = sorted(before_names - after_names)
    return {
        "ok": True,
        "description": label,
        "created_objects": created,
        "removed_objects": removed,
        "object_count": len(bpy.context.scene.objects),
        "stdout": stdout_buf.getvalue()[:4000],
        "stderr": stderr_buf.getvalue()[:2000],
    }


def _cmd_fix_mesh(args: dict) -> dict:
    names = args.get("names")
    targets = _resolve_mesh_targets(names, mesh_only=True)
    if not targets:
        raise ValueError("No mesh objects found to fix.")

    apply_transforms = bool(args.get("apply_transforms", False))
    recalc_normals = bool(args.get("recalculate_normals", False))
    origin_mode = str(args.get("origin_mode") or "").strip().lower()
    merge_distance = float(args.get("merge_distance") or 0.0)
    smart_uv = bool(args.get("smart_uv", False))
    decimate_ratio = args.get("decimate_ratio")
    triangulate = bool(args.get("triangulate", False))
    shade_smooth = args.get("shade_smooth")

    if not any([
        apply_transforms, recalc_normals, origin_mode, merge_distance > 0,
        smart_uv, decimate_ratio is not None, triangulate, shade_smooth is not None,
    ]):
        raise ValueError("Specify at least one fix operation (e.g. apply_transforms, recalculate_normals, origin_mode, smart_uv).")

    _safe_undo_push("GameDevHarness Fix Mesh")
    report = []

    for obj in targets:
        actions_done = []
        _select_only([obj])

        if apply_transforms:
            with bpy.context.temp_override(selected_objects=[obj], active_object=obj, selected_editable_objects=[obj]):
                bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
            actions_done.append("apply_rot_scale")

        if merge_distance > 0 or recalc_normals or triangulate:
            bm = bmesh.new()
            try:
                bm.from_mesh(obj.data)
                if merge_distance > 0:
                    before_v = len(bm.verts)
                    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=merge_distance)
                    actions_done.append(f"merge_verts(-{before_v - len(bm.verts)})")
                if recalc_normals and bm.faces:
                    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
                    actions_done.append("recalc_normals")
                if triangulate and bm.faces:
                    bmesh.ops.triangulate(bm, faces=bm.faces)
                    actions_done.append("triangulate")
                bm.to_mesh(obj.data)
                obj.data.update()
            finally:
                bm.free()

        if origin_mode in {"bottom_center", "geometry_center", "world_origin"}:
            if origin_mode == "world_origin":
                target_world = Vector((0.0, 0.0, 0.0))
            else:
                bmin, bmax = _world_bbox(obj)
                if origin_mode == "bottom_center":
                    target_world = Vector(((bmin.x + bmax.x) * 0.5, (bmin.y + bmax.y) * 0.5, bmin.z))
                else:
                    target_world = (bmin + bmax) * 0.5
            local_offset = obj.matrix_world.inverted() @ target_world
            obj.data.transform(Matrix.Translation(-local_offset))
            obj.data.update()
            obj.matrix_world.translation = target_world
            actions_done.append(f"origin={origin_mode}")

        if smart_uv:
            if len(obj.data.uv_layers) == 0:
                obj.data.uv_layers.new(name="UVMap")
            try:
                with bpy.context.temp_override(
                    selected_objects=[obj],
                    active_object=obj,
                    selected_editable_objects=[obj],
                    object=obj,
                ):
                    bpy.ops.object.mode_set(mode="EDIT")
                    bpy.ops.mesh.select_all(action="SELECT")
                    bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.02)
                    bpy.ops.object.mode_set(mode="OBJECT")
                actions_done.append("smart_uv")
            except Exception as uv_exc:
                try:
                    bpy.ops.object.mode_set(mode="OBJECT")
                except Exception:
                    pass
                # Fallback box projection directly via bmesh so headless/background never fails
                bm = bmesh.new()
                try:
                    bm.from_mesh(obj.data)
                    uv_layer = bm.loops.layers.uv.verify()
                    for face in bm.faces:
                        n = face.normal
                        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
                        for loop in face.loops:
                            co = loop.vert.co
                            if az >= ax and az >= ay:
                                loop[uv_layer].uv = (co.x, co.y)
                            elif ax >= ay and ax >= az:
                                loop[uv_layer].uv = (co.y, co.z)
                            else:
                                loop[uv_layer].uv = (co.x, co.z)
                    bm.to_mesh(obj.data)
                    obj.data.update()
                    actions_done.append("box_uv_fallback")
                finally:
                    bm.free()

        if decimate_ratio is not None:
            ratio = float(decimate_ratio)
            if not (0.02 <= ratio < 1.0):
                raise ValueError("decimate_ratio must be in [0.02, 1.0).")
            mod = obj.modifiers.new(name="GDH_Decimate", type="DECIMATE")
            mod.ratio = ratio
            with bpy.context.temp_override(selected_objects=[obj], active_object=obj, selected_editable_objects=[obj]):
                bpy.ops.object.modifier_apply(modifier=mod.name)
            actions_done.append(f"decimate({ratio:.2f})")

        if shade_smooth is not None:
            flag = bool(shade_smooth)
            if obj.data.polygons:
                obj.data.polygons.foreach_set("use_smooth", [flag] * len(obj.data.polygons))
                obj.data.update()
            actions_done.append("shade_smooth" if flag else "shade_flat")

        report.append({
            "object": obj.name,
            "actions": actions_done,
            "triangles": _mesh_tri_count(obj),
            "uv_layers": len(obj.data.uv_layers),
        })

    bpy.context.view_layer.update()
    _safe_undo_push("GameDevHarness Fix Mesh Done")
    return {"fixed_count": len(report), "results": report}


def _load_image_texture(path_str: str, workspace: str | None, colorspace: str | None = None):
    img_path = _resolve_workspace_path(path_str, workspace)
    if not img_path.is_file():
        raise ValueError(f"Texture file not found: {img_path}")
    img = bpy.data.images.load(str(img_path), check_existing=True)
    if colorspace:
        try:
            img.colorspace_settings.name = colorspace
        except Exception:
            pass
    return img


def _cmd_material(args: dict) -> dict:
    action = str(args.get("action") or "").strip().lower()
    workspace = args.get("_workspace")

    if action == "list":
        mats = [{"name": m.name, "users": m.users} for m in bpy.data.materials]
        return {"count": len(mats), "materials": mats}

    mat_name = str(args.get("name") or "").strip()
    if not mat_name:
        raise ValueError("Material name is required.")

    if action == "info":
        mat = bpy.data.materials.get(mat_name)
        if mat is None:
            raise ValueError(f"Material not found: {mat_name}")
        info: dict = {"name": mat.name, "users": mat.users, "use_nodes": mat.use_nodes}
        if mat.use_nodes and mat.node_tree:
            bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if bsdf:
                for key in ("Base Color", "Metallic", "Roughness", "Alpha", "Emission Strength"):
                    inp = bsdf.inputs.get(key)
                    if inp and hasattr(inp, "default_value"):
                        val = inp.default_value
                        info[key.lower().replace(" ", "_")] = (
                            [round(float(x), 4) for x in val] if hasattr(val, "__len__") else round(float(val), 4)
                        )
        return info

    if action in {"create", "update"}:
        _safe_undo_push(f"GameDevHarness Material {action}: {mat_name}")
        mat = bpy.data.materials.get(mat_name)
        if action == "create" and mat is None:
            mat = bpy.data.materials.new(name=mat_name)
        elif mat is None:
            raise ValueError(f"Material not found: {mat_name}")

        mat.use_nodes = True
        tree = mat.node_tree
        bsdf = next((n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None:
            tree.nodes.clear()
            bsdf = tree.nodes.new("ShaderNodeBsdfPrincipled")
            out_node = tree.nodes.new("ShaderNodeOutputMaterial")
            out_node.location = (300, 0)
            tree.links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])

        if args.get("base_color") is not None and "Base Color" in bsdf.inputs:
            bsdf.inputs["Base Color"].default_value = _parse_color(args["base_color"])
        if args.get("metallic") is not None and "Metallic" in bsdf.inputs:
            bsdf.inputs["Metallic"].default_value = max(0.0, min(1.0, float(args["metallic"])))
        if args.get("roughness") is not None and "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = max(0.0, min(1.0, float(args["roughness"])))
        if args.get("alpha") is not None and "Alpha" in bsdf.inputs:
            bsdf.inputs["Alpha"].default_value = max(0.0, min(1.0, float(args["alpha"])))
        if args.get("emission_color") is not None:
            em_inp = bsdf.inputs.get("Emission Color") or bsdf.inputs.get("Emission")
            if em_inp is not None:
                em_inp.default_value = _parse_color(args["emission_color"])
        if args.get("emission_strength") is not None and "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = max(0.0, float(args["emission_strength"]))

        def _connect_tex(param_key: str, input_name: str, colorspace: str, is_normal: bool = False, y_pos: int = 0) -> None:
            tex_path = args.get(param_key)
            if not tex_path or input_name not in bsdf.inputs:
                return
            img = _load_image_texture(str(tex_path), workspace, colorspace=colorspace)
            tex_node = tree.nodes.new("ShaderNodeTexImage")
            tex_node.image = img
            tex_node.location = (-520, y_pos)
            if is_normal:
                nmap = tree.nodes.new("ShaderNodeNormalMap")
                nmap.location = (-240, y_pos)
                tree.links.new(tex_node.outputs["Color"], nmap.inputs["Color"])
                tree.links.new(nmap.outputs["Normal"], bsdf.inputs[input_name])
            else:
                tree.links.new(tex_node.outputs["Color"], bsdf.inputs[input_name])

        _connect_tex("base_color_map", "Base Color", "sRGB", y_pos=260)
        _connect_tex("metallic_map", "Metallic", "Non-Color", y_pos=0)
        _connect_tex("roughness_map", "Roughness", "Non-Color", y_pos=-240)
        _connect_tex("normal_map", "Normal", "Non-Color", is_normal=True, y_pos=-480)

        assigned = []
        if args.get("objects"):
            slot_idx = args.get("slot_index")
            for obj_name in args["objects"]:
                obj = bpy.data.objects.get(obj_name)
                if obj is None or not hasattr(obj.data, "materials"):
                    continue
                if slot_idx is not None and 0 <= int(slot_idx) < len(obj.data.materials):
                    obj.data.materials[int(slot_idx)] = mat
                elif len(obj.data.materials) == 0:
                    obj.data.materials.append(mat)
                else:
                    obj.data.materials[0] = mat
                assigned.append(obj.name)
        _safe_undo_push(f"GameDevHarness Material Done: {mat_name}")
        return {"ok": True, "action": action, "material": mat.name, "assigned_objects": assigned}

    if action == "assign":
        mat = bpy.data.materials.get(mat_name)
        if mat is None:
            raise ValueError(f"Material not found: {mat_name}")
        targets = _resolve_mesh_targets(args.get("objects"), mesh_only=True)
        if not targets:
            raise ValueError("No target mesh objects found.")
        slot_idx = args.get("slot_index")
        _safe_undo_push(f"GameDevHarness Assign Material: {mat_name}")
        assigned = []
        for obj in targets:
            if slot_idx is not None and 0 <= int(slot_idx) < len(obj.data.materials):
                obj.data.materials[int(slot_idx)] = mat
            elif len(obj.data.materials) == 0:
                obj.data.materials.append(mat)
            else:
                obj.data.materials[0] = mat
            assigned.append(obj.name)
        return {"ok": True, "action": "assign", "material": mat.name, "assigned_objects": assigned}

    raise ValueError("action must be list, info, create, update, or assign.")


def _combined_bbox(objects: list) -> tuple[Vector, Vector]:
    mins = []
    maxs = []
    for obj in objects:
        if obj.type not in {"MESH", "CURVE", "SURFACE", "FONT", "META"}:
            continue
        bmin, bmax = _world_bbox(obj)
        mins.append(bmin)
        maxs.append(bmax)
    if not mins:
        return Vector((-1.0, -1.0, 0.0)), Vector((1.0, 1.0, 2.0))
    return (
        Vector((min(v.x for v in mins), min(v.y for v in mins), min(v.z for v in mins))),
        Vector((max(v.x for v in maxs), max(v.y for v in maxs), max(v.z for v in maxs))),
    )


def _aim_camera_at(cam_obj, target: Vector, cam_pos: Vector) -> None:
    cam_obj.location = cam_pos
    direction = (target - cam_pos).normalized()
    quat = direction.to_track_quat("-Z", "Y")
    cam_obj.rotation_euler = quat.to_euler()


def _cmd_capture_view(args: dict) -> dict:
    view = str(args.get("view") or "multi_angle").strip().lower()
    if view not in {"multi_angle", "camera", "viewport"}:
        raise ValueError("view must be multi_angle, camera, or viewport.")

    workspace = args.get("_workspace")
    out_dir = (
        Path(workspace).resolve() / "Temp" / "GameDevHarness_Captures"
        if workspace
        else Path(tempfile.gettempdir()) / "GameDevHarness_Captures"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    suffix = secrets.token_hex(3)

    scene = bpy.context.scene
    names = args.get("objects")
    targets = _resolve_mesh_targets(names, mesh_only=True) if names else [
        o for o in scene.objects if o.type in {"MESH", "CURVE", "FONT"} and not o.hide_viewport
    ]
    bmin, bmax = _combined_bbox(targets)
    center = (bmin + bmax) * 0.5
    size = bmax - bmin
    radius = max(0.25, size.length * 0.55)
    dist = radius * 2.55

    # Save current render settings so we leave the user's scene untouched
    prev_engine = scene.render.engine
    prev_res_x = scene.render.resolution_x
    prev_res_y = scene.render.resolution_y
    prev_res_pct = scene.render.resolution_percentage
    prev_fmt = scene.render.image_settings.file_format
    prev_cam = scene.camera
    prev_filepath = scene.render.filepath

    temp_objects = []
    temp_data = []
    try:
        scene.render.engine = _resolve_render_engine()
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"

        # Add neutral studio key+fill lights only if the scene currently has no visible lights
        has_lights = any(o.type == "LIGHT" and not o.hide_render for o in scene.objects)
        if not has_lights:
            for l_name, l_energy, l_pos in (
                ("GDH_TempKey", 800.0 * max(1.0, radius * radius), center + Vector((dist, -dist, dist * 1.1))),
                ("GDH_TempFill", 350.0 * max(1.0, radius * radius), center + Vector((-dist, dist * 0.6, dist * 0.6))),
            ):
                ldata = bpy.data.lights.new(name=l_name, type="AREA")
                ldata.energy = l_energy
                ldata.size = max(1.0, radius * 1.5)
                lobj = bpy.data.objects.new(name=l_name, object_data=ldata)
                scene.collection.objects.link(lobj)
                _aim_camera_at(lobj, center, l_pos)
                temp_objects.append(lobj)
                temp_data.append(ldata)

        if view == "multi_angle":
            tile_size = max(256, min(768, int(args.get("tile_size") or 512)))
            scene.render.resolution_x = tile_size
            scene.render.resolution_y = tile_size

            cam_data = bpy.data.cameras.new(name="GDH_TempCam")
            cam_data.lens = 50.0
            cam_data.clip_start = max(0.01, radius * 0.01)
            cam_data.clip_end = max(1000.0, dist * 10.0)
            cam_obj = bpy.data.objects.new(name="GDH_TempCam", object_data=cam_data)
            scene.collection.objects.link(cam_obj)
            temp_objects.append(cam_obj)
            temp_data.append(cam_data)
            scene.camera = cam_obj

            angles = [
                ("Front", Vector((0.45, -1.0, 0.35)).normalized()),
                ("Right", Vector((1.0, 0.25, 0.30)).normalized()),
                ("Back", Vector((-0.45, 1.0, 0.35)).normalized()),
                ("Top", Vector((0.15, -0.35, 1.0)).normalized()),
            ]
            tile_paths = []
            for label, direction in angles:
                _aim_camera_at(cam_obj, center, center + direction * dist)
                tile_file = out_dir / f"_tile_{stamp}_{suffix}_{label.lower()}.png"
                scene.render.filepath = str(tile_file)
                bpy.ops.render.render(write_still=True)
                tile_paths.append({"label": label, "path": str(tile_file)})

            return {
                "view": "multi_angle",
                "render_engine": scene.render.engine,
                "tile_size": tile_size,
                "tile_paths": tile_paths,
                "out_path": str(out_dir / f"blender_multi_{stamp}_{suffix}.jpg"),
                "target_objects": [o.name for o in targets[:12]],
            }

        # Single camera or viewport render
        width = max(320, min(1920, int(args.get("width") or 1024)))
        height = max(240, min(1200, int(args.get("height") or 768)))
        scene.render.resolution_x = width
        scene.render.resolution_y = height
        out_file = out_dir / f"blender_{view}_{stamp}_{suffix}.png"
        scene.render.filepath = str(out_file)

        if view == "viewport" and not bpy.app.background and bpy.context.window_manager:
            rendered_vp = False
            for win in bpy.context.window_manager.windows:
                for area in win.screen.areas:
                    if area.type == "VIEW_3D":
                        region = next((r for r in area.regions if r.type == "WINDOW"), None)
                        if region:
                            with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region):
                                bpy.ops.render.opengl(write_still=True)
                            rendered_vp = True
                            break
                if rendered_vp:
                    break
            if rendered_vp and out_file.is_file():
                return {
                    "view": "viewport",
                    "render_engine": "VIEWPORT_OPENGL",
                    "width": width,
                    "height": height,
                    "path": str(out_file),
                }

        # Camera view (or viewport fallback in background mode)
        if scene.camera is None:
            cam_data = bpy.data.cameras.new(name="GDH_TempCam")
            cam_data.lens = 50.0
            cam_obj = bpy.data.objects.new(name="GDH_TempCam", object_data=cam_data)
            scene.collection.objects.link(cam_obj)
            temp_objects.append(cam_obj)
            temp_data.append(cam_data)
            _aim_camera_at(cam_obj, center, center + Vector((0.55, -1.0, 0.45)).normalized() * dist)
            scene.camera = cam_obj
        bpy.ops.render.render(write_still=True)
        return {
            "view": view,
            "render_engine": scene.render.engine,
            "width": width,
            "height": height,
            "path": str(out_file),
        }
    finally:
        scene.camera = prev_cam
        scene.render.engine = prev_engine
        scene.render.resolution_x = prev_res_x
        scene.render.resolution_y = prev_res_y
        scene.render.resolution_percentage = prev_res_pct
        scene.render.image_settings.file_format = prev_fmt
        scene.render.filepath = prev_filepath
        for obj in temp_objects:
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except Exception:
                pass
        for data_block in temp_data:
            try:
                if isinstance(data_block, bpy.types.Camera):
                    bpy.data.cameras.remove(data_block)
                elif isinstance(data_block, bpy.types.Light):
                    bpy.data.lights.remove(data_block)
            except Exception:
                pass


def _cmd_import_asset(args: dict) -> dict:
    path = _resolve_workspace_path(str(args.get("path") or ""), args.get("_workspace"))
    if not path.is_file():
        raise ValueError(f"Asset file not found: {path}")
    ext = path.suffix.lower()
    before = set(bpy.data.objects.keys())
    _safe_undo_push(f"GameDevHarness Import: {path.name}")

    if ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    elif ext in {".glb", ".gltf"}:
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=str(path))
        else:
            bpy.ops.import_scene.obj(filepath=str(path))
    else:
        raise ValueError(f"Unsupported asset format: {ext} (supported: .fbx, .glb, .gltf, .obj).")

    bpy.context.view_layer.update()
    imported = sorted(set(bpy.data.objects.keys()) - before)
    summary = []
    for name in imported[:30]:
        obj = bpy.data.objects.get(name)
        if obj:
            summary.append({
                "name": obj.name,
                "type": obj.type,
                "triangles": _mesh_tri_count(obj),
                "dimensions_m": [round(v, 4) for v in obj.dimensions],
            })
    return {"ok": True, "path": str(path), "imported_count": len(imported), "objects": summary}


def _cmd_export_unity(args: dict) -> dict:
    raw_path = str(args.get("output_path") or "").strip()
    if not raw_path:
        raise ValueError("Provide output_path (e.g. Assets/Models/Crate.fbx).")
    fmt = str(args.get("format") or "").strip().lower()
    out_path = _resolve_workspace_path(raw_path, args.get("_workspace"))
    if not fmt:
        fmt = "glb" if out_path.suffix.lower() in {".glb", ".gltf"} else "fbx"
    if fmt not in {"fbx", "glb"}:
        raise ValueError("format must be fbx or glb.")
    if fmt == "fbx" and out_path.suffix.lower() != ".fbx":
        out_path = out_path.with_suffix(".fbx")
    elif fmt == "glb" and out_path.suffix.lower() not in {".glb", ".gltf"}:
        out_path = out_path.with_suffix(".glb")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    names = args.get("objects")
    selected_only = bool(args.get("selected_only", bool(names)))
    embed_textures = bool(args.get("embed_textures", True))
    apply_modifiers = bool(args.get("apply_modifiers", True))
    bake_anim = bool(args.get("bake_anim", False))

    prev_selected = list(bpy.context.selected_objects)
    prev_active = bpy.context.view_layer.objects.active
    try:
        if names:
            export_targets = _resolve_mesh_targets(names, mesh_only=False)
            _select_only(export_targets)
            selected_only = True
        elif selected_only:
            export_targets = list(bpy.context.selected_objects)
            if not export_targets:
                raise ValueError("No objects selected for export. Pass objects=[...] or set selected_only=false.")
        else:
            export_targets = [o for o in bpy.context.scene.objects if o.type in {"MESH", "ARMATURE", "EMPTY"}]
            if not export_targets:
                raise ValueError("No exportable objects (MESH/ARMATURE/EMPTY) in scene.")
            _select_only(export_targets)
            selected_only = True

        if fmt == "fbx":
            if not hasattr(bpy.ops.export_scene, "fbx"):
                raise RuntimeError("Blender FBX exporter (io_scene_fbx) is unavailable.")
            bpy.ops.export_scene.fbx(
                filepath=str(out_path),
                use_selection=selected_only,
                object_types={"MESH", "ARMATURE", "EMPTY"},
                apply_scale_options="FBX_SCALE_ALL",
                apply_unit_scale=True,
                use_space_transform=True,
                axis_forward="-Z",
                axis_up="Y",
                use_mesh_modifiers=apply_modifiers,
                mesh_smooth_type="FACE",
                path_mode="COPY" if embed_textures else "AUTO",
                embed_textures=embed_textures,
                bake_anim=bake_anim,
            )
        else:
            if not hasattr(bpy.ops.export_scene, "gltf"):
                raise RuntimeError("Blender glTF exporter (io_scene_gltf2) is unavailable.")
            bpy.ops.export_scene.gltf(
                filepath=str(out_path),
                export_format="GLB",
                use_selection=selected_only,
                export_yup=True,
                export_apply=apply_modifiers,
                export_animations=bake_anim,
            )
    finally:
        _select_only(prev_selected)
        if prev_active is not None:
            try:
                bpy.context.view_layer.objects.active = prev_active
            except Exception:
                pass

    if not out_path.is_file():
        raise RuntimeError(f"Export finished without writing file: {out_path}")

    mesh_targets = [o for o in export_targets if o.type == "MESH"]
    total_tris = sum(_mesh_tri_count(o) for o in mesh_targets)
    warnings = []
    for o in mesh_targets:
        if any(s < 0 for s in o.scale):
            warnings.append(f"{o.name} has negative scale")
        if len(o.data.uv_layers) == 0:
            warnings.append(f"{o.name} has no UV map")

    return {
        "ok": True,
        "format": fmt,
        "output_path": str(out_path),
        "size_bytes": out_path.stat().st_size,
        "exported_objects": [o.name for o in export_targets],
        "total_triangles": total_tris,
        "warnings": warnings,
    }


def _cmd_select_object(args: dict) -> dict:
    if args.get("clear") is True:
        _select_only([])
        return {"ok": True, "selected_objects": []}
    names = args.get("names")
    if not names and args.get("name"):
        names = [args["name"]]
    targets = _resolve_mesh_targets(names, mesh_only=False)
    if args.get("visible") is not None:
        hide = not bool(args["visible"])
        for obj in targets:
            obj.hide_viewport = hide
            obj.hide_render = hide
    _select_only(targets)
    return {
        "ok": True,
        "selected_objects": [o.name for o in targets],
        "active_object": targets[0].name if targets else "",
    }


def _cmd_file(args: dict) -> dict:
    action = str(args.get("action") or "").strip().lower()
    workspace = args.get("_workspace")
    if action == "new":
        use_empty = bool(args.get("use_empty", True))
        bpy.ops.wm.read_factory_settings(use_empty=use_empty)
        return {"ok": True, "action": "new", "object_count": len(bpy.context.scene.objects)}
    if action == "open":
        path = _resolve_workspace_path(str(args.get("path") or ""), workspace)
        if not path.is_file():
            raise ValueError(f"Blend file not found: {path}")
        bpy.ops.wm.open_mainfile(filepath=str(path))
        return {"ok": True, "action": "open", "filepath": bpy.data.filepath, "object_count": len(bpy.context.scene.objects)}
    if action in {"save", "save_as"}:
        raw = str(args.get("path") or "").strip()
        if raw:
            path = _resolve_workspace_path(raw, workspace)
            if path.suffix.lower() != ".blend":
                path = path.with_suffix(".blend")
            path.parent.mkdir(parents=True, exist_ok=True)
            bpy.ops.wm.save_as_mainfile(filepath=str(path))
        else:
            if not bpy.data.filepath:
                raise ValueError("Current .blend file has never been saved; provide path.")
            bpy.ops.wm.save_mainfile()
        return {"ok": True, "action": action, "filepath": bpy.data.filepath}
    raise ValueError("action must be new, open, save, or save_as.")


_HANDLERS = {
    "blender_live_status": _cmd_live_status,
    "blender_status": _cmd_live_status,
    "blender_scene_info": _cmd_scene_info,
    "blender_inspect_object": _cmd_inspect_object,
    "blender_audit_mesh": _cmd_audit_mesh,
    "blender_run_python": _cmd_run_python,
    "blender_fix_mesh": _cmd_fix_mesh,
    "blender_material": _cmd_material,
    "blender_capture_view": _cmd_capture_view,
    "blender_import_asset": _cmd_import_asset,
    "blender_export_unity": _cmd_export_unity,
    "blender_select_object": _cmd_select_object,
    "blender_file": _cmd_file,
}


def dispatch_command(operation: str, arguments: dict) -> dict:
    """Direct entrypoint used both by the socket timer loop and offline Blender tests."""
    handler = _HANDLERS.get(operation)
    if handler is None:
        raise ValueError(f"Unknown Blender operation: {operation}")
    return handler(arguments or {})


def _drain_queue() -> float | None:
    if _stop_event.is_set():
        return None
    processed = 0
    while processed < 8:
        try:
            operation, arguments, done_event, holder = _request_queue.get_nowait()
        except queue.Empty:
            break
        try:
            holder["result"] = dispatch_command(operation, arguments)
        except Exception as exc:
            holder["error"] = str(exc)
        finally:
            done_event.set()
        processed += 1
    return 0.05


def _handle_client(conn: socket.socket) -> None:
    try:
        conn.settimeout(30.0)
        req = _read_frame(conn)
        if req.get("token") != _bridge_token:
            _write_frame(conn, {"error": "Invalid GameDevHarness bridge token."})
            return
        op = str(req.get("operation") or "")
        args = req.get("arguments") or {}
        timeout = 60.0 if op in {"blender_capture_view", "blender_export_unity", "blender_run_python", "blender_import_asset"} else 20.0
        done = threading.Event()
        holder: dict = {}
        _request_queue.put((op, args, done, holder))
        if not done.wait(timeout=timeout):
            _write_frame(conn, {"error": f"Blender operation '{op}' timed out after {int(timeout)}s."})
            return
        if "error" in holder:
            _write_frame(conn, {"error": holder["error"]})
        else:
            _write_frame(conn, {"result": holder.get("result", {})})
    except Exception as exc:
        try:
            _write_frame(conn, {"error": str(exc)})
        except Exception:
            pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _accept_loop(sock: socket.socket) -> None:
    while not _stop_event.is_set():
        try:
            conn, _addr = sock.accept()
        except socket.timeout:
            continue
        except OSError:
            break
        t = threading.Thread(target=_handle_client, args=(conn,), daemon=True)
        t.start()


def start_bridge() -> None:
    global _server_socket, _server_thread, _bridge_token, _bridge_port, _timer_registered
    with _server_lock:
        if _server_socket is not None:
            return
        _stop_event.clear()
        _bridge_token = secrets.token_hex(16)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(8)
        sock.settimeout(0.5)
        _bridge_port = sock.getsockname()[1]
        _server_socket = sock
        _write_bridge_descriptor(_bridge_port, _bridge_token)
        _server_thread = threading.Thread(target=_accept_loop, args=(sock,), daemon=True)
        _server_thread.start()
        if not _timer_registered and not bpy.app.background:
            bpy.app.timers.register(_drain_queue, first_interval=0.05, persistent=True)
            _timer_registered = True


def stop_bridge() -> None:
    global _server_socket, _server_thread, _bridge_port, _timer_registered
    with _server_lock:
        _stop_event.set()
        if _server_socket is not None:
            try:
                _server_socket.close()
            except OSError:
                pass
            _server_socket = None
        _bridge_port = 0
        _server_thread = None
        if _timer_registered:
            try:
                if bpy.app.timers.is_registered(_drain_queue):
                    bpy.app.timers.unregister(_drain_queue)
            except Exception:
                pass
            _timer_registered = False
        _remove_bridge_descriptor()


class GDH_OT_RestartBridge(bpy.types.Operator):
    bl_idname = "gamedevharness.restart_bridge"
    bl_label = "Restart Bridge"
    bl_description = "Restart the GameDevHarness local bridge server"

    def execute(self, context):
        stop_bridge()
        start_bridge()
        self.report({"INFO"}, f"GameDevHarness bridge listening on 127.0.0.1:{_bridge_port}")
        return {"FINISHED"}


class GDH_PT_BridgePanel(bpy.types.Panel):
    bl_label = "GameDevHarness"
    bl_idname = "GDH_PT_bridge_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "GameDevHarness"

    def draw(self, context):
        layout = self.layout
        if _server_socket is not None and _bridge_port:
            layout.label(text=f"Status: Listening (:{_bridge_port})")
        else:
            layout.label(text="Status: Stopped")
        layout.label(text=f"Plugin v{ADDON_VERSION}")
        layout.operator("gamedevharness.restart_bridge", text="Restart Bridge")


_CLASSES = (GDH_OT_RestartBridge, GDH_PT_BridgePanel)


def register() -> None:
    for cls in _CLASSES:
        try:
            bpy.utils.register_class(cls)
        except Exception:
            pass
    atexit.register(_remove_bridge_descriptor)
    if not bpy.app.background:
        start_bridge()


def unregister() -> None:
    stop_bridge()
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
