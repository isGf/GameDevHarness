from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

WORKLOG_FILENAME = "GameDevHarness_WorkLog.md"
LEGACY_WORKLOG_FILENAME = "HarnessWK_WorkLog.md"
_WORKLOG_HEADER = (
    "# GameDevHarness Unity 开发工作日志\n\n"
    "> 本文件由 GameDevHarness 在完成 Unity 代码或场景改动后自动维护（最新记录在最上方），"
    "用于帮助 Unity 开发人员快速理解 AI 做了什么、改动了哪些脚本与场景对象，以及如何核对和接手。\n"
)

_NS_RE = re.compile(r"^\s*namespace\s+([A-Za-z_][A-Za-z0-9_.]*)", re.MULTILINE)
_TYPE_RE = re.compile(
    r"^\s*(?:public|internal|private|protected)?\s*(?:sealed|abstract|static|partial)?\s*"
    r"(class|struct|interface|enum)\s+([A-Za-z_][A-Za-z0-9_]*)(?:\s*:\s*([^\r\n{]+))?",
    re.MULTILINE,
)
_FIELD_RE = re.compile(
    r"(?:\[Tooltip\(\"([^\"]*)\"\)\]\s*)?"
    r"(?:\[SerializeField\]\s*)?"
    r"(?:public|private|protected)\s+(?!class\b|struct\b|enum\b|interface\b|static\b|const\b|void\b)"
    r"([A-Za-z0-9_<>,.\[\]?]+)\s+([A-Za-z_][A-Za-z0-9_]*)\s*(?:=\s*([^;\r\n]+))?;",
)
_METHOD_RE = re.compile(
    r"^\s*(?:public|private|protected|internal)?\s*(?:static|virtual|override|async)?\s*"
    r"([A-Za-z0-9_<>,.\[\]?]+)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)\r\n]*)\)",
    re.MULTILINE,
)
_METHOD_SKIP = {"if", "for", "foreach", "while", "switch", "catch", "using", "lock", "return", "new"}


def summarize_csharp_file(path: Path) -> list[str]:
    """Extract key C# types, serialized fields, and methods so Unity devs can scan changes fast."""
    if path.suffix.lower() != ".cs" or not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:32_000]
    except OSError:
        return []

    lines: list[str] = []
    ns = _NS_RE.search(text)
    if ns:
        lines.append(f"命名空间：`{ns.group(1)}`")

    types = []
    for kind, name, base in _TYPE_RE.findall(text)[:6]:
        base_clean = f" : {base.strip()}" if base and base.strip() else ""
        types.append(f"`{kind} {name}{base_clean}`")
    if types:
        lines.append("类型定义：" + "、".join(types))

    fields = []
    for tooltip, ftype, fname, default in _FIELD_RE.findall(text)[:10]:
        default_part = f" = {default.strip()}" if default and default.strip() else ""
        tip_part = f"（{tooltip.strip()}）" if tooltip and tooltip.strip() else ""
        fields.append(f"`{ftype} {fname}{default_part}`{tip_part}")
    if fields:
        lines.append("关键字段：" + "；".join(fields))

    methods = []
    for rtype, mname, params in _METHOD_RE.findall(text):
        if mname in _METHOD_SKIP or rtype in _METHOD_SKIP:
            continue
        sig = f"`{mname}({params.strip()})`"
        if sig not in methods:
            methods.append(sig)
        if len(methods) >= 10:
            break
    if methods:
        lines.append("主要方法：" + "、".join(methods))

    return lines


def _relative_label(workspace: Path, raw_path: str) -> str:
    try:
        return Path(raw_path).resolve().relative_to(workspace.resolve()).as_posix()
    except (OSError, ValueError):
        return raw_path


def _extract_run_actions(
    workspace: Path,
    run_events: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str], dict[str, Any] | None]:
    file_changes: dict[str, dict[str, Any]] = {}
    unity_edits: list[str] = []
    console_status: dict[str, Any] | None = None

    for ev in run_events:
        if ev.get("type") != "tool_result":
            continue
        change = ev.get("file_change")
        if isinstance(change, dict) and change.get("path"):
            raw = str(change["path"])
            creating = change.get("before", {}).get("fingerprint") is None
            existing = file_changes.get(raw)
            if existing is None:
                file_changes[raw] = {
                    "path": raw,
                    "rel": _relative_label(workspace, raw),
                    "creating": creating,
                }
            else:
                existing["creating"] = existing["creating"] and creating

        if ev.get("is_error"):
            continue
        name = ev.get("name")
        content = str(ev.get("content") or "")
        if name == "unity_apply_edit":
            try:
                payload = json.loads(content)
            except json.JSONDecodeError:
                payload = {}
            if payload.get("applied") and payload.get("preview"):
                unity_edits.append(str(payload["preview"]).strip())
        elif name == "unity_console":
            try:
                payload = json.loads(content)
            except json.JSONDecodeError:
                payload = {}
            if isinstance(payload, dict) and "compilation_errors" in payload:
                console_status = payload

    return list(file_changes.values()), unity_edits, console_status


def record_unity_worklog(
    workspace: Path,
    *,
    user_task: str,
    assistant_reply: str,
    model: str,
    agent_name: str,
    session_title: str,
    run_events: list[dict[str, Any]],
) -> Path | None:
    """Append a structured developer-friendly entry to GameDevHarness_WorkLog.md if Unity work occurred."""
    file_changes, unity_edits, console_status = _extract_run_actions(workspace, run_events)
    if not file_changes and not unity_edits:
        return None

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    task_clean = " ".join((user_task or session_title or "Unity 开发任务").split())
    heading = task_clean[:70] + ("…" if len(task_clean) > 70 else "")

    entry_lines = [
        f"## [{now}] {heading}",
        "",
        f"- **执行 Agent**：{agent_name or '默认 Agent'}（模型：`{model}`）",
        f"- **任务需求**：{task_clean}",
    ]

    if console_status is not None:
        errors = console_status.get("compilation_errors", 0)
        warnings = console_status.get("compilation_warnings", 0)
        state = console_status.get("last_compilation", "unknown")
        state_zh = {"succeeded": "编译通过", "failed": "编译失败", "unknown": "未触发重编译"}.get(str(state), str(state))
        entry_lines.append(f"- **Unity 编译状态**：{state_zh}（错误 {errors} / 警告 {warnings}）")

    entry_lines.append("")

    if file_changes:
        entry_lines.append("### 1. 代码与文件改动")
        entry_lines.append("")
        for item in file_changes:
            action = "新建" if item["creating"] else "修改"
            entry_lines.append(f"- **{action}** `{item['rel']}`")
            cs_notes = summarize_csharp_file(Path(item["path"]))
            for note in cs_notes:
                entry_lines.append(f"  - {note}")
        entry_lines.append("")

    if unity_edits:
        entry_lines.append("### 2. Unity 编辑器场景 / 组件操作")
        entry_lines.append("")
        for edit in unity_edits:
            compact = " | ".join(line.strip() for line in edit.splitlines() if line.strip())
            entry_lines.append(f"- {compact}")
        entry_lines.append("")

    reply_clean = (assistant_reply or "").strip()
    if reply_clean:
        entry_lines.append("### 3. 实现说明与交接摘要")
        entry_lines.append("")
        entry_lines.append(reply_clean[:2000])
        entry_lines.append("")

    entry_lines.append("---")
    entry_lines.append("")
    block = "\n".join(entry_lines)

    log_path = workspace / WORKLOG_FILENAME
    source_path = log_path if log_path.is_file() else (workspace / LEGACY_WORKLOG_FILENAME)
    existing_body = ""
    if source_path.is_file():
        raw = source_path.read_text(encoding="utf-8", errors="replace")
        marker = "\n## ["
        idx = raw.find(marker)
        if idx != -1:
            existing_body = raw[idx + 1 :]
        elif not (raw.startswith("# GameDevHarness Unity") or raw.startswith("# HarnessWK Unity")):
            existing_body = raw

    full_text = _WORKLOG_HEADER + "\n" + block + existing_body
    log_path.write_text(full_text, encoding="utf-8")
    return log_path


def read_unity_worklog_preview(workspace: Path, *, max_entries: int = 5) -> dict[str, Any]:
    """Read the newest entries from GameDevHarness_WorkLog.md (or legacy HarnessWK_WorkLog.md) for in-app preview."""
    log_path = workspace / WORKLOG_FILENAME
    if not log_path.is_file():
        legacy_path = workspace / LEGACY_WORKLOG_FILENAME
        if legacy_path.is_file():
            log_path = legacy_path
        else:
            return {"exists": False, "path": str(log_path), "total_entries": 0, "entries": []}
    try:
        raw = log_path.read_text(encoding="utf-8", errors="replace")[:128_000]
    except OSError:
        return {"exists": False, "path": str(log_path), "total_entries": 0, "entries": []}
    chunks = re.split(r"(?m)^## ", raw)
    sections = [chunk.strip() for chunk in chunks[1:] if chunk.strip()]
    entries: list[dict[str, str]] = []
    for section in sections[:max_entries]:
        lines = section.splitlines()
        heading = lines[0].strip() if lines else ""
        body_lines = [line for line in lines[1:] if line.strip() != "---"]
        body = "\n".join(body_lines).strip()
        if len(body) > 480:
            body = body[:480].rstrip() + "…"
        entries.append({"heading": heading, "body": body})
    return {
        "exists": True,
        "path": str(log_path),
        "total_entries": len(sections),
        "entries": entries,
    }
