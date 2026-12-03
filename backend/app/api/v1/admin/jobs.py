import asyncio
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.schemas import ApiResponse
from app.db.session import get_session
from app.modules.admin.schemas import (
    AdminJobItemOut,
    AdminJobListOut,
    AdminJobRefundRequest,
    AdminJobRescueMediaRequest,
)
from app.modules.auth.deps import require_admin
from app.modules.auth.models import User
from app.modules.canvas.models import Canvas
from app.modules.canvas.service import patch_canvas_node_media
from app.modules.credits.models import CreditReservation
from app.modules.credits.service import (
    release_media_credits,
    settle_media_credits,
)
from app.modules.jobs.models import Job
from app.modules.media.scene_view_cropper import crop_2x2_scene_views
from app.modules.storage.media import (
    detect_image_format,
    download_and_probe_video,
    download_public_media,
    format_exception_detail,
)
from app.modules.storage.oss import load_storage
from app.modules.studio.models import Project, ProjectAsset, StoryboardClip
from app.modules.studio.service import append_asset_image_history, append_clip_video_history

logger = structlog.get_logger(__name__)
router = APIRouter()


def _apply_admin_job_filters(
    stmt: Any,
    *,
    status: str | None = None,
    job_type: str | None = None,
    user_id: int | None = None,
    q: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
) -> Any:
    if status in ("queued", "running", "polling", "succeeded", "failed", "review"):
        stmt = stmt.where(Job.status == status)
    if job_type and job_type.strip():
        stmt = stmt.where(Job.job_type == job_type.strip())
    if user_id is not None:
        stmt = stmt.where(Job.user_id == user_id)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        matched_user_ids = select(User.id).where(
            or_(User.nickname.ilike(pattern), User.email.ilike(pattern))
        )
        stmt = stmt.where(Job.user_id.in_(matched_user_ids))
    if created_from is not None:
        stmt = stmt.where(Job.created_at >= created_from)
    if created_to is not None:
        stmt = stmt.where(Job.created_at < created_to)
    return stmt

@router.get("/jobs", response_model=ApiResponse[AdminJobListOut])
async def admin_list_jobs(
    status: str | None = Query(default=None),
    job_type: str | None = Query(default=None),
    user_id: int | None = Query(default=None),
    q: str | None = Query(default=None),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminJobListOut]:
    filter_kwargs = {
        "status": status,
        "job_type": job_type,
        "user_id": user_id,
        "q": q,
        "created_from": created_from,
        "created_to": created_to,
    }
    stmt = _apply_admin_job_filters(select(Job), **filter_kwargs)
    count_stmt = _apply_admin_job_filters(select(func.count()).select_from(Job), **filter_kwargs)

    total = int(await session.scalar(count_stmt) or 0)
    review_count = int(
        await session.scalar(select(func.count()).select_from(Job).where(Job.status == "review")) or 0
    )
    jobs = list(
        await session.scalars(
            stmt.order_by(desc(Job.created_at), desc(Job.id)).limit(limit).offset(offset)
        )
    )

    user_ids = {j.user_id for j in jobs}
    project_ids = {j.project_id for j in jobs if j.project_id is not None}
    canvas_ids = {j.canvas_id for j in jobs if j.canvas_id is not None}
    job_ids = [j.id for j in jobs]

    users_map: dict[int, tuple[str, str]] = {}
    if user_ids:
        users_map = {
            uid: (email, nickname)
            for uid, email, nickname in (
                await session.execute(
                    select(User.id, User.email, User.nickname).where(User.id.in_(user_ids))
                )
            ).all()
        }
    projects_map: dict[UUID, str] = {}
    if project_ids:
        projects_map = {
            pid: name
            for pid, name in (
                await session.execute(select(Project.id, Project.name).where(Project.id.in_(project_ids)))
            ).all()
        }
    canvases_map: dict[UUID, str] = {}
    if canvas_ids:
        canvases_map = {
            cid: name
            for cid, name in (
                await session.execute(select(Canvas.id, Canvas.name).where(Canvas.id.in_(canvas_ids)))
            ).all()
        }
    res_map: dict[UUID, CreditReservation] = {}
    if job_ids:
        for res in await session.scalars(
            select(CreditReservation).where(CreditReservation.business_id.in_(job_ids))
        ):
            res_map[res.business_id] = res

    items = []
    for job in jobs:
        res = res_map.get(job.id)
        email, nickname = users_map.get(job.user_id, (f"#{job.user_id}", ""))
        items.append(
            AdminJobItemOut(
                id=job.id,
                user_id=job.user_id,
                user_email=email,
                user_nickname=nickname,
                project_id=job.project_id,
                project_name=projects_map.get(job.project_id) if job.project_id else None,
                canvas_id=job.canvas_id,
                canvas_name=canvases_map.get(job.canvas_id) if job.canvas_id else None,
                job_type=job.job_type,
                target_id=job.target_id,
                status=job.status,
                step_index=job.step_index,
                step_total=job.step_total,
                step_label=job.step_label,
                progress=job.progress,
                provider_task_id=job.provider_task_id,
                input_payload=job.input_payload or {},
                result_payload=job.result_payload,
                error_code=job.error_code,
                error_message=job.error_message,
                usage_summary=job.usage_summary,
                reservation_id=res.id if res else None,
                reservation_amount=res.amount if res else None,
                reservation_status=res.status if res else None,
                created_at=job.created_at,
                started_at=job.started_at,
                finished_at=job.finished_at,
            )
        )
    return ApiResponse(data=AdminJobListOut(items=items, total=total, review_count=review_count))

@router.post("/jobs/{job_id}/refund", response_model=ApiResponse[dict])
async def admin_refund_review_job(
    job_id: UUID,
    body: AdminJobRefundRequest,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    """管理员核实上游未扣费后，一键退还 review/异常媒体任务的冻结积分。"""
    job = await session.scalar(select(Job).where(Job.id == job_id))
    if job is None:
        raise AppError(404, "job_not_found", "任务不存在")
    if job.job_type not in (
        "asset_image",
        "clip_video",
        "canvas_image",
        "canvas_video",
        "api_image",
        "api_video",
    ):
        raise AppError(400, "not_media_job", "仅图片/视频预冻结任务支持退还冻结积分")

    btype = "image" if job.job_type in ("asset_image", "canvas_image", "api_image") else "video"
    res = await session.scalar(
        select(CreditReservation).where(
            CreditReservation.business_type == btype,
            CreditReservation.business_id == job.id,
        )
    )
    if res is None:
        raise AppError(404, "reservation_not_found", "未找到该任务关联的冻结记录")
    if res.status != "frozen":
        raise AppError(409, "reservation_not_frozen", f"该冻结记录当前状态为 {res.status}，无法重复退款")

    await release_media_credits(
        session,
        reservation_id=res.id,
        reason=f"[管理员#{admin.id}] {body.reason.strip()}",
    )
    if job.status in ("review", "running", "polling", "queued"):
        job.status = "failed"
        job.error_code = job.error_code or "admin_refunded"
        job.error_message = f"{body.reason.strip()}（已退还 {res.amount} 积分）"
        job.finished_at = datetime.now(UTC)
        job.lease_token = None
        job.lease_until = None
    await session.commit()
    return ApiResponse(
        data={"jobId": str(job.id), "refundedAmount": str(res.amount), "status": job.status}
    )

@router.post("/jobs/{job_id}/rescue-media", response_model=ApiResponse[dict])
async def admin_rescue_job_media(
    job_id: UUID,
    body: AdminJobRescueMediaRequest,
    request: Request,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    """管理员将上游已生成的图片/视频 URL 转存阿里云 OSS、写回资产/片段并结算冻结积分。"""
    http_client = getattr(getattr(request.app, "state", None), "http", None)
    media_url = body.media_url.strip()
    if not media_url.startswith(("http://", "https://")):
        raise AppError(400, "invalid_media_url", "成片链接必须以 http:// 或 https:// 开头")

    job = await session.scalar(select(Job).where(Job.id == job_id))
    if job is None:
        raise AppError(404, "job_not_found", "任务不存在")
    if job.job_type not in (
        "asset_image",
        "clip_video",
        "canvas_image",
        "canvas_video",
        "api_image",
        "api_video",
    ):
        raise AppError(400, "not_media_job", "仅支持对图片或视频任务补录成片")
    if job.job_type not in ("api_image", "api_video") and not job.target_id:
        raise AppError(400, "target_missing", "任务缺少关联资产、片段或画布节点 ID")

    storage = await load_storage(session)
    public_url = ""
    key = ""
    extra: dict[str, Any] = {}

    if job.job_type == "asset_image":
        target_uuid = UUID(job.target_id)
        asset = await session.scalar(select(ProjectAsset).where(ProjectAsset.id == target_uuid))
        if asset is None:
            raise AppError(404, "asset_not_found", "关联资产不存在")
        input_payload = job.input_payload or {}
        is_scene_views = str(input_payload.get("action") or "").strip() == "scene_views_2x2"
        cropped_views_payload: dict[str, dict[str, Any]] = {}
        scene_crop_detected = False
        try:
            image_bytes = await download_public_media(media_url, http_client=http_client)
            ext, mime_type = detect_image_format(image_bytes)
            key = storage.make_key(job.user_id, "images", f"{job.id}.{ext}")
            await asyncio.to_thread(storage.put_bytes, key, image_bytes, mime_type)
            public_url = storage.public_url(key)
            if is_scene_views:
                crop_result = await asyncio.to_thread(crop_2x2_scene_views, image_bytes)
                scene_crop_detected = crop_result.detected
                if crop_result.detected:
                    async def _upload_tile(vk: str, tile: Any) -> tuple[str, dict[str, Any]]:
                        tile_key = storage.make_key(job.user_id, "images", f"{job.id}_{vk}.png")
                        await asyncio.to_thread(storage.put_bytes, tile_key, tile.png_bytes, "image/png")
                        return vk, {
                            "url": storage.public_url(tile_key),
                            "key": tile_key,
                            "width": tile.width,
                            "height": tile.height,
                        }

                    uploaded_tiles = await asyncio.gather(
                        *(_upload_tile(vk, tile) for vk, tile in crop_result.tiles.items())
                    )
                    cropped_views_payload = dict(uploaded_tiles)
        except Exception as exc:
            raise AppError(
                400, "rescue_download_failed", f"下载或转存图片失败：{format_exception_detail(exc)}"
            ) from None

        if is_scene_views:
            src_url = str(input_payload.get("sourceImageUrl") or asset.image_url or "").strip()
            now_iso = datetime.now(UTC).isoformat()
            model_id_val = str(input_payload.get("modelId") or "")
            tier_val = str(input_payload.get("tier") or "")
            ratio_val = str(input_payload.get("ratio") or "16:9")
            if scene_crop_detected and cropped_views_payload:
                asset.scene_views = {
                    "sourceImageUrl": src_url,
                    "sheetImageUrl": public_url,
                    "sheetImageKey": key,
                    "modelId": model_id_val,
                    "tier": tier_val,
                    "ratio": ratio_val,
                    "status": "ready",
                    "warning": "",
                    "updatedAt": now_iso,
                    "views": cropped_views_payload,
                }
            else:
                prev_sv = dict(asset.scene_views) if isinstance(asset.scene_views, dict) else {}
                asset.scene_views = {
                    **prev_sv,
                    "sourceImageUrl": str(prev_sv.get("sourceImageUrl") or src_url),
                    "sheetImageUrl": public_url,
                    "sheetImageKey": key,
                    "modelId": model_id_val,
                    "tier": tier_val,
                    "ratio": ratio_val,
                    "status": "failed_crop",
                    "warning": "本次未成功生成 2×2 分屏，请重新生成",
                    "updatedAt": now_iso,
                }
            asset.last_job_id = job.id
            extra = {
                "assetId": str(asset.id),
                "action": "scene_views_2x2",
                "sheetImageUrl": public_url,
                "sheetImageKey": key,
                "sceneViewsCount": len(cropped_views_payload),
                "cropDetected": scene_crop_detected,
            }
        else:
            asset.image_key = key
            asset.image_url = public_url
            asset.image_status = "ready"
            asset.last_job_id = job.id
            append_asset_image_history(
                asset,
                url=public_url,
                key=key,
                source="rescue",
                job_id=job.id,
                model_id=str(input_payload.get("modelId") or asset.image_model_id or "") or None,
                tier=str(input_payload.get("tier") or asset.image_tier or "") or None,
                ratio=str(input_payload.get("ratio") or "") or None,
            )
            extra = {"assetId": str(asset.id), "imageUrl": public_url, "imageKey": key}
        btype = "image"
    elif job.job_type == "clip_video":
        target_uuid = UUID(job.target_id)
        clip = await session.scalar(select(StoryboardClip).where(StoryboardClip.id == target_uuid))
        if clip is None:
            raise AppError(404, "clip_not_found", "关联分镜片段不存在")
        try:
            with tempfile.TemporaryDirectory(prefix="framedrama_admin_rescue_") as tmp:
                local_path = Path(tmp) / f"{job.id}.mp4"
                _, duration = await download_and_probe_video(
                    media_url, local_path, http_client=http_client
                )
                key = storage.make_key(job.user_id, "videos", f"{job.id}.mp4")
                await asyncio.to_thread(storage.put_file, key, str(local_path), "video/mp4")
                public_url = storage.public_url(key)
        except Exception as exc:
            raise AppError(
                400, "rescue_download_failed", f"下载校验或转存视频失败：{format_exception_detail(exc)}"
            ) from None

        input_payload = job.input_payload or {}
        clip.video_key = key
        clip.video_url = public_url
        clip.video_status = "ready"
        clip.last_job_id = job.id
        append_clip_video_history(
            clip,
            url=public_url,
            key=key,
            source="rescue",
            job_id=job.id,
            model_id=str(input_payload.get("modelId") or clip.video_model_id or "") or None,
            resolution=str(input_payload.get("resolution") or "") or None,
            ratio=str(input_payload.get("ratio") or "") or None,
            duration=duration,
        )
        extra = {"clipId": str(clip.id), "videoUrl": public_url, "videoKey": key, "duration": duration}
        btype = "video"
    elif job.job_type == "canvas_image":
        if job.canvas_id is None:
            raise AppError(400, "canvas_missing", "任务缺少关联画布 ID")
        try:
            image_bytes = await download_public_media(media_url, http_client=http_client)
            ext, mime_type = detect_image_format(image_bytes)
            key = storage.make_key(job.user_id, "images", f"{job.id}.{ext}")
            await asyncio.to_thread(storage.put_bytes, key, image_bytes, mime_type)
            public_url = storage.public_url(key)
        except Exception as exc:
            raise AppError(
                400, "rescue_download_failed", f"下载或转存图片失败：{format_exception_detail(exc)}"
            ) from None

        model_id = str((job.input_payload or {}).get("modelId") or "canvas-image")
        await patch_canvas_node_media(
            session,
            canvas_id=job.canvas_id,
            node_id=job.target_id,
            media={"url": public_url, "key": key, "name": f"{model_id}.{ext}", "modelId": model_id},
            job_id=job.id,
        )
        extra = {
            "canvasId": str(job.canvas_id),
            "nodeId": job.target_id,
            "imageUrl": public_url,
            "imageKey": key,
            "modelId": model_id,
        }
        btype = "image"
    elif job.job_type == "api_image":
        try:
            image_bytes = await download_public_media(media_url, http_client=http_client)
            ext, mime_type = detect_image_format(image_bytes)
            key = storage.make_api_temp_key(job.user_id, "images", f"{job.id}.{ext}")
            await asyncio.to_thread(storage.put_bytes, key, image_bytes, mime_type)
            public_url = storage.public_url(key)
        except Exception as exc:
            raise AppError(
                400, "rescue_download_failed", f"下载或转存图片失败：{format_exception_detail(exc)}"
            ) from None

        settings = getattr(getattr(request.app, "state", None), "settings", None)
        retention_hours = max(1, int(getattr(settings, "api_media_retention_hours", 24) or 24))
        expires_at = datetime.now(UTC) + timedelta(hours=retention_hours)
        job.media_expires_at = expires_at
        job.media_cleaned_at = None
        input_payload = job.input_payload or {}
        extra = {
            "imageUrl": public_url,
            "imageKey": key,
            "modelId": str(input_payload.get("modelId") or ""),
            "tier": str(input_payload.get("tier") or ""),
            "ratio": str(input_payload.get("ratio") or ""),
            "expiresAt": expires_at.isoformat(),
        }
        btype = "image"
    elif job.job_type == "api_video":
        try:
            with tempfile.TemporaryDirectory(prefix="framedrama_admin_rescue_") as tmp:
                local_path = Path(tmp) / f"{job.id}.mp4"
                _, duration = await download_and_probe_video(
                    media_url, local_path, http_client=http_client
                )
                key = storage.make_api_temp_key(job.user_id, "videos", f"{job.id}.mp4")
                await asyncio.to_thread(storage.put_file, key, str(local_path), "video/mp4")
                public_url = storage.public_url(key)
        except Exception as exc:
            raise AppError(
                400, "rescue_download_failed", f"下载校验或转存视频失败：{format_exception_detail(exc)}"
            ) from None

        settings = getattr(getattr(request.app, "state", None), "settings", None)
        retention_hours = max(1, int(getattr(settings, "api_media_retention_hours", 24) or 24))
        expires_at = datetime.now(UTC) + timedelta(hours=retention_hours)
        job.media_expires_at = expires_at
        job.media_cleaned_at = None
        input_payload = job.input_payload or {}
        extra = {
            "videoUrl": public_url,
            "videoKey": key,
            "duration": duration,
            "modelId": str(input_payload.get("modelId") or ""),
            "resolution": str(input_payload.get("resolution") or ""),
            "ratio": str(input_payload.get("ratio") or ""),
            "expiresAt": expires_at.isoformat(),
        }
        btype = "video"
    else:
        if job.canvas_id is None:
            raise AppError(400, "canvas_missing", "任务缺少关联画布 ID")
        try:
            with tempfile.TemporaryDirectory(prefix="framedrama_admin_rescue_") as tmp:
                local_path = Path(tmp) / f"{job.id}.mp4"
                _, duration = await download_and_probe_video(
                    media_url, local_path, http_client=http_client
                )
                key = storage.make_key(job.user_id, "videos", f"{job.id}.mp4")
                await asyncio.to_thread(storage.put_file, key, str(local_path), "video/mp4")
                public_url = storage.public_url(key)
        except Exception as exc:
            raise AppError(
                400, "rescue_download_failed", f"下载校验或转存视频失败：{format_exception_detail(exc)}"
            ) from None

        model_id = str((job.input_payload or {}).get("modelId") or "canvas-video")
        await patch_canvas_node_media(
            session,
            canvas_id=job.canvas_id,
            node_id=job.target_id,
            media={"url": public_url, "key": key, "name": f"{model_id}.mp4", "modelId": model_id},
            job_id=job.id,
        )
        extra = {
            "canvasId": str(job.canvas_id),
            "nodeId": job.target_id,
            "videoUrl": public_url,
            "videoKey": key,
            "duration": duration,
            "modelId": model_id,
        }
        btype = "video"

    res = await session.scalar(
        select(CreditReservation).where(
            CreditReservation.business_type == btype,
            CreditReservation.business_id == job.id,
        )
    )
    settled = False
    if res is not None and res.status == "frozen":
        await settle_media_credits(
            session,
            reservation_id=res.id,
            reason=f"[管理员#{admin.id}] {body.note.strip()}",
        )
        settled = True

    job.status = "succeeded"
    job.progress = 100
    job.step_index = job.step_total
    job.step_label = "管理员已人工补录成片并入库"
    job.error_code = None
    job.error_message = None
    job.result_payload = {"projectId": str(job.project_id) if job.project_id else None, **extra}
    job.finished_at = datetime.now(UTC)
    job.lease_token = None
    job.lease_until = None
    await session.commit()

    return ApiResponse(
        data={"jobId": str(job.id), "url": public_url, "key": key, "settledReservation": settled}
    )
