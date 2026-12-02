"""统一异步任务投递入口，隔离 API 路由层与 Worker 实现模块的直接耦合。"""

from uuid import UUID

LLM_JOB_TYPES = frozenset(
    {
        "script_generate",
        "script_regenerate",
        "episode_rewrite",
        "episode_append",
        "assets_extract",
        "storyboard_generate",
        "canvas_text",
    }
)


async def enqueue_llm_job(job_id: str | UUID) -> None:
    from app.workers.ai_tasks import execute_llm_job

    await execute_llm_job.kiq(str(job_id))


async def enqueue_asset_image_job(job_id: str | UUID) -> None:
    from app.workers.ai_tasks import execute_asset_image_job

    await execute_asset_image_job.kiq(str(job_id))


async def enqueue_clip_video_job(job_id: str | UUID) -> None:
    from app.workers.ai_tasks import execute_clip_video_job

    await execute_clip_video_job.kiq(str(job_id))


async def enqueue_api_image_job(job_id: str | UUID) -> None:
    from app.workers.ai_tasks import execute_api_image_job

    await execute_api_image_job.kiq(str(job_id))


async def enqueue_api_video_job(job_id: str | UUID) -> None:
    from app.workers.ai_tasks import execute_api_video_job

    await execute_api_video_job.kiq(str(job_id))


async def enqueue_episode_compose_job(job_id: str | UUID) -> None:
    from app.workers.media_tasks import execute_episode_compose_job

    await execute_episode_compose_job.kiq(str(job_id))


async def enqueue_job(job_type: str, job_id: str | UUID) -> None:
    if job_type in ("asset_image", "canvas_image"):
        await enqueue_asset_image_job(job_id)
    elif job_type == "api_image":
        await enqueue_api_image_job(job_id)
    elif job_type in ("clip_video", "canvas_video"):
        await enqueue_clip_video_job(job_id)
    elif job_type == "api_video":
        await enqueue_api_video_job(job_id)
    elif job_type == "episode_compose":
        await enqueue_episode_compose_job(job_id)
    elif job_type in LLM_JOB_TYPES:
        await enqueue_llm_job(job_id)
