from __future__ import annotations

import os
import re
import stat
import time
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from harness.safety.policy import SafetyPolicy

UNITY_PLUGIN = Path(__file__).with_name("unity_plugin") / "Editor"
PIPE_SCRIPT = "HarnessEditorPipe.cs"
_DISPATCHER_SCRIPTS = {"HarnessEditorCommands.cs", PIPE_SCRIPT}
_WIN_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.35, 0.6)
SHIPPED_SCRIPT_HASHES = {
    PIPE_SCRIPT: {"2740f763a1d891d445666fbfd52ea5f52612a9d01c2740b8a29cb5cc389235c1"},
    "HarnessEditorCommands.cs": {
        "873261de955744ab71ea4a20eec22d181fa20f6f06b4b60868d6333b9472499a",
        "80962d8e5a5576dd87a3e4be47ce3ffe7bd612ce6b7dc424fdb7b816acda6657",
        "81364ca1d24a1871e46abecc9bab64033a9d7af85c27e4a9ae51c0d41bf8465b",
        "03612a852ad3416680506320ca5abcefc5c6a9c14423de4ef6913a9c6964ace1",
        "a974394c47c4143ebd3f4f303e0835c52711d1cbbbb97824429dc13beee44db7",
        "69c3b74da6a42bf008e30f70f68dd2be7018bdf0a9c0887f2a7f1bad41bbdafe",
    },
    "HarnessEditorAudit.cs": {
        "c164eccf55c22a2a1630a62eac49387e03754db8a16cf041932882c8e930311d",
    },
    "HarnessEditorConsole.cs": {
        "f7b41cab2360cb960cefa4810b3b07066a6bc277a9f246151ad90be51f4aa21e",
    },
    "HarnessEditorOperations.cs": {
        "52cbaa25b26a5f3a7a57b3b9aceea100ca02dd1fad785b52af837187740d67e3",
        "78c0d9d98a7a328d0f1d236c9a0f52f52b9a2b9fcc0eaef53d8abfd0273b2858",
        "10792bcb97b117a37af9f59c44c544a9167c5ee64effcaa4573e493e115f447f",
    },
    "HarnessSceneEdit.cs": {
        "ef7fc7a6f4d19d07d24544f46c60287cd12f1653a10bda810788ff47e8b3c8da",
        "62bb823d03362f376b3cbf5e0e4be55d771d2b2cebb4756c8f831d8acbe7badd",
    },
}
ADDED_SCRIPTS = {
    "HarnessEditorOperations.cs",
    "HarnessEditorConsole.cs",
    "HarnessEditorAudit.cs",
    "HarnessEditorExtras.cs",
}


def _script_install_order(name: str) -> tuple[int, str]:
    """Write helper/dependency scripts before the dispatcher and pipe entrypoints."""
    return (1 if name in _DISPATCHER_SCRIPTS else 0, name)


def _retry_permission(action):
    for delay in (*_WIN_RETRY_DELAYS, None):
        try:
            return action()
        except PermissionError:
            if delay is None:
                raise
            time.sleep(delay)


def _write_new_script(path: Path, source: bytes) -> None:
    def _create() -> None:
        with path.open("xb") as stream:
            stream.write(source)

    _retry_permission(_create)


def _replace_script(path: Path, expected_previous: bytes, source: bytes, conflict: str) -> None:
    if path.is_symlink() or path.read_bytes() != expected_previous:
        raise ValueError(conflict)
    if not os.access(path, os.W_OK):
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
    tmp = path.parent / f".{path.name}.{uuid4().hex[:8]}.tmp"
    try:
        tmp.write_bytes(source)
        try:
            _retry_permission(lambda: tmp.replace(path))
            return
        except PermissionError:
            # On Windows, Unity/Defender/IDE may open a .cs file with FILE_SHARE_WRITE,
            # which blocks MoveFileExW (WinError 5) while still permitting in-place write.
            if path.is_symlink() or path.read_bytes() != expected_previous:
                raise ValueError(conflict)
            _retry_permission(lambda: path.write_bytes(source))
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def install_unity_plugin(policy: SafetyPolicy) -> bool:
    """Install the plugin or upgrade known bundled files."""
    if not unity_project_context(policy):
        raise ValueError("请选择 Unity 项目根目录，也就是包含 Assets、Packages 和 ProjectSettings 的文件夹。")
    root = policy.workspace_root
    destination = root / "Assets" / "HarnessWK" / "Editor"
    if destination.parent.is_symlink() or policy.resolve_path(str(destination)) != destination:
        raise ValueError("Unity 插件安装目录必须是项目 Assets 下的实际目录。")

    scripts = {script.name: script.read_bytes() for script in UNITY_PLUGIN.glob("*.cs")}
    if not scripts:
        raise ValueError("HarnessWK 缺少内置 Unity 插件文件。")

    conflict = "Assets/HarnessWK/Editor 已存在，其中的插件文件与内置版本不同或不完整。请先检查该目录。"
    permission_hint = (
        f"无法写入 Unity 插件目录（权限被拒绝或文件正被 Unity/杀毒软件占用）：{destination}。"
        "请稍后重试，或检查该目录是否被设为只读。"
    )

    def update_existing() -> bool:
        if destination.is_symlink() or not destination.is_dir():
            raise ValueError(conflict)
        empty_dir = not any(destination.iterdir())
        replacements: dict[Path, bytes | None] = {}
        for name, source in scripts.items():
            path = destination / name
            if path.is_symlink() or policy.resolve_path(str(path)) != path:
                raise ValueError(conflict)
            if not path.exists() and (empty_dir or name in ADDED_SCRIPTS):
                replacements[path] = None
                continue
            if not path.is_file():
                raise ValueError(conflict)
            previous = path.read_bytes()
            if previous.replace(b"\r\n", b"\n") == source.replace(b"\r\n", b"\n"):
                continue
            digest = sha256(previous.replace(b"\r\n", b"\n")).hexdigest()
            if digest not in SHIPPED_SCRIPT_HASHES.get(name, ()):
                raise ValueError(conflict)
            replacements[path] = previous
        if not replacements:
            return False
        # Publish new dependencies before updating the dispatcher/pipe that references them.
        ordered = sorted(
            replacements.items(),
            key=lambda item: (item[1] is not None, *_script_install_order(item[0].name)),
        )
        try:
            for path, previous in ordered:
                source = scripts[path.name]
                if previous is None:
                    _write_new_script(path, source)
                else:
                    _replace_script(path, previous, source, conflict)
        except PermissionError as exc:
            raise ValueError(permission_hint) from exc
        return True

    if destination.exists() or destination.is_symlink():
        return update_existing()

    try:
        destination.parent.mkdir(exist_ok=True)
        try:
            destination.mkdir()
        except FileExistsError:
            return update_existing()
    except PermissionError as exc:
        raise ValueError(permission_hint) from exc

    if destination.is_symlink() or policy.resolve_path(str(destination)) != destination:
        raise ValueError(conflict)

    created: list[Path] = []
    try:
        for name in sorted(scripts, key=_script_install_order):
            target = destination / name
            _write_new_script(target, scripts[name])
            created.append(target)
    except PermissionError as exc:
        for path in reversed(created):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            if destination.is_dir() and not any(destination.iterdir()):
                destination.rmdir()
        except OSError:
            pass
        raise ValueError(permission_hint) from exc
    except Exception:
        for path in reversed(created):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            if destination.is_dir() and not any(destination.iterdir()):
                destination.rmdir()
        except OSError:
            pass
        raise
    return True


def unity_plugin_status(policy: SafetyPolicy) -> str:
    """Return plugin install/upgrade status for the workspace without modifying files."""
    if not unity_project_context(policy):
        return "not_unity"
    root = policy.workspace_root
    destination = root / "Assets" / "HarnessWK" / "Editor"
    try:
        if destination.parent.is_symlink() or policy.resolve_path(str(destination)) != destination:
            return "conflict"
    except (OSError, PermissionError, ValueError):
        return "conflict"
    if not destination.exists() and not destination.is_symlink():
        return "not_installed"
    if destination.is_symlink() or not destination.is_dir():
        return "conflict"
    if not any(destination.iterdir()):
        return "not_installed"

    scripts = {script.name: script.read_bytes() for script in UNITY_PLUGIN.glob("*.cs")}
    if not scripts:
        return "conflict"

    needs_update = False
    for name, source in scripts.items():
        path = destination / name
        try:
            if path.is_symlink() or policy.resolve_path(str(path)) != path:
                return "conflict"
        except (OSError, PermissionError, ValueError):
            return "conflict"
        if not path.exists():
            if name in ADDED_SCRIPTS:
                needs_update = True
                continue
            return "conflict"
        if not path.is_file():
            return "conflict"
        previous = path.read_bytes().replace(b"\r\n", b"\n")
        if previous == source.replace(b"\r\n", b"\n"):
            continue
        if sha256(previous).hexdigest() in SHIPPED_SCRIPT_HASHES.get(name, ()):
            needs_update = True
            continue
        return "conflict"
    return "update_available" if needs_update else "up_to_date"


def unity_editor_version(workspace: Path) -> str:
    """Return m_EditorVersion from ProjectSettings/ProjectVersion.txt if available."""
    try:
        version_path = workspace / "ProjectSettings" / "ProjectVersion.txt"
        if not version_path.is_file():
            return ""
        with version_path.open(encoding="utf-8-sig") as stream:
            match = re.search(r"^m_EditorVersion:[ \t]*([0-9][0-9a-zA-Z.]{0,63})[ \t]*$", stream.read(4096), re.MULTILINE)
        return match[1] if match else ""
    except (OSError, UnicodeError):
        return ""


def unity_project_context(policy: SafetyPolicy) -> str | None:
    """Identify a Unity project in the selected workspace using its version file."""
    try:
        if not all(policy.resolve_path(name).is_dir() for name in ("Assets", "Packages", "ProjectSettings")):
            return None
        version_path = policy.resolve_path("ProjectSettings/ProjectVersion.txt")
        if not version_path.is_file():
            return None
        with version_path.open(encoding="utf-8-sig") as stream:
            match = re.search(r"^m_EditorVersion:[ \t]*([0-9][0-9a-zA-Z.]{0,63})[ \t]*$", stream.read(4096), re.MULTILINE)
    except (OSError, RuntimeError, UnicodeError):
        return None
    version = f" Editor version: {match[1]}." if match else ""
    return f"The selected workspace is a Unity project.{version}"


def unity_workspace_hint(policy: SafetyPolicy) -> str | None:
    """Warn about selecting Assets directly without inspecting its parent."""
    if policy.workspace_root.name.casefold() == "assets":
        return (
            "The selected workspace is an Assets directory. If this is a Unity task, "
            "ask the user to select the Unity project root in the workspace picker "
            "when access to Packages or ProjectSettings is needed. Do not try to access the parent."
        )
    return None
