from __future__ import annotations

import datetime
import sys
import tomllib
import zipfile
from pathlib import Path

FORBIDDEN_NAMES = {".gamedevharness", ".harnesswk", ".env", "sessions.sqlite3", "desktop.log", "mcp.json"}


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("Usage: make_release_zip.py <dist/GameDevHarness>")
    dist_dir = Path(sys.argv[1]).resolve()
    if not dist_dir.is_dir() or not (dist_dir / "GameDevHarness.exe").is_file():
        raise SystemExit(f"Invalid dist directory: {dist_dir}")

    for path in dist_dir.rglob("*"):
        if path.name.lower() in FORBIDDEN_NAMES:
            raise SystemExit(f"Refusing to package personal/runtime file: {path}")

    repo_root = Path(__file__).resolve().parent.parent
    version = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    stamp = datetime.date.today().strftime("%Y%m%d")
    zip_path = dist_dir.parent / f"GameDevHarness-v{version}-{stamp}-win64.zip"
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(dist_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path(dist_dir.name) / file_path.relative_to(dist_dir)
                zf.write(file_path, arcname.as_posix())

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"RELEASE_ZIP_OK path={zip_path} size={size_mb:.1f}MB")


if __name__ == "__main__":
    main()
