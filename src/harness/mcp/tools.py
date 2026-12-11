from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from hashlib import sha256

from pydantic import BaseModel, ConfigDict

from harness.mcp.client import McpClient, McpError
from harness.mcp.config import McpServerConfig, McpToolInfo
from harness.tools.registry import ToolRegistry


class McpArguments(BaseModel):
    model_config = ConfigDict(extra="allow")


async def discover_tools(config: McpServerConfig) -> tuple[str, list[McpToolInfo]]:
    async with AsyncExitStack() as cleanup:
        client = McpClient(config)
        cleanup.push_async_callback(client.aclose)
        info = await client.connect()
        tools = await client.list_tools()
        return info.name[:160], [
            McpToolInfo(name=tool.name, description=tool.description[:1200]) for tool in tools
        ]


def tool_handler(client: McpClient, name: str) -> Callable[[McpArguments], Awaitable[str]]:
    async def call(args: McpArguments) -> str:
        return await client.call_tool(name, args.model_dump())

    return call


async def attach_mcp_tools(
    registry: ToolRegistry,
    configs: dict[str, McpServerConfig],
    grants: dict[str, list[str]],
    cleanup: AsyncExitStack,
) -> None:
    for connection_id, selected in grants.items():
        config = configs.get(connection_id)
        if config is None:
            continue
        granted = set(selected).intersection(tool.name for tool in config.tools)
        if not granted:
            continue
        client = McpClient(config)
        cleanup.push_async_callback(client.aclose)
        try:
            await client.connect()
            tools = await client.list_tools()
        except (McpError, OSError, TimeoutError) as exc:
            raise McpError(f"「{config.name}」连接失败。{exc}") from exc
        for tool in tools:
            if tool.name not in granted:
                continue
            key = sha256(f"{connection_id}/{tool.name}".encode()).hexdigest()[:24]
            label = re.sub(r"[^A-Za-z0-9_-]", "_", tool.name)[:34]
            local_name = f"mcp_{label}_{key}"
            source = f"{config.name} / {tool.name}"
            registry.register(
                local_name, f"[MCP {source}] {tool.description[:1200]}",
                McpArguments, "exec", input_schema=tool.input_schema, approval_source=source,
            )(tool_handler(client, tool.name))
