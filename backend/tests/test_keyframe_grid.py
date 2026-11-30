import json
from types import SimpleNamespace

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ImageUrl, ModelResponse, TextPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from app.modules.llm_engine.keyframe_grid_gen import (
    _build_grid_multimodal_input,
    _extract_shot_excerpts_from_prompt,
    allocate_cut_cells,
    plan_keyframe_grid,
    remove_storyboard_grid_prompt,
    upsert_storyboard_grid_prompt,
)
from app.modules.llm_engine.storyboard_gen import _cut_time_ranges
from app.modules.studio.service import collect_clip_grid_image_references


def test_cut_time_ranges_produces_contiguous_integer_intervals():
    ranges = _cut_time_ranges([5.0, 5.0, 5.1, 2.5, 3.6, 2.5, 4.4], total_seconds=28)
    assert len(ranges) == 7
    assert ranges[0][0] == 0
    assert ranges[-1][1] == 28
    for idx in range(len(ranges)):
        start, end = ranges[idx]
        assert end > start
        if idx > 0:
            assert start == ranges[idx - 1][1]
    assert ranges[4] == (18, 21)


def test_allocate_cut_cells_fills_grid_with_zero_black_cells():
    # 2 cuts -> 2x2 (4 cells)
    (r2, c2, l2), plan2, map2 = allocate_cut_cells(
        [{"index": 1, "seconds": 5.0}, {"index": 2, "seconds": 3.0}]
    )
    assert (r2, c2, l2) == (2, 2, "2x2")
    assert len(plan2) == 4
    assert sum(len(m["cells"]) for m in map2) == 4

    # 5 cuts -> 2x3 (6 cells)
    (r5, c5, l5), plan5, map5 = allocate_cut_cells(
        [{"index": i, "seconds": 5.0 if i == 2 else 3.0} for i in range(1, 6)]
    )
    assert (r5, c5, l5) == (2, 3, "2x3")
    assert len(plan5) == 6
    assert map5[1]["cells"] == [2, 3]

    # 7 cuts -> 3x3 (9 cells, zero black cells)
    (r7, c7, l7), plan7, map7 = allocate_cut_cells(
        [
            {"index": 1, "seconds": 5.0},
            {"index": 2, "seconds": 5.0},
            {"index": 3, "seconds": 5.1},
            {"index": 4, "seconds": 2.5},
            {"index": 5, "seconds": 3.6},
            {"index": 6, "seconds": 2.5},
            {"index": 7, "seconds": 4.4},
        ]
    )
    assert (r7, c7, l7) == (3, 3, "3x3")
    assert len(plan7) == 9
    assert [c["cellIndex"] for c in plan7] == list(range(1, 10))
    assert sum(len(m["cells"]) for m in map7) == 9

    # 11 cuts -> 3x3 (9 representative cells including first & last)
    (r11, c11, l11), plan11, map11 = allocate_cut_cells(
        [{"index": i, "seconds": 2.5} for i in range(1, 12)]
    )
    assert (r11, c11, l11) == (3, 3, "3x3")
    assert len(plan11) == 9
    assert map11[0]["cutIndex"] == 1
    assert map11[-1]["cutIndex"] == 11


def test_upsert_and_remove_storyboard_grid_prompt_preserves_cuts_cleanly():
    original = (
        "角色外观参考：@[图片1]\n"
        "场景环境参考：@[图片2]\n\n"
        "视觉风格与场景基调：电影写实。@[图片2]大窗在左侧晨光斜入。\n\n"
        "分镜时间轴：\n"
        "[0-5s] 中景，35mm，缓慢推镜。@[图片1]翻动教案。无台词。\n"
        "[5-10s] 全景，35mm，固定镜头。教室坐满学生。无台词。"
    )
    mapping = [{"cutIndex": 1, "cells": [1, 2]}, {"cutIndex": 2, "cells": [3, 4]}]

    with_grid = upsert_storyboard_grid_prompt(
        original,
        slot_index=3,
        grid_layout="2x2",
        cell_mapping=mapping,
    )
    assert (
        "分镜构图参考：@[图片3]（2×2 无字分镜宫格，严格按从左到右、从上到下依次为第1格至第4格，"
        "严禁跳格或颠倒顺序；仅输出单画幅全屏连续画面，严禁分屏、黑边或画中画）"
    ) in with_grid
    assert "[0-5s] 对应宫格第1–2格，中景，35mm，缓慢推镜。@[图片1]翻动教案。无台词。" in with_grid
    assert "[5-10s] 对应宫格第3–4格，全景，35mm，固定镜头。教室坐满学生。无台词。" in with_grid
    assert "【" not in with_grid and "=" not in with_grid
    assert with_grid.index("分镜构图参考：@[图片3]") < with_grid.index("视觉风格与场景基调：")

    # Re-upserting (e.g. redraw) replaces cleanly without duplicating inline badges
    redrawn = upsert_storyboard_grid_prompt(
        with_grid,
        slot_index=3,
        grid_layout="2x2",
        cell_mapping=mapping,
    )
    assert redrawn.count("分镜构图参考：@[图片3]") == 1
    assert redrawn.count("对应宫格第1–2格，") == 1

    # Excerpt extraction strips inline timeline badges cleanly for LLM redraw
    assert _extract_shot_excerpts_from_prompt(redrawn) == {
        1: "中景，35mm，缓慢推镜。@[图片1]翻动教案。",
        2: "全景，35mm，固定镜头。教室坐满学生。",
    }

    # Removing restores original cleanly (both unbracketed & legacy bracketed inline forms)
    assert remove_storyboard_grid_prompt(redrawn) == original
    assert remove_storyboard_grid_prompt(
        redrawn.replace("[0-5s] 对应宫格第1–2格，", "[0-5s]（对应宫格第1–2格）")
    ) == original

    # Fallback: when timeline lines don't match cell_mapping, fall back cleanly to header mapping without =
    legacy_timeline = (
        "角色外观参考：@[图片1]\n\n"
        "【镜头1｜0-5s】\n"
        "画面：穿针织开衫的女教师翻动教案。"
    )
    fallback_with_grid = upsert_storyboard_grid_prompt(
        legacy_timeline,
        slot_index=3,
        grid_layout="2x2",
        cell_mapping=mapping,
    )
    assert "第1镜对应第1–2格，第2镜对应第3–4格" in fallback_with_grid
    assert "=" not in fallback_with_grid
    assert "对应宫格" not in fallback_with_grid

    # Backwards compatibility: strips legacy 【分镜宫格驱动】 + @[图片3] = 分镜宫格 cleanly
    legacy_with_grid = (
        "@[图片1] = 林晚\n"
        "@[图片2] = 美术教室\n"
        "@[图片3] = 分镜宫格（2×2）\n\n"
        "【分镜宫格驱动】\n"
        "@[图片3] 为 2×2 无字分镜宫格图，按从左到右、从上到下（格1→格4）依次对应本段各镜头构图：\n"
        "镜头1=格1–格2；镜头2=格3–格4。\n"
        "全程仅输出单画幅全屏连续镜头，严禁出现宫格分屏、黑边或画中画。\n\n"
        "【场景空间与光影锚点】\n"
        "美术教室，大窗在左侧晨光斜入。\n\n"
        "【镜头1｜0-5s】\n"
        "画面：穿针织开衫的女教师翻动教案。"
    )
    stripped_legacy = remove_storyboard_grid_prompt(legacy_with_grid)
    assert "分镜宫格" not in stripped_legacy
    assert "【分镜宫格驱动】" not in stripped_legacy
    assert "【镜头1｜0-5s】" in stripped_legacy


def test_extract_shot_excerpts_supports_new_and_legacy_formats():
    new_prompt = (
        "分镜时间轴：\n"
        "[0-4s] 中景，35mm，缓慢推镜。@[图片1]推门走入@[图片2]。无台词。<木门轻响>\n"
        "[4-9s] 近景，50mm，固定镜头。@[图片1]抬头看他。@[图片1] 轻笑：{好久不见。}<雨声>"
    )
    assert _extract_shot_excerpts_from_prompt(new_prompt) == {
        1: "中景，35mm，缓慢推镜。@[图片1]推门走入@[图片2]。",
        2: "近景，50mm，固定镜头。@[图片1]抬头看他。",
    }

    legacy_prompt = (
        "【镜头1｜0-5s】\n画面：穿针织开衫的女教师翻动教案。\n\n"
        "【镜头2｜5-10s】\n画面：教室坐满学生。"
    )
    assert _extract_shot_excerpts_from_prompt(legacy_prompt) == {
        1: "穿针织开衫的女教师翻动教案。",
        2: "教室坐满学生。",
    }


@pytest.mark.asyncio
async def test_plan_keyframe_grid_validates_pollution_and_builds_borderless_prompt():
    attempts = 0

    def respond(messages, _info):
        nonlocal attempts
        attempts += 1
        user = next(p for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        data = json.loads(user.content)
        cells = []
        for item in data["cellPlan"]:
            idx = item["cellIndex"]
            if attempts == 1 and idx == 1:
                text = "【镜头1】林晚站在教室讲台前翻开教案"
            elif attempts == 2 and idx == 1:
                text = "中景，@[图片9]站在教室讲台前翻开教案"
            else:
                text = f"中景，小学美术教室讲台前，@[图片1]神情温和自然展开第{idx}格动作"
            cells.append({"cellIndex": idx, "visualPrompt": text})
        return ModelResponse(parts=[TextPart(json.dumps({"cells": cells}, ensure_ascii=False))])

    planned = await plan_keyframe_grid(
        FunctionModel(respond),
        cuts=[
            {"index": 1, "seconds": 5.0, "shotSize": "中景", "camera": "缓慢推镜", "framePrompt": "讲台前"},
            {"index": 2, "seconds": 5.0, "shotSize": "全景", "camera": "固定镜头", "framePrompt": "教室全景"},
        ],
        blocking="美术教室，大窗在左侧晨光斜入。",
        clip_prompt="【镜头1｜0-5s】\n画面：女教师站在讲台前翻开教案。",
        ratio="16:9",
        visual_style="电影写实",
        world_summary="现代中国校园；自然日光",
        reference_assets=[
            {
                "slot": 1,
                "token": "@[图片1]",
                "kind": "character",
                "name": "林晚",
                "appearance": "米白针织开衫",
            }
        ],
        forbidden_names=("林晚",),
    )
    assert attempts == 3
    assert planned.grid_layout == "2x2"
    assert len(planned.cell_mapping) == 2
    assert planned.image_prompt.startswith("参考图：@[图片1]（角色）。")
    assert "@[图片1]" in planned.image_prompt
    assert "无边框、无留白、无黑块" in planned.image_prompt
    assert "16:9" not in planned.image_prompt
    assert "9:16" not in planned.image_prompt
    assert "世界观基准" not in planned.image_prompt
    assert "林晚" not in planned.image_prompt


def test_collect_clip_grid_image_references_skips_unimaged_and_dedups():
    assets = [
        SimpleNamespace(
            id="a-hero",
            asset_code="C01",
            kind="character",
            name="李云龙",
            variant_label="",
            description="灰蓝粗布军装",
            prompt="",
            image_url="https://oss.example/li.png",
        ),
        SimpleNamespace(
            id="a-scene-empty",
            asset_code="S01",
            kind="scene",
            name="未出图山坡",
            variant_label="",
            description="荒坡",
            prompt="",
            image_url="",
        ),
        SimpleNamespace(
            id="a-prop",
            asset_code="P01",
            kind="prop",
            name="望远镜",
            variant_label="",
            description="军用双筒望远镜",
            prompt="",
            image_url="https://oss.example/binoc.png",
        ),
    ]
    clip = SimpleNamespace(
        references=[
            {"index": 1, "assetId": "a-hero", "kind": "character", "name": "李云龙"},
            {"index": 2, "assetId": "a-scene-empty", "kind": "scene", "name": "未出图山坡"},
            {"index": 3, "assetId": "a-prop", "kind": "prop", "name": "望远镜"},
            {
                "index": 4,
                "assetId": "custom-dup",
                "kind": "image",
                "mediaKind": "image",
                "name": "重复图",
                "mediaUrl": "https://oss.example/binoc.png",
            },
            {
                "index": 5,
                "assetId": "grid:clip-1",
                "kind": "storyboard_grid",
                "name": "宫格",
                "mediaUrl": "https://oss.example/grid.png",
            },
            {
                "index": 6,
                "assetId": "aud-1",
                "kind": "audio",
                "mediaKind": "audio",
                "name": "枪声",
                "mediaUrl": "https://oss.example/sfx.mp3",
            },
        ]
    )

    items = collect_clip_grid_image_references(clip, assets)  # type: ignore[arg-type]
    assert [i["slot"] for i in items] == [1, 2]
    assert [i["assetId"] for i in items] == ["a-hero", "a-prop"]


@pytest.mark.asyncio
async def test_plan_keyframe_grid_attaches_oss_resized_visuals_and_falls_back_on_vision_reject():
    built = _build_grid_multimodal_input(
        "{}",
        [
            ("林晚", "https://image.nodepass.net/framedrama/1/hero.png"),
            ("美术教室", "https://image.nodepass.net/framedrama/1/scene.png?x-oss-process=existing"),
        ],
    )
    assert isinstance(built, list)
    urls = [part.url for part in built if isinstance(part, ImageUrl)]
    assert urls == [
        "https://image.nodepass.net/framedrama/1/hero.png?x-oss-process=image/resize,w_640,m_lfit/format,jpg/quality,q_80",
        "https://image.nodepass.net/framedrama/1/scene.png?x-oss-process=existing",
    ]

    saw_multimodal = False

    def respond_with_vision_reject(messages, _info):
        nonlocal saw_multimodal
        user = next(p for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        if isinstance(user.content, list) and any(isinstance(item, ImageUrl) for item in user.content):
            saw_multimodal = True
            raise ModelHTTPError(
                status_code=400,
                model_name="text-only",
                body={"error": "This model does not support image input"},
            )
        data = json.loads(user.content)
        cells = [
            {
                "cellIndex": item["cellIndex"],
                "visualPrompt": (
                    f"中景，美术教室讲台前，穿米白针织开衫的女教师自然站立，第{item['cellIndex']}格画面清晰"
                ),
            }
            for item in data["cellPlan"]
        ]
        return ModelResponse(parts=[TextPart(json.dumps({"cells": cells}, ensure_ascii=False))])

    planned = await plan_keyframe_grid(
        FunctionModel(respond_with_vision_reject),
        cuts=[
            {"index": 1, "seconds": 5.0, "shotSize": "中景", "camera": "缓慢推镜", "framePrompt": "讲台"},
            {"index": 2, "seconds": 5.0, "shotSize": "全景", "camera": "固定镜头", "framePrompt": "教室"},
        ],
        blocking="美术教室，大窗在左侧。",
        clip_prompt="[0-5s] 讲台。",
        ratio="16:9",
        visual_style="电影写实",
        world_summary="现代校园",
        reference_assets=[{"slot": 1, "kind": "character", "name": "林晚", "appearance": "米白针织开衫"}],
        forbidden_names=("林晚",),
        reference_visuals=[("林晚", "https://image.nodepass.net/framedrama/1/hero.png")],
    )
    assert saw_multimodal is True
    assert planned.grid_layout == "2x2"
    assert len(planned.cell_mapping) == 2
