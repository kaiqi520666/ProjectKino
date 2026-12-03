import json
from types import SimpleNamespace

import pytest
from pydantic_ai import ModelRetry
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.modules.llm_engine.asset_gen import (
    AssetDesign,
    DesignBatch,
    DesignContext,
    InventoryItem,
    VariantDesign,
    design_kind,
    extract_prop_forbidden_terms,
    verify_designs,
)
from app.modules.llm_engine.schema import Asset, AssetResult, Episode, ScriptResult
from app.modules.llm_engine.storyboard_gen import storyboard_episode


def _make_simple_script_and_assets() -> tuple[ScriptResult, AssetResult]:
    script = ScriptResult.model_validate(
        {
            "settings": {
                "name": "最后一式测试",
                "ratio": "9:16",
                "language": "zh-CN",
                "visualStyle": "live-action",
                "visualStyleLabel": "真人电影摄影",
                "episodeCount": 1,
                "secondsPerEpisode": 30,
                "maxSegmentDuration": 30,
                "backgroundMusic": False,
            },
            "outline": {
                "continuity": "单集测试",
                "characters": [
                    {"id": "C01", "name": "陈九", "role": "退休武行", "gender": "男", "age": "六十岁"},
                    {"id": "C02", "name": "阿棠", "role": "徒弟", "gender": "女", "age": "二十出头"},
                ],
                "scenes": [
                    {"id": "S01", "name": "废弃纺织厂车间", "kind": "内景", "time": "昏", "note": "老厂房"},
                ],
                "props": [
                    {"id": "P01", "name": "铜护手", "role": "师父的旧护手"},
                    {"id": "P02", "name": "停摆的怀表", "role": "停摆怀表"},
                ],
                "episodes": [
                    {
                        "number": 1,
                        "title": "最后一式",
                        "summary": "车间交手",
                        "hook": "拍护手",
                        "suspense": "是否离开",
                        "ending": "灯灭",
                        "characterIds": ["C01", "C02"],
                        "sceneIds": ["S01"],
                        "propIds": ["P01", "P02"],
                    }
                ],
            },
            "episodes": [
                {
                    "number": 1,
                    "title": "最后一式",
                    "summary": "车间交手",
                    "targetSeconds": 30,
                    "seconds": 20.0,
                    "script": "第一场",
                    "hook": "拍护手",
                    "cliff": "灯灭",
                    "hookBeat": [1, 1],
                    "scenes": [
                        {
                            "sceneId": "S01",
                            "lighting": "昏黄白炽灯",
                            "characters": ["C01", "C02"],
                            "props": ["P01", "P02"],
                            "flow": [
                                {"action": "陈九把磨亮的铜护手重重拍在锈桌上。"},
                                {"speaker": "C01", "delivery": "沙哑", "line": "戴上，打完最后一场你走。"},
                                {"action": "阿棠看了一眼停摆的怀表，没有去碰桌上的铜护手。"},
                                {"speaker": "C02", "delivery": "倔强", "line": "师父，拳头换不来车票。"},
                            ],
                        }
                    ],
                }
            ],
        }
    )
    assets = AssetResult(
        settings=script.settings,
        assets=[
            Asset(
                id="C01",
                kind="character",
                name="陈九",
                description="退休武行",
                prompt="陈九三视图",
                episodeNumbers=[1],
                voice="六十岁男性，沙哑低沉",
            ),
            Asset(
                id="C02",
                kind="character",
                name="阿棠",
                description="女徒弟",
                prompt="阿棠三视图",
                episodeNumbers=[1],
                voice="二十出头女性，清亮偏脆",
            ),
            Asset(
                id="S01",
                kind="scene",
                name="废弃纺织厂车间",
                description="老厂房",
                prompt="无人空景老厂房",
                episodeNumbers=[1],
            ),
            Asset(
                id="P01",
                kind="prop",
                name="铜护手",
                description="旧护手",
                prompt="纯白背景无手手持级尺度铜护手",
                episodeNumbers=[1],
            ),
            Asset(
                id="P02",
                kind="prop",
                name="停摆的怀表",
                description="旧怀表",
                prompt="纯白背景无手手持级尺度怀表",
                episodeNumbers=[1],
            ),
        ],
    )
    return script, assets


def test_extract_prop_forbidden_terms_derives_core_nouns() -> None:
    terms = dict(extract_prop_forbidden_terms(["铜护手", "停摆的怀表", "古旧铁剑", "刀"]))
    assert terms["铜护手"] == "铜护手"
    assert terms["护手"] == "铜护手"
    assert terms["停摆的怀表"] == "停摆的怀表"
    assert terms["怀表"] == "停摆的怀表"
    assert terms["古旧铁剑"] == "古旧铁剑"
    assert terms["铁剑"] == "古旧铁剑"
    # 单字不提取，防止误伤普通服饰描述
    assert "刀" not in terms


def test_verify_designs_rejects_standalone_prop_in_character_and_variant_prompts() -> None:
    prop_terms = extract_prop_forbidden_terms(["铜护手", "停摆的怀表"])
    ctx = SimpleNamespace(
        deps=DesignContext(
            kind="character",
            expected=("C01",),
            forbidden=("陈九",),
            prop_forbidden_terms=prop_terms,
        )
    )
    # 主提示词把“铜护手”改写成“黄铜护手”也会被核心词“护手”拦下
    bad_main = DesignBatch(
        assets=[
            AssetDesign(
                id="C01",
                description="退休武行",
                prompt="六十岁男性，穿深灰旧夹克，右手腕戴一只黄铜护手。",
                voice="六十岁男性，沙哑低沉，语速偏慢",
                variants=[],
            )
        ]
    )
    with pytest.raises(ModelRetry, match="护手"):
        verify_designs(ctx, bad_main)  # type: ignore[arg-type]

    # 变体提示词里出现“怀表”也会被拦下
    bad_variant = DesignBatch(
        assets=[
            AssetDesign(
                id="C01",
                description="退休武行",
                prompt="六十岁男性，穿深灰旧夹克，左手虎口有旧疤。",
                voice="六十岁男性，沙哑低沉，语速偏慢",
                variants=[
                    VariantDesign(
                        label="雨中湿透",
                        description="淋雨湿透",
                        prompt="浑身淋透，胸口口袋露出半截怀表链。",
                        episodes=[1],
                    )
                ],
            )
        ]
    )
    with pytest.raises(ModelRetry, match="怀表"):
        verify_designs(ctx, bad_variant)  # type: ignore[arg-type]

    # 干净素体提示词直接放行
    clean = DesignBatch(
        assets=[
            AssetDesign(
                id="C01",
                description="退休武行",
                prompt="六十岁男性，穿深灰旧夹克，左手虎口有旧疤。",
                voice="六十岁男性，沙哑低沉，语速偏慢",
                variants=[
                    VariantDesign(
                        label="雨中湿透",
                        description="淋雨湿透",
                        prompt="深灰旧夹克湿透贴身，雨水顺下巴滴落。",
                        episodes=[1],
                    )
                ],
            )
        ]
    )
    assert verify_designs(ctx, clean) is clean  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_design_kind_passes_standalone_props_and_retries_on_conflict() -> None:
    seen_payloads: list[dict] = []
    calls = 0

    def handler(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal calls
        calls += 1
        if calls == 1:
            first_user = messages[0].parts[0].content  # type: ignore[attr-defined]
            seen_payloads.append(json.loads(str(first_user)))
            return ModelResponse(
                parts=[
                    TextPart(
                        json.dumps(
                            {
                                "assets": [
                                    {
                                        "id": "C01",
                                        "description": "退休武行",
                                        "prompt": "六十岁男性，穿旧夹克，右手腕戴磨亮的黄铜护手。",
                                        "voice": "六十岁男性，沙哑低沉，语速偏慢",
                                        "variants": [],
                                    }
                                ]
                            },
                            ensure_ascii=False,
                        )
                    )
                ]
            )
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "assets": [
                                {
                                    "id": "C01",
                                    "description": "退休武行",
                                    "prompt": "六十岁男性，穿洗旧深灰夹克，左手虎口有旧疤。",
                                    "voice": "六十岁男性，沙哑低沉，语速偏慢",
                                    "variants": [],
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    char_item = InventoryItem("C01", "character", "陈九", "退休武行", (1,), ("陈九把铜护手拍在桌上",))
    prop_item = InventoryItem("P01", "prop", "铜护手", "师父的旧护手", (1,), ())
    out = await design_kind(
        FunctionModel(handler),
        "character",
        [char_item],
        {"language": "zh-CN", "visualStyle": "live-action"},
        ["陈九"],
        standalone_props=[prop_item],
    )
    assert calls == 2
    assert seen_payloads[0]["standaloneProps"] == [
        {"id": "P01", "name": "铜护手", "role": "师父的旧护手"}
    ]
    assert "护手" not in out["C01"].prompt


@pytest.mark.asyncio
async def test_storyboard_episode_skips_deleted_prop_without_failing() -> None:
    script, full_assets = _make_simple_script_and_assets()
    # 模拟用户删除了 P01（铜护手）
    assets_without_p01 = AssetResult(
        settings=full_assets.settings,
        assets=[a for a in full_assets.assets if a.id != "P01"],
    )
    seen_segment_assets: list[list[str]] = []

    def handler(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raw_content = messages[0].parts[0].content  # type: ignore[attr-defined]
        payload = json.loads(raw_content if isinstance(raw_content, str) else raw_content[0])
        seg = payload["segments"][0]
        seen_segment_assets.append([a["id"] for a in seg["assets"]])
        cuts = [
            {
                "index": c["index"],
                "shotSize": "中景",
                "camera": "固定镜头",
                "lens": "50mm 标准",
                "shot": "平视机位，陈九在废弃纺织厂车间里看向阿棠，桌上摆着停摆的怀表。",
                "framePrompt": "中景，废弃纺织厂车间",
                "sfx": "脚步声",
            }
            for c in seg["cuts"]
        ]
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "segments": [
                                {
                                    "id": seg["id"],
                                    "references": ["S01", "C01", "C02", "P02"],
                                    "sceneLayout": (
                                        "废弃纺织厂车间，左侧红砖墙高窗，右侧锈蚀铁架通道，"
                                        "白炽灯从上方垂落。"
                                    ),
                                    "soundscape": "车间微风与白炽灯轻嗡",
                                    "music": "",
                                    "cuts": cuts,
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    board = await storyboard_episode(
        FunctionModel(handler),
        script.episodes[0],
        script,
        assets_without_p01,
    )
    assert seen_segment_assets == [["S01", "C01", "C02", "P02"]]
    assert len(board.clips) == 1
    assert "P01" not in board.clips[0].assetIds
    assert "P02" in board.clips[0].assetIds
    assert all(ref.id != "P01" for ref in board.assets)


@pytest.mark.asyncio
async def test_storyboard_episode_tolerates_deleted_scene_when_other_assets_remain() -> None:
    script, full_assets = _make_simple_script_and_assets()
    # 极端场景：模拟用户连场景 S01 也删了，只保留角色 C01、C02
    assets_without_scene = AssetResult(
        settings=full_assets.settings,
        assets=[a for a in full_assets.assets if a.id in ("C01", "C02")],
    )

    def handler(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raw_content = messages[0].parts[0].content  # type: ignore[attr-defined]
        payload = json.loads(raw_content if isinstance(raw_content, str) else raw_content[0])
        seg = payload["segments"][0]
        cuts = [
            {
                "index": c["index"],
                "shotSize": "近景",
                "camera": "固定镜头",
                "lens": "85mm 浅景深",
                "shot": "平视机位，陈九与阿棠在昏黄灯光下对峙。",
                "framePrompt": "近景对峙",
                "sfx": "",
            }
            for c in seg["cuts"]
        ]
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "segments": [
                                {
                                    "id": seg["id"],
                                    "references": ["C01", "C02"],
                                    "sceneLayout": "昏黄白炽灯自上方洒下，左侧砖墙与木桌，右侧铁架通道。",
                                    "soundscape": "白炽灯轻嗡",
                                    "music": "",
                                    "cuts": cuts,
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    ep: Episode = script.episodes[0]
    board = await storyboard_episode(FunctionModel(handler), ep, script, assets_without_scene)
    assert len(board.clips) == 1
    assert board.clips[0].assetIds == ["C01", "C02"]
