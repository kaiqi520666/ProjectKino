import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from pydantic_ai import Agent, AudioUrl, ImageUrl, UserContent, VideoUrl
from pydantic_ai.models import Model
from pydantic_ai.usage import RunUsage

from app.core.errors import AppError
from app.modules.canvas.schemas import CanvasGenerateReference, CanvasGenerateRequest

_LEGACY_REF_TOKEN_RE = re.compile(r"\{\{ref:([\w-]+)\}\}")
_TEXT_SLOT_TOKEN_RE = re.compile(r"@\[文本(\d+)\]")
_REMOVED_REF_TOKEN_RE = re.compile(r"@\[已移除:([^\]]+)\]")


def find_removed_prompt_refs(prompt: str) -> list[str]:
    if not prompt or "@[已移除:" not in prompt:
        return []
    seen: list[str] = []
    for match in _REMOVED_REF_TOKEN_RE.finditer(prompt):
        label = match.group(1).strip() or "素材"
        if label not in seen:
            seen.append(label)
    return seen


_CANVAS_TEXT_INSTRUCTIONS = (
    "你是 ProjectKino 画布创作助手，擅长图片、视频与音频反推提示词、"
    "视觉画面分析、影视短剧大纲、角色设定与分镜润色。"
    "当输入附带参考图片、视频或音频时，请仔细观察并倾听其中的人物外观、服饰、动作、景别、运镜节奏、"
    "场景光影、台词对白、人声情绪与背景音效细节。"
    "请严格按用户指令与参考上下文直接输出高质量的中文 Markdown 正文，"
    "不要输出无关寒暄或解释说明。"
)


@dataclass(frozen=True)
class ResolvedCanvasGeneration:
    resolved_prompt: str
    reference_urls: list[str]
    reference_video_urls: list[str]
    reference_audio_urls: list[str]
    reference_texts: list[dict[str, str]]
    reference_images: list[dict[str, str]]
    reference_videos: list[dict[str, str]] = field(default_factory=list)
    reference_audios: list[dict[str, str]] = field(default_factory=list)


def resolve_canvas_generation_inputs(body: CanvasGenerateRequest) -> ResolvedCanvasGeneration:
    removed_refs = find_removed_prompt_refs(body.prompt or "")
    if removed_refs:
        labels = "、".join(removed_refs[:3])
        raise AppError(
            400,
            "prompt_has_removed_reference",
            f"提示词包含已移除的引用（{labels}），请先删除或重新 @ 引用素材后再生成",
        )

    refs_by_id: dict[str, CanvasGenerateReference] = {ref.node_id: ref for ref in body.references}
    image_refs: list[CanvasGenerateReference] = []
    video_refs: list[CanvasGenerateReference] = []
    audio_refs: list[CanvasGenerateReference] = []
    text_refs: list[CanvasGenerateReference] = []
    image_index_by_node: dict[str, int] = {}
    video_index_by_node: dict[str, int] = {}
    audio_index_by_node: dict[str, int] = {}

    if body.kind == "image":
        for ref in body.references:
            if ref.kind in ("video", "audio"):
                raise AppError(
                    400,
                    "unsupported_image_reference",
                    "图片生成节点仅支持连接文本或图片节点，请先断开视频/音频连线",
                )
            if ref.kind == "image" and not (ref.media_url or "").strip():
                name = ref.title.strip() or "图片"
                raise AppError(
                    400,
                    "upstream_media_missing",
                    f"上游「{name}」尚未生成或上传图片，请先完成生成或断开连线",
                )
            if ref.kind == "image" and ref.media_url:
                image_refs.append(ref)
                image_index_by_node[ref.node_id] = len(image_refs)
            elif ref.kind == "text":
                text_refs.append(ref)
    elif body.kind == "video":
        kind_labels = {"image": "图片", "video": "视频", "audio": "音频"}
        for ref in body.references:
            if ref.kind in ("image", "video", "audio") and not (ref.media_url or "").strip():
                label = kind_labels[ref.kind]
                name = ref.title.strip() or label
                raise AppError(
                    400,
                    "upstream_media_missing",
                    f"上游「{name}」尚未生成或上传{label}，请先完成生成或断开连线",
                )
            if ref.kind == "image" and ref.media_url:
                image_refs.append(ref)
                image_index_by_node[ref.node_id] = len(image_refs)
            elif ref.kind == "video" and ref.media_url:
                video_refs.append(ref)
                video_index_by_node[ref.node_id] = len(video_refs)
            elif ref.kind == "audio" and ref.media_url:
                audio_refs.append(ref)
                audio_index_by_node[ref.node_id] = len(audio_refs)
            elif ref.kind == "text":
                text_refs.append(ref)
    else:
        for ref in body.references:
            if ref.kind == "image" and ref.media_url:
                image_refs.append(ref)
                image_index_by_node[ref.node_id] = len(image_refs)
            elif ref.kind == "video" and ref.media_url:
                video_refs.append(ref)
                video_index_by_node[ref.node_id] = len(video_refs)
            elif ref.kind == "audio" and ref.media_url:
                audio_refs.append(ref)
                audio_index_by_node[ref.node_id] = len(audio_refs)
            elif ref.kind == "text":
                text_refs.append(ref)

    referenced_text_ids: set[str] = set()

    def _replace_text_slot(match: re.Match[str]) -> str:
        idx = int(match.group(1)) - 1
        if 0 <= idx < len(text_refs):
            ref = text_refs[idx]
            if (ref.text or "").strip():
                referenced_text_ids.add(ref.node_id)
                return (ref.text or "").strip()
            return ref.title or ""
        return match.group(0)

    def _replace_legacy_ref(match: re.Match[str]) -> str:
        node_id = match.group(1)
        ref = refs_by_id.get(node_id)
        if ref is None:
            return ""
        if ref.kind == "image" and node_id in image_index_by_node:
            return f"@[图片{image_index_by_node[node_id]}]"
        if ref.kind == "video" and node_id in video_index_by_node:
            return f"@[视频{video_index_by_node[node_id]}]"
        if ref.kind == "audio" and node_id in audio_index_by_node:
            return f"@[音频{audio_index_by_node[node_id]}]"
        if ref.kind == "text" and (ref.text or "").strip():
            referenced_text_ids.add(node_id)
            return (ref.text or "").strip()
        return ref.title or ""

    resolved = _TEXT_SLOT_TOKEN_RE.sub(_replace_text_slot, body.prompt or "")
    resolved = _LEGACY_REF_TOKEN_RE.sub(_replace_legacy_ref, resolved).strip()

    unreferenced_text_refs = [
        ref
        for ref in text_refs
        if ref.node_id not in referenced_text_ids and (ref.text or "").strip()
    ]
    reference_texts = [
        {"title": ref.title or "参考文本", "text": (ref.text or "").strip()}
        for ref in unreferenced_text_refs
    ]

    # For image/video generation, if user connected upstream text nodes without using @mention,
    # append them cleanly so connected text context is never silently dropped.
    if body.kind in ("image", "video") and unreferenced_text_refs:
        prefix = "\n".join((ref.text or "").strip() for ref in unreferenced_text_refs)
        resolved = f"{prefix}\n{resolved}".strip() if resolved else prefix

    if body.kind in ("image", "video") and not resolved:
        raise AppError(400, "prompt_missing", "请输入提示词或连接包含文本内容的参考节点")
    if (
        not resolved
        and not reference_texts
        and not image_refs
        and not video_refs
        and not audio_refs
    ):
        raise AppError(400, "prompt_missing", "请输入提示词或连接包含内容的参考节点")

    reference_images = [
        {
            "index": str(idx),
            "title": ref.title or f"图片{idx}",
            "url": ref.media_url,
        }
        for idx, ref in enumerate(image_refs, start=1)
        if ref.media_url
    ]
    reference_videos = [
        {
            "index": str(idx),
            "title": ref.title or f"视频{idx}",
            "url": ref.media_url,
        }
        for idx, ref in enumerate(video_refs, start=1)
        if ref.media_url
    ]
    reference_audios = [
        {
            "index": str(idx),
            "title": ref.title or f"音频{idx}",
            "url": ref.media_url,
        }
        for idx, ref in enumerate(audio_refs, start=1)
        if ref.media_url
    ]

    return ResolvedCanvasGeneration(
        resolved_prompt=resolved,
        reference_urls=[ref.media_url for ref in image_refs if ref.media_url],
        reference_video_urls=[ref.media_url for ref in video_refs if ref.media_url],
        reference_audio_urls=[ref.media_url for ref in audio_refs if ref.media_url],
        reference_texts=reference_texts,
        reference_images=reference_images,
        reference_videos=reference_videos,
        reference_audios=reference_audios,
    )


def _extract_media_entries(
    items: list[dict[str, str]] | None,
    fallback_urls: list[str] | None,
    slot_prefix: str,
) -> tuple[list[str], list[str]]:
    urls: list[str] = []
    labels: list[str] = []
    if items:
        for idx, item in enumerate(items, start=1):
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            urls.append(url)
            title = str(item.get("title") or f"{slot_prefix}{idx}").strip()
            labels.append(f"@[{slot_prefix}{idx}]（{title}）")
    elif fallback_urls:
        for idx, raw_url in enumerate(fallback_urls, start=1):
            url = str(raw_url or "").strip()
            if not url:
                continue
            urls.append(url)
            labels.append(f"@[{slot_prefix}{idx}]")
    return urls, labels


async def generate_canvas_text(
    model: Model,
    *,
    prompt: str,
    current_text: str | None = None,
    reference_texts: list[dict[str, str]] | None = None,
    reference_urls: list[str] | None = None,
    reference_images: list[dict[str, str]] | None = None,
    reference_videos: list[dict[str, str]] | None = None,
    reference_audios: list[dict[str, str]] | None = None,
    usage: RunUsage | None = None,
    on_progress: Callable[[int, int, str, int], Awaitable[None]] | None = None,
) -> str:
    if on_progress:
        await on_progress(1, 2, "正在组装画布上下文并调用语言模型...", 25)

    sections: list[str] = []
    if reference_texts:
        ref_lines = [
            f"### {item.get('title') or '参考文本'}\n{item.get('text') or ''}"
            for item in reference_texts
            if (item.get("text") or "").strip()
        ]
        if ref_lines:
            sections.append("## 上游参考内容\n\n" + "\n\n".join(ref_lines))

    clean_image_urls, image_labels = _extract_media_entries(reference_images, reference_urls, "图片")
    clean_video_urls, video_labels = _extract_media_entries(reference_videos, None, "视频")
    clean_audio_urls, audio_labels = _extract_media_entries(reference_audios, None, "音频")

    if clean_image_urls:
        sections.append(
            "## 上游参考图片\n\n"
            f"本消息附带了 {len(clean_image_urls)} 张参考图片，按顺序对应：{'、'.join(image_labels)}。"
            "请结合图片视觉内容直接回答或反推。"
        )
    if clean_video_urls:
        sections.append(
            "## 上游参考视频\n\n"
            f"本消息附带了 {len(clean_video_urls)} 段参考视频，按顺序对应：{'、'.join(video_labels)}。"
            "请仔细观察视频的镜头景别、运镜轨迹、人物动作、画面风格与声音节奏。"
        )
    if clean_audio_urls:
        sections.append(
            "## 上游参考音频\n\n"
            f"本消息附带了 {len(clean_audio_urls)} 段参考音频，按顺序对应：{'、'.join(audio_labels)}。"
            "请仔细辨识其中的台词对白、人声情绪、语速节奏、背景音乐与环境音效。"
        )

    if current_text and current_text.strip():
        sections.append(f"## 当前节点已有文本\n\n{current_text.strip()}")

    if clean_video_urls and not reference_texts:
        default_instruction = (
            "请详细反推以上参考视频的完整分镜脚本与生成提示词"
            "（包含景别、运镜方式、人物动作表情、场景光影、氛围质感及声音/台词要点）。"
        )
    elif clean_audio_urls and not reference_texts and not clean_image_urls:
        default_instruction = (
            "请详细分析以上参考音频内容（逐句整理台词/人声内容、情绪语气、背景音乐与环境音效风格），"
            "并提炼可直接用于影视创作的描述。"
        )
    elif clean_image_urls and not reference_texts:
        default_instruction = (
            "请详细分析并反推以上参考图片的画面描述与生成提示词"
            "（人物外观、服饰、姿态动作、场景空间、景别构图、光影与视觉风格）。"
        )
    else:
        default_instruction = "请基于以上参考内容整理并扩写为清晰的结构化正文。"

    sections.append(f"## 创作指令\n\n{prompt.strip() or default_instruction}")
    user_message = "\n\n".join(sections)

    media_parts: list[UserContent] = [
        *(ImageUrl(url=url) for url in clean_image_urls),
        *(VideoUrl(url=url) for url in clean_video_urls),
        *(AudioUrl(url=url) for url in clean_audio_urls),
    ]
    user_input: str | list[UserContent] = [user_message, *media_parts] if media_parts else user_message

    agent = Agent(model, output_type=str, instructions=_CANVAS_TEXT_INSTRUCTIONS)
    try:
        result = await agent.run(user_input, usage=usage)
    except NotImplementedError as exc:
        raise AppError(
            400,
            "multimodal_not_supported",
            "当前所选文本模型不支持视频或音频解析，请切换至 Qwen 3.8 Omni Flash",
        ) from exc

    text = (result.output or "").strip()
    if not text:
        raise AppError(502, "empty_llm_output", "语言模型未返回有效文本，请重试")

    if on_progress:
        await on_progress(2, 2, "文本生成完成，正在写回画布节点...", 90)
    return text
