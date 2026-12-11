from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from harness.desktop.agents import Agent

AGENT_MEMORY_ENTRIES_FILE = "memory/entries.json"
MAX_MEMORY_NOTE_LENGTH = 500

MemorySource = Literal["manual", "agent", "imported"]


class MemoryEntry(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    text: str
    source: MemorySource = "manual"
    session_id: str = ""
    session_title: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


def _normalize_note(text: str) -> str:
    clean = " ".join(text.strip().splitlines()).strip()
    if not clean:
        raise ValueError("记忆内容不能为空。")
    if len(clean) > MAX_MEMORY_NOTE_LENGTH:
        raise ValueError(f"单条记忆最多 {MAX_MEMORY_NOTE_LENGTH} 个字符。")
    if any(ord(ch) < 32 for ch in clean):
        raise ValueError("记忆内容不能包含控制字符。")
    return clean


def _parse_notes_markdown(raw: str) -> list[str]:
    notes: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("- "):
            stripped = stripped[2:].strip()
        elif stripped.startswith("* "):
            stripped = stripped[2:].strip()
        if stripped:
            notes.append(stripped)
    return notes


def _render_notes_markdown(entries: list[MemoryEntry]) -> str:
    if not entries:
        return ""
    return "".join(f"- {entry.text}\n" for entry in entries)


def _read_stored_entries(agent: Agent) -> list[MemoryEntry]:
    raw = agent.read_text(AGENT_MEMORY_ENTRIES_FILE, limit=256_000)
    if not raw.strip():
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    result: list[MemoryEntry] = []
    for item in data:
        try:
            result.append(MemoryEntry.model_validate(item))
        except ValueError:
            continue
    return result


def load_memory_entries(agent: Agent) -> list[MemoryEntry]:
    """Load structured memory entries, reconciled with memory/notes.md."""
    from harness.desktop.agents import AGENT_MEMORY_FILE, AGENT_MEMORY_LIMIT

    raw_notes = agent.read_text(AGENT_MEMORY_FILE, limit=AGENT_MEMORY_LIMIT + 1)
    md_lines = _parse_notes_markdown(raw_notes)
    stored = _read_stored_entries(agent)

    by_text: dict[str, list[MemoryEntry]] = {}
    for entry in stored:
        by_text.setdefault(entry.text, []).append(entry)

    reconciled: list[MemoryEntry] = []
    seen_texts: set[str] = set()
    for text in md_lines:
        if text in seen_texts:
            continue
        seen_texts.add(text)
        matches = by_text.get(text)
        if matches:
            reconciled.append(matches.pop(0))
        else:
            reconciled.append(MemoryEntry(text=text, source="imported"))
    return reconciled


def save_memory_entries(agent: Agent, entries: list[MemoryEntry]) -> list[MemoryEntry]:
    """Persist structured memory entries and sync memory/notes.md."""
    from harness.desktop.agents import AGENT_MEMORY_FILE, AGENT_MEMORY_LIMIT

    markdown = _render_notes_markdown(entries)
    if len(markdown) > AGENT_MEMORY_LIMIT:
        raise ValueError("记忆空间已满，请整理长期记忆后重试。")
    agent.write_text(AGENT_MEMORY_FILE, markdown)
    agent.write_text(
        AGENT_MEMORY_ENTRIES_FILE,
        json.dumps([e.model_dump(mode="json") for e in entries], ensure_ascii=False, indent=2),
    )
    return entries


def add_memory_entry(
    agent: Agent,
    text: str,
    *,
    source: MemorySource = "manual",
    session_id: str = "",
    session_title: str = "",
) -> tuple[MemoryEntry, bool]:
    """Add a new memory entry. Returns (entry, created)."""
    from harness.desktop.agents import AGENT_MEMORY_FILE, AGENT_MEMORY_LIMIT

    clean = _normalize_note(text)
    entries = load_memory_entries(agent)
    for existing in entries:
        if existing.text == clean:
            return existing, False
    entry = MemoryEntry(
        text=clean,
        source=source,
        session_id=session_id,
        session_title=session_title,
    )
    current = agent.read_text(AGENT_MEMORY_FILE, limit=AGENT_MEMORY_LIMIT + 1)
    separator = "" if not current or current.endswith("\n") else "\n"
    updated = current + separator + f"- {clean}\n"
    if len(updated) > AGENT_MEMORY_LIMIT:
        raise ValueError("记忆空间已满，请整理长期记忆后重试。")
    entries.append(entry)
    agent.write_text(AGENT_MEMORY_FILE, updated)
    agent.write_text(
        AGENT_MEMORY_ENTRIES_FILE,
        json.dumps([e.model_dump(mode="json") for e in entries], ensure_ascii=False, indent=2),
    )
    return entry, True


def update_memory_entry(agent: Agent, entry_id: str, text: str) -> list[MemoryEntry]:
    clean = _normalize_note(text)
    entries = load_memory_entries(agent)
    target = next((e for e in entries if e.id == entry_id), None)
    if target is None:
        raise ValueError("找不到这条记忆。")
    if any(e.id != entry_id and e.text == clean for e in entries):
        raise ValueError("已存在相同内容的记忆。")
    target.text = clean
    target.updated_at = datetime.now(timezone.utc).isoformat()
    return save_memory_entries(agent, entries)


def delete_memory_entry(agent: Agent, entry_id: str) -> list[MemoryEntry]:
    entries = load_memory_entries(agent)
    updated = [e for e in entries if e.id != entry_id]
    if len(updated) == len(entries):
        raise ValueError("找不到这条记忆。")
    return save_memory_entries(agent, updated)


def sync_memory_from_raw(agent: Agent, raw_markdown: str) -> list[MemoryEntry]:
    """Write raw notes.md and reconcile entries.json preserving existing metadata."""
    from harness.desktop.agents import AGENT_MEMORY_FILE, AGENT_MEMORY_LIMIT

    if len(raw_markdown) > AGENT_MEMORY_LIMIT:
        raise ValueError("提示词和长期记忆各最多 65536 个字符。")
    agent.write_text(AGENT_MEMORY_FILE, raw_markdown)
    entries = load_memory_entries(agent)
    agent.write_text(
        AGENT_MEMORY_ENTRIES_FILE,
        json.dumps([e.model_dump(mode="json") for e in entries], ensure_ascii=False, indent=2),
    )
    return entries


_WORD_RE = re.compile(r"[a-z0-9_+#.-]+", re.IGNORECASE)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")


def _tokenize(text: str) -> set[str]:
    lower = text.lower()
    tokens: set[str] = set(_WORD_RE.findall(lower))
    for chunk in _CJK_RE.findall(lower):
        for ch in chunk:
            tokens.add(ch)
        for i in range(len(chunk) - 1):
            tokens.add(chunk[i : i + 2])
    return tokens


def search_memory_entries(entries: list[MemoryEntry], query: str) -> list[dict[str, Any]]:
    """Rank memory entries by relevance to query (supports Chinese & English)."""
    q = query.strip()
    if not q:
        return [
            {**entry.model_dump(mode="json"), "score": 1.0}
            for entry in reversed(entries)
        ]

    q_lower = q.lower()
    q_tokens = _tokenize(q)
    scored: list[tuple[float, int, MemoryEntry]] = []

    for idx, entry in enumerate(entries):
        text_lower = entry.text.lower()
        meta_lower = f"{entry.session_title} {entry.source}".lower()
        score = 0.0

        if q_lower in text_lower:
            score += 3.0
        elif q_lower in meta_lower:
            score += 1.0

        if q_tokens:
            entry_tokens = _tokenize(entry.text) | _tokenize(meta_lower)
            overlap = q_tokens & entry_tokens
            if overlap:
                bigram_hits = sum(1 for tok in overlap if len(tok) >= 2)
                score += (len(overlap) / len(q_tokens)) * 2.0 + bigram_hits * 0.35

        if score > 0:
            scored.append((score, idx, entry))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    max_score = scored[0][0] if scored else 1.0
    return [
        {
            **entry.model_dump(mode="json"),
            "score": round(min(1.0, score / max(max_score, 1.0)), 2),
        }
        for score, _, entry in scored
    ]
