import asyncio
import ipaddress
import json
import math
import socket
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

MAX_MEDIA_REDIRECTS = 3
_REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}


def _is_public_ip(ip_text: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_text)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return bool(addr.is_global and not addr.is_multicast)


async def validate_public_media_url(url: str) -> str:
    """校验媒体下载 URL 为公网 HTTP/HTTPS 地址，防止 SSRF 访问内网或云元数据服务。"""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("媒体下载地址不能为空")
    parsed = urlsplit(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError("媒体下载地址仅支持 HTTP/HTTPS 协议")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("媒体下载地址缺少有效主机名")
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("拒绝访问本地或内网媒体地址")

    port = parsed.port or (443 if scheme == "https" else 80)
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"无法解析媒体主机名：{host}") from exc

    resolved_ips = {info[4][0] for info in infos if info and info[4]}
    if not resolved_ips:
        raise ValueError(f"无法解析媒体主机名：{host}")
    for ip_text in resolved_ips:
        if not _is_public_ip(ip_text):
            raise ValueError("拒绝访问非公网媒体地址")
    return cleaned


def format_exception_detail(exc: BaseException) -> str:
    msg = str(exc).strip()
    name = type(exc).__name__
    return f"{name}: {msg}" if msg else name


def detect_image_format(body: bytes) -> tuple[str, str]:
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if body.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if len(body) >= 12 and body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "webp", "image/webp"
    raise ValueError("无法识别的图片格式，仅支持 PNG / JPEG / WebP")


@asynccontextmanager
async def _borrow_http_client(
    http_client: httpx.AsyncClient | None,
    *,
    http_timeout: httpx.Timeout,
):
    if http_client is not None:
        yield http_client
        return
    async with httpx.AsyncClient(timeout=http_timeout, follow_redirects=False) as client:
        yield client


async def download_public_media(
    url: str,
    *,
    max_bytes: int = 200 * 1024 * 1024,
    timeout_seconds: float = 120.0,
    retries: int = 3,
    http_client: httpx.AsyncClient | None = None,
) -> bytes:
    last_exc: Exception | None = None
    attempts = max(1, retries)
    http_timeout = httpx.Timeout(connect=15.0, read=min(45.0, timeout_seconds), write=30.0, pool=15.0)
    for attempt in range(1, attempts + 1):
        try:
            async with (
                asyncio.timeout(timeout_seconds),
                _borrow_http_client(http_client, http_timeout=http_timeout) as client,
            ):
                current_url = url
                for hop in range(MAX_MEDIA_REDIRECTS + 1):
                    current_url = await validate_public_media_url(current_url)
                    async with client.stream("GET", current_url, timeout=http_timeout) as response:
                        if response.status_code in _REDIRECT_STATUS_CODES:
                            location = (response.headers.get("location") or "").strip()
                            if not location or hop >= MAX_MEDIA_REDIRECTS:
                                raise ValueError("媒体下载地址重定向次数过多或缺少跳转目标")
                            current_url = urljoin(current_url, location)
                            continue
                        if not 200 <= response.status_code < 300:
                            raise ValueError(f"媒体下载失败（HTTP {response.status_code}）")
                        buf = bytearray()
                        async for chunk in response.aiter_bytes():
                            buf.extend(chunk)
                            if len(buf) > max_bytes:
                                raise ValueError("媒体文件超出大小限制")
                        if not buf:
                            raise ValueError("下载到的媒体文件为空")
                        return bytes(buf)
                raise ValueError("媒体下载地址重定向次数过多")
        except (TimeoutError, httpx.TransportError) as exc:
            last_exc = exc
            if attempt >= attempts:
                raise
            await asyncio.sleep(min(4.0, 1.0 * attempt))
    assert last_exc is not None
    raise last_exc


async def download_to_file(
    url: str,
    dest: Path,
    *,
    max_bytes: int = 500 * 1024 * 1024,
    timeout_seconds: float = 180.0,
    retries: int = 3,
    http_client: httpx.AsyncClient | None = None,
) -> int:
    last_exc: Exception | None = None
    attempts = max(1, retries)
    http_timeout = httpx.Timeout(connect=15.0, read=min(45.0, timeout_seconds), write=30.0, pool=15.0)
    for attempt in range(1, attempts + 1):
        try:
            async with (
                asyncio.timeout(timeout_seconds),
                _borrow_http_client(http_client, http_timeout=http_timeout) as client,
            ):
                current_url = url
                for hop in range(MAX_MEDIA_REDIRECTS + 1):
                    current_url = await validate_public_media_url(current_url)
                    async with client.stream("GET", current_url, timeout=http_timeout) as response:
                        if response.status_code in _REDIRECT_STATUS_CODES:
                            location = (response.headers.get("location") or "").strip()
                            if not location or hop >= MAX_MEDIA_REDIRECTS:
                                raise ValueError("媒体下载地址重定向次数过多或缺少跳转目标")
                            current_url = urljoin(current_url, location)
                            continue
                        if not 200 <= response.status_code < 300:
                            raise ValueError(f"媒体下载失败（HTTP {response.status_code}）")
                        total = 0
                        with dest.open("wb") as handle:
                            async for chunk in response.aiter_bytes():
                                total += len(chunk)
                                if total > max_bytes:
                                    raise ValueError("媒体文件超出大小限制")
                                handle.write(chunk)
                        if total == 0:
                            raise ValueError("下载到的媒体文件为空")
                        return total
                raise ValueError("媒体下载地址重定向次数过多")
        except (TimeoutError, httpx.TransportError) as exc:
            last_exc = exc
            await asyncio.to_thread(dest.unlink, missing_ok=True)
            if attempt >= attempts:
                raise
            await asyncio.sleep(min(4.0, 1.0 * attempt))
    assert last_exc is not None
    raise last_exc


def _probe_video_duration_sync(path: Path, ffprobe_path: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [
            ffprobe_path,
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm",
            "-show_entries",
            "format=duration:stream=codec_type,duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        timeout=30.0,
        check=False,
    )


async def probe_video_duration(path: Path, ffprobe_path: str = "ffprobe") -> float:
    try:
        completed = await asyncio.to_thread(_probe_video_duration_sync, path, ffprobe_path)
    except subprocess.TimeoutExpired:
        raise ValueError("ffprobe 校验超时") from None
    except FileNotFoundError:
        raise ValueError(f"未找到 ffprobe 可执行文件（{ffprobe_path}）") from None

    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="ignore")[:300]
        raise ValueError(f"视频文件元数据校验失败：{detail}")

    metadata = json.loads(completed.stdout.decode("utf-8"))
    streams = [s for s in metadata.get("streams", []) if s.get("codec_type") == "video"]
    if not streams:
        raise ValueError("视频文件缺少有效视频轨")

    candidates = [metadata.get("format", {}).get("duration"), *(s.get("duration") for s in streams)]
    for item in candidates:
        try:
            seconds = float(item)
        except (TypeError, ValueError):
            continue
        if math.isfinite(seconds) and seconds > 0:
            return round(seconds, 2)
    raise ValueError("无法解析有效的视频时长")
