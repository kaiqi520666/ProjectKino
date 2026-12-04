from decimal import Decimal

import httpx
import pytest

from app.modules.catalog.models import (
    AiModel,
    AiModelSyncLog,
    AiProvider,
    ImageModelPrice,
    VideoModelPrice,
)
from app.modules.catalog.service import (
    compute_video_price,
    effective_unit_credit_price,
    list_enabled_catalog,
    quote_image_price,
)
from app.modules.catalog.upstream_sync import sync_provider_models_in_session


class _ScalarResult:
    def __init__(self, items):
        self._items = list(items)

    def __iter__(self):
        return iter(self._items)


class _InMemoryCatalogSession:
    def __init__(
        self,
        provider: AiProvider,
        models: list[AiModel],
        video_prices: list[VideoModelPrice],
        image_prices: list[ImageModelPrice] | None = None,
    ) -> None:
        self.provider = provider
        self.models = models
        self.prices = video_prices
        self.image_prices = image_prices or []
        self.logs: list[AiModelSyncLog] = []
        self.committed = 0

    def add(self, obj) -> None:
        if isinstance(obj, AiModelSyncLog):
            self.logs.append(obj)
        elif isinstance(obj, VideoModelPrice):
            self.prices.append(obj)

    async def commit(self) -> None:
        self.committed += 1

    async def scalar(self, stmt):
        sql = str(stmt)
        if "FROM ai_providers" in sql:
            return self.provider
        if "FROM image_model_prices" in sql:
            return self.image_prices[0] if self.image_prices else None
        return None

    async def scalars(self, stmt):
        sql = str(stmt)
        if "FROM ai_models" in sql:
            if "upstream_available IS true" in sql or "upstream_available = true" in sql:
                return _ScalarResult(
                    [m for m in self.models if m.enabled and m.upstream_available and self.provider.enabled]
                )
            return _ScalarResult(self.models)
        if "FROM video_model_prices" in sql:
            return _ScalarResult(self.prices)
        if "FROM image_model_prices" in sql:
            return _ScalarResult(self.image_prices)
        return _ScalarResult([])


def _mock_pricing_client(status_code: int, payload: dict) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/pricing"
        assert request.headers.get("Authorization") == "Bearer test-cc-key"
        return httpx.Response(status_code, json=payload)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_upstream_sync_tracks_availability_and_cost_prices_without_clobbering_adjustment():
    provider = AiProvider(
        id=1,
        key="cc",
        display_name="CC",
        base_url="https://api.meaicc.com/v1",
        api_key="test-cc-key",
        adapter="ccVideoV1",
        enabled=True,
    )
    m1 = AiModel(
        id="cc-sd2-fast-720",
        provider_id=1,
        media_type="video",
        category="Seedance 2.0",
        display_name="Seedance 2.0 极速 720p",
        upstream_model_id="cc-sd2-fast-720",
        enabled=True,
        upstream_available=True,
        is_default=True,
        sort=10,
        capabilities={"resolutions": ["720p"], "minDuration": 4, "maxDuration": 15},
        defaults={"resolution": "720p"},
    )
    m2 = AiModel(
        id="sd-2-c4",
        provider_id=1,
        media_type="video",
        category="Seedance 2.0",
        display_name="Seedance 2.0 C4",
        upstream_model_id="sd-2-c4",
        enabled=True,
        upstream_available=True,
        is_default=False,
        sort=20,
        capabilities={"resolutions": ["720p"], "minDuration": 4, "maxDuration": 15},
        defaults={"resolution": "720p"},
    )
    prices = [
        VideoModelPrice(
            model_id=m1.id,
            rule_key="default",
            unit="call",
            credit_price=Decimal("15"),
            price_adjustment=Decimal("3"),
        ),
        VideoModelPrice(
            model_id=m2.id,
            rule_key="default",
            unit="call",
            credit_price=Decimal("18"),
            price_adjustment=Decimal("-2"),
        ),
    ]
    session = _InMemoryCatalogSession(provider, [m1, m2], prices)

    # 1. Steady state + unknown upstream model -> 0 logs, no auto-create
    async with _mock_pricing_client(
        200,
        {
            "data": [
                {
                    "model_name": "cc-sd2-fast-720",
                    "quota_type": 1,
                    "per_second_billing": False,
                    "model_price": 1.5,
                },
                {
                    "model_name": "sd-2-c4",
                    "quota_type": 1,
                    "per_second_billing": False,
                    "model_price": 1.8,
                },
                {
                    "model_name": "new-untracked-model",
                    "quota_type": 1,
                    "per_second_billing": False,
                    "model_price": 2.0,
                },
            ]
        },
    ) as client:
        res1 = await sync_provider_models_in_session(session, provider_key="cc", http_client=client)  # type: ignore[arg-type]
        assert res1["offline"] == 0
        assert res1["restored"] == 0
        assert res1["priceChanged"] == 0
        assert len(session.logs) == 0
        assert len(session.models) == 2

    # 2. Default model disappears upstream, while sd-2-c4 changes price & unit -> logs offline + price_changed
    #    and preserves price_adjustment (-2)
    async with _mock_pricing_client(
        200,
        {
            "data": [
                {"model_name": "sd-2-c4", "quota_type": 1, "per_second_billing": True, "model_price": 0.25},
            ]
        },
    ) as client:
        res2 = await sync_provider_models_in_session(session, provider_key="cc", http_client=client)  # type: ignore[arg-type]
        assert res2["offline"] == 1
        assert res2["restored"] == 0
        assert res2["priceChanged"] == 1
        assert m1.upstream_available is False
        assert m1.enabled is True
        assert prices[1].credit_price == Decimal("2.5000")
        assert prices[1].unit == "second"
        assert prices[1].price_adjustment == Decimal("-2")
        assert [log.event_type for log in session.logs] == ["offline", "price_changed"]

        catalog = await list_enabled_catalog(session)  # type: ignore[arg-type]
        assert [item.id for item in catalog.video] == ["sd-2-c4"]
        assert catalog.video[0].is_default is True
        # Effective sale price = max(0, 2.5 + (-2)) = 0.5000
        assert catalog.video[0].video_prices[0].credit_price == Decimal("0.5000")

    # 3. Circuit breaker: upstream returns 500 or empty -> does NOT mark sd-2-c4 offline or touch price
    async with _mock_pricing_client(500, {"error": "down"}) as client:
        res3 = await sync_provider_models_in_session(session, provider_key="cc", http_client=client)  # type: ignore[arg-type]
        assert res3["skipped"] is True
        assert m2.upstream_available is True
        assert prices[1].credit_price == Decimal("2.5000")

    async with _mock_pricing_client(200, {"data": []}) as client:
        res4 = await sync_provider_models_in_session(session, provider_key="cc", http_client=client)  # type: ignore[arg-type]
        assert res4["skipped"] is True
        assert m2.upstream_available is True

    # 4. Model comes back upstream with 1.45 RMB (14.5 credits) -> restored + price_changed, keeps +3 adj
    async with _mock_pricing_client(
        200,
        {
            "data": [
                {
                    "model_name": "cc-sd2-fast-720",
                    "quota_type": 1,
                    "per_second_billing": False,
                    "model_price": 1.45,
                },
                {
                    "model_name": "sd-2-c4",
                    "quota_type": 1,
                    "per_second_billing": True,
                    "model_price": 0.25,
                },
            ]
        },
    ) as client:
        res5 = await sync_provider_models_in_session(session, provider_key="cc", http_client=client)  # type: ignore[arg-type]
        assert res5["restored"] == 1
        assert res5["priceChanged"] == 1
        assert m1.upstream_available is True
        assert prices[0].credit_price == Decimal("14.5000")
        assert prices[0].price_adjustment == Decimal("3")

        catalog = await list_enabled_catalog(session)  # type: ignore[arg-type]
        assert [item.id for item in catalog.video] == ["cc-sd2-fast-720", "sd-2-c4"]
        assert catalog.video[0].is_default is True
        assert catalog.video[0].video_prices[0].credit_price == Decimal("17.5000")


@pytest.mark.asyncio
async def test_price_adjustment_positive_negative_and_zero_floor_for_image_and_video():
    assert effective_unit_credit_price(Decimal("14.5"), Decimal("3.5")) == Decimal("18.0000")
    assert effective_unit_credit_price(Decimal("14.5"), Decimal("-4.5")) == Decimal("10.0000")
    assert effective_unit_credit_price(Decimal("10"), Decimal("-15")) == Decimal("0.0000")

    vp_sec = VideoModelPrice(
        model_id="cc-sd2.5-720",
        rule_key="default",
        unit="second",
        credit_price=Decimal("2.3"),
        price_adjustment=Decimal("0.5"),
    )
    total_v, snap_v = compute_video_price(vp_sec, duration_seconds=10, usage_multiplier=Decimal("1.0"))
    assert total_v == Decimal("28.0000")
    assert snap_v["costPrice"] == "2.3"
    assert snap_v["priceAdjustment"] == "0.5"
    assert snap_v["salePrice"] == "2.8000"

    vp_free = VideoModelPrice(
        model_id="promo",
        rule_key="default",
        unit="call",
        credit_price=Decimal("12"),
        price_adjustment=Decimal("-20"),
    )
    total_free, snap_free = compute_video_price(vp_free, duration_seconds=15)
    assert total_free == Decimal("0.0000")
    assert snap_free["salePrice"] == "0.0000"

    img_row = ImageModelPrice(
        model_id="gpt-image-2",
        tier="2k",
        credit_price=Decimal("6"),
        price_adjustment=Decimal("2.5"),
    )
    provider = AiProvider(
        id=2,
        key="cangyuan",
        display_name="Cangyuan",
        base_url="https://img.example.com",
        api_key="k",
        adapter="cangyuanImageV1",
        enabled=True,
    )
    session = _InMemoryCatalogSession(provider, [], [], image_prices=[img_row])
    total_img, snap_img = await quote_image_price(
        session,  # type: ignore[arg-type]
        model_id="gpt-image-2",
        tier="2k",
        usage_multiplier=Decimal("0.8"),
    )
    assert total_img == Decimal("6.8000")
    assert snap_img["costPrice"] == "6"
    assert snap_img["priceAdjustment"] == "2.5"
    assert snap_img["salePrice"] == "8.5000"
