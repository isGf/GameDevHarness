from __future__ import annotations

import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_unity_relay(exe: Path) -> int:
    relay = subprocess.Popen(
        [str(exe), "--unity-relay"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert relay.stdin is not None and relay.stdout is not None
    try:
        init_req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"
        list_req = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) + "\n"
        relay.stdin.write((init_req + list_req).encode("utf-8"))
        relay.stdin.flush()
        relay.stdin.close()
        lines = [line.decode("utf-8", errors="replace").strip() for line in relay.stdout.readlines() if line.strip()]
        assert len(lines) >= 2, f"Expected 2 relay responses, got: {lines}"
        r1 = json.loads(lines[0])
        r2 = json.loads(lines[1])
        assert r1["id"] == 1 and "protocolVersion" in r1["result"], r1
        tools = [t["name"] for t in r2["result"]["tools"]]
        for expected in (
            "unity_selection", "unity_select_object", "unity_project_info", "unity_find_assets",
            "unity_scene", "unity_refresh", "unity_audit_missing", "unity_capture_view",
            "unity_playmode", "unity_run_tests", "unity_menu_item",
            "unity_material", "unity_prefab", "unity_ui_compose", "unity_asset_import",
        ):
            assert expected in tools, f"Missing tool {expected} in {tools}"
        return len(tools)
    finally:
        relay.wait(timeout=5)


def test_blender_relay(exe: Path) -> int:
    relay = subprocess.Popen(
        [str(exe), "--blender-relay"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert relay.stdin is not None and relay.stdout is not None
    try:
        init_req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"
        list_req = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) + "\n"
        relay.stdin.write((init_req + list_req).encode("utf-8"))
        relay.stdin.flush()
        relay.stdin.close()
        lines = [line.decode("utf-8", errors="replace").strip() for line in relay.stdout.readlines() if line.strip()]
        assert len(lines) >= 2, f"Expected 2 blender relay responses, got: {lines}"
        r1 = json.loads(lines[0])
        r2 = json.loads(lines[1])
        assert r1["id"] == 1 and "protocolVersion" in r1["result"], r1
        tools = [t["name"] for t in r2["result"]["tools"]]
        for expected in (
            "blender_scene_info", "blender_inspect_object", "blender_audit_mesh",
            "blender_run_python", "blender_fix_mesh", "blender_material",
            "blender_capture_view", "blender_import_asset", "blender_export_unity",
            "blender_select_object", "blender_file",
        ):
            assert expected in tools, f"Missing blender tool {expected} in {tools}"
        return len(tools)
    finally:
        relay.wait(timeout=5)


def test_shell_gate(exe: Path) -> None:
    gate = subprocess.run(
        [str(exe), "--shell-gate", "echo GAMEDEVHARNESS_GATE_OK"],
        input=b"1",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=10,
    )
    assert gate.returncode == 0 and b"GAMEDEVHARNESS_GATE_OK" in gate.stdout, (
        gate.returncode, gate.stdout, gate.stderr,
    )


def test_server_and_assets(exe: Path) -> None:
    internal = exe.parent / "_internal"
    for rel in (
        "harness/desktop/static/index.html",
        "harness/desktop/static/app.js",
        "harness/desktop/builtin_skills/unity-development/SKILL.md",
        "harness/desktop/builtin_skills/blender-modeling/SKILL.md",
        "harness/desktop/blender_plugin/gamedevharness_blender.py",
        "harness/desktop/unity_plugin/package.json",
        "harness/desktop/unity_plugin/Editor/GameDevHarness.UnityEditor.asmdef",
        "harness/desktop/unity_plugin/Editor/HarnessEditorAudit.cs",
        "harness/desktop/unity_plugin/Editor/HarnessEditorExtras.cs",
        "harness/desktop/unity_plugin/Editor/HarnessEditorDomain.cs",
        "harness/desktop/unity_plugin/Editor/HarnessEditorAssets.cs",
        "harness/desktop/unity_plugin/Editor/TestRunner/GameDevHarness.UnityEditor.TestRunner.asmdef",
        "harness/desktop/unity_plugin/Editor/TestRunner/HarnessTestRunnerBridge.cs",
    ):
        assert (internal / rel).is_file(), f"Missing bundled asset: {rel}"

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="gamedevharness-smoke-") as tmp:
        proc = subprocess.Popen(
            [str(exe), "--workspace", tmp, "--no-window", "--port", str(port)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            deadline = time.monotonic() + 15.0
            health = None
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    log_path = Path(tmp) / ".gamedevharness" / "desktop.log"
                    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
                    raise AssertionError(f"GameDevHarness.exe exited early ({proc.returncode}). Log:\n{log_text}")
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as resp:
                        health = json.loads(resp.read().decode("utf-8"))
                        break
                except OSError:
                    time.sleep(0.2)
            assert health and health.get("status") == "ok", f"Health check failed: {health}"

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as resp:
                html = resp.read().decode("utf-8")
                assert "GameDevHarness" in html and "/static/app.js" in html

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/static/app.js", timeout=2) as resp:
                assert len(resp.read()) > 10_000

            # Verify SQLite DB and builtin skill-pool initialized cleanly inside frozen exe
            assert (Path(tmp) / ".gamedevharness" / "sessions.sqlite3").is_file()
            assert (Path(tmp) / ".gamedevharness" / "skill-pool" / "gamedevharness-support" / "SKILL.md").is_file()
            assert (Path(tmp) / ".gamedevharness" / "skill-pool" / "unity-development" / "SKILL.md").is_file()
            assert (Path(tmp) / ".gamedevharness" / "skill-pool" / "blender-modeling" / "SKILL.md").is_file()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: smoke_test_exe.py <path-to-GameDevHarness.exe>")
    exe = Path(sys.argv[1]).resolve()
    assert exe.is_file(), f"Not found: {exe}"
    tool_count = test_unity_relay(exe)
    blender_tool_count = test_blender_relay(exe)
    test_shell_gate(exe)
    test_server_and_assets(exe)
    print(f"SMOKE_OK unity_tools={tool_count} blender_tools={blender_tool_count} exe={exe}")


if __name__ == "__main__":
    main()
