from typing import Any

import pytest
from pydantic_ai import AudioUrl, ImageUrl, VideoUrl
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.openrouter import OpenRouterModel

from app.core.errors import AppError
from app.modules.canvas.generation import (
    generate_canvas_text,
    resolve_canvas_generation_inputs,
)
from app.modules.canvas.schemas import CanvasGenerateRequest
from app.modules.catalog.models import AiModel, AiProvider
from app.modules.llm_engine.provider import (
    BEAT_SHEET_MODEL_SETTINGS,
    MODEL_SETTINGS,
    PLANNING_MODEL_SETTINGS,
    STRICT_JSON_MODEL_SETTINGS,
    WRITER_MODEL_SETTINGS,
    BailianChatModel,
    resolve_text_model,
)


class _FakeExecuteResult:
    def __init__(self, rows: Any) -> None:
        if rows is None:
            self._rows: list[Any] = []
        elif isinstance(rows, list):
            self._rows = rows
        else:
            self._rows = [rows]

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def all(self) -> list[Any]:
        return list(self._rows)


class _FakeSession:
    def __init__(self, row: Any) -> None:
        self._row = row

    async def execute(self, _stmt: Any) -> _FakeExecuteResult:
        return _FakeExecuteResult(self._row)


def _make_openrouter_row(api_key: str) -> tuple[AiModel, AiProvider]:
    provider = AiProvider(
        id=4,
        key="openrouter",
        display_name="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        adapter="openrouter",
        auth_type="bearer",
        api_key=api_key,
        enabled=True,
        configuration={"appTitle": "FrameDrama"},
    )
    model = AiModel(
        id="or-ds-baidu",
        provider_id=4,
        media_type="text",
        category="OpenRouter",
        display_name="DeepSeek V4.1 Flash (OpenRouter)",
        upstream_model_id="@preset/ds-baidu",
        enabled=True,
        upstream_available=True,
        is_default=True,
        sort=10,
        capabilities={},
        defaults={},
        configuration={},
    )
    return model, provider


@pytest.mark.asyncio
async def test_resolve_text_model_uses_openrouter_preset_and_disables_reasoning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    session = _FakeSession(_make_openrouter_row(api_key="sk-or-v1-test-key"))

    model, model_id = await resolve_text_model(session)  # type: ignore[arg-type]

    assert isinstance(model, OpenRouterModel)
    assert model_id == "or-ds-baidu"
    assert model.model_name == "@preset/ds-baidu"
    assert MODEL_SETTINGS.get("max_tokens") == 32768
    assert MODEL_SETTINGS.get("temperature") == 0.25
    assert STRICT_JSON_MODEL_SETTINGS is MODEL_SETTINGS
    assert MODEL_SETTINGS.get("openrouter_reasoning") == {"enabled": False}
    assert PLANNING_MODEL_SETTINGS.get("temperature") == 0.45
    assert PLANNING_MODEL_SETTINGS.get("openrouter_reasoning") == {"enabled": True, "effort": "medium"}
    assert BEAT_SHEET_MODEL_SETTINGS.get("temperature") == 0.35
    assert BEAT_SHEET_MODEL_SETTINGS.get("openrouter_reasoning") == {"enabled": True, "effort": "low"}
    assert WRITER_MODEL_SETTINGS.get("temperature") == 0.75
    assert WRITER_MODEL_SETTINGS.get("openrouter_reasoning") == {"enabled": True, "effort": "low"}
    assert MODEL_SETTINGS.get("openrouter_usage") == {"include": True}


@pytest.mark.asyncio
async def test_resolve_text_model_never_falls_back_to_deepseek_env_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-deepseek-should-not-leak")
    session = _FakeSession(_make_openrouter_row(api_key=""))

    with pytest.raises(AppError) as exc_info:
        await resolve_text_model(session)  # type: ignore[arg-type]

    assert exc_info.value.status_code == 503
    assert exc_info.value.code == "llm_api_key_missing"


def _make_bailian_row(api_key: str) -> tuple[AiModel, AiProvider]:
    provider = AiProvider(
        id=9,
        key="bailian",
        display_name="阿里云百炼",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        adapter="bailian",
        auth_type="bearer",
        api_key=api_key,
        enabled=True,
        configuration={},
    )
    model = AiModel(
        id="qwen-3.8-omni-flash",
        provider_id=9,
        media_type="text",
        category="Qwen",
        display_name="Qwen 3.8 Omni Flash",
        upstream_model_id="qwen3.8-omni-flash",
        enabled=True,
        upstream_available=True,
        is_default=False,
        sort=15,
        capabilities={
            "scopes": ["canvas"],
            "modalities": ["text", "image", "video", "audio"],
            "reasoningEffort": "none",
        },
        defaults={},
        configuration={},
    )
    return model, provider


@pytest.mark.asyncio
async def test_resolve_text_model_routes_by_scope_and_maps_bailian_multimodal_urls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)

    ds_model, ds_provider = _make_openrouter_row(api_key="sk-or-test")
    ds_model.capabilities = {"scopes": ["studio"]}
    qwen_model, qwen_provider = _make_bailian_row(api_key="sk-bailian-test")
    session = _FakeSession([(ds_model, ds_provider), (qwen_model, qwen_provider)])

    canvas_model, canvas_id = await resolve_text_model(session, scope="canvas")  # type: ignore[arg-type]
    assert isinstance(canvas_model, BailianChatModel)
    assert canvas_id == "qwen-3.8-omni-flash"
    assert canvas_model.model_name == "qwen3.8-omni-flash"
    assert canvas_model.settings is not None
    assert canvas_model.settings.get("extra_body") == {"reasoning_effort": "none"}

    video_part = await canvas_model._map_video_url_item(
        VideoUrl(url="https://image.nodepass.net/framedrama/1/videos/clip.mp4")
    )
    assert video_part == {
        "type": "video_url",
        "video_url": {"url": "https://image.nodepass.net/framedrama/1/videos/clip.mp4"},
    }

    import app.modules.llm_engine.provider as provider_mod

    seen_downloads: list[tuple[str, int]] = []

    async def fake_download(
        url: str,
        *,
        max_bytes: int,
        fallback_mime: str,
        request_timeout_s: float = 15.0,
    ) -> str | None:
        seen_downloads.append((url, max_bytes))
        if "huge" in url:
            return None
        return f"data:{fallback_mime};base64,QUJD"

    monkeypatch.setattr(provider_mod, "_download_media_as_data_uri", fake_download)

    img_part = await canvas_model._map_image_url_item(
        ImageUrl(url="https://image.nodepass.net/framedrama/1/images/shot.png")
    )
    assert img_part == {
        "type": "image_url",
        "image_url": {"url": "data:image/jpeg;base64,QUJD"},
    }
    assert seen_downloads[0][0].endswith(
        "?x-oss-process=image/resize,w_1440,m_lfit/format,jpg/quality,q_90"
    )

    audio_part = await canvas_model._map_audio_url_item(
        AudioUrl(url="https://image.nodepass.net/framedrama/1/audios/voice.wav")
    )
    assert audio_part == {
        "type": "input_audio",
        "input_audio": {
            "data": "data:audio/wav;base64,QUJD",
            "format": "wav",
        },
    }

    # 超 7MB 或下载失败时自动回退公网 URL
    huge_audio = await canvas_model._map_audio_url_item(
        AudioUrl(url="https://image.nodepass.net/framedrama/1/audios/huge.mp3")
    )
    assert huge_audio == {
        "type": "input_audio",
        "input_audio": {
            "data": "https://image.nodepass.net/framedrama/1/audios/huge.mp3",
            "format": "mp3",
        },
    }

    studio_model, studio_id = await resolve_text_model(session, scope="studio")  # type: ignore[arg-type]
    assert isinstance(studio_model, OpenRouterModel)
    assert studio_id == "or-ds-baidu"


@pytest.mark.asyncio
async def test_bailian_model_never_falls_back_to_openrouter_env_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-should-not-leak")
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    session = _FakeSession([_make_bailian_row(api_key="")])

    with pytest.raises(AppError) as exc_info:
        await resolve_text_model(session, scope="canvas")  # type: ignore[arg-type]

    assert exc_info.value.status_code == 503
    assert exc_info.value.code == "llm_api_key_missing"


@pytest.mark.asyncio
async def test_canvas_text_resolves_and_passes_video_and_audio_refs() -> None:
    req = CanvasGenerateRequest.model_validate(
        {
            "kind": "text",
            "prompt": "",
            "references": [
                {
                    "nodeId": "vid-1",
                    "kind": "video",
                    "title": "霓虹巷战片段",
                    "mediaUrl": "https://image.nodepass.net/framedrama/1/videos/alley.mp4",
                },
                {
                    "nodeId": "aud-1",
                    "kind": "audio",
                    "title": "雨声对白",
                    "mediaUrl": "https://image.nodepass.net/framedrama/1/audios/rain.mp3",
                },
            ],
        }
    )
    resolved = resolve_canvas_generation_inputs(req)
    assert len(resolved.reference_videos) == 1
    assert len(resolved.reference_audios) == 1

    captured: list[Any] = []

    def responder(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        captured.extend(messages[0].parts)
        return ModelResponse(parts=[TextPart("反推分镜：雨夜霓虹巷口低角度环绕推镜。")])

    output = await generate_canvas_text(
        FunctionModel(responder),
        prompt=resolved.resolved_prompt,
        reference_videos=resolved.reference_videos,
        reference_audios=resolved.reference_audios,
    )
    assert "反推分镜" in output
    content = captured[0].content
    assert isinstance(content, list)
    assert any(isinstance(part, VideoUrl) for part in content)
    assert any(isinstance(part, AudioUrl) for part in content)
