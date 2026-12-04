import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

import structlog
from pydantic import Field
from pydantic_ai import Agent, ImageUrl, ModelRetry, PromptedOutput, RunContext, RunUsage, UserContent
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, UserPromptPart
from pydantic_ai.models import Model

from app.modules.llm_engine.gates import record_gate
from app.modules.llm_engine.provider import MODEL_SETTINGS, SHARED_USAGE_LIMITS
from app.modules.llm_engine.schema import (
    Asset,
    AssetResult,
    Beat,
    Episode,
    EpisodeStoryboard,
    Record,
    Scene,
    ScriptResult,
    ShotSize,
    StoryboardAssetRef,
    StoryboardClip,
    StoryboardCut,
    StoryboardReference,
    StoryboardResult,
    Text,
    World,
)
from app.modules.llm_engine.script_gen import ProgressCallback, _notify, prompt, skill_instructions
from app.modules.llm_engine.text_quality import detect_world_taboos, normalize_zh_punctuation
from app.modules.llm_engine.timing import beat_seconds
from app.modules.media.scene_view_cropper import SCENE_VIEW_KEYS, SCENE_VIEW_LABELS

logger = structlog.get_logger(__name__)

MIN_CUT_SECONDS = 2.0
MAX_CUT_SECONDS = 5.0
CUT_LENGTH_LIMIT = MAX_CUT_SECONDS + 1.0
MIN_SEGMENT_SECONDS = 5
MIN_SUBSCENE_SECONDS = 4.5
MAX_SCENES_PER_SEGMENT = 2
MAX_REFS_15S = 8
MAX_REFS_30S = 20
DESIGN_BATCH_SEGMENTS = 4
MAX_VISUAL_REF_IMAGES = 16
BatchReadyCallback = Callable[[int, int, list[StoryboardClip], dict], Awaitable[None]]

_KIND_ZH: dict[str, str] = {
    "character": "角色",
    "scene": "场景",
    "prop": "道具",
}
_VISUAL_PRIORITY: dict[str, int] = {
    "scene": 0,
    "character": 1,
    "prop": 2,
}
_VISION_FALLBACK_KEYWORDS = (
    "image",
    "vision",
    "multimodal",
    "media",
    "url",
    "图片",
    "视觉",
    "不支持",
)


def _is_http_image_url(url: str) -> bool:
    return url.strip().startswith(("http://", "https://"))


def _select_visual_entries(
    candidates: Sequence[tuple[str, str, str, str]],
    *,
    already_sent: set[tuple[str, str]] | None = None,
    limit: int = MAX_VISUAL_REF_IMAGES,
) -> list[tuple[str, str, str]]:
    ordered = sorted(
        enumerate(candidates),
        key=lambda item: (_VISUAL_PRIORITY.get(item[1][1], 3), item[0]),
    )
    selected: list[tuple[str, str, str]] = []
    seen_local: set[tuple[str, str]] = set()
    for _, (key_id, _kind, label, raw_url) in ordered:
        url = (raw_url or "").strip()
        if not _is_http_image_url(url):
            continue
        pair = (key_id, url)
        if pair in seen_local or (already_sent is not None and pair in already_sent):
            continue
        seen_local.add(pair)
        selected.append((key_id, label, url))
        if len(selected) >= limit:
            break
    return selected


def _build_multimodal_user_input(
    payload_json: str,
    visual_entries: Sequence[tuple[str, str, str]],
) -> str | list[UserContent]:
    if not visual_entries:
        return payload_json
    parts: list[UserContent] = [
        payload_json,
        "以下为本批涉及资产的实际参考图（与资产编号一一对应）。请以实图为最高视觉权威："
        "场景的左右空间布局、门窗陈设、材质与主光源方向必须 100% 忠实于对应场景实图，"
        "严禁编造实图中不存在的物件或颠倒左右；角色的穿衣结构与配饰、道具的真实形态也以对应实图为准。",
    ]
    for _key_id, label, url in visual_entries:
        parts.append(f"参考图 {label}：")
        parts.append(ImageUrl(url=url))
    return parts


async def _run_agent_with_visual_fallback(
    agent: Agent[Any, Any],
    user_input: str | list[UserContent],
    *,
    text_fallback: str,
    deps: Any,
    message_history: Sequence[ModelMessage] | None = None,
    usage: RunUsage | None = None,
) -> tuple[Any, str | list[UserContent], bool]:
    try:
        result = await agent.run(
            user_input,
            deps=deps,
            message_history=message_history,
            usage=usage,
            usage_limits=SHARED_USAGE_LIMITS,
        )
        return result, user_input, False
    except ModelHTTPError as exc:
        body_text = str(getattr(exc, "body", "") or exc).lower()
        is_vision_reject = (
            isinstance(user_input, list)
            and exc.status_code in (400, 422)
            and any(keyword in body_text for keyword in _VISION_FALLBACK_KEYWORDS)
        )
        if not is_vision_reject:
            raise
        logger.warning(
            "storyboard_multimodal_fallback_to_text",
            status_code=exc.status_code,
            detail=body_text[:200],
        )
        result = await agent.run(
            text_fallback,
            deps=deps,
            message_history=message_history,
            usage=usage,
            usage_limits=SHARED_USAGE_LIMITS,
        )
        return result, text_fallback, True

CameraMove = Literal["固定镜头", "缓慢推镜", "快速推镜", "缓慢拉镜", "平稳横移", "跟拍", "摇镜", "手持跟随"]

CONSTRAINTS = (
    "全程无字幕、无屏幕文字",
    "人物外观与服装全程一致，禁止出现重复分身",
)
_CLAUSE = re.compile(r"[；;。]")
_NEGATION = re.compile(r"(无|没有|禁)")
_SHOT_TIME_POLLUTION = re.compile(
    r"(?:\d+(?:\.\d+)?\s*[—–\-~～]\s*\d+(?:\.\d+)?\s*(?:秒|s\b)|第\s*\d+(?:\.\d+)?\s*秒|\b\d{1,2}:\d{2}(?:\.\d+)?\b)",
    re.IGNORECASE,
)
_SHOT_PROTOCOL_POLLUTION = re.compile(
    r"(?:@\[?图片\d+\]?|<Picture\s*\d+>|【镜头\s*\d*】|\[Shot\s*\d+\])",
    re.IGNORECASE,
)
SeamType = Literal["opening", "same_scene_continuous", "same_scene_time_jump", "scene_cut"]

_CROSS_CLIP_REF_POLLUTION = re.compile(
    r"(?:承接上[一段镜场幕]|紧接上[一段镜场幕]|延续上[一段镜场幕]|衔接上[一段镜场幕]|接续上[一段镜场幕]|"
    r"承接前[一段镜场幕]|紧接前[一段镜场幕]|延续前[一段镜场幕]|"
    r"上一段|前一段|上一镜|前一镜|上一场|前一场|刚才|此前|先前|原本所在)"
)
_SHOT_CROSS_CLIP_META_RE = re.compile(
    r"(?:承接上[一段镜场幕]|紧接上[一段镜场幕]|延续上[一段镜场幕]|衔接上[一段镜场幕]|接续上[一段镜场幕]|"
    r"承接前[一段镜场幕]|紧接前[一段镜场幕]|延续前[一段镜场幕]|衔接前[一段镜场幕]|"
    r"上一段|前一段|上一片段|前一片段|上一镜|前一镜|上一场|前一场)"
)
_TIME_JUMP_CUE_RE = re.compile(
    r"(?:次日|翌日|隔日|第二天|次晨|翌晨|当晚|次夜|隔夜|"
    r"[\d一二两三四五六七八九十半几数多]+(?:分钟|小时|个?时辰|天|日|周|个?月|年)(?:之)?后|"
    r"一炷香后|良久后|许久后|许久之后|片刻后|天色已暗|夜幕降临|入夜后|深夜时分|天亮后|黎明时分|破晓时分|"
    r"转眼间|转眼已|不知过了多久|"
    r"\b(?:next\s+(?:day|morning|night)|(?:hours?|days?|weeks?|months?|years?)\s+later)\b)",
    re.IGNORECASE,
)
_NEGATED_NIGHT_LIGHT_RE = re.compile(
    r"(?:无|没有|未点|熄灭|不见)(?:灯火|烛火|灯光|火光|霓虹|路灯)"
)
_DAY_LIGHTING_RE = re.compile(
    r"(?:日间|白天|清晨|晨光|正午|午后|天光|日光|阳光|烈日|雪光|晴空|"
    r"\b(?:morning|daylight|sunlight|daytime|noon|afternoon)\b)",
    re.IGNORECASE,
)
_DUSK_LIGHTING_RE = re.compile(
    r"(?:黄昏|傍晚|夕阳|晚霞|暮色|残阳|\b(?:dusk|twilight|sunset|evening|golden\s+hour)\b)",
    re.IGNORECASE,
)
_NIGHT_LIGHTING_RE = re.compile(
    r"(?:夜间|夜晚|深夜|入夜|夜色|月光|夜幕|子夜|午夜|烛火|灯火|霓虹|路灯|夜灯|星光|星空|"
    r"\b(?:night|midnight|moonlight|neon|streetlight)\b)",
    re.IGNORECASE,
)
_EMPTY_SFX_RE = re.compile(r"^(?:无|无音效|没有|暂无|空白|none|null|n/?a|-+|—+)$", re.IGNORECASE)
_SLOT_TOKEN_RE = re.compile(r"@\[图片(\d+)\]")
_REVERSE_LOCOMOTION_RE = re.compile(
    r"(?:走[向进出到回近开]|跑[向进出到回开]|奔[向赴跑]|冲[向进出到]|迈步|移步|上前|后退|退[至到向回]|行至|"
    r"起身|站起|坐下|上车|下车|跃[起向入]|飞身|转身|推门|拉开门|进门|出门|踏入|离开|跨出|跨入|"
    r"\b(?:walk(?:s|ing)?|run(?:s|ning)?|step(?:s|ping)?|leave(?:s|ing)?|enter(?:s|ing)?|stand\s+up|turn\s+around)\b)",
    re.IGNORECASE,
)
_TIMELINE_CUT_LINE_RE = re.compile(r"^\[\d+-\d+s\]\s+.+$")
_TIMELINE_TRANSITION_POLLUTION = re.compile(
    r"(?:随后|紧接着|接着|然后|片刻后|一会儿后|不久后|转眼|上课后|下课后|散场后|之后(?:又|再)?)"
)
_STATIC_LAYOUT_ACTION_POLLUTION = re.compile(
    r"(?:起身|转身(?:离开|走向|走出|走进|离去)|回到|走回|跑回|走出|走进|跑出|跑进|冲出|冲进|"
    r"推门进来|推门进入|推门走出|从.{0,8}离开|离开(?:教室|房间|现场|画面)|领.{0,10}(?:进来|进入|走出)|"
    r"缓慢移动|快步走|迈步走)"
)
_LEGACY_CROSS_CLIP_PREFIX = re.compile(r"^(?:承接|紧接|延续|衔接)上[一段镜场幕][：:，,\s]*")
_LAZY_FILLER_SHOT_RE = re.compile(r"(?:原地发呆|静止不动|毫无变化|空等几秒|画面定格不动)")
_GENERIC_PERSON_RE = re.compile(
    r"(?:男人|女人|男子|女子|男性|女性|中年男|中年女|年轻男|年轻女|老人|老汉|老妇|老头|老太太|老奶奶)"
)
_UNCAST_EXTRA_PREFIX_RE = re.compile(
    r"(?:陌生|路过|围观|过路|旁观|无名|一群|几[名个位]|数[名个位]|多[名个位]|"
    r"[两三四五六七八九十][名个位]|背景[里中]的|远处[的]?)(?:[\u4e00-\u9fff]{0,3})$"
)
_GROUP_LABEL_BY_KIND: tuple[tuple[str, str], ...] = (
    ("character", "角色外观参考"),
    ("scene", "场景环境参考"),
    ("prop", "关键道具参考"),
    ("other", "参考素材"),
    ("video", "参考视频"),
    ("audio", "参考音频"),
)


def _find_generic_person_ref(
    text: str,
    bound_names: Sequence[str],
    *,
    allowed_source_text: str = "",
) -> str | None:
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    for name in sorted({n.strip() for n in bound_names if n and n.strip()}, key=len, reverse=True):
        cleaned = cleaned.replace(name, " ")
    for match in _GENERIC_PERSON_RE.finditer(cleaned):
        word = match.group(0)
        if allowed_source_text and word in allowed_source_text:
            continue
        prefix = cleaned[max(0, match.start() - 8) : match.start()]
        if _UNCAST_EXTRA_PREFIX_RE.search(prefix):
            continue
        return word
    return None


def _render_spatial_composition(scene_layout: str) -> str:
    layout = scene_layout.strip().rstrip("。；; ")
    if not layout:
        return ""
    if layout.endswith((".", "!", "?", "！", "？")):
        return layout
    return f"{layout}。"


def _extract_scene_layout_anchor(raw_blocking: str) -> str:
    cleaned = _LEGACY_CROSS_CLIP_PREFIX.sub("", (raw_blocking or "").strip()).strip()
    if not cleaned:
        return ""
    first_sentence = cleaned.split("。", 1)[0].strip().rstrip("；; ")
    return first_sentence


def _resolve_slot_tokens_to_names(text: str, references: Sequence[dict] | None) -> str:
    """将邻段提示词中的 @[图片N] 还原为真实资产名，避免跨段槽位编号错位。"""
    if not text or not references:
        return text
    index_to_name: dict[str, str] = {}
    for pos, ref in enumerate(references, 1):
        if not isinstance(ref, dict):
            continue
        idx = str(ref.get("index") or pos)
        raw_name = str(ref.get("name") or "").strip()
        if not raw_name:
            continue
        # 去掉多视角后缀（如 "荒寺大殿 · 反打视角" -> "荒寺大殿"）
        clean_name = raw_name.split(" · ", 1)[0].strip()
        if clean_name:
            index_to_name[idx] = clean_name
    if not index_to_name:
        return text
    return _SLOT_TOKEN_RE.sub(
        lambda m: index_to_name.get(m.group(1), m.group(0)),
        text,
    )


def extract_prompt_boundary_cuts(
    prompt_text: str,
    references: Sequence[dict] | None = None,
) -> dict[str, str]:
    """从分镜提示词的「分镜时间轴：」中精确解析首镜与末镜原文，兼容手改提示词与存量旧数据。"""
    lines = [line.strip() for line in (prompt_text or "").splitlines() if line.strip()]
    cut_lines = [line for line in lines if _TIMELINE_CUT_LINE_RE.match(line)]
    if cut_lines:
        return {
            "firstCut": _clip_text(_resolve_slot_tokens_to_names(cut_lines[0], references), 260),
            "lastCut": _clip_text(_resolve_slot_tokens_to_names(cut_lines[-1], references), 260),
        }
    compact = _resolve_slot_tokens_to_names(" ".join(lines), references)
    if not compact:
        return {"firstCut": "", "lastCut": ""}
    return {
        "firstCut": _clip_text(compact, 220),
        "lastCut": _clip_text(compact[-220:], 220),
    }


def extract_clip_scene_codes(references: Sequence[dict] | None) -> list[str]:
    """按参考顺序提取片段引用的去重场景编号（如 ['S01', 'S02']）。"""
    codes: list[str] = []
    for ref in references or ():
        if not isinstance(ref, dict):
            continue
        if ref.get("kind") != "scene":
            continue
        code = str(ref.get("assetCode") or ref.get("assetId") or "").strip()
        if code and code not in codes:
            codes.append(code)
    return codes


def _lighting_time_period(lighting: str) -> str:
    cleaned = _NEGATED_NIGHT_LIGHT_RE.sub("", (lighting or "").strip())
    if not cleaned:
        return ""
    if _NIGHT_LIGHTING_RE.search(cleaned):
        return "night"
    if _DUSK_LIGHTING_RE.search(cleaned):
        return "dusk"
    if _DAY_LIGHTING_RE.search(cleaned):
        return "day"
    return ""


def _cut_has_locomotion(cut: "Cut") -> bool:
    for beat in cut.beats:
        if beat.action and _REVERSE_LOCOMOTION_RE.search(beat.action):
            return True
    return False


def _validate_static_spatial_fields(
    scene_layout: str,
    *,
    prefix: str = "",
) -> str | None:
    fields: list[tuple[str, str]] = [("sceneLayout", scene_layout)]
    for field_name, value in fields:
        bad_cross = _CROSS_CLIP_REF_POLLUTION.search(value)
        if bad_cross:
            return (
                f"{prefix}{field_name} 中出现了跨段指代「{bad_cross.group(0)}」。"
                "视频模型看不到上一段画面，请改写为 100% 独立自洽的当前静态空间描述。"
            )
        bad_timeline = _TIMELINE_TRANSITION_POLLUTION.search(value)
        if bad_timeline:
            return (
                f"{prefix}{field_name} 中出现了时间推进词「{bad_timeline.group(0)}」。"
                "场景空间锚点只写固定物理空间与主光源方向，时间推移请写进各镜头的 shot。"
            )
        bad_action = _STATIC_LAYOUT_ACTION_POLLUTION.search(value)
        if bad_action:
            return (
                f"{prefix}{field_name} 中出现了动态走位/动作「{bad_action.group(0)}」。"
                "这里只写静态场景格局与主光方向，人物站位与移动动作一律写进各镜头的 shot。"
            )
        bad_time = _SHOT_TIME_POLLUTION.search(value)
        if bad_time:
            return f"{prefix}{field_name} 中出现了时间/秒数「{bad_time.group(0)}」，请删掉。"
        bad_proto = _SHOT_PROTOCOL_POLLUTION.search(value)
        if bad_proto:
            return f"{prefix}{field_name} 中出现了协议标记「{bad_proto.group(0)}」，请删掉。"
    return None


@dataclass(frozen=True)
class Cut:
    index: int
    beats: tuple[Beat, ...]
    seconds: float
    beat_range: tuple[int, int]
    visual_beat: str = ""
    scene_id: str = ""
    scene_entry_index: int = 0


@dataclass(frozen=True)
class Segment:
    index: int
    scene: Scene
    cuts: tuple[Cut, ...]
    seconds: float
    beat_range: tuple[int, int]
    scenes: tuple[Scene, ...] = ()
    incoming_seam: SeamType = "opening"

    @property
    def all_scenes(self) -> tuple[Scene, ...]:
        return self.scenes if self.scenes else (self.scene,)

    @property
    def ending_scene(self) -> Scene:
        return self.all_scenes[-1]

    @property
    def distinct_scene_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(s.sceneId for s in self.all_scenes))


@dataclass(frozen=True)
class _ExpandedSlot:
    asset_id: str
    kind: Literal["character", "scene", "prop"]
    view_key: str | None = None
    view_label: str | None = None
    media_url: str | None = None


@dataclass(frozen=True)
class DesignContext:
    expected: dict[int, tuple[int, ...]]
    available: dict[int, frozenset[str]]
    forbidden_names: tuple[str, ...]
    root_by_id: dict[str, str]
    kind_by_id: dict[str, Literal["character", "scene", "prop"]]
    episode: int = 0
    required_speakers: dict[int, tuple[str, ...]] = field(default_factory=dict)
    required_scenes: dict[int, tuple[str, ...]] = field(default_factory=dict)
    variants_by_parent: dict[str, tuple[str, ...]] = field(default_factory=dict)
    world: World | None = None
    visual_cut_indices: dict[int, frozenset[int]] = field(default_factory=dict)
    name_by_id: dict[str, str] = field(default_factory=dict)
    cut_source_texts: dict[tuple[int, int], str] = field(default_factory=dict)


def _clip_text(text: str, limit: int = 100) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)].rstrip() + "…"


def _strip_shot_time_pollution(shot: str) -> str:
    cleaned = _SHOT_TIME_POLLUTION.sub("", shot or "")
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    cleaned = re.sub(r"^[，,、；;：:\s]+", "", cleaned)
    cleaned = re.sub(r"([，,、；;：:])\1+", r"\1", cleaned)
    return cleaned.strip()


class CutDesign(Record):
    index: int
    shotSize: ShotSize
    camera: CameraMove
    lens: str = ""
    shot: Text
    sfx: str = ""
    framePrompt: Text
    sceneViewKey: Literal["front", "reverse", "left", "high"] | None = None


class SegmentDesign(Record):
    id: int
    references: Annotated[list[str], Field(default_factory=list, max_length=10)]
    sceneLayout: Text
    soundscape: str = ""
    music: str = ""
    cuts: list[CutDesign]

    @property
    def blocking(self) -> str:
        return _render_spatial_composition(self.sceneLayout)


class StoryboardDesign(Record):
    segments: list[SegmentDesign]


def _world_exclusions(world) -> list[str]:
    return [
        clause.strip().rstrip("。；;")
        for clause in _CLAUSE.split(world.baseline)
        if clause.strip() and _NEGATION.search(clause)
    ]


def _first_clause(text: str) -> str:
    return text.split("，")[0].split("。")[0].strip()


def _dialogue(
    cut: Cut,
    names: dict[str, str],
    *,
    slot_by_speaker_id: dict[str, int] | None = None,
) -> str:
    parts: list[str] = []
    for beat in cut.beats:
        if beat.line is None:
            continue
        emotion = _first_clause(beat.delivery or "")
        if beat.speaker == "VO":
            tag = f"画外音，{emotion}" if emotion else "画外音"
        else:
            speaker_id = beat.speaker or ""
            slot_num = slot_by_speaker_id.get(speaker_id) if slot_by_speaker_id else None
            name = f"@[图片{slot_num}]" if slot_num is not None else names.get(speaker_id, speaker_id)
            tag = f"{name} {emotion}" if emotion else name
        parts.append(f"{tag}：{{{beat.line}}}")
    return "；".join(parts) if parts else "无台词。"


def _asset_kind(
    asset_id: str, catalog: dict[str, Asset] | None = None
) -> Literal["character", "scene", "prop"]:
    if catalog and asset_id in catalog:
        return catalog[asset_id].kind
    kind = {"C": "character", "S": "scene", "P": "prop"}.get(asset_id[:1], "prop")
    return kind  # type: ignore[return-value]


def _root_id(asset_id: str, catalog: dict[str, Asset]) -> str:
    asset = catalog.get(asset_id)
    if asset and asset.parentId:
        return asset.parentId
    return asset_id


def _display_asset_name(
    asset_id: str, catalog: dict[str, Asset], outline_names: dict[str, str]
) -> str:
    asset = catalog.get(asset_id)
    root_id = _root_id(asset_id, catalog)
    base_name = outline_names.get(root_id) or (asset.name if asset else asset_id)
    label = (asset.variantLabel or "").strip() if asset else ""
    return f"{base_name}（{label}）" if label else base_name


def _cut_time_ranges(
    durations: list[float], total_seconds: int | None = None
) -> list[tuple[int, int]]:
    if not durations:
        return []
    raw_total = sum(max(0.1, float(d)) for d in durations)
    target_total = max(
        len(durations),
        int(round(total_seconds if total_seconds is not None else raw_total)),
    )
    scale = target_total / raw_total if raw_total > 0 else 1.0
    ranges: list[tuple[int, int]] = []
    elapsed = 0.0
    prev_end = 0
    count = len(durations)
    for idx, dur in enumerate(durations):
        elapsed += max(0.1, float(dur)) * scale
        if idx == count - 1:
            end = max(prev_end + 1, target_total)
        else:
            remaining = count - 1 - idx
            end = round(elapsed)
            end = max(prev_end + 1, min(target_total - remaining, end))
        ranges.append((prev_end, end))
        prev_end = end
    return ranges


def _reference_order(ids: list[str], catalog: dict[str, Asset] | None = None) -> list[str]:
    order = {"character": 0, "scene": 1, "prop": 2}
    return sorted(
        ids,
        key=lambda asset_id: (order.get(_asset_kind(asset_id, catalog), 3), ids.index(asset_id)),
    )


def _expand_and_cap_references(
    design_refs: Sequence[str],
    segment: Segment,
    catalog: dict[str, Asset],
    *,
    cap: int,
) -> list[_ExpandedSlot]:
    """Expand enabled scene multi-views and enforce fixed slot caps (15s<=8, 30s<=20)."""
    deduped = list(dict.fromkeys(design_refs))
    chars = [aid for aid in deduped if _asset_kind(aid, catalog) == "character"]
    raw_scenes = [aid for aid in deduped if _asset_kind(aid, catalog) == "scene"]
    props = [aid for aid in deduped if _asset_kind(aid, catalog) == "prop"]

    # Order scenes by appearance in segment
    seg_scene_order = list(segment.distinct_scene_ids)
    scenes = sorted(
        raw_scenes,
        key=lambda sid: (
            seg_scene_order.index(_root_id(sid, catalog))
            if _root_id(sid, catalog) in seg_scene_order
            else 99,
            raw_scenes.index(sid),
        ),
    )

    max_slots = MAX_REFS_15S if cap <= 15 else MAX_REFS_30S

    def _valid_views(scene_aid: str) -> dict[str, str]:
        asset = catalog.get(scene_aid)
        if asset is None or not asset.sceneViews:
            return {}
        return {
            vk: url.strip()
            for vk in SCENE_VIEW_KEYS
            for url in [asset.sceneViews.get(vk, "")]
            if isinstance(url, str) and _is_http_image_url(url)
        }

    scene_views_map = {sid: _valid_views(sid) for sid in scenes}

    # Priority selection pool:
    # 1. Characters -> 2. Scene front views -> 3. Primary scene reverse -> 4. Props -> 5. Other scene views
    selected_chars: list[str] = []
    selected_scene_views: dict[str, list[str]] = {sid: [] for sid in scenes}
    selected_props: list[str] = []
    used_count = 0

    for cid in chars:
        if used_count >= max_slots:
            break
        selected_chars.append(cid)
        used_count += 1

    for sid in scenes:
        if used_count >= max_slots:
            break
        selected_scene_views[sid].append("front")
        used_count += 1

    if scenes and used_count < max_slots:
        primary_sid = scenes[0]
        if "reverse" in scene_views_map.get(primary_sid, {}):
            selected_scene_views[primary_sid].append("reverse")
            used_count += 1

    for pid in props:
        if used_count >= max_slots:
            break
        selected_props.append(pid)
        used_count += 1

    for sid_idx, sid in enumerate(scenes):
        avail = scene_views_map.get(sid, {})
        for vk in SCENE_VIEW_KEYS:
            if sid_idx == 0 and vk == "reverse":
                continue
            if vk in avail and used_count < max_slots:
                selected_scene_views[sid].append(vk)
                used_count += 1

    slots: list[_ExpandedSlot] = []
    for cid in selected_chars:
        slots.append(_ExpandedSlot(asset_id=cid, kind="character"))
    for sid in scenes:
        chosen_views = selected_scene_views.get(sid, [])
        avail = scene_views_map.get(sid, {})
        has_multi = len(chosen_views) >= 2
        if "front" in chosen_views:
            slots.append(
                _ExpandedSlot(
                    asset_id=sid,
                    kind="scene",
                    view_key="front" if has_multi else None,
                    view_label=SCENE_VIEW_LABELS["front"] if has_multi else None,
                )
            )
        for vk in SCENE_VIEW_KEYS:
            if vk in chosen_views and vk in avail:
                slots.append(
                    _ExpandedSlot(
                        asset_id=sid,
                        kind="scene",
                        view_key=vk,
                        view_label=SCENE_VIEW_LABELS.get(vk, vk),
                        media_url=avail[vk],
                    )
                )
    for pid in selected_props:
        slots.append(_ExpandedSlot(asset_id=pid, kind="prop"))
    return slots


def _build_storyboard_references(
    slots: Sequence[_ExpandedSlot],
    catalog: dict[str, Asset],
    outline_names: dict[str, str],
) -> list[StoryboardReference]:
    refs: list[StoryboardReference] = []
    for position, slot in enumerate(slots, 1):
        base_name = _display_asset_name(slot.asset_id, catalog, outline_names)
        display_name = (
            f"{base_name} · {slot.view_label}"
            if slot.view_key and slot.view_key != "front" and slot.view_label
            else base_name
        )
        refs.append(
            StoryboardReference(
                index=position,
                assetId=slot.asset_id,
                name=display_name,
                kind=slot.kind,
                viewKey=slot.view_key if slot.view_key and slot.view_key != "front" else None,
                viewLabel=slot.view_label if slot.view_key and slot.view_key != "front" else None,
                mediaUrl=slot.media_url,
            )
        )
    return refs


def _format_grouped_slot_headers(entries: Sequence[tuple[str, str]]) -> list[str]:
    grouped: dict[str, list[str]] = {}
    for slot_token, category in entries:
        cat = category if any(k == category for k, _ in _GROUP_LABEL_BY_KIND) else "other"
        grouped.setdefault(cat, []).append(slot_token)
    lines: list[str] = []
    for cat, label in _GROUP_LABEL_BY_KIND:
        tokens = grouped.get(cat)
        if tokens:
            lines.append(f"{label}：{'、'.join(tokens)}")
    return lines


_PROP_MODIFIER_PREFIX_RE = re.compile(
    r"^(?:透明|密封|折叠|原版|原始|泛黄|破旧|老旧|陈旧|生锈|掉漆|带血|带划痕|古老|老式|复古|旧式|"
    r"金属|木质|塑料|玻璃|青铜|黄铜|纯银|青花|黑色|白色|银色|金色|红色|蓝色|绿色|灰色|深灰|暗红|"
    r"旧|新|小|大|工程|建筑|结构|应急|航行|加密|警报|激光|波形监测)"
)
_AMBIGUOUS_PROP_ALIASES: frozenset[str] = frozenset(
    {
        "物品",
        "道具",
        "东西",
        "物件",
        "工具",
        "设备",
        "材料",
        "文件",
        "纸张",
        "盒子",
        "袋子",
        "瓶子",
        "卡片",
        "照片",
        "金属",
        "木头",
        "图纸",
    }
)


def _extract_prop_short_aliases(raw_name: str) -> list[str]:
    """为带长定语/括号的道具名推导安全的简称别名（如「透明密封证物袋（...）」->「证物袋」）。"""
    base = (raw_name or "").strip()
    if not base:
        return []
    for sep in ("（", "("):
        if sep in base:
            base = base.split(sep, 1)[0].strip()
    if not base:
        return []

    aliases: list[str] = []

    def _add(term: str) -> None:
        cleaned = term.strip()
        if (
            len(cleaned) >= 2
            and cleaned != raw_name.strip()
            and cleaned not in _AMBIGUOUS_PROP_ALIASES
            and cleaned not in aliases
        ):
            aliases.append(cleaned)

    _add(base)
    core = base.rsplit("的", 1)[-1].strip() if "的" in base else base
    _add(core)

    cur = core
    for _ in range(4):
        nxt = _PROP_MODIFIER_PREFIX_RE.sub("", cur, count=1).strip()
        if not nxt or nxt == cur or len(nxt) < 2:
            break
        _add(nxt)
        cur = nxt

    # 仅对偶数长度复合中文名词（如「日志铁盒」「煤油提灯」）补充末两字器物名（「铁盒」「提灯」），
    # 避免把三字专名（如「蓝图卷」「手电筒」）从中截断成「蓝@[图片N]」
    if (
        len(cur) >= 4
        and len(cur) % 2 == 0
        and all("\u4e00" <= ch <= "\u9fff" for ch in cur[-2:])
    ):
        _add(cur[-2:])
    return aliases


def _register_unambiguous_prop_aliases(
    slot_map: dict[str, str],
    prop_candidates: Sequence[tuple[str, str, str]],
) -> None:
    """仅注入在当前片段内无歧义（不与已有精确名或其它道具冲突）的道具简称。"""
    alias_owners: dict[str, set[str]] = {}
    alias_token: dict[str, str] = {}
    for root_id, raw_name, token in prop_candidates:
        for alias in _extract_prop_short_aliases(raw_name):
            if alias in slot_map:
                continue
            alias_owners.setdefault(alias, set()).add(root_id)
            alias_token[alias] = token
    for alias, owners in alias_owners.items():
        if len(owners) == 1:
            slot_map[alias] = alias_token[alias]


def _build_slot_name_map(
    ordered_asset_ids: Sequence[str],
    catalog: dict[str, Asset],
    outline_names: dict[str, str],
) -> list[tuple[str, str]]:
    mapping: dict[str, str] = {}
    prop_candidates: list[tuple[str, str, str]] = []
    for number, asset_id in enumerate(ordered_asset_ids, 1):
        token = f"@[图片{number}]"
        asset = catalog.get(asset_id)
        root_id = _root_id(asset_id, catalog)
        display = _display_asset_name(asset_id, catalog, outline_names)
        base_name = outline_names.get(root_id) or (asset.name if asset else "")
        raw_name = asset.name if asset else ""
        candidates = [display, base_name, raw_name]
        if raw_name and "（" in raw_name:
            candidates.append(raw_name.split("（", 1)[0])
        for cand in candidates:
            cleaned = (cand or "").strip()
            if len(cleaned) >= 2:
                mapping.setdefault(cleaned, token)
        if _asset_kind(asset_id, catalog) == "prop":
            for src_name in (base_name, raw_name):
                if src_name:
                    prop_candidates.append((root_id, src_name, token))
    _register_unambiguous_prop_aliases(mapping, prop_candidates)
    return sorted(mapping.items(), key=lambda pair: len(pair[0]), reverse=True)


def _bind_slot_tokens(text: str, name_to_slot: Sequence[tuple[str, str]]) -> str:
    if not text or not name_to_slot:
        return text
    pattern = re.compile(
        r"@\[[^\]]+\]|" + "|".join(re.escape(name) for name, _ in name_to_slot)
    )
    mapping = dict(name_to_slot)
    return pattern.sub(
        lambda m: m.group(0) if m.group(0).startswith("@[") else mapping[m.group(0)],
        text,
    )


_LEGACY_DIALOGUE_TAG_RE = re.compile(r"^台词（([^）]+)）[：:]\s*")


def _bind_freeform_dialogue_line(
    dialogue_line: str, name_to_slot: Sequence[tuple[str, str]]
) -> str:
    cleaned = (dialogue_line or "").strip()
    if not cleaned or cleaned in ("{}", "台词：{}", "台词:{}"):
        return "无台词。"
    m = _LEGACY_DIALOGUE_TAG_RE.match(cleaned)
    if m:
        tag_inner = m.group(1).strip()
        rest = cleaned[m.end() :].strip()
        parts = [p.strip() for p in tag_inner.split("，", 1)]
        if len(parts) == 2 and parts[0] and parts[1]:
            tag = f"{parts[0]}，{parts[1]}" if parts[0] == "画外音" else f"{parts[0]} {parts[1]}"
        else:
            tag = tag_inner
        cleaned = f"{tag}：{rest}"
    elif cleaned.startswith(("台词：", "台词:")):
        cleaned = cleaned[3:].strip()
    if not name_to_slot:
        return cleaned
    if "{" in cleaned:
        head, tail = cleaned.split("{", 1)
        return f"{_bind_slot_tokens(head, name_to_slot)}{{{tail}"
    for sep in ("：", ":"):
        if sep in cleaned:
            head, tail = cleaned.split(sep, 1)
            return f"{_bind_slot_tokens(head, name_to_slot)}{sep}{tail}"
    return _bind_slot_tokens(cleaned, name_to_slot)


def _format_style_and_scene_line(style: str, scene_anchor: str) -> str:
    style_clean = (style or "").strip().rstrip("。；; ")
    anchor_clean = (scene_anchor or "").strip().rstrip("。；; ")
    parts = [part for part in (style_clean, anchor_clean) if part]
    if not parts:
        return "视觉风格与场景基调："
    joined = "。".join(parts)
    if joined.endswith((".", "!", "?", "！", "？")):
        return f"视觉风格与场景基调：{joined}"
    return f"视觉风格与场景基调：{joined}。"


_HIGH_VIEW_CONFLICT_CAMERA_RE = re.compile(
    r"(?:"
    r"平视(?:侧面|正面|背面)?(?:机位|视角|镜头)|"
    r"平视(?:高机位|高角度)?(?=俯拍)|"
    r"平视角|"
    r"平拍(?:侧面|正面|背面)?(?:机位|视角|镜头)?|"
    r"仰视(?:侧面|正面|背面)?(?:机位|视角|镜头)|"
    r"仰拍(?:侧面|正面|背面)?(?:机位|视角|镜头)?|"
    r"仰角(?:侧面|正面|背面)?(?:机位|视角|镜头)?|"
    r"低机位(?:仰拍|仰视|平拍|侧面|正面|背面)?|"
    r"低角度(?:仰拍|仰视|平拍|侧面|正面|背面)?"
    r")"
)
_DUP_HIGH_CAMERA_SUFFIX_RE = re.compile(r"高机位俯拍(?:俯拍)+")
_DUP_HIGH_CAMERA_REPEAT_RE = re.compile(r"(?:高机位俯拍\s*){2,}")


def _align_high_view_camera(text: str) -> str:
    aligned = _HIGH_VIEW_CONFLICT_CAMERA_RE.sub("高机位俯拍", text)
    aligned = _DUP_HIGH_CAMERA_SUFFIX_RE.sub("高机位俯拍", aligned)
    return _DUP_HIGH_CAMERA_REPEAT_RE.sub("高机位俯拍", aligned)


def _strip_redundant_scene_cut_lead(
    bound_shot: str, target_name: str, slot_num: int | None
) -> str:
    tokens: list[str] = []
    if slot_num is not None:
        tokens.append(re.escape(f"@[图片{slot_num}]"))
    if target_name:
        if slot_num is not None:
            tokens.append(
                rf"{re.escape(target_name)}\s*[（(]{re.escape(f'@[图片{slot_num}]')}[）)]"
            )
        tokens.append(re.escape(target_name))
    if not tokens:
        return bound_shot
    pattern = re.compile(
        r"^(?:画面)?(?:硬)?(?:切[至到]|切回|转场[至到])\s*(?:"
        + "|".join(tokens)
        + r")(?:[内中里])?[，,。；;：:\s]*"
    )
    stripped = pattern.sub("", bound_shot, count=1).strip()
    return stripped or bound_shot


def _format_cut_line(
    start_s: int,
    end_s: int,
    shot_size: str,
    camera: str,
    lens: str,
    bound_shot: str,
    dialogue_segment: str,
    sfx: str,
    *,
    prefix: str = "",
) -> str:
    lens_clean = (lens or "").strip().rstrip("，,。；; ")
    head = f"{shot_size}，{lens_clean}，{camera}" if lens_clean else f"{shot_size}，{camera}"
    body = (bound_shot or "").strip().rstrip("。；; ")
    if not body:
        body_text = ""
    elif body.endswith((".", "!", "?", "！", "？")):
        body_text = f"{body} " if body[-1] in ".!?" else body
    else:
        body_text = f"{body}。"
    sfx_clean = (sfx or "").strip().strip("<>《》").rstrip("。；; ")
    if _EMPTY_SFX_RE.match(sfx_clean):
        sfx_clean = ""
    sfx_part = f"<{sfx_clean}>" if sfx_clean else ""
    lead = f"{prefix}{head}" if prefix else head
    return f"[{start_s}-{end_s}s] {lead}。{body_text}{dialogue_segment}{sfx_part}"


def compose_seedance(
    segment: Segment, design: SegmentDesign, script: ScriptResult, assets: AssetResult
) -> str:
    scene_names = {card.id: card.name for card in script.outline.scenes}
    character_names = {card.id: card.name for card in script.outline.characters}
    prop_names = {prop.id: prop.name for prop in script.outline.props}
    names = {**scene_names, **character_names, **prop_names}
    catalog = {asset.id: asset for asset in assets.assets}

    cap = script.settings.maxSegmentDuration
    expanded = _expand_and_cap_references(design.references, segment, catalog, cap=cap)

    char_tokens: list[str] = []
    prop_tokens: list[str] = []
    scene_slots_by_root: dict[str, list[tuple[int, _ExpandedSlot]]] = {}
    slot_num_by_scene_view: dict[tuple[str, str], int] = {}
    ordered_slot_by_root: dict[str, tuple[int, str]] = {}

    for number, slot in enumerate(expanded, 1):
        root_id = _root_id(slot.asset_id, catalog)
        ordered_slot_by_root.setdefault(root_id, (number, slot.asset_id))
        if slot.kind == "character":
            char_tokens.append(f"@[图片{number}]")
        elif slot.kind == "prop":
            prop_tokens.append(f"@[图片{number}]")
        elif slot.kind == "scene":
            scene_slots_by_root.setdefault(root_id, []).append((number, slot))
            vk = slot.view_key or "front"
            slot_num_by_scene_view[(root_id, vk)] = number

    blocks: list[str] = []
    if char_tokens:
        blocks.append(f"角色外观参考：{'、'.join(char_tokens)}")
    is_cross_scene = len(segment.distinct_scene_ids) >= 2
    for scene_root_id, entries in scene_slots_by_root.items():
        s_name = names.get(scene_root_id, scene_root_id)
        if len(entries) >= 2:
            view_parts = [
                f"@[图片{num}]（{s.view_label or SCENE_VIEW_LABELS.get(s.view_key or 'front', '主视角')}）"
                for num, s in entries
            ]
            has_reverse = any(s.view_key == "reverse" for _, s in entries)
            reverse_guard = (
                "；反打视角仅表示机位转至对侧拍摄，人物保持原有区域站位不瞬移"
                if has_reverse
                else ""
            )
            blocks.append(
                f"场景环境参考（{s_name}）：{'、'.join(view_parts)}"
                f"——以上几张图共同定义「{s_name}」同一空间的不同机位，绝非不同房间{reverse_guard}"
            )
        else:
            num, _ = entries[0]
            if is_cross_scene:
                blocks.append(f"场景环境参考（{s_name}）：@[图片{num}]")
            else:
                blocks.append(f"场景环境参考：@[图片{num}]")
    if prop_tokens:
        blocks.append(f"关键道具参考：{'、'.join(prop_tokens)}")

    # 跨场人物与道具归属隔离声明，杜绝不同场景角色/道具串台同框
    if is_cross_scene:
        scene_char_groups: list[str] = []
        chars_by_scene: dict[str, list[str]] = {}
        props_by_scene: dict[str, list[str]] = {}
        for sc in segment.all_scenes:
            bucket = chars_by_scene.setdefault(sc.sceneId, [])
            for cid in sc.characters:
                if cid not in bucket:
                    bucket.append(cid)
            p_bucket = props_by_scene.setdefault(sc.sceneId, [])
            for pid in sc.props:
                if pid not in p_bucket:
                    p_bucket.append(pid)
        has_any_scene_props = False
        for sid in segment.distinct_scene_ids:
            s_name = names.get(sid, sid)
            s_slots = [f"@[图片{num}]" for num, _ in scene_slots_by_root.get(sid, [])]
            s_ref = "/".join(s_slots) if s_slots else sid
            c_tokens = [
                f"@[图片{ordered_slot_by_root[cid][0]}]"
                for cid in chars_by_scene.get(sid, [])
                if cid in ordered_slot_by_root
            ]
            p_tokens = [
                f"@[图片{ordered_slot_by_root[pid][0]}]"
                for pid in props_by_scene.get(sid, [])
                if pid in ordered_slot_by_root
            ]
            if p_tokens:
                has_any_scene_props = True
            if c_tokens and p_tokens:
                scene_char_groups.append(
                    f"场景「{s_name}」（{s_ref}）仅出现 {'、'.join(c_tokens)} 与道具 {'、'.join(p_tokens)}"
                )
            elif c_tokens:
                scene_char_groups.append(f"场景「{s_name}」（{s_ref}）仅出现 {'、'.join(c_tokens)}")
            elif p_tokens:
                scene_char_groups.append(
                    f"场景「{s_name}」（{s_ref}）仅出现道具 {'、'.join(p_tokens)}"
                )
            else:
                scene_char_groups.append(f"场景「{s_name}」（{s_ref}）为空镜")
        if scene_char_groups:
            guard_tail = (
                "严禁跨场景人物或道具同框串台。"
                if has_any_scene_props
                else "严禁跨场景人物同框串台。"
            )
            blocks.append(f"场景与人物归属隔离：{'；'.join(scene_char_groups)}，{guard_tail}")

    # 构建基础名称 -> 槽位映射（按首个出现槽位，即角色/道具/场景主视角）
    primary_ordered_ids: list[str] = []
    primary_slot_map: dict[str, str] = {}
    primary_prop_candidates: list[tuple[str, str, str]] = []
    for number, slot in enumerate(expanded, 1):
        if slot.kind == "scene" and slot.view_key and slot.view_key != "front":
            continue
        token = f"@[图片{number}]"
        asset_id = slot.asset_id
        primary_ordered_ids.append(asset_id)
        asset = catalog.get(asset_id)
        root_id = _root_id(asset_id, catalog)
        display = _display_asset_name(asset_id, catalog, names)
        base_name = names.get(root_id) or (asset.name if asset else "")
        raw_name = asset.name if asset else ""
        candidates = [display, base_name, raw_name]
        if raw_name and "（" in raw_name:
            candidates.append(raw_name.split("（", 1)[0])
        for cand in candidates:
            cleaned = (cand or "").strip()
            if len(cleaned) >= 2:
                primary_slot_map.setdefault(cleaned, token)
        if slot.kind == "prop":
            for src_name in (base_name, raw_name):
                if src_name:
                    primary_prop_candidates.append((root_id, src_name, token))
    _register_unambiguous_prop_aliases(primary_slot_map, primary_prop_candidates)
    name_to_slot = sorted(primary_slot_map.items(), key=lambda pair: len(pair[0]), reverse=True)

    style = script.settings.visualStyleLabel or script.settings.visualStyle
    scene_anchor = _bind_slot_tokens(design.blocking, name_to_slot)
    blocks.extend(["", _format_style_and_scene_line(style, scene_anchor)])

    voices = {asset.id: asset.voice for asset in assets.assets if asset.voice}
    speaker_ids: list[str] = []
    for cut in segment.cuts:
        for beat in cut.beats:
            if (
                beat.line is not None
                and beat.speaker
                and beat.speaker != "VO"
                and beat.speaker not in speaker_ids
            ):
                speaker_ids.append(beat.speaker)
    voiced: list[str] = []
    for speaker_id in speaker_ids:
        slot_entry = ordered_slot_by_root.get(speaker_id)
        matched_asset_id = slot_entry[1] if slot_entry else speaker_id
        voice_text = voices.get(matched_asset_id) or voices.get(speaker_id)
        if not voice_text:
            continue
        if slot_entry is not None:
            voiced.append(f"@[图片{slot_entry[0]}]：{voice_text}")
        else:
            voiced.append(f"{names.get(speaker_id, speaker_id)}：{voice_text}")
    if voiced:
        blocks.extend(["", "角色音色：", *voiced])

    slot_by_root_num = {root: num for root, (num, _) in ordered_slot_by_root.items()}
    blocks.extend(["", "分镜时间轴："])
    time_ranges = _cut_time_ranges(
        [cut.seconds for cut in segment.cuts],
        total_seconds=int(round(segment.seconds)),
    )
    prev_scene_id = ""
    for (cut, shot), (start_s, end_s) in zip(
        zip(segment.cuts, sorted(design.cuts, key=lambda item: item.index), strict=False),
        time_ranges,
        strict=False,
    ):
        cut_scene_id = cut.scene_id or segment.scene.sceneId
        desired_vk = shot.sceneViewKey or "front"
        # 俯拍全景仅用于全景/远景，避免广角高空环境图与中近景/特写互相打架
        if desired_vk == "high" and shot.shotSize not in ("全景", "远景"):
            desired_vk = "front"
        chosen_slot_num = slot_num_by_scene_view.get(
            (cut_scene_id, desired_vk)
        ) or slot_num_by_scene_view.get((cut_scene_id, "front"))
        effective_vk = (
            desired_vk
            if (cut_scene_id, desired_vk) in slot_num_by_scene_view
            else "front"
        )

        # 若该镜使用场景非主视角，优先将本镜中的场景名绑定到对应视角槽位
        cut_name_to_slot = name_to_slot
        if chosen_slot_num is not None and effective_vk != "front":
            override_map = dict(primary_slot_map)
            scene_label = (names.get(cut_scene_id) or "").strip()
            if len(scene_label) >= 2:
                override_map[scene_label] = f"@[图片{chosen_slot_num}]"
            cut_name_to_slot = sorted(
                override_map.items(), key=lambda pair: len(pair[0]), reverse=True
            )

        bound_shot = _bind_slot_tokens(shot.shot, cut_name_to_slot)
        if effective_vk == "high":
            bound_shot = _align_high_view_camera(bound_shot)
        cut_prefix = ""
        if prev_scene_id and cut_scene_id != prev_scene_id:
            target_name = names.get(cut_scene_id, cut_scene_id)
            if chosen_slot_num is not None:
                cut_prefix = f"硬切至{target_name}（@[图片{chosen_slot_num}]），"
            else:
                cut_prefix = f"硬切至{target_name}，"
            bound_shot = _strip_redundant_scene_cut_lead(
                bound_shot, target_name, chosen_slot_num
            )
        elif chosen_slot_num is not None and effective_vk == "reverse":
            stay_in_place = (
                shot.shotSize in ("全景", "远景")
                and not _cut_has_locomotion(cut)
                and not _REVERSE_LOCOMOTION_RE.search(shot.shot or "")
            )
            v_label = SCENE_VIEW_LABELS.get(effective_vk, effective_vk)
            if stay_in_place:
                cut_prefix = f"（{v_label} @[图片{chosen_slot_num}]，机位转至对侧、人物保持原位）"
            elif f"@[图片{chosen_slot_num}]" not in bound_shot:
                cut_prefix = f"（{v_label} @[图片{chosen_slot_num}]）"
        elif (
            chosen_slot_num is not None
            and effective_vk != "front"
            and f"@[图片{chosen_slot_num}]" not in bound_shot
        ):
            v_label = SCENE_VIEW_LABELS.get(effective_vk, effective_vk)
            cut_prefix = f"（{v_label} @[图片{chosen_slot_num}]）"

        prev_scene_id = cut_scene_id
        blocks.append(
            _format_cut_line(
                start_s,
                end_s,
                shot.shotSize,
                shot.camera,
                shot.lens,
                bound_shot,
                _dialogue(cut, character_names, slot_by_speaker_id=slot_by_root_num),
                shot.sfx,
                prefix=cut_prefix,
            )
        )

    tail_lines: list[str] = []
    if design.soundscape.strip():
        sound_clean = design.soundscape.strip().strip("<>《》").rstrip("。；; ")
        if sound_clean and not _EMPTY_SFX_RE.match(sound_clean):
            tail_lines.append(f"环境声：<{sound_clean}>")
    if design.music.strip() and script.settings.backgroundMusic:
        music_clean = design.music.strip().strip("()（）").rstrip("。；; ")
        if music_clean and not _EMPTY_SFX_RE.match(music_clean):
            tail_lines.append(f"背景音乐：({music_clean})")
    world = script.outline.world
    constraints = list(CONSTRAINTS)
    if not script.settings.backgroundMusic:
        constraints.append("不生成背景音乐，仅保留对白、环境音与动作音效")
    if world:
        constraints.extend(_world_exclusions(world))
    unique_constraints = [c.strip().rstrip("。；; ") for c in dict.fromkeys(constraints) if c and c.strip()]
    tail_lines.append(f"约束：{'；'.join(unique_constraints)}。")
    blocks.extend(["", *tail_lines])
    return "\n".join(blocks)


def _retry(message: str, meta: dict | None = None) -> None:
    record_gate("plan-storyboard", False, [message], meta)
    raise ModelRetry(message)


def verify_designs(ctx: RunContext[DesignContext], design: StoryboardDesign) -> StoryboardDesign:
    expected = ctx.deps.expected
    meta = {"episode": ctx.deps.episode, "segments": sorted(expected)}
    got_ids = [segment.id for segment in design.segments]
    if sorted(got_ids) != sorted(expected) or len(set(got_ids)) != len(got_ids):
        _retry(f"请为且只为这些段各写一份设计，不多不少：{sorted(expected)}", meta)
    for segment in design.segments:
        got = [cut.index for cut in segment.cuts]
        want = list(expected[segment.id])
        if sorted(got) != sorted(want) or len(set(got)) != len(got):
            _retry(f"第 {segment.id} 段的镜头编号必须与输入一致：{want}", meta)
        available = ctx.deps.available[segment.id]
        if available and not segment.references:
            _retry(f"第 {segment.id} 段至少需要选择 1 个参考资产，可选：{sorted(available)}", meta)
        unknown = [asset_id for asset_id in segment.references if asset_id not in available]
        if unknown:
            _retry(f"第 {segment.id} 段引用了本段没有的资产：{unknown}，可选：{sorted(available)}", meta)
        if len(set(segment.references)) != len(segment.references):
            _retry(f"第 {segment.id} 段的 references 有重复。", meta)
        roots_picked = [ctx.deps.root_by_id.get(aid, aid) for aid in segment.references]
        if len(set(roots_picked)) != len(roots_picked):
            _retry(
                f"第 {segment.id} 段的 references 同时选中了同一资产的多个版本（主图与变体），"
                "同一角色/场景/道具在单段内只能选 1 个最匹配当前状态的版本。",
                meta,
            )
        required_scenes = ctx.deps.required_scenes.get(segment.id, ())
        covered_roots = {ctx.deps.root_by_id.get(aid, aid) for aid in segment.references}
        if required_scenes:
            missing_scenes = [sid for sid in required_scenes if sid not in covered_roots]
            for sid in list(missing_scenes):
                if sid in available and len(segment.references) < 10:
                    segment.references.append(sid)
                    covered_roots.add(sid)
                    missing_scenes.remove(sid)
            if missing_scenes:
                _retry(
                    f"第 {segment.id} 段的 references 必须包含本段全部场景：{list(required_scenes)}。",
                    meta,
                )
        elif any(
            ctx.deps.kind_by_id.get(asset_id, _asset_kind(asset_id)) == "scene"
            for asset_id in available
        ) and not any(
            ctx.deps.kind_by_id.get(asset_id, _asset_kind(asset_id)) == "scene"
            for asset_id in segment.references
        ):
            _retry(f"第 {segment.id} 段的 references 必须包含场景。", meta)

        segment.sceneLayout = normalize_zh_punctuation(segment.sceneLayout)
        covered_roots = {ctx.deps.root_by_id.get(aid, aid) for aid in segment.references}
        required = ctx.deps.required_speakers.get(segment.id, ())
        missing_speakers: list[str] = []
        for speaker_id in required:
            if speaker_id not in available or speaker_id in covered_roots:
                continue
            has_variants = bool(ctx.deps.variants_by_parent.get(speaker_id))
            if not has_variants and len(segment.references) < 10:
                segment.references.append(speaker_id)
                covered_roots.add(speaker_id)
            else:
                missing_speakers.append(speaker_id)
        if missing_speakers and len(required) <= 8:
            _retry(
                f"第 {segment.id} 段有台词说话人 {missing_speakers} 未选入 references，"
                "请补充对应角色或最贴合当前状态的变体（否则角色音色无法绑定 @[图片N]）。",
                meta,
            )

        has_character = any(
            ctx.deps.kind_by_id.get(asset_id, _asset_kind(asset_id)) == "character"
            for asset_id in segment.references
        )
        spatial_err = _validate_static_spatial_fields(
            segment.sceneLayout,
            prefix=f"第 {segment.id} 段的 ",
        )
        if spatial_err:
            _retry(spatial_err, meta)
        bound_char_names: list[str] = []
        bound_all_names: list[str] = []
        for aid in segment.references:
            root_id = ctx.deps.root_by_id.get(aid, aid)
            bound_name = ctx.deps.name_by_id.get(root_id) or ctx.deps.name_by_id.get(aid) or ""
            if bound_name:
                if bound_name not in bound_all_names:
                    bound_all_names.append(bound_name)
                is_char = ctx.deps.kind_by_id.get(aid, _asset_kind(aid)) == "character"
                if is_char and bound_name not in bound_char_names:
                    bound_char_names.append(bound_name)

        for cut in segment.cuts:
            bad_shot_meta = _SHOT_CROSS_CLIP_META_RE.search(cut.shot)
            if bad_shot_meta:
                _retry(
                    f"第 {segment.id} 段镜头 {cut.index} 的「画面」出现了跨段元指代"
                    f"「{bad_shot_meta.group(0)}」。视频模型看不到上一段画面，"
                    "请删除该词，改为直接用具体写实画面描述人物当前的左右屏位、朝向与尾姿。",
                    meta,
                )
            if has_character and bound_char_names:
                bad_generic = _find_generic_person_ref(
                    cut.shot,
                    bound_all_names,
                    allowed_source_text=ctx.deps.cut_source_texts.get((segment.id, cut.index), ""),
                )
                if bad_generic:
                    _retry(
                        f"第 {segment.id} 段镜头 {cut.index} 的「画面」使用了泛称「{bad_generic}」，"
                        f"请直接写本段已绑定角色的精确姓名（{'、'.join(bound_char_names)}），"
                        "不要用「男人/女人/老人」等泛称让视频模型猜测。",
                        meta,
                    )
            if _SHOT_TIME_POLLUTION.search(cut.shot):
                stripped = _strip_shot_time_pollution(cut.shot)
                if not stripped or _SHOT_TIME_POLLUTION.search(stripped):
                    _retry(
                        f"第 {segment.id} 段镜头 {cut.index} 的「画面」里出现了时间/秒数，请删掉。",
                        meta,
                    )
                cut.shot = stripped
            for label, value in (
                ("画面", cut.shot),
                ("焦距", cut.lens),
                ("音效", cut.sfx),
            ):
                bad_proto = _SHOT_PROTOCOL_POLLUTION.search(value)
                if bad_proto:
                    _retry(
                        f"第 {segment.id} 段镜头 {cut.index} 的「{label}」里出现了协议标记"
                        f"「{bad_proto.group(0)}」，请只写角色名/场景名/道具名，@[图片N] 由程序自动绑定。",
                        meta,
                    )
            if ctx.deps.world is not None:
                taboos = detect_world_taboos(cut.shot, ctx.deps.world)
                if taboos:
                    _retry(
                        f"第 {segment.id} 段镜头 {cut.index} 的「画面」出现了不符合世界观"
                        f"（{ctx.deps.world.era}）的时代外物件「{'、'.join(taboos)}」，请改写。",
                        meta,
                    )
            if cut.index in ctx.deps.visual_cut_indices.get(segment.id, ()):
                bad_filler = _LAZY_FILLER_SHOT_RE.search(cut.shot)
                if len(cut.shot.strip()) < 10 or bad_filler:
                    _retry(
                        f"第 {segment.id} 段镜头 {cut.index} 是满时长电影视觉补镜，画面不能敷衍"
                        f"（当前过短或含「{bad_filler.group(0) if bad_filler else ''}」），"
                        "请写出具体的环境细节、关键道具特写或人物微反应。",
                        meta,
                    )
            cut.shot = normalize_zh_punctuation(cut.shot)
            cut.lens = normalize_zh_punctuation(cut.lens)
            cut.sfx = normalize_zh_punctuation(cut.sfx)
            cut.framePrompt = normalize_zh_punctuation(cut.framePrompt)
    record_gate("plan-storyboard", True, meta=meta)
    return design


def split_cuts(numbered: list[tuple[Beat, int]], *, cap: int = 15) -> tuple[Cut, ...]:
    if cap > 15:
        max_cut_sec, min_cut_sec, cut_limit, max_buckets = 6.0, 2.5, 7.0, 7
    else:
        max_cut_sec = MAX_CUT_SECONDS
        min_cut_sec = MIN_CUT_SECONDS
        cut_limit = CUT_LENGTH_LIMIT
        max_buckets = 5

    buckets: list[list[tuple[Beat, int]]] = []
    totals: list[float] = []
    for beat, number in numbered:
        seconds = beat_seconds(beat)
        if not buckets or totals[-1] + seconds > max_cut_sec:
            buckets.append([])
            totals.append(0.0)
        buckets[-1].append((beat, number))
        totals[-1] += seconds

    if len(buckets) > 1 and totals[-1] < min_cut_sec and totals[-2] + totals[-1] <= cut_limit:
        buckets[-2].extend(buckets[-1])
        totals[-2] += totals[-1]
        buckets.pop()
        totals.pop()

    while len(buckets) > max_buckets:
        best_idx = min(range(len(buckets) - 1), key=lambda i: totals[i] + totals[i + 1])
        buckets[best_idx].extend(buckets[best_idx + 1])
        totals[best_idx] += totals[best_idx + 1]
        buckets.pop(best_idx + 1)
        totals.pop(best_idx + 1)

    return tuple(
        Cut(
            index=offset + 1,
            beats=tuple(beat for beat, _ in bucket),
            seconds=round(total, 1),
            beat_range=(bucket[0][1], bucket[-1][1]),
        )
        for offset, (bucket, total) in enumerate(zip(buckets, totals, strict=True))
    )


def _resolve_segment_target_seconds(_real_total: float, cap: int) -> int:
    """全集强制满时长：每条片段严格等于 15s（15s 模式）或 30s（30s 模式），不再产生 8s/10s 碎片。"""
    return max(MIN_SEGMENT_SECONDS, int(cap))


def _pad_cuts_to_cap(
    cuts: tuple[Cut, ...],
    cap: int,
    *,
    incoming_seam: SeamType = "opening",
) -> tuple[Cut, ...]:
    """当单段节拍不足目标满时长时，按所属场景插入无台词视觉补镜配齐完整生成时长。"""
    items = list(cuts)
    if not items or cap <= 0:
        return cuts

    real_total = sum(c.seconds for c in items)
    deficit = cap - real_total
    max_cuts = 2 if cap <= 8 else (4 if cap <= 15 else 7)
    min_pad, max_pad = (
        (2.5, 4.0)
        if cap <= 10
        else ((3.0, 4.5) if cap <= 15 else (4.0, 5.5))
    )
    pad_count = 0

    while deficit > 2.5 and len(items) < max_cuts:
        pad_sec = round(min(max_pad, max(min_pad, deficit)), 1)
        if pad_count == 0:
            anchor = items[-1]
            items.append(
                Cut(
                    index=0,
                    beats=(),
                    seconds=pad_sec,
                    beat_range=anchor.beat_range,
                    visual_beat=(
                        "无台词视觉补镜（情绪反应与悬念余韵）：承接前一镜动作或对白，"
                        "给主体反应特写、关键道具细节或环境余韵定格，严禁原地发呆，"
                        "也严禁提前演出下一段节拍动作。"
                    ),
                    scene_id=anchor.scene_id,
                    scene_entry_index=anchor.scene_entry_index,
                )
            )
        elif pad_count == 1 and incoming_seam != "same_scene_continuous":
            anchor = items[0]
            items.insert(
                0,
                Cut(
                    index=0,
                    beats=(),
                    seconds=pad_sec,
                    beat_range=anchor.beat_range,
                    visual_beat=(
                        "无台词视觉补镜（开场环境建立）：先交代场景空间格局、主光方向"
                        "或主体入镜前的环境/道具细节，再自然切入后续动作。"
                    ),
                    scene_id=anchor.scene_id,
                    scene_entry_index=anchor.scene_entry_index,
                )
            )
        else:
            mid = max(1, len(items) // 2)
            anchor = items[max(0, mid - 1)]
            items.insert(
                mid,
                Cut(
                    index=0,
                    beats=(),
                    seconds=pad_sec,
                    beat_range=anchor.beat_range,
                    visual_beat=(
                        "无台词视觉补镜（反应与细节切镜）：插入在场人物反应特写"
                        "或关键道具细节以延展戏剧张力，严禁重复相邻镜头画面。"
                    ),
                    scene_id=anchor.scene_id,
                    scene_entry_index=anchor.scene_entry_index,
                ),
            )
        deficit -= pad_sec
        pad_count += 1

    return tuple(
        Cut(
            index=idx,
            beats=c.beats,
            seconds=c.seconds,
            beat_range=c.beat_range,
            visual_beat=c.visual_beat,
            scene_id=c.scene_id,
            scene_entry_index=c.scene_entry_index,
        )
        for idx, c in enumerate(items, 1)
    )


@dataclass(frozen=True)
class _EpisodeBeatItem:
    beat: Beat
    number: int
    scene: Scene
    scene_entry_index: int
    seconds: float


def _bucket_scene_runs(bucket: list[_EpisodeBeatItem]) -> list[list[_EpisodeBeatItem]]:
    runs: list[list[_EpisodeBeatItem]] = []
    for item in bucket:
        if not runs or runs[-1][-1].scene_entry_index != item.scene_entry_index:
            runs.append([item])
        else:
            runs[-1].append(item)
    return runs


def _classify_incoming_seam(
    prev_bucket: list[_EpisodeBeatItem] | None,
    cur_bucket: list[_EpisodeBeatItem],
) -> SeamType:
    """确定性判定相邻两段之间的入段接缝类型。"""
    if not prev_bucket or not cur_bucket:
        return "opening"
    prev_last = prev_bucket[-1]
    cur_first = cur_bucket[0]
    if prev_last.scene.sceneId != cur_first.scene.sceneId:
        return "scene_cut"
    if cur_first.beat.action and _TIME_JUMP_CUE_RE.search(cur_first.beat.action):
        return "same_scene_time_jump"
    if prev_last.scene_entry_index != cur_first.scene_entry_index:
        prev_period = _lighting_time_period(prev_last.scene.lighting)
        cur_period = _lighting_time_period(cur_first.scene.lighting)
        if prev_period and cur_period and prev_period != cur_period:
            return "same_scene_time_jump"
    return "same_scene_continuous"


def _build_segment_from_bucket(
    bucket: list[_EpisodeBeatItem],
    index: int,
    cap: int,
    *,
    incoming_seam: SeamType = "opening",
) -> Segment:
    target_sec = _resolve_segment_target_seconds(sum(x.seconds for x in bucket), cap)
    runs = _bucket_scene_runs(bucket)
    max_total_cuts = 5 if target_sec <= 15 else 7

    raw_cuts: list[Cut] = []
    for run in runs:
        run_numbered = [(x.beat, x.number) for x in run]
        run_cuts = split_cuts(run_numbered, cap=target_sec)
        sid = run[0].scene.sceneId
        entry_idx = run[0].scene_entry_index
        for c in run_cuts:
            raw_cuts.append(
                Cut(
                    index=0,
                    beats=c.beats,
                    seconds=c.seconds,
                    beat_range=c.beat_range,
                    visual_beat=c.visual_beat,
                    scene_id=sid,
                    scene_entry_index=entry_idx,
                )
            )

    # 若跨场合并后镜头数超出上限，仅在同场相邻镜头之间合并最短对，绝不跨场混镜
    while len(raw_cuts) > max_total_cuts:
        same_scene_pairs = [
            i
            for i in range(len(raw_cuts) - 1)
            if raw_cuts[i].scene_entry_index == raw_cuts[i + 1].scene_entry_index
        ]
        if not same_scene_pairs:
            break
        best_i = min(same_scene_pairs, key=lambda i: raw_cuts[i].seconds + raw_cuts[i + 1].seconds)
        a, b = raw_cuts[best_i], raw_cuts[best_i + 1]
        raw_cuts[best_i : best_i + 2] = [
            Cut(
                index=0,
                beats=(*a.beats, *b.beats),
                seconds=round(a.seconds + b.seconds, 1),
                beat_range=(a.beat_range[0], b.beat_range[1]),
                scene_id=a.scene_id,
                scene_entry_index=a.scene_entry_index,
            )
        ]

    reindexed = tuple(
        Cut(
            index=idx,
            beats=c.beats,
            seconds=c.seconds,
            beat_range=c.beat_range,
            visual_beat=c.visual_beat,
            scene_id=c.scene_id,
            scene_entry_index=c.scene_entry_index,
        )
        for idx, c in enumerate(raw_cuts, 1)
    )
    cuts = _pad_cuts_to_cap(reindexed, target_sec, incoming_seam=incoming_seam)
    ordered_scenes = tuple(run[0].scene for run in runs)
    return Segment(
        index=index,
        scene=ordered_scenes[0],
        scenes=ordered_scenes,
        cuts=cuts,
        seconds=target_sec,
        beat_range=(bucket[0].number, bucket[-1].number),
        incoming_seam=incoming_seam,
    )


def split_episode(episode: Episode, cap: int) -> list[Segment]:
    """全集确定性跨场均衡满桶装箱：
    - 每条片段严格等于 cap（15s 或 30s），消灭 8s/10s 碎片；
    - 单段最多合并 2 个不同场景（支持 A、A→B、A→B→A）；
    - 段内每连续场景子段尽量 >= 4.5s，不足则推入下段或微调切点并由本场视觉留白补齐。
    """
    items: list[_EpisodeBeatItem] = []
    number = 0
    for entry_idx, scene in enumerate(episode.scenes):
        for beat in scene.flow:
            number += 1
            items.append(
                _EpisodeBeatItem(
                    beat=beat,
                    number=number,
                    scene=scene,
                    scene_entry_index=entry_idx,
                    seconds=beat_seconds(beat),
                )
            )
    if not items:
        return []

    total = sum(x.seconds for x in items)
    n_buckets = max(1, round(total / cap))
    while total / n_buckets > cap * 1.18:
        n_buckets += 1
    ideal = total / n_buckets
    hard_max = cap * 1.15
    suffix_dur: list[float] = [0.0] * (len(items) + 1)
    for k in range(len(items) - 1, -1, -1):
        suffix_dur[k] = suffix_dur[k + 1] + items[k].seconds

    # 1) 顺序均衡装箱（受限于每桶最多 2 个不同 sceneId、时长上限，并优先吸附到自然换场边界）
    buckets: list[list[_EpisodeBeatItem]] = []
    cur: list[_EpisodeBeatItem] = []
    cur_dur = 0.0
    cur_scene_ids: set[str] = set()

    for idx, item in enumerate(items):
        sid = item.scene.sceneId
        remaining_after = len(items) - idx - 1
        would_exceed_scenes = len(cur_scene_ids | {sid}) > MAX_SCENES_PER_SEGMENT
        need_more_buckets = len(buckets) + 1 < n_buckets
        effective_hard_max = hard_max if need_more_buckets else cap * 1.25
        would_exceed_hard = cur_dur + item.seconds > effective_hard_max
        is_scene_change = bool(cur) and sid != cur[-1].scene.sceneId
        is_time_jump_boundary = False
        if cur and not is_scene_change:
            if item.beat.action and _TIME_JUMP_CUE_RE.search(item.beat.action):
                is_time_jump_boundary = True
            elif item.scene_entry_index != cur[-1].scene_entry_index:
                prev_period = _lighting_time_period(cur[-1].scene.lighting)
                cur_period = _lighting_time_period(item.scene.lighting)
                if prev_period and cur_period and prev_period != cur_period:
                    is_time_jump_boundary = True
        is_natural_boundary = is_scene_change or is_time_jump_boundary
        remaining_buckets = n_buckets - len(buckets) - 1
        remaining_dur = suffix_dur[idx]
        will_overflow_later = cur_dur + remaining_dur > effective_hard_max
        snap_at_scene_boundary = (
            is_natural_boundary
            and (need_more_buckets or (is_time_jump_boundary and will_overflow_later))
            and cur_dur >= cap * (0.25 if is_time_jump_boundary else 0.72)
            and (
                is_time_jump_boundary
                or (
                    remaining_dur >= remaining_buckets * cap * 0.55
                    and remaining_dur <= remaining_buckets * cap * 1.25
                )
            )
        )
        reached_ideal = (
            need_more_buckets
            and cur_dur >= ideal * 0.90
            and cur_dur + item.seconds > ideal * 1.06
            and remaining_after >= 0
        )
        # 场内切段优先落在对白收尾处（不干扰换场或时间跳跃边界）
        snap_after_dialogue = (
            bool(cur)
            and not is_natural_boundary
            and need_more_buckets
            and cur[-1].beat.line is not None
            and cur_dur >= ideal * 0.84
            and cur_dur + item.seconds > ideal * 1.03
            and remaining_after >= 1
        )
        defer_for_dialogue_finish = (
            bool(cur)
            and not is_natural_boundary
            and reached_ideal
            and not would_exceed_scenes
            and not would_exceed_hard
            and not snap_at_scene_boundary
            and cur[-1].beat.line is None
            and item.beat.line is not None
            and cur_dur + item.seconds <= min(effective_hard_max, ideal * 1.15)
            and remaining_after >= 1
        )
        should_split = (
            would_exceed_scenes
            or would_exceed_hard
            or snap_at_scene_boundary
            or snap_after_dialogue
            or (reached_ideal and not defer_for_dialogue_finish)
        )
        if cur and should_split:
            buckets.append(cur)
            cur = []
            cur_dur = 0.0
            cur_scene_ids = set()
        cur.append(item)
        cur_dur += item.seconds
        cur_scene_ids.add(sid)
    if cur:
        buckets.append(cur)

    # 2) 防碎切局部微调：避免桶尾或桶头出现 < 4.5s 的碎场片
    i = 0
    while i < len(buckets) - 1:
        left = buckets[i]
        right = buckets[i + 1]
        if not left or not right:
            i += 1
            continue
        left_runs = _bucket_scene_runs(left)
        right_runs = _bucket_scene_runs(right)

        # Case A: 左桶尾场不足 4.5s（且左桶不止一场）→ 整块推入右桶
        tail_run = left_runs[-1]
        tail_dur = sum(x.seconds for x in tail_run)
        if len(left_runs) >= 2 and tail_dur < MIN_SUBSCENE_SECONDS:
            right_sids = {x.scene.sceneId for x in right} | {tail_run[0].scene.sceneId}
            right_dur = sum(x.seconds for x in right)
            if len(right_sids) <= MAX_SCENES_PER_SEGMENT and right_dur + tail_dur <= cap * 1.25:
                del left[-len(tail_run) :]
                right[:0] = tail_run
                continue

        # Case B: 同场跨桶切分且右桶头残余不足 4.5s → 吸收回左桶或从左桶匀出节拍
        head_run = right_runs[0]
        head_dur = sum(x.seconds for x in head_run)
        if (
            left[-1].scene_entry_index == head_run[0].scene_entry_index
            and head_dur < MIN_SUBSCENE_SECONDS
        ):
            left_dur = sum(x.seconds for x in left)
            if len(right_runs) >= 2 and left_dur + head_dur <= cap * 1.22:
                left.extend(head_run)
                del right[: len(head_run)]
                continue
            moved = False
            while (
                sum(x.seconds for x in _bucket_scene_runs(right)[0]) < MIN_SUBSCENE_SECONDS
                and len(_bucket_scene_runs(left)[-1]) > 1
            ):
                remaining_tail_dur = sum(x.seconds for x in _bucket_scene_runs(left)[-1][:-1])
                if remaining_tail_dur < MIN_SUBSCENE_SECONDS:
                    break
                right.insert(0, left.pop())
                moved = True
            if moved:
                continue
        i += 1

    buckets = [b for b in buckets if b]
    return [
        _build_segment_from_bucket(
            bucket,
            idx,
            cap,
            incoming_seam=_classify_incoming_seam(
                buckets[idx - 2] if idx >= 2 else None,
                bucket,
            ),
        )
        for idx, bucket in enumerate(buckets, 1)
    ]


def segment_asset_ids(segment: Segment) -> list[str]:
    ids: list[str] = []
    for scene in segment.all_scenes:
        ids.extend([scene.sceneId, *scene.characters, *scene.props])
    return list(dict.fromkeys(ids))


def episode_asset_ids(episode: Episode) -> list[str]:
    ids: list[str] = []
    for scene in episode.scenes:
        ids.extend([scene.sceneId, *scene.characters, *scene.props])
    return list(dict.fromkeys(ids))


def _beat_payload(beat: Beat, names: dict[str, str]) -> dict:
    if beat.action is not None:
        return {"action": beat.action}
    return {
        "speaker": "画外音" if beat.speaker == "VO" else names.get(beat.speaker or "", beat.speaker),
        "line": beat.line,
        **({"delivery": beat.delivery} if beat.delivery else {}),
    }


def _build_storyboard_clips(
    segments: list[Segment],
    designs: dict[int, SegmentDesign],
    *,
    script: ScriptResult,
    assets: AssetResult,
    catalog: dict[str, Asset],
    names: dict[str, str],
) -> list[StoryboardClip]:
    clips: list[StoryboardClip] = []
    cap = script.settings.maxSegmentDuration
    for segment in segments:
        design = designs[segment.index]
        by_index = {cut.index: cut for cut in design.cuts}
        expanded = _expand_and_cap_references(design.references, segment, catalog, cap=cap)
        unique_asset_ids = list(dict.fromkeys(slot.asset_id for slot in expanded))
        clips.append(
            StoryboardClip(
                id=segment.index,
                durationSeconds=segment.seconds,
                prompt=compose_seedance(segment, design, script, assets),
                assetIds=unique_asset_ids,
                references=_build_storyboard_references(expanded, catalog, names),
                beats=segment.beat_range,
                blocking=design.blocking,
                cuts=[
                    StoryboardCut(
                        index=cut.index,
                        seconds=cut.seconds,
                        shotSize=by_index[cut.index].shotSize,
                        camera=by_index[cut.index].camera,
                        framePrompt=by_index[cut.index].framePrompt,
                        beats=cut.beat_range,
                    )
                    for cut in segment.cuts
                ],
            )
        )
    return clips


def _beat_preview_text(beat: Beat, names: dict[str, str]) -> str:
    if beat.action is not None:
        return _clip_text(beat.action, 80)
    speaker = "画外音" if beat.speaker == "VO" else names.get(beat.speaker or "", beat.speaker or "")
    return _clip_text(f"{speaker}：{beat.line or ''}", 80)


async def write_designs(
    model: Model,
    episode: Episode,
    segments: list[Segment],
    script: ScriptResult,
    *,
    assets: AssetResult | None = None,
    feedback: str = "",
    initial_blocking: dict | None = None,
    next_clip_preview: dict | None = None,
    start_batch_index: int = 1,
    usage: RunUsage | None = None,
    on_progress: ProgressCallback | None = None,
    on_batch_complete: Callable[
        [int, int, list[Segment], dict[int, SegmentDesign], dict], Awaitable[None]
    ]
    | None = None,
) -> dict[int, SegmentDesign]:
    names = {card.id: card.name for card in script.outline.characters}
    scene_names = {card.id: card.name for card in script.outline.scenes}
    prop_names = {prop.id: prop.name for prop in script.outline.props}
    outline_names = {**names, **scene_names, **prop_names}

    catalog: dict[str, Asset] = {asset.id: asset for asset in assets.assets} if assets else {}
    characters_by_id = {card.id: card for card in script.outline.characters}
    variants_by_parent: dict[str, list[Asset]] = {}
    for asset in catalog.values():
        if asset.parentId:
            variants_by_parent.setdefault(asset.parentId, []).append(asset)
    variants_ids_by_parent: dict[str, tuple[str, ...]] = {
        parent_id: tuple(v.id for v in items) for parent_id, items in variants_by_parent.items()
    }
    root_by_id: dict[str, str] = {aid: _root_id(aid, catalog) for aid in catalog}
    kind_by_id: dict[str, Literal["character", "scene", "prop"]] = {
        aid: _asset_kind(aid, catalog) for aid in catalog
    }

    def build_segment_asset_options(segment: Segment) -> tuple[list[dict], frozenset[str]]:
        options: list[dict] = []
        allowed: list[str] = []
        for root_id in segment_asset_ids(segment):
            root_asset = catalog.get(root_id)
            if assets is not None and root_asset is None:
                continue
            root_kind = _asset_kind(root_id, catalog)
            root_by_id.setdefault(root_id, root_id)
            kind_by_id.setdefault(root_id, root_kind)
            variants = variants_by_parent.get(root_id, [])
            entry: dict = {
                "id": root_id,
                "name": outline_names.get(root_id, root_asset.name if root_asset else root_id),
                "kind": root_kind,
            }
            if root_kind == "character":
                char_card = characters_by_id.get(root_id)
                if char_card is not None:
                    if char_card.gender != "未知":
                        entry["gender"] = char_card.gender
                    if char_card.age.strip():
                        entry["age"] = char_card.age.strip()
            if root_asset and root_asset.description:
                entry["description"] = _clip_text(root_asset.description, 100)
            if variants:
                entry["state"] = "默认主造型"
            options.append(entry)
            allowed.append(root_id)
            for variant in variants:
                root_by_id[variant.id] = root_id
                kind_by_id[variant.id] = variant.kind
                options.append(
                    {
                        "id": variant.id,
                        "parentId": root_id,
                        "name": variant.name,
                        "variantLabel": variant.variantLabel,
                        "kind": variant.kind,
                        "description": _clip_text(variant.description, 100),
                    }
                )
                allowed.append(variant.id)
        return options, frozenset(allowed)

    agent = Agent(
        model,
        deps_type=DesignContext,
        output_type=PromptedOutput(StoryboardDesign),
        instructions=skill_instructions("plan-storyboard"),
        model_settings=MODEL_SETTINGS,
        retries=5,
    )
    agent.output_validator(verify_designs)

    designs: dict[int, SegmentDesign] = {}
    previous_blocking: dict | None = initial_blocking
    # 滑动窗口最多保留最近 1 批对话（含该批已发送的多模态图片），避免 3+ 批长集上下文滚雪球爆 token
    max_history_batches = 1
    history_turns: list[tuple[list[ModelMessage], set[tuple[str, str]]]] = []
    history_trimmed = False
    vision_disabled = False
    active_variants: dict[str, str] = {}
    scene_layouts_by_id: dict[str, str] = {}
    if isinstance(initial_blocking, dict):
        if isinstance(initial_blocking.get("activeVariants"), dict):
            for root_k, var_v in initial_blocking["activeVariants"].items():
                if isinstance(root_k, str) and isinstance(var_v, str) and var_v in catalog:
                    active_variants[root_k] = var_v
        if isinstance(initial_blocking.get("sceneLayoutsBySceneId"), dict):
            for sid_k, layout_v in initial_blocking["sceneLayoutsBySceneId"].items():
                if isinstance(sid_k, str) and isinstance(layout_v, str) and layout_v.strip():
                    scene_layouts_by_id[sid_k] = layout_v.strip()
        init_sid = str(initial_blocking.get("sceneId") or "").strip()
        init_layout = str(
            initial_blocking.get("sceneLayout")
            or _extract_scene_layout_anchor(str(initial_blocking.get("blocking") or ""))
        ).strip()
        if init_sid and init_layout and init_sid not in scene_layouts_by_id:
            scene_layouts_by_id[init_sid] = init_layout
    total_batches = (len(segments) + DESIGN_BATCH_SEGMENTS - 1) // DESIGN_BATCH_SEGMENTS
    for batch_idx, start in enumerate(range(0, len(segments), DESIGN_BATCH_SEGMENTS), 1):
        if batch_idx < start_batch_index:
            continue
        batch = segments[start : start + DESIGN_BATCH_SEGMENTS]
        pct = 15 + int((batch_idx - 1) / max(1, total_batches) * 75)
        await _notify(
            on_progress,
            batch_idx,
            total_batches + 1,
            f"正在设计第 {episode.number} 集分镜第 {batch_idx}/{total_batches} 批",
            pct,
        )
        batch_segments_payload: list[dict] = []
        batch_available: dict[int, frozenset[str]] = {}
        batch_required_speakers: dict[int, tuple[str, ...]] = {}
        batch_required_scenes: dict[int, tuple[str, ...]] = {}
        batch_visual_cut_indices: dict[int, frozenset[int]] = {}
        batch_cut_source_texts: dict[tuple[int, int], str] = {}
        batch_allowed_union: set[str] = set()
        batch_allowed_order: list[str] = []
        for segment in batch:
            seg_assets, seg_allowed = build_segment_asset_options(segment)
            batch_available[segment.index] = seg_allowed
            batch_required_scenes[segment.index] = tuple(
                sid for sid in segment.distinct_scene_ids if sid in seg_allowed
            )
            for entry in seg_assets:
                aid = str(entry.get("id") or "")
                if aid and aid not in batch_allowed_union:
                    batch_allowed_union.add(aid)
                    batch_allowed_order.append(aid)
            speakers: list[str] = []
            visual_indices: list[int] = []
            cuts_payload: list[dict] = []
            is_cross = len(segment.distinct_scene_ids) >= 2
            for cut in segment.cuts:
                if cut.visual_beat:
                    visual_indices.append(cut.index)
                action_src = " ".join(
                    beat.action.strip() for beat in cut.beats if beat.action and beat.action.strip()
                )
                if action_src:
                    batch_cut_source_texts[(segment.index, cut.index)] = action_src
                for beat in cut.beats:
                    if (
                        beat.line is not None
                        and beat.speaker
                        and beat.speaker != "VO"
                        and beat.speaker not in speakers
                    ):
                        speakers.append(beat.speaker)
                cut_sid = cut.scene_id or segment.scene.sceneId
                cut_dict: dict = {
                    "index": cut.index,
                    "seconds": cut.seconds,
                    "beats": [_beat_payload(beat, names) for beat in cut.beats],
                }
                if is_cross:
                    cut_dict["sceneId"] = cut_sid
                    cut_dict["scene"] = scene_names.get(cut_sid, cut_sid)
                if cut.visual_beat:
                    cut_dict["visualBeat"] = cut.visual_beat
                cuts_payload.append(cut_dict)
            batch_required_speakers[segment.index] = tuple(speakers)
            if visual_indices:
                batch_visual_cut_indices[segment.index] = frozenset(visual_indices)

            scenes_meta: list[dict] = []
            seen_sids: set[str] = set()
            all_seg_chars: list[str] = []
            all_seg_props: list[str] = []
            for sc in segment.all_scenes:
                for c in sc.characters:
                    if c not in all_seg_chars:
                        all_seg_chars.append(c)
                for p in sc.props:
                    if p not in all_seg_props:
                        all_seg_props.append(p)
                if sc.sceneId in seen_sids:
                    continue
                seen_sids.add(sc.sceneId)
                sc_asset = catalog.get(sc.sceneId)
                avail_views = ["front"]
                if sc_asset and sc_asset.sceneViews:
                    for vk in SCENE_VIEW_KEYS:
                        if _is_http_image_url(sc_asset.sceneViews.get(vk, "")):
                            avail_views.append(vk)
                scenes_meta.append(
                    {
                        "sceneId": sc.sceneId,
                        "name": scene_names.get(sc.sceneId, sc.sceneId),
                        "lighting": sc.lighting.strip() if sc.lighting else "",
                        "characters": [names.get(c, c) for c in sc.characters],
                        "hasMultiView": len(avail_views) >= 2,
                        "availableViews": avail_views,
                    }
                )

            seg_payload: dict = {
                "id": segment.index,
                "sceneId": segment.scene.sceneId,
                "endingSceneId": segment.ending_scene.sceneId,
                "incomingSeam": segment.incoming_seam,
                "durationSeconds": segment.seconds,
                "scene": scene_names.get(segment.scene.sceneId, segment.scene.sceneId),
                "scenes": scenes_meta,
                "characters": [names.get(c, c) for c in all_seg_chars],
                "activeSpeakers": [names.get(s, s) for s in speakers],
                "props": [prop_names.get(p, p) for p in all_seg_props],
                "assets": seg_assets,
                "cuts": cuts_payload,
            }
            if segment.scene.lighting and segment.scene.lighting.strip():
                seg_payload["lighting"] = segment.scene.lighting.strip()
            seg_global_pos = start + len(batch_segments_payload)
            if seg_global_pos + 1 < len(segments):
                next_seg = segments[seg_global_pos + 1]
                first_real_cut = next((c for c in next_seg.cuts if c.beats), None)
                if first_real_cut is not None:
                    next_previews = [
                        _beat_preview_text(b, names) for b in first_real_cut.beats[:2]
                    ]
                    seg_payload["nextSegmentDoNotAdvance"] = {
                        "nextSegmentId": next_seg.index,
                        "firstCutBeats": next_previews,
                        "rule": "以下节拍属于下一段第 1 镜，本段（尤其是尾镜与视觉补镜）严禁提前演出",
                    }
            elif next_clip_preview is not None and seg_global_pos == len(segments) - 1:
                next_first_cut = str(next_clip_preview.get("firstCut") or "").strip()
                if next_first_cut:
                    seg_payload["nextSegmentDoNotAdvance"] = {
                        "nextSegmentId": next_clip_preview.get("clipIndex"),
                        "firstCut": next_first_cut,
                        "rule": "以下画面属于后一段第 1 镜，本段尾镜请自然留出衔接空间，严禁提前偷跑演出",
                    }
            batch_segments_payload.append(seg_payload)

        history: list[ModelMessage] = [m for turn_msgs, _ in history_turns for m in turn_msgs]
        sent_image_keys: set[tuple[str, str]] = (
            set().union(*(keys for _, keys in history_turns)) if history_turns else set()
        )
        if not history or history_trimmed:
            payload: dict = {
                "episode": episode.number,
                "batchIndex": batch_idx,
                "batchTotal": total_batches,
                "settings": {
                    **script.settings.llm_dump(),
                    "world": script.outline.world.model_dump() if script.outline.world else None,
                },
                "maxSegmentDuration": script.settings.maxSegmentDuration,
                "cutSeconds": (
                    {"min": 2.5, "max": 6.0}
                    if script.settings.maxSegmentDuration > 15
                    else {"min": MIN_CUT_SECONDS, "max": MAX_CUT_SECONDS}
                ),
                "segments": batch_segments_payload,
            }
        else:
            payload = {
                "episode": episode.number,
                "batchIndex": batch_idx,
                "batchTotal": total_batches,
                "segments": batch_segments_payload,
            }
        if previous_blocking is not None:
            prev_layout = str(
                previous_blocking.get("sceneLayout")
                or _extract_scene_layout_anchor(str(previous_blocking.get("blocking") or ""))
            ).strip()
            prev_last_cut = str(previous_blocking.get("lastCutShot") or "").strip()
            if prev_layout or prev_last_cut:
                prev_block_payload: dict[str, Any] = {
                    "sceneId": previous_blocking.get("sceneId", ""),
                    "scene": previous_blocking.get("scene", ""),
                }
                if prev_layout:
                    prev_block_payload["sceneLayout"] = prev_layout
                if prev_last_cut:
                    prev_block_payload["lastCutShot"] = prev_last_cut
                batch_scene_ids = {sid for seg in batch for sid in seg.distinct_scene_ids}
                cached_layouts = {
                    sid: scene_layouts_by_id[sid]
                    for sid in batch_scene_ids
                    if sid in scene_layouts_by_id
                }
                if cached_layouts:
                    prev_block_payload["sceneLayoutsBySceneId"] = cached_layouts
                payload["previousSceneLayout"] = prev_block_payload
        if active_variants:
            relevant_variants = {
                root_k: var_v
                for root_k, var_v in active_variants.items()
                if var_v in batch_allowed_union
            }
            if relevant_variants:
                payload["previousActiveVariants"] = relevant_variants
        if feedback.strip():
            payload["directorFeedback"] = feedback.strip()

        turn_prompt_str = prompt(payload)
        selected_visuals: list[tuple[str, str, str]] = []
        if not vision_disabled:
            visual_candidates: list[tuple[str, str, str, str]] = []
            for aid in batch_allowed_order:
                asset_obj = catalog.get(aid)
                if asset_obj is None or not _is_http_image_url(asset_obj.imageUrl):
                    continue
                kind_zh = _KIND_ZH.get(asset_obj.kind, "素材")
                disp = _display_asset_name(aid, catalog, outline_names)
                visual_candidates.append(
                    (aid, asset_obj.kind, f"{aid}（{disp} · {kind_zh}）", asset_obj.imageUrl)
                )
                if asset_obj.kind == "scene" and asset_obj.sceneViews:
                    for vk in SCENE_VIEW_KEYS:
                        v_url = (asset_obj.sceneViews.get(vk) or "").strip()
                        if _is_http_image_url(v_url):
                            v_label = SCENE_VIEW_LABELS.get(vk, vk)
                            visual_candidates.append(
                                (f"{aid}:{vk}", "scene", f"{aid}（{disp} · {v_label}）", v_url)
                            )
            selected_visuals = _select_visual_entries(
                visual_candidates,
                already_sent=sent_image_keys,
                limit=MAX_VISUAL_REF_IMAGES,
            )
        turn_input = _build_multimodal_user_input(turn_prompt_str, selected_visuals)
        result, effective_input, fell_back = await _run_agent_with_visual_fallback(
            agent,
            turn_input,
            text_fallback=turn_prompt_str,
            deps=DesignContext(
                {s.index: tuple(c.index for c in s.cuts) for s in batch},
                batch_available,
                tuple(c.name for c in script.outline.characters),
                root_by_id=root_by_id,
                kind_by_id=kind_by_id,
                episode=episode.number,
                required_speakers=batch_required_speakers,
                required_scenes=batch_required_scenes,
                variants_by_parent=variants_ids_by_parent,
                world=script.outline.world,
                visual_cut_indices=batch_visual_cut_indices,
                name_by_id=outline_names,
                cut_source_texts=batch_cut_source_texts,
            ),
            message_history=history or None,
            usage=usage,
        )
        batch_sent_keys: set[tuple[str, str]] = set()
        if fell_back:
            vision_disabled = True
        else:
            for key_id, _label, url in selected_visuals:
                batch_sent_keys.add((key_id, url))
        new_msgs = result.new_messages()
        if len(new_msgs) == 2:
            turn_msgs = list(new_msgs)
        else:
            turn_msgs = [
                ModelRequest(parts=[UserPromptPart(content=effective_input)]),
                ModelResponse(parts=[TextPart(content=result.output.model_dump_json())]),
            ]
        history_turns.append((turn_msgs, batch_sent_keys))
        if len(history_turns) > max_history_batches:
            history_turns = history_turns[-max_history_batches:]
            history_trimmed = True

        batch_designs = {segment.id: segment for segment in result.output.segments}
        designs.update(batch_designs)
        for seg_design in result.output.segments:
            for aid in seg_design.references:
                root = root_by_id.get(aid, aid)
                if root != aid:
                    active_variants[root] = aid
                else:
                    active_variants.pop(root, None)
        for seg_in_batch in batch:
            seg_d = batch_designs.get(seg_in_batch.index)
            if seg_d is None:
                continue
            if len(seg_in_batch.distinct_scene_ids) == 1 and seg_d.sceneLayout.strip():
                scene_layouts_by_id[seg_in_batch.scene.sceneId] = seg_d.sceneLayout.strip()
        last_segment = batch[-1]
        ending_scene = last_segment.ending_scene
        last_design = designs[last_segment.index]
        last_cut_obj = max(last_design.cuts, key=lambda c: c.index) if last_design.cuts else None
        ending_layout = scene_layouts_by_id.get(ending_scene.sceneId) or last_design.sceneLayout
        if ending_scene.sceneId not in scene_layouts_by_id and last_design.sceneLayout.strip():
            scene_layouts_by_id[ending_scene.sceneId] = last_design.sceneLayout.strip()
        previous_blocking = {
            "segmentId": last_segment.index,
            "sceneId": ending_scene.sceneId,
            "scene": scene_names.get(ending_scene.sceneId, ending_scene.sceneId),
            "sceneLayout": ending_layout,
            "lastCutShot": _clip_text(last_cut_obj.shot, 240) if last_cut_obj else "",
            "sceneLayoutsBySceneId": dict(scene_layouts_by_id),
            "activeVariants": dict(active_variants),
        }
        if on_batch_complete is not None:
            await on_batch_complete(
                batch_idx, total_batches, batch, batch_designs, previous_blocking
            )
    return designs


async def storyboard_episode(
    model: Model,
    episode: Episode,
    script: ScriptResult,
    assets: AssetResult,
    *,
    feedback: str = "",
    initial_blocking: dict | None = None,
    start_batch_index: int = 1,
    usage: RunUsage | None = None,
    on_progress: ProgressCallback | None = None,
    on_batch_ready: BatchReadyCallback | None = None,
) -> EpisodeStoryboard:
    catalog = {asset.id: asset for asset in assets.assets}
    if not catalog:
        raise ValueError(f"第 {episode.number} 集分镜生成失败：项目资产表为空，请先识别或新增资产。")
    used = episode_asset_ids(episode)
    missing = [asset_id for asset_id in used if asset_id not in catalog]
    if missing:
        logger.info(
            "storyboard_episode_skipped_missing_assets",
            episode=episode.number,
            missing=missing,
        )

    names = {
        **{card.id: card.name for card in script.outline.characters},
        **{card.id: card.name for card in script.outline.scenes},
        **{prop.id: prop.name for prop in script.outline.props},
    }
    cap = script.settings.maxSegmentDuration
    segments = split_episode(episode, cap)

    async def _handle_batch(
        batch_idx: int,
        total_batches: int,
        batch_segments: list[Segment],
        batch_designs: dict[int, SegmentDesign],
        next_blocking: dict,
    ) -> None:
        if on_batch_ready is None:
            return
        batch_clips = _build_storyboard_clips(
            batch_segments,
            batch_designs,
            script=script,
            assets=assets,
            catalog=catalog,
            names=names,
        )
        await on_batch_ready(batch_idx, total_batches, batch_clips, next_blocking)

    designs = await write_designs(
        model,
        episode,
        segments,
        script,
        assets=assets,
        feedback=feedback,
        initial_blocking=initial_blocking,
        start_batch_index=start_batch_index,
        usage=usage,
        on_progress=on_progress,
        on_batch_complete=_handle_batch if on_batch_ready is not None else None,
    )

    designed_segments = [s for s in segments if s.index in designs]
    clips = _build_storyboard_clips(
        designed_segments,
        designs,
        script=script,
        assets=assets,
        catalog=catalog,
        names=names,
    )
    referenced_in_episode = [aid for clip in clips for aid in clip.assetIds]
    episode_asset_refs = list(dict.fromkeys([*used, *referenced_in_episode]))
    return EpisodeStoryboard(
        number=episode.number,
        assets=[
            StoryboardAssetRef(
                id=aid,
                kind=_asset_kind(aid, catalog),
                name=_display_asset_name(aid, catalog, names),
            )
            for aid in episode_asset_refs
            if aid in catalog
        ],
        clips=clips,
    )


async def storyboard(
    model: Model,
    script: ScriptResult,
    assets: AssetResult,
    only_episode: int | None = None,
    *,
    feedback: str = "",
    usage: RunUsage | None = None,
    on_progress: ProgressCallback | None = None,
) -> StoryboardResult:
    episodes = [
        await storyboard_episode(
            model,
            ep,
            script,
            assets,
            feedback=feedback,
            usage=usage,
            on_progress=on_progress,
        )
        for ep in script.episodes
        if only_episode is None or ep.number == only_episode
    ]
    if not episodes:
        raise ValueError(f"剧本里没有第 {only_episode} 集。")
    return StoryboardResult(settings=script.settings, episodes=episodes)


@dataclass(frozen=True)
class GeneratedClipSpec:
    prompt: str
    references: list[StoryboardReference]
    blocking: str
    cuts: list[StoryboardCut]
    duration_seconds: int


class FreeformCutDesign(Record):
    index: int
    seconds: Annotated[float, Field(gt=0, le=10)]
    shotSize: ShotSize
    camera: CameraMove
    lens: str = ""
    shot: Text
    dialogue: str = ""
    sfx: str = ""
    framePrompt: Text


class FreeformClipDesign(Record):
    references: list[str] = Field(default_factory=list, max_length=6)
    sceneLayout: Text
    soundscape: str = ""
    music: str = ""
    cuts: Annotated[list[FreeformCutDesign], Field(min_length=1, max_length=12)]

    @property
    def blocking(self) -> str:
        return _render_spatial_composition(self.sceneLayout)


@dataclass(frozen=True)
class FreeformClipContext:
    allowed_refs: frozenset[str]
    require_refs: bool
    root_by_id: dict[str, str]
    kind_by_id: dict[str, Literal["character", "scene", "prop"]]
    forbidden_names: tuple[str, ...]
    min_cuts: int
    max_cuts: int
    world: World | None = None
    name_by_id: dict[str, str] = field(default_factory=dict)
    locked_char_names: tuple[str, ...] = ()
    locked_bound_names: tuple[str, ...] = ()


_FREEFORM_CLIP_INSTRUCTIONS = (
    "你是 FrameDrama 影视短剧分镜导演，负责为单集分镜重写或新增一个高质量视频片段的镜头设计。\n"
    "请严格按输入中的目标时长（durationSeconds）、推荐镜次范围（cutCountRange）、"
    "上下文片段与导演要求输出 JSON：\n"
    "- 若输入提供了 availableAssets（非空），请从中选出本片段真正出镜的 1–6 个资产/变体编号填入 references；"
    "同一角色/场景/道具严禁同时选中主设定与变体，尽量包含场景与出镜人物。\n"
    "- 若输入提供了 lockedReferenceSlots（锁定当前参考素材），则 references 留空数组 []，"
    "画面与人物调度必须严格围绕已锁定的参考素材展开。\n"
    "- sceneLayout 只写本段场景的纯静态固定空间格局与主光方向"
    "（门窗、家具、地标的左右前后关系及主光源方向），程序会把它和视觉风格合并放到顶部锚点以防跳轴。\n"
    "- 视频模型在独立片段间无状态，完全看不到前后片段的画面："
    "sceneLayout 必须 100% 独立自洽，"
    "严禁出现「承接上段 / 紧接前段 / 上一段 / 刚才」等跨段元指代，"
    "也严禁写时间推进词（随后/接着/之后）与人物站位/移动动态。\n"
    "- cuts 数量必须在 cutCountRange 内（30 秒推荐 5–7 镜，每镜约 4–6 秒；15 秒约 3–4 镜），"
    "各镜 seconds 之和应接近 durationSeconds。\n"
    "- lens 填简洁焦段与景深（如 35mm 广角、50mm 标准、85mm 浅景深）；shot 写成自然流畅的导演句，"
    "融合主体动作、机位视角/视线落点与必要局部光影变化。涉及已选资产时必须直接写精确角色名/道具名/场景名"
    "（程序会自动绑定为 @[图片N]），严禁使用「男人/女人/男子/女子/老人」等泛称，"
    "也不要重复编造参考图已锁定的外貌服装细节；仍严禁手写秒数/时间范围、镜头编号或 @[图片N] 标记。\n"
    "- 若本镜有对白，在 dialogue 填「角色 情绪：{对白内容}」（无情绪写「角色：{对白内容}」，"
    "画外音写「画外音，情绪：{对白内容}」）；"
    "无对白则 dialogue 留空字符串；sfx 填简洁动作音效（不带 <>）；soundscape 填整段环境声（不带 <>）。\n"
    "- 若存在 prevClip / nextClip：同场景连续时，本段第 1 镜必须用具体写实画面承接 prevClip.lastCut "
    "的 180° 左右屏位、人物朝向与尾姿，并沿用相同的固定空间朝向（门窗与主光方向不镜像翻转）；"
    "尾镜自然为 nextClip.firstCut 留出衔接且严禁提前偷跑后段动作。"
    "绝不在 sceneLayout 或 shot 中出现「承接上段/延续上一镜/上一段/上一镜」等跨段元指代。\n"
    "- 若本次同时传入了场景/角色/道具的实际参考图，则实图为最高视觉权威："
    "sceneLayout 与各镜头的左右布局、门窗陈设、材质色调、主光源方向、"
    "角色服装及道具外观必须 100% 忠实于实图。\n"
    "- 若输入有 directorFeedback，必须优先落实其中的构图、运镜、光影、节奏或服装/变体要求。"
)


def _verify_freeform_clip(
    ctx: RunContext[FreeformClipContext], design: FreeformClipDesign
) -> FreeformClipDesign:
    if ctx.deps.require_refs:
        if not design.references:
            raise ModelRetry("references 不能为空，请至少选择本段需要的场景或角色资产。")
        unknown = [aid for aid in design.references if aid not in ctx.deps.allowed_refs]
        if unknown:
            raise ModelRetry(f"references 包含不存在的资产编号：{unknown}")
        if len(set(design.references)) != len(design.references):
            raise ModelRetry("references 存在重复项，请去重。")
        roots = [ctx.deps.root_by_id.get(aid, aid) for aid in design.references]
        if len(set(roots)) != len(roots):
            raise ModelRetry("同一角色/场景/道具在单段内只能选 1 个版本（主图或其中一个变体），不能同时选。")
    spatial_err = _validate_static_spatial_fields(design.sceneLayout)
    if spatial_err:
        raise ModelRetry(spatial_err)
    if not (ctx.deps.min_cuts <= len(design.cuts) <= ctx.deps.max_cuts):
        raise ModelRetry(
            f"镜头数量（cuts）需在 {ctx.deps.min_cuts}–{ctx.deps.max_cuts} 之间以匹配目标时长，"
            f"当前为 {len(design.cuts)}。"
        )
    design.sceneLayout = normalize_zh_punctuation(design.sceneLayout)

    if ctx.deps.require_refs:
        bound_char_names: list[str] = []
        bound_all_names: list[str] = []
        for aid in design.references:
            root_id = ctx.deps.root_by_id.get(aid, aid)
            bound_name = ctx.deps.name_by_id.get(root_id) or ctx.deps.name_by_id.get(aid) or ""
            if bound_name:
                if bound_name not in bound_all_names:
                    bound_all_names.append(bound_name)
                is_char = ctx.deps.kind_by_id.get(aid, _asset_kind(aid)) == "character"
                if is_char and bound_name not in bound_char_names:
                    bound_char_names.append(bound_name)
    else:
        bound_char_names = list(ctx.deps.locked_char_names)
        bound_all_names = list(ctx.deps.locked_bound_names)

    for cut in design.cuts:
        bad_shot_meta = _SHOT_CROSS_CLIP_META_RE.search(cut.shot)
        if bad_shot_meta:
            raise ModelRetry(
                f"镜头 {cut.index} 的「画面」出现了跨段元指代「{bad_shot_meta.group(0)}」。"
                "视频模型看不到前后片段画面，请删掉该词，改用具体写实画面描述当前站位与尾姿。"
            )
        if bound_char_names:
            bad_generic = _find_generic_person_ref(cut.shot, bound_all_names)
            if bad_generic:
                raise ModelRetry(
                    f"镜头 {cut.index} 的「画面」使用了泛称「{bad_generic}」，"
                    f"请直接写已绑定角色的精确姓名（{'、'.join(bound_char_names)}），"
                    "不要用「男人/女人/老人」等泛称。"
                )
        if _SHOT_TIME_POLLUTION.search(cut.shot):
            stripped = _strip_shot_time_pollution(cut.shot)
            if not stripped or _SHOT_TIME_POLLUTION.search(stripped):
                raise ModelRetry(f"镜头 {cut.index} 的 shot 中出现了时间/秒数，请删掉。")
            cut.shot = stripped
        for label, value in (
            ("画面", cut.shot),
            ("焦距", cut.lens),
            ("音效", cut.sfx),
        ):
            if _SHOT_PROTOCOL_POLLUTION.search(value):
                raise ModelRetry(
                    f"镜头 {cut.index} 的「{label}」中出现了协议标记，"
                    "请只写精确资产名，@[图片N] 由程序自动绑定。"
                )
        if ctx.deps.world is not None:
            taboos = detect_world_taboos(cut.shot, ctx.deps.world)
            if taboos:
                raise ModelRetry(
                    f"镜头 {cut.index} 的 shot 中出现了不符合世界观（{ctx.deps.world.era}）的时代外物件"
                    f"「{'、'.join(taboos)}」，请改写。"
                )
        cut.shot = normalize_zh_punctuation(cut.shot)
        cut.lens = normalize_zh_punctuation(cut.lens)
        cut.sfx = normalize_zh_punctuation(cut.sfx)
        cut.framePrompt = normalize_zh_punctuation(cut.framePrompt)
    return design


def _cut_count_range(duration_seconds: int) -> tuple[int, int]:
    clamped = max(4, min(30, int(duration_seconds)))
    if clamped <= 8:
        return 1, 2
    if clamped <= 12:
        return 2, 4
    if clamped <= 18:
        return 3, 5
    if clamped <= 24:
        return 4, 6
    return 5, 7


def _compose_freeform_seedance(
    design: FreeformClipDesign,
    *,
    script: ScriptResult,
    assets: AssetResult,
    slot_headers: list[str],
    ordered_asset_ids: list[str],
    duration_seconds: int | None = None,
    slot_asset_pairs: Sequence[tuple[int, str]] | None = None,
    extra_name_to_slot: Sequence[tuple[str, str]] = (),
) -> str:
    catalog = {asset.id: asset for asset in assets.assets}
    names = {
        **{card.id: card.name for card in script.outline.characters},
        **{card.id: card.name for card in script.outline.scenes},
        **{prop.id: prop.name for prop in script.outline.props},
    }
    voices = {asset.id: asset.voice for asset in assets.assets if asset.voice}

    pairs = list(slot_asset_pairs) if slot_asset_pairs is not None else list(enumerate(ordered_asset_ids, 1))
    blocks: list[str] = list(slot_headers)

    slot_mapping: dict[str, str] = {}
    freeform_prop_candidates: list[tuple[str, str, str]] = []
    for idx, aid in pairs:
        token = f"@[图片{idx}]"
        asset = catalog.get(aid)
        root_id = _root_id(aid, catalog)
        display = _display_asset_name(aid, catalog, names)
        base_name = names.get(root_id) or (asset.name if asset else "")
        raw_name = asset.name if asset else ""
        candidates = [display, base_name, raw_name]
        if raw_name and "（" in raw_name:
            candidates.append(raw_name.split("（", 1)[0])
        for cand in candidates:
            cleaned = (cand or "").strip()
            if len(cleaned) >= 2:
                slot_mapping.setdefault(cleaned, token)
        if _asset_kind(aid, catalog) == "prop":
            for src_name in (base_name, raw_name):
                if src_name:
                    freeform_prop_candidates.append((root_id, src_name, token))
    for name, token in extra_name_to_slot:
        if len(name.strip()) >= 2:
            slot_mapping.setdefault(name.strip(), token)
    _register_unambiguous_prop_aliases(slot_mapping, freeform_prop_candidates)
    name_to_slot = sorted(slot_mapping.items(), key=lambda pair: len(pair[0]), reverse=True)

    style = script.settings.visualStyleLabel or script.settings.visualStyle
    scene_anchor = _bind_slot_tokens(design.blocking, name_to_slot)
    blocks.extend(["", _format_style_and_scene_line(style, scene_anchor)])

    dialogue_lines = [
        (shot.dialogue or "").strip()
        for shot in design.cuts
        if (shot.dialogue or "").strip()
        and (shot.dialogue or "").strip().rstrip("。") != "无台词"
    ]
    joined_dialogue = "\n".join(dialogue_lines)
    voiced: list[str] = []
    if dialogue_lines:
        seen_voice_roots: set[str] = set()
        all_char_voiced: list[tuple[str, str]] = []
        for idx, aid in pairs:
            root_id = _root_id(aid, catalog)
            if _asset_kind(aid, catalog) != "character" or root_id in seen_voice_roots:
                continue
            voice_text = voices.get(aid) or voices.get(root_id)
            if voice_text:
                seen_voice_roots.add(root_id)
                char_name = names.get(root_id) or (catalog[aid].name if aid in catalog else "")
                all_char_voiced.append((char_name, f"@[图片{idx}]：{voice_text}"))
        matched_voiced = [
            line for char_name, line in all_char_voiced if char_name and char_name in joined_dialogue
        ]
        voiced = matched_voiced or [line for _, line in all_char_voiced]
    if voiced:
        blocks.extend(["", "角色音色：", *voiced])

    blocks.extend(["", "分镜时间轴："])
    ordered_cuts = sorted(design.cuts, key=lambda item: item.index)
    time_ranges = _cut_time_ranges(
        [shot.seconds for shot in ordered_cuts],
        total_seconds=duration_seconds,
    )
    for shot, (start_s, end_s) in zip(ordered_cuts, time_ranges, strict=False):
        dialogue_segment = _bind_freeform_dialogue_line(shot.dialogue, name_to_slot)
        blocks.append(
            _format_cut_line(
                start_s,
                end_s,
                shot.shotSize,
                shot.camera,
                shot.lens,
                _bind_slot_tokens(shot.shot, name_to_slot),
                dialogue_segment,
                shot.sfx,
            )
        )

    tail_lines: list[str] = []
    if design.soundscape.strip():
        sound_clean = design.soundscape.strip().strip("<>《》").rstrip("。；; ")
        if sound_clean and not _EMPTY_SFX_RE.match(sound_clean):
            tail_lines.append(f"环境声：<{sound_clean}>")
    if design.music.strip() and script.settings.backgroundMusic:
        music_clean = design.music.strip().strip("()（）").rstrip("。；; ")
        if music_clean and not _EMPTY_SFX_RE.match(music_clean):
            tail_lines.append(f"背景音乐：({music_clean})")

    world = script.outline.world
    constraints = list(CONSTRAINTS)
    if not script.settings.backgroundMusic:
        constraints.append("不生成背景音乐，仅保留对白、环境音与动作音效")
    if world:
        constraints.extend(_world_exclusions(world))
    unique_constraints = [c.strip().rstrip("。；; ") for c in dict.fromkeys(constraints) if c and c.strip()]
    tail_lines.append(f"约束：{'；'.join(unique_constraints)}。")
    blocks.extend(["", *tail_lines])
    return "\n".join(blocks).lstrip("\n")


def _build_all_asset_options(
    assets: AssetResult, script: ScriptResult
) -> tuple[list[dict], frozenset[str], dict[str, str]]:
    outline_names = {
        **{card.id: card.name for card in script.outline.characters},
        **{card.id: card.name for card in script.outline.scenes},
        **{prop.id: prop.name for prop in script.outline.props},
    }
    characters_by_id = {card.id: card for card in script.outline.characters}
    catalog = {a.id: a for a in assets.assets}
    root_by_id = {a.id: _root_id(a.id, catalog) for a in assets.assets}
    options: list[dict] = []
    for a in assets.assets:
        entry: dict = {
            "id": a.id,
            "name": outline_names.get(a.parentId or a.id, a.name),
            "kind": a.kind,
            "description": _clip_text(a.description, 100),
        }
        if a.kind == "character" and not a.parentId:
            char_card = characters_by_id.get(a.id)
            if char_card is not None:
                if char_card.gender != "未知":
                    entry["gender"] = char_card.gender
                if char_card.age.strip():
                    entry["age"] = char_card.age.strip()
        if a.parentId:
            entry["parentId"] = a.parentId
            entry["variantLabel"] = a.variantLabel
        options.append(entry)
    return options, frozenset(catalog.keys()), root_by_id


async def _run_freeform_clip_agent(
    model: Model,
    *,
    script: ScriptResult,
    episode: Episode,
    assets: AssetResult,
    duration_seconds: int,
    feedback: str,
    locked_references: list[dict] | None,
    current_prompt: str = "",
    prev_clip: dict | None = None,
    next_clip: dict | None = None,
    usage: RunUsage | None = None,
) -> GeneratedClipSpec:
    catalog = {a.id: a for a in assets.assets}
    outline_names = {
        **{card.id: card.name for card in script.outline.characters},
        **{card.id: card.name for card in script.outline.scenes},
        **{prop.id: prop.name for prop in script.outline.props},
    }
    min_cuts, max_cuts = _cut_count_range(duration_seconds)
    use_locked = locked_references is not None

    if use_locked:
        available_options: list[dict] = []
        allowed_refs: frozenset[str] = frozenset()
        root_by_id: dict[str, str] = {}
        img_n = vid_n = aud_n = 0
        locked_slot_entries: list[tuple[str, str]] = []
        locked_slot_payload: list[dict] = []
        locked_image_codes: list[str] = []
        locked_image_slots: list[tuple[int, str]] = []
        locked_name_to_slot: dict[str, str] = {}
        locked_char_names: list[str] = []
        locked_bound_names: list[str] = []
        freeform_visual_candidates: list[tuple[str, str, str, str]] = []
        for raw_ref in locked_references:
            if not isinstance(raw_ref, dict):
                continue
            media_kind = str(raw_ref.get("mediaKind") or "").strip().lower()
            if media_kind not in ("image", "video", "audio"):
                raw_kind = str(raw_ref.get("kind") or "").strip().lower()
                media_kind = raw_kind if raw_kind in ("video", "audio") else "image"
            ref_name = str(raw_ref.get("name") or raw_ref.get("assetCode") or "参考素材").strip()
            ref_code = str(raw_ref.get("assetCode") or raw_ref.get("assetId") or "").strip()
            raw_asset_kind = str(raw_ref.get("kind") or "").strip().lower()
            if media_kind == "video":
                vid_n += 1
                slot = f"@[视频{vid_n}]"
                locked_slot_entries.append((slot, "video"))
            elif media_kind == "audio":
                aud_n += 1
                slot = f"@[音频{aud_n}]"
                locked_slot_entries.append((slot, "audio"))
            else:
                img_n += 1
                slot = f"@[图片{img_n}]"
                raw_media_url = str(raw_ref.get("mediaUrl") or "").strip()
                if ref_code in catalog:
                    locked_image_codes.append(ref_code)
                    locked_image_slots.append((img_n, ref_code))
                    asset_kind = _asset_kind(ref_code, catalog)
                    locked_slot_entries.append((slot, asset_kind))
                    cand_url = raw_media_url or catalog[ref_code].imageUrl.strip()
                    if _is_http_image_url(cand_url):
                        freeform_visual_candidates.append(
                            (slot, asset_kind, f"{slot}（{ref_name}）", cand_url)
                        )
                    root_id = _root_id(ref_code, catalog)
                    root_name = outline_names.get(root_id, "")
                    for cand in (ref_name, root_name, catalog[ref_code].name):
                        cleaned = cand.strip()
                        if cleaned:
                            if cleaned not in locked_bound_names:
                                locked_bound_names.append(cleaned)
                            if len(cleaned) >= 2:
                                locked_name_to_slot.setdefault(cleaned, slot)
                    if asset_kind == "character":
                        char_label = root_name or ref_name
                        if char_label and char_label not in locked_char_names:
                            locked_char_names.append(char_label)
                else:
                    fallback_kind = (
                        raw_asset_kind if raw_asset_kind in ("character", "scene", "prop") else "other"
                    )
                    locked_slot_entries.append((slot, fallback_kind))
                    if _is_http_image_url(raw_media_url):
                        freeform_visual_candidates.append(
                            (slot, fallback_kind, f"{slot}（{ref_name}）", raw_media_url)
                        )
                    if ref_name:
                        if ref_name not in locked_bound_names:
                            locked_bound_names.append(ref_name)
                        if len(ref_name) >= 2:
                            locked_name_to_slot.setdefault(ref_name, slot)
                        if raw_asset_kind == "character" and ref_name not in locked_char_names:
                            locked_char_names.append(ref_name)
            locked_slot_payload.append({"slot": slot, "name": ref_name, "mediaKind": media_kind})
        locked_slot_headers = _format_grouped_slot_headers(locked_slot_entries)
    else:
        available_options, allowed_refs, root_by_id = _build_all_asset_options(assets, script)
        locked_slot_headers = []
        locked_slot_payload = []
        locked_image_codes = []
        locked_image_slots = []
        locked_name_to_slot = {}
        locked_char_names = []
        locked_bound_names = []
        ep_assets = [a for a in assets.assets if episode.number in (a.episodeNumbers or [])]
        other_assets = [a for a in assets.assets if episode.number not in (a.episodeNumbers or [])]
        freeform_visual_candidates = []
        for a in [*ep_assets, *other_assets]:
            if not _is_http_image_url(a.imageUrl):
                continue
            kind_zh = _KIND_ZH.get(a.kind, "素材")
            disp = _display_asset_name(a.id, catalog, outline_names)
            freeform_visual_candidates.append(
                (a.id, a.kind, f"{a.id}（{disp} · {kind_zh}）", a.imageUrl)
            )

    payload: dict = {
        "episode": episode.number,
        "episodeTitle": episode.title,
        "episodeSummary": episode.summary,
        "durationSeconds": duration_seconds,
        "cutCountRange": {"min": min_cuts, "max": max_cuts},
        "settings": {
            **script.settings.llm_dump(),
            "world": script.outline.world.model_dump() if script.outline.world else None,
        },
    }
    if use_locked:
        payload["lockedReferenceSlots"] = locked_slot_payload
    else:
        payload["availableAssets"] = available_options
    kind_by_id: dict[str, Literal["character", "scene", "prop"]] = {
        aid: _asset_kind(aid, catalog) for aid in catalog
    }

    def _neighbor_payload(clip_ctx: dict, *, role: Literal["prev", "next"]) -> dict:
        out: dict[str, Any] = {}
        if clip_ctx.get("clipIndex") is not None:
            out["clipIndex"] = clip_ctx["clipIndex"]
        scene_codes = clip_ctx.get("sceneCodes")
        if isinstance(scene_codes, list) and scene_codes:
            out["sceneCodes"] = scene_codes
        layout = str(
            clip_ctx.get("sceneLayout")
            or _extract_scene_layout_anchor(str(clip_ctx.get("blocking") or ""))
        ).strip()
        if layout:
            out["sceneLayout"] = layout
        if role == "prev":
            last_cut = str(clip_ctx.get("lastCut") or "").strip()
            if last_cut:
                out["lastCut"] = last_cut
        else:
            first_cut = str(clip_ctx.get("firstCut") or "").strip()
            if first_cut:
                out["firstCut"] = first_cut
        if not out.get("lastCut") and not out.get("firstCut"):
            excerpt_text = str(clip_ctx.get("promptExcerpt") or "").strip()
            if excerpt_text:
                out["promptExcerpt"] = excerpt_text
        return out

    if current_prompt.strip():
        payload["currentPrompt"] = current_prompt.strip()
    if prev_clip:
        payload["prevClip"] = _neighbor_payload(prev_clip, role="prev")
    if next_clip:
        payload["nextClip"] = _neighbor_payload(next_clip, role="next")
    if feedback.strip():
        payload["directorFeedback"] = feedback.strip()

    agent = Agent(
        model,
        deps_type=FreeformClipContext,
        output_type=PromptedOutput(FreeformClipDesign),
        instructions=_FREEFORM_CLIP_INSTRUCTIONS,
        model_settings=MODEL_SETTINGS,
        retries=3,
    )
    agent.output_validator(_verify_freeform_clip)
    freeform_prompt_str = prompt(payload)
    freeform_visuals = _select_visual_entries(
        freeform_visual_candidates, limit=MAX_VISUAL_REF_IMAGES
    )
    freeform_input = _build_multimodal_user_input(freeform_prompt_str, freeform_visuals)
    result, _effective, _fell_back = await _run_agent_with_visual_fallback(
        agent,
        freeform_input,
        text_fallback=freeform_prompt_str,
        deps=FreeformClipContext(
            allowed_refs=allowed_refs,
            require_refs=not use_locked and bool(allowed_refs),
            root_by_id=root_by_id,
            kind_by_id=kind_by_id,
            forbidden_names=tuple(c.name for c in script.outline.characters),
            min_cuts=min_cuts,
            max_cuts=max_cuts,
            world=script.outline.world,
            name_by_id=outline_names,
            locked_char_names=tuple(locked_char_names),
            locked_bound_names=tuple(locked_bound_names),
        ),
        usage=usage,
    )
    design = result.output

    if use_locked:
        slot_headers = locked_slot_headers
        ordered_ids = locked_image_codes
        refs_out: list[StoryboardReference] = []
        slot_pairs: list[tuple[int, str]] | None = locked_image_slots
        extra_slots = sorted(locked_name_to_slot.items(), key=lambda pair: len(pair[0]), reverse=True)
    else:
        ordered_ids = _reference_order(design.references, catalog)
        slot_headers = _format_grouped_slot_headers(
            [(f"@[图片{num}]", _asset_kind(aid, catalog)) for num, aid in enumerate(ordered_ids, 1)]
        )
        refs_out = [
            StoryboardReference(
                index=pos + 1,
                assetId=aid,
                name=_display_asset_name(aid, catalog, outline_names),
                kind=_asset_kind(aid, catalog),
            )
            for pos, aid in enumerate(ordered_ids)
        ]
        slot_pairs = None
        extra_slots = []

    final_prompt = _compose_freeform_seedance(
        design,
        script=script,
        assets=assets,
        slot_headers=slot_headers,
        ordered_asset_ids=ordered_ids,
        duration_seconds=duration_seconds,
        slot_asset_pairs=slot_pairs,
        extra_name_to_slot=extra_slots,
    )
    cuts_out = [
        StoryboardCut(
            index=idx,
            seconds=round(float(cut.seconds), 1),
            shotSize=cut.shotSize,
            camera=cut.camera,
            framePrompt=cut.framePrompt,
            beats=(1, 1),
        )
        for idx, cut in enumerate(sorted(design.cuts, key=lambda c: c.index), 1)
    ]
    return GeneratedClipSpec(
        prompt=final_prompt,
        references=refs_out,
        blocking=design.blocking,
        cuts=cuts_out,
        duration_seconds=duration_seconds,
    )


async def regenerate_clip_storyboard(
    model: Model,
    *,
    script: ScriptResult,
    episode: Episode,
    assets: AssetResult,
    clip_index: int,
    clip_beats: tuple[int, int] | None,
    duration_seconds: int,
    current_prompt: str,
    current_references: list[dict],
    refresh_references: bool = True,
    feedback: str = "",
    prev_clip: dict | None = None,
    next_clip: dict | None = None,
    usage: RunUsage | None = None,
    on_progress: ProgressCallback | None = None,
) -> GeneratedClipSpec:
    await _notify(on_progress, 1, 2, f"正在重生成片段 {clip_index} 分镜设计", 35)
    cap = script.settings.maxSegmentDuration
    segments = split_episode(episode, cap)
    matched_segment: Segment | None = None
    if clip_beats is not None:
        matched_segment = next((s for s in segments if s.beat_range == clip_beats), None)
    if matched_segment is None and 1 <= clip_index <= len(segments) and clip_beats is not None:
        matched_segment = segments[clip_index - 1]

    if refresh_references and matched_segment is not None:
        catalog = {a.id: a for a in assets.assets}
        names = {
            **{card.id: card.name for card in script.outline.characters},
            **{card.id: card.name for card in script.outline.scenes},
            **{prop.id: prop.name for prop in script.outline.props},
        }
        prev_layout_anchor = (
            _extract_scene_layout_anchor(
                str(prev_clip.get("sceneLayout") or prev_clip.get("blocking") or "")
            )
            if prev_clip
            else ""
        )
        prev_last_cut = str(prev_clip.get("lastCut") or "").strip() if prev_clip else ""
        prev_scene_codes = (
            [str(s) for s in prev_clip.get("sceneCodes", []) if str(s).strip()]
            if isinstance(prev_clip, dict) and isinstance(prev_clip.get("sceneCodes"), list)
            else []
        )
        prev_ending_scene_id = (
            prev_scene_codes[-1] if prev_scene_codes else matched_segment.scene.sceneId
        )
        initial_blocking = (
            {
                "segmentId": max(1, matched_segment.index - 1),
                "sceneId": prev_ending_scene_id,
                "scene": names.get(prev_ending_scene_id, prev_ending_scene_id),
                "sceneLayout": prev_layout_anchor,
                "lastCutShot": prev_last_cut,
            }
            if (prev_layout_anchor or prev_last_cut)
            else None
        )
        designs = await write_designs(
            model,
            episode,
            [matched_segment],
            script,
            assets=assets,
            feedback=feedback,
            initial_blocking=initial_blocking,
            next_clip_preview=next_clip,
            usage=usage,
        )
        design = designs[matched_segment.index]
        by_index = {cut.index: cut for cut in design.cuts}
        expanded = _expand_and_cap_references(design.references, matched_segment, catalog, cap=cap)
        await _notify(on_progress, 2, 2, f"片段 {clip_index} 分镜重生成完成", 95)
        return GeneratedClipSpec(
            prompt=compose_seedance(matched_segment, design, script, assets),
            references=_build_storyboard_references(expanded, catalog, names),
            blocking=design.blocking,
            cuts=[
                StoryboardCut(
                    index=cut.index,
                    seconds=cut.seconds,
                    shotSize=by_index[cut.index].shotSize,
                    camera=by_index[cut.index].camera,
                    framePrompt=by_index[cut.index].framePrompt,
                    beats=cut.beat_range,
                )
                for cut in matched_segment.cuts
            ],
            duration_seconds=int(round(matched_segment.seconds)),
        )

    spec = await _run_freeform_clip_agent(
        model,
        script=script,
        episode=episode,
        assets=assets,
        duration_seconds=duration_seconds,
        feedback=feedback,
        locked_references=None if refresh_references else current_references,
        current_prompt=current_prompt,
        prev_clip=prev_clip,
        next_clip=next_clip,
        usage=usage,
    )
    await _notify(on_progress, 2, 2, f"片段 {clip_index} 分镜重生成完成", 95)
    return spec


async def generate_new_clip_storyboard(
    model: Model,
    *,
    script: ScriptResult,
    episode: Episode,
    assets: AssetResult,
    duration_seconds: int,
    feedback: str = "",
    prev_clip: dict | None = None,
    next_clip: dict | None = None,
    usage: RunUsage | None = None,
    on_progress: ProgressCallback | None = None,
) -> GeneratedClipSpec:
    await _notify(on_progress, 1, 2, "正在结合上下文与资产设计新片段", 35)
    spec = await _run_freeform_clip_agent(
        model,
        script=script,
        episode=episode,
        assets=assets,
        duration_seconds=duration_seconds,
        feedback=feedback,
        locked_references=None,
        prev_clip=prev_clip,
        next_clip=next_clip,
        usage=usage,
    )
    await _notify(on_progress, 2, 2, "新片段分镜设计已完成", 95)
    return spec
