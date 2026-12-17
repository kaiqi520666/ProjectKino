from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header
from pydantic_ai import RunUsage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.schemas import ApiResponse
from app.db.session import get_session
from app.modules.art_styles.service import resolve_art_style_prompt
from app.modules.auth.deps import get_current_user
from app.modules.auth.models import User
from app.modules.credits.service import (
    assert_llm_balance_positive,
    charge_llm_usage,
)
from app.modules.jobs.dispatch import (
    enqueue_llm_job,
)
from app.modules.jobs.models import Job
from app.modules.jobs.schemas import JobOut
from app.modules.jobs.service import (
    ACTIVE_JOB_STATUSES,
    create_job,
    create_job_with_status,
    find_job_by_idempotency_key,
)
from app.modules.llm_engine.provider import resolve_text_model
from app.modules.llm_engine.story_assist import assist_story_idea
from app.modules.studio.models import Episode, Project
from app.modules.studio.schemas import (
    AppendEpisodeRequest,
    AssistStoryOut,
    AssistStoryRequest,
    EpisodeOut,
    ExtractAssetsRequest,
    GenerateProjectRequest,
    ProjectDetailOut,
    ProjectJobAcceptedOut,
    ProjectMetaOut,
    ProjectSummaryOut,
    RegenerateStoryRequest,
    RewriteEpisodeRequest,
    StructuredEpisodeSaveRequest,
    UpdateProjectRequest,
)
from app.modules.studio.service import (
    clone_example_project,
    get_owned_project,
    get_project_detail,
    list_example_projects,
    list_user_projects,
    save_structured_episode,
    update_project_meta,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=ApiResponse[list[ProjectSummaryOut]])
async def list_projects(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[list[ProjectSummaryOut]]:
    return ApiResponse(data=await list_user_projects(session, user_id=user.id))


@router.get("/examples", response_model=ApiResponse[list[ProjectSummaryOut]])
async def get_example_projects(
    _user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[list[ProjectSummaryOut]]:
    return ApiResponse(data=await list_example_projects(session))


@router.get("/{project_id}", response_model=ApiResponse[ProjectDetailOut])
async def get_project(
    project_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectDetailOut]:
    return ApiResponse(data=await get_project_detail(session, project_id=project_id, user_id=user.id))

@router.patch("/{project_id}", response_model=ApiResponse[ProjectMetaOut])
async def update_project(
    project_id: UUID,
    body: UpdateProjectRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectMetaOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    updated = await update_project_meta(session, project=project, body=body)
    await session.commit()
    await session.refresh(updated)
    return ApiResponse(
        data=ProjectMetaOut(
            id=updated.id,
            name=updated.name,
            settings=updated.settings,
            cover_url=updated.cover_url,
            cover_key=updated.cover_key,
            updated_at=updated.updated_at,
        )
    )

@router.post("/{project_id}/clone", response_model=ApiResponse[ProjectDetailOut], status_code=201)
async def clone_example_project_endpoint(
    project_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectDetailOut]:
    cloned = await clone_example_project(session, project_id=project_id, user_id=user.id)
    await session.commit()
    detail = await get_project_detail(session, project_id=cloned.id, user_id=user.id)
    return ApiResponse(data=detail)


@router.delete("/{project_id}", response_model=ApiResponse[dict])
async def archive_project(
    project_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    if project.is_example:
        raise AppError(
            409,
            "project_is_example",
            "该项目已被设为官方示例，请先在管理后台取消示例后再删除",
        )
    active_job = await session.scalar(
        select(Job.id).where(
            Job.project_id == project.id,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
    )
    if active_job is not None:
        raise AppError(
            409,
            "project_has_active_jobs",
            "该项目存在正在进行中的生成任务，请等待任务完成后再删除",
        )
    project.status = "archived"
    await session.commit()
    return ApiResponse(data={"id": str(project.id), "archived": True})

@router.post("/assist-story", response_model=ApiResponse[AssistStoryOut])
async def assist_project_story(
    body: AssistStoryRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AssistStoryOut]:
    await assert_llm_balance_positive(session, user.id)
    model, model_id = await resolve_text_model(session, scope="studio")
    style_prompt = (
        await resolve_art_style_prompt(session, body.visual_style)
        if body.visual_style
        else ""
    )
    usage = RunUsage()
    idea = await assist_story_idea(
        model,
        genres=body.genres,
        visual_style=body.visual_style,
        visual_style_label=style_prompt,
        language=body.language,
        character_count=body.character_count,
        scene_count=body.scene_count,
        prop_count=body.prop_count,
        usage=usage,
    )
    await charge_llm_usage(
        session,
        user_id=user.id,
        model_id=model_id,
        job_id=None,
        input_tokens=usage.input_tokens or 0,
        cache_read_tokens=usage.cache_read_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        idempotency_key=f"assist_story:{uuid4().hex}",
        reason=f"AI 帮写短剧梗概 ({' · '.join(body.genres)})",
    )
    await session.commit()
    return ApiResponse(data=AssistStoryOut(name=idea.name, story=idea.story))


@router.post("/generate", response_model=ApiResponse[ProjectJobAcceptedOut], status_code=202)
async def create_and_generate_project(
    body: GenerateProjectRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    full_idem_key = f"script_gen:{user.id}:{idempotency_key}" if idempotency_key else None
    if full_idem_key:
        existing_job = await find_job_by_idempotency_key(
            session, user_id=user.id, idempotency_key=full_idem_key
        )
        if existing_job is not None and existing_job.project_id is not None:
            return ApiResponse(
                data=ProjectJobAcceptedOut(
                    project_id=existing_job.project_id,
                    job=JobOut.model_validate(existing_job),
                )
            )

    await assert_llm_balance_positive(session, user.id)
    settings_dict = body.settings.model_dump(by_alias=True)
    if not str(settings_dict.get("visualStyleLabel") or "").strip():
        resolved_prompt = await resolve_art_style_prompt(
            session, str(settings_dict.get("visualStyle") or "")
        )
        if resolved_prompt:
            settings_dict["visualStyleLabel"] = resolved_prompt
    project = Project(
        user_id=user.id,
        name=body.settings.name.strip(),
        mode=body.mode,
        source_text=body.text,
        settings=settings_dict,
    )
    session.add(project)
    await session.flush()

    job, created = await create_job_with_status(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="script_generate",
        input_payload={"feedback": body.feedback},
        step_total=body.settings.episode_count + 2,
        step_label="剧本生成任务已排队",
        idempotency_key=full_idem_key,
    )
    if not created:
        # 并发幂等冲突命中已有任务，回滚本事务中尚未提交的新建 Project，避免产生孤儿项目。
        existing_project_id = job.project_id or project.id
        existing_job_out = JobOut.model_validate(job)
        await session.rollback()
        return ApiResponse(
            data=ProjectJobAcceptedOut(project_id=existing_project_id, job=existing_job_out)
        )
    await session.commit()
    await enqueue_llm_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))

@router.post("/{project_id}/regenerate", response_model=ApiResponse[ProjectJobAcceptedOut], status_code=202)
async def regenerate_project_script(
    project_id: UUID,
    body: RegenerateStoryRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    await assert_llm_balance_positive(session, user.id)
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    if not project.source_text.strip():
        raise AppError(400, "source_text_missing", "该项目缺少原始故事内容，无法重生成全剧")
    ep_count = int(project.settings.get("episodeCount", 1))
    job = await create_job(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="script_regenerate",
        input_payload={"feedback": body.feedback},
        step_total=ep_count + 2,
        step_label="全剧重生成任务已排队",
    )
    await session.commit()
    await enqueue_llm_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))

@router.post(
    "/{project_id}/episodes/resume", response_model=ApiResponse[ProjectJobAcceptedOut], status_code=202
)
async def resume_project_episodes(
    project_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    await assert_llm_balance_positive(session, user.id)
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    if not project.outline:
        raise AppError(400, "outline_missing", "该项目尚未生成分集大纲，请使用重生成全剧")
    if not project.source_text.strip():
        raise AppError(400, "source_text_missing", "该项目缺少原始故事内容，无法继续生成")
    planned_eps = project.outline.get("episodes") if isinstance(project.outline, dict) else []
    planned_numbers = {int(item["number"]) for item in (planned_eps or []) if isinstance(item, dict)}
    existing_numbers = set(
        await session.scalars(select(Episode.number).where(Episode.project_id == project.id))
    )
    missing_count = len(planned_numbers - existing_numbers)
    if missing_count <= 0:
        raise AppError(400, "episodes_already_complete", "全部分集均已生成完成，无需继续补写")
    job = await create_job(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="script_generate",
        input_payload={"resume": True},
        step_total=missing_count + 2,
        step_label=f"继续生成剩余 {missing_count} 集任务已排队",
    )
    await session.commit()
    await enqueue_llm_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))

@router.post(
    "/{project_id}/episodes/append", response_model=ApiResponse[ProjectJobAcceptedOut], status_code=202
)
async def append_project_episode(
    project_id: UUID,
    body: AppendEpisodeRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    await assert_llm_balance_positive(session, user.id)
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    job = await create_job(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="episode_append",
        input_payload={"feedback": body.feedback},
        step_total=3,
        step_label="续写新分集任务已排队",
    )
    await session.commit()
    await enqueue_llm_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))

@router.post(
    "/{project_id}/episodes/{episode_number}/rewrite",
    response_model=ApiResponse[ProjectJobAcceptedOut],
    status_code=202,
)
async def rewrite_project_episode(
    project_id: UUID,
    episode_number: int,
    body: RewriteEpisodeRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    await assert_llm_balance_positive(session, user.id)
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    job = await create_job(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="episode_rewrite",
        target_id=str(episode_number),
        input_payload={"episodeNumber": episode_number, "feedback": body.feedback},
        step_total=2,
        step_label=f"重写第 {episode_number} 集任务已排队",
    )
    await session.commit()
    await enqueue_llm_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))

@router.put("/{project_id}/episodes/{episode_number}", response_model=ApiResponse[EpisodeOut])
async def update_episode_structured(
    project_id: UUID,
    episode_number: int,
    body: StructuredEpisodeSaveRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[EpisodeOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    ep = await save_structured_episode(
        session,
        project=project,
        episode_number=episode_number,
        title=body.title,
        raw_scenes=body.scenes,
    )
    await session.commit()
    await session.refresh(ep)
    return ApiResponse(data=EpisodeOut.model_validate(ep))

@router.post("/{project_id}/confirm-script", response_model=ApiResponse[dict])
async def confirm_project_script(
    project_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    project.script_confirmed = True
    await session.commit()
    return ApiResponse(data={"projectId": str(project.id), "scriptConfirmed": True})

@router.post(
    "/{project_id}/assets/extract", response_model=ApiResponse[ProjectJobAcceptedOut], status_code=202
)
async def extract_project_assets(
    project_id: UUID,
    body: ExtractAssetsRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    await assert_llm_balance_positive(session, user.id)
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    job = await create_job(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="assets_extract",
        input_payload={"mode": body.mode},
        step_total=3,
        step_label="资产识别任务已排队",
    )
    await session.commit()
    await enqueue_llm_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))
