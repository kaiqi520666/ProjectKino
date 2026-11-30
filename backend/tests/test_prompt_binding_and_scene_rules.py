import json

import pytest
from pydantic_ai import ImageUrl, ModelRetry, RunContext
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, TextPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RunUsage

from app.modules.llm_engine.schema import (
    Asset,
    AssetResult,
    Beat,
    Episode,
    EpisodeDraft,
    Outline,
    ProjectSettings,
    Scene,
    ScriptResult,
)
from app.modules.llm_engine.script_gen import (
    BeatSheetContext,
    EpisodeBeatSheet,
    OutlineContext,
    SceneBeatPlan,
    Source,
    _recommended_scene_count,
    verify_beat_sheet,
    verify_outline,
)
from app.modules.llm_engine.storyboard_gen import (
    MAX_VISUAL_REF_IMAGES,
    Cut,
    CutDesign,
    DesignContext,
    Segment,
    SegmentDesign,
    StoryboardDesign,
    compose_seedance,
    generate_new_clip_storyboard,
    regenerate_clip_storyboard,
    verify_designs,
    write_designs,
)
from app.modules.llm_engine.text_quality import detect_in_scene_location_cut
from app.modules.llm_engine.timing import episode_problems


def _dummy_run_ctx(deps, *, retry: int = 0, max_retries: int = 2) -> RunContext:
    return RunContext(
        deps=deps,
        model=None,  # type: ignore[arg-type]
        usage=RunUsage(),
        retry=retry,
        max_retries=max_retries,
    )


def _make_cigar_fixture() -> tuple[ScriptResult, AssetResult, Segment, SegmentDesign]:
    settings = ProjectSettings(
        name="老城夜色",
        ratio="9:16",
        visualStyle="live-action",
        episodeCount=1,
        secondsPerEpisode=120,
        maxSegmentDuration=30,
    )
    outline = Outline.model_validate(
        {
            "continuity": "主线连续。",
            "world": {
                "kind": "modern",
                "era": "当代都市老城区",
                "baseline": "胡桃木雪茄吧、暖黄壁灯、复古玻璃门；无科幻全息设施。",
            },
            "characters": [
                {
                    "id": "C01",
                    "name": "苏曼",
                    "role": "酒吧老板",
                    "gender": "女",
                    "age": "32岁",
                    "voice": "低哑女中音",
                },
                {
                    "id": "C02",
                    "name": "陈默",
                    "role": "调查员",
                    "gender": "男",
                    "age": "38岁",
                    "voice": "低沉男中音",
                },
            ],
            "scenes": [
                {"id": "S01", "name": "雪茄吧大厅", "kind": "内景", "time": "夜", "note": "吧台与壁灯"},
            ],
            "props": [
                {"id": "P01", "name": "雪茄剪", "role": "银色工具"},
            ],
            "episodes": [
                {
                    "number": 1,
                    "title": "夜访",
                    "summary": "陈默夜访雪茄吧试探苏曼。",
                    "hook": "剪断雪茄头。",
                    "suspense": "威士忌杯底的字条。",
                    "ending": "苏曼递出酒杯。",
                    "characterIds": ["C01", "C02"],
                    "sceneIds": ["S01"],
                    "propIds": ["P01"],
                }
            ],
        }
    )
    scene = Scene(
        sceneId="S01",
        lighting="暖黄壁灯",
        characters=["C01", "C02"],
        props=["P01"],
        flow=[
            Beat(action="陈默推门走入雪茄吧大厅坐下，苏曼拿起雪茄剪剪断雪茄头。"),
            Beat(speaker="C01", delivery="抬眼看他，尾音带笑", line="陈默，第一次来？急不得。"),
        ],
    )
    ep = Episode(
        number=1,
        title="夜访",
        summary="试探。",
        hook="剪雪茄。",
        cliff="推酒杯。",
        hookBeat=(1, 1),
        scenes=[scene],
        targetSeconds=120,
        seconds=15.0,
        script="第1集正文",
    )
    script = ScriptResult(settings=settings, outline=outline, episodes=[ep])
    assets = AssetResult(
        settings=settings,
        assets=[
            Asset(
                id="C01",
                kind="character",
                name="苏曼",
                description="三十二岁女性，墨绿丝质衬衫",
                prompt="三十多岁女性，墨绿衬衫",
                voice="三十多岁女性；低哑微沙的女中低音",
                episodeNumbers=[1],
            ),
            Asset(
                id="C02",
                kind="character",
                name="陈默",
                description="三十八岁男性，深灰夹克",
                prompt="三十八岁男性，深灰夹克",
                voice="三十八岁男性；低沉平实的男中音",
                episodeNumbers=[1],
            ),
            Asset(
                id="S01",
                kind="scene",
                name="雪茄吧大厅",
                description="深色胡桃木吧台与暖黄壁灯",
                prompt="无人空景，雪茄吧大厅",
                episodeNumbers=[1],
            ),
            Asset(
                id="P01",
                kind="prop",
                name="雪茄剪",
                description="银色金属雪茄剪",
                prompt="纯白背景，无手，手持级尺度，银色雪茄剪",
                episodeNumbers=[1],
            ),
        ],
    )
    segment = Segment(
        index=1,
        scene=scene,
        cuts=(
            Cut(index=1, beats=(scene.flow[0],), seconds=5.0, beat_range=(1, 1)),
            Cut(index=2, beats=(scene.flow[1],), seconds=5.0, beat_range=(2, 2)),
        ),
        seconds=10.0,
        beat_range=(1, 2),
    )
    design = SegmentDesign(
        id=1,
        references=["S01", "P01", "C01", "C02"],
        sceneLayout="雪茄吧大厅纵深空间：深色胡桃木吧台横贯中段，暖黄壁灯斜照",
        soundscape="低沉爵士乐",
        music="",
        cuts=[
            CutDesign(
                index=1,
                shotSize="中景",
                camera="缓慢推镜",
                lens="35mm 广角",
                shot="平视侧面机位，陈默推门走入雪茄吧大厅坐下，苏曼拿起雪茄剪利落剪断雪茄头",
                framePrompt="中景，雪茄吧大厅内陈默坐下，苏曼手持雪茄剪。",
                sfx="雪茄剪咔嚓声",
            ),
            CutDesign(
                index=2,
                shotSize="近景",
                camera="固定镜头",
                lens="85mm 浅景深",
                shot="平视正面机位，苏曼微微抬眼微笑看向画面左前方的陈默，手中雪茄剪停在半空",
                framePrompt="近景，苏曼持雪茄剪抬眼看陈默。",
                sfx="",
            ),
        ],
    )
    return script, assets, segment, design


def test_compose_seedance_binds_slot_tokens_without_mutating_dialogue_text():
    script, assets, segment, design = _make_cigar_fixture()
    prompt_text = compose_seedance(segment, design, script, assets)

    # 1) 顶部参考按类别合并行（无 =、无【】、无重复姓名）
    assert "角色外观参考：@[图片1]、@[图片2]" in prompt_text
    assert "场景环境参考：@[图片3]" in prompt_text
    assert "关键道具参考：@[图片4]" in prompt_text
    assert " = " not in prompt_text
    assert "【" not in prompt_text and "】" not in prompt_text
    assert "世界观：" not in prompt_text

    # 2) 视觉风格与场景基调前置在角色音色和分镜时间轴之前
    assert (
        "视觉风格与场景基调：live-action。@[图片3]纵深空间：深色胡桃木吧台横贯中段，暖黄壁灯斜照。"
    ) in prompt_text
    assert prompt_text.index("视觉风格与场景基调：") < prompt_text.index("分镜时间轴：")

    # 3) 角色音色 & 紧凑时间轴导演句，花括号内对白原文中的姓名 "陈默" 绝不能被误替换
    assert "角色音色：\n@[图片1]：三十多岁女性；低哑微沙的女中低音" in prompt_text
    assert (
        "[0-5s] 中景，35mm 广角，缓慢推镜。平视侧面机位，@[图片2]推门走入@[图片3]坐下，"
        "@[图片1]拿起@[图片4]利落剪断雪茄头。无台词。<雪茄剪咔嚓声>"
    ) in prompt_text
    assert (
        "[5-10s] 近景，85mm 浅景深，固定镜头。平视正面机位，@[图片1]微微抬眼微笑看向画面左前方的@[图片2]，"
        "手中@[图片4]停在半空。@[图片1] 抬眼看他：{陈默，第一次来？急不得。}"
    ) in prompt_text
    assert "环境声：<低沉爵士乐>" in prompt_text
    assert (
        "约束：全程无字幕、无屏幕文字；人物外观与服装全程一致，禁止出现重复分身；无科幻全息设施。"
    ) in prompt_text
    # 4) StoryboardCut.framePrompt 仍由 design 原始字段保留人物姓名，不受视频槽位替换影响
    assert "苏曼" in design.cuts[0].framePrompt


def test_verify_designs_rejects_generic_person_and_allows_name_containing_generic_word():
    script, assets, segment, design = _make_cigar_fixture()
    ctx = DesignContext(
        expected={1: (1, 2)},
        available={1: frozenset({"S01", "P01", "C01", "C02"})},
        forbidden_names=("苏曼", "陈默"),
        root_by_id={"S01": "S01", "P01": "P01", "C01": "C01", "C02": "C02"},
        kind_by_id={"S01": "scene", "P01": "prop", "C01": "character", "C02": "character"},
        name_by_id={"S01": "雪茄吧大厅", "P01": "雪茄剪", "C01": "苏曼", "C02": "陈默"},
    )
    # 精确角色名应直接通过（不再被老的 forbidden_names 打回）
    validated = verify_designs(_dummy_run_ctx(ctx), StoryboardDesign(segments=[design]))
    assert validated.segments[0].id == 1

    # shot 中写 "女人" 应被泛称校验打回
    bad_design = design.model_copy(deep=True)
    bad_design.cuts[0].shot = "一名女人拿起雪茄剪利落剪断雪茄头。"
    with pytest.raises(ModelRetry, match="泛称「女人」"):
        verify_designs(_dummy_run_ctx(ctx), StoryboardDesign(segments=[bad_design]))

    # 角色名自身包含 "老人"（例如 "修表老人"）时不能误报，但围观路人正常放行
    ctx_old_name = DesignContext(
        expected={1: (1, 2)},
        available={1: frozenset({"S01", "P01", "C01"})},
        forbidden_names=("修表老人",),
        root_by_id={"S01": "S01", "P01": "P01", "C01": "C01"},
        kind_by_id={"S01": "scene", "P01": "prop", "C01": "character"},
        name_by_id={"S01": "老街摊位", "P01": "雪茄剪", "C01": "修表老人"},
    )
    ok_old_design = design.model_copy(deep=True)
    ok_old_design.references = ["S01", "C01"]
    ok_old_design.cuts[0].shot = "修表老人拿起放大镜仔细查看表盘，街边路人从身后经过。"
    ok_old_design.cuts[1].shot = "修表老人抬头看向前方，台灯暖光照亮眉眼。"
    verify_designs(_dummy_run_ctx(ctx_old_name), StoryboardDesign(segments=[ok_old_design]))


@pytest.mark.asyncio
async def test_freeform_clip_binds_slots_in_both_unlocked_and_locked_modes():
    script, assets, _, _ = _make_cigar_fixture()

    def freeform_responder(_messages, _info):
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "references": ["S01", "C01", "C02"],
                            "sceneLayout": "雪茄吧大厅纵深空间，吧台在右侧，壁灯斜照",
                            "soundscape": "雪茄烟灰轻落",
                            "music": "慵懒萨克斯低音",
                            "cuts": [
                                {
                                    "index": idx,
                                    "seconds": 4.0,
                                    "shotSize": "近景",
                                    "camera": "固定镜头",
                                    "lens": "50mm 标准",
                                    "shot": "苏曼在雪茄吧大厅向陈默抬眼微笑",
                                    "dialogue": (
                                        "苏曼 轻笑：{陈默，今晚留下来吧。}"
                                        if idx == 1
                                        else ""
                                    ),
                                    "framePrompt": "近景，雪茄吧大厅内苏曼看向陈默。",
                                    "sfx": "玻璃杯轻响" if idx == 1 else "",
                                }
                                for idx in range(1, 3)
                            ],
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    unlocked = await generate_new_clip_storyboard(
        FunctionModel(freeform_responder),
        script=script,
        episode=script.episodes[0],
        assets=assets,
        duration_seconds=8,
    )
    assert "角色外观参考：@[图片1]、@[图片2]" in unlocked.prompt
    assert "场景环境参考：@[图片3]" in unlocked.prompt
    assert (
        "视觉风格与场景基调：live-action。@[图片3]纵深空间，吧台在右侧，壁灯斜照。"
    ) in unlocked.prompt
    assert (
        "[0-4s] 近景，50mm 标准，固定镜头。@[图片1]在@[图片3]向@[图片2]抬眼微笑。"
        "@[图片1] 轻笑：{陈默，今晚留下来吧。}<玻璃杯轻响>"
    ) in unlocked.prompt
    assert (
        "[4-8s] 近景，50mm 标准，固定镜头。@[图片1]在@[图片3]向@[图片2]抬眼微笑。无台词。"
    ) in unlocked.prompt
    assert "背景音乐：(慵懒萨克斯低音)" in unlocked.prompt
    assert "【" not in unlocked.prompt and " = " not in unlocked.prompt

    def locked_responder(_messages, _info):
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "references": [],
                            "sceneLayout": "雪茄吧大厅纵深空间，吧台在右侧，壁灯斜照",
                            "soundscape": "冰块轻碰",
                            "music": "",
                            "cuts": [
                                {
                                    "index": idx,
                                    "seconds": 4.0,
                                    "shotSize": "特写",
                                    "camera": "固定镜头",
                                    "lens": "85mm 浅景深",
                                    "shot": "陈默指尖轻敲吧台，目光越过苏曼望向门口",
                                    "dialogue": (
                                        "台词（陈默，压低声）：{苏曼，少套我的话。}"
                                        if idx == 1
                                        else "台词：{}"
                                    ),
                                    "framePrompt": "特写，陈默手指轻敲吧台。",
                                    "sfx": "",
                                }
                                for idx in range(1, 3)
                            ],
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    locked = await regenerate_clip_storyboard(
        FunctionModel(locked_responder),
        script=script,
        episode=script.episodes[0],
        assets=assets,
        clip_index=1,
        clip_beats=(1, 1),
        duration_seconds=8,
        current_prompt="旧提示词",
        current_references=[
            {"index": 1, "assetCode": "custom-v1", "name": "推镜参考", "kind": "video", "mediaKind": "video"},
            {"index": 2, "assetCode": "C02", "name": "陈默", "kind": "character", "mediaKind": "image"},
            {"index": 3, "assetCode": "C01", "name": "苏曼", "kind": "character", "mediaKind": "image"},
            {"index": 4, "assetCode": "custom-a1", "name": "低沉配音", "kind": "audio", "mediaKind": "audio"},
            {"index": 5, "assetCode": "ext-1", "name": "剧照风格", "kind": "other", "mediaKind": "image"},
        ],
        refresh_references=False,
    )
    assert "角色外观参考：@[图片1]、@[图片2]" in locked.prompt
    assert "参考素材：@[图片3]" in locked.prompt
    assert "参考视频：@[视频1]" in locked.prompt
    assert "参考音频：@[音频1]" in locked.prompt
    assert "@[图片1]：三十八岁男性；低沉平实的男中音" in locked.prompt
    assert (
        "@[图片1]指尖轻敲吧台，目光越过@[图片2]望向门口。@[图片1] 压低声：{苏曼，少套我的话。}"
    ) in locked.prompt


def test_thirty_second_segments_tighten_to_five_to_seven_cuts():
    from app.modules.llm_engine.storyboard_gen import _cut_count_range, _pad_cuts_to_cap, split_cuts

    assert _cut_count_range(30) == (5, 7)
    assert _cut_count_range(15) == (3, 5)
    assert _cut_count_range(8) == (1, 2)

    many_beats = [(Beat(action="人物迅速转身推进动作。"), idx) for idx in range(1, 16)]
    cuts_30 = split_cuts(many_beats, cap=30)
    assert len(cuts_30) <= 7

    sparse_beats = [(Beat(action="推门走进雪茄吧。"), 1), (Beat(speaker="C01", line="请坐。"), 2)]
    padded_30 = _pad_cuts_to_cap(split_cuts(sparse_beats, cap=30), 30)
    assert 5 <= len(padded_30) <= 7


def test_hongguo_scene_limits_min_scene_duration_and_in_scene_cut_guard():
    from pydantic import ValidationError

    assert _recommended_scene_count(90, 15) == {"min": 1, "max": 4}
    assert _recommended_scene_count(120, 30) == {"min": 1, "max": 6}
    assert _recommended_scene_count(120, 15) == {"min": 1, "max": 6}
    assert _recommended_scene_count(600, 30)["max"] >= 4

    # 1) verify_outline: 90s 放行 3 场景但拒收 4 场景；120s 放行 4 场景但拒收 5 场景；300s 放行 5 场景
    outline_5scenes = Outline.model_validate(
        {
            "continuity": "连续。",
            "world": {
                "kind": "modern",
                "era": "1999 年海港老街",
                "baseline": "海港老街红砖房、竹制摊位、白炽灯泡与木桌椅；无智能手机与二维码。",
            },
            "characters": [{"id": "C01", "name": "林小满", "role": "主角", "gender": "女", "age": "24岁"}],
            "scenes": [
                {"id": "S01", "name": "九九夜市小吃摊", "kind": "外景", "time": "夜"},
                {"id": "S02", "name": "大院石桌旁", "kind": "外景", "time": "夜"},
                {"id": "S03", "name": "阿公修表摊", "kind": "外景", "time": "夜"},
                {"id": "S04", "name": "老街巷口", "kind": "外景", "time": "夜"},
                {"id": "S05", "name": "海港码头仓库", "kind": "外景", "time": "夜"},
            ],
            "props": [{"id": "P01", "name": "旧怀表", "role": "信物"}],
            "episodes": [
                {
                    "number": 1,
                    "title": "第1集",
                    "summary": "连换四处。",
                    "hook": "坏掉的怀表。",
                    "suspense": "谁藏了表盖。",
                    "ending": "夜市停电。",
                    "characterIds": ["C01"],
                    "sceneIds": ["S01", "S02", "S03", "S04"],
                    "propIds": ["P01"],
                }
            ],
        }
    )
    settings_120 = ProjectSettings(
        name="夜市测试",
        ratio="9:16",
        visualStyle="live-action",
        episodeCount=1,
        secondsPerEpisode=120,
        maxSegmentDuration=30,
    )
    # 120s 放行 4 个独立场景，满足不同空间拆场
    verify_outline(
        _dummy_run_ctx(OutlineContext(settings_120, Source.from_text("story", "测试"))),
        outline_5scenes,
    )

    # 90s 上限 3 个独立场景，挂 4 个被打回
    settings_90 = settings_120.model_copy(update={"secondsPerEpisode": 90})
    with pytest.raises(ModelRetry, match="场景上限 3 个"):
        verify_outline(
            _dummy_run_ctx(OutlineContext(settings_90, Source.from_text("story", "测试"))),
            outline_5scenes,
        )

    # 120s 上限 4 个独立场景，挂 5 个被打回；300s 放行
    outline_with_5 = outline_5scenes.model_copy(
        update={
            "episodes": [
                outline_5scenes.episodes[0].model_copy(
                    update={"sceneIds": ["S01", "S02", "S03", "S04", "S05"]}
                )
            ]
        }
    )
    with pytest.raises(ModelRetry, match="场景上限 4 个"):
        verify_outline(
            _dummy_run_ctx(OutlineContext(settings_120, Source.from_text("story", "测试"))),
            outline_with_5,
        )

    settings_300 = settings_120.model_copy(update={"secondsPerEpisode": 300})
    verify_outline(
        _dummy_run_ctx(OutlineContext(settings_300, Source.from_text("story", "测试"))),
        outline_with_5,
    )

    # 2) verify_beat_sheet: 30s 档允许 12s 短切场与 S01->S02->S01 来回对切；但 <8s 或 >6 场次被打回
    with pytest.raises(ValidationError):
        SceneBeatPlan(index=1, sceneId="S01", characters=["C01"], goal="过短碎场", targetSeconds=5)

    beat_ctx = BeatSheetContext(
        plan=outline_5scenes.episodes[0],
        outline=outline_5scenes,
        source=None,
        settings=settings_120,
    )
    crosscut_sheet = EpisodeBeatSheet(
        title="第1集",
        summary="双空间平行对切。",
        hook="开场钩子。",
        cliff="结尾悬念。",
        scenes=[
            SceneBeatPlan(
                index=1, sceneId="S01", characters=["C01"], goal="夜市发现异常", targetSeconds=30
            ),
            SceneBeatPlan(
                index=2, sceneId="S02", characters=["C01"], goal="大院对手戏切场", targetSeconds=12
            ),
            SceneBeatPlan(
                index=3, sceneId="S01", characters=["C01"], goal="切回夜市追踪", targetSeconds=30
            ),
            SceneBeatPlan(
                index=4, sceneId="S02", characters=["C01"], goal="大院再次呼应", targetSeconds=12
            ),
            SceneBeatPlan(
                index=5, sceneId="S03", characters=["C01"], goal="修表摊真相揭晓", targetSeconds=36
            ),
        ],
    )
    assert len(verify_beat_sheet(_dummy_run_ctx(beat_ctx), crosscut_sheet).scenes) == 5

    sheet_too_many_turns = EpisodeBeatSheet(
        title="第1集",
        summary="过度碎片切场。",
        hook="开场钩子。",
        cliff="结尾悬念。",
        scenes=[
            SceneBeatPlan(
                index=i,
                sceneId="S01" if i % 2 else "S02",
                characters=["C01"],
                goal=f"碎场 {i}",
                targetSeconds=17,
            )
            for i in range(1, 8)
        ],
    )
    with pytest.raises(ModelRetry, match="场次上限 6 场"):
        verify_beat_sheet(_dummy_run_ctx(beat_ctx), sheet_too_many_turns)

    # 3) detect_in_scene_location_cut & episode_problems: 抓场内偷切地点，但不误伤镜头切特写或目光望向远处
    scenes_cards = outline_5scenes.scenes
    assert detect_in_scene_location_cut("画面切回阿公修表摊，众人围拢。", "S02", scenes_cards) is not None
    assert detect_in_scene_location_cut("镜头切到室外街道，霓虹闪烁。", "S01", scenes_cards) is not None
    assert (
        detect_in_scene_location_cut("镜头切至手中旧怀表特写，指针停在三点。", "S01", scenes_cards) is None
    )
    assert (
        detect_in_scene_location_cut("林小满站在夜市摊位旁，抬头望向阿公修表摊方向。", "S01", scenes_cards)
        is None
    )

    ep_bad_cut = EpisodeDraft(
        number=1,
        title="第1集",
        summary="混用场测试。",
        hook="开场。",
        cliff="悬念。",
        hookBeat=(1, 1),
        scenes=[
            Scene(
                sceneId="S03",
                lighting="夜晚灯影",
                characters=["C01"],
                props=["P01"],
                flow=[
                    {"action": "大院石桌旁众人议论纷纷，随后画面切回阿公修表摊。"},
                    {"speaker": "C01", "line": "别再吵了，看看这块旧怀表背面的刻字再说。"},
                ],
            )
        ],
    )
    problems = episode_problems(
        ep_bad_cut, outline_5scenes.episodes[0], outline_5scenes, 120, check_duration=False
    )
    assert any("严禁在同一场内用动作描写偷换物理地点" in item for item in problems)


def _make_multimodal_batch_fixture():
    scene_cards = [
        {"id": f"S0{i}", "name": f"场景{i}", "kind": "内景", "time": "夜", "note": f"场景{i}陈设"}
        for i in range(1, 5)
    ]
    char_cards = [
        {
            "id": f"C{i:02d}",
            "name": f"角色{i}",
            "role": "角色",
            "gender": "女",
            "age": "25岁",
            "voice": "女声",
        }
        for i in range(1, 13)
    ]
    prop_cards = [{"id": f"P0{i}", "name": f"道具{i}", "role": f"道具{i}外观"} for i in range(1, 5)]

    settings = ProjectSettings(
        name="多模态分镜测试",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        maxSegmentDuration=15,
        secondsPerEpisode=120,
    )
    outline = Outline.model_validate(
        {
            "continuity": "主线连续。",
            "world": {
                "kind": "modern",
                "era": "现代都市",
                "baseline": "冷峻写实；无科幻全息设施。",
            },
            "characters": char_cards,
            "scenes": scene_cards,
            "props": prop_cards,
            "episodes": [
                {
                    "number": 1,
                    "title": "夜访",
                    "summary": "多场景汇总。",
                    "hook": "开场。",
                    "suspense": "悬念。",
                    "ending": "结尾。",
                    "characterIds": [c["id"] for c in char_cards],
                    "sceneIds": [s["id"] for s in scene_cards],
                    "propIds": [p["id"] for p in prop_cards],
                }
            ],
        }
    )

    scenes: list[Scene] = []
    # 前 4 段（第 1 批）涉及 S01..S03（3）+ C01..C12（12）+ P01..P04（4）= 19 张图 -> 超出 16 张上限
    batch1_groups = [
        ("S01", ["C01", "C02", "C03"], ["P01"]),
        ("S02", ["C04", "C05", "C06"], ["P02"]),
        ("S03", ["C07", "C08", "C09"], ["P03"]),
        ("S01", ["C10", "C11", "C12"], ["P04"]),
        # 第 5 段（第 2 批）：复用已传过的 S01/C01，同时引入全新 S04（仅 S04 应被追加发送）
        ("S04", ["C01"], []),
    ]
    segments: list[Segment] = []
    for idx, (sid, cids, pids) in enumerate(batch1_groups, 1):
        beat = Beat(action=f"{cids[0]}在{sid}观察四周。")
        sc = Scene(sceneId=sid, lighting="暖黄壁灯", characters=cids, props=pids, flow=[beat])
        scenes.append(sc)
        segments.append(
            Segment(
                index=idx,
                scene=sc,
                cuts=(Cut(index=1, beats=(beat,), seconds=8.0, beat_range=(1, 1)),),
                seconds=8.0,
                beat_range=(1, 1),
            )
        )

    ep = Episode(
        number=1,
        title="夜访",
        summary="多场景汇总。",
        hook="开场。",
        cliff="悬念。",
        hookBeat=(1, 1),
        scenes=scenes,
        targetSeconds=120,
        seconds=40.0,
        script="第1集正文",
    )
    script = ScriptResult(settings=settings, outline=outline, episodes=[ep])
    assets_list: list[Asset] = []
    for s in scene_cards:
        assets_list.append(
            Asset(
                id=s["id"],
                kind="scene",
                name=s["name"],
                description=s["note"],
                prompt=s["note"],
                episodeNumbers=[1],
                imageUrl=f"https://cdn.example.com/{s['id']}.png",
            )
        )
    for c in char_cards:
        assets_list.append(
            Asset(
                id=c["id"],
                kind="character",
                name=c["name"],
                description=c["role"],
                prompt=c["role"],
                voice="沉稳男声",
                episodeNumbers=[1],
                imageUrl=f"https://cdn.example.com/{c['id']}.png",
            )
        )
    for p in prop_cards:
        assets_list.append(
            Asset(
                id=p["id"],
                kind="prop",
                name=p["name"],
                description=p["role"],
                prompt=p["role"],
                episodeNumbers=[1],
                imageUrl=f"https://cdn.example.com/{p['id']}.png",
            )
        )
    assets = AssetResult(settings=settings, assets=assets_list)
    return script, assets, ep, segments


def _valid_design_response_from_payload(data: dict) -> ModelResponse:
    segments_out = []
    for seg in data["segments"]:
        ref_ids = [item["id"] for item in seg.get("assets", [])][:3]
        segments_out.append(
            {
                "id": seg["id"],
                "references": ref_ids,
                "sceneLayout": "雪茄吧主厅：左前方深色木桌与台灯，右侧砖墙与长窗，暖黄主光自左斜照",
                "soundscape": "低沉环境风声",
                "music": "",
                "cuts": [
                    {
                        "index": cut["index"],
                        "shotSize": "中景",
                        "camera": "固定镜头",
                        "lens": "35mm",
                        "shot": "角色站在木桌旁抬眼环顾房间，手指轻敲桌面。",
                        "framePrompt": "中景，人物站在暖黄灯光下环顾四周。",
                    }
                    for cut in seg["cuts"]
                ],
            }
        )
    return ModelResponse(parts=[TextPart(json.dumps({"segments": segments_out}, ensure_ascii=False))])


@pytest.mark.asyncio
async def test_write_designs_multimodal_cap_priority_and_batch_dedup():
    assert MAX_VISUAL_REF_IMAGES == 16
    script, assets, ep, segments = _make_multimodal_batch_fixture()
    captured_contents: list[str | list] = []

    def multimodal_responder(messages, _info):
        user_part = next(p for m in reversed(messages) for p in m.parts if isinstance(p, UserPromptPart))
        captured_contents.append(user_part.content)
        raw = user_part.content[0] if isinstance(user_part.content, list) else user_part.content
        return _valid_design_response_from_payload(json.loads(raw))

    designs = await write_designs(
        FunctionModel(multimodal_responder),
        ep,
        segments,
        script,
        assets=assets,
    )
    assert len(designs) == 5
    assert len(captured_contents) == 2

    batch1_content = captured_contents[0]
    assert isinstance(batch1_content, list)
    batch1_urls = [part.url for part in batch1_content if isinstance(part, ImageUrl)]
    assert len(batch1_urls) == 16
    # 优先级校验：scene (S01, S02, S03) 排在最前，随后是 character (C01..C12)，最后仅能补 1 个 prop (P01)
    assert batch1_urls[:3] == [
        "https://cdn.example.com/S01.png",
        "https://cdn.example.com/S02.png",
        "https://cdn.example.com/S03.png",
    ]
    assert batch1_urls[3:15] == [f"https://cdn.example.com/C{i:02d}.png" for i in range(1, 13)]
    assert batch1_urls[15] == "https://cdn.example.com/P01.png"

    # 第 2 批只应补传从未传过的 S04，不重传第 1 批已发过的 C01
    batch2_content = captured_contents[1]
    assert isinstance(batch2_content, list)
    batch2_urls = [part.url for part in batch2_content if isinstance(part, ImageUrl)]
    assert batch2_urls == ["https://cdn.example.com/S04.png"]

    # 若第 2 批完全只复用第 1 批已经发过图片的资产，则第 2 批应退化为纯 str 输入
    reuse_segments = [*segments[:4]]
    reuse_beat = Beat(action="C01在S01停留观察。")
    reuse_scene = Scene(sceneId="S01", lighting="暖黄壁灯", characters=["C01"], props=[], flow=[reuse_beat])
    reuse_segments.append(
        Segment(
            index=5,
            scene=reuse_scene,
            cuts=(Cut(index=1, beats=(reuse_beat,), seconds=8.0, beat_range=(1, 1)),),
            seconds=8.0,
            beat_range=(1, 1),
        )
    )
    captured_reuse: list[str | list] = []

    def reuse_responder(messages, _info):
        user_part = next(p for m in reversed(messages) for p in m.parts if isinstance(p, UserPromptPart))
        captured_reuse.append(user_part.content)
        raw = user_part.content[0] if isinstance(user_part.content, list) else user_part.content
        return _valid_design_response_from_payload(json.loads(raw))

    await write_designs(FunctionModel(reuse_responder), ep, reuse_segments, script, assets=assets)
    assert len(captured_reuse) == 2
    assert isinstance(captured_reuse[0], list)
    assert isinstance(captured_reuse[1], str)


@pytest.mark.asyncio
async def test_regenerate_clip_storyboard_passes_locked_media_url_and_scene_image():
    script, assets, _, _ = _make_cigar_fixture()
    ep = script.episodes[0]
    for item in assets.assets:
        if item.id == "S01":
            item.imageUrl = "https://cdn.example.com/cigar-bar-scene.png"

    captured_parts: list[str | list] = []

    def locked_multimodal_responder(messages, _info):
        user_part = next(p for m in reversed(messages) for p in m.parts if isinstance(p, UserPromptPart))
        captured_parts.append(user_part.content)
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "references": [],
                            "sceneLayout": "雪茄吧大厅：胡桃木长吧台居中，右侧旧玻璃窗斜射蓝冷街灯",
                            "soundscape": "冰块轻碰与低沉爵士",
                            "music": "",
                            "cuts": [
                                {
                                    "index": 1,
                                    "seconds": 4.0,
                                    "shotSize": "中景",
                                    "camera": "固定镜头",
                                    "lens": "35mm",
                                    "shot": "暖黄吊灯下，木质吧台与窗边冷光形成对比，玻璃杯静置于台面。",
                                    "dialogue": "",
                                    "framePrompt": "电影写实中景，雪茄吧吧台暖黄光影对比。",
                                },
                                {
                                    "index": 2,
                                    "seconds": 4.0,
                                    "shotSize": "近景",
                                    "camera": "缓慢推镜",
                                    "lens": "50mm",
                                    "shot": "金属雪茄剪在黄铜台灯照耀下缓缓合拢。",
                                    "dialogue": "",
                                    "framePrompt": "电影写实近景，金属雪茄剪特写。",
                                },
                            ],
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    spec = await regenerate_clip_storyboard(
        FunctionModel(locked_multimodal_responder),
        script=script,
        episode=ep,
        assets=assets,
        clip_index=1,
        clip_beats=(1, 2),
        duration_seconds=8,
        current_prompt="旧提示词",
        current_references=[
            {"index": 1, "assetCode": "S01", "name": "雪茄吧大厅", "kind": "scene"},
            {
                "index": 2,
                "assetId": "custom-img-1",
                "name": "灯光构图参考",
                "kind": "image",
                "mediaUrl": "https://cdn.example.com/custom-lighting.png",
            },
        ],
        refresh_references=False,
    )
    assert len(captured_parts) == 1
    assert isinstance(captured_parts[0], list)
    urls = [part.url for part in captured_parts[0] if isinstance(part, ImageUrl)]
    assert urls == [
        "https://cdn.example.com/cigar-bar-scene.png",
        "https://cdn.example.com/custom-lighting.png",
    ]
    assert "雪茄吧大厅" in spec.blocking


@pytest.mark.asyncio
async def test_write_designs_falls_back_to_plain_text_on_vision_http_error():
    script, assets, ep, segments = _make_multimodal_batch_fixture()
    call_contents: list[str | list] = []

    def fallback_responder(messages, _info):
        user_part = next(p for m in reversed(messages) for p in m.parts if isinstance(p, UserPromptPart))
        call_contents.append(user_part.content)
        if isinstance(user_part.content, list):
            raise ModelHTTPError(
                status_code=400,
                model_name="text-only-mock",
                body="image input is not supported for this model",
            )
        return _valid_design_response_from_payload(json.loads(user_part.content))

    designs = await write_designs(
        FunctionModel(fallback_responder),
        ep,
        segments,
        script,
        assets=assets,
    )
    assert len(designs) == 5
    # 第 1 批：先带图触发 400 -> 自动回退纯文重试；第 2 批：保持关闭视觉直接发纯 str
    assert len(call_contents) == 3
    assert isinstance(call_contents[0], list)
    assert isinstance(call_contents[1], str)
    assert isinstance(call_contents[2], str)
