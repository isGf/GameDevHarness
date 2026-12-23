from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from shutil import copyfile, copytree, rmtree
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISREG
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
import yaml

from harness.desktop.sessions import SessionStore
from harness.tools.registry import ToolRegistry


AGENT_MEMORY_SKILL = "agent-memory"
AGENT_MEMORY_FILE = "memory/notes.md"
AGENT_MEMORY_LIMIT = 65536
MAX_ATTACHED_SKILLS = 5
SKILL_TEXT_LIMIT = 65536
SKILL_ALREADY_LOADED_PREFIX = "[Skill 已在当前对话上下文中加载]"


def normalize_skill_file(filename: str) -> str:
    cleaned = filename.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned or "SKILL.md"


def list_skills(root: Path) -> dict[str, Path]:
    root = root.resolve()
    found = {}
    if not root.is_dir():
        return found
    for entry in sorted(root.iterdir()):
        skill = entry.resolve()
        manifest = (skill / "SKILL.md").resolve()
        if skill.parent == root and manifest.parent == skill and manifest.is_file():
            found[entry.name] = skill
    return found


def skill_descriptions(skills: dict[str, Path]) -> dict[str, str]:
    descriptions = {}
    for name, folder in skills.items():
        try:
            manifest = (folder / "SKILL.md").resolve()
            if manifest.parent != folder:
                continue
            with manifest.open(encoding="utf-8-sig") as stream:
                match = re.match(r"\A---[ \t]*\n(.*?)\n(?:---|\.\.\.)[ \t]*(?:\n|\Z)", stream.read(SKILL_TEXT_LIMIT), re.S)
            if match:
                metadata = yaml.safe_load(match.group(1))
                if isinstance(metadata, dict) and isinstance(metadata.get("description"), str):
                    descriptions[name] = metadata["description"].strip()
        except (OSError, UnicodeError, yaml.YAMLError, RecursionError):
            continue
    return descriptions

def _check_skill_entry(path: Path) -> int:
    info = path.lstat()
    if getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT or not (
        S_ISDIR(info.st_mode) or S_ISREG(info.st_mode)
    ):
        raise ValueError("技能文件夹不能包含符号链接、目录联接或特殊文件。")
    return info.st_mode


def _validate_skill_source(source: Path, root: Path) -> tuple[Path, Path]:
    if not source.is_absolute():
        raise ValueError("请输入技能文件夹的完整路径。")
    if not source.exists() or not S_ISDIR(_check_skill_entry(source)):
        raise ValueError("找不到这个技能文件夹。")
    source = source.resolve()
    root = root.resolve()
    if root.is_relative_to(source):
        raise ValueError("请选择具体的技能文件夹。")
    manifest = source / "SKILL.md"
    if not manifest.exists() or not S_ISREG(_check_skill_entry(manifest)):
        raise ValueError("请选择根目录包含 SKILL.md 的技能文件夹。")
    return source, root


def copy_skill(source: Path, root: Path, duplicate_message: str) -> None:
    source, root = _validate_skill_source(source, root)
    destination = root / source.name
    if destination.exists() or destination.is_symlink():
        raise ValueError(duplicate_message)

    def check_children(folder: str, names: list[str]) -> list[str]:
        for name in names:
            _check_skill_entry(Path(folder) / name)
        return []

    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".import-", dir=root) as temporary:
        copied = Path(temporary) / source.name
        copytree(source, copied, ignore=check_children, copy_function=copyfile)
        try:
            copied.rename(destination)
        except OSError:
            if destination.exists() or destination.is_symlink():
                raise ValueError(duplicate_message) from None
            raise


def replace_skill(source: Path, root: Path, name: str | None = None) -> None:
    source, root = _validate_skill_source(source, root)
    target_name = name or source.name
    if not target_name or Path(target_name).name != target_name:
        raise ValueError("技能名称无效。")
    root.mkdir(parents=True, exist_ok=True)
    destination = root / target_name
    if destination.exists() or destination.is_symlink():
        if destination.parent != root or destination.resolve() != destination:
            raise ValueError("技能目录已被重定向，无法更新。")

    def check_children(folder: str, names: list[str]) -> list[str]:
        for item in names:
            _check_skill_entry(Path(folder) / item)
        return []

    with TemporaryDirectory(prefix=".update-", dir=root) as temporary:
        temp_root = Path(temporary)
        copied = temp_root / target_name
        copytree(source, copied, ignore=check_children, copy_function=copyfile)
        backup = temp_root / ".backup"
        had_previous = destination.exists()
        if had_previous:
            destination.rename(backup)
        try:
            copied.rename(destination)
        except OSError:
            if had_previous and backup.exists() and not destination.exists():
                backup.rename(destination)
            raise


def skill_digest(folder: Path) -> str:
    root = folder.resolve()
    digest = hashlib.sha256()
    if not root.is_dir():
        return ""
    files: list[tuple[str, Path]] = []
    for path in root.rglob("*"):
        try:
            mode = _check_skill_entry(path)
        except (OSError, ValueError):
            continue
        if S_ISREG(mode):
            rel = path.relative_to(root).as_posix()
            files.append((rel, path))
    for rel, path in sorted(files, key=lambda item: item[0]):
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
            normalized = text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
        except UnicodeDecodeError:
            normalized = raw
        digest.update(str(len(normalized)).encode("ascii"))
        digest.update(b":")
        digest.update(normalized)
        digest.update(b"\0")
    return digest.hexdigest()


def skill_pool_updates(pool_skills: dict[str, Path], builtins: dict[str, Path]) -> dict[str, str]:
    builtin_by_key = {name.casefold(): path for name, path in builtins.items()}
    updates: dict[str, str] = {}
    for name, pool_path in pool_skills.items():
        builtin_path = builtin_by_key.get(name.casefold())
        if builtin_path is not None and skill_digest(pool_path) != skill_digest(builtin_path):
            updates[name] = "builtin"
    return updates


def agent_skill_updates(
    agent_skills: dict[str, Path],
    pool_skills: dict[str, Path],
    builtins: dict[str, Path],
) -> dict[str, str]:
    pool_by_key = {name.casefold(): path for name, path in pool_skills.items()}
    builtin_by_key = {name.casefold(): path for name, path in builtins.items()}
    updates: dict[str, str] = {}
    for name, agent_path in agent_skills.items():
        key = name.casefold()
        local_hash = skill_digest(agent_path)
        pool_path = pool_by_key.get(key)
        builtin_path = builtin_by_key.get(key)
        if pool_path is not None and skill_digest(pool_path) != local_hash:
            updates[name] = "pool"
        elif builtin_path is not None and skill_digest(builtin_path) != local_hash:
            updates[name] = "builtin"
    return updates


class SkillRequest(BaseModel):
    name: str
    file: str = "SKILL.md"


class RememberAgentNote(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    note: str = Field(min_length=1, max_length=500, description="One concise, durable memory in a single line.")


class AgentPermissions(BaseModel):
    read_files: bool = True
    write_files: Literal["deny", "ask", "allow"] = "ask"
    shell: Literal["deny", "ask", "allow"] = "deny"
    unity_edits: Literal["ask", "allow"] = "ask"
    blender_edits: Literal["ask", "allow"] = "ask"


class Agent(BaseModel):
    id: str
    name: str
    folder: Path
    default_profile_id: str | None = None
    default_model: str = ""
    permissions: AgentPermissions = Field(default_factory=AgentPermissions)
    task_token_limit: int | None = Field(default=None, strict=True, ge=1, le=1_000_000_000)
    mcp_tools: dict[str, list[str]] = Field(default_factory=dict)

    @property
    def session_store(self) -> SessionStore:
        return SessionStore(self.file("sessions.sqlite3"))

    def file(self, name: str) -> Path:
        path = (self.folder / name).resolve()
        if not path.is_relative_to(self.folder):
            raise ValueError("Agent 文件必须位于自己的文件夹内。")
        return path

    def read_text(self, name: str, *, limit: int = 65536) -> str:
        path = self.file(name)
        if not path.exists():
            return ""
        with path.open(encoding="utf-8-sig") as stream:
            return stream.read(limit)

    def write_text(self, name: str, content: str) -> None:
        path = self.file(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(content)
            temporary.replace(path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def skills(self) -> dict[str, Path]:
        return list_skills(self.file("skills"))

    def import_skill(self, source: Path) -> None:
        copy_skill(source, self.file("skills"), "此 Agent 已有同名技能。")

    def update_skill(self, source: Path, name: str | None = None) -> None:
        target_name = name or source.name
        root = self.folder / "skills"
        installed = self.skills().get(target_name)
        target = root / target_name
        if installed is None:
            raise ValueError("此 Agent 没有该技能。")
        if root.resolve() != root or target.parent != root or target.resolve() != target or installed != target:
            raise ValueError("技能目录已被重定向，无法更新。")
        replace_skill(source, root, target_name)

    def remove_skill(self, name: str) -> None:
        root = self.folder / "skills"
        installed = self.skills().get(name)
        target = root / name
        if installed is None:
            raise ValueError("此 Agent 没有该技能。")
        if root.resolve() != root or target.parent != root or target.resolve() != target or installed != target:
            raise ValueError("技能目录已被重定向，无法删除。")
        rmtree(target)

    def read_skill(self, root: Path, filename: str = "SKILL.md", *, limit: int = SKILL_TEXT_LIMIT) -> str:
        target = (root / filename).resolve()
        if not target.is_relative_to(root) or not target.is_relative_to(self.file("skills")):
            raise PermissionError("只能读取当前 Skill 目录中的文件。")
        with target.open(encoding="utf-8-sig") as stream:
            return stream.read(limit)

    def register_skills(
        self,
        registry: ToolRegistry,
        skills: dict[str, Path],
        *,
        session_id: str = "",
        session_title: str = "",
        is_skill_loaded: Callable[[str, str], bool] | None = None,
    ) -> None:
        if not skills:
            return

        @registry.register("read_agent_skill", "Read an installed Agent Skill or one of its text files.", SkillRequest)
        def read_agent_skill(args: SkillRequest) -> str:
            root = skills.get(args.name)
            if root is None:
                raise ValueError("此 Agent 没有该 Skill。")
            target = (root / args.file).resolve()
            if not target.is_relative_to(root) or not target.is_relative_to(self.file("skills")):
                raise PermissionError("只能读取当前 Skill 目录中的文件。")
            if not target.is_file():
                raise FileNotFoundError(f"Skill 文件不存在：{args.file}")
            norm_file = normalize_skill_file(args.file)
            if is_skill_loaded is not None and is_skill_loaded(args.name, norm_file):
                return (
                    f"{SKILL_ALREADY_LOADED_PREFIX} {args.name} ({norm_file}) 已在本会话前文中加载，"
                    "请直接沿用前文已读取的技能内容执行，无需重复读取。"
                )
            return self.read_skill(root, args.file)

        if AGENT_MEMORY_SKILL in skills:
            @registry.register(
                "remember_agent_note",
                "Append a durable note to the current Agent's long-term memory. Load the agent-memory skill first.",
                RememberAgentNote,
                risk_level="write",
            )
            def remember_agent_note(args: RememberAgentNote) -> str:
                from harness.desktop.memory import add_memory_entry

                if args.note.splitlines() != [args.note] or any(ord(char) < 32 for char in args.note):
                    raise ValueError("请用单行文字记录一条记忆。")
                if self.file(AGENT_MEMORY_FILE) != self.folder / AGENT_MEMORY_FILE:
                    raise ValueError("记忆文件必须保存在 Agent 的默认记忆目录。")
                _, created = add_memory_entry(
                    self,
                    args.note,
                    source="agent",
                    session_id=session_id,
                    session_title=session_title,
                )
                if not created:
                    return "这条记忆已存在。"
                return "已保存到当前 Agent 的长期记忆。"


class AgentLibrary:
    def __init__(self, database: Path) -> None:
        self.database = database
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS agents (id TEXT PRIMARY KEY, folder TEXT UNIQUE NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS active_agent (slot INTEGER PRIMARY KEY CHECK (slot = 1), id TEXT NOT NULL)")

    def active(self) -> str:
        with closing(sqlite3.connect(self.database)) as db:
            row = db.execute("SELECT id FROM active_agent WHERE slot = 1").fetchone()
        return row[0] if row else ""

    def activate(self, agent_id: str) -> None:
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute(
                "INSERT INTO active_agent (slot, id) VALUES (1, ?) ON CONFLICT(slot) DO UPDATE SET id = excluded.id",
                (agent_id,),
            )

    def locations(self) -> dict[str, Path]:
        with closing(sqlite3.connect(self.database)) as db:
            return {key: Path(folder) for key, folder in db.execute("SELECT id, folder FROM agents ORDER BY rowid")}

    def relocate(self, previous_root: Path) -> None:
        if previous_root.exists():
            return
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for agent_id, stored_folder in db.execute("SELECT id, folder FROM agents").fetchall():
                previous_folder = Path(stored_folder)
                if not previous_folder.is_relative_to(previous_root):
                    continue
                folder = self.database.parent / previous_folder.relative_to(previous_root)
                try:
                    if folder.resolve() != folder:
                        continue
                    agent = Agent(id=agent_id, name=folder.name, folder=folder)
                    config = Agent.model_validate_json(agent.read_text("agent.json"))
                    if config.id != agent_id:
                        continue
                    if config.folder != folder:
                        config.folder = folder
                        agent.write_text("agent.json", config.model_dump_json(indent=2))
                except (OSError, ValueError):
                    continue
                db.execute("UPDATE agents SET folder = ? WHERE id = ?", (str(folder), agent_id))

    def load(self, id: str, locations: dict[str, Path] | None = None) -> Agent:
        folder = (self.locations() if locations is None else locations).get(id)
        if folder is None:
            raise ValueError("找不到这个 Agent。")
        agent = Agent(id=id, name=folder.name, folder=folder)
        config = Agent.model_validate_json(agent.read_text("agent.json"))
        return config.model_copy(update={"id": id, "folder": folder})

    def list(self) -> list[dict[str, str]]:
        locations = self.locations()
        result = [{"id": "", "name": "默认 Agent"}]
        for id, folder in locations.items():
            try:
                name = self.load(id, locations).name
            except (OSError, ValueError):
                name = folder.name + "（不可用）"
            result.append({"id": id, "name": name})
        return result

    def create(self, name: str, parent: Path) -> Agent:
        if (
            not name or len(name) > 60 or name.endswith(".")
            or any(ord(char) < 32 or char in '<>:"/\\|?*' for char in name)
            or name.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10))}
        ):
            raise ValueError("请输入可用作文件夹名称的 Agent 名称。")
        folder = parent / name
        if any(folder.is_relative_to(registered) for registered in self.locations().values()):
            raise ValueError("请将新 Agent 放在现有 Agent 文件夹之外。")
        try:
            folder.mkdir()
        except FileExistsError:
            raise ValueError("同名文件夹已存在，请选择另一个名称或存放位置。") from None
        agent = Agent(id=uuid4().hex, name=name, folder=folder)
        agent.file("skills").mkdir()
        agent.file("memory").mkdir()
        agent.write_text("instructions.md", "")
        agent.write_text(AGENT_MEMORY_FILE, "")
        agent.write_text("agent.json", agent.model_dump_json(indent=2))
        agent.session_store.initialize()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO agents (id, folder) VALUES (?, ?)", (agent.id, str(folder)))
        return agent

    def rename(self, agent_id: str, name: str) -> Agent:
        clean = name.strip()
        if not clean or len(clean) > 60 or any(ord(char) < 32 for char in clean):
            raise ValueError("请输入 1~60 个字符的有效 Agent 名称。")
        agent = self.load(agent_id)
        updated = agent.model_copy(update={"name": clean})
        updated.write_text("agent.json", updated.model_dump_json(indent=2))
        return updated

    def remove(self, agent_id: str, *, delete_files: bool = False) -> Path:
        folder = self.locations().get(agent_id)
        if folder is None:
            raise ValueError("找不到这个 Agent。")
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("DELETE FROM agents WHERE id = ?", (agent_id,))
            db.execute("DELETE FROM active_agent WHERE slot = 1 AND id = ?", (agent_id,))
        if delete_files and folder.exists():
            resolved = folder.resolve()
            if resolved != folder or resolved == resolved.parent:
                raise ValueError("Agent 目录路径异常，已仅从应用移除，未删除磁盘文件。")
            rmtree(resolved)
        return folder


def workspace_from_message(text: str) -> Path | None:
    """Find one existing absolute directory explicitly written by the user."""
    quoted = re.findall(r'`([^`\r\n]+)`|"([^"\r\n]+)"|“([^”\r\n]+)”', text)
    candidates = {value for group in quoted for value in group if value}
    bare = re.sub(r'`[^`\r\n]+`|"[^"\r\n]+"|“[^”\r\n]+”', " ", text)
    candidates.update(re.findall(r'(?<![\w:/\\])(?:[A-Za-z]:[\\/]|\\\\|/(?!/))[^\s，。；、！？《》()<>"`]+', bare))
    folders = set()
    for raw in candidates:
        path = Path(raw.rstrip(".,;:!?"))
        try:
            if path.is_absolute() and path.is_dir():
                folders.add(path.resolve())
        except (OSError, ValueError):
            continue
    return next(iter(folders)) if len(folders) == 1 else None
