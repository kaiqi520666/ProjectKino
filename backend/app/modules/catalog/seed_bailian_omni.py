"""初始化阿里云百炼供应商与 Qwen 3.8 Omni Flash（仅画布），并将 DeepSeek V4.1 Flash 标记为仅短剧。"""

import asyncio
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.session import create_engine
from app.modules.catalog.models import AiModel, AiProvider, TextModelPrice

BAILIAN_PROVIDER_KEY = "bailian"
BAILIAN_PROVIDER_NAME = "阿里云百炼"
BAILIAN_DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"

OMNI_MODEL_ID = "qwen-3.8-omni-flash"
OMNI_UPSTREAM_MODEL = "qwen3.8-omni-flash"
OMNI_DISPLAY_NAME = "Qwen 3.8 Omni Flash"
OMNI_CATEGORY = "Qwen"

# 百炼官方北京区成本：输入 0.8 / 缓存 0.1 / 输出 2.7（元/百万 Token），默认加价 20%
OMNI_INPUT_PRICE = Decimal("0.960000")
OMNI_CACHED_INPUT_PRICE = Decimal("0.120000")
OMNI_OUTPUT_PRICE = Decimal("3.240000")

STUDIO_DEEPSEEK_MODEL_ID = "or-ds-baidu"


async def seed_bailian_omni_model(session: AsyncSession) -> dict[str, object]:
    """
    幂等写入：
    1. 阿里云百炼供应商（默认通用地址，api_key 留空由后台配置；重复执行不覆盖已有地址与密钥）；
    2. Qwen 3.8 Omni Flash 模型（仅画布作用域、全模态输入、默认关闭深度思考）及 +20% 初始积分单价；
    3. 将现有 DeepSeek V4.1 Flash（or-ds-baidu）标记为仅短剧作用域（保留其全局默认给短剧）。
    """
    provider = await session.scalar(select(AiProvider).where(AiProvider.key == BAILIAN_PROVIDER_KEY))
    if provider is None:
        provider = AiProvider(
            key=BAILIAN_PROVIDER_KEY,
            display_name=BAILIAN_PROVIDER_NAME,
            base_url=BAILIAN_DEFAULT_BASE_URL,
            adapter="bailian",
            auth_type="bearer",
            api_key="",
            enabled=True,
            configuration={},
        )
        session.add(provider)
        await session.flush()
    else:
        provider.adapter = "bailian"
        if not (provider.base_url or "").strip():
            provider.base_url = BAILIAN_DEFAULT_BASE_URL

    omni_caps = {
        "scopes": ["canvas"],
        "modalities": ["text", "image", "video", "audio"],
        "reasoningEffort": "none",
        "description": "支持图片、视频、音频全模态反推与画布创作",
    }
    model = await session.scalar(select(AiModel).where(AiModel.id == OMNI_MODEL_ID))
    if model is None:
        model = AiModel(
            id=OMNI_MODEL_ID,
            provider_id=provider.id,
            media_type="text",
            category=OMNI_CATEGORY,
            display_name=OMNI_DISPLAY_NAME,
            upstream_model_id=OMNI_UPSTREAM_MODEL,
            enabled=True,
            upstream_available=True,
            is_default=False,
            is_default_long=False,
            sort=15,
            capabilities=omni_caps,
            defaults={},
            parameter_bindings={},
            configuration={},
        )
        session.add(model)
        await session.flush()
    else:
        model.provider_id = provider.id
        model.upstream_model_id = OMNI_UPSTREAM_MODEL
        merged_caps = dict(model.capabilities or {})
        merged_caps.setdefault("scopes", ["canvas"])
        merged_caps.setdefault("modalities", ["text", "image", "video", "audio"])
        merged_caps.setdefault("reasoningEffort", "none")
        model.capabilities = merged_caps

    price = await session.scalar(
        select(TextModelPrice).where(TextModelPrice.model_id == OMNI_MODEL_ID)
    )
    if price is None:
        session.add(
            TextModelPrice(
                model_id=OMNI_MODEL_ID,
                input_price_per_million=OMNI_INPUT_PRICE,
                cached_input_price_per_million=OMNI_CACHED_INPUT_PRICE,
                output_price_per_million=OMNI_OUTPUT_PRICE,
            )
        )

    studio_model = await session.scalar(
        select(AiModel).where(AiModel.id == STUDIO_DEEPSEEK_MODEL_ID)
    )
    studio_updated = False
    if studio_model is not None:
        caps = dict(studio_model.capabilities or {})
        if not caps.get("scopes"):
            caps["scopes"] = ["studio"]
            studio_model.capabilities = caps
            studio_updated = True

    await session.flush()
    return {
        "providerKey": provider.key,
        "baseUrl": provider.base_url,
        "modelId": model.id,
        "studioScoped": studio_updated,
    }


async def _run() -> None:
    engine = create_engine(Settings())
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessions() as session:
            summary = await seed_bailian_omni_model(session)
            await session.commit()
            print("seed_bailian_omni_model:", summary)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_run())
