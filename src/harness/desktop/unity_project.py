from __future__ import annotations

import os
import re
import stat
import time
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from harness.safety.policy import SafetyPolicy

UNITY_PLUGIN_ROOT = Path(__file__).with_name("unity_plugin")
UNITY_PLUGIN = UNITY_PLUGIN_ROOT / "Editor"
PACKAGE_NAME = "com.gamedevharness.unity"
LEGACY_PACKAGE_NAME = "com.harnesswk.unity"
PIPE_SCRIPT = "Editor/HarnessEditorPipe.cs"
_DISPATCHER_FILES = {"Editor/HarnessEditorCommands.cs", PIPE_SCRIPT}
_WIN_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.35, 0.6)

# LF-normalized SHA-256 hashes of previously shipped plugin files (keyed by basename for
# backward compatibility with legacy Assets/HarnessWK/Editor/ and Packages/com.harnesswk.unity/ installs).
SHIPPED_SCRIPT_HASHES: dict[str, set[str]] = {
    "package.json": {
        "0df44bec45349d007dfb84a1290b5b7be5009ce41f153c13335437790f2f1110",
        "5f12f291d5d4f2678d3e03912ec2c10c8f5f19cd9f7c4436a6b918da08a45b20",
        "0b4dedfbfa4a89ee93edd0c3fae12981a4856fd77125cb3c7984a549473b8e47",
        "5d51b60626f6458664f16600f89e1fa54c18509243592ebac242a3b61f8de622",
        "30263a1e4eb379d43c8933aaed6374d6b72a22375b10724579b7da60293f6406",
    },
    "HarnessWK.UnityEditor.asmdef": {
        "a586efedd71e3aade6eccdde9bafda423821257e0894d8934cec490a83b41e9f",
    },
    "HarnessWK.UnityEditor.TestRunner.asmdef": {
        "bb7b5d2179de14baa969fef2c8084ac00173272c6ae73b17737b9e43318fe5c2",
    },
    "GameDevHarness.UnityEditor.asmdef": {
        "1c7fb241d3b8df94bf89e54037799d24bb30aec336ff926c69d983f50cf92f2d",
    },
    "GameDevHarness.UnityEditor.TestRunner.asmdef": {
        "b83ddff5fc6691be35ec28ed35b672d59c920522e03016f62b33a3908cc3d69c",
    },
    "HarnessEditorPipe.cs": {
        "2740f763a1d891d445666fbfd52ea5f52612a9d01c2740b8a29cb5cc389235c1",
        "d103cde39f5f1380b2e9613034f5a354b82afa97c9fceae58c05977631ea35fb",
        "e63aae0575b4e327135641e4672d7c78c17d1938499ddd62ba206ece055665f0",
        "c75955b2dffaca5aaeab7362cc142e459aa35819f7c4119789af3d0a9e328445",
    },
    "HarnessEditorCommands.cs": {
        "873261de955744ab71ea4a20eec22d181fa20f6f06b4b60868d6333b9472499a",
        "80962d8e5a5576dd87a3e4be47ce3ffe7bd612ce6b7dc424fdb7b816acda6657",
        "81364ca1d24a1871e46abecc9bab64033a9d7af85c27e4a9ae51c0d41bf8465b",
        "03612a852ad3416680506320ca5abcefc5c6a9c14423de4ef6913a9c6964ace1",
        "a974394c47c4143ebd3f4f303e0835c52711d1cbbbb97824429dc13beee44db7",
        "69c3b74da6a42bf008e30f70f68dd2be7018bdf0a9c0887f2a7f1bad41bbdafe",
        "cf83ec452f28ee7d84d8a8f66dc4c802da6e57a8ed88265e060cedbad49ffeca",
        "a4505027e1592921d6dac7c544f3600114ea29a51464e4bf544ea32168bd183e",
        "d9ad1845fdab92907c9e6b67a5ea1a0f20bf1f82655a24485bdf404cf3533c12",
        "69e1b1b5e427e34a16c54d6a28efac22c654877fce5cb03168a585657afa8cab",
        "adaefd7e8252a1e9a99d58c04fe695414a24918239990eb23540a8663bf2d886",
        "14d4ff5b1c9e04b6d7d0f7f818b6ecf9bc4e5b8386857bc0884accc246007196",
        "e66b14617eb6fa238ee07765b37122faed82de4daf7ae2fcd83ca25d6c853de7",
    },
    "HarnessEditorAudit.cs": {
        "c164eccf55c22a2a1630a62eac49387e03754db8a16cf041932882c8e930311d",
        "c90cb1039046d7b8222b4bc7d20c3101dcdaafc4e19e8604afa865d39fc0475e",
        "c56f692df20760e21d2e7e971588639e7aa5f5455655d3893d72089d6816f610",
        "e931fe2f5724857d68caf6eb0d46fdaee760707479f4be12a4003c8f68f175df",
    },
    "HarnessEditorConsole.cs": {
        "f7b41cab2360cb960cefa4810b3b07066a6bc277a9f246151ad90be51f4aa21e",
        "ca97fcd5d74112f588125791e7b4de2d90b59c2f9515f5688191183a97b7a06e",
        "d922bfe53770d7a510f69585f7f0caa932af4192f758984962fb083621764acf",
        "10d296703650b700d2f7079c7f3a4321bfa4b78abf781bf1c467514d6f676c93",
    },
    "HarnessEditorOperations.cs": {
        "52cbaa25b26a5f3a7a57b3b9aceea100ca02dd1fad785b52af837187740d67e3",
        "78c0d9d98a7a328d0f1d236c9a0f52f52b9a2b9fcc0eaef53d8abfd0273b2858",
        "10792bcb97b117a37af9f59c44c544a9167c5ee64effcaa4573e493e115f447f",
        "00c0d8014e67c62d955d1446df792ee8769790cfa867907d2afe851f739ed60e",
        "7e5c444d30610382fcf703a0ad099f5639c6b10e55006883048b513f25c74936",
        "d94881fc293a41c956c444660628fdeb70b35ec2fdd376d056e5b61df58aa857",
        "096eb112ffc75d728ff381aacc52dc6e991919e0d896dbc5a0bc5a6136138371",
        "c920da8b47e3dfb2e896340c9a9755f6dbe3c4d1a16bb3afd8e3539f3f5a801d",
        "a4f1bb93b4218c92511d506bb527de02205f81537ab092ebe5f5247aba45bfca",
    },
    "HarnessEditorExtras.cs": {
        "f98091f23af5bdba949aaf5236f5e41cc9562421cdc82e833e910a59641bd829",
        "e4357546d4ffda35ae75a5f3def930623ec07dc4296105b7869e4b85f1a9a40c",
        "a6c0ab6a65366a67fc38e5bc7dbe4b1e5fc00b39778d6bf4cce5dc105a099000",
    },
    "HarnessEditorDomain.cs": {
        "186cd89db5b6cb05027b608362bb8aa25ba159d5f7292fb4eb3aa1e3cb2b34c9",
        "3636f22976fd01c6bfefff7295c31f99bc491632366c2373b57c2f14d79d8900",
    },
    "HarnessTestRunnerBridge.cs": {
        "d8329b8106e0196241aa5bb424e51626660a896e8f3e8706762db738e9aa49f6",
        "5e260cee2d6a611e4d5a71bb51c71c5de0c8d5434c46e4e9c1cba279d7d70784",
    },
    "HarnessSceneEdit.cs": {
        "ef7fc7a6f4d19d07d24544f46c60287cd12f1653a10bda810788ff47e8b3c8da",
        "62bb823d03362f376b3cbf5e0e4be55d771d2b2cebb4756c8f831d8acbe7badd",
        "b0f49195a00ddef1ea5508a125cc26ba18e311597f62d0701219a8c250ea095e",
        "c800b5348dac69ff0e97341dc6577881d0384f55252ab1cdab72378b805c7c99",
        "5c21dec49ab7f2c9e83484e28d7e071b2efa649f8553a11858fc3509e980eba1",
    },
    "HarnessSceneEditWindow.cs": {
        "a90d88a384e6cbef8b06ff82ca1d57f032c9dc227fb177f0fe452946fec862c4",
        "43dca1d413b8954a8fec1fab002d3bfe607e747f9a722c554f6d8562a55355d4",
    },
}

ADDED_SCRIPTS = {
    "package.json",
    "GameDevHarness.UnityEditor.asmdef",
    "GameDevHarness.UnityEditor.TestRunner.asmdef",
    "HarnessEditorOperations.cs",
    "HarnessEditorConsole.cs",
    "HarnessEditorAudit.cs",
    "HarnessEditorExtras.cs",
    "HarnessEditorDomain.cs",
    "HarnessEditorAssets.cs",
    "HarnessTestRunnerBridge.cs",
}

OBSOLETE_PACKAGE_FILES = (
    "Editor/HarnessSceneEditWindow.cs",
)


def _bundled_package_files() -> dict[str, bytes]:
    """Return relative POSIX path -> bytes for every file shipped inside unity_plugin/."""
    files: dict[str, bytes] = {}
    if not UNITY_PLUGIN_ROOT.is_dir():
        return files
    for path in sorted(UNITY_PLUGIN_ROOT.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".cs", ".json", ".asmdef"}:
            continue
        rel = path.relative_to(UNITY_PLUGIN_ROOT).as_posix()
        files[rel] = path.read_bytes()
    return files


def _file_install_order(rel_path: str) -> tuple[int, str]:
    """Write manifests, asmdefs, and helper scripts before the dispatcher and pipe entrypoints."""
    return (1 if rel_path in _DISPATCHER_FILES else 0, rel_path)


def _norm(raw: bytes) -> bytes:
    return raw.replace(b"\r\n", b"\n")


def _is_known_shipped(filename: str, content: bytes, current_by_name: dict[str, bytes]) -> bool:
    normalized = _norm(content)
    current = current_by_name.get(filename)
    if current is not None and normalized == _norm(current):
        return True
    return sha256(normalized).hexdigest() in SHIPPED_SCRIPT_HASHES.get(filename, ())


def _retry_permission(action):
    for delay in (*_WIN_RETRY_DELAYS, None):
        try:
            return action()
        except PermissionError:
            if delay is None:
                raise
            time.sleep(delay)


def _write_new_file(path: Path, source: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    def _create() -> None:
        with path.open("xb") as stream:
            stream.write(source)

    _retry_permission(_create)


def _replace_file(path: Path, expected_previous: bytes, source: bytes, conflict: str) -> None:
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


def _inspect_legacy_assets_dir(
    policy: SafetyPolicy,
    current_by_name: dict[str, bytes],
) -> tuple[str, list[Path]]:
    """Inspect legacy Assets/HarnessWK/Editor installation.

    Returns (state, cs_files) where state is one of:
      - "absent": directory does not exist or is empty
      - "migratable": contains only known shipped HarnessWK scripts
      - "conflict": contains modified or unknown files / unsafe symlinks
    """
    root = policy.workspace_root
    legacy_root = root / "Assets" / "HarnessWK"
    legacy_editor = legacy_root / "Editor"
    if not legacy_editor.exists() and not legacy_editor.is_symlink():
        return "absent", []
    try:
        if legacy_root.is_symlink() or legacy_editor.is_symlink() or not legacy_editor.is_dir():
            return "conflict", []
        if policy.resolve_path(str(legacy_editor)) != legacy_editor:
            return "conflict", []
    except (OSError, PermissionError, ValueError):
        return "conflict", []

    cs_files: list[Path] = []
    for entry in sorted(legacy_editor.iterdir()):
        if entry.is_symlink():
            return "conflict", []
        if entry.is_dir():
            return "conflict", []
        if entry.suffix.lower() == ".meta":
            continue
        if entry.suffix.lower() != ".cs":
            return "conflict", []
        try:
            raw = entry.read_bytes()
        except OSError:
            return "conflict", []
        if not _is_known_shipped(entry.name, raw, current_by_name):
            return "conflict", []
        cs_files.append(entry)

    if not cs_files:
        return "absent", []
    return "migratable", cs_files


def _cleanup_legacy_assets_dir(policy: SafetyPolicy, cs_files: list[Path]) -> None:
    """Remove migrated shipped scripts and empty legacy Assets/HarnessWK directories."""
    root = policy.workspace_root
    legacy_root = root / "Assets" / "HarnessWK"
    legacy_editor = legacy_root / "Editor"
    for cs_path in cs_files:
        for candidate in (cs_path, cs_path.with_name(cs_path.name + ".meta")):
            if candidate.is_file() and not candidate.is_symlink():
                _retry_permission(lambda p=candidate: p.unlink(missing_ok=True))
    for folder in (legacy_editor, legacy_root):
        if folder.is_dir() and not folder.is_symlink():
            leftovers = [p for p in folder.iterdir() if p.suffix.lower() != ".meta"]
            if not leftovers:
                for meta in list(folder.glob("*.meta")):
                    try:
                        meta.unlink(missing_ok=True)
                    except OSError:
                        pass
                try:
                    folder.rmdir()
                except OSError:
                    pass
                folder_meta = folder.with_name(folder.name + ".meta")
                if folder_meta.is_file() and not folder_meta.is_symlink():
                    try:
                        folder_meta.unlink(missing_ok=True)
                    except OSError:
                        pass


def _inspect_legacy_upm_dir(
    policy: SafetyPolicy,
    current_by_name: dict[str, bytes],
) -> tuple[str, list[Path]]:
    """Inspect legacy Packages/com.harnesswk.unity installation for seamless migration."""
    root = policy.workspace_root
    legacy_root = root / "Packages" / LEGACY_PACKAGE_NAME
    if not legacy_root.exists() and not legacy_root.is_symlink():
        return "absent", []
    try:
        if legacy_root.is_symlink() or not legacy_root.is_dir():
            return "conflict", []
        if policy.resolve_path(str(legacy_root)) != legacy_root:
            return "conflict", []
    except (OSError, PermissionError, ValueError):
        return "conflict", []

    shipped_files: list[Path] = []
    for entry in sorted(legacy_root.rglob("*")):
        if entry.is_symlink():
            return "conflict", []
        if entry.is_dir():
            continue
        if entry.suffix.lower() == ".meta":
            continue
        if entry.suffix.lower() not in {".cs", ".json", ".asmdef"}:
            return "conflict", []
        try:
            raw = entry.read_bytes()
        except OSError:
            return "conflict", []
        if not _is_known_shipped(entry.name, raw, current_by_name):
            return "conflict", []
        shipped_files.append(entry)

    if not shipped_files:
        return "absent", []
    return "migratable", shipped_files


def _cleanup_legacy_upm_dir(policy: SafetyPolicy, shipped_files: list[Path]) -> None:
    """Remove migrated shipped files and empty legacy Packages/com.harnesswk.unity directories."""
    root = policy.workspace_root
    legacy_root = root / "Packages" / LEGACY_PACKAGE_NAME
    for file_path in shipped_files:
        for candidate in (file_path, file_path.with_name(file_path.name + ".meta")):
            if candidate.is_file() and not candidate.is_symlink():
                _retry_permission(lambda p=candidate: p.unlink(missing_ok=True))
    if not legacy_root.is_dir() or legacy_root.is_symlink():
        return
    dirs = sorted((p for p in legacy_root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True)
    dirs.append(legacy_root)
    for folder in dirs:
        if folder.is_dir() and not folder.is_symlink():
            leftovers = [p for p in folder.iterdir() if p.suffix.lower() != ".meta"]
            if not leftovers:
                for meta in list(folder.glob("*.meta")):
                    try:
                        meta.unlink(missing_ok=True)
                    except OSError:
                        pass
                try:
                    folder.rmdir()
                except OSError:
                    pass
                folder_meta = folder.with_name(folder.name + ".meta")
                if folder_meta.is_file() and not folder_meta.is_symlink():
                    try:
                        folder_meta.unlink(missing_ok=True)
                    except OSError:
                        pass


def install_unity_plugin(policy: SafetyPolicy) -> bool:
    """Install or upgrade GameDevHarness's Unity Editor plugin as an embedded UPM package under Packages/com.gamedevharness.unity/."""
    if not unity_project_context(policy):
        raise ValueError("请选择 Unity 项目根目录，也就是包含 Assets、Packages 和 ProjectSettings 的文件夹。")
    root = policy.workspace_root
    packages_dir = root / "Packages"
    destination = packages_dir / PACKAGE_NAME
    if packages_dir.is_symlink() or policy.resolve_path(str(destination)) != destination:
        raise ValueError("Unity 插件安装目录必须是项目 Packages 下的实际目录。")

    files = _bundled_package_files()
    if not files:
        raise ValueError("GameDevHarness 缺少内置 Unity 插件文件。")
    current_by_name = {Path(rel).name: raw for rel, raw in files.items()}

    conflict = (
        f"Packages/{PACKAGE_NAME} 或旧版插件目录（Packages/{LEGACY_PACKAGE_NAME} / Assets/HarnessWK/Editor）中存在与内置版本不同的文件。请先检查这些目录。"
    )
    permission_hint = (
        f"无法写入 Unity 插件目录（权限被拒绝或文件正被 Unity/杀毒软件占用）：{destination}。"
        "请稍后重试，或检查该目录是否被设为只读。"
    )

    legacy_state, legacy_files = _inspect_legacy_assets_dir(policy, current_by_name)
    legacy_upm_state, legacy_upm_files = _inspect_legacy_upm_dir(policy, current_by_name)
    if legacy_state == "conflict" or legacy_upm_state == "conflict":
        raise ValueError(conflict)
    has_legacy_migration = legacy_state == "migratable" or legacy_upm_state == "migratable"

    def cleanup_legacy() -> None:
        if legacy_state == "migratable":
            _cleanup_legacy_assets_dir(policy, legacy_files)
        if legacy_upm_state == "migratable":
            _cleanup_legacy_upm_dir(policy, legacy_upm_files)

    def update_existing() -> bool:
        if destination.is_symlink() or not destination.is_dir():
            raise ValueError(conflict)
        empty_dir = not any(destination.iterdir())
        replacements: dict[Path, tuple[str, bytes | None]] = {}
        for rel, source in files.items():
            path = destination / Path(rel)
            if path.is_symlink() or policy.resolve_path(str(path)) != path:
                raise ValueError(conflict)
            name = path.name
            if not path.exists() and (empty_dir or name in ADDED_SCRIPTS):
                replacements[path] = (rel, None)
                continue
            if not path.is_file():
                raise ValueError(conflict)
            previous = path.read_bytes()
            if _norm(previous) == _norm(source):
                continue
            if not _is_known_shipped(name, previous, current_by_name):
                raise ValueError(conflict)
            replacements[path] = (rel, previous)
        obsolete_removals: list[Path] = []
        for rel in OBSOLETE_PACKAGE_FILES:
            obs_path = destination / Path(rel)
            if not obs_path.exists() and not obs_path.is_symlink():
                continue
            if obs_path.is_symlink() or not obs_path.is_file() or policy.resolve_path(str(obs_path)) != obs_path:
                raise ValueError(conflict)
            if not _is_known_shipped(obs_path.name, obs_path.read_bytes(), current_by_name):
                raise ValueError(conflict)
            obsolete_removals.append(obs_path)
        if not replacements and not obsolete_removals and not has_legacy_migration:
            return False

        ordered = sorted(
            replacements.items(),
            key=lambda item: (item[1][1] is not None, *_file_install_order(item[1][0])),
        )
        try:
            for path, (rel, previous) in ordered:
                source = files[rel]
                if previous is None:
                    _write_new_file(path, source)
                else:
                    _replace_file(path, previous, source, conflict)
            for obs_path in obsolete_removals:
                for candidate in (obs_path, obs_path.with_name(obs_path.name + ".meta")):
                    if candidate.is_file() and not candidate.is_symlink():
                        _retry_permission(lambda p=candidate: p.unlink(missing_ok=True))
            cleanup_legacy()
        except PermissionError as exc:
            raise ValueError(permission_hint) from exc
        return True

    if destination.exists() or destination.is_symlink():
        return update_existing()

    try:
        packages_dir.mkdir(exist_ok=True)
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
        for rel in sorted(files, key=_file_install_order):
            target = destination / Path(rel)
            _write_new_file(target, files[rel])
            created.append(target)
        cleanup_legacy()
    except PermissionError as exc:
        for path in reversed(created):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise ValueError(permission_hint) from exc
    except Exception:
        for path in reversed(created):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return True


def unity_plugin_status(policy: SafetyPolicy) -> str:
    """Return plugin install/upgrade status for the workspace without modifying files."""
    if not unity_project_context(policy):
        return "not_unity"
    root = policy.workspace_root
    packages_dir = root / "Packages"
    destination = packages_dir / PACKAGE_NAME
    try:
        if packages_dir.is_symlink() or policy.resolve_path(str(destination)) != destination:
            return "conflict"
    except (OSError, PermissionError, ValueError):
        return "conflict"

    files = _bundled_package_files()
    if not files:
        return "conflict"
    current_by_name = {Path(rel).name: raw for rel, raw in files.items()}

    legacy_state, _ = _inspect_legacy_assets_dir(policy, current_by_name)
    legacy_upm_state, _ = _inspect_legacy_upm_dir(policy, current_by_name)
    if legacy_state == "conflict" or legacy_upm_state == "conflict":
        return "conflict"
    has_legacy_migration = legacy_state == "migratable" or legacy_upm_state == "migratable"

    if not destination.exists() and not destination.is_symlink():
        return "update_available" if has_legacy_migration else "not_installed"
    if destination.is_symlink() or not destination.is_dir():
        return "conflict"
    if not any(destination.iterdir()):
        return "update_available" if has_legacy_migration else "not_installed"

    needs_update = has_legacy_migration
    for rel, source in files.items():
        path = destination / Path(rel)
        try:
            if path.is_symlink() or policy.resolve_path(str(path)) != path:
                return "conflict"
        except (OSError, PermissionError, ValueError):
            return "conflict"
        if not path.exists():
            if path.name in ADDED_SCRIPTS:
                needs_update = True
                continue
            return "conflict"
        if not path.is_file():
            return "conflict"
        previous = path.read_bytes()
        if _norm(previous) == _norm(source):
            continue
        if _is_known_shipped(path.name, previous, current_by_name):
            needs_update = True
            continue
        return "conflict"
    for rel in OBSOLETE_PACKAGE_FILES:
        obs_path = destination / Path(rel)
        if not obs_path.exists() and not obs_path.is_symlink():
            continue
        try:
            if obs_path.is_symlink() or not obs_path.is_file() or policy.resolve_path(str(obs_path)) != obs_path:
                return "conflict"
            if not _is_known_shipped(obs_path.name, obs_path.read_bytes(), current_by_name):
                return "conflict"
        except (OSError, PermissionError, ValueError):
            return "conflict"
        needs_update = True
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
