from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import parse_qs, urlsplit

from pydantic import Field
from pydantic_ai import Agent, ImageUrl, ModelRetry, PromptedOutput, RunContext, UserContent
from pydantic_ai.models import Model
from pydantic_ai.usage import RunUsage

from app.modules.llm_engine.gates import record_gate
from app.modules.llm_engine.provider import MODEL_SETTINGS
from app.modules.llm_engine.schema import Record, Text
from app.modules.llm_engine.script_gen import prompt, skill_instructions
from app.modules.llm_engine.storyboard_gen import (
    _is_http_image_url,
    _run_agent_with_visual_fallback,
)

_OSS_SKIP_QUERY_KEYS = (
    "x-oss-process",
    "OSSAccessKeyId",
    "Signature",
    "x-oss-signature",
    "x-oss-credential",
    "Expires",
)
_OSS_LLM_THUMB_PROCESS = "image/resize,w_640,m_lfit/format,jpg/quality,q_80"
_MAX_GRID_PLAN_VISUALS = 8

_GRID_POLLUTION_RE = re.compile(
    r"(?:<Picture\s*\d+>|【镜头\s*\d*】|\[Shot\s*\d+\]|"
    r"\d+(?:\.\d+)?\s*[—–\-~～]\s*\d+(?:\.\d+)?\s*(?:秒|s\b)|第\s*\d+(?:\.\d+)?\s*秒|"
    r"\b\d{1,2}:\d{2}\b|字幕|文字标题|编号)",
    re.IGNORECASE,
)
_IMAGE_SLOT_TOKEN_RE = re.compile(r"@\[图片(\d+)\]")
_GRID_HEADER_LINE_RE = re.compile(
    r"^(?:分镜构图参考[：:]\s*@\[图片\d+\]|@\[图片\d+\]\s*=\s*分镜宫格)[^\n]*\n?",
    re.MULTILINE,
)
_GRID_BLOCK_RE = re.compile(
    r"\n*【分镜宫格驱动】\n[\s\S]*?(?=\n\n(?:【|视觉风格与场景基调|角色音色|分镜时间轴)|\Z)",
    re.MULTILINE,
)
_TOP_REF_HEADER_LINE_RE = re.compile(
    r"^(?:(?:角色外观参考|场景环境参考|关键道具参考|参考素材|参考视频|参考音频)[：:]|@\[(?:图片|视频|音频|文本)\d+\]\s*=)"
)
_INLINE_GRID_BADGE_RE = re.compile(
    r"^(\[\d+(?:\.\d+)?-\d+(?:\.\d+)?s\])[ \t]*"
    r"(?:（对应宫格第\d+(?:[–\-]\d+)?格）|对应宫格第\d+(?:[–\-]\d+)?格[，,])[ \t]*",
    re.MULTILINE,
)
_TIMELINE_LINE_PREFIX_RE = re.compile(r"^(\[\d+(?:\.\d+)?-\d+(?:\.\d+)?s\])[ \t]*", re.MULTILINE)
_TIMELINE_CUT_LINE_RE = re.compile(r"^\[\d+(?:\.\d+)?-\d+(?:\.\d+)?s\]\s*(.+)$", re.MULTILINE)

GRID_LAYOUT_LABELS: dict[str, str] = {
    "2x2": "2×2",
    "2x3": "2×3",
    "3x3": "3×3",
}
_GRID_REF_KIND_LABELS: dict[str, str] = {
    "character": "角色",
    "scene": "场景",
    "prop": "道具",
    "image": "参考图",
}


def choose_grid_layout(cut_count: int) -> tuple[int, int, str]:
    """根据镜头数选择零黑块标准网格：(rows, cols, layout_key)。"""
    if cut_count <= 4:
        return 2, 2, "2x2"
    if cut_count <= 6:
        return 2, 3, "2x3"
    return 3, 3, "3x3"


def allocate_cut_cells(
    cuts: list[dict[str, Any]],
) -> tuple[tuple[int, int, str], list[dict[str, Any]], list[dict[str, Any]]]:
    """
    确定性地把片段镜头分配到 2x2 / 2x3 / 3x3 网格中，保证每一格都有画面（零黑块）。
    返回: ((rows, cols, layout), cell_plan, cell_mapping)
    """
    normalized_cuts: list[dict[str, Any]] = []
    for pos, raw in enumerate(cuts, 1):
        if not isinstance(raw, dict):
            continue
        cut_index = int(raw.get("index") or pos)
        seconds = max(0.5, float(raw.get("seconds") or 3.0))
        normalized_cuts.append(
            {
                "index": cut_index,
                "seconds": seconds,
                "shotSize": str(raw.get("shotSize") or "中景"),
                "camera": str(raw.get("camera") or "固定镜头"),
                "framePrompt": str(raw.get("framePrompt") or "").strip(),
            }
        )
    if not normalized_cuts:
        normalized_cuts = [
            {
                "index": 1,
                "seconds": 4.0,
                "shotSize": "中景",
                "camera": "固定镜头",
                "framePrompt": "",
            }
        ]

    rows, cols, layout = choose_grid_layout(len(normalized_cuts))
    total_cells = rows * cols

    counts: list[int] = [1] * len(normalized_cuts)
    if len(normalized_cuts) <= total_cells:
        extra = total_cells - len(normalized_cuts)
        for _ in range(extra):
            best_idx = max(
                range(len(normalized_cuts)),
                key=lambda i: (normalized_cuts[i]["seconds"] / counts[i], -i),
            )
            counts[best_idx] += 1
        selected_indices = list(range(len(normalized_cuts)))
    else:
        # 超过 9 镜时均匀抽选 9 个关键镜（必含首尾镜）
        n = len(normalized_cuts)
        selected_indices = sorted(
            {round(i * (n - 1) / (total_cells - 1)) for i in range(total_cells)}
        )
        while len(selected_indices) < total_cells:
            for cand in range(n):
                if cand not in selected_indices:
                    selected_indices.append(cand)
                    if len(selected_indices) == total_cells:
                        break
        selected_indices.sort()
        counts = [1 if i in selected_indices else 0 for i in range(n)]

    cell_plan: list[dict[str, Any]] = []
    cell_mapping: list[dict[str, Any]] = []
    cell_no = 0
    for idx, cut in enumerate(normalized_cuts):
        k = counts[idx]
        if k <= 0:
            continue
        assigned: list[int] = []
        for sub in range(k):
            cell_no += 1
            assigned.append(cell_no)
            row_num = (cell_no - 1) // cols + 1
            col_num = (cell_no - 1) % cols + 1
            if k == 1:
                phase = "主关键帧"
            elif k == 2:
                phase = "起势帧" if sub == 0 else "落幅帧"
            elif sub == 0:
                phase = "起势帧"
            elif sub == k - 1:
                phase = "落幅帧"
            else:
                phase = f"中段过渡帧{sub}"
            cell_plan.append(
                {
                    "cellIndex": cell_no,
                    "row": row_num,
                    "col": col_num,
                    "cutIndex": cut["index"],
                    "phase": phase,
                    "shotSize": cut["shotSize"],
                    "camera": cut["camera"],
                    "framePrompt": cut["framePrompt"],
                }
            )
        cell_mapping.append({"cutIndex": cut["index"], "cells": assigned})

    return (rows, cols, layout), cell_plan, cell_mapping


def _format_cell_range(cells: list[int]) -> str:
    if len(cells) == 1:
        return f"第{cells[0]}格"
    return f"第{cells[0]}–{cells[-1]}格"


def format_cell_mapping_text(cell_mapping: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for entry in cell_mapping:
        cut_index = int(entry.get("cutIndex") or 0)
        cells = sorted(int(c) for c in (entry.get("cells") or []) if int(c) > 0)
        if cut_index <= 0 or not cells:
            continue
        parts.append(f"第{cut_index}镜对应{_format_cell_range(cells)}")
    return "，".join(parts)


def remove_storyboard_grid_prompt(prompt_text: str) -> str:
    """无损剥离顶部宫格参考声明行、时间轴行内宫格格位标注及历史【分镜宫格驱动】区块。"""
    cleaned = _GRID_HEADER_LINE_RE.sub("", prompt_text or "")
    cleaned = _GRID_BLOCK_RE.sub("", cleaned)
    cleaned = _INLINE_GRID_BADGE_RE.sub(r"\1 ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def upsert_storyboard_grid_prompt(
    prompt_text: str,
    *,
    slot_index: int,
    grid_layout: str,
    cell_mapping: list[dict[str, Any]],
) -> str:
    """在顶部写入从左到右、从上到下声明，并在分镜时间轴行内就近标注对应格位（无 =、无【】）。"""
    base = remove_storyboard_grid_prompt(prompt_text)
    layout_label = GRID_LAYOUT_LABELS.get(grid_layout, grid_layout.replace("x", "×"))
    total_cells = max(
        (max(entry.get("cells") or [0]) for entry in cell_mapping),
        default=9 if grid_layout == "3x3" else (6 if grid_layout == "2x3" else 4),
    )

    mapping_by_cut: dict[int, list[int]] = {}
    for entry in cell_mapping:
        cut_index = int(entry.get("cutIndex") or 0)
        cells = sorted(int(c) for c in (entry.get("cells") or []) if int(c) > 0)
        if cut_index > 0 and cells:
            mapping_by_cut[cut_index] = cells

    timeline_matches = list(_TIMELINE_LINE_PREFIX_RE.finditer(base))
    can_annotate_timeline = bool(
        timeline_matches
        and mapping_by_cut
        and all(1 <= cut_idx <= len(timeline_matches) for cut_idx in mapping_by_cut)
    )

    if can_annotate_timeline:
        chunks: list[str] = []
        cursor = 0
        for idx, match in enumerate(timeline_matches, 1):
            chunks.append(base[cursor : match.start()])
            cells = mapping_by_cut.get(idx)
            if cells:
                chunks.append(f"{match.group(1)} 对应宫格{_format_cell_range(cells)}，")
            else:
                chunks.append(match.group(0))
            cursor = match.end()
        chunks.append(base[cursor:])
        base = "".join(chunks)
        header_line = (
            f"分镜构图参考：@[图片{slot_index}]（{layout_label} 无字分镜宫格，"
            f"严格按从左到右、从上到下依次为第1格至第{total_cells}格，严禁跳格或颠倒顺序；"
            "仅输出单画幅全屏连续画面，严禁分屏、黑边或画中画）"
        )
    else:
        mapping_text = format_cell_mapping_text(cell_mapping)
        mapping_clause = f"：{mapping_text}" if mapping_text else ""
        header_line = (
            f"分镜构图参考：@[图片{slot_index}]（{layout_label} 无字分镜宫格，"
            f"严格按从左到右、从上到下依次为第1格至第{total_cells}格{mapping_clause}，严禁跳格或颠倒顺序；"
            "仅输出单画幅全屏连续画面，严禁分屏、黑边或画中画）"
        )

    lines = base.splitlines() if base else []
    header_end = 0
    for idx, line in enumerate(lines):
        if _TOP_REF_HEADER_LINE_RE.match(line.strip()):
            header_end = idx + 1
        elif header_end > 0:
            break

    if header_end > 0:
        lines.insert(header_end, header_line)
    else:
        lines = [header_line, "", *lines] if lines else [header_line]
    merged = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", merged).strip()


class GridCellPrompt(Record):
    cellIndex: int
    visualPrompt: Text


class KeyframeGridPlan(Record):
    cells: Annotated[list[GridCellPrompt], Field(min_length=4, max_length=9)]


@dataclass(frozen=True)
class KeyframeGridContext:
    expected_cells: tuple[int, ...]
    forbidden_names: tuple[str, ...]
    valid_slots: tuple[int, ...] = ()


def _verify_grid_plan(
    ctx: RunContext[KeyframeGridContext], plan: KeyframeGridPlan
) -> KeyframeGridPlan:
    got = [cell.cellIndex for cell in plan.cells]
    want = list(ctx.deps.expected_cells)
    if sorted(got) != want or len(set(got)) != len(got):
        msg = f"cells 的 cellIndex 必须与 cellPlan 一一对应：{want}"
        record_gate("plan-keyframe-grid", False, [msg])
        raise ModelRetry(msg)
    valid_slots = set(ctx.deps.valid_slots)
    for cell in plan.cells:
        bad = _GRID_POLLUTION_RE.search(cell.visualPrompt)
        if bad:
            msg = f"第 {cell.cellIndex} 格画面描述里包含禁止词或协议标记「{bad.group(0)}」，请删掉。"
            record_gate("plan-keyframe-grid", False, [msg])
            raise ModelRetry(msg)
        for match in _IMAGE_SLOT_TOKEN_RE.finditer(cell.visualPrompt):
            slot_num = int(match.group(1))
            if slot_num not in valid_slots:
                if valid_slots:
                    allowed = "、".join(f"@[图片{s}]" for s in sorted(valid_slots))
                    msg = (
                        f"第 {cell.cellIndex} 格引用了不存在的 @[图片{slot_num}]，"
                        f"当前仅允许：{allowed}。"
                    )
                else:
                    msg = (
                        f"第 {cell.cellIndex} 格引用了 @[图片{slot_num}]，"
                        "但当前没有可用参考图，请改用纯文字描述。"
                    )
                record_gate("plan-keyframe-grid", False, [msg])
                raise ModelRetry(msg)
        for name in ctx.deps.forbidden_names:
            if name and name in cell.visualPrompt:
                msg = (
                    f"第 {cell.cellIndex} 格画面描述里出现了角色名「{name}」，"
                    "请改用对应 @[图片N] 或外观特征描述。"
                )
                record_gate("plan-keyframe-grid", False, [msg])
                raise ModelRetry(msg)
    record_gate("plan-keyframe-grid", True)
    return plan


def compose_grid_image_prompt(
    *,
    ratio: str = "",
    visual_style: str,
    world_summary: str = "",
    rows: int,
    cols: int,
    cells: list[GridCellPrompt],
    reference_assets: Sequence[dict[str, Any]] | None = None,
) -> str:
    _ = ratio, world_summary
    total = rows * cols
    style = (visual_style or "").strip() or "电影写实"
    ordered = sorted(cells, key=lambda c: c.cellIndex)

    lines: list[str] = []
    if reference_assets:
        ref_entries: list[tuple[int, str]] = []
        seen_slots: set[int] = set()
        for item in reference_assets:
            slot = int(item.get("slot") or 0)
            if slot <= 0 or slot in seen_slots:
                continue
            seen_slots.add(slot)
            kind_label = _GRID_REF_KIND_LABELS.get(str(item.get("kind") or "image"), "参考图")
            ref_entries.append((slot, f"@[图片{slot}]（{kind_label}）"))
        if ref_entries:
            ref_entries.sort(key=lambda pair: pair[0])
            lines.append(f"参考图：{'、'.join(token for _, token in ref_entries)}。")

    lines.append(
        f"{rows}×{cols} 等分电影分镜宫格图（共 {total} 格，无缝满铺，无边框、无留白、无黑块），"
        f"风格为{style}，全图画风、色调与光影统一，人物外观、场景与道具严格以对应参考图为准。"
    )
    lines.append("")
    for cell in ordered:
        r = (cell.cellIndex - 1) // cols + 1
        c = (cell.cellIndex - 1) % cols + 1
        lines.append(f"第{r}行第{c}格：{cell.visualPrompt.strip().rstrip('。')}。")
    lines.append("")
    lines.append("画面纯视觉呈现，不出现任何文字、数字、编号、字幕或水印。")
    return "\n".join(lines)


def _extract_shot_excerpts_from_prompt(clip_prompt: str) -> dict[int, str]:
    excerpts: dict[int, str] = {}
    text = remove_storyboard_grid_prompt(clip_prompt or "")
    timeline_matches = _TIMELINE_CUT_LINE_RE.findall(text)
    if timeline_matches:
        for idx, line_body in enumerate(timeline_matches, 1):
            cleaned = re.sub(r"<[^>]+>\s*$", "", line_body.strip()).strip()
            cleaned = re.sub(
                r"(?:无台词[。.]?|(?:@\[[^\]]+\]|画外音|[^。；:：{}]+)[：:]\s*\{[^}]*\}(?:；\s*(?:@\[[^\]]+\]|画外音|[^。；:：{}]+)[：:]\s*\{[^}]*\})*)\s*$",
                "",
                cleaned,
            ).strip()
            if cleaned:
                excerpts[idx] = cleaned
        return excerpts

    blocks = re.split(r"【镜头(\d+)(?:｜[^】]+)?】", text)
    for i in range(1, len(blocks) - 1, 2):
        cut_idx = int(blocks[i])
        body = blocks[i + 1]
        m = re.search(r"画面[：:]\s*([^\n]+)", body)
        if m:
            excerpts[cut_idx] = m.group(1).strip()
    return excerpts


@dataclass(frozen=True)
class PlannedKeyframeGrid:
    grid_layout: str
    rows: int
    cols: int
    cell_mapping: list[dict[str, Any]]
    image_prompt: str


def _oss_llm_thumb_url(raw_url: str) -> str:
    cleaned = (raw_url or "").strip()
    if not _is_http_image_url(cleaned):
        return cleaned
    parsed = urlsplit(cleaned)
    host = (parsed.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return cleaned
    is_oss = (
        host == "image.nodepass.net"
        or host.endswith(".aliyuncs.com")
        or parsed.path.startswith("/framedrama/")
    )
    if not is_oss or parsed.path.lower().endswith((".svg", ".gif")):
        return cleaned
    query_keys = parse_qs(parsed.query, keep_blank_values=True)
    if any(k in query_keys for k in _OSS_SKIP_QUERY_KEYS):
        return cleaned
    base = cleaned.split("#", 1)[0]
    sep = "&" if parsed.query else "?"
    return f"{base}{sep}x-oss-process={_OSS_LLM_THUMB_PROCESS}"


def _build_grid_multimodal_input(
    payload_json: str,
    reference_visuals: Sequence[tuple[str, str]] | None,
) -> str | list[UserContent]:
    if not reference_visuals:
        return payload_json
    entries: list[tuple[str, str]] = []
    seen_urls: set[str] = set()
    for raw_label, raw_url in reference_visuals:
        url = (raw_url or "").strip()
        if not _is_http_image_url(url) or url in seen_urls:
            continue
        seen_urls.add(url)
        label = (raw_label or "参考图").strip()
        entries.append((label, _oss_llm_thumb_url(url)))
        if len(entries) >= _MAX_GRID_PLAN_VISUALS:
            break
    if not entries:
        return payload_json

    parts: list[UserContent] = [
        payload_json,
        "以下为本片段实际使用的参考图（与 referenceAssets 对应）。请以实图为最高视觉权威："
        "人物真实发型与穿着、场景门窗左右方位与光影方向、道具形态与材质必须 100% 忠实于实图：",
    ]
    for label, thumb_url in entries:
        parts.append(f"参考图（{label}）：")
        parts.append(ImageUrl(url=thumb_url))
    return parts


async def plan_keyframe_grid(
    model: Model,
    *,
    cuts: list[dict[str, Any]],
    blocking: str,
    clip_prompt: str,
    ratio: str,
    visual_style: str,
    world_summary: str,
    reference_assets: list[dict[str, Any]],
    forbidden_names: tuple[str, ...],
    reference_visuals: Sequence[tuple[str, str]] | None = None,
    usage: RunUsage | None = None,
) -> PlannedKeyframeGrid:
    (rows, cols, layout), cell_plan, cell_mapping = allocate_cut_cells(cuts)
    shot_excerpts = _extract_shot_excerpts_from_prompt(clip_prompt)
    enriched_plan = [
        {
            **cell,
            **(
                {"shotExcerpt": shot_excerpts[cell["cutIndex"]]}
                if cell["cutIndex"] in shot_excerpts
                else {}
            ),
        }
        for cell in cell_plan
    ]
    payload: dict[str, Any] = {
        "ratio": ratio,
        "visualStyle": visual_style,
        "world": world_summary,
        "blocking": blocking,
        "grid": {
            "layout": layout,
            "rows": rows,
            "cols": cols,
            "totalCells": rows * cols,
        },
        "referenceAssets": reference_assets,
        "cellPlan": enriched_plan,
    }

    agent = Agent(
        model,
        deps_type=KeyframeGridContext,
        output_type=PromptedOutput(KeyframeGridPlan),
        instructions=skill_instructions("plan-keyframe-grid"),
        model_settings=MODEL_SETTINGS,
        retries=3,
    )
    agent.output_validator(_verify_grid_plan)
    payload_json = prompt(payload)
    user_input = _build_grid_multimodal_input(payload_json, reference_visuals)
    valid_slots = tuple(
        sorted(
            {
                int(item.get("slot") or 0)
                for item in reference_assets
                if int(item.get("slot") or 0) > 0
            }
        )
    )
    result, _, _ = await _run_agent_with_visual_fallback(
        agent,
        user_input,
        text_fallback=payload_json,
        deps=KeyframeGridContext(
            expected_cells=tuple(range(1, rows * cols + 1)),
            forbidden_names=forbidden_names,
            valid_slots=valid_slots,
        ),
        usage=usage,
    )
    image_prompt = compose_grid_image_prompt(
        ratio=ratio,
        visual_style=visual_style,
        world_summary=world_summary,
        rows=rows,
        cols=cols,
        cells=result.output.cells,
        reference_assets=reference_assets,
    )
    return PlannedKeyframeGrid(
        grid_layout=layout,
        rows=rows,
        cols=cols,
        cell_mapping=cell_mapping,
        image_prompt=image_prompt,
    )
