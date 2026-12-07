from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from app.core.errors import AppError
from app.modules.media_providers.cangyuan_image import asset_aspect_ratio

MAX_CANVAS_NODES = 200
MAX_CANVAS_EDGES = 500
MAX_NODE_HISTORY = 20

COL2_X = 80.0
COL2_Y = 80.0
GROUP_PAD_X = 24.0
GROUP_PAD_TOP = 24.0
GROUP_PAD_BOTTOM = 24.0
ASSET_SUBCOL_LEFT_REL_X = 24.0
ASSET_SUBCOL_RIGHT_REL_X = 432.0
ASSET_NODE_W = 368.0
ASSET_STEP_Y = 360.0
ASSET_BOTTOM_MIN_H = 420.0
ASSET_GROUP_W_1COL = 416.0
ASSET_GROUP_W_2COL = 824.0
CLIP_REF_NODE_W = 368.0
CLIP_REF_STEP_Y = 420.0
CLIP_REF_GROUP_W = 416.0
GROUP_VERTICAL_GAP = 48.0
GRID_COL_GAP_X = 140.0
GRID_NODE_W = 368.0
GRID_STEP_Y = 440.0
COL3_GAP_X = 140.0
VIDEO_STEP_Y = 310.0


@dataclass(frozen=True)
class ImportAssetSpec:
    id: str
    kind: str
    name: str
    prompt: str
    variant_label: str = ""
    parent_asset_id: str | None = None
    image_url: str | None = None
    image_key: str | None = None
    image_model_id: str | None = None
    image_tier: str | None = None
    image_history: list[dict[str, Any]] = field(default_factory=list)
    scene_views: dict[str, Any] | None = None


@dataclass(frozen=True)
class ImportClipSpec:
    id: str
    clip_index: int
    duration_seconds: int
    prompt: str
    references: list[dict[str, Any]] = field(default_factory=list)
    video_url: str | None = None
    video_key: str | None = None
    video_model_id: str | None = None
    video_history: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class StudioImportSourceData:
    project_id: str
    project_name: str
    project_ratio: str
    default_image_model_id: str | None
    default_image_tier: str | None
    default_video_model_id: str | None
    episode_number: int
    assets_by_id: dict[str, ImportAssetSpec]
    clips: list[ImportClipSpec]


@dataclass
class StudioImportPlanResult:
    graph_data: dict[str, Any]
    node_count: int
    added_clips: int = 0
    updated_clips: int = 0
    skipped_clips: int = 0
    added_assets: int = 0
    merged_asset_histories: int = 0
    suggested_cover_url: str | None = None
    suggested_cover_key: str | None = None


def _is_persisted_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned or len(cleaned) > 4000:
        return False
    lowered = cleaned.lower()
    if lowered.startswith(("blob:", "data:")):
        return False
    return lowered.startswith("https://") or lowered.startswith("http://") or cleaned.startswith("/")


def _source_meta(node: dict[str, Any]) -> dict[str, Any]:
    data = node.get("data")
    if not isinstance(data, dict):
        return {}
    meta = data.get("sourceMeta")
    return meta if isinstance(meta, dict) else {}


def extract_imported_clip_ids(graph_data: dict[str, Any] | None) -> list[str]:
    if not isinstance(graph_data, dict):
        return []
    nodes = graph_data.get("nodes")
    if not isinstance(nodes, list):
        return []
    seen: list[str] = []
    seen_set: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict) or node.get("type") != "video-generation":
            continue
        meta = _source_meta(node)
        if meta.get("kind") != "clip":
            continue
        cid = str(meta.get("clipId") or "").strip()
        if cid and cid not in seen_set:
            seen_set.add(cid)
            seen.append(cid)
    return seen


def _to_canvas_media(
    *,
    url: str | None,
    key: str | None,
    name: str,
    job_id: str | None = None,
    model_id: str | None = None,
    created_at: str | None = None,
) -> dict[str, Any] | None:
    if not _is_persisted_url(url):
        return None
    entry: dict[str, Any] = {
        "url": str(url).strip(),
        "name": (name or "").strip()[:255] or "media",
    }
    if isinstance(key, str) and key.strip():
        entry["key"] = key.strip()[:512]
    if isinstance(job_id, str) and job_id.strip():
        entry["jobId"] = job_id.strip()[:64]
    if isinstance(model_id, str) and model_id.strip():
        entry["modelId"] = model_id.strip()[:48]
    if isinstance(created_at, str) and created_at.strip():
        entry["createdAt"] = created_at.strip()[:64]
    return entry


def _build_canvas_history(
    raw_history: list[dict[str, Any]],
    *,
    current_url: str | None,
    current_key: str | None,
    current_model_id: str | None,
    default_name: str,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for raw in raw_history:
        if not isinstance(raw, dict):
            continue
        entry = _to_canvas_media(
            url=raw.get("url"),
            key=raw.get("key"),
            name=str(raw.get("name") or default_name),
            job_id=raw.get("jobId") if isinstance(raw.get("jobId"), str) else None,
            model_id=raw.get("modelId") if isinstance(raw.get("modelId"), str) else None,
            created_at=raw.get("createdAt") if isinstance(raw.get("createdAt"), str) else None,
        )
        if entry is None or entry["url"] in seen_urls:
            continue
        seen_urls.add(entry["url"])
        items.append(entry)

    current_entry = _to_canvas_media(
        url=current_url,
        key=current_key,
        name=default_name,
        model_id=current_model_id,
    )
    if current_entry is not None and current_entry["url"] not in seen_urls:
        seen_urls.add(current_entry["url"])
        items.append(current_entry)

    return items[-MAX_NODE_HISTORY:]


def _merge_history_into_node(
    node: dict[str, Any],
    incoming_history: list[dict[str, Any]],
) -> bool:
    if not incoming_history:
        return False
    data = node.setdefault("data", {})
    existing_raw = data.get("history")
    existing: list[dict[str, Any]] = list(existing_raw) if isinstance(existing_raw, list) else []
    seen_urls: set[str] = set()
    for item in existing:
        if isinstance(item, dict) and _is_persisted_url(item.get("url")):
            seen_urls.add(str(item["url"]).strip())
    cur_media = data.get("media")
    if isinstance(cur_media, dict) and _is_persisted_url(cur_media.get("url")):
        cur_url = str(cur_media["url"]).strip()
        if cur_url not in seen_urls:
            seen_urls.add(cur_url)
            existing.insert(0, deepcopy(cur_media))

    added = False
    for entry in incoming_history:
        url = entry.get("url")
        if not isinstance(url, str) or url in seen_urls:
            continue
        seen_urls.add(url)
        existing.append(deepcopy(entry))
        added = True

    if added:
        data["history"] = existing[-MAX_NODE_HISTORY:]
    return added


def _asset_title(asset: ImportAssetSpec) -> str:
    base = asset.name.strip() or "未命名资产"
    variant = asset.variant_label.strip()
    if variant and variant not in base:
        return f"{base}（{variant}）"[:120]
    return base[:120]


def _resolve_scene_view_media(
    spec: ImportAssetSpec, view_key: str, ref: dict[str, Any] | None = None
) -> tuple[str | None, str | None, str]:
    default_labels = {
        "reverse": "反打视角",
        "left": "侧面视角",
        "high": "俯拍全景",
    }
    label = (
        str(ref.get("viewLabel") or "").strip()
        if isinstance(ref, dict)
        else ""
    ) or default_labels.get(view_key, view_key)
    raw_views = spec.scene_views.get("views") if isinstance(spec.scene_views, dict) else None
    entry = raw_views.get(view_key) if isinstance(raw_views, dict) else None
    if isinstance(entry, dict) and _is_persisted_url(entry.get("url")):
        return (
            str(entry["url"]).strip(),
            str(entry.get("key") or "").strip() or None,
            label,
        )
    fallback_url = str(ref.get("mediaUrl") or "").strip() if isinstance(ref, dict) else ""
    if _is_persisted_url(fallback_url):
        return fallback_url, None, label
    return None, None, label


def _collect_referenced_scene_views(
    clips: list[ImportClipSpec], assets_by_id: dict[str, ImportAssetSpec]
) -> list[tuple[str, str, dict[str, Any]]]:
    ordered: list[tuple[str, str, dict[str, Any]]] = []
    seen: set[tuple[str, str]] = set()
    for clip in clips:
        for ref in clip.references:
            if not isinstance(ref, dict):
                continue
            ref_kind = str(ref.get("kind") or "").strip()
            aid = str(ref.get("assetId") or "").strip()
            vk = str(ref.get("viewKey") or "").strip()
            if (
                aid
                and vk
                and vk != "front"
                and ref_kind != "storyboard_grid"
                and aid in assets_by_id
                and (aid, vk) not in seen
            ):
                seen.add((aid, vk))
                ordered.append((aid, vk, ref))
    return ordered


def _collect_referenced_asset_ids(
    clips: list[ImportClipSpec], assets_by_id: dict[str, ImportAssetSpec]
) -> list[str]:
    ordered_ids: list[str] = []
    seen: set[str] = set()

    def _add(aid: str) -> None:
        if aid in seen or aid not in assets_by_id:
            return
        spec = assets_by_id[aid]
        if spec.parent_asset_id and spec.parent_asset_id in assets_by_id:
            _add(spec.parent_asset_id)
        if aid not in seen:
            seen.add(aid)
            ordered_ids.append(aid)

    for clip in clips:
        for ref in clip.references:
            if not isinstance(ref, dict):
                continue
            ref_kind = str(ref.get("kind") or "").strip()
            aid = str(ref.get("assetId") or "").strip()
            if aid and ref_kind != "storyboard_grid" and aid in assets_by_id:
                _add(aid)
    return ordered_ids


def _resolve_video_resolution(clip: ImportClipSpec) -> str:
    for item in reversed(clip.video_history):
        if isinstance(item, dict):
            res = str(item.get("resolution") or "").strip().lower()
            if res in ("480p", "720p", "1080p", "4k"):
                return res
    return "720p"


def _add_edge(
    edges: list[dict[str, str]],
    edge_keys: set[tuple[str, str]],
    source: str,
    target: str,
) -> None:
    if not source or not target or source == target:
        return
    key = (source, target)
    if key in edge_keys:
        return
    edge_keys.add(key)
    edges.append({"id": str(uuid4()), "source": source, "target": target})


def _sort_topologically(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups = [n for n in nodes if n.get("type") == "group"]
    work = [n for n in nodes if n.get("type") != "group"]
    return [*groups, *work]


def build_or_merge_studio_import_graph(
    *,
    existing_graph: dict[str, Any] | None,
    source: StudioImportSourceData,
    existing_clip_action: str = "skip",
    imported_at: str | None = None,
) -> StudioImportPlanResult:
    now_iso = imported_at or datetime.now(UTC).isoformat()
    raw_graph = deepcopy(existing_graph or {"nodes": [], "edges": []})
    nodes: list[dict[str, Any]] = [
        n for n in (raw_graph.get("nodes") or []) if isinstance(n, dict) and n.get("id")
    ]
    edges: list[dict[str, str]] = [
        {
            "id": str(e["id"]),
            "source": str(e["source"]),
            "target": str(e["target"]),
        }
        for e in (raw_graph.get("edges") or [])
        if isinstance(e, dict) and e.get("id") and e.get("source") and e.get("target")
    ]
    edge_keys: set[tuple[str, str]] = {(e["source"], e["target"]) for e in edges}

    result = StudioImportPlanResult(graph_data={"nodes": nodes, "edges": edges}, node_count=len(nodes))

    # 1) 索引既有溯源节点与分组
    assets_group: dict[str, Any] | None = None
    clip_refs_group: dict[str, Any] | None = None
    existing_asset_nodes: dict[str, dict[str, Any]] = {}
    existing_scene_view_nodes: dict[tuple[str, str], dict[str, Any]] = {}
    existing_clip_nodes: dict[str, dict[str, Any]] = {}
    existing_clip_ref_nodes: dict[tuple[str, str], dict[str, Any]] = {}

    for node in nodes:
        meta = _source_meta(node)
        ntype = node.get("type")
        if ntype == "group":
            ref_key = meta.get("refKey")
            title = str((node.get("data") or {}).get("title") or "")
            if ref_key == "group:assets" or (assets_group is None and title == "本集资产"):
                assets_group = node
            elif ref_key == "group:clip-refs" or (clip_refs_group is None and title == "分镜素材"):
                clip_refs_group = node
            continue

        kind = meta.get("kind")
        if kind == "asset":
            aid = str(meta.get("assetId") or "").strip()
            vk = str(meta.get("viewKey") or "").strip()
            if aid:
                if vk and vk != "front":
                    existing_scene_view_nodes[(aid, vk)] = node
                else:
                    existing_asset_nodes[aid] = node
        elif kind in ("grid", "clip_ref"):
            cid = str(meta.get("clipId") or "").strip()
            rk = str(meta.get("refKey") or "").strip()
            if cid and rk:
                existing_clip_ref_nodes[(cid, rk)] = node
        elif kind == "clip" and ntype == "video-generation":
            cid = str(meta.get("clipId") or "").strip()
            if cid and cid not in existing_clip_nodes:
                existing_clip_nodes[cid] = node

    # 2) 收集并构建/合并引用到的项目资产（含换装变体主形象与场景多视角独立节点）
    target_clips = source.clips
    needed_asset_ids = _collect_referenced_asset_ids(target_clips, source.assets_by_id)
    needed_scene_views = _collect_referenced_scene_views(target_clips, source.assets_by_id)
    has_variants_needed = any(
        bool(source.assets_by_id[aid].parent_asset_id) for aid in needed_asset_ids
    )

    new_main_assets = [
        source.assets_by_id[aid]
        for aid in needed_asset_ids
        if aid not in existing_asset_nodes and not source.assets_by_id[aid].parent_asset_id
    ]
    new_variant_assets = [
        source.assets_by_id[aid]
        for aid in needed_asset_ids
        if aid not in existing_asset_nodes and bool(source.assets_by_id[aid].parent_asset_id)
    ]
    new_scene_views = [
        (aid, vk, ref)
        for aid, vk, ref in needed_scene_views
        if (aid, vk) not in existing_scene_view_nodes
    ]

    # 先同步已有共享资产的新历史图（绝不覆盖画布当前主图与提示词）
    for aid in needed_asset_ids:
        existing_node = existing_asset_nodes.get(aid)
        if existing_node is None:
            continue
        spec = source.assets_by_id[aid]
        title = _asset_title(spec)
        history_entries = _build_canvas_history(
            spec.image_history,
            current_url=spec.image_url,
            current_key=spec.image_key,
            current_model_id=spec.image_model_id,
            default_name=f"{title}.png",
        )
        if _merge_history_into_node(existing_node, history_entries):
            result.merged_asset_histories += 1

    # 若有新资产或新场景副视角需要导入，准备或扩展「本集资产」分组
    if new_main_assets or new_variant_assets or new_scene_views:
        if assets_group is None:
            has_right_col = has_variants_needed or bool(new_variant_assets)
            initial_w = ASSET_GROUP_W_2COL if has_right_col else ASSET_GROUP_W_1COL
            assets_group = {
                "id": str(uuid4()),
                "type": "group",
                "position": {"x": COL2_X, "y": COL2_Y},
                "width": initial_w,
                "height": 260.0,
                "data": {
                    "title": "本集资产",
                    "color": "indigo",
                    "sourceMeta": {
                        "projectId": source.project_id,
                        "episodeNumber": source.episode_number,
                        "kind": "asset",
                        "refKey": "group:assets",
                        "importedAt": now_iso,
                    },
                },
            }
            nodes.append(assets_group)

        group_id = str(assets_group["id"])
        existing_children = [n for n in nodes if n.get("parentId") == group_id]
        left_children = [
            n for n in existing_children if float((n.get("position") or {}).get("x", 0)) < 220
        ]
        right_children = [
            n for n in existing_children if float((n.get("position") or {}).get("x", 0)) >= 220
        ]
        next_left_y = (
            max(
                (float((n.get("position") or {}).get("y", 0)) for n in left_children),
                default=GROUP_PAD_TOP - ASSET_STEP_Y,
            )
            + ASSET_STEP_Y
        )
        next_right_y = (
            max(
                (float((n.get("position") or {}).get("y", 0)) for n in right_children),
                default=GROUP_PAD_TOP - ASSET_STEP_Y,
            )
            + ASSET_STEP_Y
        )

        def _spawn_asset_node(spec: ImportAssetSpec, rel_x: float, rel_y: float) -> dict[str, Any]:
            title = _asset_title(spec)
            tier = spec.image_tier or source.default_image_tier or "1k"
            model_id = spec.image_model_id or source.default_image_model_id
            ratio = asset_aspect_ratio(spec.kind)
            history = _build_canvas_history(
                spec.image_history,
                current_url=spec.image_url,
                current_key=spec.image_key,
                current_model_id=model_id,
                default_name=f"{title}.png",
            )
            media = _to_canvas_media(
                url=spec.image_url,
                key=spec.image_key,
                name=f"{title}.png",
                model_id=model_id,
            )
            if media is not None and result.suggested_cover_url is None:
                result.suggested_cover_url = media["url"]
                result.suggested_cover_key = media.get("key")

            data: dict[str, Any] = {
                "title": title,
                "prompt": spec.prompt,
                "settings": {
                    **({"modelId": model_id} if model_id else {}),
                    "ratio": ratio,
                    "tier": tier if tier in ("web", "1k", "2k", "4k") else "1k",
                },
                "sourceMeta": {
                    "projectId": source.project_id,
                    "episodeNumber": source.episode_number,
                    "kind": "asset",
                    "assetId": spec.id,
                    "importedAt": now_iso,
                },
            }
            if media is not None:
                data["media"] = media
            if history:
                data["history"] = history

            node = {
                "id": str(uuid4()),
                "type": "image-generation",
                "parentId": group_id,
                "position": {"x": rel_x, "y": rel_y},
                "data": data,
            }
            nodes.append(node)
            existing_asset_nodes[spec.id] = node
            result.added_assets += 1
            return node

        for spec in new_main_assets:
            _spawn_asset_node(spec, ASSET_SUBCOL_LEFT_REL_X, next_left_y)
            next_left_y += ASSET_STEP_Y

        for aid, vk, ref in new_scene_views:
            spec = source.assets_by_id[aid]
            view_url, view_key_oss, view_label = _resolve_scene_view_media(spec, vk, ref)
            title = f"{_asset_title(spec)} · {view_label}"[:120]
            media = _to_canvas_media(
                url=view_url,
                key=view_key_oss,
                name=f"{title}.png",
            )
            if media is not None and result.suggested_cover_url is None:
                result.suggested_cover_url = media["url"]
                result.suggested_cover_key = media.get("key")
            view_node: dict[str, Any] = {
                "id": str(uuid4()),
                "type": "image",
                "parentId": group_id,
                "position": {"x": ASSET_SUBCOL_LEFT_REL_X, "y": next_left_y},
                "data": {
                    "title": title,
                    **({"media": media} if media is not None else {}),
                    "sourceMeta": {
                        "projectId": source.project_id,
                        "episodeNumber": source.episode_number,
                        "kind": "asset",
                        "assetId": spec.id,
                        "viewKey": vk,
                        "importedAt": now_iso,
                    },
                },
            }
            nodes.append(view_node)
            existing_scene_view_nodes[(aid, vk)] = view_node
            result.added_assets += 1
            next_left_y += ASSET_STEP_Y

        for spec in new_variant_assets:
            node = _spawn_asset_node(spec, ASSET_SUBCOL_RIGHT_REL_X, next_right_y)
            next_right_y += ASSET_STEP_Y
            if spec.parent_asset_id and spec.parent_asset_id in existing_asset_nodes:
                pid = str(existing_asset_nodes[spec.parent_asset_id]["id"])
                _add_edge(edges, edge_keys, pid, str(node["id"]))
                node["data"]["referenceOrder"] = [pid]

        # 精确撑大「本集资产」分组框宽高
        left_ys = [
            float((n.get("position") or {}).get("y", 0))
            for n in nodes
            if n.get("parentId") == group_id and float((n.get("position") or {}).get("x", 0)) < 220
        ]
        right_ys = [
            float((n.get("position") or {}).get("y", 0))
            for n in nodes
            if n.get("parentId") == group_id and float((n.get("position") or {}).get("x", 0)) >= 220
        ]
        total_left_bottom = (
            (max(left_ys) + ASSET_BOTTOM_MIN_H) if left_ys else GROUP_PAD_TOP
        )
        total_right_bottom = max(right_ys, default=0.0)
        has_any_right = bool(right_ys)
        max_child_bottom = max(
            total_left_bottom,
            (total_right_bottom + ASSET_BOTTOM_MIN_H) if has_any_right else 0.0,
        )
        req_w = ASSET_GROUP_W_2COL if has_any_right else ASSET_GROUP_W_1COL
        assets_group["width"] = max(float(assets_group.get("width") or 0), req_w)
        assets_group["height"] = max(
            float(assets_group.get("height") or 0),
            max_child_bottom + GROUP_PAD_BOTTOM,
        )

    # 4) 计算「分镜素材」、中列「分镜宫格」与右列「片段视频」基准坐标
    col2_bottom = COL2_Y
    col2_right = COL2_X + ASSET_GROUP_W_1COL
    if assets_group is not None:
        ag_pos = assets_group.get("position") or {"x": COL2_X, "y": COL2_Y}
        ag_w = float(assets_group.get("width") or ASSET_GROUP_W_1COL)
        ag_h = float(assets_group.get("height") or 260.0)
        col2_bottom = max(col2_bottom, float(ag_pos.get("y", COL2_Y)) + ag_h)
        col2_right = max(col2_right, float(ag_pos.get("x", COL2_X)) + ag_w)

    existing_grid_nodes = [
        n
        for n in nodes
        if n.get("type") != "group" and _source_meta(n).get("kind") == "grid"
    ]
    has_any_grid = bool(existing_grid_nodes) or any(
        isinstance(r, dict)
        and (
            str(r.get("kind") or "").strip() == "storyboard_grid"
            or str(r.get("assetId") or "").startswith("grid:")
        )
        and _is_persisted_url(r.get("mediaUrl"))
        for clip in target_clips
        for r in clip.references
    )
    if existing_grid_nodes:
        grid_col_x = max(
            col2_right + GRID_COL_GAP_X,
            max(float((n.get("position") or {}).get("x", 0)) for n in existing_grid_nodes),
        )
        next_grid_y = (
            max(float((n.get("position") or {}).get("y", 0)) for n in existing_grid_nodes)
            + GRID_STEP_Y
        )
    else:
        grid_col_x = col2_right + GRID_COL_GAP_X
        next_grid_y = COL2_Y

    min_col3_x = (
        grid_col_x + GRID_NODE_W + COL3_GAP_X
        if has_any_grid
        else col2_right + COL3_GAP_X
    )
    existing_video_nodes = [n for n in nodes if n.get("type") == "video-generation"]
    if existing_video_nodes:
        col3_x = max(
            min_col3_x,
            max(float((n.get("position") or {}).get("x", 0)) for n in existing_video_nodes),
        )
        next_video_y = (
            max(float((n.get("position") or {}).get("y", 0)) for n in existing_video_nodes)
            + VIDEO_STEP_Y
        )
    else:
        col3_x = min_col3_x
        next_video_y = COL2_Y

    def _ensure_clip_refs_group() -> dict[str, Any]:
        nonlocal clip_refs_group
        if clip_refs_group is not None:
            return clip_refs_group
        start_y = (col2_bottom + GROUP_VERTICAL_GAP) if assets_group is not None else COL2_Y
        clip_refs_group = {
            "id": str(uuid4()),
            "type": "group",
            "position": {"x": COL2_X, "y": start_y},
            "width": CLIP_REF_GROUP_W,
            "height": 240.0,
            "data": {
                "title": "分镜素材",
                "color": "violet",
                "sourceMeta": {
                    "projectId": source.project_id,
                    "episodeNumber": source.episode_number,
                    "kind": "clip_ref",
                    "refKey": "group:clip-refs",
                    "importedAt": now_iso,
                },
            },
        }
        nodes.append(clip_refs_group)
        return clip_refs_group

    def _resolve_clip_upstream_ids(
        clip: ImportClipSpec,
        *,
        update_existing: bool = False,
    ) -> list[str]:
        nonlocal next_grid_y, edge_keys
        resolved_slots: dict[int, str] = {}
        image_ids_for_grid: list[str] = []
        grid_seen_urls: set[str] = set()
        deferred_grids: list[tuple[int, dict[str, Any]]] = []

        for idx, ref in enumerate(clip.references):
            if not isinstance(ref, dict):
                continue
            ref_kind = str(ref.get("kind") or "").strip()
            aid = str(ref.get("assetId") or "").strip()
            vk = str(ref.get("viewKey") or "").strip()
            is_grid = ref_kind == "storyboard_grid" or aid.startswith("grid:")

            # 场景副视角独立节点：按 (assetId, viewKey) 精确连接
            if not is_grid and aid and vk and vk != "front" and (aid, vk) in existing_scene_view_nodes:
                view_node = existing_scene_view_nodes[(aid, vk)]
                node_id = str(view_node["id"])
                resolved_slots[idx] = node_id
                spec = source.assets_by_id.get(aid)
                view_url = ""
                if spec is not None:
                    resolved_u, _, _ = _resolve_scene_view_media(spec, vk, ref)
                    view_url = resolved_u or ""
                if _is_persisted_url(view_url) and view_url not in grid_seen_urls:
                    grid_seen_urls.add(view_url)
                    image_ids_for_grid.append(node_id)
                continue

            # 项目资产：视频提示词保留完整槽位顺序；宫格节点仅连入已出图且按 URL 去重后的图片以对齐 @[图片N]
            if not is_grid and aid and aid in existing_asset_nodes:
                node_id = str(existing_asset_nodes[aid]["id"])
                resolved_slots[idx] = node_id
                spec = source.assets_by_id.get(aid)
                asset_url = str(spec.image_url or "").strip() if spec is not None else ""
                if _is_persisted_url(asset_url) and asset_url not in grid_seen_urls:
                    grid_seen_urls.add(asset_url)
                    image_ids_for_grid.append(node_id)
                continue

            if is_grid:
                deferred_grids.append((idx, ref))
                continue

            # 普通片段专属素材（手工上传参考图·音·视频）
            media_url = ref.get("mediaUrl")
            if not _is_persisted_url(media_url):
                continue

            raw_media_kind = str(ref.get("mediaKind") or "").strip().lower()
            node_type = (
                "video"
                if (ref_kind == "video" or raw_media_kind == "video")
                else ("audio" if (ref_kind == "audio" or raw_media_kind == "audio") else "image")
            )
            ext = "mp4" if node_type == "video" else ("mp3" if node_type == "audio" else "png")
            ref_name = str(ref.get("name") or "").strip() or "参考素材"
            ref_key = aid or f"{node_type}:{idx}"
            cache_key = (clip.id, ref_key)
            existing_ref_node = existing_clip_ref_nodes.get(cache_key)
            title = (
                ref_name
                if "片段" in ref_name
                else f"片段 {clip.clip_index:02d} · {ref_name}"
            )[:120]
            media = _to_canvas_media(
                url=str(media_url),
                key=None,
                name=f"{title}.{ext}",
            )
            if media is not None and node_type == "image" and result.suggested_cover_url is None:
                result.suggested_cover_url = media["url"]
                result.suggested_cover_key = media.get("key")

            if existing_ref_node is not None:
                if media is not None:
                    existing_ref_node.setdefault("data", {})["media"] = media
                node_id = str(existing_ref_node["id"])
                resolved_slots[idx] = node_id
                media_url_str = str(media_url).strip()
                if node_type == "image" and media_url_str not in grid_seen_urls:
                    grid_seen_urls.add(media_url_str)
                    image_ids_for_grid.append(node_id)
                continue

            grp = _ensure_clip_refs_group()
            grp_id = str(grp["id"])
            existing_ref_children = [n for n in nodes if n.get("parentId") == grp_id]
            next_ref_y = (
                max(
                    (float((n.get("position") or {}).get("y", 0)) for n in existing_ref_children),
                    default=GROUP_PAD_TOP - CLIP_REF_STEP_Y,
                )
                + CLIP_REF_STEP_Y
            )
            ref_node = {
                "id": str(uuid4()),
                "type": node_type,
                "parentId": grp_id,
                "position": {"x": GROUP_PAD_X, "y": next_ref_y},
                "data": {
                    "title": title,
                    **({"media": media} if media is not None else {}),
                    "sourceMeta": {
                        "projectId": source.project_id,
                        "episodeNumber": source.episode_number,
                        "kind": "clip_ref",
                        "clipId": clip.id,
                        "refKey": ref_key,
                        "importedAt": now_iso,
                    },
                },
            }
            nodes.append(ref_node)
            existing_clip_ref_nodes[cache_key] = ref_node
            grp["height"] = max(
                float(grp.get("height") or 0),
                next_ref_y + CLIP_REF_STEP_Y + GROUP_PAD_BOTTOM,
            )
            node_id = str(ref_node["id"])
            resolved_slots[idx] = node_id
            media_url_str = str(media_url).strip()
            if node_type == "image" and media_url_str not in grid_seen_urls:
                grid_seen_urls.add(media_url_str)
                image_ids_for_grid.append(node_id)

        # 分镜宫格：作为中列独立 image-generation 节点，接收上游资产/图片输入并输出给右侧视频节点
        for idx, ref in deferred_grids:
            media_url = ref.get("mediaUrl")
            if not _is_persisted_url(media_url):
                continue
            ref_name = str(ref.get("name") or "").strip() or "分镜宫格"
            ref_key = f"grid:{clip.id}"
            cache_key = (clip.id, ref_key)
            existing_grid_node = existing_clip_ref_nodes.get(cache_key)
            title = (
                ref_name
                if "片段" in ref_name
                else f"片段 {clip.clip_index:02d} · {ref_name}"
            )[:120]
            grid_model_id = (
                str(ref.get("modelId") or "").strip() or source.default_image_model_id
            )
            grid_tier = str(ref.get("tier") or "2k").strip().lower()
            if grid_tier not in ("web", "1k", "2k", "4k"):
                grid_tier = "2k"
            grid_ratio = str(ref.get("ratio") or "").strip() or (source.project_ratio or "16:9")
            grid_prompt = str(ref.get("prompt") or "").strip()
            raw_grid_history = ref.get("imageHistory")
            grid_history_input = list(raw_grid_history) if isinstance(raw_grid_history, list) else []
            grid_history = _build_canvas_history(
                grid_history_input,
                current_url=str(media_url),
                current_key=str(ref.get("mediaKey") or "").strip() or None,
                current_model_id=grid_model_id,
                default_name=f"{title}.png",
            )
            media = _to_canvas_media(
                url=str(media_url),
                key=str(ref.get("mediaKey") or "").strip() or None,
                name=f"{title}.png",
                model_id=grid_model_id,
            )
            if media is not None and result.suggested_cover_url is None:
                result.suggested_cover_url = media["url"]
                result.suggested_cover_key = media.get("key")

            grid_settings: dict[str, Any] = {
                **({"modelId": grid_model_id} if grid_model_id else {}),
                "ratio": grid_ratio,
                "tier": grid_tier,
            }

            if existing_grid_node is not None:
                grid_id_str = str(existing_grid_node["id"])
                grid_data = existing_grid_node.setdefault("data", {})
                if update_existing:
                    existing_grid_node["type"] = "image-generation"
                    grid_data["title"] = title
                    if grid_prompt:
                        grid_data["prompt"] = grid_prompt
                    grid_data["settings"] = grid_settings
                    grid_data["referenceOrder"] = list(image_ids_for_grid)
                    old_grid_media = grid_data.get("media")
                    if (
                        media is not None
                        and isinstance(old_grid_media, dict)
                        and _is_persisted_url(old_grid_media.get("url"))
                        and old_grid_media.get("url") != media["url"]
                    ):
                        _merge_history_into_node(existing_grid_node, [old_grid_media])
                    if grid_history:
                        _merge_history_into_node(existing_grid_node, grid_history)
                    if media is not None:
                        grid_data["media"] = media
                    edges[:] = [e for e in edges if e["target"] != grid_id_str]
                    edge_keys = {(e["source"], e["target"]) for e in edges}
                    for src_id in image_ids_for_grid:
                        _add_edge(edges, edge_keys, src_id, grid_id_str)
                elif grid_history:
                    _merge_history_into_node(existing_grid_node, grid_history)
                resolved_slots[idx] = grid_id_str
                continue

            grid_data: dict[str, Any] = {
                "title": title,
                "prompt": grid_prompt,
                "settings": grid_settings,
                "referenceOrder": list(image_ids_for_grid),
                "sourceMeta": {
                    "projectId": source.project_id,
                    "episodeNumber": source.episode_number,
                    "kind": "grid",
                    "clipId": clip.id,
                    "refKey": ref_key,
                    "importedAt": now_iso,
                },
            }
            if media is not None:
                grid_data["media"] = media
            if grid_history:
                grid_data["history"] = grid_history

            grid_node = {
                "id": str(uuid4()),
                "type": "image-generation",
                "position": {"x": grid_col_x, "y": next_grid_y},
                "data": grid_data,
            }
            next_grid_y += GRID_STEP_Y
            nodes.append(grid_node)
            existing_clip_ref_nodes[cache_key] = grid_node
            grid_id_str = str(grid_node["id"])
            for src_id in image_ids_for_grid:
                _add_edge(edges, edge_keys, src_id, grid_id_str)
            resolved_slots[idx] = grid_id_str

        return [resolved_slots[i] for i in sorted(resolved_slots)]

    # 5) 构建 / 合并右侧视频节点（策略 C）
    for clip in target_clips:
        clip_title = f"片段 {clip.clip_index:02d}"
        video_model_id = clip.video_model_id or source.default_video_model_id
        video_resolution = _resolve_video_resolution(clip)
        video_settings: dict[str, Any] = {
            **({"modelId": video_model_id} if video_model_id else {}),
            "ratio": source.project_ratio or "16:9",
            "resolution": video_resolution,
            "durationSeconds": max(1, min(60, int(clip.duration_seconds))),
        }
        clip_history = _build_canvas_history(
            clip.video_history,
            current_url=clip.video_url,
            current_key=clip.video_key,
            current_model_id=video_model_id,
            default_name=f"{clip_title}.mp4",
        )
        clip_media = _to_canvas_media(
            url=clip.video_url,
            key=clip.video_key,
            name=f"{clip_title}.mp4",
            model_id=video_model_id,
        )

        existing_clip_node = existing_clip_nodes.get(clip.id)
        if existing_clip_node is not None:
            if existing_clip_action == "skip":
                # 即使片段跳过重导，也顺带同步可能更新过的宫格历史图
                for ref in clip.references:
                    if not isinstance(ref, dict):
                        continue
                    ref_kind = str(ref.get("kind") or "").strip()
                    aid = str(ref.get("assetId") or "").strip()
                    if not (ref_kind == "storyboard_grid" or aid.startswith("grid:")):
                        continue
                    existing_grid = existing_clip_ref_nodes.get((clip.id, f"grid:{clip.id}"))
                    if existing_grid is None:
                        continue
                    grid_model_id = (
                        str(ref.get("modelId") or "").strip() or source.default_image_model_id
                    )
                    raw_hist = ref.get("imageHistory")
                    hist_list = list(raw_hist) if isinstance(raw_hist, list) else []
                    grid_history = _build_canvas_history(
                        hist_list,
                        current_url=str(ref.get("mediaUrl") or "") or None,
                        current_key=str(ref.get("mediaKey") or "").strip() or None,
                        current_model_id=grid_model_id,
                        default_name=f"{clip_title} · 分镜宫格.png",
                    )
                    if grid_history:
                        _merge_history_into_node(existing_grid, grid_history)
                result.skipped_clips += 1
                continue
            if existing_clip_action == "update":
                upstream_ids = _resolve_clip_upstream_ids(clip, update_existing=True)
                clip_id_str = str(existing_clip_node["id"])
                data = existing_clip_node.setdefault("data", {})
                data["title"] = clip_title
                data["prompt"] = clip.prompt
                data["settings"] = video_settings
                data["referenceOrder"] = upstream_ids

                # 同步新视频时把画布旧视频安全并入历史，不丢历史
                old_media = data.get("media")
                if (
                    clip_media is not None
                    and isinstance(old_media, dict)
                    and _is_persisted_url(old_media.get("url"))
                    and old_media.get("url") != clip_media["url"]
                ):
                    _merge_history_into_node(existing_clip_node, [old_media])
                if clip_history:
                    _merge_history_into_node(existing_clip_node, clip_history)
                if clip_media is not None:
                    data["media"] = clip_media

                meta = data.get("sourceMeta")
                if isinstance(meta, dict):
                    meta["importedAt"] = now_iso

                # 仅重建指向该视频节点的入边，保留左侧共享资产节点本身
                edges[:] = [e for e in edges if e["target"] != clip_id_str]
                edge_keys = {(e["source"], e["target"]) for e in edges}
                for src_id in upstream_ids:
                    _add_edge(edges, edge_keys, src_id, clip_id_str)
                result.updated_clips += 1
                continue

        # 新建视频节点（首次导入 或 单段选择「追加副本」）
        upstream_ids = _resolve_clip_upstream_ids(clip)
        is_copy = existing_clip_node is not None and existing_clip_action == "append"
        node_title = f"{clip_title}（副本）" if is_copy else clip_title
        clip_data: dict[str, Any] = {
            "title": node_title,
            "prompt": clip.prompt,
            "settings": video_settings,
            "referenceOrder": upstream_ids,
            "sourceMeta": {
                "projectId": source.project_id,
                "episodeNumber": source.episode_number,
                "kind": "clip",
                "clipId": clip.id,
                "importedAt": now_iso,
            },
        }
        if clip_media is not None:
            clip_data["media"] = clip_media
        if clip_history:
            clip_data["history"] = clip_history

        clip_node = {
            "id": str(uuid4()),
            "type": "video-generation",
            "position": {"x": col3_x, "y": next_video_y},
            "data": clip_data,
        }
        next_video_y += VIDEO_STEP_Y
        nodes.append(clip_node)
        if existing_clip_node is None:
            existing_clip_nodes[clip.id] = clip_node
        for src_id in upstream_ids:
            _add_edge(edges, edge_keys, src_id, str(clip_node["id"]))
        result.added_clips += 1

    sorted_nodes = _sort_topologically(nodes)
    if len(sorted_nodes) > MAX_CANVAS_NODES:
        raise AppError(
            400,
            "canvas_node_limit_exceeded",
            f"导入后画布节点数将达到 {len(sorted_nodes)} 个（单张画布上限 {MAX_CANVAS_NODES} 个），"
            "请先「新建独立画布」再导入",
        )
    if len(edges) > MAX_CANVAS_EDGES:
        raise AppError(
            400,
            "canvas_edge_limit_exceeded",
            f"导入后画布连线数将达到 {len(edges)} 条（单张画布上限 {MAX_CANVAS_EDGES} 条），"
            "请先「新建独立画布」再导入",
        )

    result.graph_data = {"nodes": sorted_nodes, "edges": edges}
    result.node_count = len(sorted_nodes)
    return result
