from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.jobs.models import Job
from app.modules.jobs.service import (
    ACTIVE_JOB_STATUSES,
)
from app.modules.studio.models import Episode, ProjectAsset, StoryboardClip
from app.modules.studio.schemas import (
    ProjectAssetOut,
    StoryboardClipOut,
)
from app.modules.studio.service import (
    extract_scene_view_urls,
    load_jobs_by_id,
    serialize_asset_out,
    serialize_clip_out,
)


async def _serialize_single_asset(session: AsyncSession, asset: ProjectAsset) -> ProjectAssetOut:
    last_job = None
    if asset.last_job_id is not None:
        jobs = await load_jobs_by_id(session, {asset.last_job_id})
        last_job = jobs.get(asset.last_job_id)
    return serialize_asset_out(asset, last_job)

async def _serialize_single_clip(session: AsyncSession, clip: StoryboardClip) -> StoryboardClipOut:
    last_job = None
    if clip.last_job_id is not None:
        jobs = await load_jobs_by_id(session, {clip.last_job_id})
        last_job = jobs.get(clip.last_job_id)
    return serialize_clip_out(clip, last_job)

async def _assert_no_active_episode_board_or_compose_job(
    session: AsyncSession,
    *,
    project_id: UUID,
    episode: Episode,
) -> None:
    active_jobs = list(
        await session.scalars(
            select(Job).where(
                Job.project_id == project_id,
                Job.status.in_(ACTIVE_JOB_STATUSES),
                Job.job_type.in_(("storyboard_generate", "episode_compose")),
            )
        )
    )
    if not active_jobs:
        return
    episode_clip_ids: set[str] | None = None
    for active in active_jobs:
        payload = active.input_payload if isinstance(active.input_payload, dict) else {}
        payload_ep = payload.get("episodeNumber")
        matches_episode = payload_ep == episode.number
        if not matches_episode and active.job_type == "episode_compose":
            matches_episode = active.target_id == str(episode.id) or payload.get("episodeId") == str(
                episode.id
            )
        if (
            not matches_episode
            and active.job_type == "storyboard_generate"
            and payload.get("action") == "clip_regenerate"
            and payload_ep is None
        ):
            if episode_clip_ids is None:
                episode_clip_ids = {
                    str(cid)
                    for cid in await session.scalars(
                        select(StoryboardClip.id).where(StoryboardClip.episode_id == episode.id)
                    )
                }
            matches_episode = (
                active.target_id in episode_clip_ids
                or payload.get("clipId") in episode_clip_ids
            )
        if matches_episode:
            if active.job_type == "episode_compose":
                raise AppError(
                    409,
                    "episode_compose_in_progress",
                    f"第 {episode.number} 集正在合成视频，请等待当前任务完成后再试",
                )
            raise AppError(
                409,
                "episode_storyboard_in_progress",
                f"第 {episode.number} 集已有分镜任务正在执行，请等待当前任务完成后再试",
            )

def _resolve_clip_references(
    clip: StoryboardClip,
    *,
    by_uuid: dict[str, ProjectAsset],
    by_code: dict[str, ProjectAsset],
) -> tuple[list[str], list[str], list[str], str | None]:
    ordered_refs = sorted(
        list(clip.references or []),
        key=lambda item: int(item.get("index", 999)) if isinstance(item, dict) else 999,
    )
    image_urls: list[str] = []
    video_urls: list[str] = []
    audio_urls: list[str] = []
    for ref in ordered_refs:
        if not isinstance(ref, dict):
            continue
        ref_id = str(ref.get("assetId") or "").strip()
        ref_code = str(ref.get("assetCode") or "").strip()
        view_key = str(ref.get("viewKey") or "").strip()
        matched = by_uuid.get(ref_id) or by_code.get(ref_code) or by_code.get(ref_id)
        if matched is not None:
            ref_name = str(ref.get("name") or matched.name or ref_id or "参考素材").strip()
            if view_key and view_key != "front":
                view_urls = extract_scene_view_urls(matched)
                img_url = (view_urls.get(view_key) or str(ref.get("mediaUrl") or "")).strip()
            else:
                img_url = (matched.image_url or "").strip()
            if not img_url.startswith(("http://", "https://")):
                return [], [], [], ref_name
            image_urls.append(img_url)
            continue

        direct_url = str(ref.get("mediaUrl") or "").strip()
        ref_name = str(ref.get("name") or ref_id or "参考素材").strip()
        if not direct_url.startswith(("http://", "https://")):
            return [], [], [], ref_name
        media_kind = str(ref.get("mediaKind") or "image").strip().lower()
        if media_kind == "video":
            video_urls.append(direct_url)
        elif media_kind == "audio":
            audio_urls.append(direct_url)
        else:
            image_urls.append(direct_url)
    return image_urls, video_urls, audio_urls, None
