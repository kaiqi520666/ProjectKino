import json

import pytest
from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.messages import ModelResponse, TextPart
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
        characterPositions=[
            "苏曼：站在吧台内侧，面朝左前方",
            "陈默：坐在高脚凳上，面朝右侧",
        ],
        soundscape="低沉爵士乐",
        music="",
        cuts=[
            CutDesign(
                index=1,
                shotSize="中景",
                camera="缓慢推镜",
                lens="35mm",
                cameraPosition="陈默 + 平视侧面",
                composition="三分法",
                shot="陈默推门走入雪茄吧大厅坐下，苏曼拿起雪茄剪利落剪断雪茄头。",
                eyeline="吧台内侧的苏曼",
                focus="锁定陈默落座与苏曼手持雪茄剪",
                stability="稳定",
                framePrompt="中景，雪茄吧大厅内陈默坐下，苏曼手持雪茄剪。",
                sfx="雪茄剪咔嚓声",
                lighting="暖黄壁灯照亮苏曼侧脸，陈默半边脸在阴影中",
            ),
            CutDesign(
                index=2,
                shotSize="近景",
                camera="固定镜头",
                lens="85mm",
                cameraPosition="苏曼 + 平视正面",
                composition="中心构图",
                shot="苏曼微微抬眼微笑，手中雪茄剪停在半空。",
                eyeline="画面左前方的陈默",
                focus="锁定苏曼抬眼表情",
                stability="微晃",
                framePrompt="近景，苏曼持雪茄剪抬眼看陈默。",
                sfx="",
                lighting="壁灯侧光照亮苏曼",
            ),
        ],
    )
    return script, assets, segment, design


def test_compose_seedance_binds_slot_tokens_without_mutating_dialogue_text():
    script, assets, segment, design = _make_cigar_fixture()
    prompt_text = compose_seedance(segment, design, script, assets)

    # 1) 顶部参考声明附带角色/场景/道具职责，音色区简洁用 @[图片N]：
    assert "@[图片1] = 苏曼 · 角色外观参考" in prompt_text
    assert "@[图片2] = 陈默 · 角色外观参考" in prompt_text
    assert "@[图片3] = 雪茄吧大厅 · 场景环境参考" in prompt_text
    assert "@[图片4] = 雪茄剪 · 关键道具参考" in prompt_text
    assert "@[图片1]：三十多岁女性；低哑微沙的女中低音" in prompt_text
    assert "@[图片1] 苏曼：" not in prompt_text

    # 2) 场景锚点、机位、画面、视线落点、焦点、光影均替换成 @[图片N]；顶部不写静态人物站位
    assert "【场景空间与光影锚点】\n@[图片3]纵深空间：深色胡桃木吧台横贯中段，暖黄壁灯斜照。" in prompt_text
    assert "【人物关系与构图逻辑】" not in prompt_text
    assert "站在吧台内侧" not in prompt_text
    assert "坐在高脚凳上" not in prompt_text
    assert "机位：@[图片2] + 平视侧面" in prompt_text
    assert "画面：@[图片2]推门走入@[图片3]坐下，@[图片1]拿起@[图片4]利落剪断雪茄头。" in prompt_text
    assert "视线落点：吧台内侧的@[图片1]" in prompt_text
    assert "焦点：锁定@[图片2]落座与@[图片1]手持@[图片4]" in prompt_text
    assert "光影：暖黄壁灯照亮@[图片1]侧脸，@[图片2]半边脸在阴影中" in prompt_text

    # 3) 台词头部用 @[图片1]，花括号内对白原文中的对方姓名 "陈默" 绝不能被误替换
    assert "台词（@[图片1]，抬眼看他）：{陈默，第一次来？急不得。}" in prompt_text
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

    # focus 中写 "中年男" 应被泛称校验打回
    bad_focus = design.model_copy(deep=True)
    bad_focus.cuts[0].focus = "锁定中年男与苏曼手持雪茄剪"
    with pytest.raises(ModelRetry, match="泛称「中年男」"):
        verify_designs(_dummy_run_ctx(ctx), StoryboardDesign(segments=[bad_focus]))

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
    ok_old_design.characterPositions = ["修表老人：坐在摊位后低头修表，面朝左侧"]
    ok_old_design.cuts[0].cameraPosition = "修表老人 + 平视侧面"
    ok_old_design.cuts[0].shot = "修表老人拿起放大镜仔细查看表盘，街边路人从身后经过。"
    ok_old_design.cuts[0].eyeline = "手中怀表"
    ok_old_design.cuts[0].focus = "修表老人的手指"
    ok_old_design.cuts[0].lighting = "台灯照亮修表老人眉眼"
    ok_old_design.cuts[1].cameraPosition = "修表老人 + 近景正面"
    ok_old_design.cuts[1].shot = "修表老人抬头看向前方。"
    ok_old_design.cuts[1].eyeline = "摊位前方"
    ok_old_design.cuts[1].focus = "修表老人眼神"
    ok_old_design.cuts[1].lighting = "暖光照在修表老人脸上"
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
                            "characterPositions": ["苏曼：站在吧台内侧", "陈默：坐在高脚凳上"],
                            "soundscape": "雪茄烟灰轻落",
                            "music": "",
                            "cuts": [
                                {
                                    "index": idx,
                                    "seconds": 4.0,
                                    "shotSize": "近景",
                                    "camera": "固定镜头",
                                    "lens": "50mm",
                                    "cameraPosition": "苏曼 + 平视正面",
                                    "composition": "中心构图",
                                    "shot": "苏曼在雪茄吧大厅向陈默抬眼微笑。",
                                    "dialogue": (
                                        "台词（苏曼，轻笑）：{陈默，今晚留下来吧。}"
                                        if idx == 1
                                        else "台词：{}"
                                    ),
                                    "eyeline": "对面的陈默",
                                    "focus": "苏曼的嘴角",
                                    "stability": "稳定",
                                    "framePrompt": "近景，雪茄吧大厅内苏曼看向陈默。",
                                    "sfx": "",
                                    "lighting": "暖黄壁灯照亮苏曼与陈默",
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
    assert "@[图片1] = 苏曼 · 角色外观参考" in unlocked.prompt
    assert "@[图片2] = 陈默 · 角色外观参考" in unlocked.prompt
    assert "@[图片3] = 雪茄吧大厅 · 场景环境参考" in unlocked.prompt
    assert "画面：@[图片1]在@[图片3]向@[图片2]抬眼微笑。" in unlocked.prompt
    assert "台词（@[图片1]，轻笑）：{陈默，今晚留下来吧。}" in unlocked.prompt

    def locked_responder(_messages, _info):
        return ModelResponse(
            parts=[
                TextPart(
                    json.dumps(
                        {
                            "references": [],
                            "sceneLayout": "雪茄吧大厅纵深空间，吧台在右侧，壁灯斜照",
                            "characterPositions": ["陈默：坐在吧台前高脚凳上，面朝苏曼"],
                            "soundscape": "冰块轻碰",
                            "music": "",
                            "cuts": [
                                {
                                    "index": idx,
                                    "seconds": 4.0,
                                    "shotSize": "特写",
                                    "camera": "固定镜头",
                                    "lens": "85mm",
                                    "cameraPosition": "陈默 + 平视侧面",
                                    "composition": "三分法",
                                    "shot": "陈默指尖轻敲吧台，目光越过苏曼望向门口。",
                                    "dialogue": (
                                        "台词（陈默，压低声）：{苏曼，少套我的话。}"
                                        if idx == 1
                                        else "台词：{}"
                                    ),
                                    "eyeline": "苏曼身后玻璃门",
                                    "focus": "陈默手指",
                                    "stability": "稳定",
                                    "framePrompt": "特写，陈默手指轻敲吧台。",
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
        ],
        refresh_references=False,
    )
    assert "@[视频1] = 推镜参考" in locked.prompt
    assert "@[图片1] = 陈默 · 角色外观参考" in locked.prompt
    assert "@[图片2] = 苏曼 · 角色外观参考" in locked.prompt
    assert "@[图片1]：三十八岁男性；低沉平实的男中音" in locked.prompt
    assert "画面：@[图片1]指尖轻敲吧台，目光越过@[图片2]望向门口。" in locked.prompt
    assert "台词（@[图片1]，压低声）：{苏曼，少套我的话。}" in locked.prompt


def test_hongguo_scene_limits_min_scene_duration_and_in_scene_cut_guard():
    assert _recommended_scene_count(90, 15) == {"min": 1, "max": 2}
    assert _recommended_scene_count(120, 30) == {"min": 1, "max": 3}
    assert _recommended_scene_count(120, 15) == {"min": 1, "max": 3}
    assert _recommended_scene_count(600, 30)["max"] >= 4

    # 1) verify_outline: 120s 剧集挂 4 个场景被打回；300s 剧集放行
    outline_4scenes = Outline.model_validate(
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
    with pytest.raises(ModelRetry, match="红果场景上限 3 个"):
        verify_outline(
            _dummy_run_ctx(OutlineContext(settings_120, Source.from_text("story", "测试"))),
            outline_4scenes,
        )

    settings_300 = settings_120.model_copy(update={"secondsPerEpisode": 300})
    verify_outline(
        _dummy_run_ctx(OutlineContext(settings_300, Source.from_text("story", "测试"))),
        outline_4scenes,
    )

    # 2) verify_beat_sheet: 30s 档拒收 20s 碎场，也拒收 4 场
    sheet_short_scene = EpisodeBeatSheet(
        title="第1集",
        summary="碎场测试。",
        hook="开场钩子。",
        cliff="结尾悬念。",
        scenes=[
            SceneBeatPlan(index=1, sceneId="S01", characters=["C01"], goal="主场景冲突", targetSeconds=100),
            SceneBeatPlan(index=2, sceneId="S03", characters=["C01"], goal="尾声", targetSeconds=20),
        ],
    )
    beat_ctx = BeatSheetContext(
        plan=outline_4scenes.episodes[0],
        outline=outline_4scenes,
        source=None,
        settings=settings_120,
    )
    with pytest.raises(ModelRetry, match="时长过短（< 30 秒"):
        verify_beat_sheet(_dummy_run_ctx(beat_ctx), sheet_short_scene)

    valid_30s_sheet = EpisodeBeatSheet(
        title="第1集",
        summary="扎实三场。",
        hook="开场钩子。",
        cliff="结尾悬念。",
        scenes=[
            SceneBeatPlan(index=1, sceneId="S01", characters=["C01"], goal="夜市开场冲突", targetSeconds=30),
            SceneBeatPlan(index=2, sceneId="S02", characters=["C01"], goal="大院对峙反转", targetSeconds=60),
            SceneBeatPlan(
                index=3, sceneId="S03", characters=["C01"], goal="修表摊真相揭晓", targetSeconds=30
            ),
        ],
    )
    assert len(verify_beat_sheet(_dummy_run_ctx(beat_ctx), valid_30s_sheet).scenes) == 3

    # 3) detect_in_scene_location_cut & episode_problems: 抓场内偷切地点，但不误伤镜头切特写或目光望向远处
    scenes_cards = outline_4scenes.scenes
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
        ep_bad_cut, outline_4scenes.episodes[0], outline_4scenes, 120, check_duration=False
    )
    assert any("严禁在同一场内用动作描写偷换物理地点" in item for item in problems)
