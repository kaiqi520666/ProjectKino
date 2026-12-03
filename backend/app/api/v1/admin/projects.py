import asyncio
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.schemas import ApiResponse
from app.db.session import get_session
from app.modules.admin.schemas import (
    AdminProjectExampleUpdateRequest,
    AdminProjectItemOut,
    AdminProjectListOut,
)
from app.modules.auth.deps import require_admin
from app.modules.auth.models import User
from app.modules.canvas.models import UserAsset
from app.modules.jobs.models import Job
from app.modules.jobs.service import ACTIVE_JOB_STATUSES
from app.modules.storage.oss import load_storage
from app.modules.studio.models import Episode, Project, ProjectAsset, StoryboardClip

logger = structlog.get_logger(__name__)
router = APIRouter()


@router.get("/projects", response_model=ApiResponse[AdminProjectListOut])
async def admin_list_projects(
    status: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminProjectListOut]:
    stmt = select(Project).join(User, Project.user_id == User.id)
    count_stmt = select(func.count()).select_from(Project).join(User, Project.user_id == User.id)
    if status in ("active", "archived"):
        stmt = stmt.where(Project.status == status)
        count_stmt = count_stmt.where(Project.status == status)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        cond = or_(Project.name.ilike(pattern), User.email.ilike(pattern))
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = int(await session.scalar(count_stmt) or 0)
    archived_count = int(
        await session.scalar(
            select(func.count()).select_from(Project).where(Project.status == "archived")
        )
        or 0
    )
    projects = list(
        await session.scalars(
            stmt.order_by(desc(Project.updated_at), desc(Project.created_at))
            .limit(limit)
            .offset(offset)
        )
    )
    project_ids = [p.id for p in projects]
    user_ids = {p.user_id for p in projects}

    users_map: dict[int, str] = {}
    ep_counts: dict[UUID, int] = {}
    asset_counts: dict[UUID, int] = {}
    clip_counts: dict[UUID, int] = {}
    job_counts: dict[UUID, int] = {}
    active_job_counts: dict[UUID, int] = {}

    if user_ids:
        users_map = {
            uid: email
            for uid, email in (
                await session.execute(select(User.id, User.email).where(User.id.in_(user_ids)))
            ).all()
        }
    if project_ids:
        ep_counts = {
            pid: int(cnt)
            for pid, cnt in (
                await session.execute(
                    select(Episode.project_id, func.count())
                    .where(Episode.project_id.in_(project_ids))
                    .group_by(Episode.project_id)
                )
            ).all()
        }
        asset_counts = {
            pid: int(cnt)
            for pid, cnt in (
                await session.execute(
                    select(ProjectAsset.project_id, func.count())
                    .where(ProjectAsset.project_id.in_(project_ids))
                    .group_by(ProjectAsset.project_id)
                )
            ).all()
        }
        clip_counts = {
            pid: int(cnt)
            for pid, cnt in (
                await session.execute(
                    select(StoryboardClip.project_id, func.count())
                    .where(StoryboardClip.project_id.in_(project_ids))
                    .group_by(StoryboardClip.project_id)
                )
            ).all()
        }
        job_counts = {
            pid: int(cnt)
            for pid, cnt in (
                await session.execute(
                    select(Job.project_id, func.count())
                    .where(Job.project_id.in_(project_ids))
                    .group_by(Job.project_id)
                )
            ).all()
            if pid is not None
        }
        active_job_counts = {
            pid: int(cnt)
            for pid, cnt in (
                await session.execute(
                    select(Job.project_id, func.count())
                    .where(
                        Job.project_id.in_(project_ids),
                        Job.status.in_(ACTIVE_JOB_STATUSES),
                    )
                    .group_by(Job.project_id)
                )
            ).all()
            if pid is not None
        }

    items = [
        AdminProjectItemOut(
            id=p.id,
            user_id=p.user_id,
            user_email=users_map.get(p.user_id, f"#{p.user_id}"),
            name=p.name,
            status=p.status,
            is_example=bool(getattr(p, "is_example", False)),
            example_sort=int(getattr(p, "example_sort", 0) or 0),
            episode_count=ep_counts.get(p.id, 0),
            asset_count=asset_counts.get(p.id, 0),
            clip_count=clip_counts.get(p.id, 0),
            job_count=job_counts.get(p.id, 0),
            active_job_count=active_job_counts.get(p.id, 0),
            created_at=p.created_at,
            updated_at=p.updated_at,
        )
        for p in projects
    ]
    return ApiResponse(
        data=AdminProjectListOut(items=items, total=total, archived_count=archived_count)
    )

@router.patch("/projects/{project_id}/example", response_model=ApiResponse[dict])
async def admin_set_project_example(
    project_id: UUID,
    body: AdminProjectExampleUpdateRequest,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    project = await session.scalar(select(Project).where(Project.id == project_id))
    if project is None:
        raise AppError(404, "project_not_found", "项目不存在")
    if body.is_example and project.status != "active":
        raise AppError(409, "project_not_active", "仅允许将活跃状态的项目设为官方示例")
    project.is_example = body.is_example
    project.example_sort = body.example_sort if body.is_example else 0
    await session.commit()
    return ApiResponse(
        data={
            "id": str(project.id),
            "isExample": project.is_example,
            "exampleSort": project.example_sort,
        }
    )


@router.post("/projects/{project_id}/restore", response_model=ApiResponse[dict])
async def admin_restore_archived_project(
    project_id: UUID,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    project = await session.scalar(select(Project).where(Project.id == project_id))
    if project is None:
        raise AppError(404, "project_not_found", "项目不存在")
    if project.status != "archived":
        raise AppError(409, "project_not_archived", "该项目当前已是活跃状态")
    project.status = "active"
    await session.commit()
    return ApiResponse(data={"id": str(project.id), "status": project.status})

@router.delete("/projects/{project_id}/purge", response_model=ApiResponse[dict])
async def admin_purge_archived_project(
    project_id: UUID,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    """
    管理员彻底删除已软删（archived）的项目：
    - 级联清除 projects / episodes / project_assets / storyboard_clips 与对应 OSS 媒体文件；
    - 永久保留 credit_ledgers、credit_reservations 与 jobs 历史记录用于对账审计。
    """
    project = await session.scalar(select(Project).where(Project.id == project_id))
    if project is None:
        raise AppError(404, "project_not_found", "项目不存在")
    if project.status != "archived":
        raise AppError(409, "project_not_archived", "仅允许彻底清理已软删除（archived）的项目")
    active_job = await session.scalar(
        select(Job.id).where(
            Job.project_id == project.id,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
    )
    if active_job is not None:
        raise AppError(409, "project_has_active_jobs", "该项目仍有进行中的任务，暂不可清理")

    asset_rows = (
        await session.execute(
            select(
                ProjectAsset.image_key,
                ProjectAsset.image_history,
                ProjectAsset.scene_views,
            ).where(ProjectAsset.project_id == project.id)
        )
    ).all()
    clip_rows = (
        await session.execute(
            select(
                StoryboardClip.preview_key,
                StoryboardClip.video_key,
                StoryboardClip.video_history,
            ).where(StoryboardClip.project_id == project.id)
        )
    ).all()
    ep_keys = list(
        await session.scalars(
            select(Episode.composed_video_key).where(
                Episode.project_id == project.id, Episode.composed_video_key.is_not(None)
            )
        )
    )
    candidate_keys: set[str] = set()
    for image_key, image_history, scene_views in asset_rows:
        if image_key:
            candidate_keys.add(image_key)
        for item in image_history or []:
            if isinstance(item, dict) and isinstance(item.get("key"), str) and item["key"].strip():
                candidate_keys.add(item["key"].strip())
        if isinstance(scene_views, dict):
            sheet_key = scene_views.get("sheetImageKey")
            if isinstance(sheet_key, str) and sheet_key.strip():
                candidate_keys.add(sheet_key.strip())
            raw_views = scene_views.get("views")
            if isinstance(raw_views, dict):
                for view_entry in raw_views.values():
                    if isinstance(view_entry, dict):
                        vk = view_entry.get("key")
                        if isinstance(vk, str) and vk.strip():
                            candidate_keys.add(vk.strip())
    for preview_key, video_key, video_history in clip_rows:
        if preview_key:
            candidate_keys.add(preview_key)
        if video_key:
            candidate_keys.add(video_key)
        for item in video_history or []:
            if isinstance(item, dict) and isinstance(item.get("key"), str) and item["key"].strip():
                candidate_keys.add(item["key"].strip())
    for k in ep_keys:
        if k:
            candidate_keys.add(k)

    owner_id = project.user_id
    if candidate_keys:
        referenced_user_asset_keys = set(
            await session.scalars(
                select(UserAsset.media_key).where(
                    UserAsset.user_id == owner_id,
                    UserAsset.media_key.in_(candidate_keys),
                )
            )
        )
        candidate_keys.difference_update(k for k in referenced_user_asset_keys if k)
    oss_keys = list(candidate_keys)

    storage = None
    try:
        storage = await load_storage(session)
    except AppError:
        storage = None

    await session.delete(project)
    await session.commit()

    deleted_oss = 0
    if storage is not None and oss_keys:
        try:
            required = f"{storage.config.prefix}/{owner_id}/"
            deleted_oss = await asyncio.to_thread(
                storage.delete_objects, oss_keys, required_prefix=required
            )
        except Exception:
            logger.warning("admin_purge_oss_cleanup_failed", project_id=str(project_id))

    return ApiResponse(
        data={
            "id": str(project_id),
            "purged": True,
            "deletedOssCount": deleted_oss,
        }
    )
