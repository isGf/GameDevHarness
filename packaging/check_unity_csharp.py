"""Offline C# compiler verification for GameDevHarness's bundled Unity Editor plugin.

Locates an installed Unity Editor's managed assemblies (UnityEngine / UnityEditor DLLs)
and compiles the plugin scripts with `dotnet build` into a temporary directory, catching
C# syntax, type, and API compatibility errors in seconds without opening Unity.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = REPO_ROOT / "src" / "harness" / "desktop" / "unity_plugin"
DEFAULT_UNITY_ROOTS = (
    Path(r"C:\Program Files\Unity\Hub\Editor"),
    Path(r"D:\Unity\Hub\Editor"),
    Path(r"C:\Program Files\Unity"),
)


def find_unity_managed_dirs() -> list[tuple[str, Path]]:
    """Return discovered (version_label, managed_unityengine_dir) pairs, newest first."""
    found: list[tuple[str, Path]] = []
    env_editor = os.environ.get("UNITY_EDITOR_DIR", "").strip()
    if env_editor:
        p = Path(env_editor)
        for cand in (p / "Data" / "Managed" / "UnityEngine", p / "Editor" / "Data" / "Managed" / "UnityEngine", p):
            if (cand / "UnityEditor.dll").is_file() or (cand / "UnityEditor.CoreModule.dll").is_file():
                found.append((p.name, cand))
                break
    for root in DEFAULT_UNITY_ROOTS:
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir(), reverse=True):
            managed = child / "Editor" / "Data" / "Managed" / "UnityEngine"
            if (managed / "UnityEditor.CoreModule.dll").is_file() and (managed / "UnityEngine.CoreModule.dll").is_file():
                found.append((child.name, managed))
    # Deduplicate by resolved path
    dedup: list[tuple[str, Path]] = []
    seen: set[Path] = set()
    for label, path in found:
        rp = path.resolve()
        if rp not in seen:
            seen.add(rp)
            dedup.append((label, rp))
    return dedup


def _collect_plugin_cs_files(plugin_root: Path) -> tuple[list[Path], list[Path]]:
    """Return (core_editor_cs, optional_testrunner_cs)."""
    editor_dir = plugin_root / "Editor"
    core = sorted(p for p in editor_dir.glob("*.cs") if p.is_file())
    test_dir = editor_dir / "TestRunner"
    test_cs = sorted(p for p in test_dir.glob("*.cs") if p.is_file()) if test_dir.is_dir() else []
    return core, test_cs


def compile_against_unity(
    label: str,
    managed_dir: Path,
    cs_files: list[Path],
    *,
    defines: list[str] | None = None,
    extra_refs: list[Path] | None = None,
) -> tuple[bool, str]:
    dotnet = shutil.which("dotnet")
    if not dotnet:
        return False, "dotnet SDK not found in PATH."
    if not cs_files:
        return False, "No C# source files found."

    refs: list[Path] = []
    for dll in sorted(managed_dir.glob("*.dll")):
        name = dll.name
        if name.startswith(("UnityEngine", "UnityEditor")):
            refs.append(dll)
    parent_managed = managed_dir.parent
    for extra in ("UnityEngine.dll", "UnityEditor.dll"):
        cand = parent_managed / extra
        if cand.is_file() and cand.name not in {r.name for r in refs}:
            refs.append(cand)
    if extra_refs:
        refs.extend(extra_refs)

    define_str = ";".join(["UNITY_EDITOR", "UNITY_EDITOR_WIN", *(defines or ())])
    with tempfile.TemporaryDirectory(prefix="gamedevharness-unity-cs-") as td:
        tmp = Path(td)
        compile_items = "\n".join(
            f'    <Compile Include="{escape(str(p.resolve()))}" Link="{escape(p.name)}" />'
            for p in cs_files
        )
        ref_items = "\n".join(
            f'    <Reference Include="{escape(dll.stem)}"><HintPath>{escape(str(dll.resolve()))}</HintPath><Private>false</Private></Reference>'
            for dll in refs
        )
        csproj = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>netstandard2.1</TargetFramework>
    <LangVersion>9.0</LangVersion>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>
    <GenerateAssemblyInfo>false</GenerateAssemblyInfo>
    <DefineConstants>{escape(define_str)}</DefineConstants>
    <NoWarn>CS0618;CS0649;CS0169</NoWarn>
    <TreatWarningsAsErrors>false</TreatWarningsAsErrors>
    <ProduceReferenceAssembly>false</ProduceReferenceAssembly>
  </PropertyGroup>
  <ItemGroup>
{compile_items}
  </ItemGroup>
  <ItemGroup>
{ref_items}
  </ItemGroup>
</Project>
"""
        csproj_path = tmp / "GameDevHarnessCheck.csproj"
        csproj_path.write_text(csproj, encoding="utf-8")
        res = subprocess.run(
            [dotnet, "build", str(csproj_path), "--nologo", "-v", "minimal"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
        return res.returncode == 0, res.stdout


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile-check GameDevHarness Unity Editor C# scripts offline.")
    parser.add_argument("--unity-dir", default="", help="Optional path to a Unity Editor version directory.")
    parser.add_argument("--all-installed", action="store_true", help="Check against both newest 2022.x and newest 6000.x if present.")
    args = parser.parse_args()

    if args.unity_dir:
        os.environ["UNITY_EDITOR_DIR"] = args.unity_dir

    discovered = find_unity_managed_dirs()
    if not discovered:
        print("UNITY_CS_SKIP: No installed Unity Editor managed assemblies found.")
        return 0

    targets: list[tuple[str, Path]] = []
    if args.all_installed:
        for prefix in ("Unity-6000", "6000.", "2023.", "2022.3"):
            match = next((item for item in discovered if item[0].startswith(prefix)), None)
            if match and match not in targets:
                targets.append(match)
        if not targets:
            targets = [discovered[0]]
    else:
        targets = [discovered[0]]

    core_cs, _test_cs = _collect_plugin_cs_files(PLUGIN_ROOT)
    ok_all = True
    for label, managed in targets:
        ok, output = compile_against_unity(label, managed, core_cs)
        if ok:
            print(f"UNITY_CS_OK version={label} files={len(core_cs)}")
        else:
            ok_all = False
            print(f"UNITY_CS_FAIL version={label} files={len(core_cs)}")
            print(output)
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
