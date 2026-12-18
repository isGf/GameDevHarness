from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from os import fstat
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from harness.safety.policy import SafetyPolicy
from harness.tools.registry import ToolRegistry

_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".pytest_cache"}
MAX_FILE_SNAPSHOT_BYTES = 128 * 1024


@dataclass(frozen=True)
class FileVersion:
    path: Path
    fingerprint: bytes | tuple[int, ...] | Literal["unavailable"] | None
    content: bytes | None

    @classmethod
    def read(cls, path: Path) -> FileVersion:
        try:
            if not path.is_file():
                return cls(path, None, None)
            with path.open("rb") as stream:
                content = stream.read(MAX_FILE_SNAPSHOT_BYTES + 1)
                if len(content) > MAX_FILE_SNAPSHOT_BYTES:
                    info = fstat(stream.fileno())
                    return cls(path, (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns), None)
        except FileNotFoundError:
            return cls(path, None, None)
        return cls(path, sha256(content).digest(), content)

    @classmethod
    def capture(cls, path: Path) -> FileVersion:
        try:
            return cls.read(path)
        except OSError:
            return cls(path, "unavailable", None)


class ReadFileArgs(BaseModel):
    path: str = Field(description="Path to the file, relative to workspace or absolute.")
    start_line: int = Field(default=1, ge=1, description="1-based start line number.")
    end_line: int | None = Field(default=None, ge=1, description="1-based inclusive end line.")


class WriteFileArgs(BaseModel):
    path: str = Field(description="Path to write.")
    content: str = Field(description="Full text content to write to the file.")


class FileEditPatch(BaseModel):
    target: str = Field(description="Exact existing text block to replace.")
    replacement: str = Field(description="Replacement text.")


class EditFileArgs(BaseModel):
    path: str = Field(description="Path to the file to edit.")
    target: str | None = Field(default=None, description="Exact existing text block to replace (for a single edit).")
    replacement: str | None = Field(default=None, description="Replacement text (for a single edit).")
    edits: list[FileEditPatch] | None = Field(
        default=None,
        description="Multiple {target, replacement} patches applied sequentially to this file in one call.",
    )

    @model_validator(mode="after")
    def validate_mode(self) -> EditFileArgs:
        has_single = self.target is not None or self.replacement is not None
        has_batch = self.edits is not None
        if has_single and has_batch:
            raise ValueError("Provide either target+replacement or edits, not both.")
        if has_batch:
            if not self.edits:
                raise ValueError("edits must contain at least one {target, replacement} item.")
            return self
        if self.target is None or self.replacement is None:
            raise ValueError("Provide target and replacement, or a non-empty edits list.")
        return self


class ListDirArgs(BaseModel):
    path: str = Field(default=".", description="Directory path to list.")


class SearchFilesArgs(BaseModel):
    pattern: str = Field(description="Regex or substring pattern to search for.")
    path: str = Field(default=".", description="Directory or single file path to search.")
    file_glob: str = Field(default="*", description="Filename glob filter when path is a directory, e.g. '*.py'.")


def _decode_text_strict(raw: bytes) -> tuple[str, str]:
    """Decode text bytes using UTF-8 (with/without BOM), UTF-16 BOM, or GB18030/GBK."""
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            pass
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8", "gb18030"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise ValueError("无法识别文件文本编码（支持 UTF-8、UTF-8 BOM、GB18030/GBK、UTF-16），请检查是否为二进制文件。")


def _decode_text_lossy(raw: bytes) -> str:
    try:
        text, _ = _decode_text_strict(raw)
        return text
    except ValueError:
        return raw.decode("utf-8", errors="replace")


def _apply_patch(text: str, target: str, replacement: str, label: str = "") -> str:
    if not target:
        raise ValueError(f"{label}Target text must not be empty.")
    count = text.count(target)
    if count == 0:
        raise ValueError(f"{label}Target text not found in file. Check exact whitespace and content.")
    if count > 1:
        raise ValueError(
            f"{label}Target text matched {count} times; provide more surrounding context to make it unique."
        )
    return text.replace(target, replacement, 1)


def replace_file_text(text: str, args: EditFileArgs) -> str:
    if args.edits:
        updated = text
        for idx, patch in enumerate(args.edits, start=1):
            updated = _apply_patch(updated, patch.target, patch.replacement, label=f"Edit #{idx}: ")
        return updated
    assert args.target is not None and args.replacement is not None
    return _apply_patch(text, args.target, args.replacement)


def register_fs_tools(
    registry: ToolRegistry, policy: SafetyPolicy,
    *, record_write: Callable[[FileVersion, FileVersion], None] | None = None,
) -> None:
    """Register workspace filesystem tools."""

    def write_text(
        target: Path,
        text: str,
        before: FileVersion | None,
        *,
        encoding: str = "utf-8",
        crlf: bool = False,
    ) -> None:
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        payload = normalized.replace("\n", "\r\n") if crlf else normalized
        target.write_bytes(payload.encode(encoding))
        if record_write is not None and before is not None:
            record_write(before, FileVersion.capture(target))

    @registry.register(
        name="read_file",
        description="Read a text file with line numbers. Use start_line and end_line for large files.",
        args_model=ReadFileArgs,
        risk_level="read",
    )
    def read_file(args: ReadFileArgs) -> str:
        target = policy.resolve_path(args.path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {args.path}")

        lines = _decode_text_lossy(target.read_bytes()).splitlines()
        start_idx = args.start_line - 1
        end_idx = args.end_line if args.end_line is not None else len(lines)
        selected = lines[start_idx:end_idx]
        numbered = [f"{i}: {line}" for i, line in enumerate(selected, start=args.start_line)]
        return "\n".join(numbered) if numbered else "(empty range)"

    @registry.register(
        name="write_file",
        description="Create or overwrite a file with the given content.",
        args_model=WriteFileArgs,
        risk_level="write",
    )
    def write_file(args: WriteFileArgs) -> str:
        target = policy.resolve_path(args.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        before = FileVersion.capture(target) if record_write is not None else None
        write_text(target, args.content, before)
        return f"Wrote {len(args.content)} chars to {target}"

    @registry.register(
        name="edit_file",
        description=(
            "Replace one or multiple exact text blocks in an existing file. "
            "Use target+replacement for one change, or edits=[{target, replacement}, ...] "
            "to apply several changes to the same file in a single call."
        ),
        args_model=EditFileArgs,
        risk_level="write",
    )
    def edit_file(args: EditFileArgs) -> str:
        target = policy.resolve_path(args.path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {args.path}")

        before = FileVersion.capture(target) if record_write is not None else None
        raw = before.content if (before is not None and before.content is not None) else target.read_bytes()
        decoded, encoding = _decode_text_strict(raw)
        crlf = "\r\n" in decoded
        text = decoded.replace("\r\n", "\n").replace("\r", "\n")
        updated = replace_file_text(text, args)
        write_text(target, updated, before, encoding=encoding, crlf=crlf)
        if args.edits:
            return f"Edited {target} successfully ({len(args.edits)} edits)."
        return f"Edited {target} successfully."

    @registry.register(
        name="list_dir",
        description="List files and subdirectories in a directory.",
        args_model=ListDirArgs,
        risk_level="read",
    )
    def list_dir(args: ListDirArgs) -> str:
        target = policy.resolve_path(args.path)
        if not target.is_dir():
            raise NotADirectoryError(f"Not a directory: {args.path}")

        entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        lines = []
        for entry in entries:
            try:
                policy.resolve_path(str(entry))
            except (OSError, ValueError):
                continue
            lines.append(f"{'[DIR] ' if entry.is_dir() else '      '}{entry.name}")
        return "\n".join(lines) if lines else "(empty directory)"

    @registry.register(
        name="search_files",
        description="Search for a regex pattern in files under a directory or inside a single file.",
        args_model=SearchFilesArgs,
        risk_level="read",
    )
    def search_files(args: SearchFilesArgs) -> str:
        root = policy.resolve_path(args.path)
        if not root.exists():
            raise FileNotFoundError(f"Path not found: {args.path}")
        if not root.is_dir() and not root.is_file():
            raise NotADirectoryError(f"Not a file or directory: {args.path}")

        regex = re.compile(args.pattern)
        matches: list[str] = []
        max_matches = 100

        candidates = [root] if root.is_file() else root.rglob(args.file_glob)
        for file_path in candidates:
            if root.is_dir() and any(part in _SKIP_DIRS for part in file_path.parts):
                continue
            if not file_path.is_file():
                continue
            try:
                resolved_file = policy.resolve_path(str(file_path))
                content = _decode_text_lossy(resolved_file.read_bytes())
            except (OSError, ValueError):
                continue

            rel = file_path.relative_to(policy.workspace_root)
            for line_no, line in enumerate(content.splitlines(), start=1):
                if regex.search(line):
                    matches.append(f"{rel}:{line_no}: {line.strip()[:200]}")
                    if len(matches) >= max_matches:
                        matches.append("... (truncated at 100 matches)")
                        return "\n".join(matches)

        return "\n".join(matches) if matches else "No matches found."
