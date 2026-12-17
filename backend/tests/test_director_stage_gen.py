from __future__ import annotations

import json
import math
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.api.v1 import canvases as canvases_api
from app.modules.canvas.schemas import CanvasDirectorStageRequest
from app.modules.llm_engine.director_stage_gen import (
    DirectorStagePlanOut,
    generate_director_stage,
    merge_and_sanitize_director_stage,
)
from app.modules.llm_engine.script_gen import skill_instructions


def test_stage_director_3d_skill_loads() -> None:
    text = skill_instructions("stage-director-3d")
    assert "右手 Y-Up 坐标系" in text
    assert "posePreset" in text
    assert "dolly_in" in text


def test_director_stage_request_validation() -> None:
    req = CanvasDirectorStageRequest(
        prompt="  双人雨夜对峙过肩镜头  ",
        mode="edit",
        referenceImageUrls=["https://cdn.example.com/ref1.png"],
    )
    assert req.prompt == "双人雨夜对峙过肩镜头"
    assert req.reference_image_urls == ["https://cdn.example.com/ref1.png"]

    with pytest.raises(ValidationError):
        CanvasDirectorStageRequest(prompt="   ")

    with pytest.raises(ValidationError):
        CanvasDirectorStageRequest(
            prompt="搭景",
            referenceImageUrls=["data:image/png;base64,abc"],
        )

    with pytest.raises(ValidationError):
        CanvasDirectorStageRequest(
            prompt="搭景",
            referenceImageUrls=[
                "https://a.com/1.png",
                "https://a.com/2.png",
                "https://a.com/3.png",
                "https://a.com/4.png",
            ],
        )


def test_merge_and_sanitize_preserves_user_media_and_clamps_and_separates() -> None:
    plan = DirectorStagePlanOut.model_validate(
        {
            "aspectRatio": "9:16",
            "activeCameraId": "missing_cam",
            "environment": {
                "skyColor": "not-a-color",
                "groundOpacity": 0.6,
                "ambientIntensity": 0.9,
                "keyLightIntensity": 1.6,
                "keyLightAzimuth": 60,
                "keyLightElevation": 45,
            },
            "characters": [
                {
                    "id": "char_keep",
                    "name": "女刑警",
                    "color": "#5B8DEF",
                    "position": {"x": 0.0, "y": 0.0, "z": 0.0},
                    "rotation": {"x": 0.0, "y": 1.57, "z": 0.0},
                    "scale": 1.0,
                    "posePreset": "standing",
                },
                {
                    "id": "char_b",
                    "name": "嫌疑人",
                    "color": "#ec6f66",
                    "position": {"x": 0.1, "y": 0.0, "z": 0.0},
                    "rotation": {"x": 0.0, "y": -1.57, "z": 0.0},
                    "scale": 1.0,
                    "posePreset": "sitting",
                },
            ],
            "props": [
                {
                    "id": "prop_table",
                    "name": "审讯桌",
                    "shape": "box",
                    "position": {"x": 0.0, "y": 0.375, "z": 0.0},
                    "rotation": {"x": 0.0, "y": 0.0, "z": 0.0},
                    "scale": {"x": 1.6, "y": 0.75, "z": 0.8},
                    "color": "#475569",
                }
            ],
            "cameras": [
                {
                    "id": "cam_ots",
                    "name": "过肩机位",
                    "position": {"x": 0.0, "y": 1.5, "z": 0.0},
                    "lookAt": {"x": 0.0, "y": 1.5, "z": 0.0},
                    "followCharacterId": "non_existent",
                    "fov": 42,
                    "motion": {
                        "preset": "dolly_in",
                        "durationSeconds": 6,
                        "intensity": 0.8,
                        "direction": 1,
                        "easing": "smooth",
                    },
                }
            ],
            "summary": "已搭建双人审讯室对峙构图",
        }
    )

    current_scene = {
        "schemaVersion": 1,
        "aspectRatio": "16:9",
        "environment": {
            "panoramaUrl": "https://cdn.example.com/pano.jpg",
            "hideHelpersOnExport": False,
        },
        "characters": [
            {
                "id": "char_keep",
                "posePreset": "standing",
                "poseOverrides": {"head": {"x": 0.1, "y": 0.2, "z": 0.0}},
                "hiddenParts": ["leftForeArm"],
            }
        ],
        "shots": [{"id": "shot_1", "name": "镜头1", "previewUrl": "https://cdn.example.com/s1.png"}],
        "previewUrl": "https://cdn.example.com/prev.png",
        "previewKey": "canvases/prev.png",
    }

    merged = merge_and_sanitize_director_stage(plan, mode="edit", current_scene=current_scene)

    # 严格保留用户全景图、辅助开关、历史快照与节点封面
    assert merged["environment"]["panoramaUrl"] == "https://cdn.example.com/pano.jpg"
    assert merged["environment"]["hideHelpersOnExport"] is False
    assert merged["environment"]["skyColor"] == "#141821"
    assert merged["shots"] == current_scene["shots"]
    assert merged["previewUrl"] == "https://cdn.example.com/prev.png"
    assert merged["previewKey"] == "canvases/prev.png"

    # 同 ID 同姿态保留关节微调
    assert merged["characters"][0]["poseOverrides"] == {"head": {"x": 0.1, "y": 0.2, "z": 0.0}}
    assert merged["characters"][0]["hiddenParts"] == ["leftForeArm"]

    # 重合角色被确定性推开至安全间距
    p1 = merged["characters"][0]["position"]
    p2 = merged["characters"][1]["position"]
    assert math.hypot(p2["x"] - p1["x"], p2["z"] - p1["z"]) >= 0.78

    # 机位校验：activeCameraId 回落首机位，无效 followCharacterId 清空，重合 position/lookAt 自动拉开
    assert merged["activeCameraId"] == "cam_ots"
    cam = merged["cameras"][0]
    assert cam["followCharacterId"] is None
    assert math.dist(
        (cam["position"]["x"], cam["position"]["y"], cam["position"]["z"]),
        (cam["lookAt"]["x"], cam["lookAt"]["y"], cam["lookAt"]["z"]),
    ) >= 0.25


@pytest.mark.asyncio
async def test_generate_director_stage_supports_multimodal_fallback_to_text() -> None:
    calls = 0

    def responder(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ModelHTTPError(
                status_code=400,
                model_name="text-only",
                body="model does not support image input",
            )
        payload = {
            "aspectRatio": "16:9",
            "activeCameraId": "cam_1",
            "environment": {
                "skyColor": "#0f172a",
                "groundOpacity": 0.4,
                "ambientIntensity": 0.6,
                "keyLightIntensity": 1.4,
                "keyLightAzimuth": 35,
                "keyLightElevation": 40,
            },
            "characters": [
                {
                    "id": "char_1",
                    "name": "剑客",
                    "color": "#5b8def",
                    "position": {"x": -1.2, "y": 0.0, "z": 0.0},
                    "rotation": {"x": 0.0, "y": 1.57, "z": 0.0},
                    "scale": 1.0,
                    "posePreset": "fighting",
                }
            ],
            "props": [],
            "cameras": [
                {
                    "id": "cam_1",
                    "name": "主机位",
                    "position": {"x": 0.0, "y": 1.4, "z": 3.8},
                    "lookAt": {"x": -1.2, "y": 1.2, "z": 0.0},
                    "followCharacterId": "char_1",
                    "fov": 45,
                    "motion": {
                        "preset": "orbit",
                        "durationSeconds": 5,
                        "intensity": 1.0,
                        "direction": 1,
                        "easing": "smooth",
                    },
                }
            ],
            "summary": "已搭建剑客战斗环绕机位",
        }
        return ModelResponse(parts=[TextPart(json.dumps(payload, ensure_ascii=False))])

    result = await generate_director_stage(
        FunctionModel(responder),
        prompt="雨夜剑客持剑准备战斗，环绕运镜",
        mode="replace",
        reference_image_urls=["https://cdn.example.com/sword-ref.jpg"],
    )
    assert calls == 2
    assert result.used_vision_fallback is True
    assert result.summary == "已搭建剑客战斗环绕机位"
    assert result.scene["characters"][0]["posePreset"] == "fighting"
    assert result.scene["cameras"][0]["followCharacterId"] == "char_1"


@pytest.mark.asyncio
async def test_director_stage_endpoint_checks_balance_and_charges(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[str, dict]] = []
    canvas_id = uuid4()

    class _StubSession:
        def __init__(self) -> None:
            self.committed = False

        async def commit(self) -> None:
            self.committed = True

    async def fake_get_user_canvas(_session, *, canvas_id, user_id, for_update=False):
        events.append(("canvas", {"canvas_id": canvas_id, "user_id": user_id, "for_update": for_update}))
        return SimpleNamespace(id=canvas_id, name="测试导演画布")

    async def fake_assert_balance(_session, user_id: int) -> None:
        events.append(("balance", {"user_id": user_id}))

    async def fake_resolve_model(_session, model_id=None, *, scope=None):
        events.append(("model", {"model_id": model_id, "scope": scope}))

        def responder(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            payload = {
                "aspectRatio": "16:9",
                "activeCameraId": "cam_main",
                "environment": {
                    "skyColor": "#141821",
                    "groundOpacity": 0.45,
                    "ambientIntensity": 0.75,
                    "keyLightIntensity": 1.35,
                    "keyLightAzimuth": 42,
                    "keyLightElevation": 48,
                },
                "characters": [],
                "props": [],
                "cameras": [
                    {
                        "id": "cam_main",
                        "name": "主机位",
                        "position": {"x": 0.0, "y": 1.6, "z": 4.2},
                        "lookAt": {"x": 0.0, "y": 1.2, "z": 0.0},
                        "followCharacterId": None,
                        "fov": 50,
                        "motion": {
                            "preset": "dolly_in",
                            "durationSeconds": 5,
                            "intensity": 1.0,
                            "direction": 1,
                            "easing": "smooth",
                        },
                    }
                ],
                "summary": "已调整主机位为缓慢推镜",
            }
            return ModelResponse(parts=[TextPart(json.dumps(payload, ensure_ascii=False))])

        return FunctionModel(responder), "or-ds-baidu"

    async def fake_charge(_session, **kwargs):
        events.append(("charge", kwargs))
        return SimpleNamespace(token_usage={"modelId": kwargs["model_id"], "cost": "0.0100"})

    monkeypatch.setattr(canvases_api, "get_user_canvas", fake_get_user_canvas)
    monkeypatch.setattr(canvases_api, "assert_llm_balance_positive", fake_assert_balance)
    monkeypatch.setattr(canvases_api, "resolve_text_model", fake_resolve_model)
    monkeypatch.setattr(canvases_api, "charge_llm_usage", fake_charge)

    session = _StubSession()
    user = SimpleNamespace(id=7)
    body = CanvasDirectorStageRequest(prompt="主机位改为缓慢推镜", mode="edit", modelId="or-ds-baidu")

    resp = await canvases_api.generate_director_stage_endpoint(
        canvas_id=canvas_id,
        node_id="director_1",
        body=body,
        idempotency_key="req-abc-123",
        user=user,  # type: ignore[arg-type]
        session=session,  # type: ignore[arg-type]
    )

    assert resp.data.summary == "已调整主机位为缓慢推镜"
    assert resp.data.model_id == "or-ds-baidu"
    assert resp.data.scene["cameras"][0]["motion"]["preset"] == "dolly_in"
    assert session.committed is True
    assert events[0] == ("canvas", {"canvas_id": canvas_id, "user_id": 7, "for_update": False})
    assert events[1] == ("balance", {"user_id": 7})
    assert events[2] == ("model", {"model_id": "or-ds-baidu", "scope": "canvas"})
    assert events[3][0] == "charge"
    assert events[3][1]["idempotency_key"] == "director_stage:7:req-abc-123"
    assert "3D 导演台 AI 搭景" in events[3][1]["reason"]
