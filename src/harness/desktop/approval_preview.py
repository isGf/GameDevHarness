from __future__ import annotations

from difflib import unified_diff
from itertools import islice
from typing import Any

from harness.core.types import ToolCall
from harness.safety.policy import SafetyPolicy
from harness.tools.fs import MAX_FILE_SNAPSHOT_BYTES, EditFileArgs, FileVersion, WriteFileArgs, replace_file_text

FILE_WRITE_TOOLS = {"write_file", "edit_file"}
MAX_DIFF_LINES = 240


def file_approval_preview(call: ToolCall, policy: SafetyPolicy) -> tuple[FileVersion | None, dict[str, Any]]:
    args_type = WriteFileArgs if call.name == "write_file" else EditFileArgs
    version = None
    try:
        args = args_type.model_validate(call.arguments)
        version = FileVersion.read(policy.resolve_path(args.path))
        if version.content is None and version.fingerprint is not None:
            return version, {"note": "文件过大，无法在此显示差异。"}
        original = (version.content or b"").decode("utf-8")
        before = original.replace("\r\n", "\n").replace("\r", "\n")
        after = replace_file_text(before, args) if isinstance(args, EditFileArgs) else args.content
    except (OSError, RuntimeError, ValueError):
        return version, {"note": "无法生成文本差异，请查看操作参数。"}

    return version, {
        "path": str(version.path), "creating": version.fingerprint is None,
        **text_diff(before, after),
    }


def text_diff(before: str, after: str, *, show_missing_newline: bool = False) -> dict[str, Any]:
    if max(len(before), len(after)) > MAX_FILE_SNAPSHOT_BYTES:
        return {"note": "改动内容过大，无法在此显示差异。"}

    before_lines, after_lines = before.splitlines(keepends=True), after.splitlines(keepends=True)
    if max(len(before_lines), len(after_lines)) > 2000:
        return {"note": "改动内容过大，无法在此显示差异。"}
    diff = unified_diff(before_lines, after_lines, lineterm="")
    lines = []
    for line in islice(diff, 2, MAX_DIFF_LINES + 3):
        lines.append(line.removesuffix("\n"))
        if show_missing_newline and line[0] in " +-" and not line.endswith("\n"):
            lines.append("\\ 文件末尾无换行")
    if not lines:
        return {"note": "文本内容无差异。"}
    return {
        "lines": [line[:400] + ("…" if len(line) > 400 else "") for line in lines[:MAX_DIFF_LINES]],
        "truncated": len(lines) > MAX_DIFF_LINES or any(len(line) > 400 for line in lines),
    }
