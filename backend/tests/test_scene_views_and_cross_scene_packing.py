"""Unit tests for scene multi-views cropping, cross-scene full-duration packing, and 4-end alignment."""

from __future__ import annotations

import io
from uuid import uuid4

from PIL import Image, ImageDraw

from app.api.v1.projects.common import _resolve_clip_references
from app.modules.canvas.studio_import import (
    ImportAssetSpec,
    ImportClipSpec,
    StudioImportSourceData,
    build_or_merge_studio_import_graph,
)
from app.modules.llm_engine.scene_views_gen import (
    DEFAULT_SCENE_VIEWS_MODEL_ID,
    DEFAULT_SCENE_VIEWS_TIER,
    build_scene_views_2x2_prompt,
)
from app.modules.llm_engine.schema import (
    Asset,
    AssetResult,
    Character,
    Episode,
    EpisodePlan,
    Outline,
    ProjectSettings,
    PropCard,
    SceneCard,
    ScriptResult,
)
from app.modules.llm_engine.storyboard_gen import (
    CutDesign,
    SegmentDesign,
    _expand_and_cap_references,
    compose_seedance,
    split_episode,
)
from app.modules.media.scene_view_cropper import (
    crop_2x2_scene_views,
    detect_image_aspect_ratio,
)
from app.modules.studio.models import Episode as DbEpisode
from app.modules.studio.models import ProjectAsset, StoryboardClip
from app.modules.studio.schemas import GenerateSceneViewsRequest
from app.modules.studio.service import (
    collect_clip_grid_image_references,
    compute_recommended_scene_codes,
    is_scene_views_stale,
)


def _make_png_bytes(width: int, height: int, *, draw_2x2: bool = False) -> bytes:
    im = Image.new("RGB", (width, height), (60, 70, 80))
    draw = ImageDraw.Draw(im)
    if draw_2x2:
        mx, my = width // 2, height // 2
        draw.rectangle((0, 0, mx - 2, my - 2), fill=(180, 120, 80))
        draw.rectangle((mx + 2, 0, width, my - 2), fill=(40, 140, 190))
        draw.rectangle((0, my + 2, mx - 2, height), fill=(90, 160, 70))
        draw.rectangle((mx + 2, my + 2, width, height), fill=(170, 60, 140))
        # Thin black cross divider
        draw.rectangle((mx - 1, 0, mx + 1, height), fill=(5, 5, 5))
        draw.rectangle((0, my - 1, width, my + 1), fill=(5, 5, 5))
    else:
        # Smooth single panorama without a 2x2 split
        for y in range(height):
            c = int(40 + 80 * (y / max(1, height)))
            draw.line((0, y, width, y), fill=(c, c + 10, c + 20))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def test_scene_view_cropper_detects_2x2_and_rejects_single_frame():
    grid_bytes = _make_png_bytes(1024, 576, draw_2x2=True)
    res = crop_2x2_scene_views(grid_bytes)
    assert res.detected is True
    assert set(res.tiles.keys()) == {"reverse", "left", "high"}
    for tile in res.tiles.values():
        assert tile.width >= 480 and tile.height >= 260

    single_bytes = _make_png_bytes(1024, 576, draw_2x2=False)
    res_single = crop_2x2_scene_views(single_bytes)
    assert res_single.detected is False
    assert res_single.tiles == {}


def test_detect_image_aspect_ratio_follows_main_image():
    land_ratio, w1, h1 = detect_image_aspect_ratio(
        _make_png_bytes(1672, 941), ["16:9", "9:16", "1:1"]
    )
    assert land_ratio == "16:9" and (w1, h1) == (1672, 941)

    port_ratio, w2, h2 = detect_image_aspect_ratio(
        _make_png_bytes(941, 1672), ["16:9", "9:16", "1:1"]
    )
    assert port_ratio == "9:16" and (w2, h2) == (941, 1672)


def test_recommend_scene_codes_and_stale_detection():
    ep = DbEpisode(
        id=uuid4(),
        project_id=uuid4(),
        number=1,
        title="第一集",
        scenes=[
            {
                "sceneId": "S01",
                "flow": [
                    {"speaker": "C01", "line": "老李，鬼子快摸上来了。"},
                    {"speaker": "C02", "line": "沉住气，等他们进伏击圈再打。"},
                    {"speaker": "C01", "line": "团部电台刚收到师部急电。"},
                ],
            },
            {
                "sceneId": "S02",
                "flow": [{"action": "夜风吹过寂静的荒坡。"}],
            },
        ],
    )
    rec = compute_recommended_scene_codes([ep])
    assert "S01" in rec
    assert "S02" not in rec

    asset = ProjectAsset(
        id=uuid4(),
        project_id=uuid4(),
        asset_code="S01",
        kind="scene",
        name="独立团团部",
        image_url="https://cdn.example.com/new_main.png",
        scene_views={"sourceImageUrl": "https://cdn.example.com/old_main.png", "views": {}},
    )
    assert is_scene_views_stale(asset) is True


def _sample_script_and_assets(max_dur: int = 30) -> tuple[ScriptResult, AssetResult]:
    settings = ProjectSettings(
        name="亮剑测试",
        ratio="16:9",
        visualStyle="live-action",
        episodeCount=1,
        secondsPerEpisode=60,
        maxSegmentDuration=max_dur,
    )
    outline = Outline(
        continuity="保持民国晋西北风格。",
        characters=[
            Character(id="C01", name="李云龙", role="团长", voice="四十岁男性，嗓门粗犷"),
            Character(id="C02", name="赵刚", role="政委", voice="三十岁男性，温和坚定"),
            Character(id="C03", name="坂田", role="联队长", voice="五十岁男性，低沉冷酷"),
        ],
        scenes=[
            SceneCard(id="S01", name="独立团团部", kind="内景", time="黄昏"),
            SceneCard(id="S02", name="敌军指挥所", kind="内景", time="黄昏"),
            SceneCard(id="S03", name="山梁阵地", kind="外景", time="黄昏"),
        ],
        props=[
            PropCard(id="P01", name="作战地图", role="桌案地图"),
            PropCard(id="P02", name="望远镜", role="观察敌情"),
        ],
        episodes=[
            EpisodePlan(
                number=1,
                title="双线对峙",
                summary="团部与敌军指挥所平行对切。",
                hook="炮声骤响。",
                suspense="敌我炮火对峙。",
                ending="正面迎击。",
                characterIds=["C01", "C02", "C03"],
                sceneIds=["S01", "S02", "S03"],
                propIds=["P01", "P02"],
            )
        ],
    )
    ep = Episode.model_validate(
        {
            "number": 1,
            "title": "双线对峙",
            "summary": "平行对切。",
            "hook": "炮声骤响。",
            "cliff": "正面迎击。",
            "hookBeat": [1, 1],
            "scenes": [
                {
                    "sceneId": "S01",
                    "lighting": "煤油灯暖光",
                    "characters": ["C01", "C02"],
                    "props": ["P01"],
                    "flow": [
                        {"action": "李云龙俯身在作战地图上画下红圈。"},
                        {"speaker": "C01", "delivery": "果断", "line": "今晚必须从正面撕开坂田联队的口子。"},
                        {
                            "speaker": "C02",
                            "delivery": "冷静",
                            "line": "兵力悬殊，先确认炮兵阵地位置再动手。",
                        },
                    ],
                },
                {
                    "sceneId": "S02",
                    "lighting": "冷色手电",
                    "characters": ["C03"],
                    "props": ["P02"],
                    "flow": [
                        {"action": "坂田举起望远镜扫视远方山梁。"},
                        {"speaker": "C03", "delivery": "傲慢", "line": "命令炮兵立刻覆盖八路军前沿阵地。"},
                    ],
                },
                {
                    "sceneId": "S01",
                    "lighting": "煤油灯暖光",
                    "characters": ["C01", "C02"],
                    "props": ["P01"],
                    "flow": [
                        {"action": "窗外轰鸣震落屋梁灰尘。"},
                        {"speaker": "C01", "delivery": "咬牙", "line": "全团上刺刀，老子要打掉他的指挥部。"},
                    ],
                },
            ],
            "targetSeconds": 30,
            "seconds": 28.0,
            "script": "测试正文",
        }
    )
    assets = AssetResult(
        settings=settings,
        assets=[
            Asset(
                id="C01",
                kind="character",
                name="李云龙",
                description="团长",
                prompt="李云龙",
                episodeNumbers=[1],
                voice="四十岁男性，嗓门粗犷",
                imageUrl="https://cdn.example.com/c01.png",
            ),
            Asset(
                id="C02",
                kind="character",
                name="赵刚",
                description="政委",
                prompt="赵刚",
                episodeNumbers=[1],
                voice="三十岁男性，温和坚定",
                imageUrl="https://cdn.example.com/c02.png",
            ),
            Asset(
                id="C03",
                kind="character",
                name="坂田",
                description="敌军官",
                prompt="坂田",
                episodeNumbers=[1],
                voice="五十岁男性，低沉冷酷",
                imageUrl="https://cdn.example.com/c03.png",
            ),
            Asset(
                id="S01",
                kind="scene",
                name="独立团团部",
                description="土坯房团部",
                prompt="独立团团部",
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
                name="敌军指挥所",
                description="帐篷指挥所",
                prompt="敌军指挥所",
                episodeNumbers=[1],
                imageUrl="https://cdn.example.com/s02_front.png",
                sceneViews={},
            ),
            Asset(
                id="P01",
                kind="prop",
                name="作战地图",
                description="旧地图",
                prompt="作战地图",
                episodeNumbers=[1],
                imageUrl="https://cdn.example.com/p01.png",
            ),
            Asset(
                id="P02",
                kind="prop",
                name="望远镜",
                description="军用望远镜",
                prompt="望远镜",
                episodeNumbers=[1],
                imageUrl="https://cdn.example.com/p02.png",
            ),
        ],
    )
    return ScriptResult(settings=settings, outline=outline, episodes=[ep]), assets


def test_cross_scene_packing_a_b_a_and_prompt_rules():
    script, assets = _sample_script_and_assets(max_dur=30)
    segs = split_episode(script.episodes[0], 30)
    assert len(segs) == 1
    seg = segs[0]
    assert seg.seconds == 30
    assert seg.distinct_scene_ids == ("S01", "S02")

    catalog = {a.id: a for a in assets.assets}
    # 30s mode expands all scene views cleanly within 20 cap
    slots_30 = _expand_and_cap_references(
        ["C01", "C02", "C03", "S01", "S02", "P01", "P02"], seg, catalog, cap=30
    )
    assert len(slots_30) == 10  # 3 chars + 4 views of S01 + 1 front of S02 + 2 props
    assert len(slots_30) <= 20

    # 15s mode enforces <= 8 images by priority (chars -> scene fronts -> primary reverse -> props)
    slots_15 = _expand_and_cap_references(
        ["C01", "C02", "C03", "S01", "S02", "P01", "P02"], seg, catalog, cap=15
    )
    assert len(slots_15) == 8
    assert {s.asset_id for s in slots_15 if s.kind == "character"} == {"C01", "C02", "C03"}
    assert any(s.asset_id == "S01" and s.view_key == "reverse" for s in slots_15)

    # Compose prompt checks same-space multi-view declaration, cross-scene isolation, and hard cut
    design = SegmentDesign(
        id=1,
        references=["C01", "C02", "C03", "S01", "S02", "P01", "P02"],
        sceneLayout="独立团团部木桌居中，左侧纸窗暮色斜照；敌军指挥所帐篷低矮阴冷",
        soundscape="前半段团部内煤油灯微弱滋滋声；切至指挥所后环境声同步切为寒风呼啸",
        cuts=[
            CutDesign(
                index=c.index,
                shotSize="中景",
                camera="固定镜头",
                lens="50mm 标准",
                shot=(
                    "坂田在敌军指挥所内举起望远镜。"
                    if c.scene_id == "S02"
                    else "李云龙在独立团团部桌案前指向作战地图。"
                ),
                framePrompt="电影写实中景画面",
                sceneViewKey="reverse" if (c.scene_id == "S01" and c.index > 1) else "front",
            )
            for c in seg.cuts
        ],
    )
    prompt_text = compose_seedance(seg, design, script, assets)
    assert "共同定义「独立团团部」同一空间的不同机位，绝非不同房间" in prompt_text
    assert "场景与人物归属隔离：" in prompt_text
    assert "硬切至敌军指挥所（@" in prompt_text


def test_four_end_alignment_video_grid_and_canvas():
    s01_id = uuid4()
    c01_id = uuid4()
    s01 = ProjectAsset(
        id=s01_id,
        project_id=uuid4(),
        asset_code="S01",
        kind="scene",
        name="独立团团部",
        image_url="https://cdn.example.com/s01_front.png",
        scene_views={
            "sourceImageUrl": "https://cdn.example.com/s01_front.png",
            "views": {
                "reverse": {"url": "https://cdn.example.com/s01_reverse.png", "key": "k/rev.png"},
                "left": {"url": "https://cdn.example.com/s01_left.png", "key": "k/left.png"},
                "high": {"url": "https://cdn.example.com/s01_high.png", "key": "k/high.png"},
            },
        },
    )
    c01 = ProjectAsset(
        id=c01_id,
        project_id=s01.project_id,
        asset_code="C01",
        kind="character",
        name="李云龙",
        image_url="https://cdn.example.com/c01.png",
    )
    clip = StoryboardClip(
        id=uuid4(),
        project_id=s01.project_id,
        episode_id=uuid4(),
        clip_index=1,
        duration_seconds=30,
        prompt="测试提示词",
        references=[
            {"index": 1, "assetId": str(c01_id), "assetCode": "C01", "name": "李云龙", "kind": "character"},
            {"index": 2, "assetId": str(s01_id), "assetCode": "S01", "name": "独立团团部", "kind": "scene"},
            {
                "index": 3,
                "assetId": str(s01_id),
                "assetCode": "S01",
                "viewKey": "reverse",
                "viewLabel": "反打视角",
                "name": "独立团团部 · 反打视角",
                "kind": "scene",
                "mediaKind": "image",
                "mediaUrl": "https://cdn.example.com/s01_reverse.png",
            },
            {
                "index": 4,
                "assetId": str(s01_id),
                "assetCode": "S01",
                "viewKey": "high",
                "viewLabel": "俯拍全景",
                "name": "独立团团部 · 俯拍全景",
                "kind": "scene",
                "mediaKind": "image",
                "mediaUrl": "https://cdn.example.com/s01_high.png",
            },
        ],
    )

    # 1) Video submission resolves distinct view URLs
    imgs, _, _, missing = _resolve_clip_references(
        clip,
        by_uuid={str(s01_id): s01, str(c01_id): c01},
        by_code={"S01": s01, "C01": c01},
    )
    assert missing is None
    assert imgs == [
        "https://cdn.example.com/c01.png",
        "https://cdn.example.com/s01_front.png",
        "https://cdn.example.com/s01_reverse.png",
        "https://cdn.example.com/s01_high.png",
    ]

    # 2) Nine-grid priority cap keeps character + scene front + primary reverse when capped at 3
    grid_refs = collect_clip_grid_image_references(clip, [c01, s01], max_count=3)
    assert [r["url"] for r in grid_refs] == [
        "https://cdn.example.com/c01.png",
        "https://cdn.example.com/s01_front.png",
        "https://cdn.example.com/s01_reverse.png",
    ]
    assert [r["slot"] for r in grid_refs] == [1, 2, 3]

    # 3) Canvas import spawns distinct nodes by (assetId, viewKey) and connects all 4 to video node
    source = StudioImportSourceData(
        project_id=str(s01.project_id),
        project_name="测试项目",
        project_ratio="16:9",
        default_image_model_id="gpt-image-2",
        default_image_tier="2k",
        default_video_model_id="cc-sd2.5-t2-720",
        episode_number=1,
        assets_by_id={
            str(c01_id): ImportAssetSpec(
                id=str(c01_id), kind="character", name="李云龙", prompt="李云龙", image_url=c01.image_url
            ),
            str(s01_id): ImportAssetSpec(
                id=str(s01_id),
                kind="scene",
                name="独立团团部",
                prompt="独立团团部",
                image_url=s01.image_url,
                scene_views=s01.scene_views,
            ),
        },
        clips=[
            ImportClipSpec(
                id=str(clip.id),
                clip_index=1,
                duration_seconds=30,
                prompt="测试提示词",
                references=list(clip.references),
            )
        ],
    )
    plan = build_or_merge_studio_import_graph(existing_graph=None, source=source)
    nodes = plan.graph_data["nodes"]
    video_node = next(n for n in nodes if n["type"] == "video-generation")
    ref_order = video_node["data"]["referenceOrder"]
    assert len(ref_order) == 4
    assert len(set(ref_order)) == 4
    nodes_by_id = {n["id"]: n for n in nodes}
    linked_urls = [nodes_by_id[nid]["data"]["media"]["url"] for nid in ref_order]
    assert linked_urls == imgs


def test_universal_scene_views_prompt_and_defaults():
    prompt_text = build_scene_views_2x2_prompt()
    lower = prompt_text.lower()
    assert "2x2 grid" in lower
    assert "top-left panel" in lower
    assert "top-right panel" in lower
    assert "bottom-left panel" in lower
    assert "bottom-right panel" in lower
    assert "no people" in lower
    # Must stay scene-agnostic (no indoor-only assumptions, no mirror/flip triggers)
    for forbidden in ("mirror", "flip", "wall", "ceiling", "door", "room"):
        assert forbidden not in lower

    req = GenerateSceneViewsRequest()
    assert DEFAULT_SCENE_VIEWS_MODEL_ID == "gpt-image-2.6-sunburst"
    assert DEFAULT_SCENE_VIEWS_TIER == "2k"
    assert req.model_id == "gpt-image-2.6-sunburst"
    assert req.tier == "2k"

