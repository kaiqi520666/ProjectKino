from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.api.v1.projects import core as projects_core
from app.modules.llm_engine.story_assist import (
    STORY_ASSIST_GENRES,
    STORY_ASSIST_MODEL_SETTINGS,
    assist_story_idea,
)
from app.modules.studio.schemas import AssistStoryRequest

_SAMPLE_STORY = (
    "暴雨倾盆的古石桥上，素白长衫剑客沈孤舟拦住玄黑劲装刺客影七，两人围绕青钢长剑与精钢双短刃展开凌厉交锋，"
    "冷青雷光映出彼此旧日恩怨。后半场直接转入烛火摇曳的荒庙大殿，暖橙烛光与门外冷雨交织，"
    "两人在朱红木柱间再度短兵相接，剑锋与双短刃碰撞出耀眼火星，一招交错后背身伫立，"
    "远处惊雷炸响，两人同时回眸凝视，留下强烈悬念。"
)


def test_assist_story_request_validates_and_deduplicates_genres() -> None:
    req = AssistStoryRequest(
        genres=[" 古装 ", "悬疑", "古装", "动作"],
        visualStyle=" live-action ",
        language="zh-CN",
    )
    assert req.genres == ["古装", "悬疑", "动作"]
    assert req.visual_style == "live-action"

    with pytest.raises(ValidationError):
        AssistStoryRequest(genres=[])

    with pytest.raises(ValidationError):
        AssistStoryRequest(genres=["古装", "悬疑", "动作", "科幻"])

    with pytest.raises(ValidationError):
        AssistStoryRequest(genres=["不存在的题材"])

    assert len(STORY_ASSIST_GENRES) == 24
    assert STORY_ASSIST_MODEL_SETTINGS["openrouter_reasoning"] == {
        "enabled": True,
        "effort": "low",
    }
    assert STORY_ASSIST_MODEL_SETTINGS["temperature"] == 0.45


@pytest.mark.asyncio
async def test_assist_story_idea_retries_on_extra_props_and_formats_structured_output() -> None:
    calls = 0

    def responder(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        nonlocal calls
        calls += 1
        if calls == 1:
            payload = {
                "characters": ["沈孤舟", "影七"],
                "scenes": ["暴雨古石桥", "烛火荒庙"],
                "props": ["青钢长剑", "精钢双短刃", "玉扳指", "密诏"],
                "name": "《雨夜旧剑》",
                "story": _SAMPLE_STORY,
            }
        else:
            payload = {
                "characters": ["沈孤舟", "影七"],
                "scenes": ["暴雨古石桥", "烛火荒庙"],
                "props": ["青钢长剑", "精钢双短刃"],
                "name": "《雨夜旧剑》",
                "story": f"故事：{_SAMPLE_STORY}",
            }
        return ModelResponse(parts=[TextPart(json.dumps(payload, ensure_ascii=False))])

    idea = await assist_story_idea(
        FunctionModel(responder),
        genres=["古装", "动作", "悬疑"],
        visual_style="live-action",
        visual_style_label="真人电影写实",
        language="zh-CN",
    )
    assert calls == 2
    assert idea.name == "雨夜旧剑"
    assert idea.story.startswith(
        "角色：沈孤舟、影七\n"
        "场景：暴雨古石桥、烛火荒庙\n"
        "物品：青钢长剑、精钢双短刃\n"
        "故事：暴雨倾盆的古石桥上"
    )


@pytest.mark.asyncio
async def test_assist_project_story_endpoint_checks_balance_and_charges(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, dict]] = []

    class _StubSession:
        def __init__(self) -> None:
            self.committed = False

        async def commit(self) -> None:
            self.committed = True

    async def fake_assert_balance(_session, user_id: int) -> None:
        calls.append(("balance", {"user_id": user_id}))

    async def fake_resolve_model(_session):
        def responder(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            body_json = json.dumps(
                {
                    "characters": ["林深", "苏晚"],
                    "scenes": ["停电地下档案室", "暴雨天台停机坪"],
                    "props": ["加密银色芯片", "老式金属手电"],
                    "name": "霓虹旧档",
                    "story": (
                        "暴雨停电的地下档案室里，失忆法医林深紧握老式金属手电，"
                        "撞见黑衣女警苏晚正在翻找失窃的加密银色芯片，两人在应急红光下针锋相对、话语步步紧逼。"
                        "后半场直接切至狂风呼啸的天台停机坪，冷白闪电劈过雨幕，林深亮出加密银色芯片揭开尘封真相，"
                        "苏晚反手举起手电照亮他掌心旧疤，一声警笛划破夜空，两人四目相对陷入无声震颤。"
                    ),
                },
                ensure_ascii=False,
            )
            return ModelResponse(parts=[TextPart(body_json)])

        return FunctionModel(responder), "deepseek-chat"

    async def fake_resolve_style(_session, style_code: str) -> str:
        calls.append(("style", {"style_code": style_code}))
        return "赛博霓虹实拍电影质感"

    async def fake_charge(_session, **kwargs) -> None:
        calls.append(("charge", kwargs))

    monkeypatch.setattr(projects_core, "assert_llm_balance_positive", fake_assert_balance)
    monkeypatch.setattr(projects_core, "resolve_text_model", fake_resolve_model)
    monkeypatch.setattr(projects_core, "resolve_art_style_prompt", fake_resolve_style)
    monkeypatch.setattr(projects_core, "charge_llm_usage", fake_charge)

    session = _StubSession()
    user = SimpleNamespace(id=42)
    body = AssistStoryRequest(genres=["科幻", "悬疑"], visualStyle="live-action", language="zh-CN")

    resp = await projects_core.assist_project_story(body=body, user=user, session=session)  # type: ignore[arg-type]

    assert resp.data.name == "霓虹旧档"
    assert resp.data.story.startswith(
        "角色：林深、苏晚\n场景：停电地下档案室、暴雨天台停机坪\n物品：加密银色芯片、老式金属手电\n故事："
    )
    assert session.committed is True
    assert calls[0] == ("balance", {"user_id": 42})
    assert calls[1] == ("style", {"style_code": "live-action"})
    assert calls[2][0] == "charge"
    assert calls[2][1]["model_id"] == "deepseek-chat"
    assert calls[2][1]["user_id"] == 42
    assert "科幻 · 悬疑" in calls[2][1]["reason"]
