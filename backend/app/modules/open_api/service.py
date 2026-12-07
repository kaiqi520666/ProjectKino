import asyncio
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import structlog
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.modules.catalog.models import AiModel
from app.modules.credits.models import CreditReservation
from app.modules.jobs.error_sanitizer import sanitize_user_job_error
from app.modules.jobs.models import Job
from app.modules.jobs.service import ACTIVE_JOB_STATUSES
from app.modules.open_api.models import ApiKey
from app.modules.open_api.schemas import (
    ApiKeyOut,
    ApiTaskRecordOut,
    OpenAiImageGenerateRequest,
    OpenAiVideoCreateRequest,
)
from app.modules.storage.media import validate_public_media_url
from app.modules.storage.oss import OssStorage, try_load_storage

logger = structlog.get_logger(__name__)

API_KEY_PREFIX = "sk-fd-"
API_JOB_TYPES = ("api_image", "api_video")
MAX_REFERENCE_URL_LENGTH = 2048
REFERENCE_URL_DNS_TIMEOUT_SECONDS = 3.0

_PIXEL_SIZE_TO_RATIO: dict[str, str] = {
    "1024x1024": "1:1",
    "512x512": "1:1",
    "2048x2048": "1:1",
    "3840x2160": "16:9",
    "1792x1024": "16:9",
    "1920x1080": "16:9",
    "1280x720": "16:9",
    "854x480": "16:9",
    "2160x3840": "9:16",
    "1024x1792": "9:16",
    "1080x1920": "9:16",
    "720x1280": "9:16",
    "480x854": "9:16",
    "1536x1024": "3:2",
    "1024x1536": "2:3",
    "1024x768": "4:3",
    "768x1024": "3:4",
    "1280x1024": "5:4",
    "1024x1280": "4:5",
    "2560x1080": "21:9",
    "1080x2560": "9:21",
}

_PIXEL_SIZE_TO_VIDEO_RESOLUTION: dict[str, str] = {
    "3840x2160": "4k",
    "2160x3840": "4k",
    "1920x1080": "1080p",
    "1080x1920": "1080p",
    "1280x720": "720p",
    "720x1280": "720p",
    "854x480": "480p",
    "480x854": "480p",
}

_QUALITY_TO_TIER: dict[str, str] = {
    "web": "web",
    "1k": "1k",
    "2k": "2k",
    "4k": "4k",
    "low": "1k",
    "standard": "1k",
    "medium": "2k",
    "hd": "2k",
    "high": "4k",
}


def generate_api_key() -> tuple[str, str]:
    raw = f"{API_KEY_PREFIX}{secrets.token_hex(20)}"
    return raw, make_key_preview(raw)


def make_key_preview(raw_key: str) -> str:
    if len(raw_key) <= 16:
        return raw_key
    return f"{raw_key[:10]}...{raw_key[-4:]}"


def format_task_id(job_type: str, job_id: UUID) -> str:
    prefix = "img" if job_type == "api_image" else "vid"
    return f"{prefix}_{job_id}"


def parse_task_id(raw_id: str, *, expected_prefix: str) -> UUID:
    cleaned = (raw_id or "").strip()
    candidate = cleaned
    if cleaned.startswith(f"{expected_prefix}_"):
        candidate = cleaned[len(expected_prefix) + 1 :]
    elif "_" in cleaned:
        raise AppError(404, "task_not_found", "任务不存在")
    try:
        return UUID(candidate)
    except ValueError:
        raise AppError(404, "task_not_found", "任务不存在") from None


def serialize_api_key(row: ApiKey) -> ApiKeyOut:
    return ApiKeyOut(
        id=row.id,
        name=row.name,
        api_key=row.api_key,
        key_preview=row.key_preview,
        status="disabled" if row.status == "disabled" else "active",
        request_count=int(row.request_count or 0),
        last_used_at=row.last_used_at,
        last_used_ip=row.last_used_ip,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def list_user_api_keys(session: AsyncSession, *, user_id: int) -> list[ApiKey]:
    return list(
        await session.scalars(
            select(ApiKey)
            .where(ApiKey.user_id == user_id)
            .order_by(desc(ApiKey.created_at), desc(ApiKey.id))
        )
    )


async def create_user_api_key(
    session: AsyncSession,
    *,
    user_id: int,
    name: str,
    max_keys: int = 10,
) -> ApiKey:
    existing_count = int(
        await session.scalar(
            select(func.count()).select_from(ApiKey).where(ApiKey.user_id == user_id)
        )
        or 0
    )
    if existing_count >= max_keys:
        raise AppError(
            400,
            "api_key_limit_reached",
            f"最多可创建 {max_keys} 个 API 密钥，请先删除不需要的密钥",
        )

    raw_key, preview = generate_api_key()
    row = ApiKey(
        user_id=user_id,
        name=name.strip(),
        api_key=raw_key,
        key_preview=preview,
        status="active",
        request_count=0,
    )
    session.add(row)
    await session.flush()
    return row


async def update_user_api_key(
    session: AsyncSession,
    *,
    user_id: int,
    key_id: UUID,
    name: str | None = None,
    status: str | None = None,
) -> ApiKey:
    row = await session.scalar(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user_id)
    )
    if row is None:
        raise AppError(404, "api_key_not_found", "API 密钥不存在")
    if name is not None:
        row.name = name.strip()
    if status is not None:
        row.status = status
    await session.flush()
    return row


async def delete_user_api_key(
    session: AsyncSession,
    *,
    user_id: int,
    key_id: UUID,
) -> None:
    row = await session.scalar(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user_id)
    )
    if row is None:
        raise AppError(404, "api_key_not_found", "API 密钥不存在")
    await session.delete(row)
    await session.flush()


async def validate_external_reference_urls(
    urls: list[str],
    *,
    label: str,
    param_name: str,
    validator: Callable[[str], Awaitable[str]] | None = None,
    dns_timeout_seconds: float = REFERENCE_URL_DNS_TIMEOUT_SECONDS,
) -> list[str]:
    url_validator = validator or validate_public_media_url
    cleaned_urls: list[str] = []
    for raw in urls:
        cleaned = (raw or "").strip()
        if not cleaned:
            continue
        if len(cleaned) > MAX_REFERENCE_URL_LENGTH:
            raise AppError(
                400,
                "invalid_reference_url",
                f"{label} URL 长度不能超过 {MAX_REFERENCE_URL_LENGTH} 字符",
                details={"param": param_name},
            )
        parsed = urlsplit(cleaned)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            raise AppError(
                400,
                "invalid_reference_url",
                f"{label}仅支持公网 http:// 或 https:// 链接",
                details={"param": param_name},
            )
        try:
            async with asyncio.timeout(dns_timeout_seconds):
                validated = await url_validator(cleaned)
        except TimeoutError:
            raise AppError(
                400,
                "reference_url_dns_timeout",
                f"{label}域名解析超时，请检查链接可访问性",
                details={"param": param_name},
            ) from None
        except ValueError as exc:
            raise AppError(
                400,
                "invalid_reference_url",
                f"{label}地址不可用：{exc}",
                details={"param": param_name},
            ) from None
        cleaned_urls.append(validated)
    return cleaned_urls


def normalize_image_request_params(
    body: OpenAiImageGenerateRequest,
    *,
    default_tier: str = "1k",
) -> tuple[str, str, list[str]]:
    if body.n != 1:
        raise AppError(
            400,
            "invalid_n",
            "当前仅支持单次生成 1 张图片（n 必须为 1）",
            details={"param": "n"},
        )
    if (body.response_format or "url").strip().lower() != "url":
        raise AppError(
            400,
            "invalid_response_format",
            "当前仅支持 response_format='url'",
            details={"param": "response_format"},
        )

    raw_ratio = (body.ratio or "").strip()
    if not raw_ratio and body.size:
        size_clean = body.size.strip().lower()
        raw_ratio = _PIXEL_SIZE_TO_RATIO.get(size_clean, body.size.strip())
    ratio = raw_ratio or "16:9"

    tier_source = (body.tier or "").strip().lower()
    if tier_source:
        tier = tier_source
    elif body.quality:
        q_clean = body.quality.strip().lower()
        tier = _QUALITY_TO_TIER.get(q_clean, q_clean)
    else:
        tier = (default_tier or "1k").strip().lower()

    refs: list[str] = []
    if body.images:
        refs.extend(body.images)
    if body.reference_images:
        refs.extend(body.reference_images)
    if isinstance(body.image, str) and body.image.strip():
        refs.append(body.image)
    elif isinstance(body.image, list):
        refs.extend(body.image)
    return ratio, tier, [item.strip() for item in refs if isinstance(item, str) and item.strip()]


def normalize_video_request_params(
    body: OpenAiVideoCreateRequest,
    *,
    default_resolution: str = "720p",
    default_ratio: str = "16:9",
) -> tuple[str, str, int | None, list[str], list[str], list[str]]:
    size_clean = (body.size or "").strip().lower()

    raw_ratio = (body.ratio or "").strip()
    if not raw_ratio and size_clean:
        raw_ratio = _PIXEL_SIZE_TO_RATIO.get(size_clean, body.size.strip() if body.size else "")
    ratio = raw_ratio or default_ratio

    raw_resolution = (body.resolution or "").strip().lower()
    if not raw_resolution and size_clean:
        raw_resolution = _PIXEL_SIZE_TO_VIDEO_RESOLUTION.get(size_clean, "")
    resolution = raw_resolution or default_resolution

    duration = body.duration if body.duration is not None else body.seconds

    ref_images: list[str] = [
        item.strip() for item in (body.reference_images or []) if isinstance(item, str) and item.strip()
    ]
    ref_videos: list[str] = [
        item.strip() for item in (body.reference_videos or []) if isinstance(item, str) and item.strip()
    ]
    ref_audios: list[str] = [
        item.strip() for item in (body.reference_audios or []) if isinstance(item, str) and item.strip()
    ]
    for item in body.media or []:
        url = item.url.strip()
        if not url:
            continue
        if item.type in ("reference_image", "image"):
            ref_images.append(url)
        elif item.type in ("reference_video", "video"):
            ref_videos.append(url)
        elif item.type in ("reference_audio", "audio"):
            ref_audios.append(url)

    return ratio, resolution, duration, ref_images, ref_videos, ref_audios


async def check_user_api_inflight_limit(
    session: AsyncSession,
    *,
    user_id: int,
    job_type: str,
    limit: int,
) -> None:
    if limit <= 0:
        return
    active_count = int(
        await session.scalar(
            select(func.count())
            .select_from(Job)
            .where(
                Job.user_id == user_id,
                Job.job_type == job_type,
                Job.status.in_(ACTIVE_JOB_STATUSES),
            )
        )
        or 0
    )
    if active_count >= limit:
        label = "图片" if job_type == "api_image" else "视频"
        retry_after = "5" if job_type == "api_image" else "20"
        raise AppError(
            429,
            "api_concurrency_limit_exceeded",
            f"当前同时进行中的 API {label}任务已达上限（{limit} 个），请等待部分任务完成后再提交",
            headers={"Retry-After": retry_after},
        )


def _map_external_status(internal_status: str) -> str:
    if internal_status == "queued":
        return "queued"
    if internal_status in ("running", "polling"):
        return "in_progress"
    if internal_status == "succeeded":
        return "completed"
    return "failed"


def _is_media_expired(job: Job, *, now: datetime | None = None) -> bool:
    current = now or datetime.now(UTC)
    if job.media_cleaned_at is not None:
        return True
    if job.media_expires_at is not None and job.media_expires_at <= current:
        return True
    return False


def _build_external_job_error(job: Job) -> dict[str, str] | None:
    domain = "图片" if job.job_type == "api_image" else "视频"
    if job.status == "review":
        return {
            "code": "pending_manual_review",
            "message": f"{domain}生成状态待平台核对，核实未生成后将自动退还冻结积分",
        }
    if job.status == "failed":
        sanitized = sanitize_user_job_error(
            job.error_code,
            job.error_message,
            job_type=job.job_type,
        )
        return {
            "code": job.error_code or "generation_failed",
            "message": sanitized or f"{domain}生成失败，请稍后重试",
        }
    return None


def _build_usage_dict(reservation: CreditReservation | None) -> dict[str, str] | None:
    if reservation is None:
        return None
    if reservation.status == "settled":
        paid = reservation.consumed if reservation.consumed is not None else reservation.amount
        return {"credits": str(paid)}
    if reservation.status == "released":
        return {"credits": "0.0000"}
    return None


def serialize_openai_image_task(
    job: Job,
    *,
    reservation: CreditReservation | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    payload_in = job.input_payload if isinstance(job.input_payload, dict) else {}
    result = job.result_payload if isinstance(job.result_payload, dict) else {}
    ext_status = _map_external_status(job.status)
    expired = _is_media_expired(job, now=now)
    created_ts = int((job.created_at or datetime.now(UTC)).timestamp())

    body: dict[str, Any] = {
        "id": format_task_id("api_image", job.id),
        "object": "image.task",
        "model": str(payload_in.get("modelId") or result.get("modelId") or ""),
        "status": ext_status,
        "progress": int(job.progress or 0),
        "created": created_ts,
        "poll_interval": 5,
    }
    if job.finished_at is not None and ext_status in ("completed", "failed"):
        body["completed_at"] = int(job.finished_at.timestamp())
    if ext_status == "completed":
        image_url = result.get("imageUrl") if not expired else None
        body["expires_at"] = job.media_expires_at.isoformat() if job.media_expires_at else None
        body["expired"] = expired
        body["data"] = [{"url": image_url}] if isinstance(image_url, str) and image_url else []
    err = _build_external_job_error(job)
    if err is not None:
        body["error"] = err
    usage = _build_usage_dict(reservation)
    if usage is not None:
        body["usage"] = usage
    return body


def serialize_openai_video_task(
    job: Job,
    *,
    reservation: CreditReservation | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    payload_in = job.input_payload if isinstance(job.input_payload, dict) else {}
    result = job.result_payload if isinstance(job.result_payload, dict) else {}
    ext_status = _map_external_status(job.status)
    expired = _is_media_expired(job, now=now)
    created_ts = int((job.created_at or datetime.now(UTC)).timestamp())

    body: dict[str, Any] = {
        "id": format_task_id("api_video", job.id),
        "object": "video",
        "model": str(payload_in.get("modelId") or result.get("modelId") or ""),
        "status": ext_status,
        "progress": int(job.progress or 0),
        "created_at": created_ts,
        "seconds": payload_in.get("durationSeconds"),
        "resolution": str(payload_in.get("resolution") or result.get("resolution") or ""),
        "ratio": str(payload_in.get("ratio") or result.get("ratio") or ""),
        "poll_interval": 20,
    }
    if job.finished_at is not None and ext_status in ("completed", "failed"):
        body["completed_at"] = int(job.finished_at.timestamp())
    if ext_status == "completed":
        video_url = result.get("videoUrl") if not expired else None
        body["expires_at"] = job.media_expires_at.isoformat() if job.media_expires_at else None
        body["expired"] = expired
        body["video_url"] = video_url if isinstance(video_url, str) and video_url else None
        if result.get("duration") is not None:
            body["duration"] = result.get("duration")
    err = _build_external_job_error(job)
    if err is not None:
        body["error"] = err
    usage = _build_usage_dict(reservation)
    if usage is not None:
        body["usage"] = usage
    return body


async def list_user_api_tasks(
    session: AsyncSession,
    *,
    user_id: int,
    job_type: str | None = None,
    status: str | None = None,
    api_key_id: UUID | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[ApiTaskRecordOut], int]:
    conditions: list[Any] = [
        Job.user_id == user_id,
        Job.job_type.in_(API_JOB_TYPES),
    ]
    if job_type in API_JOB_TYPES:
        conditions.append(Job.job_type == job_type)
    if status in ("queued", "running", "polling", "succeeded", "failed", "review"):
        conditions.append(Job.status == status)
    if api_key_id is not None:
        conditions.append(Job.api_key_id == api_key_id)

    total = int(
        await session.scalar(select(func.count()).select_from(Job).where(*conditions)) or 0
    )
    if total == 0:
        return [], 0

    rows = list(
        await session.scalars(
            select(Job)
            .where(*conditions)
            .order_by(desc(Job.created_at), desc(Job.id))
            .limit(max(1, min(limit, 100)))
            .offset(max(0, offset))
        )
    )
    job_ids = [row.id for row in rows]
    res_map: dict[UUID, CreditReservation] = {}
    if job_ids:
        for res in await session.scalars(
            select(CreditReservation).where(CreditReservation.business_id.in_(job_ids))
        ):
            res_map[res.business_id] = res

    model_ids = {
        str((row.input_payload or {}).get("modelId") or "").strip()
        for row in rows
        if (row.input_payload or {}).get("modelId")
    }
    model_names: dict[str, str] = {}
    if model_ids:
        for mid, display_name in (
            await session.execute(
                select(AiModel.id, AiModel.display_name).where(AiModel.id.in_(model_ids))
            )
        ).all():
            model_names[mid] = display_name

    now = datetime.now(UTC)
    items: list[ApiTaskRecordOut] = []
    for row in rows:
        payload_in = row.input_payload if isinstance(row.input_payload, dict) else {}
        result = row.result_payload if isinstance(row.result_payload, dict) else {}
        res = res_map.get(row.id)
        model_id = str(payload_in.get("modelId") or result.get("modelId") or "")
        expired = _is_media_expired(row, now=now)

        if row.job_type == "api_image":
            tier = str(payload_in.get("tier") or "").upper()
            ratio = str(payload_in.get("ratio") or "")
            spec_summary = " · ".join(p for p in (tier, ratio) if p)
            media_url = result.get("imageUrl") if row.status == "succeeded" and not expired else None
        else:
            resolution = str(payload_in.get("resolution") or "")
            ratio = str(payload_in.get("ratio") or "")
            dur = payload_in.get("durationSeconds")
            dur_str = f"{dur}s" if dur else ""
            spec_summary = " · ".join(p for p in (resolution, ratio, dur_str) if p)
            media_url = result.get("videoUrl") if row.status == "succeeded" and not expired else None

        credits_amount: Decimal | None = None
        if res is not None:
            if res.status == "settled":
                credits_amount = res.consumed if res.consumed is not None else res.amount
            elif res.status == "frozen":
                credits_amount = res.amount
            else:
                credits_amount = Decimal("0.0000")

        sanitized_err = (
            "待平台核对，核实后将自动结算或退还积分"
            if row.status == "review"
            else sanitize_user_job_error(row.error_code, row.error_message, job_type=row.job_type)
        )

        items.append(
            ApiTaskRecordOut(
                id=row.id,
                task_id=format_task_id(row.job_type, row.id),
                job_type="api_video" if row.job_type == "api_video" else "api_image",
                status=row.status,
                progress=int(row.progress or 0),
                api_key_id=row.api_key_id,
                api_key_name=str(payload_in.get("apiKeyName") or "已删除密钥"),
                model_id=model_id,
                model_name=model_names.get(model_id),
                prompt=str(payload_in.get("prompt") or "")[:300],
                spec_summary=spec_summary,
                credits_amount=credits_amount,
                reservation_status=res.status if res else None,
                media_url=media_url if isinstance(media_url, str) and media_url else None,
                media_expires_at=row.media_expires_at,
                media_expired=expired if row.status == "succeeded" else False,
                error_code=row.error_code,
                error_message=sanitized_err,
                created_at=row.created_at,
                started_at=row.started_at,
                finished_at=row.finished_at,
            )
        )

    return items, total


async def cleanup_expired_api_media_once(
    *,
    sessions: async_sessionmaker[AsyncSession],
    storage_loader: Callable[[AsyncSession], Awaitable[OssStorage | None]] = try_load_storage,
    now: datetime | None = None,
    batch_size: int = 200,
) -> dict[str, int]:
    """清理超过 24 小时的外部 API 临时 OSS 媒体文件，仅删除 api-temp 前缀对象。"""
    current = now or datetime.now(UTC)
    counts = {"checked": 0, "deleted_objects": 0, "marked_jobs": 0}

    async with sessions() as session:
        due_jobs = list(
            await session.scalars(
                select(Job)
                .where(
                    Job.job_type.in_(API_JOB_TYPES),
                    Job.media_expires_at.is_not(None),
                    Job.media_expires_at <= current,
                    Job.media_cleaned_at.is_(None),
                )
                .order_by(Job.media_expires_at)
                .limit(max(1, min(batch_size, 500)))
            )
        )
        counts["checked"] = len(due_jobs)
        if not due_jobs:
            return counts

        storage = await storage_loader(session)
        if storage is None:
            logger.warning("api_media_cleanup_skipped_oss_unavailable", due_count=len(due_jobs))
            return counts

        keys_to_delete: list[str] = []
        prefix = storage.api_temp_prefix
        for job in due_jobs:
            res = job.result_payload if isinstance(job.result_payload, dict) else {}
            for field in ("imageKey", "videoKey"):
                key = res.get(field)
                if isinstance(key, str) and key.startswith(prefix):
                    keys_to_delete.append(key)

        if keys_to_delete:
            deleted = await asyncio.to_thread(
                storage.delete_objects,
                keys_to_delete,
                required_prefix=prefix,
            )
            counts["deleted_objects"] = deleted

        for job in due_jobs:
            job.media_cleaned_at = current
            counts["marked_jobs"] += 1
        await session.commit()

    if counts["marked_jobs"] > 0:
        logger.info("api_media_cleanup_completed", **counts)
    return counts
