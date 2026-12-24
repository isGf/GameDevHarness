from __future__ import annotations

import json
import os
import re
import sqlite3
import tomllib
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

from harness.core.provider import OPENAI_COMPATIBLE_PROVIDERS, SUPPORTED_PROVIDERS, ReasoningEffort
from harness.core.types import Message, Usage


DEFAULT_CONTEXT_BUDGET = 256_000
MIN_CONTEXT_BUDGET = 4_096
MAX_CONTEXT_BUDGET = 2_000_000

_GENERIC_PROJECT_NAMES = frozenset({
    "my project", "new unity project", "unity", "project",
    "sampleproject", "sample", "default", "untitled", "game", "client", "app",
})
_GENERIC_LEAF_NAMES = frozenset({
    "unity", "unityproject", "unity_project", "client", "project", "src",
    "app", "game", "assets", "repo", "code", "workspace", "main", "dev", "build",
})
_GENERIC_PARENT_NAMES = frozenset({
    "users", "user", "desktop", "documents", "downloads", "unityprojects",
    "projects", "repos", "repositories", "work", "workspace", "workspaces",
    "code", "dev", "src", "home",
})
_UNITY_PRODUCT_NAME_RE = re.compile(r"^\s*productName:\s*(.+?)\s*$", re.MULTILINE)


def normalize_workspace_key(workspace: str | Path | None) -> str:
    raw = str(workspace or "").strip()
    if not raw:
        return ""
    return os.path.normcase(os.path.normpath(raw))


def _clean_candidate_name(raw: str | None) -> str:
    if not raw:
        return ""
    name = raw.strip()
    if len(name) >= 2 and name[0] == name[-1] and name[0] in ("'", '"'):
        name = name[1:-1].strip()
    if not name or name.lower() in _GENERIC_PROJECT_NAMES:
        return ""
    return name


def infer_workspace_name(workspace: str | Path | None) -> str:
    raw = str(workspace or "").strip()
    if not raw:
        return ""
    path = Path(raw)
    try:
        if path.is_dir():
            unity_settings = path / "ProjectSettings" / "ProjectSettings.asset"
            if unity_settings.is_file():
                try:
                    head = unity_settings.read_text(encoding="utf-8", errors="ignore")[:65536]
                    match = _UNITY_PRODUCT_NAME_RE.search(head)
                    if match:
                        candidate = _clean_candidate_name(match.group(1))
                        if candidate:
                            return candidate
                except OSError:
                    pass
            pkg_json = path / "package.json"
            if pkg_json.is_file():
                try:
                    data = json.loads(pkg_json.read_text(encoding="utf-8", errors="ignore")[:32768])
                    if isinstance(data, dict) and isinstance(data.get("name"), str):
                        candidate = _clean_candidate_name(data["name"])
                        if candidate:
                            return candidate
                except (OSError, ValueError):
                    pass
            pyproject = path / "pyproject.toml"
            if pyproject.is_file():
                try:
                    data = tomllib.loads(pyproject.read_text(encoding="utf-8", errors="ignore")[:32768])
                    proj = data.get("project") if isinstance(data, dict) else None
                    raw_name = proj.get("name") if isinstance(proj, dict) else None
                    if not raw_name and isinstance(data, dict):
                        poetry = data.get("tool", {}).get("poetry") if isinstance(data.get("tool"), dict) else None
                        raw_name = poetry.get("name") if isinstance(poetry, dict) else None
                    if isinstance(raw_name, str):
                        candidate = _clean_candidate_name(raw_name)
                        if candidate:
                            return candidate
                except (OSError, ValueError):
                    pass
    except OSError:
        pass
    leaf = path.name or raw
    if leaf.lower() in _GENERIC_LEAF_NAMES:
        parent = path.parent.name
        if parent and parent.lower() not in _GENERIC_PARENT_NAMES:
            return parent
    return leaf


class ModelConnection(BaseModel):
    provider: str
    base_url: str = ""
    api_key_env: str = ""
    encrypted_key: str = Field(default="", repr=False)

    @field_validator("provider", "base_url", "api_key_env", mode="before")
    @classmethod
    def trim(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    @field_validator("provider")
    @classmethod
    def supported_provider(cls, value: str) -> str:
        value = value.lower()
        if value not in SUPPORTED_PROVIDERS:
            raise ValueError("请选择支持的模型服务商。")
        return value

    @field_validator("base_url")
    @classmethod
    def valid_base_url(cls, value: str) -> str:
        if not value:
            return value
        url = urlsplit(value)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or any(char.isspace() for char in value)
            or "@" in url.netloc
            or "?" in value
            or "#" in value
        ):
            raise ValueError("请输入 HTTP 或 HTTPS 接口地址。密钥请填在单独的字段中。")
        _ = url.port
        return value

    @field_validator("api_key_env")
    @classmethod
    def valid_key_env(cls, value: str) -> str:
        if value and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
            raise ValueError("请输入环境变量名，例如 LOCAL_MODEL_API_KEY。")
        return value


class ModelSettings(ModelConnection):
    model: str


class ModelProfile(ModelSettings):
    id: str = Field(default_factory=lambda: uuid4().hex)
    name: str
    models: list[str] = Field(default_factory=list)
    vision_models: list[str] = Field(default_factory=list)
    model_reasoning: dict[str, ReasoningEffort] = Field(default_factory=dict)
    model_context_budgets: dict[str, int] = Field(default_factory=dict)

    @field_validator("name", "model")
    @classmethod
    def required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("名称和模型不能为空。")
        return value

    @model_validator(mode="after")
    def validate_models(self) -> ModelProfile:
        if "models" not in self.model_fields_set:
            self.models = [self.model]
        else:
            self.models = list(dict.fromkeys(model.strip() for model in self.models if model.strip()))
        if self.model not in self.models:
            raise ValueError("请选择这套 API 配置中的模型。")
        verified = set(self.vision_models)
        self.vision_models = [model for model in self.models if model in verified]
        self.model_reasoning = {model: effort for model, effort in self.model_reasoning.items() if model in self.models}
        cleaned_budgets: dict[str, int] = {}
        for model, budget in self.model_context_budgets.items():
            if model not in self.models:
                continue
            if type(budget) is not int or not (MIN_CONTEXT_BUDGET <= budget <= MAX_CONTEXT_BUDGET):
                raise ValueError(f"上下文预算需在 {MIN_CONTEXT_BUDGET:,} ～ {MAX_CONTEXT_BUDGET:,} Token 之间。")
            cleaned_budgets[model] = budget
        self.model_context_budgets = cleaned_budgets
        return self

    def connection_fields(self) -> dict[str, str]:
        return self.model_dump(include=set(ModelConnection.model_fields))

    def settings(self, model: str | None = None) -> dict[str, Any]:
        selected = self.model if model is None else model
        if selected not in self.models:
            raise ValueError("请选择这套 API 配置中的模型。")
        return {
            **self.connection_fields(),
            "model": selected,
            "reasoning_effort": self.model_reasoning.get(selected),
            "context_budget": self.model_context_budgets.get(selected),
        }


class RunCheckpoint(BaseModel):
    skills: list[str] = Field(default_factory=list)
    required_input_budget: int | None = None
    task_tokens: int = 0
    task_limit_reached: bool = False
    pause_reason: str = ""
    inside_tool: str | None = None
    usage: Usage = Field(default_factory=Usage)
    turns: int = 0


class Session(ModelSettings):
    id: str = Field(default_factory=lambda: uuid4().hex)
    workspace: Path | None = None
    profile_id: str | None = None
    title: str = ""
    revision: int = 0
    messages: list[Message] = Field(default_factory=list)
    transcript: list[dict[str, Any]] = Field(default_factory=list)
    checkpoint: RunCheckpoint | None = None
    reasoning_effort: ReasoningEffort | None = None
    context_budget: int | None = None


class AppearancePreferences(BaseModel):
    theme: Literal["graphite", "linen", "slate"] = "graphite"
    font: Literal["yahei", "system", "serif"] = "yahei"
    font_size: int = Field(default=15, strict=True, ge=13, le=19)


class SessionConflict(Exception):
    pass


class SessionStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, updated_at TEXT NOT NULL,
                    revision INTEGER NOT NULL, snapshot TEXT NOT NULL,
                    paused INTEGER NOT NULL DEFAULT 0
                )"""
            )
            session_columns = {row[1] for row in db.execute("PRAGMA table_info(sessions)")}
            if "paused" not in session_columns:
                db.execute("ALTER TABLE sessions ADD COLUMN paused INTEGER NOT NULL DEFAULT 0")
                db.execute("UPDATE sessions SET paused = 1 WHERE json_type(snapshot, '$.checkpoint') = 'object'")
            db.execute(
                """CREATE TABLE IF NOT EXISTS model_defaults (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    provider TEXT NOT NULL, model TEXT NOT NULL, profile_id TEXT
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS model_profiles (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, snapshot TEXT NOT NULL
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS appearance_preferences (
                    id INTEGER PRIMARY KEY CHECK (id = 1), snapshot TEXT NOT NULL
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS runtime_preferences (
                    id INTEGER PRIMARY KEY CHECK (id = 1), full_auto INTEGER NOT NULL DEFAULT 0
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS workspace_aliases (
                    workspace_key TEXT PRIMARY KEY, alias TEXT NOT NULL
                )"""
            )
            columns = {row[1] for row in db.execute("PRAGMA table_info(model_defaults)")}
            if "profile_id" not in columns:
                db.execute("ALTER TABLE model_defaults ADD COLUMN profile_id TEXT")

    def full_auto(self) -> bool:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT full_auto FROM runtime_preferences WHERE id = 1").fetchone()
        return bool(row[0]) if row else False

    def save_full_auto(self, enabled: bool) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                """INSERT INTO runtime_preferences (id, full_auto) VALUES (1, ?)
                ON CONFLICT(id) DO UPDATE SET full_auto = excluded.full_auto""",
                (1 if enabled else 0,),
            )

    def workspace_aliases(self) -> dict[str, str]:
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute("SELECT workspace_key, alias FROM workspace_aliases").fetchall()
        return {str(key): str(alias) for key, alias in rows if key and alias}

    def set_workspace_alias(self, workspace: str | Path, alias: str) -> str:
        key = normalize_workspace_key(workspace)
        if not key:
            raise ValueError("请先指定有效的工作目录。")
        cleaned = alias.strip()
        if len(cleaned) > 80:
            raise ValueError("项目名称不能超过 80 个字符。")
        with closing(sqlite3.connect(self.path)) as db, db:
            if not cleaned:
                db.execute("DELETE FROM workspace_aliases WHERE workspace_key = ?", (key,))
            else:
                db.execute(
                    """INSERT INTO workspace_aliases (workspace_key, alias) VALUES (?, ?)
                    ON CONFLICT(workspace_key) DO UPDATE SET alias = excluded.alias""",
                    (key, cleaned),
                )
        return cleaned

    def appearance(self) -> AppearancePreferences:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT snapshot FROM appearance_preferences WHERE id = 1").fetchone()
        return AppearancePreferences.model_validate_json(row[0]) if row else AppearancePreferences()

    def save_appearance(self, preferences: AppearancePreferences) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                """INSERT INTO appearance_preferences (id, snapshot) VALUES (1, ?)
                ON CONFLICT(id) DO UPDATE SET snapshot = excluded.snapshot""",
                (preferences.model_dump_json(),),
            )

    def model_defaults(self) -> tuple[str, str, str | None] | None:
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                "SELECT provider, model, profile_id FROM model_defaults WHERE id = 1"
            ).fetchone()

    def profiles(self) -> list[ModelProfile]:
        with closing(sqlite3.connect(self.path)) as db:
            return [
                ModelProfile.model_validate_json(row[0])
                for row in db.execute("SELECT snapshot FROM model_profiles ORDER BY name, id")
            ]

    def profile(self, profile_id: str) -> ModelProfile | None:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT snapshot FROM model_profiles WHERE id = ?", (profile_id,)).fetchone()
        return ModelProfile.model_validate_json(row[0]) if row else None

    def list(self) -> list[dict[str, str]]:
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    """SELECT id, title, updated_at,
                    COALESCE(json_extract(snapshot, '$.workspace'), '') AS workspace,
                    CASE WHEN paused THEN 'paused' ELSE '' END AS run_status
                    FROM sessions ORDER BY updated_at DESC, id"""
                )
            ]

    def load(self, session_id: str) -> Session | None:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT snapshot FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
        return Session.model_validate_json(row[0]) if row else None

    def is_current(self, session: Session) -> bool:
        if not session.revision:
            return True
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT revision FROM sessions WHERE id = ?", (session.id,)
            ).fetchone()
        return row == (session.revision,)

    def save(self, session: Session) -> Session:
        with closing(sqlite3.connect(self.path)) as db, db:
            return self._save_session(db, session)

    def rename(self, session_id: str, title: str) -> Session:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT snapshot FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if row is None:
                raise SessionConflict("找不到这条会话。")
            session = Session.model_validate_json(row[0])
            return self._save_session(db, session.model_copy(update={"title": title}))

    def delete(self, session_id: str) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            if not db.execute("DELETE FROM sessions WHERE id = ?", (session_id,)).rowcount:
                raise SessionConflict("找不到这条会话。")

    def delete_profile(self, profile_id: str) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("DELETE FROM model_profiles WHERE id = ?", (profile_id,)).rowcount:
                raise SessionConflict("找不到这套模型配置。")
            db.execute("DELETE FROM model_defaults WHERE profile_id = ?", (profile_id,))

    def search(self, query: str, *, aliases: dict[str, str] | None = None) -> list[dict[str, str]]:
        q = query.strip().lower()
        if not q:
            return self.list()
        alias_map = aliases or {}
        matches: list[dict[str, str]] = []
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                """SELECT id, title, updated_at, snapshot,
                COALESCE(json_extract(snapshot, '$.workspace'), '') AS workspace,
                CASE WHEN paused THEN 'paused' ELSE '' END AS run_status
                FROM sessions ORDER BY updated_at DESC, id"""
            ).fetchall()
        for row in rows:
            title = str(row["title"] or "")
            workspace = str(row["workspace"] or "")
            ws_key = normalize_workspace_key(workspace)
            ws_alias = alias_map.get(ws_key, "")
            if q in title.lower() or (workspace and q in workspace.lower()) or (ws_alias and q in ws_alias.lower()):
                matches.append({
                    "id": row["id"],
                    "title": title,
                    "updated_at": row["updated_at"],
                    "workspace": workspace,
                    "run_status": row["run_status"],
                })
                continue
            try:
                session = Session.model_validate_json(row["snapshot"])
            except ValueError:
                continue
            hit = any(q in (msg.content or "").lower() for msg in session.messages) or any(
                q in str(ev.get("text", "")).lower() for ev in session.transcript if ev.get("type") in {"user_message", "text_delta"}
            )
            if hit:
                matches.append({
                    "id": row["id"],
                    "title": title,
                    "updated_at": row["updated_at"],
                    "workspace": workspace,
                    "run_status": row["run_status"],
                })
        return matches

    def export_markdown(self, session_id: str) -> tuple[str, str]:
        session = self.load(session_id)
        if session is None:
            raise SessionConflict("找不到这条会话。")
        title = session.title.strip() or "未命名会话"
        safe_title = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", title)[:60].strip(" .") or "session"
        filename = f"{safe_title}-{session.id[:8]}.md"

        lines = [
            f"# {title}",
            "",
            f"- 模型：`{session.provider}` / `{session.model}`",
        ]
        if session.workspace:
            lines.append(f"- 工作目录：`{session.workspace}`")
        lines.append("")

        for msg in session.messages:
            if msg.role == "user":
                lines.append("## 用户")
                lines.append("")
                if msg.content:
                    lines.append(msg.content)
                if msg.attachments:
                    lines.append("")
                    lines.append("附件：" + "、".join(att.name for att in msg.attachments))
                lines.append("")
            elif msg.role == "assistant":
                lines.append("## 助手")
                lines.append("")
                if msg.content:
                    lines.append(msg.content)
                for tc in msg.tool_calls:
                    lines.append(f"- 调用工具：`{tc.name}`")
                lines.append("")
            elif msg.role == "tool" and msg.tool_result is not None:
                status = "失败" if msg.tool_result.is_error else "成功"
                preview = msg.tool_result.content[:1200]
                lines.append(f"### 工具结果：`{msg.tool_result.name}`（{status}）")
                lines.append("")
                lines.append("```text")
                lines.append(preview)
                lines.append("```")
                lines.append("")

        return filename, "\n".join(lines).strip() + "\n"

    def configure(
        self, session: Session, *, profile: ModelProfile | None = None,
        make_default: bool = False, update_default: bool = True,
    ) -> Session:
        with closing(sqlite3.connect(self.path)) as db, db:
            if profile:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT snapshot FROM model_profiles WHERE id = ?", (profile.id,)).fetchone()
                if row:
                    previous = ModelProfile.model_validate_json(row[0])
                    if previous.connection_fields() == profile.connection_fields():
                        verified = set(previous.vision_models) | set(profile.vision_models)
                        profile.vision_models = [model for model in profile.models if model in verified]
                try:
                    db.execute(
                        """INSERT INTO model_profiles (id, name, snapshot) VALUES (?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET name = excluded.name, snapshot = excluded.snapshot""",
                        (profile.id, profile.name, profile.model_dump_json()),
                    )
                except sqlite3.IntegrityError as exc:
                    raise SessionConflict("已存在同名模型配置。") from exc
            if update_default and make_default:
                db.execute(
                    """INSERT INTO model_defaults (id, provider, model, profile_id) VALUES (1, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET provider = excluded.provider, model = excluded.model,
                        profile_id = excluded.profile_id""",
                    (session.provider, session.model, session.profile_id),
                )
            elif update_default and profile:
                db.execute("DELETE FROM model_defaults WHERE profile_id = ?", (profile.id,))
            return self._save_session(db, session) if session.revision else session

    def record_vision_check(
        self, profile_id: str, connection: ModelConnection, model: str, passed: bool
    ) -> bool:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT snapshot FROM model_profiles WHERE id = ?", (profile_id,)).fetchone()
            if row is None:
                return False
            profile = ModelProfile.model_validate_json(row[0])
            if connection.model_dump() != profile.connection_fields() or model not in profile.models:
                return False
            verified = set(profile.vision_models)
            if passed:
                verified.add(model)
            else:
                verified.discard(model)
            profile.vision_models = [item for item in profile.models if item in verified]
            db.execute("UPDATE model_profiles SET snapshot = ? WHERE id = ?", (profile.model_dump_json(), profile_id))
            return True

    @staticmethod
    def _save_session(db: sqlite3.Connection, session: Session) -> Session:
        updated = session.model_copy(update={"revision": session.revision + 1})
        now = datetime.now(timezone.utc).isoformat()
        fields = (updated.title, now, updated.revision, updated.model_dump_json(),
                  int(updated.checkpoint is not None), updated.id)
        if session.revision:
            cursor = db.execute(
                """UPDATE sessions SET title = ?, updated_at = ?, revision = ?, snapshot = ?, paused = ?
                WHERE id = ? AND revision = ?""", (*fields, session.revision),
            )
        else:
            cursor = db.execute(
                """INSERT OR IGNORE INTO sessions (title, updated_at, revision, snapshot, paused, id)
                VALUES (?, ?, ?, ?, ?, ?)""",
                fields,
            )
        if cursor.rowcount != 1:
            raise SessionConflict("会话已在另一个窗口更新，请从历史记录重新打开。")
        return updated

