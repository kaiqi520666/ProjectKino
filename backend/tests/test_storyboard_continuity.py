import json
from uuid import uuid4

import pytest
from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.messages import ModelResponse, TextPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RunUsage

from app.modules.llm_engine.schema import (
    Asset,
    AssetResult,
    Beat,
    Character,
    Episode,
    EpisodePlan,
    Outline,
    ProjectSettings,
    PropCard,
    Scene,
    SceneCard,
    ScriptResult,
)
from app.modules.llm_engine.storyboard_gen import (
    Cut,
    CutDesign,
    DesignContext,
    FreeformClipContext,
    FreeformClipDesign,
    FreeformCutDesign,
    Segment,
    SegmentDesign,
    StoryboardDesign,
    _align_high_view_camera,
    _pad_cuts_to_cap,
    _verify_freeform_clip,
    compose_seedance,
    extract_clip_scene_codes,
    extract_prompt_boundary_cuts,
    generate_new_clip_storyboard,
    regenerate_clip_storyboard,
    split_episode,
    verify_designs,
    write_designs,
)
from app.modules.studio.models import StoryboardClip as DbStoryboardClip
from app.workers.ai_tasks import _clip_neighbor_context


def _dummy_run_ctx(deps, *, retry: int = 0, max_retries: int = 2) -> RunContext:
    return RunContext(
        deps=deps,
        model=FunctionModel(lambda _m, _i: ModelResponse(parts=[TextPart(content="{}")])),
        usage=RunUsage(),
        retry=retry,
        max_retries=max_retries,
    )


def _make_base_script_and_assets(*, cap: int = 15) -> tuple[ScriptResult, AssetResult]:
    settings = ProjectSettings(
        name="一殿风雪测试",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        secondsPerEpisode=60,
        maxSegmentDuration=cap,
    )
    outline = Outline(
        continuity="古装写实风雪荒寺。",
        characters=[
            Character(id="C01", name="沈砚", role="女主", voice="清冷女中音"),
            Character(id="C02", name="裴无咎", role="男主", voice="低沉男低音"),
        ],
        scenes=[
            SceneCard(id="S01", name="荒寺大殿", kind="内景", time="日间"),
            SceneCard(id="S02", name="殿外雪廊", kind="外景", time="日间"),
        ],
        props=[],
        episodes=[
            EpisodePlan(
                number=1,
                title="一殿风雪",
                summary="大殿对峙。",
                hook="破冰入殿。",
                suspense="殿门合拢。",
                ending="陷入黑暗。",
                characterIds=["C01", "C02"],
                sceneIds=["S01", "S02"],
                propIds=[],
            )
        ],
    )
    s01_scene_a = Scene(
        sceneId="S01",
        lighting="日间雪光：破纸窗透入天光，殿内无灯火。",
        characters=["C01", "C02"],
        props=[],
        flow=[
            Beat(action="沈砚一脚踏碎殿门薄冰，红衣扫过积雪停在佛前三步处。"),
            Beat(action="裴无咎背光立在立柱旁，衣摆纹丝不动。"),
            Beat(speaker="C02", delivery="低哑", line="三年了，你还敢一个人进这座殿。"),
            Beat(speaker="C01", delivery="冷硬", line="奉命来的。今夜带你出去。"),
            Beat(speaker="C02", delivery="冷笑", line="你欠的债，也该有人还。"),
        ],
    )
    s01_scene_b = Scene(
        sceneId="S01",
        lighting="雪光随两人移动在佛像与青砖上扫出明暗条带，尘雪在光柱里浮动。",
        characters=["C01", "C02"],
        props=[],
        flow=[
            Beat(action="沈砚不再答话，抢上一步，一掌拍向他胸口。"),
            Beat(action="裴无咎侧身卸力，抬肘封住她咽喉。"),
            Beat(speaker="C02", delivery="压低声音", line="杀还是护，你手上没个准数。"),
            Beat(action="两人脚下青砖被蹬得寸寸错位，衣袂翻飞。"),
            Beat(speaker="C02", delivery="贴近耳边", line="你袖里那把刀，三年没敢出鞘。"),
        ],
    )
    s01_scene_night = Scene(
        sceneId="S01",
        lighting="深夜烛火：大殿陷入夜色，唯有案上一豆孤烛摇曳。",
        characters=["C01", "C02"],
        props=[],
        flow=[
            Beat(action="沈砚独自坐在青砖上擦拭短刀，火光映在她眉眼。"),
            Beat(action="殿外寒风呼啸，窗纸发出细碎颤声。"),
            Beat(speaker="C01", delivery="低语", line="天快亮了，外头的人随时会摸上来。"),
            Beat(action="裴无咎起身吹熄案上孤烛。"),
            Beat(speaker="C02", delivery="淡声", line="那就趁现在从后廊动身。"),
        ],
    )
    s02_scene = Scene(
        sceneId="S02",
        lighting="日间雪光：廊外大雪纷飞。",
        characters=["C01"],
        props=[],
        flow=[
            Beat(action="沈砚推开大殿侧门踏入风雪长廊，积雪没过鞋面。"),
            Beat(action="她伏低身形靠在朱红廊柱后观察院门。"),
            Beat(speaker="C01", delivery="自语", line="北门守卫换班了，先绕过去。"),
            Beat(action="她回望一眼荒寺屋脊，衣袂被狂风卷起。"),
            Beat(action="漫天风雪迅速盖过石阶上的脚印。"),
        ],
    )
    ep = Episode(
        number=1,
        title="一殿风雪",
        summary="大殿对峙。",
        hook="破冰入殿。",
        cliff="陷入黑暗。",
        hookBeat=(1, 1),
        scenes=[s01_scene_a, s01_scene_b, s01_scene_night, s02_scene],
        targetSeconds=60,
        seconds=60.0,
        script="测试正文",
    )
    assets = AssetResult(
        settings=settings,
        assets=[
            Asset(
                id="C01",
                kind="character",
                name="沈砚",
                description="红衣女侠",
                prompt="红衣女侠",
                voice="清冷女中音",
                episodeNumbers=[1],
                imageUrl="https://cdn.example.com/c01.png",
            ),
            Asset(
                id="C02",
                kind="character",
                name="裴无咎",
                description="玄衣男子",
                prompt="玄衣男子",
                voice="低沉男低音",
                episodeNumbers=[1],
                imageUrl="https://cdn.example.com/c02.png",
            ),
            Asset(
                id="S01",
                kind="scene",
                name="荒寺大殿",
                description="明代荒寺大殿",
                prompt="明代荒寺大殿",
                episodeNumbers=[1],
                imageUrl="https://cdn.example.com/s01_front.png",
                sceneViews={
                    "reverse": "https://cdn.example.com/s01_reverse.png",
                    "left": "https://cdn.example.com/s01_left.png",
                    "high": "https://cdn.example.com/s01_high.png",
                },
            ),
            Asset(
                id="S02",
                kind="scene",
                name="殿外雪廊",
                description="荒寺外雪廊",
                prompt="荒寺外雪廊",
                episodeNumbers=[1],
                imageUrl="https://cdn.example.com/s02_front.png",
                sceneViews={},
            ),
        ],
    )
    return ScriptResult(settings=settings, outline=outline, episodes=[ep]), assets


def test_incoming_seam_classification_and_no_head_establishing_pad_on_continuous():
    script, _ = _make_base_script_and_assets(cap=15)
    segs = split_episode(script.episodes[0], 15)
    assert len(segs) == 4
    # 1: opening; 2: same S01 daylight continuous (no false time jump on "无灯火");
    # 3: same S01 day->night shift => time_jump; 4: S01->S02 => scene_cut
    assert segs[0].incoming_seam == "opening"
    assert segs[1].incoming_seam == "same_scene_continuous"
    assert segs[2].incoming_seam == "same_scene_time_jump"
    assert segs[3].incoming_seam == "scene_cut"

    # When a short segment requires 2 visual pads:
    short_cuts = (
        Cut(
            index=1,
            beats=(Beat(action="沈砚侧身抬手。"),),
            seconds=3.5,
            beat_range=(1, 1),
            scene_id="S01",
        ),
        Cut(
            index=2,
            beats=(Beat(speaker="C01", line="别动。"),),
            seconds=3.0,
            beat_range=(2, 2),
            scene_id="S01",
        ),
    )
    padded_continuous = _pad_cuts_to_cap(short_cuts, 15, incoming_seam="same_scene_continuous")
    assert padded_continuous[0].visual_beat == ""  # Never prepends 开场环境建立 on continuous seam
    assert "严禁提前演出下一段节拍动作" in padded_continuous[-1].visual_beat

    padded_cut = _pad_cuts_to_cap(short_cuts, 15, incoming_seam="scene_cut")
    assert "开场环境建立" in padded_cut[0].visual_beat


def test_split_episode_intra_scene_prefers_dialogue_end():
    script, _ = _make_base_script_and_assets(cap=15)
    long_scene = Scene(
        sceneId="S01",
        lighting="日间雪光",
        characters=["C01", "C02"],
        props=[],
        flow=[
            Beat(action="沈砚迈步入殿。"),
            Beat(speaker="C02", delivery="低沉", line="你终于来了，我等了整整三年。"),
            Beat(action="她手按剑柄上前两步。"),
            Beat(speaker="C01", delivery="冷声", line="废话少说，今晚必须有个了断。"),
            Beat(action="裴无咎缓慢转身，目光沉静。"),
            Beat(speaker="C02", delivery="冷笑", line="那就看看你这三年长进了多少。"),
            Beat(action="两人气势在寒风中紧绷。"),
            Beat(action="殿外积雪从檐角轰然滑落。"),
        ],
    )
    ep = script.episodes[0].model_copy(update={"scenes": [long_scene]})
    segs = split_episode(ep, 15)
    assert len(segs) >= 2
    first_end_beat_idx = segs[0].beat_range[1]
    assert long_scene.flow[first_end_beat_idx - 1].line is not None


def test_high_view_camera_align_covers_all_variants_without_mutating_actions():
    assert _align_high_view_camera("仰拍机位，殿顶轰然一震") == "高机位俯拍，殿顶轰然一震"
    assert _align_high_view_camera("低机位，两人对峙") == "高机位俯拍，两人对峙"
    assert _align_high_view_camera("仰角镜头，大雪纷飞") == "高机位俯拍，大雪纷飞"
    assert _align_high_view_camera("平拍机位，红衣女子站立") == "高机位俯拍，红衣女子站立"
    assert _align_high_view_camera("平视高机位俯拍全景，两人隔桌对坐") == "高机位俯拍全景，两人隔桌对坐"
    assert _align_high_view_camera("平视俯拍，街道人群") == "高机位俯拍，街道人群"
    # Character actions must NOT be mutated
    action_text = "沈砚抬头仰望殿顶，目光冷峻，随后平视对方。"
    assert _align_high_view_camera(action_text) == action_text

    # High-view slot must downgrade to front on 中景 (only allowed on 全景 / 远景)
    script, assets = _make_base_script_and_assets(cap=15)
    scene = script.episodes[0].scenes[0]
    seg = Segment(
        index=1,
        scene=scene,
        scenes=(scene,),
        cuts=(
            Cut(
                index=1,
                beats=(Beat(action="两人隔桌对坐。"),),
                seconds=15.0,
                beat_range=(1, 1),
                scene_id="S01",
            ),
        ),
        seconds=15,
        beat_range=(1, 1),
        incoming_seam="opening",
    )
    med_design = SegmentDesign(
        id=1,
        references=["C01", "C02", "S01"],
        sceneLayout="会议室左侧落地窗，右侧长桌",
        cuts=[
            CutDesign(
                index=1,
                shotSize="中景",
                camera="缓慢拉镜",
                lens="35mm 广角",
                shot="平视高机位俯拍，沈砚与裴无咎隔桌对坐。",
                framePrompt="中景，隔桌对坐",
                sceneViewKey="high",
            )
        ],
    )
    med_prompt = compose_seedance(seg, med_design, script, assets)
    assert "（俯拍全景 @[图片6]）" not in med_prompt


def test_compose_seedance_reverse_anti_teleport_guard():
    script, assets = _make_base_script_and_assets(cap=15)
    scene = script.episodes[0].scenes[0]
    seg = Segment(
        index=4,
        scene=scene,
        scenes=(scene,),
        cuts=(
            Cut(
                index=1,
                beats=(Beat(action="殿门被风轰然合拢，天光骤断。"),),
                seconds=7.5,
                beat_range=(1, 1),
                scene_id="S01",
            ),
            Cut(
                index=2,
                beats=(Beat(action="沈砚转身推门离开大殿。"),),
                seconds=7.5,
                beat_range=(2, 2),
                scene_id="S01",
            ),
        ),
        seconds=15,
        beat_range=(1, 2),
        incoming_seam="same_scene_continuous",
    )
    design = SegmentDesign(
        id=4,
        references=["C01", "C02", "S01"],
        sceneLayout="画面左侧为破纸木门，右侧为佛像高台，冷白雪光自左上方斜射",
        cuts=[
            CutDesign(
                index=1,
                shotSize="全景",
                camera="快速推镜",
                lens="35mm 广角",
                shot="平视机位，荒寺大殿殿门被风轰然合拢，沈砚与裴无咎立于柱旁阴影中。",
                framePrompt="全景，殿门合拢",
                sceneViewKey="reverse",
            ),
            CutDesign(
                index=2,
                shotSize="中景",
                camera="跟拍",
                lens="50mm 标准",
                shot="平视机位，沈砚转身推门离开。",
                framePrompt="中景，推门离开",
                sceneViewKey="reverse",
            ),
        ],
    )
    prompt_text = compose_seedance(seg, design, script, assets)
    assert "反打视角仅表示机位转至对侧拍摄，人物保持原有区域站位不瞬移" in prompt_text
    assert "背景门口" not in prompt_text
    # Cut 1 is wide (全景) with no locomotion => explicit stay-in-place anchor
    assert "（反打视角 @[图片4]，机位转至对侧、人物保持原位）" in prompt_text
    # Cut 2 has explicit locomotion ("推门离开") => standard reverse tag without stay-in-place contradiction
    cut2_line = next(line for line in prompt_text.splitlines() if line.startswith("[8-15s]"))
    assert "人物保持原位" not in cut2_line

    # Close-up / medium reverse shots should stay clean without repeating stay-in-place boilerplate
    closeup_design = SegmentDesign(
        id=4,
        references=["C01", "C02", "S01"],
        sceneLayout="海边礁石滩，浪花在画面左侧拍岸，远方灯塔在右侧",
        cuts=[
            CutDesign(
                index=1,
                shotSize="近景",
                camera="固定镜头",
                lens="85mm 浅景深",
                shot="平视机位，沈砚抬眼看向裴无咎。",
                framePrompt="近景，海边对视",
                sceneViewKey="reverse",
            ),
            CutDesign(
                index=2,
                shotSize="全景",
                camera="跟拍",
                lens="35mm 广角",
                shot="平视机位，沈砚起身跑向岸边越野车。",
                framePrompt="全景，跑向车旁",
                sceneViewKey="reverse",
            ),
        ],
    )
    closeup_prompt = compose_seedance(seg, closeup_design, script, assets)
    c1_line = next(line for line in closeup_prompt.splitlines() if line.startswith("[0-8s]"))
    c2_line = next(line for line in closeup_prompt.splitlines() if line.startswith("[8-15s]"))
    assert "（反打视角 @[图片4]）" in c1_line
    assert "人物保持原位" not in c1_line
    assert "人物保持原位" not in c2_line


def test_modern_and_english_time_jump_classification():
    script, _ = _make_base_script_and_assets(cap=15)
    s_day = Scene(
        sceneId="S01",
        lighting="日间阳光：落地窗洒进午后阳光。",
        characters=["C01", "C02"],
        props=[],
        flow=[
            Beat(action="林澈把签好字的保密合同缓缓推到会议桌中央。"),
            Beat(speaker="C01", delivery="冷静", line="这份方案我只给你三天时间考虑，三天后给我答复。"),
            Beat(action="周野合上文件夹，低头盯着封面的印章沉默片刻。"),
            Beat(action="日光在玻璃会议桌上拉出长影，空调风声微响。"),
            Beat(speaker="C02", delivery="淡声", line="好，三天后我带着修改意见准时过来。"),
        ],
    )
    s_later = Scene(
        sceneId="S01",
        lighting="日间阳光：落地窗透进清冷晨光。",
        characters=["C01", "C02"],
        props=[],
        flow=[
            Beat(action="三天后，林澈推开同一间会议室的玻璃门快步走入。"),
            Beat(action="周野已经坐在长桌右侧翻看厚厚的财务报告。"),
            Beat(speaker="C02", delivery="平静", line="你的核心条款我改了两条，先看看能不能接受。"),
            Beat(action="林澈走到桌旁拉开椅子坐下，目光扫过红笔批注。"),
            Beat(speaker="C01", delivery="冷笑", line="你比我想象的还要着急，看来外头确实出事了。"),
        ],
    )
    s_neon = Scene(
        sceneId="S01",
        lighting="夜晚霓虹：窗外城市霓虹映在玻璃上。",
        characters=["C01", "C02"],
        props=[],
        flow=[
            Beat(action="当晚，林澈独自站在落地窗前接起加密电话。"),
            Beat(speaker="C01", delivery="压低声音", line="周野已经起疑了，原定计划必须立刻提前。"),
            Beat(action="她挂断电话，指尖抵在冰凉的玻璃上望向楼下车流。"),
            Beat(action="霓虹红蓝光影交错，映出她紧锁的眉头。"),
            Beat(speaker="C01", delivery="自语", line="天亮之前必须拿到原始底稿，不能再等了。"),
        ],
    )
    ep = script.episodes[0].model_copy(update={"scenes": [s_day, s_later, s_neon]})
    segs = split_episode(ep, 15)
    assert len(segs) == 3
    assert segs[0].incoming_seam == "opening"
    assert segs[1].incoming_seam == "same_scene_time_jump"
    assert segs[2].incoming_seam == "same_scene_time_jump"
    # Verify time-jump beat stays at start of segment 2 rather than swallowed into segment 1
    assert segs[1].cuts[0].beats[0].action is not None
    assert "三天后" in segs[1].cuts[0].beats[0].action


def test_verify_designs_and_freeform_reject_shot_meta_ref_but_allow_normal_story_words():
    deps = DesignContext(
        expected={1: (1,)},
        available={1: frozenset({"S01", "C01"})},
        forbidden_names=("沈砚",),
        root_by_id={"S01": "S01", "C01": "C01"},
        kind_by_id={"S01": "scene", "C01": "character"},
        required_scenes={1: ("S01",)},
        name_by_id={"S01": "荒寺大殿", "C01": "沈砚"},
    )
    bad_design = StoryboardDesign(
        segments=[
            SegmentDesign(
                id=1,
                references=["S01", "C01"],
                sceneLayout="荒寺大殿左侧破窗透雪光，右侧佛像静立",
                cuts=[
                    CutDesign(
                        index=1,
                        shotSize="中景",
                        camera="固定镜头",
                        shot="承接上段尾姿，沈砚立于画面左侧面向右侧抬手按剑。",
                        framePrompt="中景，沈砚按剑",
                    )
                ],
            )
        ]
    )
    with pytest.raises(ModelRetry, match="跨段元指代"):
        verify_designs(_dummy_run_ctx(deps), bad_design)

    ok_design = StoryboardDesign(
        segments=[
            SegmentDesign(
                id=1,
                references=["S01", "C01"],
                sceneLayout="荒寺大殿左侧破窗透雪光，右侧佛像静立",
                cuts=[
                    CutDesign(
                        index=1,
                        shotSize="中景",
                        camera="固定镜头",
                        shot="平视侧面机位，沈砚立于画面左侧面向右侧，扫了一眼刚才落雪的门槛。",
                        framePrompt="中景，沈砚回望门槛",
                    )
                ],
            )
        ]
    )
    assert verify_designs(_dummy_run_ctx(deps), ok_design) is ok_design

    free_deps = FreeformClipContext(
        allowed_refs=frozenset({"S01", "C01"}),
        require_refs=True,
        root_by_id={"S01": "S01", "C01": "C01"},
        kind_by_id={"S01": "scene", "C01": "character"},
        forbidden_names=("沈砚",),
        min_cuts=1,
        max_cuts=3,
        name_by_id={"S01": "荒寺大殿", "C01": "沈砚"},
    )
    bad_free = FreeformClipDesign(
        references=["S01", "C01"],
        sceneLayout="荒寺大殿左侧破窗透雪光，右侧佛像静立",
        cuts=[
            FreeformCutDesign(
                index=1,
                seconds=5.0,
                shotSize="中景",
                camera="固定镜头",
                shot="延续上一镜，沈砚缓缓收剑。",
                framePrompt="中景，沈砚收剑",
            )
        ],
    )
    with pytest.raises(ModelRetry, match="跨段元指代"):
        _verify_freeform_clip(_dummy_run_ctx(free_deps), bad_free)


@pytest.mark.asyncio
async def test_write_designs_cross_batch_uses_ending_scene_and_injects_do_not_advance():
    script, assets = _make_base_script_and_assets(cap=15)
    ep = script.episodes[0]
    s01 = ep.scenes[0]
    s02 = ep.scenes[3]
    # 5 segments => batch 1 (segs 1..4) where seg 4 is cross-scene S01->S02, batch 2 (seg 5 is S02)
    segments = [
        Segment(
            index=1,
            scene=s01,
            scenes=(s01,),
            cuts=(
                Cut(
                    index=1,
                    beats=(Beat(action="沈砚入殿。"),),
                    seconds=15.0,
                    beat_range=(1, 1),
                    scene_id="S01",
                ),
            ),
            seconds=15,
            beat_range=(1, 1),
            incoming_seam="opening",
        ),
        Segment(
            index=2,
            scene=s01,
            scenes=(s01,),
            cuts=(
                Cut(
                    index=1,
                    beats=(Beat(action="沈砚出掌。"),),
                    seconds=15.0,
                    beat_range=(2, 2),
                    scene_id="S01",
                ),
            ),
            seconds=15,
            beat_range=(2, 2),
            incoming_seam="same_scene_continuous",
        ),
        Segment(
            index=3,
            scene=s01,
            scenes=(s01,),
            cuts=(
                Cut(
                    index=1,
                    beats=(Beat(action="沈砚扣腕。"),),
                    seconds=15.0,
                    beat_range=(3, 3),
                    scene_id="S01",
                ),
            ),
            seconds=15,
            beat_range=(3, 3),
            incoming_seam="same_scene_continuous",
        ),
        Segment(
            index=4,
            scene=s01,
            scenes=(s01, s02),
            cuts=(
                Cut(
                    index=1,
                    beats=(Beat(action="殿门合拢。"),),
                    seconds=7.5,
                    beat_range=(4, 4),
                    scene_id="S01",
                ),
                Cut(
                    index=2,
                    beats=(Beat(action="沈砚冲出侧门到雪廊。"),),
                    seconds=7.5,
                    beat_range=(5, 5),
                    scene_id="S02",
                ),
            ),
            seconds=15,
            beat_range=(4, 5),
            incoming_seam="same_scene_continuous",
        ),
        Segment(
            index=5,
            scene=s02,
            scenes=(s02,),
            cuts=(
                Cut(
                    index=1,
                    beats=(Beat(action="雪廊远处黑影闪现。"),),
                    seconds=15.0,
                    beat_range=(6, 6),
                    scene_id="S02",
                ),
            ),
            seconds=15,
            beat_range=(6, 6),
            incoming_seam="same_scene_continuous",
        ),
    ]

    captured_payloads: list[dict] = []

    def responder(messages, _info):
        user_part = next(p for m in reversed(messages) for p in m.parts if isinstance(p, UserPromptPart))
        raw = user_part.content[0] if isinstance(user_part.content, list) else user_part.content
        data = json.loads(raw)
        captured_payloads.append(data)
        out_segs = []
        for seg_in in data["segments"]:
            scene_ids = [sc["sceneId"] for sc in seg_in["scenes"]]
            out_segs.append(
                {
                    "id": seg_in["id"],
                    "references": [*scene_ids, "C01"],
                    "sceneLayout": f"{seg_in['scene']}左侧有窗，右侧有柱，冷白雪光斜入",
                    "soundscape": "寒风低啸",
                    "music": "",
                    "cuts": [
                        {
                            "index": c["index"],
                            "shotSize": "中景",
                            "camera": "固定镜头",
                            "lens": "50mm 标准",
                            "shot": (
                                f"平视机位，沈砚在画面左侧面朝右侧停顿"
                                f"（第{seg_in['id']}段镜{c['index']}）。"
                            ),
                            "sfx": "",
                            "framePrompt": "中景，沈砚立于画面左侧",
                        }
                        for c in seg_in["cuts"]
                    ],
                }
            )
        return ModelResponse(parts=[TextPart(content=json.dumps({"segments": out_segs}, ensure_ascii=False))])

    designs = await write_designs(FunctionModel(responder), ep, segments, script, assets=assets)
    assert len(designs) == 5
    assert len(captured_payloads) == 2

    # Batch 1: seg 4 must receive nextSegmentDoNotAdvance pointing to seg 5 across batch boundary
    batch1_seg4 = captured_payloads[0]["segments"][3]
    assert batch1_seg4["endingSceneId"] == "S02"
    assert batch1_seg4["nextSegmentDoNotAdvance"]["nextSegmentId"] == 5
    assert any("黑影闪现" in text for text in batch1_seg4["nextSegmentDoNotAdvance"]["firstCutBeats"])

    # Batch 2: previousSceneLayout must use S02 (ending scene of A->B seg 4), NOT S01, and carry lastCutShot
    prev_layout = captured_payloads[1]["previousSceneLayout"]
    assert prev_layout["sceneId"] == "S02"
    assert prev_layout["scene"] == "殿外雪廊"
    assert "第4段镜2" in prev_layout["lastCutShot"]


@pytest.mark.asyncio
async def test_neighbor_context_parses_boundary_cuts_and_bridges_rewrite_and_insert():
    long_prompt = (
        "角色外观参考：@[图片1]、@[图片2]\n"
        "场景环境参考（荒寺大殿）：@[图片3]（主视角）、@[图片4]（反打视角）——" + ("静态说明" * 90) + "\n\n"
        "分镜时间轴：\n"
        "[0-5s] 全景，35mm 广角，缓慢推镜。沈砚立于画面左侧踏碎薄冰。无台词。<薄冰碎裂>\n"
        "[5-10s] 近景，85mm 浅景深，固定镜头。裴无咎居画面右侧低声开口。@[图片2]：{三年了。}<风声>\n"
        "[10-15s] 中景，50mm 标准，平稳横移。裴无咎在画面右侧冷笑转身，面向左侧沈砚。无台词。<衣摆声>\n"
    )
    boundary = extract_prompt_boundary_cuts(long_prompt)
    assert boundary["firstCut"].startswith("[0-5s]")
    assert "踏碎薄冰" in boundary["firstCut"]
    assert boundary["lastCut"].startswith("[10-15s]")
    assert "冷笑转身" in boundary["lastCut"]

    clip_row = DbStoryboardClip(
        id=uuid4(),
        project_id=uuid4(),
        episode_id=uuid4(),
        clip_index=1,
        duration_seconds=15,
        prompt=long_prompt,
        blocking="左侧破门，右侧佛像。",
        references=[
            {"index": 1, "kind": "character", "assetCode": "C01"},
            {"index": 2, "kind": "scene", "assetCode": "S01"},
            {"index": 3, "kind": "scene", "assetCode": "S02"},
        ],
    )
    assert extract_clip_scene_codes(clip_row.references) == ["S01", "S02"]
    ctx = _clip_neighbor_context(clip_row)
    assert ctx is not None
    assert "promptExcerpt" not in ctx
    assert ctx["sceneCodes"] == ["S01", "S02"]
    assert "踏碎薄冰" in ctx["firstCut"]
    assert "冷笑转身" in ctx["lastCut"]

    # Verify regenerate_clip_storyboard (matched_segment) passes prev trailing scene & next firstCut
    script, assets = _make_base_script_and_assets(cap=15)
    ep = script.episodes[0]
    segs = split_episode(ep, 15)
    captured_regen: list[dict] = []

    def regen_responder(messages, _info):
        user_part = next(p for m in reversed(messages) for p in m.parts if isinstance(p, UserPromptPart))
        raw = user_part.content[0] if isinstance(user_part.content, list) else user_part.content
        data = json.loads(raw)
        captured_regen.append(data)
        seg_in = data["segments"][0]
        return ModelResponse(
            parts=[
                TextPart(
                    content=json.dumps(
                        {
                            "segments": [
                                {
                                    "id": seg_in["id"],
                                    "references": ["S01", "C01", "C02"],
                                    "sceneLayout": "荒寺大殿左侧破门，右侧佛像，冷白雪光斜入",
                                    "soundscape": "殿外风雪低啸",
                                    "music": "",
                                    "cuts": [
                                        {
                                            "index": c["index"],
                                            "shotSize": "中景",
                                            "camera": "固定镜头",
                                            "lens": "50mm 标准",
                                            "shot": "平视机位，沈砚在画面左侧面朝右侧裴无咎出掌。",
                                            "sfx": "",
                                            "framePrompt": "中景，两人对峙",
                                        }
                                        for c in seg_in["cuts"]
                                    ],
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    await regenerate_clip_storyboard(
        FunctionModel(regen_responder),
        script=script,
        episode=ep,
        assets=assets,
        clip_index=2,
        clip_beats=segs[1].beat_range,
        duration_seconds=15,
        current_prompt="",
        current_references=[],
        refresh_references=True,
        prev_clip={
            "clipIndex": 1,
            "blocking": "左侧破门，右侧佛像。",
            "sceneCodes": ["S01"],
            "lastCut": "[13-15s] 裴无咎居右侧冷笑望向左侧沈砚。",
        },
        next_clip={
            "clipIndex": 3,
            "blocking": "左侧破门，右侧佛像。",
            "sceneCodes": ["S01"],
            "firstCut": "[0-5s] 沈砚左肩一沉露空门，反手扣住裴无咎腕脉。",
        },
    )
    assert captured_regen[0]["previousSceneLayout"]["sceneId"] == "S01"
    assert "冷笑望向左侧沈砚" in captured_regen[0]["previousSceneLayout"]["lastCutShot"]
    assert "扣住裴无咎腕脉" in captured_regen[0]["segments"][0]["nextSegmentDoNotAdvance"]["firstCut"]

    # Verify generate_new_clip_storyboard receives prevClip.lastCut and nextClip.firstCut
    captured_insert: list[dict] = []

    def insert_responder(messages, _info):
        user_part = next(p for m in reversed(messages) for p in m.parts if isinstance(p, UserPromptPart))
        raw = user_part.content[0] if isinstance(user_part.content, list) else user_part.content
        captured_insert.append(json.loads(raw))
        return ModelResponse(
            parts=[
                TextPart(
                    content=json.dumps(
                        {
                            "references": ["S01", "C01", "C02"],
                            "sceneLayout": "荒寺大殿左侧破门，右侧佛像，冷白雪光斜入",
                            "soundscape": "风雪低啸",
                            "music": "",
                            "cuts": [
                                {
                                    "index": 1,
                                    "seconds": 5.0,
                                    "shotSize": "中景",
                                    "camera": "固定镜头",
                                    "lens": "50mm 标准",
                                    "shot": "平视机位，沈砚立于画面左侧面向右侧裴无咎，手指微蜷。",
                                    "dialogue": "",
                                    "sfx": "",
                                    "framePrompt": "中景，两人对峙",
                                },
                                {
                                    "index": 2,
                                    "seconds": 5.0,
                                    "shotSize": "近景",
                                    "camera": "缓慢推镜",
                                    "lens": "85mm 浅景深",
                                    "shot": "平视机位，裴无咎在画面右侧微微侧首，目光冷冽。",
                                    "dialogue": "",
                                    "sfx": "",
                                    "framePrompt": "近景，裴无咎侧首",
                                },
                            ],
                        },
                        ensure_ascii=False,
                    )
                )
            ]
        )

    await generate_new_clip_storyboard(
        FunctionModel(insert_responder),
        script=script,
        episode=ep,
        assets=assets,
        duration_seconds=10,
        prev_clip={
            "clipIndex": 1,
            "blocking": "左侧破门，右侧佛像。",
            "sceneCodes": ["S01"],
            "lastCut": "[13-15s] 尾镜原文",
        },
        next_clip={
            "clipIndex": 2,
            "blocking": "左侧破门，右侧佛像。",
            "sceneCodes": ["S01"],
            "firstCut": "[0-5s] 首镜原文",
        },
    )
    assert captured_insert[0]["prevClip"]["lastCut"] == "[13-15s] 尾镜原文"
    assert captured_insert[0]["nextClip"]["firstCut"] == "[0-5s] 首镜原文"


def test_boundary_cut_extraction_resolves_slot_tokens_to_asset_names():
    prompt_text = (
        "分镜时间轴：\n"
        "[0-8s] 中景。@[图片1]坐在右侧摇扇，望向左侧@[图片2]。\n"
        "[8-15s] 特写。@[图片2]指尖按住@[图片4]，抬头逼视@[图片1]。"
    )
    refs = [
        {"index": 1, "kind": "character", "name": "陆老板", "assetCode": "C02"},
        {"index": 2, "kind": "character", "name": "沈青禾", "assetCode": "C01"},
        {"index": 3, "kind": "scene", "name": "民国老茶馆二楼 · 侧面视角", "assetCode": "S01"},
        {"index": 4, "kind": "prop", "name": "泛黄账本", "assetCode": "P01"},
    ]
    extracted = extract_prompt_boundary_cuts(prompt_text, refs)
    assert "陆老板" in extracted["firstCut"]
    assert "沈青禾" in extracted["firstCut"]
    assert "@[图片1]" not in extracted["firstCut"]
    assert "沈青禾指尖按住泛黄账本，抬头逼视陆老板" in extracted["lastCut"]
    assert "@[图片2]" not in extracted["lastCut"]


def test_compose_seedance_cross_scene_prop_isolation_and_empty_sfx_filter():
    script, assets = _make_base_script_and_assets(cap=30)
    outline_with_props = script.outline.model_copy(
        update={
            "props": [
                PropCard(id="P01", name="黑色录音笔", role="证物"),
                PropCard(id="P02", name="波形监测平板", role="监听设备"),
            ]
        }
    )
    script = script.model_copy(update={"outline": outline_with_props})
    assets = assets.model_copy(
        update={
            "assets": [
                *assets.assets,
                Asset(
                    id="P01",
                    kind="prop",
                    name="黑色录音笔",
                    description="黑色录音笔",
                    prompt="黑色录音笔",
                    episodeNumbers=[1],
                    imageUrl="https://cdn.example.com/p01.png",
                ),
                Asset(
                    id="P02",
                    kind="prop",
                    name="波形监测平板",
                    description="波形监测平板",
                    prompt="波形监测平板",
                    episodeNumbers=[1],
                    imageUrl="https://cdn.example.com/p02.png",
                ),
            ]
        }
    )
    sc_a = Scene(
        sceneId="S01",
        lighting="夜晚冷光",
        characters=["C01"],
        props=["P01"],
        flow=[Beat(action="沈砚按下黑色录音笔。")],
    )
    sc_b = Scene(
        sceneId="S02",
        lighting="夜晚蓝光",
        characters=["C02"],
        props=["P02"],
        flow=[Beat(action="裴无咎盯住波形监测平板。")],
    )
    seg = Segment(
        index=1,
        scene=sc_a,
        scenes=(sc_a, sc_b),
        cuts=(
            Cut(index=1, beats=(sc_a.flow[0],), seconds=15.0, beat_range=(1, 1), scene_id="S01"),
            Cut(index=2, beats=(sc_b.flow[0],), seconds=15.0, beat_range=(2, 2), scene_id="S02"),
        ),
        seconds=30,
        beat_range=(1, 2),
        incoming_seam="opening",
    )
    design = SegmentDesign(
        id=1,
        references=["C01", "C02", "S01", "S02", "P01", "P02"],
        sceneLayout="Open wooden pier over dark water.",
        cuts=[
            CutDesign(
                index=1,
                shotSize="近景",
                camera="固定镜头",
                shot="沈砚按下黑色录音笔。",
                sfx="无",
                framePrompt="近景，按录音笔",
            ),
            CutDesign(
                index=2,
                shotSize="近景",
                camera="固定镜头",
                shot="裴无咎盯住波形监测平板。",
                sfx="none",
                framePrompt="近景，看平板",
            ),
        ],
    )
    out = compose_seedance(seg, design, script, assets)
    assert "严禁跨场景人物或道具同框串台" in out
    assert "与道具 @[图片8]" in out
    assert "与道具 @[图片9]" in out
    assert "<无>" not in out
    assert "<none>" not in out
    assert ".。" not in out


def test_english_dusk_to_morning_time_jump_splits_cleanly():
    script, _ = _make_base_script_and_assets(cap=15)
    s_dusk = Scene(
        sceneId="S01",
        lighting="Dusk overcast fog: pale amber twilight fades over the water.",
        characters=["C01", "C02"],
        props=[],
        flow=[
            Beat(action="Elena stops at the wet wooden railing on the left as fog drifts past."),
            Beat(speaker="C02", delivery="low", line="Box forty-two. Do not open it until sunrise."),
            Beat(action="Marcus turns around and walks quickly away into the thick white fog."),
            Beat(speaker="C01", delivery="firm", line="Marcus! Wait, who paid you to hide this?"),
        ],
    )
    s_morning = Scene(
        sceneId="S01",
        lighting="Cold morning daylight: pale silver sunlight cuts across the empty pier.",
        characters=["C01"],
        props=[],
        flow=[
            Beat(action="Next morning, Elena stands alone at the same wooden railing."),
            Beat(speaker="C01", delivery="quiet", line="Box forty-two was already empty."),
            Beat(action="She closes her fist tightly and stares down the empty pier."),
            Beat(action="Cold waves slap rhythmically against the dark pilings below."),
        ],
    )
    ep = script.episodes[0].model_copy(update={"scenes": [s_dusk, s_morning]})
    segs = split_episode(ep, 15)
    assert len(segs) >= 2
    assert segs[0].incoming_seam == "opening"
    morning_seg = next(
        (
            s
            for s in segs
            for first_real in [next((c for c in s.cuts if c.beats), None)]
            if first_real is not None
            and "Next morning" in (first_real.beats[0].action or "")
        ),
        None,
    )
    assert morning_seg is not None
    assert morning_seg.incoming_seam == "same_scene_time_jump"


def test_compose_seedance_english_cut_punctuation_and_scene_hard_cut_dedup():
    script, assets = _make_base_script_and_assets(cap=30)
    sc_a = Scene(
        sceneId="S01",
        lighting="Dusk fog",
        characters=["C01"],
        props=[],
        flow=[Beat(action="Elena stands by the railing.")],
    )
    sc_b = Scene(
        sceneId="S02",
        lighting="Rainy night pier",
        characters=["C02"],
        props=[],
        flow=[Beat(action="Marcus rushes out from the warehouse shadow.")],
    )
    seg = Segment(
        index=1,
        scene=sc_a,
        scenes=(sc_a, sc_b),
        cuts=(
            Cut(index=1, beats=(sc_a.flow[0],), seconds=15.0, beat_range=(1, 1), scene_id="S01"),
            Cut(index=2, beats=(sc_b.flow[0],), seconds=15.0, beat_range=(2, 2), scene_id="S02"),
        ),
        seconds=30,
        beat_range=(1, 2),
        incoming_seam="opening",
    )
    design = SegmentDesign(
        id=1,
        references=["C01", "C02", "S01", "S02"],
        sceneLayout="Open wooden pier over dark water.",
        soundscape="无",
        music="none",
        cuts=[
            CutDesign(
                index=1,
                shotSize="全景",
                camera="缓慢推镜",
                shot="Wide shot of 沈砚 at the left railing, shoulders hunched.",
                sfx="",
                framePrompt="Wide shot of railing",
            ),
            CutDesign(
                index=2,
                shotSize="中景",
                camera="固定镜头",
                shot="硬切至殿外雪廊，平视机位，裴无咎快步冲出廊柱阴影。",
                sfx="",
                framePrompt="中景，殿外雪廊",
            ),
        ],
    )
    out = compose_seedance(seg, design, script, assets)
    assert ".。" not in out
    assert "shoulders hunched. 无台词。" in out
    assert "硬切至殿外雪廊（@[图片7]），中景，固定镜头。平视机位，@[图片2]快步冲出廊柱阴影。" in out
    assert "硬切至@[图片7]" not in out
    assert "环境声：<无>" not in out
    assert "背景音乐：(none)" not in out


def test_prop_short_alias_binding_and_collision_safety():
    script, assets = _make_base_script_and_assets(cap=15)
    outline = script.outline.model_copy(
        update={
            "props": [
                PropCard(id="P01", name="透明密封证物袋（内装带划痕的银色U盘）", role="证物"),
                PropCard(id="P02", name="铁皮柜里的原版航行日志铁盒", role="日志"),
            ]
        }
    )
    script = script.model_copy(update={"outline": outline})
    assets = assets.model_copy(
        update={
            "assets": [
                *assets.assets,
                Asset(
                    id="P01",
                    kind="prop",
                    name="透明密封证物袋（内装带划痕的银色U盘）",
                    description="证物袋",
                    prompt="证物袋",
                    episodeNumbers=[1],
                    imageUrl="https://cdn.example.com/p01.png",
                ),
                Asset(
                    id="P02",
                    kind="prop",
                    name="铁皮柜里的原版航行日志铁盒",
                    description="日志铁盒",
                    prompt="日志铁盒",
                    episodeNumbers=[1],
                    imageUrl="https://cdn.example.com/p02.png",
                ),
            ]
        }
    )
    sc = Scene(
        sceneId="S01",
        lighting="冷白顶灯",
        characters=["C01"],
        props=["P01", "P02"],
        flow=[Beat(action="沈砚从铁皮柜拿出铁盒，又把证物袋推过桌面。")],
    )
    seg = Segment(
        index=1,
        scene=sc,
        scenes=(sc,),
        cuts=(Cut(index=1, beats=(sc.flow[0],), seconds=15.0, beat_range=(1, 1), scene_id="S01"),),
        seconds=15,
        beat_range=(1, 1),
        incoming_seam="opening",
    )
    design = SegmentDesign(
        id=1,
        references=["C01", "S01", "P01", "P02"],
        sceneLayout="右侧掉漆铁皮柜，居中金属桌。",
        cuts=[
            CutDesign(
                index=1,
                shotSize="中景",
                camera="固定镜头",
                shot="沈砚打开铁皮柜取出铁盒放在桌上，左手把证物袋往前一推。",
                sfx="",
                framePrompt="中景，取铁盒推证物袋",
            )
        ],
    )
    out = compose_seedance(seg, design, script, assets)
    # 铁皮柜 must stay untouched; 铁盒 -> P02, 证物袋 -> P01
    assert "打开铁皮柜取出@[图片7]放在桌上" in out
    assert "左手把@[图片6]往前一推" in out

    # Collision check: two props ending with 铁盒 must NOT bind bare 铁盒
    outline_dup = script.outline.model_copy(
        update={
            "props": [
                PropCard(id="P01", name="红色漆面铁盒", role="红盒"),
                PropCard(id="P02", name="黑色生锈铁盒", role="黑盒"),
            ]
        }
    )
    script_dup = script.model_copy(update={"outline": outline_dup})
    assets_dup = assets.model_copy(
        update={
            "assets": [
                *[a for a in assets.assets if a.id not in ("P01", "P02")],
                Asset(
                    id="P01",
                    kind="prop",
                    name="红色漆面铁盒",
                    description="红铁盒",
                    prompt="红铁盒",
                    episodeNumbers=[1],
                    imageUrl="https://cdn.example.com/p01.png",
                ),
                Asset(
                    id="P02",
                    kind="prop",
                    name="黑色生锈铁盒",
                    description="黑铁盒",
                    prompt="黑铁盒",
                    episodeNumbers=[1],
                    imageUrl="https://cdn.example.com/p02.png",
                ),
            ]
        }
    )
    design_dup = SegmentDesign(
        id=1,
        references=["C01", "S01", "P01", "P02"],
        sceneLayout="金属桌居中。",
        cuts=[
            CutDesign(
                index=1,
                shotSize="近景",
                camera="固定镜头",
                shot="沈砚伸手去拿桌上的铁盒，旁边放着红色漆面铁盒与黑色生锈铁盒。",
                sfx="",
                framePrompt="近景，双铁盒",
            )
        ],
    )
    out_dup = compose_seedance(seg, design_dup, script_dup, assets_dup)
    assert "桌上的铁盒" in out_dup
    assert "@[图片6]与@[图片7]" in out_dup

    # Three-char prop nouns like 蓝图卷 / 手电筒 must bind whole word, never mid-word 蓝@[图片N]
    outline_3char = script.outline.model_copy(
        update={
            "props": [
                PropCard(id="P01", name="红色金属应急手电筒", role="照明"),
                PropCard(id="P02", name="泛黄建筑结构蓝图卷", role="图纸"),
            ]
        }
    )
    script_3char = script.model_copy(update={"outline": outline_3char})
    assets_3char = assets.model_copy(
        update={
            "assets": [
                *[a for a in assets.assets if a.id not in ("P01", "P02")],
                Asset(
                    id="P01",
                    kind="prop",
                    name="红色金属应急手电筒",
                    description="手电筒",
                    prompt="手电筒",
                    episodeNumbers=[1],
                    imageUrl="https://cdn.example.com/p01.png",
                ),
                Asset(
                    id="P02",
                    kind="prop",
                    name="泛黄建筑结构蓝图卷",
                    description="蓝图卷",
                    prompt="蓝图卷",
                    episodeNumbers=[1],
                    imageUrl="https://cdn.example.com/p02.png",
                ),
            ]
        }
    )
    design_3char = SegmentDesign(
        id=1,
        references=["C01", "S01", "P01", "P02"],
        sceneLayout="轿厢内。",
        cuts=[
            CutDesign(
                index=1,
                shotSize="近景",
                camera="固定镜头",
                shot="沈砚左手抱着蓝图卷，右手握紧手电筒。",
                sfx="",
                framePrompt="近景，蓝图卷与手电筒",
            )
        ],
    )
    out_3char = compose_seedance(seg, design_3char, script_3char, assets_3char)
    assert "蓝@[图片7]" not in out_3char
    assert "手@[图片6]" not in out_3char
    assert "抱着@[图片7]，右手握紧@[图片6]" in out_3char


def test_detect_world_taboos_ignores_positive_clauses_before_negation():
    from app.modules.llm_engine.schema import World
    from app.modules.llm_engine.text_quality import detect_world_taboos

    world = World(
        kind="modern",
        era="当代，老旧商住写字楼八层深夜停电时段",
        baseline="光源只有红色应急灯、安全出口绿牌和手电冷白光，走廊无窗、无自然光；无现代玻璃幕墙、无智能门禁屏。",
    )
    # Positive items in the same sentence before ", 无..." must NEVER become taboos
    assert detect_world_taboos("韩铮按亮手电冷白光扫过安全出口绿牌与红色应急灯。", world) == []
    # Actual forbidden items after negation triggers must STILL be caught
    hits = detect_world_taboos("走廊外是现代玻璃幕墙，墙边装着智能门禁屏，自然光透进来。", world)
    assert "现代玻璃幕墙" in hits
    assert "智能门禁屏" in hits
    assert "自然光" in hits


def test_generic_person_ref_allows_uncast_extras_but_blocks_lazy_cast():
    from app.modules.llm_engine.storyboard_gen import _find_generic_person_ref

    # Lazy reference to named cast member must still be blocked
    assert _find_generic_person_ref("女人站在左侧，男人抬起手。", ["林知夏", "韩铮"]) == "女人"
    # Qualified uncast bystanders / extras must be allowed
    assert (
        _find_generic_person_ref(
            "林知夏回头看去，两名黑衣男子正从走廊尽头走来。", ["林知夏", "韩铮"]
        )
        is None
    )
    assert _find_generic_person_ref("一名陌生男人与韩铮擦肩而过。", ["林知夏", "韩铮"]) is None
    # Uncast extra literally mentioned in the script beat action must be allowed
    assert (
        _find_generic_person_ref(
            "中年男人推门探头看了一眼又迅速退回走廊。",
            ["林知夏", "韩铮"],
            allowed_source_text="一个中年男人推门探头看了一眼。",
        )
        is None
    )


@pytest.mark.asyncio
async def test_write_designs_sliding_window_bounds_multibatch_history_and_reattaches_images():
    from pydantic_ai.messages import ImageUrl

    script, assets = _make_base_script_and_assets(cap=15)
    # Build 10 segments (3 batches: 4 + 4 + 2): Batch 1 uses S01, Batch 2 uses S02, Batch 3 returns to S01
    scenes: list[Scene] = []
    for idx in range(10):
        sid = "S01" if idx < 4 or idx >= 8 else "S02"
        scenes.append(
            Scene(
                sceneId=sid,
                lighting="夜晚冷光",
                characters=["C01", "C02"],
                props=[],
                flow=[
                    Beat(action=f"第{idx + 1}场动作一：沈砚站在左侧注视裴无咎。"),
                    Beat(
                        speaker="C01",
                        delivery="低声",
                        line=f"第{idx + 1}场第一句台词，足够撑满一个独立片段。",
                    ),
                    Beat(action=f"第{idx + 1}场动作二：裴无咎在右侧冷笑抬手回应。"),
                    Beat(
                        speaker="C02",
                        delivery="冷笑",
                        line=f"第{idx + 1}场第二句台词，确保切出十个独立分段。",
                    ),
                ],
            )
        )
    ep = script.episodes[0].model_copy(update={"scenes": scenes})
    segs = split_episode(ep, 15)
    assert len(segs) >= 9, f"Expected >= 9 segments for 3 batches, got {len(segs)}"

    history_lengths: list[int] = []
    batch_payloads: list[dict] = []
    batch_image_urls: list[list[str]] = []

    def responder(messages, _info):
        history_lengths.append(len(messages) - 1)
        last_req = messages[-1]
        user_part = next(p for p in last_req.parts if isinstance(p, UserPromptPart))
        if isinstance(user_part.content, list):
            raw_json = next(x for x in user_part.content if isinstance(x, str))
            imgs = [x.url for x in user_part.content if isinstance(x, ImageUrl)]
        else:
            raw_json = user_part.content
            imgs = []
        data = json.loads(raw_json)
        batch_payloads.append(data)
        batch_image_urls.append(imgs)
        out_segs = []
        for seg_in in data["segments"]:
            sid = seg_in["sceneId"]
            out_segs.append(
                {
                    "id": seg_in["id"],
                    "references": [sid, "C01", "C02"],
                    "sceneLayout": f"{seg_in['scene']}固定锚点：左侧破门，右侧石柱，冷白光斜落",
                    "soundscape": "风声低啸",
                    "music": "",
                    "cuts": [
                        {
                            "index": c["index"],
                            "shotSize": "中景",
                            "camera": "固定镜头",
                            "lens": "50mm 标准",
                            "shot": f"平视机位，沈砚在左侧望向右侧裴无咎（段{seg_in['id']}镜{c['index']}）。",
                            "sfx": "",
                            "framePrompt": "中景，两人对峙",
                        }
                        for c in seg_in["cuts"]
                    ],
                }
            )
        return ModelResponse(parts=[TextPart(content=json.dumps({"segments": out_segs}, ensure_ascii=False))])

    designs = await write_designs(FunctionModel(responder), ep, segs, script, assets=assets)
    assert len(designs) == len(segs)
    assert len(batch_payloads) >= 3
    # History must NEVER exceed 1 previous batch (2 messages: 1 req + 1 resp)
    assert history_lengths[0] == 0
    assert history_lengths[1] == 2
    assert history_lengths[2] == 2
    # Batch 3 must re-include global settings after Batch 1 was evicted, and preserve S01 cached layout
    assert "settings" in batch_payloads[2]
    assert "S01" in batch_payloads[2]["previousSceneLayout"]["sceneLayoutsBySceneId"]
    # Batch 3 returns to S01 after Batch 1 was evicted -> S01 main image must be re-attached cleanly
    assert any("s01_front.png" in url for url in batch_image_urls[2])
