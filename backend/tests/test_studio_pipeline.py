import json
from uuid import uuid4

import pytest
from pydantic import ValidationError
from pydantic_ai import RunUsage
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.messages import ModelResponse, TextPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage

from app.modules.llm_engine.asset_gen import (
    ASSET_DESIGN_BATCH_SIZE,
    MAX_CLUES_PER_ASSET,
    InventoryItem,
    analyze_assets,
    design_kind,
    inventory,
)
from app.modules.llm_engine.schema import (
    Asset,
    AssetResult,
    Outline,
    ProjectSettings,
    ScriptResult,
    StoryboardReference,
)
from app.modules.llm_engine.schema import Episode as SchemaEpisode
from app.modules.llm_engine.schema import StoryboardClip as SchemaStoryboardClip
from app.modules.llm_engine.script_gen import (
    CHUNK_CHARS,
    MAX_GROUP_SECONDS,
    MAX_SOURCE_EXCERPT_CHARS_PER_EPISODE,
    MAX_SOURCE_LINE_CHARS,
    SceneBeatPlan,
    Source,
    _bounded_source_excerpts,
    _episode_budget,
    _group_beat_plans,
    _outline_scale_guide,
    append_episode,
    chunk_ranges,
    generate_script,
)
from app.modules.llm_engine.storyboard_gen import (
    generate_new_clip_storyboard,
    regenerate_clip_storyboard,
    storyboard,
)
from app.modules.studio.models import Episode, Project, ProjectAsset, StoryboardClip
from app.modules.studio.schemas import (
    MAX_UPLOAD_TEXT_BYTES,
    GenerateProjectRequest,
    ProjectSettingsIn,
)
from app.modules.studio.service import (
    _build_storyboard_clip_row,
    _insert_clip_at_position,
    apply_regenerated_clip,
)


def _valid_outline(count: int = 1) -> dict:
    return {
        "continuity": "主线连续。",
        "world": {
            "kind": "modern",
            "era": "2025 年，南方二线城市老小区",
            "baseline": "老式砖混楼房、木门、铁窗、暖黄台灯；无未来科幻设施。",
        },
        "characters": [
            {"id": "C01", "name": "林晚", "role": "主角", "voice": "冷静短句"},
        ],
        "scenes": [
            {"id": "S01", "name": "302室卧室", "kind": "内景", "time": "夜", "note": "旧卧室"},
        ],
        "props": [
            {"id": "P01", "name": "木质晾衣杆", "role": "敲墙试探工具"},
        ],
        "episodes": [
            {
                "number": idx,
                "title": f"第{idx}集",
                "summary": "半夜敲墙声响起。",
                "hook": "十一点整敲墙声准时响起。",
                "suspense": "隔壁是空房。",
                "ending": "门缝塞进一张纸条。",
                "characterIds": ["C01"],
                "sceneIds": ["S01"],
                "propIds": ["P01"],
            }
            for idx in range(1, count + 1)
        ],
    }


def _valid_episode(number: int = 1, *, short: bool = False) -> dict:
    if short:
        flow = [{"action": "林晚猛地睁开眼。"}]
    else:
        flow = []
        for idx in range(14):
            flow.append({"action": f"林晚第 {idx + 1} 次靠近墙面仔细听动静，手里紧握木质晾衣杆。"})
            flow.append(
                {
                    "speaker": "C01",
                    "delivery": "低声压抑",
                    "line": "十一点整三短一长，隔壁明明空了半年，到底是谁在敲墙？",
                }
            )
    return {
        "number": number,
        "title": f"三短一长-{number}",
        "summary": "十一点整墙里传来三短一长敲击声。",
        "hook": "十一点整敲墙声响起。",
        "cliff": "门缝滑进一张带血字条。",
        "hookBeat": [1, 1],
        "scenes": [
            {
                "sceneId": "S01",
                "lighting": "暖黄台灯微光",
                "characters": ["C01"],
                "props": ["P01"],
                "flow": flow,
            }
        ],
    }


def _last_user_json(messages) -> dict:
    parts = [p for m in messages for p in m.parts if isinstance(p, UserPromptPart)]
    for part in reversed(parts):
        if isinstance(part.content, str) and part.content.lstrip().startswith("{"):
            return json.loads(part.content)
    return json.loads(parts[-1].content)


def _valid_beat_sheet(number: int = 1, target: int = 120) -> dict:
    per_scene = min(150, max(60, target // max(1, round(target / 150))))
    count = max(1, round(target / per_scene))
    allocated = [target // count] * count
    allocated[-1] += target - sum(allocated)
    return {
        "title": f"三短一长-{number}",
        "summary": "十一点整墙里传来三短一长敲击声。",
        "hook": "十一点整敲墙声响起。",
        "cliff": "门缝滑进一张带血字条。",
        "scenes": [
            {
                "index": idx,
                "sceneId": "S01",
                "lighting": "暖黄台灯微光",
                "characters": ["C01"],
                "props": ["P01"],
                "goal": f"第 {idx} 场：林晚追查墙内敲击声来源并发现异常线索。",
                "targetSeconds": sec,
            }
            for idx, sec in enumerate(allocated, 1)
        ],
    }


def _valid_scene_group(target: int = 120, *, include_hook: bool = True, short: bool = False) -> dict:
    if short:
        flow = [{"action": "林晚猛地睁开眼。"}]
    else:
        # 每对 (action 2.5s + 26字台词 5.8s) ≈ 8.3s
        pairs = max(4, round(target / 8.3))
        flow = []
        for idx in range(pairs):
            flow.append({"action": f"林晚第 {idx + 1} 次靠近墙面仔细听动静，手里紧握木质晾衣杆。"})
            flow.append(
                {
                    "speaker": "C01",
                    "delivery": "低声压抑",
                    "line": "十一点整三短一长，隔壁明明空了半年，到底是谁在敲墙？",
                }
            )
    body: dict = {
        "scenes": [
            {
                "sceneId": "S01",
                "lighting": "暖黄台灯微光",
                "characters": ["C01"],
                "props": ["P01"],
                "flow": flow,
            }
        ]
    }
    if include_hook:
        body["hookBeat"] = [1, 1]
    return body


async def test_generate_script_tracks_usage_and_emits_progress_steps():
    progress_events: list[tuple[int, int, str, int]] = []

    async def on_progress(step_idx: int, step_total: int, label: str, pct: int) -> None:
        progress_events.append((step_idx, step_total, label, pct))

    def respond(messages, _info):
        data = _last_user_json(messages)
        task = data.get("task")
        if task == "plan_episode_beats":
            body = _valid_beat_sheet(int(data["episode"]["number"]), int(data["episodeSeconds"]))
            usage = RequestUsage(input_tokens=500, cache_read_tokens=100, output_tokens=150)
        elif task == "write_scene_group":
            body = _valid_scene_group(
                int(data["groupTargetSeconds"]), include_hook=(data["groupIndex"] == 1)
            )
            usage = RequestUsage(input_tokens=1500, cache_read_tokens=400, output_tokens=450)
        else:
            body = _valid_outline(1)
            usage = RequestUsage(input_tokens=1000, cache_read_tokens=200, output_tokens=300)
        return ModelResponse(parts=[TextPart(json.dumps(body, ensure_ascii=False))], usage=usage)

    usage = RunUsage()
    settings = ProjectSettings(
        name="搬进新家",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        maxSegmentDuration=15,
    )
    result = await generate_script(
        FunctionModel(respond),
        settings,
        Source.from_text("story", "十一点整隔壁空房准时响起三短一长敲墙声。"),
        usage=usage,
        on_progress=on_progress,
    )
    assert len(result.episodes) == 1
    assert usage.input_tokens == 3000
    assert usage.cache_read_tokens == 700
    assert usage.output_tokens == 900
    assert len(progress_events) >= 3
    assert progress_events[-1][3] == 98


async def test_failed_episode_still_accumulates_consumed_tokens_in_shared_usage():
    """验证零垫资原则：即便第 1 集校验失败抛出异常，已消耗的大纲 + 重试 token 依然保留在 RunUsage 中。"""

    def respond(messages, _info):
        data = _last_user_json(messages)
        task = data.get("task")
        if task == "plan_episode_beats":
            body = _valid_beat_sheet(1, 120)
            usage = RequestUsage(input_tokens=400, output_tokens=100)
        elif task == "write_scene_group":
            # 故意永远返回极短剧本，触发全部重试并最终抛出 UnexpectedModelBehavior。
            body = _valid_scene_group(120, include_hook=True, short=True)
            usage = RequestUsage(input_tokens=500, output_tokens=100)
        else:
            body = _valid_outline(1)
            usage = RequestUsage(input_tokens=800, output_tokens=200)
        return ModelResponse(parts=[TextPart(json.dumps(body, ensure_ascii=False))], usage=usage)

    usage = RunUsage()
    settings = ProjectSettings(
        name="搬进新家",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        maxSegmentDuration=15,
    )
    with pytest.raises(UnexpectedModelBehavior):
        await generate_script(
            FunctionModel(respond),
            settings,
            Source.from_text("story", "短故事测试"),
            usage=usage,
        )

    # 1 次大纲 (800) + 1 次节拍表 (400) + 4 次组尝试 (4 * 500 = 2000)
    assert usage.input_tokens >= 3200
    assert usage.output_tokens >= 700


async def test_append_assets_and_storyboard_pipeline_works_with_shared_usage():
    def script_respond(messages, _info):
        data = _last_user_json(messages)
        task = data.get("task")
        if "nextEpisodeNumber" in data:
            body = {
                "plan": {
                    "number": 2,
                    "title": "纸条背后",
                    "summary": "林晚拆开纸条。",
                    "hook": "门缝纸条写着别回头。",
                    "suspense": "字迹像她自己。",
                    "ending": "走廊灯全灭。",
                    "characterIds": ["C01"],
                    "sceneIds": ["S01"],
                    "propIds": ["P01"],
                },
                "newCharacters": [],
                "newScenes": [],
                "newProps": [],
                "continuityUpdate": "林晚拿到纸条。",
            }
        elif task == "plan_episode_beats":
            body = _valid_beat_sheet(int(data["episode"]["number"]), int(data["episodeSeconds"]))
        elif task == "write_scene_group":
            body = _valid_scene_group(
                int(data["groupTargetSeconds"]), include_hook=(data["groupIndex"] == 1)
            )
        else:
            body = _valid_outline(1)
        return ModelResponse(
            parts=[TextPart(json.dumps(body, ensure_ascii=False))],
            usage=RequestUsage(input_tokens=400, output_tokens=150),
        )

    usage = RunUsage()
    settings = ProjectSettings(
        name="搬进新家",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        maxSegmentDuration=15,
    )
    script = await generate_script(
        FunctionModel(script_respond),
        settings,
        Source.from_text("story", "敲墙声故事"),
        usage=usage,
    )
    appended = await append_episode(FunctionModel(script_respond), script, usage=usage)
    assert len(appended.episodes) == 2

    def asset_respond(messages, _info):
        user = next(p for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        data = json.loads(user.content)
        kind = data["kind"]
        designs = []
        for entry in data["assets"]:
            if kind == "scene":
                p = "现代写实，无人空景，旧卧室"
            elif kind == "prop":
                p = "现代写实，纯白背景，无手，手持级尺度，木质晾衣杆"
            else:
                p = "二十六岁女性，黑发，家居服"
            designs.append(
                {
                    "id": entry["id"],
                    "description": f"{entry['id']} 描述",
                    "prompt": p,
                    "voice": "二十六岁女性；清冷女中音；语速稳；普通话" if kind == "character" else "",
                }
            )
        return ModelResponse(
            parts=[TextPart(json.dumps({"assets": designs}, ensure_ascii=False))],
            usage=RequestUsage(input_tokens=300, output_tokens=120),
        )

    existing_c01 = Asset(
        id="C01",
        kind="character",
        name="林晚（定妆）",
        description="保留描述",
        prompt="保留提示词",
        episodeNumbers=[1],
        voice="保留音色",
    )
    assets = await analyze_assets(
        FunctionModel(asset_respond),
        appended,
        existing=[existing_c01],
        usage=usage,
    )
    assert next(a for a in assets.assets if a.id == "C01").prompt == "保留提示词"
    assert next(a for a in assets.assets if a.id == "C01").episodeNumbers == [1, 2]

    def sb_respond(messages, _info):
        data = _last_user_json(messages)
        segs = []
        for seg in data["segments"]:
            segs.append(
                {
                    "id": seg["id"],
                    "references": [seg["sceneId"], "C01"],
                    "sceneLayout": "昏暗卧室，床铺在画面左侧，老旧白墙在右侧，冷色月光从左侧窗棂斜入",
                    "soundscape": "深夜老楼微弱回声",
                    "music": "低频悬疑铺底",
                    "cuts": [
                        {
                            "index": cut["index"],
                            "shotSize": "中景",
                            "camera": "固定镜头",
                            "lens": "35mm",
                            "shot": "林晚紧握木质晾衣杆贴近302室卧室老旧白墙细听动静。",
                            "framePrompt": "电影写实中景，昏暗卧室，林晚侧身贴墙细听。",
                        }
                        for cut in seg["cuts"]
                    ],
                }
            )
        return ModelResponse(
            parts=[TextPart(json.dumps({"segments": segs}, ensure_ascii=False))],
            usage=RequestUsage(input_tokens=500, output_tokens=200),
        )

    board = await storyboard(
        FunctionModel(sb_respond),
        appended,
        assets,
        only_episode=1,
        usage=usage,
    )
    assert len(board.episodes) == 1
    assert len(board.episodes[0].clips) > 0
    assert usage.input_tokens > 1500


async def test_analyze_assets_auto_variants_and_storyboard_variant_binding():
    settings = ProjectSettings(
        name="雨夜调查",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        maxSegmentDuration=15,
    )

    def script_respond(messages, _info):
        data = _last_user_json(messages)
        task = data.get("task")
        if task == "plan_episode_beats":
            body = _valid_beat_sheet(int(data["episode"]["number"]), int(data["episodeSeconds"]))
        elif task == "write_scene_group":
            body = _valid_scene_group(
                int(data["groupTargetSeconds"]), include_hook=(data["groupIndex"] == 1)
            )
        else:
            body = _valid_outline(1)
        return ModelResponse(parts=[TextPart(json.dumps(body, ensure_ascii=False))])

    script = await generate_script(
        FunctionModel(script_respond),
        settings,
        Source.from_text("story", "雨夜变装测试"),
    )

    def asset_respond_with_variants(messages, _info):
        user = next(p for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        data = json.loads(user.content)
        kind = data["kind"]
        designs = []
        for entry in data["assets"]:
            if kind == "character":
                designs.append(
                    {
                        "id": entry["id"],
                        "description": "白天默认造型",
                        "prompt": "二十六岁女性，黑发低马尾，浅蓝色家居服，电影写实",
                        "voice": "二十六岁女性；清冷女中音；语速稳；普通话",
                        "variants": [
                            {
                                "label": "便装雨衣",
                                "description": "深夜外出调查穿黑色风衣",
                                "prompt": "黑色长款防水风衣，湿发微乱，电影写实",
                                "episodes": [1],
                            },
                            {
                                "label": "战损",
                                "description": "肩头微破带尘土",
                                "prompt": "深灰夹克肩部微破，脸颊带轻微尘土，电影写实",
                                "episodes": [1],
                            },
                        ],
                    }
                )
            elif kind == "scene":
                designs.append(
                    {
                        "id": entry["id"],
                        "description": "旧卧室白天",
                        "prompt": "现代写实，无人空景，旧卧室白天自然光",
                        "voice": "",
                        "variants": [
                            {
                                "label": "深夜停电",
                                "description": "深夜无灯光，月光斜照",
                                "prompt": "现代写实，无人空景，深夜停电卧室，冷蓝月光斜照地面",
                                "episodes": [1],
                            }
                        ],
                    }
                )
            else:
                designs.append(
                    {
                        "id": entry["id"],
                        "description": "木质晾衣杆",
                        "prompt": "现代写实，纯白背景，无手，手持级尺度，旧木质晾衣杆",
                        "voice": "",
                        "variants": [],
                    }
                )
        return ModelResponse(parts=[TextPart(json.dumps({"assets": designs}, ensure_ascii=False))])

    assets = await analyze_assets(FunctionModel(asset_respond_with_variants), script)
    by_id = {a.id: a for a in assets.assets}
    assert "C01_v1" in by_id and by_id["C01_v1"].parentId == "C01"
    assert by_id["C01_v1"].variantLabel == "便装雨衣"
    assert "严格参考参考图1" in by_id["C01_v1"].prompt
    assert "C01_v2" in by_id and by_id["C01_v2"].variantLabel == "战损"
    assert "S01_v1" in by_id and by_id["S01_v1"].parentId == "S01"
    assert "严格参考参考图1" in by_id["S01_v1"].prompt

    # 1b: Storyboard receives variant options, rejects root+variant conflict on 1st attempt,
    # then binds C01_v1 + S01_v1 cleanly and inherits parent C01's voice.
    batch1_calls = 0

    def sb_respond_variants(messages, _info):
        nonlocal batch1_calls
        data = _last_user_json(messages)
        is_first_batch = data["segments"][0]["id"] == 1
        if is_first_batch:
            batch1_calls += 1
        # Verify variant options were passed to the storyboard LLM
        first_seg_asset_ids = {item["id"] for item in data["segments"][0]["assets"]}
        assert "C01_v1" in first_seg_asset_ids
        assert "S01_v1" in first_seg_asset_ids

        segs = []
        for seg in data["segments"]:
            refs = (
                ["S01_v1", "C01", "C01_v1"]
                if is_first_batch and batch1_calls == 1
                else ["S01_v1", "C01_v1"]
            )
            segs.append(
                {
                    "id": seg["id"],
                    "references": refs,
                    "sceneLayout": "深夜停电卧室，床铺在画面左侧，老旧墙面在右侧，冷蓝月光从左侧窗外透入",
                    "soundscape": "雨夜风声",
                    "music": "",
                    "cuts": [
                        {
                            "index": cut["index"],
                            "shotSize": "中景",
                            "camera": "固定镜头",
                            "lens": "35mm",
                            "shot": "林晚侧耳贴近302室卧室昏暗墙面。",
                            "framePrompt": "电影写实中景，深夜卧室，穿黑风衣的林晚贴墙倾听。",
                        }
                        for cut in seg["cuts"]
                    ],
                }
            )
        return ModelResponse(parts=[TextPart(json.dumps({"segments": segs}, ensure_ascii=False))])

    board = await storyboard(FunctionModel(sb_respond_variants), script, assets, only_episode=1)
    assert batch1_calls == 2  # 1st attempt rejected for root+variant conflict, 2nd succeeded
    clip0 = board.episodes[0].clips[0]
    assert clip0.assetIds == ["C01_v1", "S01_v1"]
    assert "角色外观参考：@[图片1]" in clip0.prompt
    assert "场景环境参考：@[图片2]" in clip0.prompt
    assert "角色音色：\n@[图片1]：二十六岁女性；清冷女中音；语速稳；普通话" in clip0.prompt
    assert "@[图片1]侧耳贴近@[图片2]昏暗墙面。" in clip0.prompt
    assert "@[图片1] " in clip0.prompt and "：{" in clip0.prompt


def _script_responder(*, count: int = 1):
    def respond(messages, _info):
        data = _last_user_json(messages)
        task = data.get("task")
        if task == "plan_episode_beats":
            body = _valid_beat_sheet(int(data["episode"]["number"]), int(data["episodeSeconds"]))
        elif task == "write_scene_group":
            body = _valid_scene_group(
                int(data["groupTargetSeconds"]), include_hook=(data["groupIndex"] == 1)
            )
        else:
            body = _valid_outline(count)
        return ModelResponse(parts=[TextPart(json.dumps(body, ensure_ascii=False))])

    return respond


def _make_sample_assets(settings: ProjectSettings) -> AssetResult:
    return AssetResult(
        settings=settings,
        assets=[
            Asset(
                id="C01",
                kind="character",
                name="林晚",
                description="二十六岁女性",
                prompt="纯白背景角色设定图",
                voice="二十六岁女性；清冷女中音；语速稳；普通话",
                episodeNumbers=[1],
            ),
            Asset(
                id="C01_v1",
                kind="character",
                name="林晚",
                description="黑色雨衣造型",
                prompt="严格参考参考图1，保持面部与体型一致，换穿黑色长款雨衣",
                voice="",
                episodeNumbers=[1],
                parentId="C01",
                variantLabel="便装雨衣",
            ),
            Asset(
                id="S01",
                kind="scene",
                name="302室卧室",
                description="旧卧室白天",
                prompt="无人空景，旧卧室白天自然光",
                voice="",
                episodeNumbers=[1],
            ),
            Asset(
                id="S01_v1",
                kind="scene",
                name="302室卧室",
                description="深夜停电卧室",
                prompt="严格参考参考图1，切换为深夜停电冷蓝月光",
                voice="",
                episodeNumbers=[1],
                parentId="S01",
                variantLabel="深夜停电",
            ),
            Asset(
                id="P01",
                kind="prop",
                name="木质晾衣杆",
                description="旧木质晾衣杆",
                prompt="纯白背景，无手，旧木质晾衣杆",
                voice="",
                episodeNumbers=[1],
            ),
        ]
    )


@pytest.mark.asyncio
async def test_storyboard_passes_director_feedback():
    settings = ProjectSettings(
        name="搬进新家",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        maxSegmentDuration=15,
    )
    script = await generate_script(
        FunctionModel(_script_responder(count=1)),
        settings,
        Source.from_text("story", "半夜墙体传出诡异敲击声。"),
    )
    assets = _make_sample_assets(settings)
    captured_feedback: list[str] = []

    def sb_respond(messages, _info):
        data = _last_user_json(messages)
        captured_feedback.append(data.get("directorFeedback", ""))
        segs = [
            {
                "id": seg["id"],
                "references": ["S01", "C01"],
                "sceneLayout": "深夜卧室，床铺在左侧，老旧墙面在右侧，台灯微光偏左照亮墙角",
                "soundscape": "深夜钟表滴答声",
                "music": "",
                "cuts": [
                    {
                        "index": cut["index"],
                        "shotSize": "特写",
                        "camera": "缓慢推镜",
                        "lens": "85mm",
                        "shot": "林晚微皱眉头贴近斑驳墙面。",
                        "framePrompt": "电影写实特写，深夜卧室，林晚侧耳听墙。",
                    }
                    for cut in seg["cuts"]
                ],
            }
            for seg in data["segments"]
        ]
        return ModelResponse(parts=[TextPart(json.dumps({"segments": segs}, ensure_ascii=False))])

    await storyboard(
        FunctionModel(sb_respond),
        script,
        assets,
        only_episode=1,
        feedback="加强悬疑压迫感，多用特写镜头",
    )
    assert captured_feedback and all(fb == "加强悬疑压迫感，多用特写镜头" for fb in captured_feedback)


@pytest.mark.asyncio
async def test_regenerate_clip_locked_refs_and_refreshed_refs():
    settings = ProjectSettings(
        name="搬进新家",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        maxSegmentDuration=15,
    )
    script = await generate_script(
        FunctionModel(_script_responder(count=1)),
        settings,
        Source.from_text("story", "半夜墙体传出诡异敲击声。"),
    )
    assets = _make_sample_assets(settings)
    episode = script.episodes[0]

    # 1) refresh_references=False: locks existing image + custom video slots, rewrites prompt only
    locked_payloads: list[dict] = []

    def locked_responder(messages, _info):
        user = next(p for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        data = json.loads(user.content)
        locked_payloads.append(data)
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "references": [],
                            "sceneLayout": "深夜卧室，床尾在画面左侧，斑驳墙面在右侧，冷光从左窗斜入",
                            "soundscape": "雨点拍打玻璃与低沉敲墙声",
                            "music": "",
                            "cuts": [
                                {
                                    "index": 1,
                                    "seconds": 4.0,
                                    "shotSize": "近景",
                                    "camera": "缓慢推镜",
                                    "lens": "50mm",
                                    "shot": "林晚缓慢靠近昏暗墙面侧耳倾听。",
                                    "dialogue": "",
                                    "framePrompt": "电影写实中近景，林晚贴近墙面。",
                                },
                                {
                                    "index": 2,
                                    "seconds": 4.0,
                                    "shotSize": "特写",
                                    "camera": "固定镜头",
                                    "lens": "85mm",
                                    "shot": "斑驳墙皮微微震动，灰尘飘落。",
                                    "dialogue": "",
                                    "framePrompt": "电影写实特写，老旧墙面裂缝微震。",
                                },
                            ],
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    locked_spec = await regenerate_clip_storyboard(
        FunctionModel(locked_responder),
        script=script,
        episode=episode,
        assets=assets,
        clip_index=1,
        clip_beats=(1, 3),
        duration_seconds=8,
        current_prompt="旧提示词",
        current_references=[
            {"index": 1, "assetCode": "C01", "name": "林晚", "kind": "character", "mediaKind": "image"},
            {"index": 2, "assetCode": "custom-v1", "name": "运镜参考", "kind": "video", "mediaKind": "video"},
        ],
        refresh_references=False,
        feedback="改为冷峻缓慢节奏",
    )
    assert len(locked_payloads) == 1
    assert "lockedReferenceSlots" in locked_payloads[0]
    assert "availableAssets" not in locked_payloads[0]
    assert locked_payloads[0]["directorFeedback"] == "改为冷峻缓慢节奏"
    assert locked_spec.references == []
    assert "角色外观参考：@[图片1]" in locked_spec.prompt
    assert "参考视频：@[视频1]" in locked_spec.prompt
    assert "@[图片1]缓慢靠近昏暗墙面侧耳倾听。" in locked_spec.prompt

    # 2) refresh_references=True on script-backed segment: re-binds latest variants and passes feedback
    refreshed_payloads: list[dict] = []

    def refreshed_responder(messages, _info):
        user = next(p for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        data = json.loads(user.content)
        refreshed_payloads.append(data)
        seg = data["segments"][0]
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "segments": [
                                {
                                    "id": seg["id"],
                                    "references": ["S01_v1", "C01_v1"],
                                    "sceneLayout": (
                                        "深夜停电卧室，房门在画面左侧，床铺在右侧深处，冷蓝月光从左窗斜入"
                                    ),
                                    "soundscape": "停电后的死寂与窗外风声",
                                    "music": "",
                                    "cuts": [
                                        {
                                            "index": cut["index"],
                                            "shotSize": "中景",
                                            "camera": "固定镜头",
                                            "lens": "35mm",
                                            "shot": "林晚停步于深夜停电卧室门口。",
                                            "framePrompt": "电影写实中景，深夜停电卧室。",
                                        }
                                        for cut in seg["cuts"]
                                    ],
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    refreshed_spec = await regenerate_clip_storyboard(
        FunctionModel(refreshed_responder),
        script=script,
        episode=episode,
        assets=assets,
        clip_index=1,
        clip_beats=(1, 1),
        duration_seconds=10,
        current_prompt="旧提示词",
        current_references=[],
        refresh_references=True,
        feedback="改用深夜停电与雨衣变体",
    )
    assert refreshed_payloads[0]["directorFeedback"] == "改用深夜停电与雨衣变体"
    assert [ref.assetId for ref in refreshed_spec.references] == ["C01_v1", "S01_v1"]
    assert "角色外观参考：@[图片1]" in refreshed_spec.prompt
    assert "场景环境参考：@[图片2]" in refreshed_spec.prompt


@pytest.mark.asyncio
async def test_generate_new_clip_supports_30s_duration_pacing():
    settings = ProjectSettings(
        name="搬进新家",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        maxSegmentDuration=30,
    )
    script = await generate_script(
        FunctionModel(_script_responder(count=1)),
        settings,
        Source.from_text("story", "半夜墙体传出诡异敲击声。"),
    )
    assets = _make_sample_assets(settings)
    captured: list[dict] = []

    def new_clip_responder(messages, _info):
        user = next(p for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        data = json.loads(user.content)
        captured.append(data)
        cuts = [
            {
                "index": idx,
                "seconds": 5.0,
                "shotSize": "中景" if idx % 2 else "特写",
                "camera": "缓慢推镜",
                "lens": "50mm",
                "shot": f"林晚在冷蓝月光下检查墙体裂缝细节{idx}。",
                "dialogue": "",
                "framePrompt": f"电影写实，深夜停电卧室第 {idx} 镜。",
            }
            for idx in range(1, 7)
        ]
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "references": ["C01_v1", "S01_v1"],
                            "sceneLayout": (
                                "深夜停电卧室，门框在画面左前方，老旧墙面在右侧，冷蓝月光从左侧窗户斜入"
                            ),
                            "soundscape": "窗外细雨与墙内回响",
                            "music": "",
                            "cuts": cuts,
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    spec = await generate_new_clip_storyboard(
        FunctionModel(new_clip_responder),
        script=script,
        episode=script.episodes[0],
        assets=assets,
        duration_seconds=30,
        feedback="插入一段30秒深夜排查空镜与特写连贯推进",
        prev_clip={"clipIndex": 1, "durationSeconds": 15, "blocking": "女性站在床边", "prompt": "前段提示词"},
    )
    assert captured[0]["durationSeconds"] == 30
    assert captured[0]["cutCountRange"] == {"min": 5, "max": 7}
    assert spec.duration_seconds == 30
    assert len(spec.cuts) == 6
    assert [ref.assetId for ref in spec.references] == ["C01_v1", "S01_v1"]
    assert "角色外观参考：@[图片1]" in spec.prompt
    assert "场景环境参考：@[图片2]" in spec.prompt


@pytest.mark.asyncio
async def test_apply_regenerated_clip_preserves_video_and_insert_at_position_renumbers():
    project_id = uuid4()
    episode_id = uuid4()
    project = Project(id=project_id, user_id=uuid4(), name="测试项目")
    episode = Episode(id=episode_id, project_id=project_id, number=1, title="第1集")

    asset_v1 = ProjectAsset(
        id=uuid4(),
        project_id=project_id,
        asset_code="C01_v1",
        kind="character",
        name="林晚",
        variant_label="便装雨衣",
        description="",
        prompt="",
        image_url="https://oss.example.com/c01-v1.png",
    )
    asset_s01 = ProjectAsset(
        id=uuid4(),
        project_id=project_id,
        asset_code="S01",
        kind="scene",
        name="雪茄吧大厅",
        description="",
        prompt="",
        image_url=" https://oss.example.com/s01-v2.png ",
    )
    asset_s02_empty = ProjectAsset(
        id=uuid4(),
        project_id=project_id,
        asset_code="S02",
        kind="scene",
        name="走廊",
        description="",
        prompt="",
        image_url=None,
    )
    existing_history = [
        {
            "id": "h1",
            "url": "https://oss.example.com/v1.mp4",
            "createdAt": "2026-01-01T00:00:00Z",
        }
    ]
    clip1 = StoryboardClip(
        id=uuid4(),
        project_id=project_id,
        episode_id=episode_id,
        clip_index=1,
        duration_seconds=8,
        prompt="原提示词1",
        references=[
            {"index": 1, "assetId": "old", "assetCode": "C01", "name": "林晚", "kind": "character"},
            {
                "index": 2,
                "assetId": str(asset_s01.id),
                "assetCode": "S01",
                "name": "雪茄吧大厅",
                "kind": "scene",
                "syncedImageUrl": "https://oss.example.com/s01-v1.png",
            },
        ],
        video_url="https://oss.example.com/v1.mp4",
        video_key="videos/v1.mp4",
        video_status="ready",
        video_history=list(existing_history),
    )
    clip2 = StoryboardClip(
        id=uuid4(),
        project_id=project_id,
        episode_id=episode_id,
        clip_index=2,
        duration_seconds=10,
        prompt="原提示词2",
        references=[],
    )
    clip3 = StoryboardClip(
        id=uuid4(),
        project_id=project_id,
        episode_id=episode_id,
        clip_index=3,
        duration_seconds=12,
        prompt="原提示词3",
        references=[],
    )

    class _FakeSession:
        def __init__(self) -> None:
            self.clips = [clip1, clip2, clip3]
            self.assets = [asset_v1, asset_s01, asset_s02_empty]
            self.flush_snapshots: list[list[int]] = []

        async def scalar(self, _stmt):
            return clip1

        async def scalars(self, stmt):
            text_sql = str(stmt)
            if "project_assets" in text_sql:
                return list(self.assets)
            return sorted(self.clips, key=lambda item: item.clip_index)

        def add(self, obj) -> None:
            if isinstance(obj, StoryboardClip):
                if obj.id is None:
                    obj.id = uuid4()
                self.clips.append(obj)

        async def flush(self) -> None:
            indices = [item.clip_index for item in self.clips]
            # 每次 flush 都必须满足 (episode_id, clip_index) 唯一约束与 >= 1 约束
            assert len(indices) == len(set(indices))
            assert all(idx >= 1 for idx in indices)
            self.flush_snapshots.append(indices)

    session = _FakeSession()

    # 1) refresh_references=False 保留原有 references 与视频/历史
    updated_locked = await apply_regenerated_clip(
        session,  # type: ignore[arg-type]
        project=project,
        clip_id=clip1.id,
        prompt_text="新提示词（锁定参考）",
        blocking="新调度",
        cuts=[{"index": 1, "seconds": 8.0}],
        raw_references=[],
        refresh_references=False,
    )
    assert updated_locked.prompt == "新提示词（锁定参考）"
    assert updated_locked.references[0]["assetCode"] == "C01"
    assert updated_locked.references[1]["syncedImageUrl"] == "https://oss.example.com/s01-v2.png"
    assert updated_locked.video_url == "https://oss.example.com/v1.mp4"
    assert updated_locked.video_key == "videos/v1.mp4"
    assert updated_locked.video_status == "ready"
    assert updated_locked.video_history == existing_history

    # 2) refresh_references=True 更新 references 到新变体，依然保留视频/历史并写入 syncedImageUrl
    updated_refreshed = await apply_regenerated_clip(
        session,  # type: ignore[arg-type]
        project=project,
        clip_id=clip1.id,
        prompt_text="新提示词（刷新参考）",
        blocking="新调度2",
        cuts=[{"index": 1, "seconds": 8.0}],
        raw_references=[{"index": 1, "assetId": "C01_v1", "name": "林晚", "kind": "character"}],
        refresh_references=True,
    )
    assert updated_refreshed.references[0]["assetId"] == str(asset_v1.id)
    assert updated_refreshed.references[0]["name"] == "林晚 · 便装雨衣"
    assert updated_refreshed.references[0]["syncedImageUrl"] == "https://oss.example.com/c01-v1.png"
    assert updated_refreshed.video_url == "https://oss.example.com/v1.mp4"
    assert updated_refreshed.video_history == existing_history

    # 2b) _build_storyboard_clip_row 落库时同样写入 syncedImageUrl（无图写 ""，有图写去空白 URL）
    built_row = _build_storyboard_clip_row(
        project_id=project_id,
        episode_id=episode_id,
        clip=SchemaStoryboardClip(
            id=9,
            durationSeconds=8,
            prompt="测试落库同步图URL",
            assetIds=["S01", "S02"],
            references=[
                StoryboardReference(index=1, assetId="S01", name="雪茄吧大厅", kind="scene"),
                StoryboardReference(index=2, assetId="S02", name="走廊", kind="scene"),
            ],
        ),
        assets_by_code={"S01": asset_s01, "S02": asset_s02_empty},
    )
    assert built_row.references[0]["syncedImageUrl"] == "https://oss.example.com/s01-v2.png"
    assert built_row.references[1]["syncedImageUrl"] == ""

    # 3) 在 clip1 后面插队新增片段，验证两阶段无冲突重排为 [clip1=1, new=2, clip2=3, clip3=4]
    inserted = await _insert_clip_at_position(
        session,  # type: ignore[arg-type]
        project=project,
        episode=episode,
        insert_after_clip_id=clip1.id,
        duration_seconds=20,
        prompt="AI 新插入的 20 秒镜头",
        prompt_customized=False,
        references=[],
    )
    ordered = sorted(session.clips, key=lambda item: item.clip_index)
    assert [item.id for item in ordered] == [clip1.id, inserted.id, clip2.id, clip3.id]
    assert [item.clip_index for item in ordered] == [1, 2, 3, 4]
    assert inserted.duration_seconds == 20


def test_project_settings_duration_total_cap_and_upload_limit():
    ok_60 = ProjectSettingsIn(
        name="一分钟短剧",
        visual_style="live-action",
        episode_count=30,
        seconds_per_episode=60,
    )
    assert ok_60.seconds_per_episode == 60
    assert ok_60.episode_count == 30
    assert ok_60.max_segment_duration == 30
    assert ok_60.background_music is False

    ok_90 = ProjectSettingsIn(
        name="一分半短剧",
        visual_style="live-action",
        episode_count=30,
        seconds_per_episode=90,
    )
    assert ok_90.seconds_per_episode == 90

    ok_30 = ProjectSettingsIn(
        name="长剧测试",
        visual_style="live-action",
        episode_count=30,
        seconds_per_episode=120,
    )
    assert ok_30.episode_count == 30

    ok_600 = ProjectSettingsIn(
        name="长单集测试",
        visual_style="live-action",
        episode_count=6,
        seconds_per_episode=600,
    )
    assert ok_600.seconds_per_episode == 600

    with pytest.raises(ValidationError):
        ProjectSettingsIn(name="过短", visual_style="live-action", episode_count=1, seconds_per_episode=59)
    with pytest.raises(ValidationError):
        ProjectSettingsIn(name="过长", visual_style="live-action", episode_count=1, seconds_per_episode=601)
    with pytest.raises(ValidationError):
        ProjectSettingsIn(
            name="超首创集数上限", visual_style="live-action", episode_count=31, seconds_per_episode=60
        )
    with pytest.raises(ValidationError):
        ProjectSettingsIn(
            name="超总时长", visual_style="live-action", episode_count=7, seconds_per_episode=600
        )
    with pytest.raises(ValidationError):
        ProjectSettingsIn(
            name="超总时长2", visual_style="live-action", episode_count=31, seconds_per_episode=120
        )

    req_ok = GenerateProjectRequest(settings=ok_600, mode="upload", text="a" * MAX_UPLOAD_TEXT_BYTES)
    assert len(req_ok.text) == MAX_UPLOAD_TEXT_BYTES
    with pytest.raises(ValidationError):
        GenerateProjectRequest(settings=ok_600, mode="upload", text="a" * (MAX_UPLOAD_TEXT_BYTES + 1))


def test_source_soft_wraps_long_lines_chunks_at_20k_and_bounds_excerpts():
    # 单行无换行长文自动软折行，免疫无换行 2MB txt
    one_giant_line = ("林晚推开档案室铁门，冷风顺着走廊灌进来。" * 120)
    src = Source.from_text("upload", one_giant_line)
    assert len(src.lines) > 1
    assert all(len(line) <= MAX_SOURCE_LINE_CHARS for line in src.lines)

    # 60,000 字按 CHUNK_CHARS=20,000 分块，约 3 块
    large_text = "\n".join(f"第{i}段：" + ("故事推进中。" * 16) for i in range(600))
    large_src = Source.from_text("upload", large_text)
    ranges = chunk_ranges(large_src.lines)
    assert CHUNK_CHARS == 20_000
    assert 2 <= len(ranges) <= 4

    # 单集 sourceExcerpts 按 30,000 字上限截断并附带回查提示
    excerpts = _bounded_source_excerpts(large_src, [(1, len(large_src.lines))])
    assert len(excerpts) == 1
    assert len(excerpts[0]) <= MAX_SOURCE_EXCERPT_CHARS_PER_EPISODE + 120
    assert "read_source_excerpt" in excerpts[0]

    # 动态时长配比不再硬编码 120 秒锚点
    budget_600 = _episode_budget(600)
    assert "600 秒" in budget_600["reference"]
    assert "120 秒" not in budget_600["reference"]
    assert budget_600["recommended"]["lineBeats"] > 60


def test_outline_scale_guide_tiers_and_round_robin_asset_clues():
    short_s = ProjectSettings(
        name="紧凑短剧",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=5,
        maxSegmentDuration=15,
        secondsPerEpisode=120,
    )
    mid_s = ProjectSettings(
        name="中等短剧",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=10,
        maxSegmentDuration=15,
        secondsPerEpisode=180,
    )
    long_s = ProjectSettings(
        name="长剧",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=6,
        maxSegmentDuration=30,
        secondsPerEpisode=600,
    )

    g_short = _outline_scale_guide(short_s, "story")
    g_mid = _outline_scale_guide(mid_s, "story")
    g_long = _outline_scale_guide(long_s, "story")
    assert g_short["tier"] == "compact"
    assert g_short["recommendedCounts"] == {"characters": "2–5", "scenes": "3–6", "props": "2–5"}
    assert "红果" in g_short["scenesPerEpisodeHint"]
    assert g_mid["tier"] == "medium"
    assert g_long["tier"] == "long"
    assert g_long["recommendedCounts"] == {"characters": "5–12", "scenes": "7–14", "props": "5–12"}
    assert "scenesPerEpisodeHint" in g_long

    # 验证跨集轮询采样：前 2 集各有 12 条线索，但第 5、6 集的关键换装线索依然能入选
    outline = Outline.model_validate(_valid_outline(6))
    episodes = []
    for ep_num in range(1, 7):
        if ep_num <= 2:
            flow = [{"action": f"林晚在第{ep_num}集巡查第{i}处角落。"} for i in range(1, 13)]
        elif ep_num == 5:
            flow = [{"action": "林晚换上沾雨的黑色风衣站在楼道口。"}]
        elif ep_num == 6:
            flow = [{"action": "林晚身穿米色毛衣推开天台铁门。"}]
        else:
            flow = [{"action": f"林晚在第{ep_num}集查看值班表。"}]
        episodes.append(
            SchemaEpisode.model_validate(
                {
                    **_valid_episode(ep_num, short=True),
                    "scenes": [
                        {
                            "sceneId": "S01",
                            "lighting": "深夜微光",
                            "characters": ["C01"],
                            "props": ["P01"],
                            "flow": flow,
                        }
                    ],
                    "targetSeconds": 600,
                    "seconds": 30.0,
                    "script": "正文",
                }
            )
        )
    script = ScriptResult(settings=long_s, outline=outline, episodes=episodes)
    items = {item.id: item for item in inventory(script)}
    c01_clues = items["C01"].clues
    assert len(c01_clues) <= MAX_CLUES_PER_ASSET
    assert any("第5集" in c and "黑色风衣" in c for c in c01_clues)
    assert any("第6集" in c and "米色毛衣" in c for c in c01_clues)


@pytest.mark.asyncio
async def test_unified_600s_multiturn_closed_loop_patch_and_resume():
    # 1. 验证 _group_beat_plans 统一公式：120s -> 1 组，600s -> 4 组
    plans_120 = [
        SceneBeatPlan(index=1, sceneId="S01", goal="开场钩子", targetSeconds=55),
        SceneBeatPlan(index=2, sceneId="S01", goal="反转收尾", targetSeconds=65),
    ]
    assert len(_group_beat_plans(plans_120, MAX_GROUP_SECONDS)) == 1

    plans_600 = [
        SceneBeatPlan(index=i, sceneId="S01", goal=f"第{i}场冲突", targetSeconds=150)
        for i in range(1, 5)
    ]
    assert len(_group_beat_plans(plans_600, MAX_GROUP_SECONDS)) == 4

    # 2. 验证 600s 单集多轮闭环纠偏 + 偏短时触发局部补戏 Patch（插在结尾场之前）
    seen_groups: list[dict] = []
    seen_history_lengths: list[int] = []
    patch_calls = 0

    def long_ep_responder(messages, _info):
        nonlocal patch_calls
        data = _last_user_json(messages)
        task = data.get("task")
        if task == "plan_episode_beats":
            return ModelResponse(
                parts=[TextPart(json.dumps(_valid_beat_sheet(1, 600), ensure_ascii=False))]
            )
        if task == "write_scene_group":
            seen_groups.append(data)
            seen_history_lengths.append(len(messages))
            # 故意每组都写短到 ~105s（4 组总计 ~420s < 448s 硬下界），既验证闭环自动拉高后续组目标，
            # 也验证全集拼装偏短时触发局部补戏 Patch 而非撕卷重来
            body = _valid_scene_group(105, include_hook=(data["groupIndex"] == 1))
            if data["groupIndex"] == data["groupTotal"]:
                body["scenes"][0]["lighting"] = "结尾悬念专属冷光"
            return ModelResponse(parts=[TextPart(json.dumps(body, ensure_ascii=False))])
        if task == "patch_short_episode":
            patch_calls += 1
            body = _valid_scene_group(int(data["gapSeconds"]), include_hook=False)
            body["scenes"][0]["lighting"] = "局部补戏中段灯光"
            return ModelResponse(parts=[TextPart(json.dumps(body, ensure_ascii=False))])
        return ModelResponse(parts=[TextPart(json.dumps(_valid_outline(2), ensure_ascii=False))])

    saved_outlines: list[Outline] = []
    saved_episodes: list[int] = []

    async def on_outline(o: Outline) -> None:
        saved_outlines.append(o)

    async def on_episode_ready(ep: SchemaEpisode) -> None:
        saved_episodes.append(ep.number)

    settings_600 = ProjectSettings(
        name="十钟测试",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=2,
        maxSegmentDuration=30,
        secondsPerEpisode=600,
    )
    res = await generate_script(
        FunctionModel(long_ep_responder),
        settings_600,
        Source.from_text("story", "600秒多轮闭环与补戏测试"),
        on_outline=on_outline,
        on_episode_ready=on_episode_ready,
    )
    assert len(saved_outlines) == 1
    assert saved_episodes == [1, 2]
    # 第 1 集的后续轮次应携带不断增长的多轮历史、自动调高剩余组目标，且最后触发了局部补戏
    assert len(seen_groups) >= 8  # 2 集 × 4 组
    assert seen_history_lengths[1] > seen_history_lengths[0]
    assert seen_groups[1]["groupTargetSeconds"] > seen_groups[0]["groupTargetSeconds"]
    assert patch_calls >= 1
    # 验证补戏场被插在了结尾悬念场之前，最后一场仍是结尾悬念场
    assert res.episodes[0].scenes[-1].lighting == "结尾悬念专属冷光"
    assert any(s.lighting == "局部补戏中段灯光" for s in res.episodes[0].scenes[:-1])

    # 3. 验证断点续写：传入 existing_outline + 第 1 集，且共享 RunUsage 已有 60 次请求也不触发 50 次上限报错
    resumed_saved: list[int] = []

    async def on_resumed_ep(ep: SchemaEpisode) -> None:
        resumed_saved.append(ep.number)

    high_usage = RunUsage(requests=60)
    resumed = await generate_script(
        FunctionModel(long_ep_responder),
        settings_600,
        Source.from_text("story", "600秒多轮闭环与补戏测试"),
        usage=high_usage,
        existing_outline=res.outline,
        existing_episodes=[res.episodes[0]],
        on_episode_ready=on_resumed_ep,
    )
    assert resumed_saved == [2]
    assert [ep.number for ep in resumed.episodes] == [1, 2]
    assert high_usage.requests > 60


@pytest.mark.asyncio
async def test_design_kind_batches_large_asset_lists():
    total_items = ASSET_DESIGN_BATCH_SIZE + 5
    items = [
        InventoryItem(
            id=f"S{idx:02d}",
            kind="scene",
            name=f"场景{idx}",
            profile="内景 · 夜",
            episodes=(1,),
        )
        for idx in range(1, total_items + 1)
    ]
    batch_sizes: list[int] = []

    def batch_responder(messages, _info):
        data = _last_user_json(messages)
        batch_sizes.append(len(data["assets"]))
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "assets": [
                                {
                                    "id": entry["id"],
                                    "description": f"{entry['name']} 描述",
                                    "prompt": f"电影写实，无人空景，{entry['name']} 夜晚室内",
                                    "voice": "",
                                    "variants": [],
                                }
                                for entry in data["assets"]
                            ]
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    designs = await design_kind(
        FunctionModel(batch_responder),
        "scene",
        items,
        {"visualStyle": "live-action"},
        [],
    )
    assert sorted(batch_sizes) == [5, ASSET_DESIGN_BATCH_SIZE]
    assert len(designs) == total_items


@pytest.mark.asyncio
async def test_storyboard_rejects_cross_clip_and_action_pollution_and_passes_scene_layout_only():
    settings = ProjectSettings(
        name="教室构图测试",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        maxSegmentDuration=15,
    )
    script = await generate_script(
        FunctionModel(_script_responder(count=1)),
        settings,
        Source.from_text("story", "半夜墙体传出诡异敲击声。"),
    )
    assets = _make_sample_assets(settings)
    batch1_attempts = 0
    seen_payloads: list[dict] = []

    def sb_respond(messages, _info):
        nonlocal batch1_attempts
        data = _last_user_json(messages)
        is_first_batch = data["segments"][0]["id"] == 1
        if is_first_batch:
            batch1_attempts += 1
        else:
            seen_payloads.append(data)

        segs = []
        for seg in data["segments"]:
            if is_first_batch and batch1_attempts == 1:
                scene_layout = "承接上段：深夜卧室，大窗在画面左侧"
            elif is_first_batch and batch1_attempts == 2:
                scene_layout = "上课后，深夜卧室，大窗在画面左侧"
            elif is_first_batch and batch1_attempts == 3:
                scene_layout = "深夜卧室，林晚起身从后门离开"
            else:
                scene_layout = "深夜卧室，床铺在画面左侧，斑驳白墙在右侧，冷色月光从左窗斜入"
            segs.append(
                {
                    "id": seg["id"],
                    "references": ["S01", "C01"],
                    "sceneLayout": scene_layout,
                    "soundscape": "深夜钟表滴答声",
                    "music": "",
                    "cuts": [
                        {
                            "index": cut["index"],
                            "shotSize": "中景",
                            "camera": "固定镜头",
                            "lens": "35mm",
                            "shot": "林晚停步于床尾左侧，侧耳倾听右侧墙面。",
                            "framePrompt": "电影写实中景，深夜卧室，林晚侧耳听墙。",
                        }
                        for cut in seg["cuts"]
                    ],
                }
            )
        return ModelResponse(parts=[TextPart(json.dumps({"segments": segs}, ensure_ascii=False))])

    board = await storyboard(FunctionModel(sb_respond), script, assets, only_episode=1)
    assert batch1_attempts == 4
    clip0 = board.episodes[0].clips[0]
    expected_layout = "深夜卧室，床铺在画面左侧，斑驳白墙在右侧，冷色月光从左窗斜入"
    assert f"视觉风格与场景基调：live-action。{expected_layout}。" in clip0.prompt
    assert "【人物关系与构图逻辑】" not in clip0.prompt
    assert "【场景空间与光影锚点】" not in clip0.prompt
    assert "承接上段" not in clip0.prompt
    if seen_payloads:
        for payload in seen_payloads:
            assert "previousBlocking" not in payload
            assert "previousSceneLayout" in payload
            assert payload["previousSceneLayout"]["sceneLayout"] == expected_layout
            assert "林晚" not in payload["previousSceneLayout"]["sceneLayout"]


@pytest.mark.asyncio
async def test_freeform_clip_sanitizes_legacy_prev_blocking_and_enforces_static_spatial_fields():
    settings = ProjectSettings(
        name="教室构图测试",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        maxSegmentDuration=15,
    )
    script = await generate_script(
        FunctionModel(_script_responder(count=1)),
        settings,
        Source.from_text("story", "半夜墙体传出诡异敲击声。"),
    )
    assets = _make_sample_assets(settings)
    attempts = 0
    captured_payloads: list[dict] = []

    def responder(messages, _info):
        nonlocal attempts
        attempts += 1
        user = next(p for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        data = json.loads(user.content)
        if attempts == 1:
            captured_payloads.append(data)
        cuts = [
            {
                "index": idx,
                "seconds": 4.0,
                "shotSize": "中景",
                "camera": "固定镜头",
                "lens": "50mm",
                "shot": "林晚停在床边左侧，抬眼望向斑驳墙面。",
                "dialogue": "",
                "framePrompt": "电影写实中景，深夜卧室。",
            }
            for idx in range(1, 4)
        ]
        if attempts == 1:
            body = {
                "references": ["S01", "C01"],
                "sceneLayout": "深夜卧室，林晚回到床边偏左后转身离开房间",
                "soundscape": "窗外细雨",
                "music": "",
                "cuts": cuts,
            }
        else:
            body = {
                "references": ["S01", "C01"],
                "sceneLayout": "深夜卧室，床铺在左，老旧白墙在右，大窗在左侧晨光斜入",
                "soundscape": "窗外细雨",
                "music": "",
                "cuts": cuts,
            }
        return ModelResponse(parts=[TextPart(json.dumps(body, ensure_ascii=False))])

    spec = await generate_new_clip_storyboard(
        FunctionModel(responder),
        script=script,
        episode=script.episodes[0],
        assets=assets,
        duration_seconds=12,
        prev_clip={
            "clipIndex": 1,
            "blocking": "承接上段：深夜卧室，大窗在左侧。林晚站在床边偏左。",
            "promptExcerpt": "前段摘要",
        },
    )
    assert attempts == 2
    assert "blocking" not in captured_payloads[0]["prevClip"]
    assert captured_payloads[0]["prevClip"]["sceneLayout"] == "深夜卧室，大窗在左侧"
    expected_freeform_block = (
        "视觉风格与场景基调：live-action。深夜卧室，床铺在左，老旧白墙在右，大窗在左侧晨光斜入。"
    )
    assert expected_freeform_block in spec.prompt
    assert "【人物关系与构图逻辑】" not in spec.prompt
    assert "【场景空间与光影锚点】" not in spec.prompt


@pytest.mark.asyncio
async def test_design_kind_allows_character_names_on_props_but_blocks_on_scenes():
    prop_item = InventoryItem(
        id="P03",
        kind="prop",
        name="手机订单界面",
        profile="屏幕上显示订单备注，结尾收货人姓名变回林深",
        episodes=(1,),
    )
    prop_attempts = 0

    def prop_responder(_messages, _info):
        nonlocal prop_attempts
        prop_attempts += 1
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "assets": [
                                {
                                    "id": "P03",
                                    "description": "外卖接单手机界面",
                                    "prompt": (
                                        "真人电影摄影，纯白无缝背景，影棚均匀柔光，无手，手持级尺度，"
                                        "手机屏幕显示收货人林深与备注超时一秒差评。"
                                    ),
                                    "voice": "",
                                    "variants": [
                                        {
                                            "label": "姓名反转",
                                            "description": "结尾收货人变为林深",
                                            "episodes": [1],
                                            "prompt": (
                                                "真人电影摄影，纯白无缝背景，影棚均匀柔光，无手，"
                                                "手持级尺度，手机屏幕突出显示收货人：林深。"
                                            ),
                                        }
                                    ],
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    prop_designs = await design_kind(
        FunctionModel(prop_responder),
        "prop",
        [prop_item],
        {"visualStyle": "live-action"},
        ["林深"],
    )
    assert prop_attempts == 1
    assert "林深" in prop_designs["P03"].variants[0].prompt

    scene_item = InventoryItem(
        id="S01",
        kind="scene",
        name="老剧院过道",
        profile="内景 · 深夜",
        episodes=(1,),
    )
    scene_attempts = 0

    def scene_responder(_messages, _info):
        nonlocal scene_attempts
        scene_attempts += 1
        scene_prompt = (
            "电影写实，无人空景，林深常经过的潮湿老剧院过道"
            if scene_attempts == 1
            else "电影写实，无人空景，潮湿昏暗的南方老剧院过道"
        )
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "assets": [
                                {
                                    "id": "S01",
                                    "description": "老剧院过道",
                                    "prompt": scene_prompt,
                                    "voice": "",
                                    "variants": [],
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    scene_designs = await design_kind(
        FunctionModel(scene_responder),
        "scene",
        [scene_item],
        {"visualStyle": "live-action"},
        ["林深"],
    )
    assert scene_attempts == 2
    assert "林深" not in scene_designs["S01"].prompt


def test_60s_episode_budget_and_scene_count():
    from app.modules.llm_engine.script_gen import (
        _episode_budget,
        _max_unique_scenes_for_short_episode,
        _recommended_scene_count,
    )

    budget = _episode_budget(60)
    assert budget["minSeconds"] == 51.0
    assert budget["maxSeconds"] == 69.0
    assert _recommended_scene_count(60) == {"min": 1, "max": 4}
    assert _max_unique_scenes_for_short_episode(60) == 3


def test_text_quality_punctuation_world_taboos_and_cliches():
    from app.modules.llm_engine.schema import World
    from app.modules.llm_engine.text_quality import (
        detect_ai_cliches,
        detect_world_taboos,
        normalize_zh_punctuation,
    )
    from app.modules.llm_engine.timing import line_chars

    raw = "你先别急,把这1,000块收好;我@[图片1]等会过来?没问题!"
    normalized = normalize_zh_punctuation(raw)
    assert normalized == "你先别急，把这1,000块收好；我@[图片1]等会过来？没问题！"
    assert line_chars(normalized) == line_chars(raw)

    hist_world = World(
        kind="historical",
        era="1942 年，民国东北山村",
        baseline="土坯房、煤油灯；无电灯、无塑料、无手电筒",
    )
    assert detect_world_taboos("他掏出手机拍下一张二维码。", hist_world) == ["手机", "二维码"]
    assert detect_world_taboos("屋里没有电灯，只点着一盏煤油灯。", hist_world) == []
    assert detect_world_taboos("墙角摆着一支手电筒。", hist_world) == ["手电筒"]

    retro_world = World(
        kind="modern",
        era="1995 年夏天，南方纺织厂",
        baseline="老厂房、绿皮火车、BP机；无智能手机",
    )
    assert "微信" in detect_world_taboos("她低头刷着微信朋友圈。", retro_world)
    assert detect_ai_cliches("话音落下，空气仿佛凝固，他嘴角勾起一抹冷笑。") == [
        "空气仿佛凝固",
        "嘴角勾起一抹",
    ]


@pytest.mark.asyncio
async def test_character_gender_age_flows_to_assets_and_storyboard_appearance_without_variants():
    outline_dict = _valid_outline(count=1)
    outline_dict["characters"] = [
        {
            "id": "C01",
            "name": "林晚",
            "role": "主角，独居女程序员",
            "gender": "女",
            "age": "26岁",
            "voice": "冷静短句",
        }
    ]
    def gender_script_responder(messages, _info):
        data = _last_user_json(messages)
        task = data.get("task")
        if task == "plan_episode_beats":
            body = _valid_beat_sheet(int(data["episode"]["number"]), int(data["episodeSeconds"]))
        elif task == "write_scene_group":
            body = _valid_scene_group(
                int(data["groupTargetSeconds"]), include_hook=(data["groupIndex"] == 1)
            )
        else:
            body = outline_dict
        return ModelResponse(parts=[TextPart(json.dumps(body, ensure_ascii=False))])

    script = await generate_script(
        FunctionModel(gender_script_responder),
        ProjectSettings(
            name="性别年龄透传测试",
            ratio="16:9",
            visualStyle="live-action",
            episodeCount=1,
            maxSegmentDuration=15,
        ),
        Source.from_text("story", "半夜敲墙声。"),
    )

    items = inventory(script)
    char_item = next(item for item in items if item.id == "C01")
    assert char_item.profile.startswith("女，26岁；主角")

    assets = AssetResult(
        settings=script.settings,
        assets=[
            Asset(
                id="C01",
                kind="character",
                name="林晚",
                description="二十六岁年轻女性，黑长直马尾，深灰针织开衫",
                prompt="二十六岁女性",
                episodeNumbers=[1],
                voice="二十六岁女性；清冷女中音",
            ),
            Asset(
                id="S01",
                kind="scene",
                name="302室卧室",
                description="老式居民楼次卧，木门斑驳，暖黄台灯",
                prompt="无人空景，老卧室",
                episodeNumbers=[1],
            ),
            Asset(
                id="P01",
                kind="prop",
                name="木质晾衣杆",
                description="旧竹木长杆",
                prompt="纯白背景，无手，手持级尺度，木杆",
                episodeNumbers=[1],
            ),
        ],
    )

    seen_c01_entries: list[dict] = []

    def sb_respond(messages, _info):
        data = _last_user_json(messages)
        for seg in data["segments"]:
            for asset in seg["assets"]:
                if asset["id"] == "C01":
                    seen_c01_entries.append(asset)
        segs = [
            {
                "id": seg["id"],
                "references": ["S01", "C01"],
                "sceneLayout": "深夜卧室，床铺在左侧，老旧墙面在右侧，冷色月光从左侧窗斜入",
                "soundscape": "深夜微风",
                "music": "",
                "cuts": [
                    {
                        "index": cut["index"],
                        "shotSize": "中景",
                        "camera": "固定镜头",
                        "lens": "35mm",
                        "shot": "林晚站在床边侧听墙声。",
                        "framePrompt": "电影写实中景，深夜卧室，林晚侧耳听墙。",
                    }
                    for cut in seg["cuts"]
                ],
            }
            for seg in data["segments"]
        ]
        return ModelResponse(parts=[TextPart(json.dumps({"segments": segs}, ensure_ascii=False))])

    await storyboard(FunctionModel(sb_respond), script, assets, only_episode=1)
    assert seen_c01_entries
    assert seen_c01_entries[0]["gender"] == "女"
    assert seen_c01_entries[0]["age"] == "26岁"
    assert "二十六岁年轻女性" in seen_c01_entries[0]["description"]


@pytest.mark.asyncio
async def test_script_rejects_world_taboo_and_normalizes_punctuation_and_checks_outline_scene_bloat():
    hist_outline = {
        "continuity": "1942 年山村线索连续。",
        "world": {
            "kind": "historical",
            "era": "1942 年，民国东北山村",
            "baseline": "土坯房、松木梁、煤油灯；无电灯、无塑料",
        },
        "characters": [
            {
                "id": "C01",
                "name": "陈九河",
                "role": "主角",
                "gender": "男",
                "age": "45岁",
                "voice": "沙哑短句",
            }
        ],
        "scenes": [
            {"id": "S01", "name": "老屋堂屋", "kind": "内景", "time": "夜", "note": "煤油灯"},
            {"id": "S02", "name": "土路村口", "kind": "外景", "time": "夜", "note": "风雪"},
            {"id": "S03", "name": "后院柴房", "kind": "内景", "time": "夜", "note": "柴堆"},
            {"id": "S04", "name": "井台旁", "kind": "外景", "time": "夜", "note": "青石井"},
            {"id": "S05", "name": "村西磨坊", "kind": "内景", "time": "夜", "note": "石磨"},
            {"id": "S06", "name": "废置土地庙", "kind": "内景", "time": "夜", "note": "破神龛"},
        ],
        "props": [{"id": "P01", "name": "铜铃", "role": "信物"}],
        "episodes": [
            {
                "number": 1,
                "title": "第1集",
                "summary": "夜探。",
                "hook": "铜铃响。",
                "suspense": "谁在敲门？",
                "ending": "推开木门。",
                "characterIds": ["C01"],
                "sceneIds": ["S01"],
                "propIds": ["P01"],
            },
            {
                "number": 2,
                "title": "第2集",
                "summary": "追查。",
                "hook": "雪地脚印。",
                "suspense": "脚印断在墙根。",
                "ending": "灯芯爆花。",
                "characterIds": ["C01"],
                "sceneIds": ["S01"],
                "propIds": ["P01"],
            },
            {
                "number": 3,
                "title": "第3集",
                "summary": "对峙。",
                "hook": "井绳突然崩断。",
                "suspense": "水底有人影。",
                "ending": "铜铃落井。",
                "characterIds": ["C01"],
                "sceneIds": ["S01"],
                "propIds": ["P01"],
            },
        ],
    }

    settings3 = ProjectSettings(
        name="场景冗余测试",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=3,
        secondsPerEpisode=120,
        maxSegmentDuration=15,
    )
    outline_attempts = 0

    def outline_only_responder(messages, _info):
        nonlocal outline_attempts
        data = _last_user_json(messages)
        if data.get("task") == "plan_episode_beats":
            return ModelResponse(parts=[TextPart(json.dumps(_valid_beat_sheet(1, 120), ensure_ascii=False))])
        if data.get("task") == "write_scene_group":
            ep = _valid_episode(1)
            return ModelResponse(
                parts=[
                    TextPart(
                        json.dumps({"scenes": ep["scenes"], "hookBeat": [1, 1]}, ensure_ascii=False)
                    )
                ]
            )
        outline_attempts += 1
        payload = json.loads(json.dumps(hist_outline))
        if outline_attempts >= 2:
            payload["scenes"] = [payload["scenes"][0]]
        return ModelResponse(parts=[TextPart(json.dumps(payload, ensure_ascii=False))])

    from app.modules.llm_engine.script_gen import plan_script_outline

    cleaned_outline = await plan_script_outline(
        FunctionModel(outline_only_responder),
        settings3,
        Source.from_text("story", "民国东北山村三集悬疑故事。"),
    )
    assert outline_attempts == 2
    assert len(cleaned_outline.scenes) == 1

    # 单集时代禁词拦截 + finalize 中文标点归一化
    single_outline = json.loads(json.dumps(hist_outline))
    single_outline["scenes"] = [single_outline["scenes"][0]]
    single_outline["episodes"] = [single_outline["episodes"][0]]
    writer_attempts = 0

    def script_taboo_responder(messages, _info):
        nonlocal writer_attempts
        data = _last_user_json(messages)
        task = data.get("task")
        if task == "plan_episode_beats":
            return ModelResponse(
                parts=[
                    TextPart(
                        json.dumps(
                            {
                                "title": "夜探老屋",
                                "summary": "陈九河点灯察看。",
                                "hook": "铜铃无风自响。",
                                "cliff": "门外传来脚步声。",
                                "scenes": [
                                    {
                                        "index": 1,
                                        "sceneId": "S01",
                                        "lighting": "煤油灯昏黄微光",
                                        "characters": ["C01"],
                                        "props": ["P01"],
                                        "goal": "察看铜铃异常",
                                        "targetSeconds": 120,
                                    }
                                ],
                            },
                            ensure_ascii=False,
                        )
                    )
                ]
            )
        if task == "write_scene_group":
            writer_attempts += 1
            flow = []
            for idx in range(14):
                action_text = (
                    "陈九河掏出手机照亮堂屋门框。"
                    if writer_attempts == 1 and idx == 0
                    else "陈九河举起煤油灯贴近门框仔细查看,"
                )
                flow.append({"action": action_text})
                flow.append(
                    {
                        "speaker": "C01",
                        "delivery": "压低声音,目光警惕",
                        "line": "这铜铃半夜自己响,院里肯定还藏着人?",
                    }
                )
            return ModelResponse(
                parts=[
                    TextPart(
                        json.dumps(
                            {
                                "hookBeat": [1, 1],
                                "scenes": [
                                    {
                                        "sceneId": "S01",
                                        "lighting": "煤油灯微光",
                                        "characters": ["C01"],
                                        "props": ["P01"],
                                        "flow": flow,
                                    }
                                ],
                            },
                            ensure_ascii=False,
                        )
                    )
                ]
            )
        return ModelResponse(parts=[TextPart(json.dumps(single_outline, ensure_ascii=False))])

    script = await generate_script(
        FunctionModel(script_taboo_responder),
        ProjectSettings(
            name="民国禁词测试",
            ratio="16:9",
            visualStyle="live-action",
            episodeCount=1,
            secondsPerEpisode=120,
            maxSegmentDuration=15,
        ),
        Source.from_text("story", "民国山村夜半铃响。"),
    )
    assert writer_attempts == 2
    first_beat = script.episodes[0].scenes[0].flow[0]
    second_beat = script.episodes[0].scenes[0].flow[1]
    assert first_beat.action and first_beat.action.endswith("，")
    assert second_beat.line == "这铜铃半夜自己响，院里肯定还藏着人？"
    assert second_beat.delivery == "压低声音，目光警惕"


@pytest.mark.asyncio
async def test_storyboard_auto_repairs_and_preserves_batch_history_and_variants():
    outline_dict = {
        "continuity": "主线连续。",
        "world": {
            "kind": "historical",
            "era": "1942 年，民国东北山村",
            "baseline": "土坯房、松木梁、煤油灯；无电灯、无塑料",
        },
        "characters": [
            {
                "id": "C01",
                "name": "陈九河",
                "role": "主角",
                "gender": "男",
                "age": "45岁",
                "voice": "沙哑低沉",
            },
            {
                "id": "C02",
                "name": "阿青",
                "role": "徒弟",
                "gender": "男",
                "age": "20岁",
                "voice": "清亮急促",
            },
        ],
        "scenes": [
            {"id": "S01", "name": "老屋堂屋", "kind": "内景", "time": "夜", "note": "煤油灯"}
        ],
        "props": [{"id": "P01", "name": "铜铃", "role": "信物"}],
        "episodes": [
            {
                "number": 1,
                "title": "第1集",
                "summary": "师徒夜探老屋。",
                "hook": "铜铃突响。",
                "suspense": "门后藏人。",
                "ending": "推门对峙。",
                "characterIds": ["C01", "C02"],
                "sceneIds": ["S01"],
                "propIds": ["P01"],
            }
        ],
    }

    settings = ProjectSettings(
        name="分镜自动修补与多轮缓存测试",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        secondsPerEpisode=120,
        maxSegmentDuration=15,
    )

    def multi_seg_script_responder(messages, _info):
        data = _last_user_json(messages)
        task = data.get("task")
        if task == "plan_episode_beats":
            return ModelResponse(parts=[TextPart(json.dumps(_valid_beat_sheet(1, 120), ensure_ascii=False))])
        if task == "write_scene_group":
            flow = []
            for idx in range(14):
                flow.append({"action": f"四十五岁男人第 {idx + 1} 次缓缓挑亮煤油灯芯。"})
                speaker = "C01" if idx % 2 == 0 else "C02"
                flow.append(
                    {
                        "speaker": speaker,
                        "delivery": "低声警觉",
                        "line": "别出声，门轴刚才自己动了一下，你盯着右窗根！",
                    }
                )
            return ModelResponse(
                parts=[
                    TextPart(
                        json.dumps(
                            {
                                "hookBeat": [1, 1],
                                "scenes": [
                                    {
                                        "sceneId": "S01",
                                        "lighting": "煤油灯微光",
                                        "characters": ["C01", "C02"],
                                        "props": ["P01"],
                                        "flow": flow,
                                    }
                                ],
                            },
                            ensure_ascii=False,
                        )
                    )
                ]
            )
        return ModelResponse(parts=[TextPart(json.dumps(outline_dict, ensure_ascii=False))])

    script = await generate_script(
        FunctionModel(multi_seg_script_responder),
        settings,
        Source.from_text("story", "民国师徒夜半探屋。"),
    )

    assets = AssetResult(
        settings=settings,
        assets=[
            Asset(
                id="C01",
                kind="character",
                name="陈九河",
                description="四十五岁中年男子，青布长衫，鬓角微霜",
                prompt="四十五岁中年男子",
                episodeNumbers=[1],
                voice="四十五岁男性；沙哑低沉",
            ),
            Asset(
                id="C01_v1",
                kind="character",
                name="陈九河",
                description="换穿黑色夜行短打的陈九河",
                prompt="黑衣短打中年男子",
                episodeNumbers=[1],
                parentId="C01",
                variantLabel="夜行短打",
            ),
            Asset(
                id="C02",
                kind="character",
                name="阿青",
                description="二十岁青年，灰色粗布短褂",
                prompt="二十岁青年",
                episodeNumbers=[1],
                voice="二十岁男性；清亮急促",
            ),
            Asset(
                id="S01",
                kind="scene",
                name="老屋堂屋",
                description="土坯墙、八仙桌、煤油灯",
                prompt="无人空景，老屋堂屋",
                episodeNumbers=[1],
            ),
            Asset(
                id="P01",
                kind="prop",
                name="铜铃",
                description="暗绿铜铃",
                prompt="纯白背景，无手，手持级尺度，铜铃",
                episodeNumbers=[1],
            ),
        ],
    )

    batch1_attempts = 0
    captured_batch_payloads: list[dict] = []
    captured_message_counts: list[int] = []

    def sb_respond(messages, _info):
        nonlocal batch1_attempts
        captured_message_counts.append(len(messages))
        data = _last_user_json(messages)
        is_first_batch = data["segments"][0]["id"] == 1
        if is_first_batch:
            batch1_attempts += 1
        captured_batch_payloads.append(data)

        segs = []
        for seg in data["segments"]:
            if is_first_batch and batch1_attempts == 1:
                # 缺失有变体的说话人 C01 -> 应触发 ModelRetry
                refs = ["S01", "C02"]
                shot_text = "阿青缓缓侧头望向门外。"
            elif is_first_batch and batch1_attempts == 2:
                # 漏掉无变体的 C02，且 shot 带「0-3秒，」和「手机」禁词 -> 应触发世界观禁词 ModelRetry
                refs = ["S01", "C01_v1"]
                shot_text = "0-3秒，陈九河掏出手机照向墙角。"
            else:
                # 仍漏掉无变体的 C02 且带「0-3秒，」时间污染 -> 自动补齐并剥离时间词，不再触发第 4 次重写
                refs = ["S01", "C01_v1"]
                shot_text = "0-3秒，陈九河挑亮桌角煤油灯,侧目看向阿青。"

            segs.append(
                {
                    "id": seg["id"],
                    "references": refs,
                    "sceneLayout": "土坯堂屋，木门在画面左侧，八仙桌与煤油灯在右侧，暖黄火光从右侧照亮桌角",
                    "soundscape": "夜风吹动窗纸声",
                    "music": "",
                    "cuts": [
                        {
                            "index": cut["index"],
                            "shotSize": "中景",
                            "camera": "固定镜头",
                            "lens": "35mm",
                            "shot": shot_text,
                            "framePrompt": "民国写实中景，堂屋内陈九河挑亮煤油灯。",
                        }
                        for cut in seg["cuts"]
                    ],
                }
            )
        return ModelResponse(parts=[TextPart(json.dumps({"segments": segs}, ensure_ascii=False))])

    board = await storyboard(FunctionModel(sb_respond), script, assets, only_episode=1)
    assert batch1_attempts == 3
    # 多轮历史：第 2 批复用干净历史，省略稳定 settings 前缀并透传静态格局与变体
    assert len(board.episodes[0].clips) >= 5
    batch2_payload = next(p for p in captured_batch_payloads if p.get("batchIndex") == 2)
    assert "settings" not in batch2_payload
    assert batch2_payload["previousActiveVariants"] == {"C01": "C01_v1"}
    assert "previousCharacterPositions" not in batch2_payload
    assert "previousSceneLayout" in batch2_payload
    assert "陈九河" not in batch2_payload["previousSceneLayout"]["sceneLayout"]
    assert captured_message_counts[-1] >= 3

    first_clip = board.episodes[0].clips[0]
    # 无变体的说话人 C02 被自动补齐，角色音色成功拿到 @[图片N] 绑定，时间词被静默剥离且中文标点已规范化
    assert "C02" in first_clip.assetIds
    assert "角色外观参考：@[图片1]、@[图片2]" in first_clip.prompt
    assert "角色音色：\n" in first_clip.prompt
    assert "@[图片2]：二十岁男性；清亮急促" in first_clip.prompt
    assert "0-3秒" not in first_clip.prompt
    assert "@[图片1]挑亮桌角煤油灯，侧目看向@[图片2]。" in first_clip.prompt


@pytest.mark.asyncio
async def test_asset_gen_rejects_voice_over_80_chars():
    item = InventoryItem(
        id="C01",
        kind="character",
        name="陈默",
        profile="男，38岁；调查员",
        episodes=(1,),
    )
    attempts = 0

    def voice_responder(_messages, _info):
        nonlocal attempts
        attempts += 1
        voice = (
            "三十八岁男性，低沉平实的男中音，音区偏低，喉音干净胸腔共鸣厚实，语速干脆短促，标准普通话略带北方尾音，在冷静克制中透出久经调查的审慎感，总字数刻意超过八十字以触发压缩重试"
            if attempts == 1
            else "三十八岁男性，低沉平实男中音，语速干脆短促，冷静克制"
        )
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "assets": [
                                {
                                    "id": "C01",
                                    "description": "38岁调查员",
                                    "prompt": "三十八岁男性，深灰夹克",
                                    "voice": voice,
                                    "variants": [],
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    designs = await design_kind(
        FunctionModel(voice_responder),
        "character",
        [item],
        {"visualStyle": "live-action"},
        ["陈默"],
    )
    assert attempts == 2
    assert len(designs["C01"].voice) <= 80


@pytest.mark.asyncio
async def test_asset_gen_allows_silent_character_without_inventing_voice():
    silent_item = InventoryItem(
        id="C04",
        kind="character",
        name="张桂芬",
        profile="女，58岁；聋哑老母亲，无台词；说话方式：只用手势和眼神表达",
        episodes=(2, 3),
        clues=("第2集：张桂芬把硬纸牌举过头顶",),
    )
    attempts = 0

    def char_responder(_messages, _info):
        nonlocal attempts
        attempts += 1
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "assets": [
                                {
                                    "id": "C04",
                                    "description": "58岁聋哑老母亲，花白发髻，旧棉袄",
                                    "prompt": "五十八岁女性，花白盘发，洗旧深青棉袄",
                                    "voice": "",
                                    "variants": [],
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    designs = await design_kind(
        FunctionModel(char_responder),
        "character",
        [silent_item],
        {"visualStyle": "live-action"},
        ["张桂芬"],
    )
    assert attempts == 1
    assert "无对白" in designs["C04"].voice


@pytest.mark.asyncio
async def test_continuity_ledger_tracks_prop_trail_and_hard_facts_across_episodes():
    from app.modules.llm_engine.script_gen import build_continuity_ledger

    outline = Outline.model_validate(_valid_outline(count=3))
    ep1 = SchemaEpisode.model_validate(
        {
            "number": 1,
            "title": "第1集",
            "summary": "周秀兰捡到领料单。",
            "hook": "摸到纸条。",
            "cliff": "被赶出车间。",
            "hookBeat": [1, 1],
            "scenes": [
                {
                    "sceneId": "S01",
                    "lighting": "日光灯",
                    "characters": ["C01"],
                    "props": ["P01"],
                    "flow": [
                        {"action": "周秀兰把木质晾衣杆藏进门后。"},
                        {"speaker": "C01", "line": "三笔差价一万四千六，一分不能少。"},
                    ],
                }
            ],
            "targetSeconds": 120,
            "seconds": 10.3,
            "script": "第1集正文",
        }
    )
    ledger = build_continuity_ledger(outline, [ep1])
    assert ledger is not None
    assert len(ledger["episodeSummaries"]) == 1
    assert ledger["propTrail"][0]["propId"] == "P01"
    assert ledger["propTrail"][0]["lastEpisode"] == 1
    assert ledger["propTrail"][0]["presentCharacters"] == ["林晚"]
    assert any("一万四千六" in fact for fact in ledger["hardFacts"])

    captured_beat_payloads: list[dict] = []

    def multi_ep_responder(messages, _info):
        data = _last_user_json(messages)
        task = data.get("task")
        if task == "plan_episode_beats":
            captured_beat_payloads.append(data)
            return ModelResponse(
                parts=[TextPart(json.dumps(_valid_beat_sheet(int(data["episode"]["number"]), 120)))]
            )
        if task == "write_scene_group":
            return ModelResponse(
                parts=[
                    TextPart(
                        json.dumps(
                            _valid_scene_group(
                                int(data["groupTargetSeconds"]),
                                include_hook=(data["groupIndex"] == 1),
                            ),
                            ensure_ascii=False,
                        )
                    )
                ]
            )
        return ModelResponse(parts=[TextPart(json.dumps(_valid_outline(2), ensure_ascii=False))])

    await generate_script(
        FunctionModel(multi_ep_responder),
        ProjectSettings(
            name="账本透传测试",
            ratio="16:9",
            visualStyle="live-action",
            episodeCount=2,
            secondsPerEpisode=120,
            maxSegmentDuration=30,
        ),
        Source.from_text("story", "测试连续性账本。"),
    )
    assert len(captured_beat_payloads) == 2
    assert captured_beat_payloads[0]["segmentDurationSeconds"] == 30
    assert "continuityLedger" not in captured_beat_payloads[0]
    assert "continuityLedger" in captured_beat_payloads[1]
    assert captured_beat_payloads[1]["continuityLedger"]["episodeSummaries"][0]["episode"] == 1


@pytest.mark.asyncio
async def test_split_episode_packs_full_cap_15s_and_30s_and_rejects_lazy_filler():
    from app.modules.llm_engine.storyboard_gen import _resolve_segment_target_seconds, split_episode

    # 分档智能吸附：主戏吃满 30s/15s，11-15s 中短戏吸附整 15s，极短切场保留自然整数秒
    assert _resolve_segment_target_seconds(24.0, 30) == 30
    assert _resolve_segment_target_seconds(12.5, 30) == 15
    assert _resolve_segment_target_seconds(17.0, 30) == 17
    assert _resolve_segment_target_seconds(8.2, 30) == 8
    assert _resolve_segment_target_seconds(3.0, 30) == 5
    assert _resolve_segment_target_seconds(11.0, 15) == 15
    assert _resolve_segment_target_seconds(7.4, 15) == 7

    outline_dict = _valid_outline(count=1)
    script_15 = await generate_script(
        FunctionModel(_script_responder(count=1)),
        ProjectSettings(
            name="15秒满格测试",
            ratio="16:9",
            visualStyle="live-action",
            episodeCount=1,
            secondsPerEpisode=120,
            maxSegmentDuration=15,
        ),
        Source.from_text("story", "半夜敲墙声。"),
    )
    segs_15 = split_episode(script_15.episodes[0], 15)
    assert all(seg.seconds == 15 for seg in segs_15)
    assert all(len(seg.cuts) <= 5 for seg in segs_15)

    segs_30 = split_episode(script_15.episodes[0], 30)
    assert all(seg.seconds == 30 for seg in segs_30)
    assert all(len(seg.cuts) <= 7 for seg in segs_30)

    # 8s 短切场在 30s 档下保持 8s，不会硬灌 22 秒空镜
    quick_cut_ep = SchemaEpisode.model_validate(
        {
            "number": 1,
            "title": "短切场不灌水",
            "summary": "敌方指挥部短切。",
            "hook": "望远镜观察。",
            "cliff": "下令开炮。",
            "hookBeat": [1, 1],
            "scenes": [
                {
                    "sceneId": "S01",
                    "lighting": "昏黄台灯",
                    "characters": ["C01"],
                    "props": ["P01"],
                    "flow": [
                        {"action": "年轻女性拉开窗帘望向街口。"},
                        {"speaker": "C01", "delivery": "压低声音", "line": "他们已经摸到街尾了。"},
                        {"action": "手指扣紧木杆，转身走向门口。"},
                    ],
                }
            ],
            "targetSeconds": 10,
            "seconds": 7.7,
            "script": "短切正文",
        }
    )
    quick_segs = split_episode(quick_cut_ep, 30)
    assert len(quick_segs) == 1
    assert quick_segs[0].seconds == 7

    # 中短主戏（~11s）在 15s 档下自动吸附并插视觉补镜配满 15s，且禁止补镜写「原地发呆」
    short_ep = SchemaEpisode.model_validate(
        {
            "number": 1,
            "title": "短场补镜",
            "summary": "短暂对峙。",
            "hook": "敲墙。",
            "cliff": "门开了。",
            "hookBeat": [1, 1],
            "scenes": [
                {
                    "sceneId": "S01",
                    "lighting": "昏黄台灯",
                    "characters": ["C01"],
                    "props": ["P01"],
                    "flow": [
                        {"action": "年轻女性缓缓举起木质晾衣杆对准墙壁。"},
                        {"speaker": "C01", "delivery": "压低声音", "line": "隔壁到底是谁？立刻停手！"},
                        {"action": "墙面震落灰尘，她屏住呼吸贴近木门侧耳倾听。"},
                        {"speaker": "C01", "delivery": "沉声试探", "line": "屋里有人吗？出来说话！"},
                    ],
                }
            ],
            "targetSeconds": 15,
            "seconds": 10.6,
            "script": "短场正文",
        }
    )
    padded_segs = split_episode(short_ep, 15)
    assert len(padded_segs) == 1
    assert padded_segs[0].seconds == 15
    assert any(cut.visual_beat for cut in padded_segs[0].cuts)

    assets = _make_sample_assets(script_15.settings)
    short_script = ScriptResult(
        settings=ProjectSettings(
            name="短场防呆门控",
            ratio="16:9",
            visualStyle="live-action",
            episodeCount=1,
            secondsPerEpisode=15,
            maxSegmentDuration=15,
        ),
        outline=Outline.model_validate(outline_dict),
        episodes=[short_ep],
    )
    sb_attempts = 0

    def lazy_filler_responder(messages, _info):
        nonlocal sb_attempts
        sb_attempts += 1
        data = _last_user_json(messages)
        seg = data["segments"][0]
        cuts_out = []
        for cut in seg["cuts"]:
            is_pad = bool(cut.get("visualBeat"))
            shot_text = (
                "林晚站在原地发呆。"
                if (is_pad and sb_attempts == 1)
                else "暖黄台灯光下，木杆尖端在墙皮阴影里轻轻一顿，墙灰簌簌落下一粒。"
            )
            cuts_out.append(
                {
                    "index": cut["index"],
                    "shotSize": "近景",
                    "camera": "固定镜头",
                    "lens": "50mm",
                    "shot": shot_text,
                    "framePrompt": "电影写实近景，昏黄灯光下木杆指墙。",
                }
            )
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "segments": [
                                {
                                    "id": seg["id"],
                                    "references": ["S01", "C01"],
                                    "sceneLayout": "老卧室，床在左侧，墙面在右侧，台灯偏左照亮墙角",
                                    "soundscape": "深夜微风",
                                    "music": "",
                                    "cuts": cuts_out,
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    board = await storyboard(FunctionModel(lazy_filler_responder), short_script, assets, only_episode=1)
    assert sb_attempts == 2
    clip = board.episodes[0].clips[0]
    assert clip.durationSeconds == 15
    assert "15s]" in clip.prompt




