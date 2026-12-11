from __future__ import annotations

import asyncio
import re
import secrets
import time
import zlib
from base64 import b64encode
from struct import pack
from urllib.parse import quote

import httpx

from harness.core.provider import OPENAI_COMPATIBLE_PROVIDERS, ReasoningEffort
from harness.desktop.model_catalog import model_api
from harness.desktop.sessions import ModelConnection


DIGITS = (
    "abcdef", "bc", "abged", "abgcd", "fgbc",
    "afgcd", "afgecd", "abc", "abcdefg", "abfgcd",
)
SEGMENTS = {
    "a": (6, 0, 37, 6), "b": (37, 6, 43, 38), "c": (37, 44, 43, 76),
    "d": (6, 76, 37, 82), "e": (0, 44, 6, 76), "f": (0, 6, 6, 38), "g": (6, 38, 37, 44),
}


def digit_image(code: str) -> str:
    width, height = 256, 128
    rows = [bytearray(b"\x00" + b"\xff" * width) for _ in range(height)]
    for index, digit in enumerate(code):
        offset = 25 + index * 55
        for segment in DIGITS[int(digit)]:
            left, top, right, bottom = SEGMENTS[segment]
            for row in rows[23 + top:23 + bottom]:
                row[1 + offset + left:1 + offset + right] = b"\x00" * (right - left)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return pack(">I", len(data)) + kind + data + pack(">I", zlib.crc32(kind + data))

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"".join(rows)))
        + chunk(b"IEND", b"")
    )
    return b64encode(png).decode("ascii")


async def check_model(
    connection: ModelConnection, model: str, *, vision: bool, entered_key: str = "",
    reasoning_effort: ReasoningEffort | None = None,
) -> dict:
    base, headers = model_api(connection, entered_key)
    code = str(1000 + secrets.randbelow(9000)) if vision else ""
    image = digit_image(code) if vision else ""
    prompt = (
        "Read the four digits shown in the image. Reply with the four digits only."
        if vision else "Reply with a short greeting."
    )
    provider = connection.provider
    if provider in OPENAI_COMPATIBLE_PROVIDERS:
        url = f"{base}/chat/completions"
        content = prompt
        if image:
            content = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image}"}},
            ]
        body = {"model": model, "messages": [{"role": "user", "content": content}]}
        if reasoning_effort:
            body["reasoning_effort"] = reasoning_effort
    elif provider == "anthropic":
        url = f"{base}/messages"
        content = [{"type": "text", "text": prompt}]
        if image:
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/png", "data": image,
            }})
        body = {"model": model, "max_tokens": 512, "messages": [{"role": "user", "content": content}]}
    else:
        model_id = quote(model.removeprefix("models/"), safe="")
        url = f"{base}/models/{model_id}:generateContent"
        parts = [{"text": prompt}]
        if image:
            parts.append({"inlineData": {"mimeType": "image/png", "data": image}})
        body = {"contents": [{"role": "user", "parts": parts}]}

    started = time.perf_counter()
    async with asyncio.timeout(45), httpx.AsyncClient(timeout=40, follow_redirects=False) as client:
        try:
            response = await client.post(url, headers=headers, json=body)
        except UnicodeEncodeError:
            raise ValueError("API 密钥必须使用 ASCII 字符。") from None
        response.raise_for_status()
        data = response.json()
    try:
        if provider in OPENAI_COMPATIBLE_PROVIDERS:
            text = data["choices"][0]["message"]["content"] or ""
        elif provider == "anthropic":
            text = "".join(block["text"] for block in data["content"] if block["type"] == "text")
        else:
            text = "".join(
                part.get("text", "") for part in data["candidates"][0]["content"]["parts"]
                if not part.get("thought")
            )
    except (KeyError, IndexError, TypeError, AttributeError):
        text = ""

    if not isinstance(text, str) or not text.strip():
        return {"passed": False, "message": "请求已返回，但模型未给出文本回复。"}
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    passed = not vision or re.findall(r"(?<!\d)[0-9]{4}(?!\d)", text) == [code]
    return {
        "passed": passed,
        "message": (
            "模型正确读出了图片中的数字。" if passed else "模型回复了，但未正确读出图片中的数字。"
        ) if vision else "模型已返回文本回复。",
        "elapsed_ms": elapsed_ms,
    }
