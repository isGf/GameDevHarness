from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path


from harness.storage import DATA_DIRECTORY_NAME, LEGACY_DATA_DIRECTORY_NAMES, data_directory


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _dispatch_internal_subcommand(argv: list[str]) -> bool:
    """Handle internal child-process entrypoints inside a frozen Windows executable."""
    if len(argv) >= 2 and argv[1] == "--unity-relay":
        from harness.mcp.unity_relay import main as relay_main

        sys.argv = [argv[0], *argv[2:]]
        relay_main()
        return True
    if len(argv) >= 2 and argv[1] == "--blender-relay":
        from harness.mcp.blender_relay import main as blender_relay_main

        sys.argv = [argv[0], *argv[2:]]
        blender_relay_main()
        return True
    if len(argv) >= 3 and argv[1] == "--shell-gate":
        if sys.stdin.buffer.read(1) != b"1":
            sys.exit(1)
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        res = subprocess.run(
            argv[2],
            shell=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=flags,
        )
        if res.stdout:
            sys.stdout.buffer.write(res.stdout)
            sys.stdout.buffer.flush()
        if res.stderr:
            sys.stderr.buffer.write(res.stderr)
            sys.stderr.buffer.flush()
        sys.exit(res.returncode)
    return False


def resolve_default_workspace(explicit: str | None) -> Path:
    """Resolve the desktop storage/default workspace root safely across dev and frozen builds."""
    if explicit:
        return Path(explicit).resolve()
    if not _is_frozen():
        return Path(".").resolve()
    env_override = (
        os.environ.get("GAMEDEVHARNESS_DATA_DIR", "").strip()
        or os.environ.get("HARNESSWK_DATA_DIR", "").strip()
    )
    if env_override:
        root = Path(env_override).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        return root
    exe_dir = Path(sys.executable).resolve().parent
    if any((exe_dir / name).is_dir() for name in (DATA_DIRECTORY_NAME, *LEGACY_DATA_DIRECTORY_NAMES)):
        return exe_dir
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    preferred = (base / "GameDevHarness").resolve()
    legacy = (base / "HarnessWK").resolve()
    has_preferred_data = any((preferred / name).is_dir() for name in (DATA_DIRECTORY_NAME, *LEGACY_DATA_DIRECTORY_NAMES))
    has_legacy_data = any((legacy / name).is_dir() for name in (DATA_DIRECTORY_NAME, *LEGACY_DATA_DIRECTORY_NAMES))
    if not has_preferred_data and has_legacy_data:
        for delay in (0.05, 0.15, None):
            try:
                if preferred.is_dir() and not any(preferred.iterdir()):
                    preferred.rmdir()
                if not preferred.exists():
                    legacy.rename(preferred)
                    return preferred
                break
            except OSError:
                if delay is None:
                    return legacy
                time.sleep(delay)
        return legacy
    preferred.mkdir(parents=True, exist_ok=True)
    return preferred


def _configure_windowed_streams(workspace_root: Path) -> None:
    """Ensure stdout/stderr exist in PyInstaller windowed mode so uvicorn/logging never crash."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        log_dir = data_directory(workspace_root)
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "desktop.log"
        if log_file.is_file() and log_file.stat().st_size > 2 * 1024 * 1024:
            log_file.write_text("", encoding="utf-8")
        stream = log_file.open("a", encoding="utf-8", buffering=1)
    except OSError:
        stream = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _start_server(app: object, host: str, port: int) -> threading.Thread:
    import uvicorn

    log_config = None if _is_frozen() else uvicorn.config.LOGGING_CONFIG
    config = uvicorn.Config(app, host=host, port=port, log_level="warning", log_config=log_config)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    for _ in range(50):
        try:
            with socket.create_connection((host, port), timeout=0.1):
                break
        except OSError:
            time.sleep(0.1)
    return thread


def main() -> None:
    if _dispatch_internal_subcommand(sys.argv):
        return

    parser = argparse.ArgumentParser(description="GameDevHarness Desktop App")
    parser.add_argument("--workspace", default=None, help="Workspace / data root directory path")
    parser.add_argument(
        "--provider",
        help="Model provider: openai | anthropic | gemini",
    )
    parser.add_argument(
        "--model",
        help="Model name",
    )
    parser.add_argument(
        "--browser",
        action="store_true",
        help="Open in default web browser instead of native desktop window",
    )
    parser.add_argument(
        "--no-window",
        action="store_true",
        help="Run local server without opening a GUI window or browser",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Bind to a specific local port instead of a random free port",
    )
    args = parser.parse_args()

    workspace_root = resolve_default_workspace(args.workspace)
    _configure_windowed_streams(workspace_root)

    from harness.desktop.server import create_app

    host = "127.0.0.1"
    port = args.port or _find_free_port()
    app = create_app(
        default_workspace=workspace_root,
        default_provider=args.provider,
        default_model=args.model,
    )
    _start_server(app, host, port)
    url = f"http://{host}:{port}"

    if args.no_window:
        print(f"GameDevHarness server running at {url}", flush=True)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            return

    if args.browser:
        print(f"GameDevHarness Web UI running at {url}")
        webbrowser.open(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            return

    try:
        import webview

        window = webview.create_window("GameDevHarness", url, width=1200, height=820, min_size=(780, 580))

        def choose_folder() -> str:
            if window.get_current_url() not in {url, url + "/"}:
                return ""
            folder_dialog = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
            result = window.create_file_dialog(folder_dialog)
            return result[0] if result else ""

        def choose_file(initial_dir: str = "") -> str:
            if window.get_current_url() not in {url, url + "/"}:
                return ""
            open_dialog = webview.FileDialog.OPEN if hasattr(webview, "FileDialog") else webview.OPEN_DIALOG
            directory = initial_dir if initial_dir and Path(initial_dir).is_dir() else ""
            result = window.create_file_dialog(open_dialog, directory=directory)
            return result[0] if result else ""

        window.expose(choose_folder, choose_file)
        webview.start()
    except Exception as exc:
        print(f"Native desktop window unavailable ({exc}), opening in browser: {url}")
        webbrowser.open(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
