from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from harness.desktop import server
from harness.desktop.agents import AgentPermissions
from harness.desktop.blender_mcp import BLENDER_MCP_ID, blender_connection, stitch_multi_angle_tiles
from harness.desktop.blender_project import BLENDER_PLUGIN_SOURCE, blender_plugin_status, install_blender_plugin
from harness.mcp import blender_relay


def test_blender_relay_stdio_lists_all_11_tools():
    proc = subprocess.Popen(
        [sys.executable, str(Path(blender_relay.__file__).resolve())],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        payload = (
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"
            + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) + "\n"
        )
        proc.stdin.write(payload.encode("utf-8"))
        proc.stdin.flush()
        proc.stdin.close()
        lines = [line.decode("utf-8").strip() for line in proc.stdout.readlines() if line.strip()]
        assert len(lines) >= 2
        r1 = json.loads(lines[0])
        r2 = json.loads(lines[1])
        assert r1["id"] == 1 and "protocolVersion" in r1["result"]
        names = [tool["name"] for tool in r2["result"]["tools"]]
        assert len(names) == 11
        for expected in (
            "blender_scene_info",
            "blender_inspect_object",
            "blender_audit_mesh",
            "blender_run_python",
            "blender_fix_mesh",
            "blender_material",
            "blender_capture_view",
            "blender_import_asset",
            "blender_export_unity",
            "blender_select_object",
            "blender_file",
        ):
            assert expected in names
    finally:
        proc.wait(timeout=5)


def test_blender_relay_coerce_int():
    assert blender_relay._coerce_int(4.0) == 4
    assert blender_relay._coerce_int("12") == 12
    assert blender_relay._coerce_int("12.0") == 12


def test_stitch_multi_angle_tiles(tmp_path):
    from PIL import Image

    tiles = []
    colors = [(180, 60, 60), (60, 180, 60), (60, 60, 180), (180, 180, 60)]
    for label, color in zip(("Front", "Right", "Back", "Top"), colors):
        tile_path = tmp_path / f"{label}.png"
        Image.new("RGB", (128, 128), color).save(tile_path, format="PNG")
        tiles.append({"label": label, "path": str(tile_path)})

    out_path = tmp_path / "sheet.jpg"
    stitched, w, h = stitch_multi_angle_tiles(tiles, out_path, tile_size=256)
    assert stitched == out_path and out_path.is_file()
    assert w == 516 and h == 516
    # Temporary tile PNGs should be cleaned up
    assert not any(Path(entry["path"]).exists() for entry in tiles)
    with Image.open(out_path) as im:
        assert im.format == "JPEG"
        assert im.size == (516, 516)


def test_blender_plugin_status_and_install(tmp_path, monkeypatch):
    fake_config_root = tmp_path / "BlenderConfig"
    (fake_config_root / "5.2" / "scripts" / "addons").mkdir(parents=True)

    monkeypatch.setattr("harness.desktop.blender_project._user_blender_config_root", lambda: fake_config_root)
    monkeypatch.setattr("harness.desktop.blender_project._scan_windows_drives_for_blender", lambda: [])

    st1 = blender_plugin_status()
    assert st1["status"] == "not_installed"
    assert st1["primary_version"] == "5.2"

    res = install_blender_plugin()
    assert res["installed"] is True
    assert res["version"] == "5.2"
    target = Path(res["addon_path"])
    assert target.is_file()
    assert target.read_bytes() == BLENDER_PLUGIN_SOURCE.read_bytes()

    st2 = blender_plugin_status()
    assert st2["status"] == "up_to_date"


def test_agent_permissions_backward_compatible_with_legacy_json():
    legacy = AgentPermissions.model_validate({
        "read_files": True,
        "write_files": "allow",
        "shell": "allow",
        "unity_edits": "allow",
    })
    assert legacy.blender_edits == "ask"


def test_desktop_blender_preset_and_ws_and_mcp_routes(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(server, "probe_blender_status", lambda: {
        "connected": True,
        "blender_version": "5.2.3 LTS",
        "addon_version": "0.1.0",
        "filepath": str(tmp_path / "Prop.blend"),
        "is_dirty": False,
        "scene": "Scene",
        "render_engine": "BLENDER_EEVEE",
        "active_object": "Crate",
        "object_count": 3,
        "mesh_count": 1,
        "total_triangles": 120,
    })
    monkeypatch.setattr(server, "audit_blender_mesh", lambda max_triangles=50_000: {
        "scanned_meshes": 1,
        "total_triangles": 120,
        "error_count": 0,
        "warning_count": 1,
        "issue_count": 1,
        "issues": [{"object": "Crate", "severity": "warn", "code": "missing_uv", "detail": "缺少 UV"}],
    })

    app = server.create_app(default_workspace=tmp_path)
    with TestClient(app, base_url="http://localhost") as client:
        # 1. HTTP /api/mcp add_blender
        resp = client.post("/api/mcp", json={"action": "add_blender"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["blender_available"] is True
        assert body["blender_id"] == BLENDER_MCP_ID
        ids = {conn["id"] for conn in body["connections"]}
        assert BLENDER_MCP_ID in ids

        # Built-in Blender connection rejects manual save overwrite
        bad = client.post("/api/mcp", json={"action": "save", "id": BLENDER_MCP_ID, "connection": {"name": "x"}})
        assert bad.status_code == 400

        # 2. WS create_agent with preset="blender", blender_status, audit_blender_mesh
        with client.websocket_connect("/ws") as ws:
            init = ws.receive_json()
            assert init["blender_mcp_id"] == BLENDER_MCP_ID
            assert init["app_info"]["blender_tool_count"] == 11
            assert "blender-modeling" in init["skill_pool"]

            ws.send_json({
                "type": "create_agent",
                "name": "BlenderAgent",
                "parent": init["agent_parent"],
                "preset": "blender",
            })
            created = ws.receive_json()
            assert created["type"] == "session_info"
            agent = created["agent"]
            assert agent["name"] == "BlenderAgent"
            assert "blender-modeling" in agent["skills"]
            assert agent["permissions"]["blender_edits"] == "allow"
            assert agent["permissions"]["write_files"] == "allow"
            assert agent["permissions"]["shell"] == "allow"
            assert set(agent["mcp_tools"][BLENDER_MCP_ID]) == {t.name for t in blender_connection().tools}

            ws.send_json({"type": "blender_status"})
            status = ws.receive_json()
            assert status["type"] == "blender_status"
            assert status["connected"] is True
            assert status["blender_version"] == "5.2.3 LTS"
            assert status["total_triangles"] == 120

            ws.send_json({"type": "audit_blender_mesh", "max_triangles": 30000})
            audit = ws.receive_json()
            assert audit["type"] == "blender_audit_result"
            assert audit["scanned_meshes"] == 1
            assert audit["warning_count"] == 1

            launched_calls = []
            monkeypatch.setattr(
                "harness.desktop.ws_handler.launch_blender",
                lambda custom_exe=None: (launched_calls.append(custom_exe) or {
                    "launched": True, "version": "5.2", "executable": r"H:\Blender\blender.exe",
                }),
            )
            ws.send_json({"type": "launch_blender"})
            launched = ws.receive_json()
            assert launched["type"] == "blender_launched"
            assert launched["launched"] is True
            assert launched["version"] == "5.2"
            assert launched_calls == [None]
