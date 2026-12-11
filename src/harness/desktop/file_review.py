from __future__ import annotations

from base64 import b64decode, b64encode
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness.desktop.approval_preview import text_diff
from harness.tools.fs import FileVersion


def _snapshot(version: FileVersion) -> dict[str, Any]:
    fingerprint = version.fingerprint
    return {
        "fingerprint": fingerprint.hex() if isinstance(fingerprint, bytes) else fingerprint,
        "content": b64encode(version.content).decode("ascii") if version.content is not None else None,
    }


def record_file_change(before: FileVersion, after: FileVersion) -> dict[str, Any] | None:
    if before.fingerprint == after.fingerprint and before.fingerprint != "unavailable":
        return None
    return {"path": str(before.path), "before": _snapshot(before), "after": _snapshot(after)}


def _review_diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    texts = []
    for version in (before, after):
        if version["content"] is None and version["fingerprint"] is not None:
            note = "无法读取文件版本。" if version["fingerprint"] == "unavailable" else "文件过大，未保存文本差异。"
            return {"note": note}
        try:
            text = b64decode(version["content"] or "").decode("utf-8")
        except UnicodeDecodeError:
            return {"note": "文件包含非 UTF-8 内容，无法显示文本差异。"}
        if "\0" in text:
            return {"note": "文件包含二进制内容，无法显示文本差异。"}
        texts.append(text)

    original, updated = texts
    if before["fingerprint"] is None and not updated:
        return {"note": "新建了空文件。"}
    original_lines = original.replace("\r\n", "\n").replace("\r", "\n")
    updated_lines = updated.replace("\r\n", "\n").replace("\r", "\n")
    if original_lines == updated_lines and original != updated:
        return {"note": "仅换行格式发生变化。"}
    return text_diff(original_lines, updated_lines, show_missing_newline=True)


@dataclass
class ReviewedFile:
    path: str
    segments: list[tuple[dict[str, Any], dict[str, Any]]] = field(default_factory=list)

    def add_write(self, before: dict[str, Any], after: dict[str, Any]) -> None:
        if self.segments:
            first, previous = self.segments[-1]
            if previous["fingerprint"] == before["fingerprint"] != "unavailable":
                self.segments[-1] = (first, after)
                return
        self.segments.append((before, after))

    def summary(self) -> dict[str, Any]:
        return {"path": self.path, "creating": self.segments[0][0]["fingerprint"] is None}


def file_review(
    transcript: list[dict[str, Any]], task_id: int | None, file_index: int | None,
) -> dict[str, Any]:
    tasks: dict[int, tuple[str, dict[Path, ReviewedFile]]] = {}
    current_id = None
    for index, event in enumerate(transcript):
        if event["type"] == "user_message":
            current_id = index
        elif current_id is not None and (change := event.get("file_change")):
            if current_id not in tasks:
                message = transcript[current_id]
                title = " ".join(message["text"].split()) or "附件任务"
                tasks[current_id] = (title[:80], {})
            files = tasks[current_id][1]
            path = Path(change["path"])
            if path not in files:
                files[path] = ReviewedFile(change["path"])
            files[path].add_write(change["before"], change["after"])

    if not tasks:
        return {"tasks": []}

    selected_task = task_id if task_id in tasks else next(reversed(tasks))
    files = list(tasks[selected_task][1].values())
    selected_file = file_index if selected_task == task_id and file_index is not None and 0 <= file_index < len(files) else 0
    reviewed_file = files[selected_file]
    return {
        "tasks": [{"id": key, "title": title, "count": len(changes)} for key, (title, changes) in reversed(tasks.items())],
        "task": selected_task,
        "files": [item.summary() for item in files],
        "file": selected_file,
        "segments": [_review_diff(before, after) for before, after in reviewed_file.segments],
    }
