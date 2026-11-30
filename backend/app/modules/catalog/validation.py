import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.errors import AppError
from app.modules.catalog.models import AiModel, AiProvider
from app.modules.storage.oss import load_storage

logger = structlog.get_logger(__name__)


async def validate_image_model_and_infra(
    session: AsyncSession,
    *,
    model_id: str,
    tier: str,
    ratio: str | None = None,
) -> AiModel:
    model = await session.scalar(
        select(AiModel).where(
            AiModel.id == model_id,
            AiModel.media_type == "image",
            AiModel.enabled.is_(True),
        )
    )
    if model is None:
        raise AppError(400, "image_model_unavailable", f"图片模型 {model_id} 不存在或未启用")
    allowed_tiers = model.capabilities.get("tiers") or ["web", "1k", "2k", "4k"]
    if tier not in allowed_tiers:
        raise AppError(400, "invalid_image_tier", f"模型 {model.display_name} 不支持 {tier} 档位")
    allowed_ratios = model.capabilities.get("ratios") or []
    if ratio and allowed_ratios and ratio not in allowed_ratios:
        raise AppError(
            400,
            "invalid_image_ratio",
            f"模型 {model.display_name} 不支持 {ratio} 画面比例",
        )

    provider = await session.scalar(
        select(AiProvider)
        .options(undefer(AiProvider.api_key))
        .where(AiProvider.id == model.provider_id, AiProvider.enabled.is_(True))
    )
    if provider is None or not provider.api_key.strip():
        logger.warning(
            "image_provider_not_configured", model_id=model_id, provider_id=model.provider_id
        )
        raise AppError(
            503,
            "provider_not_configured",
            "图片生成服务暂未就绪，请稍后重试或联系客服",
        )

    # 预先校验阿里云 OSS 已配置，避免生图成功扣费后无法转存。
    await load_storage(session)
    return model


async def validate_video_model_and_infra(
    session: AsyncSession,
    *,
    model_id: str,
    resolution: str,
    ratio: str | None = None,
) -> tuple[AiModel, dict[str, int]]:
    model = await session.scalar(
        select(AiModel).where(
            AiModel.id == model_id,
            AiModel.media_type == "video",
            AiModel.enabled.is_(True),
        )
    )
    if model is None:
        raise AppError(400, "video_model_unavailable", f"视频模型 {model_id} 不存在或未启用")
    if not model.upstream_available:
        raise AppError(
            400,
            "video_model_upstream_offline",
            f"模型 {model.display_name} 当前暂不可用，请切换其他模型",
        )

    caps = model.capabilities or {}
    min_duration = int(caps.get("minDuration") or 4)
    max_duration = int(caps.get("maxDuration") or 15)
    max_prompt_chars = int(caps.get("maxPromptChars") or 5000)
    raw_max_images = caps.get("maxReferenceImages")
    raw_max_videos = caps.get("maxReferenceVideos")
    raw_max_audios = caps.get("maxReferenceAudios")
    max_ref_images = int(raw_max_images) if raw_max_images is not None else 9
    max_ref_videos = int(raw_max_videos) if raw_max_videos is not None else 0
    max_ref_audios = int(raw_max_audios) if raw_max_audios is not None else 0

    allowed_resolutions = caps.get("resolutions") or ["720p", "1080p"]
    if resolution not in allowed_resolutions:
        raise AppError(
            400,
            "invalid_video_resolution",
            f"模型 {model.display_name} 不支持 {resolution} 分辨率",
        )

    allowed_ratios = caps.get("ratios") or []
    if ratio and allowed_ratios and ratio not in allowed_ratios:
        raise AppError(
            400,
            "invalid_video_ratio",
            f"模型 {model.display_name} 不支持 {ratio} 画面比例（仅支持 {' / '.join(allowed_ratios)}）",
        )

    provider = await session.scalar(
        select(AiProvider)
        .options(undefer(AiProvider.api_key))
        .where(AiProvider.id == model.provider_id, AiProvider.enabled.is_(True))
    )
    if provider is None or not provider.api_key.strip():
        logger.warning(
            "video_provider_not_configured", model_id=model_id, provider_id=model.provider_id
        )
        raise AppError(
            503,
            "provider_not_configured",
            "视频生成服务暂未就绪，请稍后重试或联系客服",
        )

    await load_storage(session)
    return model, {
        "minDuration": min_duration,
        "maxDuration": max_duration,
        "maxPromptChars": max_prompt_chars,
        "maxReferenceImages": max_ref_images,
        "maxReferenceVideos": max_ref_videos,
        "maxReferenceAudios": max_ref_audios,
    }


def check_video_ref_limits(
    *,
    model_name: str,
    image_count: int,
    video_count: int,
    audio_count: int,
    limits: dict[str, int],
) -> tuple[str, str] | None:
    max_images = limits["maxReferenceImages"]
    max_videos = limits["maxReferenceVideos"]
    max_audios = limits["maxReferenceAudios"]
    if image_count > max_images:
        return (
            "reference_images_exceed_limit",
            f"{model_name} 最多支持 {max_images} 张参考图，当前引用了 {image_count} 张",
        )
    if video_count > max_videos:
        if max_videos <= 0:
            return (
                "reference_videos_not_supported",
                f"{model_name} 不支持参考视频，请移除视频素材或切换支持视频参考的模型",
            )
        return (
            "reference_videos_exceed_limit",
            f"{model_name} 最多支持 {max_videos} 个参考视频，当前引用了 {video_count} 个",
        )
    if audio_count > max_audios:
        if max_audios <= 0:
            return (
                "reference_audios_not_supported",
                f"{model_name} 不支持参考音频，请移除音频素材或切换支持音频参考的模型",
            )
        return (
            "reference_audios_exceed_limit",
            f"{model_name} 最多支持 {max_audios} 个参考音频，当前引用了 {audio_count} 个",
        )
    return None
