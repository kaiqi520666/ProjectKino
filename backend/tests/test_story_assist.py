from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.api.v1.projects import core as projects_core
from app.modules.llm_engine.schema import Outline, ProjectSettings, PropCard
from app.modules.llm_engine.script_gen import (
    OutlineContext,
    Source,
    _outline_scale_guide,
    parse_explicit_story_roster,
    verify_outline,
)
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

    async def fake_resolve_model(_session, *, scope=None):
        assert scope == "studio"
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


def test_assist_story_request_validates_asset_count_bounds() -> None:
    default_req = AssistStoryRequest(genres=["悬疑"])
    assert (default_req.character_count, default_req.scene_count, default_req.prop_count) == (2, 2, 2)

    custom_req = AssistStoryRequest(
        genres=["悬疑"],
        characterCount=1,
        sceneCount=1,
        propCount=0,
    )
    assert (custom_req.character_count, custom_req.scene_count, custom_req.prop_count) == (1, 1, 0)

    max_req = AssistStoryRequest(
        genres=["悬疑"],
        characterCount=4,
        sceneCount=3,
        propCount=3,
    )
    assert (max_req.character_count, max_req.scene_count, max_req.prop_count) == (4, 3, 3)

    for bad_kwargs in (
        {"characterCount": 0},
        {"characterCount": 5},
        {"sceneCount": 0},
        {"sceneCount": 4},
        {"propCount": -1},
        {"propCount": 4},
    ):
        with pytest.raises(ValidationError):
            AssistStoryRequest(genres=["悬疑"], **bad_kwargs)


@pytest.mark.asyncio
async def test_assist_story_idea_supports_solo_zero_prop_mode() -> None:
    calls = 0
    seen_payloads: list[dict] = []
    solo_story = (
        "暴雪夜的极地观测站内，红光应急灯不断闪烁，气象员林深独自站在结霜的落地玻璃前，"
        "听着钢架被狂风吹出低沉呜咽。暖气彻底停摆，他呼出的白雾在玻璃上迅速凝冰，"
        "忽然外墙传来三声规律敲击，林深屏住呼吸贴近冰冷玻璃望向漆黑风雪，应急灯骤然熄灭。"
        "黑暗降临的一瞬，玻璃内侧缓缓浮现出一行尚未干透的水汽痕迹，林深僵在原地久久未动。"
    )

    def responder(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        nonlocal calls
        calls += 1
        if calls == 1:
            seen_payloads.append(json.loads(str(messages[0].parts[0].content)))  # type: ignore[attr-defined]
            # 第一次故意多带一件道具，验证 validator 打回
            payload = {
                "characters": ["林深"],
                "scenes": ["暴雪极地观测站"],
                "props": ["破旧手电筒"],
                "name": "雪夜孤站",
                "story": solo_story,
            }
        else:
            payload = {
                "characters": ["林深"],
                "scenes": ["暴雪极地观测站"],
                "props": [],
                "name": "雪夜孤站",
                "story": solo_story,
            }
        return ModelResponse(parts=[TextPart(json.dumps(payload, ensure_ascii=False))])

    idea = await assist_story_idea(
        FunctionModel(responder),
        genres=["悬疑", "惊悚"],
        character_count=1,
        scene_count=1,
        prop_count=0,
    )
    assert calls == 2
    assert seen_payloads[0]["targetCounts"] == {"characters": 1, "scenes": 1, "props": 0}
    assert idea.name == "雪夜孤站"
    assert idea.story.startswith("角色：林深\n场景：暴雪极地观测站\n物品：无\n故事：暴雪夜的极地观测站内")


def test_parse_explicit_story_roster_and_outline_strict_locking() -> None:
    from pydantic_ai import ModelRetry

    text = "角色：林深\n场景：暴雪观测站\n物品：无\n故事：暴雪夜里林深独自守在观测站中，听见玻璃外传来异响。"
    src = Source.from_text("story", text)
    roster = parse_explicit_story_roster(src)
    assert roster is not None
    assert roster.characters == ("林深",)
    assert roster.scenes == ("暴雪观测站",)
    assert roster.props == ()

    # 普通自由故事与 upload 长文不触发显式清单锁定
    assert parse_explicit_story_roster(Source.from_text("story", "一个暴雨夜里，男人走进老茶馆。")) is None
    assert parse_explicit_story_roster(Source.from_text("upload", text)) is None

    ep1_settings = ProjectSettings(
        name="雪夜孤站",
        ratio="9:16",
        language="zh-CN",
        visualStyle="live-action",
        episodeCount=1,
        secondsPerEpisode=60,
        maxSegmentDuration=30,
    )
    locked_guide = _outline_scale_guide(ep1_settings, "story", roster=roster)
    assert locked_guide["tier"] == "user_locked"
    assert locked_guide["strict"] is True
    assert locked_guide["explicitRoster"] == {
        "characters": ["林深"],
        "scenes": ["暴雪观测站"],
        "props": [],
    }

    # 多集项目不强锁单集清单，保留多集参考规模 + userRosterHint
    ep3_settings = ep1_settings.model_copy(update={"episodeCount": 3})
    multi_guide = _outline_scale_guide(ep3_settings, "story", roster=roster)
    assert multi_guide["tier"] == "compact"
    assert "userRosterHint" in multi_guide

    ctx = SimpleNamespace(deps=OutlineContext(ep1_settings, src, roster=roster))
    valid_outline = Outline.model_validate(
        {
            "continuity": "单集独角戏",
            "world": {
                "kind": "modern",
                "era": "当代冬季极地科考站",
                "baseline": "钢架观测室、防风玻璃、应急红灯；无科幻悬浮屏",
            },
            "characters": [
                {"id": "C01", "name": "林深", "role": "值守气象员", "gender": "男", "age": "32岁"}
            ],
            "scenes": [
                {"id": "S01", "name": "暴雪观测站", "kind": "内景", "time": "夜", "note": "应急红灯闪烁"}
            ],
            "props": [],
            "episodes": [
                {
                    "number": 1,
                    "title": "雪夜孤站",
                    "summary": "林深在观测站听见异响",
                    "hook": "玻璃传出三声敲击",
                    "suspense": "门外是什么",
                    "ending": "灯灭后玻璃浮现水汽痕",
                    "characterIds": ["C01"],
                    "sceneIds": ["S01"],
                    "propIds": [],
                }
            ],
        }
    )
    assert verify_outline(ctx, valid_outline) is valid_outline  # type: ignore[arg-type]

    # 如果 AI 擅自多建了道具 P01，必须被 verify_outline 打回
    bad_prop_outline = valid_outline.model_copy(
        deep=True,
        update={
            "props": [PropCard(id="P01", name="旧手电筒", role="照明")],
        },
    )
    with pytest.raises(ModelRetry, match="物品：无"):
        verify_outline(ctx, bad_prop_outline)  # type: ignore[arg-type]


def test_parse_explicit_story_roster_keeps_parenthetical_commas_intact() -> None:
    text = (
        "角色：林砚（三十四岁女刑警，穿深灰通勤西装）、周明远（四十二岁男会计，戴细框眼镜）\n"
        "场景：派出所夜班问询室（内景，单向玻璃墙，冷白顶灯）\n"
        "物品：透明密封证物袋（内装银色U盘，有划痕）\n"
        "梗概：深夜问询室里的心理博弈。"
    )
    roster = parse_explicit_story_roster(Source.from_text("story", text))
    assert roster is not None
    assert len(roster.characters) == 2
    assert len(roster.scenes) == 1
    assert roster.props is not None and len(roster.props) == 1
    assert roster.characters[0].startswith("林砚")
    assert roster.characters[1].startswith("周明远")


def test_upload_mode_beat_planner_registers_read_source_excerpt_tool() -> None:
    from app.modules.llm_engine.script_gen import _build_beat_planner, _build_group_writer

    upload_src = Source.from_text("upload", "第一场：电梯轿厢\n林知夏按下八层按钮。")
    model = FunctionModel(lambda _m, _i: ModelResponse(parts=[TextPart("{}")]))
    planner = _build_beat_planner(model, upload_src)
    writer = _build_group_writer(model, upload_src)
    assert planner is not None
    assert writer is not None
