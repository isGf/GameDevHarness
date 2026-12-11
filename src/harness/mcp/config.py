from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class McpToolInfo(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    description: str = ""


class McpConnection(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    transport: Literal["stdio", "http"]
    command: str = Field(default="", max_length=4096)
    args: list[str] = Field(default_factory=list, max_length=64)
    url: str = Field(default="", max_length=2048)
    bearer_env: str = Field(default="", pattern=r"^(?:[A-Za-z_][A-Za-z0-9_]*)?$", max_length=100)
    timeout_seconds: int = Field(default=20, ge=1, le=120)

    @field_validator("args")
    @classmethod
    def valid_args(cls, values: list[str]) -> list[str]:
        if any("\0" in value or len(value) > 8192 for value in values):
            raise ValueError("MCP 启动参数无效。")
        return values

    @model_validator(mode="after")
    def validate_transport(self) -> McpConnection:
        if self.transport == "stdio":
            if not self.command or "\0" in self.command:
                raise ValueError("请填写 MCP 程序路径或命令名。")
            self.url = self.bearer_env = ""
        else:
            url = urlsplit(self.url)
            if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
                    or url.fragment or any(ord(char) <= 32 for char in self.url)):
                raise ValueError("请输入有效的 HTTP 或 HTTPS MCP 地址，请勿在地址中填写用户名或密码。")
            self.command, self.args = "", []
        return self


class McpServerConfig(McpConnection):
    id: str = Field(default_factory=lambda: uuid4().hex, pattern=r"^[0-9a-f]{32}$")
    tools: list[McpToolInfo] = Field(default_factory=list, max_length=100)
    server_name: str = ""


def load_mcp_config(path: Path) -> dict[str, McpServerConfig]:
    try:
        servers = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(servers, list):
        raise ValueError("MCP 配置文件格式无效。")
    configs = [McpServerConfig.model_validate(item) for item in servers]
    return {config.id: config for config in configs}


def save_mcp_config(path: Path, configs: dict[str, McpServerConfig]) -> None:
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump([config.model_dump() for config in configs.values()], stream, ensure_ascii=False, indent=2)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def expand_command_value(value: str) -> str:
    return os.path.expandvars(os.path.expanduser(value))
