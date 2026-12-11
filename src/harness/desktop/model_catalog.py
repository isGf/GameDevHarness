from __future__ import annotations

import asyncio
import os
from urllib.parse import urlsplit

import httpx

from harness.core.provider import OPENAI_COMPATIBLE_PROVIDERS
from harness.desktop.credentials import decrypt_key
from harness.desktop.sessions import ModelConnection


def api_key_for(connection: ModelConnection, entered_key: str = "") -> str | None:
    if entered_key:
        return entered_key
    if connection.encrypted_key:
        return decrypt_key(connection.encrypted_key)
    if connection.api_key_env:
        key = os.getenv(connection.api_key_env, "").strip()
        if not key:
            raise ValueError(f"环境变量 {connection.api_key_env} 未设置或为空。")
        return key
    if connection.base_url:
        return "not-required"
    return None


def model_api(connection: ModelConnection, entered_key: str = "") -> tuple[str, dict[str, str]]:
    key = api_key_for(connection, entered_key)
    provider = connection.provider
    if provider in OPENAI_COMPATIBLE_PROVIDERS:
        base = connection.base_url or os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        key = key or os.getenv("OPENAI_API_KEY")
        headers = {"Authorization": f"Bearer {key}"} if key else {}
    elif provider == "anthropic":
        base = connection.base_url or os.getenv("ANTHROPIC_BASE_URL") or "https://api.anthropic.com"
        key = key or os.getenv("ANTHROPIC_API_KEY")
        headers = {"anthropic-version": "2023-06-01"}
        if key:
            headers["x-api-key"] = key
        base = f"{base.rstrip('/')}/v1"
    else:
        base = (connection.base_url or "https://generativelanguage.googleapis.com").rstrip("/")
        base = f"{base}/v1beta"
        key = key or os.getenv("GEMINI_API_KEY")
        headers = {"x-goog-api-key": key} if key else {}

    if urlsplit(base).scheme not in {"http", "https"}:
        raise ValueError("接口地址必须以 HTTP 或 HTTPS 开头。")
    return base.rstrip("/"), headers


async def fetch_model_ids(connection: ModelConnection, entered_key: str = "") -> list[str]:
    base, headers = model_api(connection, entered_key)
    provider = connection.provider
    models: set[str] = set()
    params: dict[str, str] = {}
    async with asyncio.timeout(20), httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
        for _ in range(20):
            response = await client.get(f"{base}/models", headers=headers, params=params)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("服务端返回了无法识别的模型列表。")
            entries = payload.get("models" if provider == "gemini" else "data")
            if not isinstance(entries, list):
                raise ValueError("服务端返回了无法识别的模型列表。")
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                name = entry.get("name" if provider == "gemini" else "id")
                if provider == "gemini":
                    methods = entry.get("supportedGenerationMethods")
                    if not isinstance(methods, list) or "generateContent" not in methods:
                        continue
                if isinstance(name, str) and name:
                    models.add(name.removeprefix("models/") if provider == "gemini" else name)
            if provider == "anthropic" and payload.get("has_more") and payload.get("last_id"):
                params = {"after_id": str(payload["last_id"])}
            elif provider == "gemini" and payload.get("nextPageToken"):
                params = {"pageToken": str(payload["nextPageToken"])}
            else:
                return sorted(models, key=str.casefold)
    raise ValueError("模型列表页数过多，请直接填写模型名称。")
