"""Discover local Blender installations and install/enable the GameDevHarness Blender Add-on."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

BLENDER_PLUGIN_SOURCE = Path(__file__).with_name("blender_plugin") / "gamedevharness_blender.py"
ADDON_MODULE = "gamedevharness_blender"


@dataclass(frozen=True)
class BlenderInstall:
    version: str
    executable: Path | None
    addons_dir: Path

    @property
    def target_file(self) -> Path:
        return self.addons_dir / f"{ADDON_MODULE}.py"


def _norm(raw: bytes) -> bytes:
    return raw.replace(b"\r\n", b"\n")


def _extract_version_from_text(text: str) -> str:
    match = re.search(r"(\d+\.\d+)", text)
    return match.group(1) if match else ""


def _user_blender_config_root() -> Path:
    if os.name == "nt":
        appdata = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return appdata / "Blender Foundation" / "Blender"
    return Path.home() / ".config" / "blender"


def _probe_exe_version(exe: Path) -> str:
    ver = _extract_version_from_text(exe.parent.name)
    if ver:
        return ver
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        out = subprocess.check_output(
            [str(exe), "--version"],
            stderr=subprocess.STDOUT,
            timeout=6,
            creationflags=flags,
        ).decode("utf-8", errors="ignore")
        return _extract_version_from_text(out)
    except Exception:
        return ""


def _scan_windows_drives_for_blender() -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()

    def _add(exe: Path) -> None:
        if exe.is_file():
            key = str(exe.resolve()).lower()
            if key not in seen:
                seen.add(key)
                found.append(exe.resolve())

    which = shutil.which("blender")
    if which:
        _add(Path(which))

    if os.name == "nt":
        for drive_letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            drive = Path(f"{drive_letter}:\\")
            if not drive.exists():
                continue
            for rel in ("Program Files\\Blender Foundation", "Program Files (x86)\\Blender Foundation", "Blender Foundation"):
                bf_dir = drive / rel
                if not bf_dir.is_dir():
                    continue
                try:
                    for sub in sorted(bf_dir.iterdir(), reverse=True):
                        if sub.is_dir():
                            _add(sub / "blender.exe")
                except OSError:
                    continue
    return found


def discover_blender_installations(custom_exe: str | Path | None = None) -> list[BlenderInstall]:
    """Return discovered Blender installations sorted newest version first."""
    config_root = _user_blender_config_root()
    by_version: dict[str, BlenderInstall] = {}

    if custom_exe:
        exe = Path(custom_exe).expanduser().resolve()
        if exe.is_dir():
            exe = exe / ("blender.exe" if os.name == "nt" else "blender")
        if exe.is_file():
            ver = _probe_exe_version(exe) or "custom"
            by_version[ver] = BlenderInstall(
                version=ver,
                executable=exe,
                addons_dir=config_root / ver / "scripts" / "addons",
            )

    for exe in _scan_windows_drives_for_blender():
        ver = _probe_exe_version(exe)
        if not ver:
            continue
        if ver not in by_version:
            by_version[ver] = BlenderInstall(
                version=ver,
                executable=exe,
                addons_dir=config_root / ver / "scripts" / "addons",
            )

    if config_root.is_dir():
        try:
            for entry in config_root.iterdir():
                if entry.is_dir() and re.fullmatch(r"\d+\.\d+", entry.name):
                    ver = entry.name
                    if ver not in by_version:
                        by_version[ver] = BlenderInstall(
                            version=ver,
                            executable=None,
                            addons_dir=entry / "scripts" / "addons",
                        )
        except OSError:
            pass

    def _sort_key(inst: BlenderInstall) -> tuple[int, int]:
        parts = inst.version.split(".")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            return (int(parts[0]), int(parts[1]))
        return (0, 0)

    return sorted(by_version.values(), key=_sort_key, reverse=True)


def blender_plugin_status(custom_exe: str | Path | None = None) -> dict:
    installs = discover_blender_installations(custom_exe)
    if not installs:
        return {
            "status": "not_found",
            "installations": [],
            "primary_version": "",
            "primary_executable": "",
        }
    bundled_hash = sha256(_norm(BLENDER_PLUGIN_SOURCE.read_bytes())).hexdigest() if BLENDER_PLUGIN_SOURCE.is_file() else ""
    primary = installs[0]
    if not primary.target_file.is_file():
        status = "not_installed"
    else:
        existing_hash = sha256(_norm(primary.target_file.read_bytes())).hexdigest()
        status = "up_to_date" if existing_hash == bundled_hash else "update_available"

    return {
        "status": status,
        "primary_version": primary.version,
        "primary_executable": str(primary.executable) if primary.executable else "",
        "primary_addons_dir": str(primary.addons_dir),
        "installations": [
            {
                "version": inst.version,
                "executable": str(inst.executable) if inst.executable else "",
                "addons_dir": str(inst.addons_dir),
                "installed": inst.target_file.is_file(),
            }
            for inst in installs
        ],
    }


def install_blender_plugin(custom_exe: str | Path | None = None) -> dict:
    """Copy the bundled Blender Add-on into Blender's addons folder and auto-enable it."""
    if not BLENDER_PLUGIN_SOURCE.is_file():
        raise ValueError("内置 Blender 插件源码缺失，请重新安装 GameDevHarness。")
    installs = discover_blender_installations(custom_exe)
    if not installs:
        raise ValueError("未检测到本机安装的 Blender。请先安装 Blender 4.2+ 或手动指定 blender.exe 路径。")

    target = installs[0]
    target.addons_dir.mkdir(parents=True, exist_ok=True)
    raw = BLENDER_PLUGIN_SOURCE.read_bytes()
    tmp = target.target_file.with_suffix(".tmp")
    tmp.write_bytes(raw)
    tmp.replace(target.target_file)

    auto_enabled = False
    enable_note = ""
    if target.executable and target.executable.is_file():
        expr = (
            "import addon_utils, bpy; "
            f"addon_utils.enable('{ADDON_MODULE}', default_set=True, persistent=True); "
            "bpy.ops.wm.save_userpref(); "
            "print('GDH_ADDON_ENABLED_OK')"
        )
        try:
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            proc = subprocess.run(
                [str(target.executable), "--background", "--python-expr", expr],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                creationflags=flags,
            )
            auto_enabled = "GDH_ADDON_ENABLED_OK" in (proc.stdout or "")
            if not auto_enabled:
                enable_note = (proc.stderr or proc.stdout or "").strip()[:300]
        except Exception as exc:
            enable_note = str(exc)

    return {
        "installed": True,
        "version": target.version,
        "addon_path": str(target.target_file),
        "executable": str(target.executable) if target.executable else "",
        "auto_enabled": auto_enabled,
        "detail": enable_note or str(target.target_file),
        "note": (
            f"已安装并自动启用 Blender {target.version} 插件，点击「启动 Blender」即可连接"
            if auto_enabled
            else f"已复制插件到 Blender {target.version}，请在 Blender 插件设置中勾选 GameDevHarness Bridge"
        ),
    }


def launch_blender(custom_exe: str | Path | None = None) -> dict:
    """Launch the local Blender GUI application in a detached process."""
    installs = discover_blender_installations(custom_exe)
    target = next((inst for inst in installs if inst.executable and inst.executable.is_file()), None)
    if target is None or target.executable is None:
        raise ValueError("未找到本机 blender.exe，请展开下方手动指定路径。")

    exe = target.executable
    flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
    subprocess.Popen(
        [str(exe)],
        cwd=str(exe.parent),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )
    return {
        "launched": True,
        "version": target.version,
        "executable": str(exe),
    }
