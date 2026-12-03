import asyncio
import ipaddress
import json
import math
import socket
import subprocess
from collections.abc import Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
import structlog

logger = structlog.get_logger(__name__)

MAX_MEDIA_REDIRECTS = 3
_REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}


class IncompleteMediaDownloadError(ValueError):
    """媒体响应未达到声明长度或流被上游提前截断（可重试）。"""


def _parse_content_length(headers: Mapping[str, str]) -> int | None:
    raw = (headers.get("content-length") or headers.get("Content-Length") or "").strip()
    if not raw or not raw.isdigit():
        return None
    val = int(raw)
    return val if val > 0 else None


_RETRYABLE_VIDEO_ERROR_MARKERS = (
    "元数据校验失败",
    "moov atom",
    "invalid data",
    "下载到的媒体文件为空",
    "下载不完整",
    "ffprobe 校验超时",
    "缺少有效视频轨",
    "无法解析有效的视频时长",
    "http 408",
    "http 429",
    "http 5",
)


def is_retryable_video_transfer_error(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, httpx.TransportError, IncompleteMediaDownloadError)):
        return True
    if isinstance(exc, ValueError):
        lowered = str(exc).lower()
        return any(marker in lowered for marker in _RETRYABLE_VIDEO_ERROR_MARKERS)
    return False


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
    timeout_seconds: float = 300.0,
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
                        expected_length = _parse_content_length(response.headers)
                        buf = bytearray()
                        async for chunk in response.aiter_bytes():
                            buf.extend(chunk)
                            if len(buf) > max_bytes:
                                raise ValueError("媒体文件超出大小限制")
                        if not buf:
                            raise ValueError("下载到的媒体文件为空")
                        if expected_length is not None and len(buf) < expected_length:
                            raise IncompleteMediaDownloadError(
                                f"媒体文件下载不完整（预期 {expected_length} 字节，"
                                f"实际仅接收 {len(buf)} 字节）"
                            )
                        return bytes(buf)
                raise ValueError("媒体下载地址重定向次数过多")
        except (TimeoutError, httpx.TransportError, IncompleteMediaDownloadError) as exc:
            last_exc = exc
            logger.warning(
                "media_download_attempt_failed",
                attempt=attempt,
                attempts=attempts,
                exc_type=type(exc).__name__,
                error=str(exc),
                url=url[:200],
            )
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
    timeout_seconds: float = 360.0,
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
                        expected_length = _parse_content_length(response.headers)
                        total = 0
                        with dest.open("wb") as handle:
                            async for chunk in response.aiter_bytes():
                                total += len(chunk)
                                if total > max_bytes:
                                    raise ValueError("媒体文件超出大小限制")
                                handle.write(chunk)
                        if total == 0:
                            raise ValueError("下载到的媒体文件为空")
                        if expected_length is not None and total < expected_length:
                            raise IncompleteMediaDownloadError(
                                f"媒体文件下载不完整（预期 {expected_length} 字节，"
                                f"实际仅接收 {total} 字节）"
                            )
                        return total
                raise ValueError("媒体下载地址重定向次数过多")
        except (TimeoutError, httpx.TransportError, IncompleteMediaDownloadError) as exc:
            last_exc = exc
            logger.warning(
                "media_download_to_file_attempt_failed",
                attempt=attempt,
                attempts=attempts,
                exc_type=type(exc).__name__,
                error=str(exc),
                url=url[:200],
            )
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


async def download_and_probe_video(
    url: str,
    dest: Path,
    *,
    file_downloader: Callable[[str, Path], Awaitable[int]] | None = None,
    duration_prober: Callable[..., Awaitable[float]] = probe_video_duration,
    ffprobe_path: str = "ffprobe",
    http_client: httpx.AsyncClient | None = None,
    attempts: int = 4,
    retry_delay_seconds: float = 2.0,
) -> tuple[int, float]:
    """
    闭环下载并校验视频文件：
    部分上游代理（如 Transfer-Encoding: chunked 且无 Content-Length）在断流时会静默结束响应，
    导致本地 MP4 缺少尾部 moov atom。本函数将「下载 + ffprobe 校验」作为一个整体重试，
    遇到静默截断或瞬态网络错误自动删除半截文件并退避重试。
    """
    total_attempts = max(1, attempts)
    last_exc: Exception | None = None
    for attempt in range(1, total_attempts + 1):
        await asyncio.to_thread(dest.unlink, missing_ok=True)
        try:
            if file_downloader is not None:
                size = await file_downloader(url, dest)
            else:
                size = await download_to_file(
                    url,
                    dest,
                    retries=2,
                    http_client=http_client,
                )
            duration = await duration_prober(dest, ffprobe_path=ffprobe_path)
            return size, duration
        except Exception as exc:
            last_exc = exc
            await asyncio.to_thread(dest.unlink, missing_ok=True)
            if attempt >= total_attempts or not is_retryable_video_transfer_error(exc):
                raise
            logger.warning(
                "video_download_probe_retry",
                attempt=attempt,
                total_attempts=total_attempts,
                error=format_exception_detail(exc),
            )
            if retry_delay_seconds > 0:
                await asyncio.sleep(min(8.0, retry_delay_seconds * attempt))
    assert last_exc is not None
    raise last_exc
