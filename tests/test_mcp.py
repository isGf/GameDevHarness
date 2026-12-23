import json
import os
import sys

import httpx
import pytest
from fastapi.testclient import TestClient

from harness.core.provider import ModelProvider
from harness.core.types import ModelResponse, ToolCall
from harness.desktop import server
from harness.desktop.unity_mcp import UNITY_MCP_ID
from harness.mcp import unity_relay
from harness.mcp.client import McpClient
from harness.mcp.config import McpServerConfig


@pytest.mark.skipif(os.name != "nt", reason="Unity named pipes require Windows")
def test_enable_unity_for_current_agent_with_plugin_already_installed(tmp_path, monkeypatch):
    project = tmp_path / "UnityProject"
    for name in ("Assets", "Packages", "ProjectSettings"):
        (project / name).mkdir(parents=True)
    (project / "ProjectSettings" / "ProjectVersion.txt").write_text(
        "m_EditorVersion: 2022.3.62f3c1\n", encoding="utf-8",
    )
    seen = []

    class Provider(ModelProvider):
        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            seen.append({tool.name for tool in tools if tool.name.startswith("unity_")})
            return ModelResponse(content="Done")

    monkeypatch.setattr(server, "create_provider", lambda **_: Provider(model="fixture"))
    checked = []

    async def check_connection(workspace):
        checked.append(workspace)

    monkeypatch.setattr(server, "check_unity_connection", check_connection)
    with TestClient(server.create_app(default_workspace=tmp_path), base_url="http://localhost") as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()

            def choose_project():
                ws.send_json({"type": "set_workspace", "workspace": str(project)})
                assert ws.receive_json()["workspace"] == str(project)

            def run_query():
                ws.send_json({"type": "user_message", "text": "我现在选中的是什么物体？", "checkpoint_updates": True})
                assert ws.receive_json()["type"] == "checkpoint_started"
                assert ws.receive_json()["type"] == "text_delta"
                assert ws.receive_json()["type"] == "run_complete"

            choose_project()
            ws.send_json({"type": "check_unity_connection"})
            assert "尚未添加" in ws.receive_json()["error"]
            ws.send_json({"type": "install_unity_plugin", "enable_tools": True})
            assert ws.receive_json()["type"] == "session_error"
            ws.send_json({"type": "install_unity_plugin"})
            assert ws.receive_json() == {
                "type": "unity_plugin_installed", "installed": True, "tools_enabled": False,
            }
            assert client.post("/api/mcp", json={"action": "list"}).json()["connections"] == []

            ws.send_json({"type": "create_agent", "name": "Unity QA", "parent": str(tmp_path)})
            assert ws.receive_json()["agent"]["mcp_tools"] == {}
            choose_project()
            ws.send_json({"type": "install_unity_plugin", "enable_tools": True})
            assert ws.receive_json() == {
                "type": "unity_plugin_installed", "installed": False, "tools_enabled": True,
            }
            connection, = client.post("/api/mcp", json={"action": "list"}).json()["connections"]
            assert connection["id"] == UNITY_MCP_ID
            ws.send_json({"type": "check_unity_connection"})
            assert ws.receive_json() == {"type": "unity_connection_checked", "workspace": str(project)}
            assert checked == [project]
            run_query()
            assert seen[-1] == set(unity_relay.TOOLS)

            ws.send_json({"type": "create_agent", "name": "Other Agent", "parent": str(tmp_path)})
            assert ws.receive_json()["agent"]["mcp_tools"] == {}
            choose_project()
            ws.send_json({"type": "check_unity_connection"})
            assert "尚未授权" in ws.receive_json()["error"]
            assert checked == [project]
            run_query()
            assert seen[-1] == set()


def test_unity_relay_rejects_incomplete_coordinates(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(unity_relay, "exchange", lambda *args: calls.append(args) or {})
    for name in ("unity_preview_create_object", "unity_preview_transform"):
        for position in ({"x": 1, "y": 2}, {"x": True, "y": 2, "z": 3}, {"x": 1e100, "y": 2, "z": 3}):
            result = unity_relay.respond("tools/call", {"name": name, "arguments": {"position": position}}, tmp_path)
            assert result["isError"]
        result = unity_relay.respond("tools/call", {
            "name": name, "arguments": {"position": {"x": 1, "y": 2, "z": 3}},
        }, tmp_path)
        assert not result.get("isError")
    assert len(calls) == 2


def test_unity_relay_hierarchy_defaults_and_add_component_modes(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(unity_relay, "exchange", lambda project, name, args: calls.append((name, args)) or {})

    # Hierarchy defaults to direct_children=True for root scene listing
    res = unity_relay.respond("tools/call", {
        "name": "unity_hierarchy",
        "arguments": {"scope": "scene", "path": "Assets/Scenes/SampleScene.unity"},
    }, tmp_path)
    assert not res.get("isError")
    assert calls[-1] == ("unity_hierarchy", {
        "scope": "scene", "path": "Assets/Scenes/SampleScene.unity", "direct_children": True,
    })

    # Hierarchy with name_contains does NOT force direct_children=True
    res = unity_relay.respond("tools/call", {
        "name": "unity_hierarchy",
        "arguments": {"scope": "scene", "path": "Assets/Scenes/SampleScene.unity", "name_contains": "Spin"},
    }, tmp_path)
    assert not res.get("isError")
    assert calls[-1] == ("unity_hierarchy", {
        "scope": "scene", "path": "Assets/Scenes/SampleScene.unity", "name_contains": "Spin",
    })

    # Add component accepts selection OR (scope, path, object_id), rejects neither
    bad = unity_relay.respond("tools/call", {
        "name": "unity_preview_add_component",
        "arguments": {"script": "Assets/Scripts/AutoSpinner.cs", "bindings": []},
    }, tmp_path)
    assert bad["isError"]

    by_sel = unity_relay.respond("tools/call", {
        "name": "unity_preview_add_component",
        "arguments": {"selection": "abc", "script": "Assets/Scripts/AutoSpinner.cs", "bindings": []},
    }, tmp_path)
    assert not by_sel.get("isError")

    by_id = unity_relay.respond("tools/call", {
        "name": "unity_preview_add_component",
        "arguments": {
            "scope": "scene", "path": "Assets/Scenes/SampleScene.unity", "object_id": "-1240",
            "script": "Assets/Scripts/AutoSpinner.cs", "bindings": [],
        },
    }, tmp_path)
    assert not by_id.get("isError")


def test_unity_plugin_status_and_inplace_upgrade(tmp_path):
    from harness.desktop.unity_project import install_unity_plugin, unity_plugin_status
    from harness.safety.policy import SafetyPolicy

    for name in ("Assets", "Packages", "ProjectSettings"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 2022.3.62f3c1\n", encoding="utf-8")
    policy = SafetyPolicy(tmp_path)

    assert unity_plugin_status(policy) == "not_installed"
    assert install_unity_plugin(policy) is True
    assert unity_plugin_status(policy) == "up_to_date"
    assert install_unity_plugin(policy) is False

    # Simulate removing an added script -> update_available -> upgrades cleanly
    ops = tmp_path / "Packages" / "com.gamedevharness.unity" / "Editor" / "HarnessEditorOperations.cs"
    assert (tmp_path / "Packages" / "com.gamedevharness.unity" / "package.json").is_file()
    assert (tmp_path / "Packages" / "com.gamedevharness.unity" / "Editor" / "GameDevHarness.UnityEditor.asmdef").is_file()
    ops.unlink()
    assert unity_plugin_status(policy) == "update_available"
    assert install_unity_plugin(policy) is True
    assert unity_plugin_status(policy) == "up_to_date"

    # Simulate user custom modification -> conflict
    ops.write_text("// user edited\n", encoding="utf-8")
    assert unity_plugin_status(policy) == "conflict"


def test_unity_relay_batch1_tools_validation(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(unity_relay, "exchange", lambda project, name, args: calls.append((name, args)) or {})

    # unity_refresh
    res = unity_relay.respond("tools/call", {"name": "unity_refresh", "arguments": {"wait_for_compile": False}}, tmp_path)
    assert not res.get("isError")
    assert calls[-1] == ("unity_refresh", {})

    # unity_preview_set_field: rejects missing value & object_ref, accepts object_ref and sets has_object_ref
    bad = unity_relay.respond("tools/call", {
        "name": "unity_preview_set_field",
        "arguments": {"scope": "scene", "path": "Assets/Scenes/Main.unity", "object_id": "10", "component_index": 1, "field": "target"},
    }, tmp_path)
    assert bad["isError"]

    ok_ref = unity_relay.respond("tools/call", {
        "name": "unity_preview_set_field",
        "arguments": {
            "scope": "scene", "path": "Assets/Scenes/Main.unity", "object_id": "10",
            "component_index": 1, "field": "target", "object_ref": {"asset_path": "Assets/Mat.mat"},
        },
    }, tmp_path)
    assert not ok_ref.get("isError")
    assert calls[-1][1]["has_object_ref"] is True

    # unity_preview_transform: rejects empty, injects has_euler/has_scale
    bad_tf = unity_relay.respond("tools/call", {
        "name": "unity_preview_transform",
        "arguments": {"scope": "scene", "path": "Assets/Scenes/Main.unity", "object_id": "10"},
    }, tmp_path)
    assert bad_tf["isError"]

    ok_tf = unity_relay.respond("tools/call", {
        "name": "unity_preview_transform",
        "arguments": {
            "scope": "scene", "path": "Assets/Scenes/Main.unity", "object_id": "10",
            "euler": {"x": 0, "y": 90, "z": 0}, "scale": {"x": 2, "y": 2, "z": 2},
        },
    }, tmp_path)
    assert not ok_tf.get("isError")
    assert calls[-1][1]["has_euler"] is True
    assert calls[-1][1]["has_scale"] is True
    assert "has_position" not in calls[-1][1]

    # unity_preview_reparent defaults world_position_stays=True
    ok_rep = unity_relay.respond("tools/call", {
        "name": "unity_preview_reparent",
        "arguments": {"scope": "scene", "path": "Assets/Scenes/Main.unity", "object_id": "10", "parent_id": ""},
    }, tmp_path)
    assert not ok_rep.get("isError")
    assert calls[-1][1]["world_position_stays"] is True

    # unity_preview_set_active requires bool
    assert unity_relay.respond("tools/call", {
        "name": "unity_preview_set_active",
        "arguments": {"scope": "scene", "path": "Assets/Scenes/Main.unity", "object_id": "10", "active": "true"},
    }, tmp_path)["isError"]
    assert not unity_relay.respond("tools/call", {
        "name": "unity_preview_set_active",
        "arguments": {"scope": "scene", "path": "Assets/Scenes/Main.unity", "object_id": "10", "active": False},
    }, tmp_path).get("isError")

    # unity_preview_instantiate_prefab, remove_component, delete_object
    ok_inst = unity_relay.respond("tools/call", {
        "name": "unity_preview_instantiate_prefab",
        "arguments": {
            "scope": "scene", "path": "Assets/Scenes/Main.unity", "object_id": "",
            "asset_path": "Assets/Prefabs/Bot.prefab", "position": {"x": 1, "y": 0, "z": 2},
        },
    }, tmp_path)
    assert not ok_inst.get("isError")
    assert calls[-1][1]["has_position"] is True
    assert "has_euler" not in calls[-1][1]

    for extra_name, extra_args in (
        ("unity_preview_remove_component", {"scope": "scene", "path": "Assets/Scenes/Main.unity", "object_id": "10", "component_index": 2}),
        ("unity_preview_delete_object", {"scope": "scene", "path": "Assets/Scenes/Main.unity", "object_id": "10"}),
    ):
        assert not unity_relay.respond("tools/call", {"name": extra_name, "arguments": extra_args}, tmp_path).get("isError")


def test_desktop_unity_live_status_and_fallback(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server
    from harness.desktop.unity_mcp import probe_unity_status

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    project = tmp_path / "UnityGame"
    for folder in ("Assets", "Packages", "ProjectSettings"):
        (project / folder).mkdir(parents=True)
    (project / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 2022.3.62f3c1\n", encoding="utf-8")

    # Fallback when an older plugin doesn't recognize harness_unity_live_status
    def fake_exchange(proj, op, args):
        if op == unity_relay.LIVE_STATUS_REQUEST:
            raise unity_relay.EditorReplyError("Unknown Unity operation.")
        return {"compiling": False, "updating": False, "playing": True, "compilation_errors": 0, "compilation_warnings": 1}

    monkeypatch.setattr(unity_relay, "exchange", fake_exchange)
    probed = probe_unity_status(project)
    assert probed["connected"] is True
    assert probed["playing"] is True
    assert probed["compilation_errors"] == 0

    # WebSocket unity_status endpoint
    monkeypatch.setattr(server, "probe_unity_status", lambda folder: {
        "connected": True, "compiling": False, "updating": False, "playing": False,
        "compilation_errors": 2, "compilation_warnings": 0, "last_compilation": "failed", "scene": "SampleScene",
    })
    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "unity_status"})
            no_ws = ws.receive_json()
            assert no_ws["type"] == "unity_status"
            assert no_ws["is_unity"] is False

            ws.send_json({"type": "set_workspace", "workspace": str(project)})
            ws.receive_json()
            ws.send_json({"type": "unity_status"})
            live = ws.receive_json()
            assert live["type"] == "unity_status"
            assert live["is_unity"] is True
            assert live["connected"] is True
            assert live["compilation_errors"] == 2
            assert live["scene"] == "SampleScene"


def test_unity_find_references_scans_meta_guid(tmp_path):
    project = tmp_path / "UnityRefs"
    for folder in ("Assets/Scripts", "Assets/Scenes", "Assets/Prefabs", "Assets/HarnessWK/Editor", "Packages", "ProjectSettings"):
        (project / folder).mkdir(parents=True)
    (project / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 2022.3.62f3c1\n", encoding="utf-8")

    guid = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    (project / "Assets/Scripts/AutoSpinner.cs").write_text("public class AutoSpinner {}\n", encoding="utf-8")
    (project / "Assets/Scripts/AutoSpinner.cs.meta").write_text(
        f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8",
    )
    (project / "Assets/Scenes/SampleScene.unity").write_text(
        f"GameObject:\n  m_Name: EngineRoot\nMonoBehaviour:\n  m_Script: {{fileID: 11500000, guid: {guid}, type: 3}}\n",
        encoding="utf-8",
    )
    (project / "Assets/Prefabs/Turret.prefab").write_text(
        f"GameObject:\n  m_Name: TurretHead\nMonoBehaviour:\n  m_Script: {{fileID: 11500000, guid: {guid}, type: 3}}\n",
        encoding="utf-8",
    )
    (project / "Assets/Prefabs/Other.prefab").write_text("GameObject:\n  m_Name: Box\n", encoding="utf-8")
    (project / "Assets/HarnessWK/Editor/Ignored.asset").write_text(f"guid: {guid}\n", encoding="utf-8")

    res = unity_relay.respond(
        "tools/call",
        {"name": "unity_find_references", "arguments": {"asset_path": "Assets/Scripts/AutoSpinner.cs"}},
        project,
    )
    assert not res.get("isError")
    payload = json.loads(res["content"][0]["text"])
    assert payload["guid"] == guid
    assert payload["reference_count"] == 2
    paths = [item["path"] for item in payload["references"]]
    assert paths == ["Assets/Prefabs/Turret.prefab", "Assets/Scenes/SampleScene.unity"]
    assert payload["references"][1]["sample_objects"] == ["EngineRoot"]


@pytest.mark.asyncio
async def test_unity_capture_view_queues_image_for_vision_context(tmp_path):
    from harness.core.context import ContextManager
    from harness.desktop.unity_mcp import UnityMcp
    from harness.mcp.tools import McpArguments

    captures = tmp_path / "Temp" / "GameDevHarness_Captures"
    captures.mkdir(parents=True)
    jpg = captures / "scene_test.jpg"
    jpg.write_bytes(b"\xff\xd8\xff\xe0test-jpeg-bytes\xff\xd9")

    class FakeClient:
        async def call_tool(self, name, args):
            return json.dumps({
                "view": "scene", "path": "Temp/GameDevHarness_Captures/scene_test.jpg",
                "width": 960, "height": 540, "camera": "SceneCamera",
            })

    unity = UnityMcp()
    ctx = ContextManager(include_images=True)
    handler = unity._capture_handler(FakeClient(), tmp_path, on_capture=ctx.queue_tool_attachment, vision_enabled=True)
    result = json.loads(await handler(McpArguments()))
    assert result["vision_attached"] is True
    ctx.flush_tool_attachments()
    assert len(ctx.messages) == 1
    assert ctx.messages[0].role == "user"
    assert len(ctx.messages[0].attachments) == 1
    assert ctx.messages[0].attachments[0].media_type == "image/jpeg"

    # Non-vision model does not attach image and gets a helpful note
    ctx_no_vision = ContextManager(include_images=False)
    handler_no_vision = unity._capture_handler(
        FakeClient(), tmp_path, on_capture=ctx_no_vision.queue_tool_attachment, vision_enabled=False,
    )
    result_no_vision = json.loads(await handler_no_vision(McpArguments()))
    assert result_no_vision["vision_attached"] is False
    assert "未启用识图" in result_no_vision["note"]
    ctx_no_vision.flush_tool_attachments()
    assert ctx_no_vision.messages == []


def test_desktop_audit_unity_missing_websocket(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    project = tmp_path / "UnityAuditGame"
    for folder in ("Assets", "Packages", "ProjectSettings"):
        (project / folder).mkdir(parents=True)
    (project / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 2022.3.62f3c1\n", encoding="utf-8")

    monkeypatch.setattr(server, "audit_unity_missing", lambda folder: {
        "scanned_scenes": 1, "scanned_prefabs": 3, "scanned_objects": 28,
        "missing_script_count": 1, "missing_reference_count": 1, "truncated": False,
        "issues": [
            {"kind": "missing_script", "scope": "scene", "asset_path": "Assets/Scenes/SampleScene.unity",
             "hierarchy_path": "BrokenObj", "object_id": "42", "component": "#1", "field": "", "detail": "Missing script"},
            {"kind": "missing_reference", "scope": "prefab_asset", "asset_path": "Assets/Prefabs/Hero.prefab",
             "hierarchy_path": "Hero/Weapon", "object_id": "99", "component": "MeshRenderer",
             "field": "m_Materials.Array.data[0]", "detail": "Broken ref"},
        ],
    })

    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "audit_unity_missing"})
            err = ws.receive_json()
            assert err["type"] == "session_error"

            ws.send_json({"type": "set_workspace", "workspace": str(project)})
            ws.receive_json()
            ws.send_json({"type": "audit_unity_missing"})
            report = ws.receive_json()
            assert report["type"] == "unity_audit_result"
            assert report["missing_script_count"] == 1
            assert report["missing_reference_count"] == 1
            assert len(report["issues"]) == 2


def test_desktop_unity_panel_refresh_refs_and_worklog_preview(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from harness.desktop import server
    from harness.desktop.unity_worklog import WORKLOG_FILENAME

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    project = tmp_path / "UnityPanelGame"
    for folder in ("Assets/Scripts", "Assets/Scenes", "Packages", "ProjectSettings"):
        (project / folder).mkdir(parents=True)
    (project / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 2022.3.62f3c1\n", encoding="utf-8")

    guid = "11223344556677889900aabbccddeeff"
    (project / "Assets/Scripts/Player.cs").write_text("public class Player {}\n", encoding="utf-8")
    (project / "Assets/Scripts/Player.cs.meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8")
    (project / "Assets/Scenes/Main.unity").write_text(
        f"GameObject:\n  m_Name: HeroRoot\nMonoBehaviour:\n  m_Script: {{fileID: 11500000, guid: {guid}, type: 3}}\n",
        encoding="utf-8",
    )
    (project / WORKLOG_FILENAME).write_text(
        "# HarnessWK Unity 开发工作日志\n\n"
        "## [2026-12-08 14:00] 调整旋转中心\n\n"
        "- 修改 `Assets/Scripts/Player.cs`\n\n---\n\n"
        "## [2026-12-08 13:00] 初始化脚本\n\n"
        "- 新建 `Assets/Scripts/Player.cs`\n\n---\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(server, "refresh_unity_assets", lambda folder: {
        "connected": True, "compiling": True, "updating": False, "playing": False,
        "compilation_errors": 0, "compilation_warnings": 0, "last_compilation": "compiling", "scene": "Main",
    })

    with TestClient(server.create_app(default_workspace=tmp_path)) as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "set_workspace", "workspace": str(project)})
            ws.receive_json()

            # Refresh assets
            ws.send_json({"type": "refresh_unity_assets"})
            refreshed = ws.receive_json()
            assert refreshed["type"] == "unity_refreshed"
            assert refreshed["compiling"] is True
            assert refreshed["unity_version"] == "2022.3.62f3c1"

            # Find references (0-token GUID scan)
            ws.send_json({"type": "find_unity_references", "asset_path": "Assets/Scripts/Player.cs"})
            refs = ws.receive_json()
            assert refs["type"] == "unity_references_result"
            assert refs["reference_count"] == 1
            assert refs["references"][0]["path"] == "Assets/Scenes/Main.unity"

            # Worklog preview
            ws.send_json({"type": "unity_worklog_preview"})
            preview = ws.receive_json()
            assert preview["type"] == "unity_worklog_preview"
            assert preview["exists"] is True
            assert preview["total_entries"] == 2
            assert "调整旋转中心" in preview["entries"][0]["heading"]


def test_unity_worklog_auto_records_csharp_and_editor_actions(tmp_path, monkeypatch):
    from harness.desktop.unity_worklog import WORKLOG_FILENAME, record_unity_worklog

    project = tmp_path / "UnityDemo"
    for name in ("Assets", "Packages", "ProjectSettings"):
        (project / name).mkdir(parents=True)
    (project / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 2022.3.62f3c1\n", encoding="utf-8")

    # Pure chitchat (no file_change or unity_apply_edit) should not create worklog
    assert record_unity_worklog(
        project,
        user_task="你好",
        assistant_reply="你好！",
        model="gpt-test",
        agent_name="Unity开发助手",
        session_title="闲聊",
        run_events=[],
    ) is None
    assert not (project / WORKLOG_FILENAME).exists()

    # End-to-end via desktop server: write a C# script in Unity project -> worklog auto-generated
    revealed = []
    monkeypatch.setattr(server, "reveal_file", lambda path: revealed.append(path))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    class UnityWriteProvider(ModelProvider):
        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            if messages[-1].role == "user":
                return ModelResponse(tool_calls=[ToolCall(
                    id="w1",
                    name="write_file",
                    arguments={
                        "path": "Assets/Scripts/AutoSpinner.cs",
                        "content": (
                            "using UnityEngine;\n"
                            "public class AutoSpinner : MonoBehaviour {\n"
                            "    [Tooltip(\"旋转速度\")]\n"
                            "    public float speed = 45f;\n"
                            "    private void Update() { transform.Rotate(Vector3.up, speed * Time.deltaTime); }\n"
                            "}\n"
                        ),
                    },
                )])
            return ModelResponse(content="已创建 AutoSpinner.cs，挂到任意物体即可绕 Y 轴匀速旋转。")

    monkeypatch.setattr(server, "create_provider", lambda **_: UnityWriteProvider(model="gpt-test"))
    with TestClient(server.create_app(default_workspace=tmp_path), base_url="http://localhost") as client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "set_workspace", "workspace": str(project)})
            assert ws.receive_json()["workspace"] == str(project)
            ws.send_json({"type": "update_permissions", "auto_approve": True})
            ws.receive_json()
            ws.send_json({"type": "user_message", "text": "写一个 AutoSpinner.cs"})
            while True:
                ev = ws.receive_json()
                if ev["type"] == "run_complete":
                    break

            worklog = project / WORKLOG_FILENAME
            assert worklog.is_file()
            text = worklog.read_text(encoding="utf-8")
            assert "Assets/Scripts/AutoSpinner.cs" in text
            assert "class AutoSpinner : MonoBehaviour" in text
            assert "float speed = 45f" in text
            assert "旋转速度" in text
            assert "Update()" in text
            assert "绕 Y 轴匀速旋转" in text

            ws.send_json({"type": "open_unity_worklog"})
            opened = ws.receive_json()
            assert opened["type"] == "unity_worklog_opened"
            assert revealed == [worklog]


def test_desktop_mcp_isolates_tools_and_requires_approval(tmp_path, monkeypatch):
    fixture = tmp_path / "mcp_fixture.py"
    fixture.write_text(
        """
import json
import sys

for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    method = request["method"]
    if method == "initialize":
        result = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "Fixture"}}
    elif method == "tools/list":
        result = {"tools": [
            {"name": "read_scene", "description": "Scene query", "inputSchema": {
                "type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"],
            }},
            {"name": "edit_scene", "description": "Scene edit", "inputSchema": {"type": "object"}},
        ]}
    elif method == "tools/call":
        with open(sys.argv[1], "a", encoding="utf-8") as stream:
            stream.write(json.dumps(request["params"]) + "\\n")
        result = {"content": [{"type": "text", "text": "Scene info"}]}
    else:
        raise RuntimeError(method)
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
""".lstrip(), encoding="utf-8",
    )
    call_log = tmp_path / "calls.jsonl"
    seen = []

    class Provider(ModelProvider):
        async def generate(self, messages, tools=None, system_prompt="", stream_callback=None):
            visible = [tool for tool in tools if tool.name.startswith("mcp_")]
            seen.append(visible)
            if visible and messages[-1].role == "user":
                return ModelResponse(tool_calls=[ToolCall(
                    id="scene-call", name=visible[0].name, arguments={"name": "Main"},
                )])
            return ModelResponse(content="Done")

    monkeypatch.setattr(server, "create_provider", lambda **_: Provider(model="fixture"))
    with TestClient(server.create_app(default_workspace=tmp_path), base_url="http://localhost") as client:
        def api(action, **fields):
            response = client.post("/api/mcp", json={"action": action, **fields})
            assert response.status_code == 200, response.text
            return response.json()["connections"]

        assert client.post("/api/mcp", headers={"Origin": "https://other.test"}, json={"action": "list"}).status_code == 403
        settings = {"name": "Editor", "transport": "stdio", "command": sys.executable,
                    "args": [str(fixture), str(call_log)], "timeout_seconds": 2}
        config = api("save", connection=settings)[0]
        connection = config["id"]
        assert not config["tools"]
        config = api("test", id=connection)[0]
        assert [tool["name"] for tool in config["tools"]] == ["read_scene", "edit_scene"]
        assert not call_log.exists()

        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "create_agent", "name": "Editor Agent", "parent": str(tmp_path)})
            agent = ws.receive_json()["agent_id"]
            ws.send_json({"type": "save_agent_mcp", "mcp_tools": {connection: ["missing"]}})
            assert ws.receive_json()["type"] == "session_error"
            ws.send_json({"type": "save_agent_mcp", "mcp_tools": {connection: ["read_scene"]}})
            assert ws.receive_json()["agent"]["mcp_tools"] == {connection: ["read_scene"]}

            def start():
                ws.send_json({"type": "user_message", "text": "Inspect", "checkpoint_updates": True})
                event = ws.receive_json()
                assert event["type"] == "checkpoint_started"
                return event["id"]

            conversation = start()
            assert ws.receive_json()["source"] == "Editor / read_scene"
            approval = ws.receive_json()
            assert approval["type"] == "approval_request"
            assert approval["source"] == "Editor / read_scene" and not approval["can_batch"]
            assert len(seen[-1]) == 1 and seen[-1][0].parameters["required"] == ["name"]
            assert not call_log.exists()
            ws.send_json({"type": "approval_response", "conversation_id": conversation,
                          "id": approval["id"], "approved": False})
            assert ws.receive_json()["is_error"]
            assert ws.receive_json()["type"] == "text_delta"
            assert ws.receive_json()["type"] == "run_complete"
            assert not call_log.exists()

            ws.send_json({"type": "new_session"})
            ws.receive_json()
            conversation = start()
            ws.receive_json()
            approval = ws.receive_json()
            ws.send_json({"type": "approval_response", "conversation_id": conversation,
                          "id": approval["id"], "approved": True})
            assert ws.receive_json()["content"] == "Scene info"
            assert ws.receive_json()["type"] == "text_delta"
            assert ws.receive_json()["type"] == "run_complete"
            assert json.loads(call_log.read_text()) == {"name": "read_scene", "arguments": {"name": "Main"}}

            ws.send_json({"type": "create_agent", "name": "Other Agent", "parent": str(tmp_path)})
            assert ws.receive_json()["agent"]["mcp_tools"] == {}
            start()
            assert ws.receive_json()["type"] == "text_delta"
            assert ws.receive_json()["type"] == "run_complete"
            assert seen[-1] == []

            ws.send_json({"type": "select_agent", "id": agent})
            assert ws.receive_json()["agent"]["mcp_tools"] == {connection: ["read_scene"]}
            offline = fixture.with_suffix(".offline")
            fixture.rename(offline)
            conversation = start()
            paused = ws.receive_json()
            assert paused["type"] == "error" and paused["can_resume"]
            assert "MCP 连接不可用" in paused["pause_reason"]
            offline.rename(fixture)
            ws.send_json({"type": "resume_run"})
            assert ws.receive_json()["source"] == "Editor / read_scene"
            approval = ws.receive_json()
            assert approval["type"] == "approval_request"
            ws.send_json({"type": "approval_response", "conversation_id": conversation,
                          "id": approval["id"], "approved": False})
            assert ws.receive_json()["type"] == "tool_result"
            assert ws.receive_json()["type"] == "text_delta"
            assert ws.receive_json()["type"] == "run_complete"

            updated = api("save", id=connection, connection={**settings, "args": [*settings["args"], "different"]})[0]
            assert updated["id"] != connection and not updated["tools"]
            ws.send_json({"type": "select_agent", "id": agent})
            assert ws.receive_json()["agent"]["mcp_tools"] == {connection: ["read_scene"]}
            start()
            assert ws.receive_json()["type"] == "text_delta"
            assert ws.receive_json()["type"] == "run_complete"
            assert seen[-1] == []
            assert api("delete", id=updated["id"]) == []


@pytest.mark.asyncio
async def test_mcp_http_reads_sse_and_preserves_session_headers(monkeypatch):
    requests = []
    real_client = httpx.AsyncClient
    monkeypatch.setenv("TEST_MCP_TOKEN", "secret")

    async def handle(request):
        requests.append(request)
        assert request.headers["authorization"] == "Bearer secret"
        if len(requests) > 1:
            assert request.headers["mcp-session-id"] == "fixture-session"
            assert request.headers["mcp-protocol-version"] == "2025-06-18"
        if request.method == "DELETE":
            return httpx.Response(204)
        body = json.loads(request.content)
        if body["method"] == "initialize":
            return httpx.Response(200, headers={"Mcp-Session-Id": "fixture-session"}, json={
                "jsonrpc": "2.0", "id": body["id"], "result": {
                    "protocolVersion": "2025-06-18", "serverInfo": {"name": "HTTP MCP"},
                },
            })
        if body["method"] == "notifications/initialized":
            return httpx.Response(202)
        result = {"jsonrpc": "2.0", "id": body["id"], "result": {"tools": []}}
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
                              text=": heartbeat\n\ndata: " + json.dumps(result) + "\n\n")

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(
        transport=httpx.MockTransport(handle), **kwargs,
    ))
    connection = McpClient(McpServerConfig(name="Test", transport="http", url="https://fixture.test/mcp",
                                           bearer_env="TEST_MCP_TOKEN"))
    try:
        assert (await connection.connect()).name == "HTTP MCP"
        assert await connection.list_tools() == []
    finally:
        await connection.aclose()
    assert [request.method for request in requests] == ["POST", "POST", "POST", "DELETE"]


def test_unity_plugin_install_handles_empty_dir_and_windows_replace_lock(tmp_path, monkeypatch):
    from hashlib import sha256
    from pathlib import Path
    from harness.desktop import unity_project
    from harness.safety.policy import SafetyPolicy

    for name in ("Assets", "Packages", "ProjectSettings"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 2022.3.62f3c1\n", encoding="utf-8")
    policy = SafetyPolicy(tmp_path)

    # Empty Packages/com.gamedevharness.unity should be treated as not_installed and install without directory rename
    pkg_dir = tmp_path / "Packages" / "com.gamedevharness.unity"
    pkg_dir.mkdir(parents=True)
    assert unity_project.unity_plugin_status(policy) == "not_installed"
    assert unity_project.install_unity_plugin(policy) is True
    assert unity_project.unity_plugin_status(policy) == "up_to_date"

    # Simulate an older shipped file where Path.replace hits Windows WinError 5 lock
    editor_dir = pkg_dir / "Editor"
    target = editor_dir / "HarnessEditorConsole.cs"
    old_bytes = b"// old shipped console\n"
    target.write_bytes(old_bytes)
    old_hash = sha256(old_bytes).hexdigest()
    monkeypatch.setitem(
        unity_project.SHIPPED_SCRIPT_HASHES,
        "HarnessEditorConsole.cs",
        {*unity_project.SHIPPED_SCRIPT_HASHES["HarnessEditorConsole.cs"], old_hash},
    )
    monkeypatch.setattr(unity_project, "_WIN_RETRY_DELAYS", ())
    monkeypatch.setattr(Path, "replace", lambda self, dst: (_ for _ in ()).throw(PermissionError("WinError 5")))

    assert unity_project.unity_plugin_status(policy) == "update_available"
    assert unity_project.install_unity_plugin(policy) is True
    assert unity_project.unity_plugin_status(policy) == "up_to_date"
    assert not list(editor_dir.glob("*.tmp"))


def test_unity_relay_new_editor_tools_validation_and_dispatch(tmp_path, monkeypatch):
    calls: list[tuple[str, dict]] = []

    def fake_exchange(proj, op, args):
        calls.append((op, dict(args)))
        return {"ok": True, "op": op}

    monkeypatch.setattr(unity_relay, "exchange", fake_exchange)

    listed = unity_relay.respond("tools/list", {}, tmp_path)["tools"]
    names = {item["name"] for item in listed}
    assert len(names) == 31
    assert "unity_asset_import" in names
    assert "unity_preview_move_object" not in names
    for expected in (
        "unity_select_object",
        "unity_project_info",
        "unity_find_assets",
        "unity_scene",
        "unity_preview_rect_transform",
        "unity_preview_object_meta",
        "unity_run_tests",
        "unity_menu_item",
        "unity_material",
        "unity_prefab",
        "unity_ui_compose",
    ):
        assert expected in names

    # unity_select_object requires selector and defaults ping=True
    assert unity_relay.respond("tools/call", {"name": "unity_select_object", "arguments": {}}, tmp_path).get("isError")
    res = unity_relay.respond(
        "tools/call",
        {"name": "unity_select_object", "arguments": {"name_contains": "Main Camera", "focus_scene_view": True}},
        tmp_path,
    )
    assert not res.get("isError")
    assert calls[-1] == ("unity_select_object", {"name_contains": "Main Camera", "focus_scene_view": True, "ping": True})

    # unity_project_info & unity_find_assets
    assert not unity_relay.respond("tools/call", {"name": "unity_project_info", "arguments": {}}, tmp_path).get("isError")
    assert not unity_relay.respond(
        "tools/call",
        {"name": "unity_find_assets", "arguments": {"filter": "t:Prefab", "folder": "Assets/Prefabs"}},
        tmp_path,
    ).get("isError")

    # unity_scene validation
    assert unity_relay.respond("tools/call", {"name": "unity_scene", "arguments": {"action": "open"}}, tmp_path).get("isError")
    assert not unity_relay.respond(
        "tools/call",
        {"name": "unity_scene", "arguments": {"action": "open_prefab", "path": "Assets/Prefabs/Hero.prefab"}},
        tmp_path,
    ).get("isError")

    # unity_preview_rect_transform sets has_* flags and validates Vec2/Vec3
    base_target = {"scope": "scene", "path": "Assets/Scenes/Main.unity", "object_id": "42"}
    assert unity_relay.respond("tools/call", {"name": "unity_preview_rect_transform", "arguments": base_target}, tmp_path).get("isError")
    assert unity_relay.respond(
        "tools/call",
        {"name": "unity_preview_rect_transform", "arguments": {**base_target, "size_delta": {"x": 100}}},
        tmp_path,
    ).get("isError")
    res = unity_relay.respond(
        "tools/call",
        {"name": "unity_preview_rect_transform", "arguments": {**base_target, "anchored_position": {"x": 10, "y": -20}, "size_delta": {"x": 320, "y": 48}}},
        tmp_path,
    )
    assert not res.get("isError")
    assert calls[-1][1]["has_anchored_position"] is True
    assert calls[-1][1]["has_size_delta"] is True
    assert "has_pivot" not in calls[-1][1]

    # unity_preview_object_meta sets has_* flags
    assert unity_relay.respond("tools/call", {"name": "unity_preview_object_meta", "arguments": base_target}, tmp_path).get("isError")
    res = unity_relay.respond(
        "tools/call",
        {"name": "unity_preview_object_meta", "arguments": {**base_target, "tag": "Player", "layer": "UI", "is_static": True}},
        tmp_path,
    )
    assert not res.get("isError")
    assert calls[-1][1]["has_tag"] is True
    assert calls[-1][1]["has_layer"] is True
    assert calls[-1][1]["has_is_static"] is True
    assert "has_name" not in calls[-1][1]

    # unity_preview_add_component supports built-in component_type without script
    assert unity_relay.respond(
        "tools/call",
        {"name": "unity_preview_add_component", "arguments": {**base_target}},
        tmp_path,
    ).get("isError")
    res = unity_relay.respond(
        "tools/call",
        {"name": "unity_preview_add_component", "arguments": {**base_target, "component_type": "CanvasGroup"}},
        tmp_path,
    )
    assert not res.get("isError")
    assert calls[-1][1]["component_type"] == "CanvasGroup"
    assert calls[-1][1]["bindings"] == []

    # unity_run_tests & unity_menu_item
    res = unity_relay.respond(
        "tools/call",
        {"name": "unity_run_tests", "arguments": {"mode": "edit", "filter": "LoginTests"}},
        tmp_path,
    )
    assert not res.get("isError")
    assert calls[-1][1]["action"] == "run"
    assert unity_relay.respond("tools/call", {"name": "unity_menu_item", "arguments": {"menu_path": "  "}}, tmp_path).get("isError")
    assert not unity_relay.respond(
        "tools/call",
        {"name": "unity_menu_item", "arguments": {"menu_path": "Tools/Build/Refresh"}},
        tmp_path,
    ).get("isError")


def test_unity_plugin_upgrade_adds_extras_and_migrates_legacy_assets(tmp_path):
    from harness.desktop import unity_project
    from harness.safety.policy import SafetyPolicy

    for name in ("Assets", "Packages", "ProjectSettings"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 2022.3.62f3c1\n", encoding="utf-8")
    policy = SafetyPolicy(tmp_path)

    # Simulate a legacy v0.1.3 install in Assets/HarnessWK/Editor/
    legacy_editor = tmp_path / "Assets" / "HarnessWK" / "Editor"
    legacy_editor.mkdir(parents=True)
    bundled_pipe = (unity_project.UNITY_PLUGIN / "HarnessEditorPipe.cs").read_bytes()
    (legacy_editor / "HarnessEditorPipe.cs").write_bytes(bundled_pipe)
    (legacy_editor / "HarnessEditorPipe.cs.meta").write_text("guid: 1234\n", encoding="utf-8")

    assert unity_project.unity_plugin_status(policy) == "update_available"
    assert unity_project.install_unity_plugin(policy) is True
    assert unity_project.unity_plugin_status(policy) == "up_to_date"
    assert not legacy_editor.exists()
    assert not (tmp_path / "Assets" / "HarnessWK").exists()
    pkg_root = tmp_path / "Packages" / "com.gamedevharness.unity"
    assert (pkg_root / "package.json").is_file()
    assert (pkg_root / "Editor" / "GameDevHarness.UnityEditor.asmdef").is_file()
    assert (pkg_root / "Editor" / "HarnessEditorDomain.cs").is_file()
    assert (pkg_root / "Editor" / "TestRunner" / "HarnessTestRunnerBridge.cs").is_file()

    # Simulate a legacy v0.1.5 UPM install in Packages/com.harnesswk.unity/ -> migrates & cleans up automatically
    legacy_upm_editor = tmp_path / "Packages" / "com.harnesswk.unity" / "Editor"
    legacy_upm_editor.mkdir(parents=True)
    (legacy_upm_editor / "HarnessEditorPipe.cs").write_bytes(bundled_pipe)
    (legacy_upm_editor / "HarnessEditorPipe.cs.meta").write_text("guid: 5678\n", encoding="utf-8")
    assert unity_project.unity_plugin_status(policy) == "update_available"
    assert unity_project.install_unity_plugin(policy) is True
    assert unity_project.unity_plugin_status(policy) == "up_to_date"
    assert not (tmp_path / "Packages" / "com.harnesswk.unity").exists()

    # Removing an added script triggers update_available and restores cleanly
    domain_cs = pkg_root / "Editor" / "HarnessEditorDomain.cs"
    domain_cs.unlink()
    assert unity_project.unity_plugin_status(policy) == "update_available"
    assert unity_project.install_unity_plugin(policy) is True
    assert domain_cs.is_file()
    assert unity_project.unity_plugin_status(policy) == "up_to_date"

    # Simulate an obsolete shipped HarnessSceneEditWindow.cs left over from v0.2.0 -> auto-cleaned on update
    obsolete_win = pkg_root / "Editor" / "HarnessSceneEditWindow.cs"
    obsolete_bytes = b"// old shipped prototype window\n"
    obsolete_win.write_bytes(obsolete_bytes)
    obsolete_win.with_name(obsolete_win.name + ".meta").write_text("guid: 9999\n", encoding="utf-8")
    from hashlib import sha256 as _sha256
    unity_project.SHIPPED_SCRIPT_HASHES["HarnessSceneEditWindow.cs"].add(_sha256(obsolete_bytes).hexdigest())
    try:
        assert unity_project.unity_plugin_status(policy) == "update_available"
        assert unity_project.install_unity_plugin(policy) is True
        assert not obsolete_win.exists()
        assert not obsolete_win.with_name(obsolete_win.name + ".meta").exists()
        assert unity_project.unity_plugin_status(policy) == "up_to_date"
    finally:
        unity_project.SHIPPED_SCRIPT_HASHES["HarnessSceneEditWindow.cs"].discard(_sha256(obsolete_bytes).hexdigest())

    # Unknown custom file in legacy Assets/HarnessWK/Editor triggers conflict and is never deleted
    legacy_editor.mkdir(parents=True)
    custom = legacy_editor / "MyCustom.cs"
    custom.write_text("// user custom\n", encoding="utf-8")
    assert unity_project.unity_plugin_status(policy) == "conflict"
    with pytest.raises(ValueError):
        unity_project.install_unity_plugin(policy)
    assert custom.is_file()


@pytest.mark.asyncio
async def test_unity_v014_domain_tools_console_clear_and_multi_angle(tmp_path, monkeypatch):
    from harness.desktop.unity_mcp import UnityMcp
    from harness.mcp.tools import McpArguments

    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(unity_relay, "exchange", lambda proj, op, args: calls.append((op, dict(args))) or {"ok": True})

    base_target = {"scope": "scene", "path": "Assets/Scenes/Main.unity", "object_id": "42"}

    # unity_console clear=True & unity_capture_view multi_angle
    assert not unity_relay.respond("tools/call", {"name": "unity_console", "arguments": {"clear": True}}, tmp_path).get("isError")
    assert calls[-1] == ("unity_console", {"clear": True})
    assert not unity_relay.respond(
        "tools/call",
        {"name": "unity_capture_view", "arguments": {"view": "multi_angle", **base_target}},
        tmp_path,
    ).get("isError")

    # unity_material validation
    assert unity_relay.respond("tools/call", {"name": "unity_material", "arguments": {"action": "create"}}, tmp_path).get("isError")
    assert not unity_relay.respond(
        "tools/call",
        {"name": "unity_material", "arguments": {"action": "create", "asset_path": "Assets/Mat/Screen.mat", "shader": "unlit"}},
        tmp_path,
    ).get("isError")
    assert unity_relay.respond(
        "tools/call",
        {"name": "unity_material", "arguments": {"action": "assign", "asset_path": "Assets/Mat/Screen.mat"}},
        tmp_path,
    ).get("isError")

    # unity_prefab validation
    assert unity_relay.respond("tools/call", {"name": "unity_prefab", "arguments": {"action": "create", **base_target}}, tmp_path).get("isError")
    assert not unity_relay.respond(
        "tools/call",
        {"name": "unity_prefab", "arguments": {"action": "create", **base_target, "asset_path": "Assets/Prefabs/New.prefab"}},
        tmp_path,
    ).get("isError")
    assert calls[-1][1]["connect"] is True

    # unity_ui_compose validation
    assert unity_relay.respond(
        "tools/call",
        {"name": "unity_ui_compose", "arguments": {"action": "bind_event", **base_target}},
        tmp_path,
    ).get("isError")
    assert not unity_relay.respond(
        "tools/call",
        {
            "name": "unity_ui_compose",
            "arguments": {
                "action": "create_button",
                **base_target,
                "name": "ConfirmBtn",
                "text": "确认",
                "size_delta": {"x": 200, "y": 48},
            },
        },
        tmp_path,
    ).get("isError")
    assert calls[-1][1]["has_size_delta"] is True
    assert calls[-1][1]["use_tmp"] is True

    # Hybrid preview handler passes through unity_material read results and stores write previews
    class FakeClient:
        async def call_tool(self, name, args):
            if args.get("action") == "find_shader":
                return json.dumps({"items": [{"name": "Universal Render Pipeline/Lit"}]})
            return json.dumps({"preview_id": "a" * 32, "preview": "操作 创建材质资产"})

    unity = UnityMcp()
    handler = unity._preview_handler(FakeClient(), "unity_material")
    read_out = json.loads(await handler(McpArguments(action="find_shader")))
    assert read_out["items"][0]["name"] == "Universal Render Pipeline/Lit"
    assert unity.approval_preview({"preview_id": "a" * 32}) is None

    write_out = json.loads(await handler(McpArguments(action="create", asset_path="Assets/Test.mat")))
    assert write_out["preview_id"] == "a" * 32
    assert unity.approval_preview({"preview_id": "a" * 32}) == "操作 创建材质资产"


def test_unity_selection_multi_select_and_reload_resilience(tmp_path, monkeypatch):
    import io
    import struct
    import time

    # 1. Multi-selection & empty-selection formatting in unity_relay.respond
    monkeypatch.setattr(
        unity_relay,
        "exchange",
        lambda proj, op, args: {
            "project": str(proj),
            "scene": "Assets/Scenes/SampleScene.unity",
            "scope": "scene",
            "object_id": "101",
            "target": "Canvas/BtnA",
            "selection": "",
            "selected_count": 3,
            "objects": [
                {"name": "BtnA", "object_id": "101", "hierarchy_path": "Canvas/BtnA", "scene": "Assets/Scenes/SampleScene.unity", "scope": "scene", "asset_path": ""},
                {"name": "BtnB", "object_id": "102", "hierarchy_path": "Canvas/BtnB", "scene": "Assets/Scenes/SampleScene.unity", "scope": "scene", "asset_path": ""},
                {"name": "BtnC", "object_id": "103", "hierarchy_path": "Canvas/BtnC", "scene": "Assets/Scenes/SampleScene.unity", "scope": "scene", "asset_path": ""},
            ],
        },
    )
    multi = unity_relay.respond("tools/call", {"name": "unity_selection", "arguments": {}}, tmp_path)
    assert not multi.get("isError")
    multi_data = json.loads(multi["content"][0]["text"])
    assert multi_data["selected_count"] == 3
    assert len(multi_data["objects"]) == 3
    assert multi_data["object_id"] == "101"
    assert "同时选中了 3 个对象" in multi_data["note"]

    # 2. Domain reload marker ("RELOADING:<ts>") retries until new pipe appears
    project = tmp_path / "ReloadProj"
    for folder in ("Assets", "Packages/com.gamedevharness.unity/Editor", "ProjectSettings", "Library"):
        (project / folder).mkdir(parents=True)
    (project / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 2023.2.20f1c1\n", encoding="utf-8")
    (project / "Packages/com.gamedevharness.unity/Editor/HarnessEditorPipe.cs").write_text("// stub", encoding="utf-8")
    descriptor = project / "Library" / "GameDevHarness.UnityEditor.pipe"
    descriptor.write_text(f"RELOADING:{int(time.time())}", encoding="utf-8")

    # Without retry budget, reloading returns a clear domain-reload message instead of "install plugin"
    with pytest.raises(ValueError, match="域重载"):
        unity_relay._connect_pipe(project, retry_seconds=0.0)

    # With retry budget, once descriptor updates to a live pipe name, _connect_pipe connects cleanly
    sleep_calls = 0
    expected_pipe = "GameDevHarness-Unity-" + ("a" * 32)

    def fake_sleep(_sec):
        nonlocal sleep_calls
        sleep_calls += 1
        if sleep_calls == 2:
            descriptor.write_text(expected_pipe, encoding="utf-8")

    fake_handle = io.BytesIO()
    monkeypatch.setattr(unity_relay.time, "sleep", fake_sleep)
    monkeypatch.setattr(unity_relay, "open_pipe", lambda pipe_name: fake_handle if pipe_name == expected_pipe else (_ for _ in ()).throw(OSError("bad")))
    opened = unity_relay._connect_pipe(project, retry_seconds=2.0)
    assert opened is fake_handle
    assert sleep_calls == 2


def test_unity_preview_set_field_batch_changes_validation(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(unity_relay, "exchange", lambda proj, op, args: sent.append((op, dict(args))) or {"preview_id": "a" * 32, "preview": "批量修改"})

    res = unity_relay.respond(
        "tools/call",
        {
            "name": "unity_preview_set_field",
            "arguments": {
                "scope": "prefab_asset",
                "path": "Assets/Prefabs/Label.prefab",
                "component_index": 2,
                "changes": [
                    {"object_id": "100", "field": "m_fontSize", "value": "650"},
                    {"object_id": "101", "field": "m_fontStyle", "value": "Bold"},
                    {"object_id": "102", "component_index": 1, "field": "m_Sprite", "object_ref": {"asset_path": "Assets/Icon.png"}},
                ],
            },
        },
        tmp_path,
    )
    assert not res.get("isError")
    op, forwarded = sent[-1]
    assert op == "unity_preview_set_field"
    assert len(forwarded["changes"]) == 3
    assert forwarded["changes"][0]["component_index"] == 2
    assert forwarded["changes"][2]["component_index"] == 1
    assert forwarded["changes"][2]["has_object_ref"] is True

    # Missing value/object_ref in batch item is rejected
    bad = unity_relay.respond(
        "tools/call",
        {
            "name": "unity_preview_set_field",
            "arguments": {
                "scope": "scene",
                "path": "Assets/Scenes/Main.unity",
                "changes": [{"object_id": "100", "component_index": 1, "field": "m_fontSize"}],
            },
        },
        tmp_path,
    )
    assert bad.get("isError") is True


@pytest.mark.asyncio
async def test_unity_v021_asset_import_rich_refs_and_pipe_limits(tmp_path, monkeypatch):
    from harness.desktop.unity_mcp import UnityMcp, unity_connection
    from harness.mcp.tools import McpArguments

    # 1. Pipe frame cap & MCP timeout expanded for large Unity projects
    assert unity_relay.MAX_FRAME == 512 * 1024
    assert unity_connection().timeout_seconds >= 45

    sent = []
    monkeypatch.setattr(
        unity_relay,
        "exchange",
        lambda proj, op, args: sent.append((op, dict(args))) or {"ok": True},
    )

    # 2. unity_inspector accepts field_prefix for expanding nested structs/arrays
    res_insp = unity_relay.respond(
        "tools/call",
        {
            "name": "unity_inspector",
            "arguments": {
                "scope": "scene",
                "path": "Assets/Scenes/Main.unity",
                "object_id": "10",
                "component_index": 2,
                "field_prefix": "buttons",
            },
        },
        tmp_path,
    )
    assert not res_insp.get("isError")
    assert sent[-1] == (
        "unity_inspector",
        {
            "scope": "scene",
            "path": "Assets/Scenes/Main.unity",
            "object_id": "10",
            "component_index": 2,
            "field_prefix": "buttons",
        },
    )

    # 3. object_ref & bindings accept object_id and hierarchy_path
    res_ref = unity_relay.respond(
        "tools/call",
        {
            "name": "unity_preview_set_field",
            "arguments": {
                "scope": "scene",
                "path": "Assets/Scenes/Main.unity",
                "object_id": "10",
                "component_index": 1,
                "changes": [
                    {"field": "m_Color", "value": "#1A2B3CFF"},
                    {"field": "buttons.Array.data[0]", "object_ref": {"object_id": "205", "component": "Button"}},
                    {"field": "submitBtn", "object_ref": {"hierarchy_path": "Canvas/Panel/SubmitBtn"}},
                ],
            },
        },
        tmp_path,
    )
    assert not res_ref.get("isError")
    assert sent[-1][1]["changes"][1]["object_ref"]["object_id"] == "205"
    assert sent[-1][1]["changes"][2]["object_ref"]["hierarchy_path"] == "Canvas/Panel/SubmitBtn"

    res_add = unity_relay.respond(
        "tools/call",
        {
            "name": "unity_preview_add_component",
            "arguments": {
                "scope": "scene",
                "path": "Assets/Scenes/Main.unity",
                "object_id": "10",
                "script": "Assets/Scripts/PanelController.cs",
                "bindings": [
                    {"field": "confirmButton", "object_id": "205", "component": "Button"},
                    {"field": "iconSprite", "asset_path": "Assets/UI/icon.png"},
                ],
            },
        },
        tmp_path,
    )
    assert not res_add.get("isError")
    assert sent[-1][1]["bindings"][0]["object_id"] == "205"

    # 4. unity_asset_import validation (info / set_texture / set_model / move)
    assert not unity_relay.respond(
        "tools/call",
        {"name": "unity_asset_import", "arguments": {"action": "info", "asset_path": "Assets/UI/icon.png"}},
        tmp_path,
    ).get("isError")

    res_tex = unity_relay.respond(
        "tools/call",
        {
            "name": "unity_asset_import",
            "arguments": {
                "action": "set_texture",
                "asset_path": "Assets/UI/icon.png",
                "texture_type": "Sprite",
                "pixels_per_unit": 100,
                "alpha_is_transparency": True,
                "max_size": 1024,
            },
        },
        tmp_path,
    )
    assert not res_tex.get("isError")
    assert sent[-1][1]["has_pixels_per_unit"] is True
    assert sent[-1][1]["has_alpha_is_transparency"] is True
    assert sent[-1][1]["has_max_size"] is True

    res_model = unity_relay.respond(
        "tools/call",
        {
            "name": "unity_asset_import",
            "arguments": {
                "action": "set_model",
                "asset_path": "Assets/Models/Crate.fbx",
                "global_scale": 0.01,
                "bake_axis_conversion": True,
                "add_collider": True,
                "import_cameras": False,
                "import_lights": False,
            },
        },
        tmp_path,
    )
    assert not res_model.get("isError")
    assert sent[-1][1]["has_global_scale"] is True
    assert sent[-1][1]["has_bake_axis_conversion"] is True
    assert sent[-1][1]["has_add_collider"] is True

    assert not unity_relay.respond(
        "tools/call",
        {
            "name": "unity_asset_import",
            "arguments": {
                "action": "move",
                "asset_path": "Assets/Old/Crate.fbx",
                "destination_path": "Assets/Models/Crate.fbx",
            },
        },
        tmp_path,
    ).get("isError")

    # Invalid calls rejected cleanly
    assert unity_relay.respond(
        "tools/call",
        {"name": "unity_asset_import", "arguments": {"action": "set_texture", "asset_path": "Assets/UI/icon.png"}},
        tmp_path,
    ).get("isError") is True
    assert unity_relay.respond(
        "tools/call",
        {"name": "unity_asset_import", "arguments": {"action": "set_model", "asset_path": "Assets/Models/Crate.fbx", "global_scale": -1}},
        tmp_path,
    ).get("isError") is True
    assert unity_relay.respond(
        "tools/call",
        {"name": "unity_asset_import", "arguments": {"action": "move", "asset_path": "Assets/Old/Crate.fbx"}},
        tmp_path,
    ).get("isError") is True

    # 5. Hybrid preview handler passes info directly and caches preview_id for write actions
    class FakeAssetClient:
        async def call_tool(self, name, args):
            assert name == "unity_asset_import"
            if args.get("action") == "info":
                return json.dumps({"asset_path": args["asset_path"], "kind": "texture"})
            return json.dumps({"preview_id": "b" * 32, "preview": "操作 修改贴图导入设置"})

    unity = UnityMcp()
    handler = unity._preview_handler(FakeAssetClient(), "unity_asset_import")
    info_out = json.loads(await handler(McpArguments(action="info", asset_path="Assets/UI/icon.png")))
    assert info_out["kind"] == "texture"
    assert unity.approval_preview({"preview_id": "b" * 32}) is None

    prev_out = json.loads(await handler(McpArguments(action="set_texture", asset_path="Assets/UI/icon.png", texture_type="Sprite")))
    assert prev_out["preview_id"] == "b" * 32
    assert unity.approval_preview({"preview_id": "b" * 32}) == "操作 修改贴图导入设置"


@pytest.mark.asyncio
async def test_unity_v022_int_coercion_ui_font_and_auto_apply(tmp_path, monkeypatch):
    from harness.desktop.unity_mcp import UNITY_APPLY_TOOL, UnityMcp
    from harness.mcp.tools import McpArguments

    sent = []
    monkeypatch.setattr(
        unity_relay,
        "exchange",
        lambda proj, op, args: sent.append((op, dict(args))) or {"preview_id": "c" * 32, "preview": "ok"},
    )

    # 1. Float/string integer args (2.0 / "2") are cleanly coerced in single & batch unity_preview_set_field
    r_single = unity_relay.respond(
        "tools/call",
        {
            "name": "unity_preview_set_field",
            "arguments": {
                "scope": "prefab_asset",
                "path": "Assets/Forms.prefab",
                "object_id": "10",
                "component_index": 2.0,
                "field": "m_Text",
                "value": "提交",
            },
        },
        tmp_path,
    )
    assert not r_single.get("isError")
    assert sent[-1][1]["component_index"] == 2 and type(sent[-1][1]["component_index"]) is int

    r_batch = unity_relay.respond(
        "tools/call",
        {
            "name": "unity_preview_set_field",
            "arguments": {
                "scope": "prefab_asset",
                "path": "Assets/Forms.prefab",
                "component_index": 2.0,
                "changes": [
                    {"object_id": "10", "field": "m_Text", "value": "A"},
                    {"object_id": "11", "component_index": "3", "field": "m_Text", "value": "B"},
                ],
            },
        },
        tmp_path,
    )
    assert not r_batch.get("isError")
    assert sent[-1][1]["changes"][0]["component_index"] == 2
    assert sent[-1][1]["changes"][1]["component_index"] == 3

    # 2. unity_ui_compose forwards use_tmp=False, font_path, and text_alignment
    r_ui = unity_relay.respond(
        "tools/call",
        {
            "name": "unity_ui_compose",
            "arguments": {
                "action": "create_button",
                "scope": "prefab_asset",
                "path": "Assets/Forms.prefab",
                "object_id": "10",
                "name": "SubmitBtn",
                "text": "提交",
                "use_tmp": False,
                "font_path": "Assets/Fonts/msyh.ttf",
                "text_alignment": "MiddleCenter",
            },
        },
        tmp_path,
    )
    assert not r_ui.get("isError")
    assert sent[-1][1]["use_tmp"] is False
    assert sent[-1][1]["font_path"] == "Assets/Fonts/msyh.ttf"
    assert sent[-1][1]["text_alignment"] == "MiddleCenter"

    # 3. Auto-apply merges preview + apply into a single tool call when enabled
    calls = []

    class FakePreviewClient:
        async def call_tool(self, name, args):
            calls.append((name, dict(args)))
            if name == UNITY_APPLY_TOOL:
                return json.dumps({"applied": True, "preview": "批量修改 5 项"})
            return json.dumps({"preview_id": "d" * 32, "preview": "批量修改 5 项"})

    flag = {"auto": True}
    unity = UnityMcp()
    auto_handler = unity._preview_handler(
        FakePreviewClient(),
        "unity_preview_set_field",
        auto_apply_check=lambda: flag["auto"],
    )
    out = json.loads(await auto_handler(McpArguments(scope="scene", path="Assets/S.unity")))
    assert out["applied"] is True and out["auto_applied"] is True
    assert [c[0] for c in calls] == ["unity_preview_set_field", UNITY_APPLY_TOOL]
    assert unity.approval_preview({"preview_id": "d" * 32}) is None

    # When disabled, keeps standard 2-step preview flow
    calls.clear()
    flag["auto"] = False
    out2 = json.loads(await auto_handler(McpArguments(scope="scene", path="Assets/S.unity")))
    assert out2["preview_id"] == "d" * 32 and "auto_applied" not in out2
    assert [c[0] for c in calls] == ["unity_preview_set_field"]
    assert unity.approval_preview({"preview_id": "d" * 32}) == "批量修改 5 项"






