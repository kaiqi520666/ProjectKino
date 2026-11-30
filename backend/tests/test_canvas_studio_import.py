import pytest

from app.core.errors import AppError
from app.modules.canvas.generation import resolve_canvas_generation_inputs
from app.modules.canvas.schemas import CanvasGenerateRequest, CanvasGraphPayload
from app.modules.canvas.studio_import import (
    ImportAssetSpec,
    ImportClipSpec,
    StudioImportSourceData,
    build_or_merge_studio_import_graph,
    extract_imported_clip_ids,
)


def _sample_source(
    *,
    clips: list[ImportClipSpec],
    assets: dict[str, ImportAssetSpec],
) -> StudioImportSourceData:
    return StudioImportSourceData(
        project_id="proj-1",
        project_name="雨夜档案",
        project_ratio="9:16",
        default_image_model_id="gpt-image-2",
        default_image_tier="1k",
        default_video_model_id="cc-sd2-fast-720",
        episode_number=1,
        assets_by_id=assets,
        clips=clips,
    )


def _base_assets() -> dict[str, ImportAssetSpec]:
    return {
        "a-hero": ImportAssetSpec(
            id="a-hero",
            kind="character",
            name="林默",
            prompt="青年男侦探，冷峻短发",
            image_url="https://oss.example/hero-v2.png",
            image_key="hero-v2.png",
            image_model_id="gpt-image-2",
            image_tier="1k",
            image_history=[
                {"url": "https://oss.example/hero-v1.png", "key": "hero-v1.png"},
                {"url": "https://oss.example/hero-v2.png", "key": "hero-v2.png"},
            ],
        ),
        "a-hero-rain": ImportAssetSpec(
            id="a-hero-rain",
            kind="character",
            name="林默",
            variant_label="雨衣战损",
            parent_asset_id="a-hero",
            prompt="穿着湿透黑色雨衣的林默",
            image_url="https://oss.example/hero-rain.png",
            image_key="hero-rain.png",
            image_model_id="gpt-image-2.5-sunburst",
            image_tier="2k",
        ),
        "a-scene-unready": ImportAssetSpec(
            id="a-scene-unready",
            kind="scene",
            name="档案室",
            prompt="凌晨积灰的老旧档案室",
            image_url=None,
        ),
        "a-unused": ImportAssetSpec(
            id="a-unused",
            kind="prop",
            name="未引用道具",
            prompt="不应被导入",
            image_url="https://oss.example/unused.png",
        ),
    }


def test_single_clip_import_builds_two_column_graph_with_variant_parent_and_histories():
    assets = _base_assets()
    clip1 = ImportClipSpec(
        id="clip-1",
        clip_index=1,
        duration_seconds=12,
        prompt="@[图片1] 走进 @[图片2]，手持 @[图片3] 观察四周，配合 @[音频1] 脚步声",
        references=[
            {"index": 1, "assetId": "a-hero-rain", "kind": "character", "name": "林默"},
            {"index": 2, "assetId": "a-scene-unready", "kind": "scene", "name": "档案室"},
            {
                "index": 3,
                "assetId": "grid:clip-1",
                "kind": "storyboard_grid",
                "name": "分镜宫格（3×3）",
                "mediaUrl": "https://oss.example/grid-1.png",
                "prompt": "一张完整的 9:16 电影分镜联系表",
                "modelId": "gemini-nano-banana-2.1",
                "tier": "2k",
                "ratio": "9:16",
                "imageHistory": [
                    {"url": "https://oss.example/grid-0.png", "modelId": "gemini-nano-banana-2.1"},
                    {"url": "https://oss.example/grid-1.png", "modelId": "gemini-nano-banana-2.1"},
                ],
            },
            {
                "index": 4,
                "assetId": "aud-1",
                "kind": "audio",
                "mediaKind": "audio",
                "name": "雨夜脚步声",
                "mediaUrl": "https://oss.example/rain.mp3",
            },
        ],
        video_url="https://oss.example/clip1-v2.mp4",
        video_key="clip1-v2.mp4",
        video_model_id="cc-sd2.5-720",
        video_history=[
            {"url": "https://oss.example/clip1-v1.mp4", "resolution": "720p"},
            {"url": "https://oss.example/clip1-v2.mp4", "resolution": "1080p"},
        ],
    )

    plan = build_or_merge_studio_import_graph(
        existing_graph=None,
        source=_sample_source(clips=[clip1], assets=assets),
    )
    CanvasGraphPayload.model_validate(plan.graph_data)

    nodes = plan.graph_data["nodes"]
    edges = plan.graph_data["edges"]
    # 拓扑序：group 节点必须在最前面
    first_non_group = next(i for i, n in enumerate(nodes) if n["type"] != "group")
    assert all(n["type"] == "group" for n in nodes[:first_non_group])
    assert all(n["type"] != "group" for n in nodes[first_non_group:])

    # 只导入引用到的资产（含变体自动拉入主形象），未引用资产 a-unused 不应出现
    asset_nodes = [
        n
        for n in nodes
        if (n["data"].get("sourceMeta") or {}).get("kind") == "asset" and n["type"] != "group"
    ]
    asset_ids = {n["data"]["sourceMeta"]["assetId"]: n for n in asset_nodes}
    assert set(asset_ids.keys()) == {"a-hero", "a-hero-rain", "a-scene-unready"}

    # 方案 A：不引入多余的画风文本节点，两列清爽排版且资产提示词自包含
    assert not any(n["type"] == "text" for n in nodes)
    assets_group = next(
        n for n in nodes if n["type"] == "group" and n["data"]["title"] == "本集资产"
    )
    assert assets_group["position"]["x"] == 80.0

    # 主形象带入 2 条历史图；变体保留原提示词与 主形象 -> 变体 图生图连线
    assert len(asset_ids["a-hero"]["data"]["history"]) == 2
    assert asset_ids["a-hero-rain"]["data"]["title"] == "林默（雨衣战损）"
    assert asset_ids["a-hero-rain"]["data"]["prompt"] == "穿着湿透黑色雨衣的林默"
    variant_id = asset_ids["a-hero-rain"]["id"]
    hero_id = asset_ids["a-hero"]["id"]
    assert {"source": hero_id, "target": variant_id} in [
        {"source": e["source"], "target": e["target"]} for e in edges
    ]
    assert asset_ids["a-hero-rain"]["data"]["referenceOrder"] == [hero_id]

    # 分镜宫格升级为中列 image-generation 节点，接收资产图片连线并输出给右侧视频节点（左→中→右三列顺流）
    grid_node = next(
        n for n in nodes if (n["data"].get("sourceMeta") or {}).get("kind") == "grid"
    )
    assert grid_node["type"] == "image-generation"
    assert grid_node.get("parentId") is None
    assert grid_node["data"]["prompt"] == "一张完整的 9:16 电影分镜联系表"
    assert grid_node["data"]["settings"] == {
        "modelId": "gemini-nano-banana-2.1",
        "ratio": "9:16",
        "tier": "2k",
    }
    assert len(grid_node["data"]["history"]) == 2
    # 未出图资产 a-scene-unready 不进入宫格节点上游连线，与 Studio 宫格 @[图片N] 连续槽位严格对齐
    assert grid_node["data"]["referenceOrder"] == [variant_id]
    assert {"source": variant_id, "target": grid_node["id"]} in [
        {"source": e["source"], "target": e["target"]} for e in edges
    ]

    # 未出图资产 a-scene-unready 也保留在连线顺序里，防止 @[图片3] 错位
    video_node = next(n for n in nodes if n["type"] == "video-generation")
    assert assets_group["position"]["x"] < grid_node["position"]["x"] < video_node["position"]["x"]
    assert video_node.get("parentId") is None
    assert video_node["data"]["prompt"] == clip1.prompt
    assert video_node["data"]["media"]["url"] == "https://oss.example/clip1-v2.mp4"
    assert len(video_node["data"]["history"]) == 2
    assert video_node["data"]["settings"]["resolution"] == "1080p"
    assert len(video_node["data"]["referenceOrder"]) == 4
    assert video_node["data"]["referenceOrder"][0] == variant_id
    assert video_node["data"]["referenceOrder"][1] == asset_ids["a-scene-unready"]["id"]
    assert video_node["data"]["referenceOrder"][2] == grid_node["id"]
    assert extract_imported_clip_ids(plan.graph_data) == ["clip-1"]


def test_merge_into_existing_canvas_and_policy_c_preserve_canvas_edits_and_histories():
    assets = _base_assets()
    clip1 = ImportClipSpec(
        id="clip-1",
        clip_index=1,
        duration_seconds=10,
        prompt="镜头一：@[图片1] 出场",
        references=[{"index": 1, "assetId": "a-hero", "kind": "character", "name": "林默"}],
        video_url="https://oss.example/clip1-v1.mp4",
    )
    first_plan = build_or_merge_studio_import_graph(
        existing_graph=None,
        source=_sample_source(clips=[clip1], assets=assets),
    )

    # 模拟用户在画布修改了林默当前图与提示词
    graph = first_plan.graph_data
    hero_node = next(
        n for n in graph["nodes"]
        if (n["data"].get("sourceMeta") or {}).get("assetId") == "a-hero"
    )
    hero_node["data"]["media"] = {"url": "https://oss.example/canvas-custom.png", "name": "定制.png"}
    hero_node["data"]["prompt"] = "画布手动微调后的提示词"

    # 短剧里林默出了 v3 新图，且新增 clip-2
    assets_v2 = dict(assets)
    assets_v2["a-hero"] = ImportAssetSpec(
        id="a-hero",
        kind="character",
        name="林默",
        prompt="新提示词不应覆盖画布",
        image_url="https://oss.example/hero-v3.png",
    )
    clip2 = ImportClipSpec(
        id="clip-2",
        clip_index=2,
        duration_seconds=8,
        prompt="镜头二：@[图片1] 转身",
        references=[{"index": 1, "assetId": "a-hero", "kind": "character", "name": "林默"}],
    )

    # 整集导（skip 已有 clip-1，补缺 clip-2）
    ep_merge = build_or_merge_studio_import_graph(
        existing_graph=graph,
        source=_sample_source(clips=[clip1, clip2], assets=assets_v2),
        existing_clip_action="skip",
    )
    assert ep_merge.added_clips == 1
    assert ep_merge.skipped_clips == 1
    assert ep_merge.merged_asset_histories == 1

    # 画布林默当前图/词保持不变，但 hero-v3 并入历史结果
    merged_hero = next(
        n for n in ep_merge.graph_data["nodes"]
        if (n["data"].get("sourceMeta") or {}).get("assetId") == "a-hero"
    )
    assert merged_hero["data"]["media"]["url"] == "https://oss.example/canvas-custom.png"
    assert merged_hero["data"]["prompt"] == "画布手动微调后的提示词"
    history_urls = [item["url"] for item in merged_hero["data"]["history"]]
    assert "https://oss.example/hero-v3.png" in history_urls

    # 单段重导 clip-1（update）：刷新 prompt/video 并把旧视频留进 history
    clip1_v2 = ImportClipSpec(
        id="clip-1",
        clip_index=1,
        duration_seconds=15,
        prompt="更新后的镜头一：@[图片1] 凝视",
        references=[{"index": 1, "assetId": "a-hero", "kind": "character", "name": "林默"}],
        video_url="https://oss.example/clip1-v2.mp4",
    )
    upd_plan = build_or_merge_studio_import_graph(
        existing_graph=ep_merge.graph_data,
        source=_sample_source(clips=[clip1_v2], assets=assets_v2),
        existing_clip_action="update",
    )
    assert upd_plan.updated_clips == 1
    c1_node = next(
        n for n in upd_plan.graph_data["nodes"]
        if (n["data"].get("sourceMeta") or {}).get("clipId") == "clip-1"
    )
    assert c1_node["data"]["prompt"] == "更新后的镜头一：@[图片1] 凝视"
    assert c1_node["data"]["media"]["url"] == "https://oss.example/clip1-v2.mp4"
    c1_hist_urls = [item["url"] for item in c1_node["data"]["history"]]
    assert "https://oss.example/clip1-v1.mp4" in c1_hist_urls
    assert "https://oss.example/clip1-v2.mp4" in c1_hist_urls

    # 单段重导 clip-1（append）：保留原节点，新增副本
    app_plan = build_or_merge_studio_import_graph(
        existing_graph=upd_plan.graph_data,
        source=_sample_source(clips=[clip1_v2], assets=assets_v2),
        existing_clip_action="append",
    )
    assert app_plan.added_clips == 1
    c1_nodes = [
        n for n in app_plan.graph_data["nodes"]
        if (n["data"].get("sourceMeta") or {}).get("clipId") == "clip-1"
    ]
    assert len(c1_nodes) == 2
    assert any(n["data"]["title"] == "片段 01（副本）" for n in c1_nodes)


def test_resolve_canvas_generation_inputs_blocks_missing_upstream_media():
    video_req = CanvasGenerateRequest.model_validate(
        {
            "kind": "video",
            "prompt": "@[图片1] 与 @[图片2] 对话",
            "references": [
                {
                    "nodeId": "img-1",
                    "kind": "image",
                    "title": "林默",
                    "mediaUrl": "https://oss.example/hero.png",
                },
                {
                    "nodeId": "img-2",
                    "kind": "image",
                    "title": "档案室",
                    "mediaUrl": None,
                },
            ],
        }
    )
    with pytest.raises(AppError) as err:
        resolve_canvas_generation_inputs(video_req)
    assert err.value.code == "upstream_media_missing"
    assert "档案室" in err.value.message

    image_req = CanvasGenerateRequest.model_validate(
        {
            "kind": "image",
            "prompt": "换装",
            "references": [
                {
                    "nodeId": "img-parent",
                    "kind": "image",
                    "title": "主形象",
                    "mediaUrl": None,
                }
            ],
        }
    )
    with pytest.raises(AppError) as img_err:
        resolve_canvas_generation_inputs(image_req)
    assert img_err.value.code == "upstream_media_missing"
    assert "主形象" in img_err.value.message
