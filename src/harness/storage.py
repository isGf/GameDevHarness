from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from pathlib import Path

DATA_DIRECTORY_NAME = ".gamedevharness"
LEGACY_DATA_DIRECTORY_NAMES = (".harnesswk", ".harness")
LEGACY_DATA_DIRECTORY_NAME = LEGACY_DATA_DIRECTORY_NAMES[0]


def _has_desktop_data(directory: Path) -> bool:
    database = directory / "sessions.sqlite3"
    if not database.is_file():
        return False
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return bool(tables & {"sessions", "model_defaults", "model_profiles"})


def _clear_stray_log_only_directory(current: Path, legacy: Path) -> bool:
    """Remove an empty or desktop.log-only target directory left by a pre-migration windowed launch."""
    if current.is_symlink() or not current.is_dir():
        return False
    entries = list(current.iterdir())
    if any(entry.is_symlink() or not entry.is_file() or entry.name != "desktop.log" for entry in entries):
        return False
    for entry in entries:
        try:
            stray_text = entry.read_text(encoding="utf-8", errors="replace")
            if stray_text.strip() and len(stray_text) <= 512 * 1024:
                with (legacy / "desktop.log").open("a", encoding="utf-8") as dst:
                    dst.write(stray_text)
        except OSError:
            pass
        entry.unlink(missing_ok=True)
    current.rmdir()
    return True


def data_directory(workspace: Path) -> Path:
    """Reuse any existing GameDevHarness/HarnessWK data directory under `.gamedevharness`."""
    workspace = workspace.resolve()
    current = workspace / DATA_DIRECTORY_NAME
    for legacy_name in LEGACY_DATA_DIRECTORY_NAMES:
        legacy = workspace / legacy_name
        if not legacy.is_dir() or legacy.resolve() != legacy:
            continue

        desktop_data = _has_desktop_data(legacy)
        if current.exists():
            if desktop_data and not (current / "sessions.sqlite3").is_file():
                try:
                    cleared = _clear_stray_log_only_directory(current, legacy)
                except OSError:
                    cleared = False
                if not cleared:
                    raise FileExistsError(
                        f"Both {legacy} and {current} exist. The existing session data is still in {legacy}."
                    )
            else:
                return current

        cli_traces = (legacy / "traces").glob("*.jsonl")
        if desktop_data or any(re.fullmatch(r"\d{8}_\d{6}_[a-f0-9]{6}\.jsonl", trace.name) for trace in cli_traces):
            try:
                legacy.rename(current)
            except FileNotFoundError:
                if legacy.exists() or not current.is_dir():
                    raise
            except PermissionError as exc:
                raise PermissionError(
                    f"Could not move {legacy} to {current}. Close any older GameDevHarness instance and retry."
                ) from exc
            return current
    return current
