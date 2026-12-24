"""Self-contained GitHub Releases updater for GameDevHarness Windows standalone builds."""

from __future__ import annotations

import asyncio
from html.parser import HTMLParser
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from harness import __version__

GITHUB_REPO = "isGf/GameDevHarness"
EXECUTABLE_NAMES = ("GameDevHarness.exe", "HarnessWK.exe")
_EXECUTABLE_NAMES_LOWER = {name.lower() for name in EXECUTABLE_NAMES}
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"
_ALLOWED_EXACT_HOSTS = {
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
}
_VERSION_PART_RE = re.compile(r"^\s*v?(\d+(?:\.\d+)*)", re.IGNORECASE)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_SKIP_SECTION_RE = re.compile(
    r"(升级说明|下载与升级|下载|安装|download|upgrade|install|assets|full changelog)",
    re.IGNORECASE,
)
_BOLD_BULLET_RE = re.compile(r"^\*\*(.+?)\*\*\s*(?:[：:\-—]\s*(.*))?$")


class _ReleaseBodyHTMLParser(HTMLParser):
    """Extract clean markdown-like lines from GitHub's release .markdown-body block."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_body = False
        self._div_depth = 0
        self._done = False
        self._block_tag = ""
        self._buf: list[str] = []
        self.lines: list[str] = []

    def _flush(self) -> None:
        text = re.sub(r"[ \t]+", " ", "".join(self._buf)).strip()
        self._buf.clear()
        if not text:
            return
        if self._block_tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.lines.append(f"### {text}")
        elif self._block_tag == "li":
            self.lines.append(f"- {text}")
        else:
            self.lines.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._done:
            return
        t = tag.lower()
        if not self._in_body:
            if t == "div":
                classes = dict(attrs).get("class") or ""
                if "markdown-body" in classes.split():
                    self._in_body = True
                    self._div_depth = 1
            return
        if t == "div":
            self._div_depth += 1
        elif t in {"h1", "h2", "h3", "h4", "h5", "h6", "li", "p"}:
            self._flush()
            self._block_tag = t
        elif t in {"strong", "b"}:
            self._buf.append("**")
        elif t == "br":
            self._buf.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if not self._in_body or self._done:
            return
        t = tag.lower()
        if t == "div":
            self._div_depth -= 1
            if self._div_depth <= 0:
                self._flush()
                self._in_body = False
                self._done = True
        elif t in {"h1", "h2", "h3", "h4", "h5", "h6", "li", "p"}:
            self._flush()
            self._block_tag = ""
        elif t in {"strong", "b"}:
            self._buf.append("**")

    def handle_data(self, data: str) -> None:
        if self._in_body and not self._done:
            self._buf.append(data)


def extract_release_html_notes(page_html: str) -> str:
    if not page_html or "markdown-body" not in page_html:
        return ""
    parser = _ReleaseBodyHTMLParser()
    parser.feed(page_html)
    parser.close()
    return "\n".join(parser.lines).strip()


def _clean_inline_markdown(text: str) -> str:
    cleaned = _MD_LINK_RE.sub(r"\1", text)
    cleaned = cleaned.replace("`", "")
    cleaned = re.sub(r"\*\*(.+?)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"__(.+?)__", r"\1", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _condense_clause(text: str, max_len: int = 34) -> str:
    cleaned = text.strip().rstrip("。.;；,，:：")
    if not cleaned:
        return ""
    if len(cleaned) <= max_len:
        return cleaned
    for sep in ("。", "；", ";"):
        if sep in cleaned:
            first = cleaned.split(sep, 1)[0].strip().rstrip("，,")
            if 6 <= len(first) <= max_len:
                return first
    for sep in ("，", ","):
        if sep in cleaned:
            first = cleaned.split(sep, 1)[0].strip()
            if 8 <= len(first) <= max_len:
                return first
    clipped = cleaned[: max_len - 1]
    if "、" in clipped and clipped.rfind("、") >= 10:
        clipped = clipped[: clipped.rfind("、")]
    return clipped.rstrip("，,、 ") + "…"


def summarize_release_notes(notes: str, *, max_items: int = 5) -> list[dict[str, str]]:
    if not notes or not notes.strip():
        return []
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    skip_section = False
    fallback_lines: list[str] = []

    for raw_line in notes.splitlines():
        line = raw_line.strip()
        if not line or line in {"---", "***", "___"}:
            continue
        heading_match = re.match(r"^#{1,6}\s*(.+)$", line)
        if heading_match:
            heading = _clean_inline_markdown(heading_match.group(1))
            skip_section = bool(_SKIP_SECTION_RE.search(heading))
            continue
        if skip_section:
            continue
        bullet_match = re.match(r"^(?:[-*•]|\d+\.)\s+(.+)$", line)
        if bullet_match:
            body = bullet_match.group(1).strip()
            bold_match = _BOLD_BULLET_RE.match(body)
            if bold_match:
                title = _clean_inline_markdown(bold_match.group(1)).rstrip("。.;；：:")
                detail = _condense_clause(_clean_inline_markdown(bold_match.group(2) or ""))
            else:
                plain = _clean_inline_markdown(body)
                if "：" in plain and len(plain.split("：", 1)[0]) <= 18:
                    left, right = plain.split("：", 1)
                    title = left.strip()
                    detail = _condense_clause(right)
                else:
                    title = _condense_clause(plain, max_len=40)
                    detail = ""
            key = f"{title}|{detail}"
            if title and key not in seen:
                seen.add(key)
                items.append({"title": title, "detail": detail})
                if len(items) >= max_items:
                    break
        elif not line.startswith(">") and not line.startswith("```"):
            plain = _clean_inline_markdown(line)
            if plain and not re.match(r"^GameDevHarness\s+v?\d", plain, re.IGNORECASE):
                fallback_lines.append(plain)

    if not items and fallback_lines:
        for line in fallback_lines[: min(3, max_items)]:
            items.append({"title": _condense_clause(line, max_len=42), "detail": ""})
    return items


def parse_version(raw: str) -> tuple[int, ...]:
    if not isinstance(raw, str):
        return ()
    match = _VERSION_PART_RE.match(raw.strip())
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("."))


def is_newer_version(latest: str, current: str) -> bool:
    latest_parts = parse_version(latest)
    current_parts = parse_version(current)
    if not latest_parts or not current_parts:
        return False
    width = max(len(latest_parts), len(current_parts))
    padded_latest = latest_parts + (0,) * (width - len(latest_parts))
    padded_current = current_parts + (0,) * (width - len(current_parts))
    return padded_latest > padded_current


def validate_download_url(url: str) -> str:
    parsed = urlsplit(url.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        raise ValueError("更新包下载地址无效（仅支持 HTTPS）。")
    if host not in _ALLOWED_EXACT_HOSTS and not host.endswith(".githubusercontent.com"):
        raise ValueError(f"拒绝从不受信任的域名下载更新包：{host}")
    return url.strip()


def select_windows_asset(assets: list[dict[str, Any]]) -> dict[str, Any] | None:
    zips = [
        item for item in assets
        if isinstance(item, dict)
        and isinstance(item.get("name"), str)
        and item["name"].lower().endswith(".zip")
        and isinstance(item.get("browser_download_url"), str)
        and item["browser_download_url"].strip()
    ]
    if not zips:
        return None
    for item in zips:
        name = item["name"].lower()
        if "win64" in name or "windows" in name:
            return item
    return zips[0]


def _payload_executable(payload_dir: Path) -> Path | None:
    for name in EXECUTABLE_NAMES:
        candidate = payload_dir / name
        if candidate.is_file():
            return candidate
    return None


def can_self_update() -> tuple[bool, str]:
    if os.name != "nt":
        return False, "一键自动更新目前仅支持 Windows 独立包。"
    if not getattr(sys, "frozen", False):
        return False, "当前为源码运行模式，请使用 git pull 更新，或前往 GitHub Releases 下载独立包。"
    exe = Path(sys.executable).resolve()
    if exe.name.lower() not in _EXECUTABLE_NAMES_LOWER:
        return False, "当前运行入口不是 GameDevHarness.exe，暂不支持自动替换。"
    return True, ""


def _check_install_dir_writable(install_dir: Path) -> None:
    probe = install_dir / f".gamedevharness-update-probe-{uuid4().hex[:8]}"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError as exc:
        raise ValueError(
            f"程序目录没有写入权限（{install_dir}），请将 GameDevHarness 解压到普通目录或以管理员身份运行。"
        ) from exc


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> Path:
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as archive:
        infos = archive.infolist()
        if not infos:
            raise ValueError("更新压缩包为空。")
        for info in infos:
            target = (dest_root / info.filename).resolve()
            if target != dest_root and not target.is_relative_to(dest_root):
                raise ValueError(f"更新压缩包包含非法路径：{info.filename}")
        archive.extractall(dest_root)

    candidates = [dest_root / "GameDevHarness", dest_root / "HarnessWK", dest_root]
    for candidate in candidates:
        exe = _payload_executable(candidate)
        internal = candidate / "_internal"
        if exe is not None and internal.is_dir():
            return candidate
    raise ValueError("更新压缩包结构不完整（缺少 GameDevHarness.exe 或 _internal 目录）。")


def _apply_script_source() -> str:
    return r"""param([Parameter(Mandatory=$true)][string]$PlanPath)
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding($false)
$plan = [System.IO.File]::ReadAllText($PlanPath, $utf8) | ConvertFrom-Json

$oldPid = [int]$plan.old_pid
$installDir = [string]$plan.install_dir
$payloadDir = [string]$plan.payload_dir
$tempRoot = [string]$plan.temp_root
$logFile = [string]$plan.log_file
$skipLaunch = [bool]$plan.skip_launch
$newExeName = if ($plan.PSObject.Properties['new_exe_name'] -and $plan.new_exe_name) { [string]$plan.new_exe_name } else { 'GameDevHarness.exe' }
$oldExeName = if ($plan.PSObject.Properties['old_exe_name'] -and $plan.old_exe_name) { [string]$plan.old_exe_name } else { 'GameDevHarness.exe' }
$backupDir = Join-Path (Split-Path -Parent $installDir) ('.gamedevharness-update-backup-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))

function Write-Log([string]$msg) {
    try {
        $dir = Split-Path -Parent $logFile
        if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
        $line = "[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg
        Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
    } catch {}
}

function Wait-Exit([int]$targetPid, [int]$maxMs) {
    $elapsed = 0
    while ($elapsed -lt $maxMs) {
        if (-not (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) { return $true }
        Start-Sleep -Milliseconds 250
        $elapsed += 250
    }
    return $false
}

function Move-WithRetry([string]$src, [string]$dst) {
    $sameRoot = ([System.IO.Path]::GetPathRoot($src).ToLowerInvariant() -eq [System.IO.Path]::GetPathRoot($dst).ToLowerInvariant())
    for ($i = 0; $i -lt 16; $i++) {
        try {
            if ($sameRoot) {
                Move-Item -LiteralPath $src -Destination $dst -Force
            } else {
                Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
                Remove-Item -LiteralPath $src -Recurse -Force
            }
            return
        } catch {
            if ($i -eq 15) { throw }
            Start-Sleep -Milliseconds 350
        }
    }
}

Write-Log "Starting update swap for PID=$oldPid dir=$installDir"
if ($oldPid -gt 0 -and -not (Wait-Exit $oldPid 30000)) {
    Write-Log "Timed out waiting for main process $oldPid to exit."
    exit 1
}

# Wait briefly for any helper child processes (e.g. --unity-relay) launched from the same directory
$normInstall = $installDir.TrimEnd('\').ToLowerInvariant()
for ($w = 0; $w -lt 20; $w++) {
    $others = Get-Process -Name 'GameDevHarness','HarnessWK' -ErrorAction SilentlyContinue | Where-Object {
        try { $_.Path -and $_.Path.ToLowerInvariant().StartsWith($normInstall + '\') } catch { $false }
    }
    if (-not $others) { break }
    Start-Sleep -Milliseconds 300
}
Start-Sleep -Milliseconds 400

$movedOld = New-Object System.Collections.Generic.List[string]
$copiedNew = New-Object System.Collections.Generic.List[string]
try {
    New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
    foreach ($entry in (Get-ChildItem -LiteralPath $installDir -Force)) {
        if ($entry.Name -ieq '.gamedevharness' -or $entry.Name -ieq '.harnesswk') { continue }
        $dst = Join-Path $backupDir $entry.Name
        Move-WithRetry $entry.FullName $dst
        $movedOld.Add($entry.Name) | Out-Null
    }
    foreach ($entry in (Get-ChildItem -LiteralPath $payloadDir -Force)) {
        if ($entry.Name -ieq '.gamedevharness' -or $entry.Name -ieq '.harnesswk') { continue }
        $dst = Join-Path $installDir $entry.Name
        Copy-Item -LiteralPath $entry.FullName -Destination $dst -Recurse -Force
        $copiedNew.Add($entry.Name) | Out-Null
    }
    Write-Log "Update applied successfully."
    if (-not $skipLaunch) {
        $newExe = Join-Path $installDir $newExeName
        if (-not (Test-Path -LiteralPath $newExe)) {
            $fallbackExe = Join-Path $installDir 'HarnessWK.exe'
            if (Test-Path -LiteralPath $fallbackExe) { $newExe = $fallbackExe }
        }
        Write-Log "Launching new executable: $newExe"
        Start-Process -FilePath $newExe -WorkingDirectory $installDir
    }
    try { Remove-Item -LiteralPath $backupDir -Recurse -Force -ErrorAction SilentlyContinue } catch {}
    try { Remove-Item -LiteralPath $tempRoot -Recurse -Force -ErrorAction SilentlyContinue } catch {}
    exit 0
} catch {
    Write-Log ("Update failed: " + $_.Exception.Message + " - rolling back.")
    foreach ($name in $copiedNew) {
        try { Remove-Item -LiteralPath (Join-Path $installDir $name) -Recurse -Force -ErrorAction SilentlyContinue } catch {}
    }
    foreach ($name in $movedOld) {
        try {
            $src = Join-Path $backupDir $name
            $dst = Join-Path $installDir $name
            if (Test-Path -LiteralPath $src) { Move-WithRetry $src $dst }
        } catch {}
    }
    try { Remove-Item -LiteralPath $backupDir -Recurse -Force -ErrorAction SilentlyContinue } catch {}
    Write-Log "Rollback complete."
    if (-not $skipLaunch) {
        $oldExe = Join-Path $installDir $oldExeName
        if (-not (Test-Path -LiteralPath $oldExe)) {
            $fallbackOld = Join-Path $installDir 'HarnessWK.exe'
            if (Test-Path -LiteralPath $fallbackOld) { $oldExe = $fallbackOld }
        }
        if (Test-Path -LiteralPath $oldExe) {
            try { Start-Process -FilePath $oldExe -WorkingDirectory $installDir } catch {}
        }
    }
    exit 1
}
"""


class DesktopUpdater:
    def __init__(
        self,
        *,
        storage_root: Path,
        current_version: str = __version__,
        repo: str = GITHUB_REPO,
        fetch_release_fn: Callable[[], Any] | None = None,
        download_file_fn: Callable[..., Any] | None = None,
    ) -> None:
        self.storage_root = storage_root
        self.current_version = current_version
        self.repo = repo
        self._fetch_release_fn = fetch_release_fn
        self._download_file_fn = download_file_fn
        self._latest_info: dict[str, Any] | None = None
        self._task: asyncio.Task[None] | None = None
        self._temp_root: Path | None = None
        self._payload_dir: Path | None = None
        self._state: dict[str, Any] = {
            "state": "idle",
            "version": "",
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "percent": 0,
            "message": "",
        }

    def status(self) -> dict[str, Any]:
        return dict(self._state)

    async def _fetch_latest_via_web_fallback(self, client: httpx.AsyncClient) -> dict[str, Any]:
        latest_url = f"https://github.com/{self.repo}/releases/latest"
        response = await client.get(
            latest_url,
            headers={"User-Agent": f"GameDevHarness/{self.current_version}"},
        )
        if response.status_code == 404:
            return {}
        response.raise_for_status()
        tag = ""
        body = ""
        content_type = (response.headers.get("content-type") or "").lower()
        if "json" in content_type:
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    tag = str(payload.get("tag_name") or "").strip()
                    body = str(payload.get("body") or "").strip()
            except ValueError:
                pass
        else:
            body = extract_release_html_notes(response.text)
        if not tag:
            final_path = urlsplit(str(response.url)).path.rstrip("/")
            if "/releases/tag/" in final_path:
                tag = final_path.rsplit("/releases/tag/", 1)[-1].strip()
        if not tag:
            return {}

        assets: list[dict[str, Any]] = []
        assets_url = f"https://github.com/{self.repo}/releases/expanded_assets/{tag}"
        assets_resp = await client.get(assets_url, headers={"User-Agent": f"GameDevHarness/{self.current_version}"})
        if assets_resp.status_code == 200:
            hrefs = re.findall(r'href="([^"]*/releases/download/[^"]*\.zip)"', assets_resp.text)
            seen: set[str] = set()
            for href in hrefs:
                full = href if href.startswith("https://") else f"https://github.com{href}"
                if full in seen:
                    continue
                seen.add(full)
                assets.append({
                    "name": full.rsplit("/", 1)[-1],
                    "size": 0,
                    "browser_download_url": full,
                })
        return {
            "tag_name": tag,
            "html_url": f"https://github.com/{self.repo}/releases/tag/{tag}",
            "published_at": "",
            "body": body,
            "assets": assets,
        }

    async def _fetch_latest_release_json(self) -> dict[str, Any]:
        if self._fetch_release_fn is not None:
            result = self._fetch_release_fn()
            return await result if asyncio.iscoroutine(result) else result
        url = f"https://api.github.com/repos/{self.repo}/releases/latest"
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"GameDevHarness/{self.current_version}",
        }
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, trust_env=True) as client:
            response = await client.get(url, headers=headers)
            if response.status_code == 404:
                return {}
            if response.status_code in {403, 429}:
                return await self._fetch_latest_via_web_fallback(client)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("GitHub 返回了无法识别的版本信息。")
            return data

    async def check(self) -> dict[str, Any]:
        data = await self._fetch_latest_release_json()
        can_update, reason = can_self_update()
        releases_url = f"https://github.com/{self.repo}/releases"
        if not data:
            info = {
                "current_version": self.current_version,
                "latest_version": self.current_version,
                "tag": "",
                "has_update": False,
                "can_self_update": can_update,
                "self_update_reason": reason,
                "release_url": releases_url,
                "published_at": "",
                "notes": "",
                "summary": [],
                "asset_name": "",
                "asset_size": 0,
                "download_url": "",
                "no_releases": True,
            }
            self._latest_info = info
            return info

        tag = str(data.get("tag_name") or "").strip()
        latest_version = tag.lstrip("vV") or self.current_version
        asset = select_windows_asset(data.get("assets") or [])
        download_url = str(asset["browser_download_url"]).strip() if asset else ""
        if download_url:
            download_url = validate_download_url(download_url)
        has_update = is_newer_version(latest_version, self.current_version)
        if has_update and not download_url:
            can_update = False
            reason = "该版本未附带 Windows 压缩包，请前往 Releases 页面查看。"

        notes = str(data.get("body") or "").strip()[:3000]
        info = {
            "current_version": self.current_version,
            "latest_version": latest_version,
            "tag": tag,
            "has_update": has_update,
            "can_self_update": can_update,
            "self_update_reason": reason,
            "release_url": str(data.get("html_url") or releases_url),
            "published_at": str(data.get("published_at") or ""),
            "notes": notes,
            "summary": summarize_release_notes(notes),
            "asset_name": str(asset.get("name") or "") if asset else "",
            "asset_size": int(asset.get("size") or 0) if asset else 0,
            "download_url": download_url,
            "no_releases": False,
        }
        self._latest_info = info
        return info

    async def start_download(self, *, active_runs: int = 0) -> dict[str, Any]:
        if active_runs > 0:
            raise ValueError("当前有会话任务正在运行，请等待任务结束后再下载更新。")
        if self._task and not self._task.done():
            return self.status()
        can_update, reason = can_self_update()
        if not can_update:
            raise ValueError(reason)
        install_dir = Path(sys.executable).resolve().parent
        _check_install_dir_writable(install_dir)

        info = self._latest_info or await self.check()
        if not info.get("has_update"):
            raise ValueError("当前已是最新版本。")
        download_url = validate_download_url(str(info.get("download_url") or ""))
        version = str(info.get("latest_version") or "")
        total = int(info.get("asset_size") or 0)

        self._state = {
            "state": "downloading",
            "version": version,
            "downloaded_bytes": 0,
            "total_bytes": total,
            "percent": 0,
            "message": f"正在下载 v{version}…",
        }
        self._task = asyncio.create_task(self._download_and_stage(download_url, version, total))
        return self.status()

    async def _download_and_stage(self, download_url: str, version: str, expected_total: int) -> None:
        temp_root = Path(tempfile.mkdtemp(prefix=f"gamedevharness-update-{version}-"))
        zip_path = temp_root / "release.zip"
        try:
            def on_progress(downloaded: int, total: int) -> None:
                effective_total = total or expected_total
                pct = min(99, int(downloaded * 100 / effective_total)) if effective_total > 0 else 0
                self._state = {
                    "state": "downloading",
                    "version": version,
                    "downloaded_bytes": downloaded,
                    "total_bytes": effective_total,
                    "percent": pct,
                    "message": f"正在下载 v{version}…",
                }

            if self._download_file_fn is not None:
                result = self._download_file_fn(download_url, zip_path, on_progress)
                if asyncio.iscoroutine(result):
                    await result
            else:
                headers = {"User-Agent": f"GameDevHarness/{self.current_version}"}
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(connect=20.0, read=60.0, write=20.0, pool=20.0),
                    follow_redirects=True,
                    trust_env=True,
                ) as client:
                    async with client.stream("GET", download_url, headers=headers) as response:
                        validate_download_url(str(response.url))
                        response.raise_for_status()
                        total = int(response.headers.get("content-length") or expected_total or 0)
                        downloaded = 0
                        with zip_path.open("wb") as stream:
                            async for chunk in response.aiter_bytes(chunk_size=131072):
                                stream.write(chunk)
                                downloaded += len(chunk)
                                on_progress(downloaded, total)

            self._state = {
                "state": "extracting",
                "version": version,
                "downloaded_bytes": zip_path.stat().st_size,
                "total_bytes": zip_path.stat().st_size,
                "percent": 99,
                "message": "正在解压并校验更新包…",
            }
            payload_dir = await asyncio.to_thread(safe_extract_zip, zip_path, temp_root / "extracted")
            self._temp_root = temp_root
            self._payload_dir = payload_dir
            self._state = {
                "state": "ready_to_restart",
                "version": version,
                "downloaded_bytes": zip_path.stat().st_size,
                "total_bytes": zip_path.stat().st_size,
                "percent": 100,
                "message": f"v{version} 已准备就绪，点击「立即重启并更新」即可完成升级。",
            }
        except Exception as exc:
            self._state = {
                "state": "error",
                "version": version,
                "downloaded_bytes": 0,
                "total_bytes": expected_total,
                "percent": 0,
                "message": f"更新失败：{exc}",
            }

    def apply_and_schedule_exit(
        self,
        *,
        active_runs: int = 0,
        exit_fn: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        if active_runs > 0:
            raise ValueError("当前有会话任务正在运行，请等待任务结束后再重启更新。")
        can_update, reason = can_self_update()
        if not can_update:
            raise ValueError(reason)
        if self._state.get("state") != "ready_to_restart" or self._payload_dir is None or self._temp_root is None:
            raise ValueError("更新包尚未准备就绪，请先下载更新。")
        new_exe = _payload_executable(self._payload_dir)
        if new_exe is None:
            raise ValueError("临时更新包已失效，请重新下载。")

        current_exe = Path(sys.executable).resolve()
        install_dir = current_exe.parent
        _check_install_dir_writable(install_dir)

        plan_path = self._temp_root / "update_plan.json"
        script_path = self._temp_root / "apply_update.ps1"
        plan = {
            "old_pid": os.getpid(),
            "install_dir": str(install_dir),
            "payload_dir": str(self._payload_dir),
            "temp_root": str(self._temp_root),
            "log_file": str(self.storage_root / "update.log"),
            "new_exe_name": new_exe.name,
            "old_exe_name": current_exe.name,
            "skip_launch": False,
        }
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        script_path.write_text(_apply_script_source(), encoding="utf-8-sig")

        # Note: NEVER combine DETACHED_PROCESS with powershell.exe on Windows — PowerShell 5.1
        # silently exits with rc=0 without running the script when detached from a console.
        flags = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        ps_exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        ps_bin = str(ps_exe) if ps_exe.is_file() else "powershell.exe"
        subprocess.Popen(
            [
                ps_bin,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-WindowStyle",
                "Hidden",
                "-File",
                str(script_path),
                "-PlanPath",
                str(plan_path),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
        )
        self._state = {
            **self._state,
            "state": "applying",
            "message": f"正在重启并安装 v{self._state.get('version', '')}…",
        }
        if exit_fn is not None:
            exit_fn()
        else:
            threading.Timer(0.35, lambda: os._exit(0)).start()
        return self.status()
