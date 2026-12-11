from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from pathlib import Path

DATA_DIRECTORY_NAME = ".harnesswk"
LEGACY_DATA_DIRECTORY_NAME = ".harness"


def _has_desktop_data(directory: Path) -> bool:
    database = directory / "sessions.sqlite3"
    if not database.is_file():
        return False
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return bool(tables & {"sessions", "model_defaults", "model_profiles"})


def data_directory(workspace: Path) -> Path:
    """Reuse the existing HarnessWK data directory under its new name."""
    workspace = workspace.resolve()
    current = workspace / DATA_DIRECTORY_NAME
    legacy = workspace / LEGACY_DATA_DIRECTORY_NAME
    if not legacy.is_dir() or legacy.resolve() != legacy:
        return current

    desktop_data = _has_desktop_data(legacy)
    if current.exists():
        if desktop_data and not (current / "sessions.sqlite3").is_file():
            raise FileExistsError(f"Both {legacy} and {current} exist. The existing session data is still in {legacy}.")
        return current

    cli_traces = (legacy / "traces").glob("*.jsonl")
    if desktop_data or any(re.fullmatch(r"\d{8}_\d{6}_[a-f0-9]{6}\.jsonl", trace.name) for trace in cli_traces):
        try:
            legacy.rename(current)
        except FileNotFoundError:
            if legacy.exists() or not current.is_dir():
                raise
        except PermissionError as exc:
            raise PermissionError(f"Could not move {legacy} to {current}. Close any older HarnessWK instance and retry.") from exc
    return current
