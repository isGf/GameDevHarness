# -*- mode: python ; coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
SRC = ROOT / "src"
DESKTOP = SRC / "harness" / "desktop"
ICON = Path(SPECPATH) / "GameDevHarness.ico"
CONDA_BIN = Path(sys.prefix) / "Library" / "bin"

datas = [
    (str(DESKTOP / "static"), "harness/desktop/static"),
    (str(DESKTOP / "builtin_skills"), "harness/desktop/builtin_skills"),
    (str(DESKTOP / "unity_plugin"), "harness/desktop/unity_plugin"),
    (str(DESKTOP / "blender_plugin"), "harness/desktop/blender_plugin"),
]
binaries = []
if CONDA_BIN.is_dir():
    for dll_name in (
        "sqlite3.dll",
        "libssl-3-x64.dll",
        "libcrypto-3-x64.dll",
        "ffi.dll",
        "libexpat.dll",
        "liblzma.dll",
        "LIBBZ2.dll",
    ):
        dll_path = CONDA_BIN / dll_name
        if dll_path.is_file():
            binaries.append((str(dll_path), "."))
hiddenimports = [
    "harness.desktop.app",
    "harness.desktop.server",
    "harness.desktop.runtime",
    "harness.desktop.http_routes",
    "harness.desktop.ws_handler",
    "harness.mcp.unity_relay",
    "harness.mcp.blender_relay",
    "harness.tools.windows_job",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.protocols.websockets.wsproto_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "websockets",
    "websockets.legacy",
    "websockets.legacy.server",
    "multipart",
]

for pkg in ("webview", "clr_loader", "pythonnet"):
    try:
        p_datas, p_bins, p_hidden = collect_all(pkg)
        datas += p_datas
        binaries += p_bins
        hiddenimports += p_hidden
    except Exception:
        pass

hiddenimports += collect_submodules("pygments.lexers")
hiddenimports += collect_submodules("pygments.formatters")
hiddenimports += collect_submodules("pygments.styles")

a = Analysis(
    [str(Path(SPECPATH) / "entry_desktop.py")],
    pathex=[str(SRC)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "scipy", "pandas", "IPython", "pytest"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GameDevHarness",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON) if ICON.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="GameDevHarness",
)
