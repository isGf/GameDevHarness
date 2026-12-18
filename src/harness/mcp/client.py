"""Minimal MCP client (Model Context Protocol, JSON-RPC 2.0).

Transports:
- ``stdio``: spawn the server process, newline-delimited JSON-RPC.
  This is how Unity's official relay works
  (``relay_win.exe --mcp``) and how most local MCP servers run.
- ``http``: Streamable HTTP (MCP 2025-03-26): POST JSON-RPC to the
  endpoint, answer is JSON or a Server-Sent Events stream, session id
  carried in the ``Mcp-Session-Id`` header.

Deliberately dependency-free apart from httpx (already a project
dependency): MCP is just JSON-RPC, and a small client keeps the
harness transparent — the same design goal as the rest of GameDevHarness.

Implements initialization, tool discovery and tool calls.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

import httpx

from harness import __version__
from harness.mcp.config import McpServerConfig, expand_command_value

PROTOCOL_VERSION = "2025-11-25"
SUPPORTED_PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", PROTOCOL_VERSION}
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
CLIENT_INFO = {"name": "GameDevHarness", "version": __version__}


@dataclass
class McpTool:
    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)


@dataclass
class McpServerInfo:
    name: str = ""
    version: str = ""
    protocol_version: str = ""


class McpError(RuntimeError):
    """A JSON-RPC error returned by the MCP server, or a protocol failure."""


def _content_to_text(result: dict[str, Any]) -> str:
    """Flatten a tools/call result into the string the model sees."""
    parts: list[str] = []
    for block in result.get("content") or []:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text" and isinstance(block.get("text"), str):
            parts.append(block["text"])
        elif kind == "resource" and isinstance(block.get("resource"), dict):
            resource = block["resource"]
            parts.append(json.dumps(resource, ensure_ascii=False))
        elif kind == "image":
            parts.append("[image returned by MCP tool; not shown as text]")
        else:
            parts.append(json.dumps(block, ensure_ascii=False))
    text = "\n".join(part for part in parts if part)
    if result.get("isError"):
        raise McpError(text or "MCP 工具返回了错误。")
    return text or "(empty result)"


class McpClient:
    """One connected MCP server. Create, ``await connect()``, use, ``await aclose()``."""

    def __init__(self, config: McpServerConfig, *, literal_args: tuple[str, ...] = ()) -> None:
        self.config = config
        self._literal_args = literal_args
        self.server_info = McpServerInfo()
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._proc: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._http: httpx.AsyncClient | None = None
        self._session_id: str | None = None
        self._closed = False

    # -- lifecycle -----------------------------------------------------------

    async def connect(self) -> McpServerInfo:
        if self.config.transport == "stdio":
            await self._connect_stdio()
        else:
            headers = {}
            if self.config.bearer_env:
                token = os.getenv(self.config.bearer_env)
                if not token:
                    raise McpError(f"找不到 MCP 认证环境变量 {self.config.bearer_env}。")
                headers["Authorization"] = f"Bearer {token}"
            self._http = httpx.AsyncClient(
                timeout=self.config.timeout_seconds, headers=headers, trust_env=False,
            )
        result = await self._request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": CLIENT_INFO,
        })
        info = result.get("serverInfo") or {}
        version = result.get("protocolVersion")
        if (not isinstance(info, dict) or not isinstance(version, str) or version not in SUPPORTED_PROTOCOLS
                or self.config.transport == "http" and version == "2024-11-05"):
            raise McpError("对端返回了不受支持的 MCP 协议版本。")
        self.server_info = McpServerInfo(
            name=str(info.get("name", "")),
            version=str(info.get("version", "")),
            protocol_version=version,
        )
        await self._notify("notifications/initialized", {})
        return self.server_info

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        for future in list(self._pending.values()):
            if not future.done():
                future.set_exception(McpError("MCP 连接已关闭。"))
        self._pending.clear()
        reader = self._reader_task
        if reader is not None:
            reader.cancel()
            with suppress(asyncio.CancelledError):
                await reader
        if self._http is not None:
            if self._session_id:
                with suppress(httpx.HTTPError, TimeoutError):
                    async with asyncio.timeout(2):
                        async with self._http.stream("DELETE", self.config.url, headers=self._http_headers()):
                            pass
            await self._http.aclose()
            self._http = None
        proc = self._proc
        self._proc = None
        if proc is not None:
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5)
                except asyncio.TimeoutError:
                    with suppress(ProcessLookupError):
                        proc.kill()
                    await proc.wait()

    # -- tools ---------------------------------------------------------------

    async def list_tools(self) -> list[McpTool]:
        tools: list[McpTool] = []
        seen = set()
        cursor: str | None = None
        for _ in range(20):
            params: dict[str, Any] = {}
            if cursor:
                params["cursor"] = cursor
            result = await self._request("tools/list", params)
            page = result.get("tools")
            if not isinstance(page, list):
                raise McpError("MCP 服务返回的工具列表无效。")
            for raw in page:
                if not isinstance(raw, dict):
                    raise McpError("MCP 工具定义无效。")
                name = raw.get("name")
                schema = raw.get("inputSchema")
                if (not isinstance(name, str) or not 1 <= len(name) <= 256 or name in seen
                        or not isinstance(schema, dict) or schema.get("type") != "object"):
                    raise McpError("MCP 服务返回了无效或重名的工具。")
                if len(tools) >= 100:
                    raise McpError("每个 MCP 连接最多支持 100 个工具。")
                seen.add(name)
                tools.append(McpTool(
                    name=name,
                    description=str(raw.get("description") or ""),
                    input_schema=schema,
                ))
            cursor = result.get("nextCursor")
            if not isinstance(cursor, str) or not cursor:
                break
        else:
            raise McpError("MCP 工具列表分页超限。")
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        result = await self._request("tools/call", {
            "name": name,
            "arguments": arguments,
        })
        return _content_to_text(result)

    # -- JSON-RPC plumbing ----------------------------------------------------

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        payload: dict[str, Any] = {
            "jsonrpc": "2.0", "id": request_id, "method": method, "params": params,
        }
        if self.config.transport == "stdio":
            if self._proc is None or self._proc.stdin is None:
                raise McpError("MCP 服务进程未运行。")
            if self._proc.returncode is not None:
                raise McpError("MCP 服务进程已退出。")
            loop = asyncio.get_running_loop()
            future: asyncio.Future[dict[str, Any]] = loop.create_future()
            self._pending[request_id] = future
            try:
                async with asyncio.timeout(self.config.timeout_seconds):
                    self._proc.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
                    await self._proc.stdin.drain()
                    return await future
            except (BrokenPipeError, ConnectionResetError) as exc:
                raise McpError("无法向 MCP 服务发送请求。") from exc
            except TimeoutError as exc:
                raise McpError(
                    f"MCP 请求超时（{self.config.timeout_seconds} 秒）：{method}。"
                ) from exc
            finally:
                self._pending.pop(request_id, None)
        return await self._request_http(payload)

    async def _notify(self, method: str, params: dict[str, Any]) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
        if self.config.transport == "stdio":
            if self._proc is not None and self._proc.stdin is not None and self._proc.returncode is None:
                try:
                    self._proc.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
                    await asyncio.wait_for(self._proc.stdin.drain(), self.config.timeout_seconds)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            return
        await self._post_http(payload, expect_result=False)

    async def _connect_stdio(self) -> None:
        command = expand_command_value(self.config.command)
        args = [expand_command_value(arg) for arg in self.config.args]
        inherited = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "HOME",
                     "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "XDG_RUNTIME_DIR", "LANG"}
        env = {key: value for key, value in os.environ.items() if key.upper() in inherited}
        try:
            extra_flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
            self._proc = await asyncio.create_subprocess_exec(
                command, *args, *self._literal_args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                env=env,
                limit=MAX_RESPONSE_BYTES,
                **extra_flags,
            )
        except FileNotFoundError as exc:
            raise McpError("找不到 MCP 程序，请检查完整路径或 PATH。") from exc
        except OSError as exc:
            raise McpError("无法启动 MCP 程序，请检查路径和执行权限。") from exc
        assert self._proc.stdout is not None
        self._reader_task = asyncio.create_task(self._stdio_reader(self._proc.stdout))

    async def _stdio_reader(self, stdout: asyncio.StreamReader) -> None:
        try:
            while True:
                line = await stdout.readline()
                if not line:
                    break
                try:
                    message = json.loads(line.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    # Some servers log to stdout; ignore non-JSON lines.
                    continue
                if not isinstance(message, dict):
                    continue
                request_id = message.get("id")
                if not isinstance(request_id, int):
                    continue  # notification / response without id: ignore
                future = self._pending.pop(request_id, None)
                if future is None or future.done():
                    continue
                if "error" in message and isinstance(message["error"], dict):
                    error = message["error"]
                    future.set_exception(McpError(
                        f"MCP 服务返回错误（{error.get('code', '?')}）。"
                    ))
                elif isinstance(message.get("result"), dict):
                    future.set_result(message["result"])
                else:
                    future.set_exception(McpError("MCP 服务返回了无法识别的响应。"))
        except asyncio.CancelledError:
            raise
        except Exception:  # reader dying must fail pending calls, not hang them
            pass
        finally:
            for future in list(self._pending.values()):
                if not future.done():
                    future.set_exception(McpError("MCP 服务进程已断开。"))

    async def _request_http(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = await self._post_http(payload, expect_result=True)
        if response is None:
            raise McpError("MCP HTTP 服务没有返回结果。")
        return response

    def _http_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        if self.server_info.protocol_version:
            headers["MCP-Protocol-Version"] = self.server_info.protocol_version
        return headers

    async def _post_http(
        self, payload: dict[str, Any], *, expect_result: bool
    ) -> dict[str, Any] | None:
        if self._http is None:
            raise McpError("MCP HTTP 连接未建立。")
        try:
            async with asyncio.timeout(self.config.timeout_seconds):
                async with self._http.stream("POST", self.config.url, json=payload, headers=self._http_headers()) as response:
                    if response.status_code == 404 and self._session_id:
                        self._session_id = None
                        raise McpError("MCP 会话已过期，请重新连接。")
                    if not response.is_success:
                        raise McpError(f"MCP 服务拒绝了请求（HTTP {response.status_code}）。")
                    if session_id := response.headers.get("mcp-session-id"):
                        self._session_id = session_id
                    if not expect_result:
                        return None
                    if "text/event-stream" in response.headers.get("content-type", ""):
                        return await self._read_sse(response, payload["id"])
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > MAX_RESPONSE_BYTES:
                            raise McpError("MCP 响应超过 8 MiB。")
                    return self._extract_result(json.loads(content), payload["id"])
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise McpError(f"MCP 请求超时（{self.config.timeout_seconds} 秒）：{payload.get('method')}。") from exc
        except httpx.HTTPError as exc:
            raise McpError("无法连接 MCP 服务，请检查地址、证书和网络。") from exc
        except ValueError as exc:
            raise McpError("MCP 服务返回了无法识别的响应。") from exc

    @staticmethod
    async def _read_sse(response: httpx.Response, request_id: int) -> dict[str, Any]:
        pending = bytearray()
        lines = []
        size = 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > MAX_RESPONSE_BYTES:
                raise McpError("MCP 事件流超过 8 MiB。")
            pending.extend(chunk)
            while (index := pending.find(b"\n")) >= 0:
                line = bytes(pending[:index]).rstrip(b"\r")
                del pending[:index + 1]
                if line.startswith(b"data:"):
                    lines.append(line[5:].lstrip(b" "))
                elif not line and lines:
                    message = json.loads(b"\n".join(lines))
                    lines.clear()
                    if isinstance(message, dict) and message.get("id") == request_id:
                        return McpClient._extract_result(message, request_id)
        raise McpError("MCP 服务的事件流中没有返回本次请求的结果。")

    @staticmethod
    def _extract_result(message: Any, request_id: int) -> dict[str, Any]:
        if not isinstance(message, dict):
            raise McpError("MCP 服务返回了无法识别的响应。")
        if message.get("id") != request_id:
            raise McpError("MCP 服务返回的请求编号不匹配。")
        if "error" in message and isinstance(message["error"], dict):
            error = message["error"]
            raise McpError(
                f"MCP 服务返回错误（{error.get('code', '?')}）。"
            )
        result = message.get("result")
        if isinstance(result, dict):
            return result
        raise McpError("MCP 服务返回了无法识别的响应。")
