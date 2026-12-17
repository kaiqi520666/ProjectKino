import base64
import os
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit

import httpx
import structlog
from pydantic_ai import AudioUrl, ImageUrl, UsageLimits, VideoUrl
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIChatModelSettings
from pydantic_ai.models.openrouter import OpenRouterModel, OpenRouterModelSettings
from pydantic_ai.profiles.openai import OpenAIModelProfile
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.openrouter import OpenRouterProvider
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.errors import AppError
from app.modules.catalog.models import AiModel, AiProvider

logger = structlog.get_logger(__name__)

TextModelScope = Literal["canvas", "studio"]

DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_BAILIAN_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_TEXT_MODEL_ID = "or-ds-baidu"
DEFAULT_UPSTREAM_PRESET = "@preset/ds-baidu"

_BAILIAN_ADAPTERS = frozenset({"bailian", "dashscope", "openai_compatible"})
_BAILIAN_IMAGE_OSS_PROCESS = "image/resize,w_1440,m_lfit/format,jpg/quality,q_90"
_BAILIAN_MAX_IMAGE_INLINE_BYTES = 7 * 1024 * 1024
_BAILIAN_MAX_AUDIO_INLINE_BYTES = 7 * 1024 * 1024
_OSS_SKIP_QUERY_KEYS = (
    "x-oss-process",
    "OSSAccessKeyId",
    "Signature",
    "x-oss-signature",
    "x-oss-credential",
    "Expires",
)
_VALID_AUDIO_FORMATS = frozenset({"mp3", "wav", "m4a", "aac", "ogg", "flac", "amr", "3gp", "3gpp", "opus"})
_MIME_AUDIO_FORMATS: dict[str, str] = {
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/mp4": "m4a",
    "audio/m4a": "m4a",
    "audio/x-m4a": "m4a",
    "audio/aac": "aac",
    "audio/ogg": "ogg",
    "audio/flac": "flac",
    "audio/amr": "amr",
    "audio/3gpp": "3gp",
}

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

BAILIAN_MODEL_PROFILE = OpenAIModelProfile(
    openai_chat_supports_max_completion_tokens=False,
    supports_json_object_output=True,
    supports_json_schema_output=False,
)


def _infer_audio_format(url: str, media_type: str | None = None) -> str:
    if media_type:
        mapped = _MIME_AUDIO_FORMATS.get(media_type.lower().split(";")[0].strip())
        if mapped:
            return mapped
    path = urlsplit(url).path.lower()
    if "." in path:
        ext = path.rsplit(".", 1)[-1].strip()
        if ext in _VALID_AUDIO_FORMATS:
            return ext
    return "mp3"


def _is_oss_managed_url(url: str) -> bool:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    if "aliyuncs.com" in host or host == "image.nodepass.net":
        return True
    public_base = os.getenv("OSS_PUBLIC_BASE_URL", "").strip()
    if public_base:
        pub_host = (urlsplit(public_base).hostname or "").lower()
        if pub_host and host == pub_host:
            return True
    return False


def _oss_bailian_image_url(url: str) -> str:
    cleaned = (url or "").strip()
    if not cleaned.startswith(("http://", "https://")) or not _is_oss_managed_url(cleaned):
        return cleaned
    parsed = urlsplit(cleaned)
    query = parsed.query or ""
    if any(key in query for key in _OSS_SKIP_QUERY_KEYS):
        return cleaned
    next_query = (
        f"{query}&x-oss-process={_BAILIAN_IMAGE_OSS_PROCESS}"
        if query
        else f"x-oss-process={_BAILIAN_IMAGE_OSS_PROCESS}"
    )
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, next_query, parsed.fragment))


async def _download_media_as_data_uri(
    url: str,
    *,
    max_bytes: int,
    fallback_mime: str,
    request_timeout_s: float = 15.0,
) -> str | None:
    """下载中小体积公网媒体并转为 Data URI；超限或网络异常时返回 None 以回退公网 URL。"""
    try:
        async with httpx.AsyncClient(timeout=request_timeout_s, follow_redirects=True) as client:
            async with client.stream("GET", url) as resp:
                if resp.status_code != 200:
                    return None
                raw_len = resp.headers.get("content-length")
                if raw_len and raw_len.isdigit() and int(raw_len) > max_bytes:
                    return None
                buf = bytearray()
                async for chunk in resp.aiter_bytes():
                    buf.extend(chunk)
                    if len(buf) > max_bytes:
                        return None
                if not buf:
                    return None
                ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                mime = ctype if "/" in ctype and not ctype.startswith("text/") else fallback_mime
                encoded = base64.b64encode(bytes(buf)).decode("ascii")
                return f"data:{mime};base64,{encoded}"
    except Exception as exc:
        logger.warning("bailian_inline_media_download_failed", url=url[:120], error=str(exc)[:180])
        return None


class BailianChatModel(OpenAIChatModel):
    """
    阿里云百炼 OpenAI 兼容模型：
    - 图片：自动走 OSS w_1440/q_90 缩略图并转 Base64 直传（贴合模型 1280 token 视觉上限，避免外链拉图慢）；
    - 音频：小于 7MB 原样无损转 Base64 直传，超过上限自动回退公网 URL；
    - 视频：直接传公网 video_url（不转码、不受 Base64 10MB 限制）；
    - 默认按配置控制 reasoning_effort，兼容非流式调用与 PromptedOutput JSON Mode。
    """

    async def _map_image_url_item(self, item: ImageUrl) -> Any:
        url = (item.url or "").strip()
        if url.startswith(("http://", "https://")):
            fetch_url = _oss_bailian_image_url(url)
            data_uri = await _download_media_as_data_uri(
                fetch_url,
                max_bytes=_BAILIAN_MAX_IMAGE_INLINE_BYTES,
                fallback_mime="image/jpeg",
            )
            if data_uri:
                return {"type": "image_url", "image_url": {"url": data_uri}}
            return {"type": "image_url", "image_url": {"url": fetch_url}}
        return {"type": "image_url", "image_url": {"url": url}}

    async def _map_video_url_item(self, item: VideoUrl) -> Any:
        return {"type": "video_url", "video_url": {"url": item.url}}

    async def _map_audio_url_item(self, item: AudioUrl) -> Any:
        audio_format = _infer_audio_format(item.url, getattr(item, "media_type", None))
        url = (item.url or "").strip()
        data_value = url
        if url.startswith(("http://", "https://")):
            data_uri = await _download_media_as_data_uri(
                url,
                max_bytes=_BAILIAN_MAX_AUDIO_INLINE_BYTES,
                fallback_mime=f"audio/{audio_format}",
            )
            if data_uri:
                data_value = data_uri
        return {
            "type": "input_audio",
            "input_audio": {
                "data": data_value,
                "format": audio_format,
            },
        }


def model_matches_scope(ai_model: AiModel, scope: TextModelScope | None) -> bool:
    """判断文本模型是否适用于指定业务作用域（canvas / studio）；未配置 scopes 时视为通用。"""
    if scope is None:
        return True
    caps = ai_model.capabilities or {}
    raw_scopes = caps.get("scopes")
    if not isinstance(raw_scopes, list) or not raw_scopes:
        return True
    normalized = {str(item).strip().lower() for item in raw_scopes if str(item).strip()}
    if not normalized:
        return True
    return scope in normalized


_VALID_REASONING_EFFORTS = frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max"})


def _build_bailian_settings(ai_model: AiModel) -> OpenAIChatModelSettings:
    caps = ai_model.capabilities or {}
    raw_effort = str(caps.get("reasoningEffort") or "none").strip().lower()
    effort = raw_effort if raw_effort in _VALID_REASONING_EFFORTS else "none"
    max_tokens = int(caps.get("maxOutputTokens") or 16384)
    max_tokens = max(1024, min(131072, max_tokens))
    return OpenAIChatModelSettings(
        timeout=420,
        max_tokens=max_tokens,
        temperature=0.3,
        extra_body={"reasoning_effort": effort},
    )


async def resolve_text_model(
    session: AsyncSession,
    model_id: str | None = None,
    *,
    scope: TextModelScope | None = None,
) -> tuple[Model, str]:
    """
    从数据库读取已启用的文本模型与对应供应商配置（支持 OpenRouter 与阿里云百炼 OpenAI 兼容协议）。
    - 指定 model_id 时精确命中该模型；
    - 未指定 model_id 时，按 scope（canvas / studio）优先匹配作用域内的文本模型，再回退全局默认。
    - 严禁跨供应商串用环境变量 API Key。
    """
    stmt = (
        select(AiModel, AiProvider)
        .join(AiProvider, AiModel.provider_id == AiProvider.id)
        .options(undefer(AiProvider.api_key))
        .where(AiModel.media_type == "text", AiModel.enabled.is_(True), AiProvider.enabled.is_(True))
    )
    if model_id:
        stmt = stmt.where(AiModel.id == model_id)
        row = (await session.execute(stmt)).first()
    else:
        stmt = stmt.order_by(AiModel.is_default.desc(), AiModel.sort, AiModel.id)
        result = await session.execute(stmt)
        if scope is not None and hasattr(result, "all"):
            rows = list(result.all())
            row = next((item for item in rows if model_matches_scope(item[0], scope)), None)
            if row is None and rows:
                row = rows[0]
        else:
            row = result.first()

    if row is None:
        env_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        if not env_key:
            logger.warning("llm_provider_not_configured", requested_model_id=model_id, scope=scope)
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
    adapter = (ai_provider.adapter or "").strip().lower()
    db_key = (ai_provider.api_key or "").strip()

    if adapter in _BAILIAN_ADAPTERS:
        key = db_key or os.getenv("DASHSCOPE_API_KEY", "").strip()
        if not key:
            logger.warning(
                "llm_api_key_missing",
                provider_key=ai_provider.key,
                adapter=adapter,
                model_id=ai_model.id,
            )
            raise AppError(
                503,
                "llm_api_key_missing",
                f"请先在后台为「{ai_provider.display_name}」配置 API 密钥",
            )
        base_url = (ai_provider.base_url or "").strip() or DEFAULT_BAILIAN_BASE_URL
        openai_provider = OpenAIProvider(api_key=key, base_url=base_url)
        bailian_model = BailianChatModel(
            ai_model.upstream_model_id,
            provider=openai_provider,
            profile=BAILIAN_MODEL_PROFILE,
            settings=_build_bailian_settings(ai_model),
        )
        return bailian_model, ai_model.id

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
