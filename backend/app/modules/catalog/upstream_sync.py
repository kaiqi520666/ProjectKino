"""上游模型状态与成本价 5 分钟轮询监控器（基于单次 GET /api/pricing，仅监控已配置模型，仅记录变动）。"""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import undefer

from app.modules.catalog.models import AiModel, AiModelSyncLog, AiProvider, VideoModelPrice
from app.modules.catalog.service import effective_unit_credit_price

logger = structlog.get_logger(__name__)

CREDITS_PER_YUAN = Decimal("10")
_QUANT = Decimal("0.0001")


@dataclass(frozen=True)
class UpstreamModelPricing:
    model_name: str
    unit: Literal["call", "second"] | None = None
    cost_credits: Decimal | None = None


def _build_pricing_url(base_url: str) -> str:
    stripped = base_url.rstrip("/")
    if stripped.endswith("/v1"):
        stripped = stripped[:-3]
    return f"{stripped}/api/pricing"


def _fmt_credit(value: Decimal) -> str:
    normalized = format(value.normalize(), "f")
    if "." in normalized:
        normalized = normalized.rstrip("0").rstrip(".")
    return normalized or "0"


def _unit_label(unit: str) -> str:
    return "秒" if unit == "second" else "条"


def _parse_pricing_item(item: dict[str, Any]) -> UpstreamModelPricing | None:
    name = str(item.get("model_name") or item.get("id") or "").strip()
    if not name:
        return None
    quota_type = item.get("quota_type")
    raw_price = item.get("model_price")
    unit: Literal["call", "second"] | None = None
    cost_credits: Decimal | None = None
    if quota_type == 1 and raw_price is not None and not isinstance(raw_price, bool):
        try:
            rmb = Decimal(str(raw_price))
        except InvalidOperation:
            rmb = Decimal("0")
        if rmb > 0:
            cost_credits = (rmb * CREDITS_PER_YUAN).quantize(_QUANT, rounding=ROUND_HALF_UP)
            unit = "second" if bool(item.get("per_second_billing")) else "call"
    return UpstreamModelPricing(model_name=name, unit=unit, cost_credits=cost_credits)


async def fetch_upstream_pricing(
    *,
    base_url: str,
    api_key: str,
    http_client: httpx.AsyncClient | None = None,
    timeout_seconds: float = 15.0,
) -> dict[str, UpstreamModelPricing]:
    """
    单次请求上游 `GET {root}/api/pricing`，同时返回在线模型集合及成本单价/计费方式。
    若网络异常、状态码非 200 或返回空列表则抛出 ValueError，由调用方熔断跳过本轮以防误杀。
    """
    url = _build_pricing_url(base_url)
    headers = {"Authorization": f"Bearer {api_key.strip()}", "Accept": "application/json"}

    if http_client is not None:
        resp = await http_client.get(url, headers=headers, timeout=timeout_seconds)
    else:
        async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=False) as client:
            resp = await client.get(url, headers=headers)

    if resp.status_code != 200:
        raise ValueError(f"upstream /api/pricing returned HTTP {resp.status_code}")

    payload = resp.json()
    raw_items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(raw_items, list) or len(raw_items) == 0:
        raise ValueError("upstream /api/pricing returned empty data list")

    pricing_map: dict[str, UpstreamModelPricing] = {}
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        parsed = _parse_pricing_item(item)
        if parsed is not None:
            pricing_map[parsed.model_name] = parsed

    if not pricing_map:
        raise ValueError("upstream /api/pricing returned no valid model entries")
    return pricing_map


async def sync_provider_models_in_session(
    session: AsyncSession,
    *,
    provider_key: str = "cc",
    http_client: httpx.AsyncClient | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    在已有 AsyncSession 中对指定供应商执行一次上游可用性与成本价同步：
    - 单次请求 GET /api/pricing 同时获取在线状态、成本价（人民币 × 10）与计费单位（按条/按秒）
    - 仅监控本地 ai_models 中已添加的该供应商模型（忽略上游未录入的新模型）
    - 上游异常或返回空列表时熔断跳过，绝不误标下架或清零价格
    - 仅更新成本价 credit_price 与 unit，绝不覆盖运营设置的 price_adjustment（调价积分）
    - 仅在上下架状态或成本价/计费单位发生真实变化时写入 ai_model_sync_logs
    """
    provider = await session.scalar(
        select(AiProvider)
        .options(undefer(AiProvider.api_key))
        .where(AiProvider.key == provider_key)
    )
    if provider is None:
        return {"providerKey": provider_key, "skipped": True, "reason": "provider_not_found"}
    if not provider.enabled or not (provider.api_key or "").strip() or not (provider.base_url or "").strip():
        return {"providerKey": provider_key, "skipped": True, "reason": "provider_not_configured"}

    models = list(
        await session.scalars(select(AiModel).where(AiModel.provider_id == provider.id))
    )
    if not models:
        return {
            "providerKey": provider_key,
            "checked": 0,
            "offline": 0,
            "restored": 0,
            "priceChanged": 0,
            "skipped": False,
        }

    try:
        upstream_map = await fetch_upstream_pricing(
            base_url=provider.base_url,
            api_key=provider.api_key,
            http_client=http_client,
        )
    except Exception as exc:
        logger.warning("upstream_model_sync_skipped", provider=provider_key, error=str(exc))
        return {
            "providerKey": provider_key,
            "skipped": True,
            "reason": str(exc),
            "checked": len(models),
            "offline": 0,
            "restored": 0,
            "priceChanged": 0,
        }

    video_model_ids = [m.id for m in models if m.media_type == "video"]
    video_price_by_model: dict[str, VideoModelPrice] = {}
    if video_model_ids:
        for vp in await session.scalars(
            select(VideoModelPrice).where(VideoModelPrice.model_id.in_(video_model_ids))
        ):
            existing = video_price_by_model.get(vp.model_id)
            if existing is None or vp.rule_key == "default":
                video_price_by_model[vp.model_id] = vp

    current = now or datetime.now(UTC)
    offline_count = 0
    restored_count = 0
    price_changed_count = 0

    for model in models:
        upstream = upstream_map.get(model.upstream_model_id)
        is_online = upstream is not None
        model.last_synced_at = current

        if model.upstream_available and not is_online:
            model.upstream_available = False
            offline_count += 1
            session.add(
                AiModelSyncLog(
                    provider_key=provider.key,
                    model_id=model.id,
                    upstream_model_id=model.upstream_model_id,
                    event_type="offline",
                    summary=(
                        f"上游已下架 {model.upstream_model_id}（{model.display_name}），"
                        "前端已自动隐藏并禁止下单"
                    ),
                )
            )
        elif not model.upstream_available and is_online:
            model.upstream_available = True
            restored_count += 1
            session.add(
                AiModelSyncLog(
                    provider_key=provider.key,
                    model_id=model.id,
                    upstream_model_id=model.upstream_model_id,
                    event_type="restored",
                    summary=f"上游已恢复 {model.upstream_model_id}（{model.display_name}）",
                )
            )

        if (
            upstream is not None
            and model.media_type == "video"
            and upstream.cost_credits is not None
            and upstream.unit is not None
        ):
            vp = video_price_by_model.get(model.id)
            if vp is None:
                vp = VideoModelPrice(
                    model_id=model.id,
                    rule_key="default",
                    unit=upstream.unit,
                    credit_price=upstream.cost_credits,
                    price_adjustment=Decimal("0"),
                )
                session.add(vp)
                video_price_by_model[model.id] = vp
                price_changed_count += 1
                sale_price = effective_unit_credit_price(vp.credit_price, vp.price_adjustment)
                session.add(
                    AiModelSyncLog(
                        provider_key=provider.key,
                        model_id=model.id,
                        upstream_model_id=model.upstream_model_id,
                        event_type="price_changed",
                        summary=(
                            f"同步初始成本 {model.upstream_model_id}（{model.display_name}）："
                            f"{_fmt_credit(vp.credit_price)} 积分/{_unit_label(vp.unit)}"
                            f"（当前售价 {_fmt_credit(sale_price)} 积分/{_unit_label(vp.unit)}）"
                        ),
                    )
                )
            else:
                old_cost = vp.credit_price.quantize(_QUANT, rounding=ROUND_HALF_UP)
                old_unit = vp.unit
                if old_cost != upstream.cost_credits or old_unit != upstream.unit:
                    vp.credit_price = upstream.cost_credits
                    vp.unit = upstream.unit
                    price_changed_count += 1
                    sale_price = effective_unit_credit_price(vp.credit_price, vp.price_adjustment)
                    session.add(
                        AiModelSyncLog(
                            provider_key=provider.key,
                            model_id=model.id,
                            upstream_model_id=model.upstream_model_id,
                            event_type="price_changed",
                            summary=(
                                f"上游价格变动 {model.upstream_model_id}（{model.display_name}）："
                                f"成本 {_fmt_credit(old_cost)} 积分/{_unit_label(old_unit)} → "
                                f"{_fmt_credit(vp.credit_price)} 积分/{_unit_label(vp.unit)}"
                                f"（当前售价 {_fmt_credit(sale_price)} 积分/{_unit_label(vp.unit)}）"
                            ),
                        )
                    )

    await session.commit()
    result = {
        "providerKey": provider.key,
        "skipped": False,
        "checked": len(models),
        "upstreamCount": len(upstream_map),
        "offline": offline_count,
        "restored": restored_count,
        "priceChanged": price_changed_count,
    }
    if offline_count > 0 or restored_count > 0 or price_changed_count > 0:
        logger.info("upstream_model_sync_changes", **result)
    return result


async def sync_provider_models_once(
    *,
    sessions: async_sessionmaker[AsyncSession],
    redis: Any,
    settings: Any,
    provider_key: str = "cc",
    http_client: httpx.AsyncClient | None = None,
    use_lock: bool = True,
) -> dict[str, Any]:
    if use_lock and redis is not None:
        lock_key = f"{settings.redis_key_prefix}upstream_sync:{provider_key}:lock"
        acquired = await redis.set(lock_key, "1", nx=True, ex=280)
        if not acquired:
            return {"providerKey": provider_key, "skipped": True, "reason": "locked"}

    async with sessions() as session:
        return await sync_provider_models_in_session(
            session,
            provider_key=provider_key,
            http_client=http_client,
        )


async def upstream_sync_loop(
    *,
    sessions: async_sessionmaker[AsyncSession],
    redis: Any,
    settings: Any,
    http_client: httpx.AsyncClient | None = None,
    provider_key: str = "cc",
    interval_seconds: float = 300.0,
) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await sync_provider_models_once(
                sessions=sessions,
                redis=redis,
                settings=settings,
                provider_key=provider_key,
                http_client=http_client,
                use_lock=True,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("upstream_model_sync_loop_error", provider=provider_key)
