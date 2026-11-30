import os

import structlog
from pydantic_ai import UsageLimits
from pydantic_ai.models.openrouter import OpenRouterModel, OpenRouterModelSettings
from pydantic_ai.providers.openrouter import OpenRouterProvider
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.errors import AppError
from app.modules.catalog.models import AiModel, AiProvider

logger = structlog.get_logger(__name__)

DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_TEXT_MODEL_ID = "or-ds-baidu"
DEFAULT_UPSTREAM_PRESET = "@preset/ds-baidu"

# 共享 RunUsage 仅用于整单计费累加（长剧全流程可能超过 50 次分段/分批请求），单次 Agent 由各自 retries 封顶。
SHARED_USAGE_LIMITS = UsageLimits(request_limit=None)

MODEL_SETTINGS = OpenRouterModelSettings(
    timeout=420,
    max_tokens=32768,
    temperature=0.25,
    openrouter_reasoning={"enabled": False},
    openrouter_usage={"include": True},
)

STRICT_JSON_MODEL_SETTINGS = MODEL_SETTINGS

PLANNING_MODEL_SETTINGS = OpenRouterModelSettings(
    timeout=420,
    max_tokens=32768,
    temperature=0.45,
    openrouter_reasoning={"enabled": True, "effort": "medium"},
    openrouter_usage={"include": True},
)

BEAT_SHEET_MODEL_SETTINGS = OpenRouterModelSettings(
    timeout=420,
    max_tokens=16384,
    temperature=0.35,
    openrouter_reasoning={"enabled": True, "effort": "low"},
    openrouter_usage={"include": True},
)

WRITER_MODEL_SETTINGS = OpenRouterModelSettings(
    timeout=420,
    max_tokens=32768,
    temperature=0.75,
    openrouter_reasoning={"enabled": True, "effort": "low"},
    openrouter_usage={"include": True},
)


async def resolve_text_model(
    session: AsyncSession,
    model_id: str | None = None,
) -> tuple[OpenRouterModel, str]:
    """
    从数据库读取已启用的文本模型与 OpenRouter 供应商配置。
    若数据库未填 Key，仅回退环境变量 OPENROUTER_API_KEY（不串用其他供应商 Key）。
    """
    stmt = (
        select(AiModel, AiProvider)
        .join(AiProvider, AiModel.provider_id == AiProvider.id)
        .options(undefer(AiProvider.api_key))
        .where(AiModel.media_type == "text", AiModel.enabled.is_(True), AiProvider.enabled.is_(True))
    )
    if model_id:
        stmt = stmt.where(AiModel.id == model_id)
    else:
        stmt = stmt.order_by(AiModel.is_default.desc(), AiModel.sort, AiModel.id)

    row = (await session.execute(stmt)).first()
    if row is None:
        env_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        if not env_key:
            logger.warning("llm_provider_not_configured", requested_model_id=model_id)
            raise AppError(
                503,
                "llm_provider_unavailable",
                "文本生成服务暂未就绪，请稍后重试或联系客服",
            )
        fallback_upstream = (
            os.getenv("OPENROUTER_MODEL", DEFAULT_UPSTREAM_PRESET).strip()
            or DEFAULT_UPSTREAM_PRESET
        )
        fallback_base = (
            os.getenv("OPENROUTER_BASE_URL", DEFAULT_OPENROUTER_BASE_URL).strip()
            or DEFAULT_OPENROUTER_BASE_URL
        )
        provider = OpenRouterProvider(
            api_key=env_key,
            base_url=fallback_base,
            app_title="FrameDrama",
        )
        model = OpenRouterModel(fallback_upstream, provider=provider, settings=MODEL_SETTINGS)
        return model, DEFAULT_TEXT_MODEL_ID

    ai_model, ai_provider = row
    db_key = (ai_provider.api_key or "").strip()
    key = db_key or os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        logger.warning(
            "llm_api_key_missing", provider_key=ai_provider.key, model_id=ai_model.id
        )
        raise AppError(
            503,
            "llm_api_key_missing",
            "文本生成服务暂未就绪，请稍后重试或联系客服",
        )

    base_url = (ai_provider.base_url or "").strip() or DEFAULT_OPENROUTER_BASE_URL
    cfg = ai_provider.configuration or {}
    app_title = str(cfg.get("appTitle") or "FrameDrama")
    app_url = str(cfg.get("appUrl") or "").strip() or None

    provider = OpenRouterProvider(
        api_key=key,
        base_url=base_url,
        app_url=app_url,
        app_title=app_title,
    )
    model = OpenRouterModel(ai_model.upstream_model_id, provider=provider, settings=MODEL_SETTINGS)
    return model, ai_model.id


# 保留别名，兼容既有内部引用
resolve_deepseek_model = resolve_text_model
