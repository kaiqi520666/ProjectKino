"""Multimodal 2x2 scene multi-view prompt planner (`plan-scene-views` skill)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

import structlog
from pydantic import Field
from pydantic_ai import Agent, ImageUrl, ModelRetry, RunContext
from pydantic_ai.messages import UserContent
from pydantic_ai.models import Model
from pydantic_ai.output import PromptedOutput
from pydantic_ai.usage import RunUsage

from app.modules.llm_engine.gates import record_gate
from app.modules.llm_engine.provider import MODEL_SETTINGS
from app.modules.llm_engine.schema import Record, Text, World
from app.modules.llm_engine.script_gen import prompt, skill_instructions
from app.modules.llm_engine.storyboard_gen import _run_agent_with_visual_fallback
from app.modules.llm_engine.text_quality import detect_world_taboos

logger = structlog.get_logger(__name__)

_OSS_SKIP_QUERY_KEYS = (
    "x-oss-process",
    "OSSAccessKeyId",
    "Signature",
    "x-oss-signature",
    "x-oss-credential",
    "Expires",
)
_OSS_LLM_THUMB_PROCESS = "image/resize,w_1024,m_lfit/format,jpg/quality,q_82"
_SCENE_EMPTY_RE = re.compile(
    r"(无人|空景|空无一人|没有人物|无人物|无任何人物|empty scene|no people)", re.IGNORECASE
)
_GRID_2X2_RE = re.compile(r"(2[×xX]2|四宫格|四视角)", re.IGNORECASE)


def _oss_vision_url(raw_url: str) -> str:
    cleaned = (raw_url or "").strip()
    if not cleaned.startswith(("http://", "https://")):
        return cleaned
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return cleaned
    host = (parsed.hostname or "").lower()
    if not (
        host == "image.nodepass.net"
        or host.endswith(".aliyuncs.com")
        or parsed.path.startswith("/framedrama/")
    ):
        return cleaned
    query_keys = {k for k, _ in parse_qsl(parsed.query, keep_blank_values=True)}
    if any(k in query_keys for k in _OSS_SKIP_QUERY_KEYS):
        return cleaned
    if parsed.path.lower().endswith((".svg", ".gif")):
        return cleaned
    base = cleaned.split("#", 1)[0]
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}x-oss-process={_OSS_LLM_THUMB_PROCESS}"


class SceneViewsPlan(Record):
    spatialMap: Text = Field(min_length=10)
    sheetPrompt: Text = Field(min_length=40)


@dataclass(frozen=True)
class SceneViewsPlanContext:
    forbidden_names: tuple[str, ...]
    world: World | None = None


def _verify_scene_views_plan(
    ctx: RunContext[SceneViewsPlanContext],
    plan: SceneViewsPlan,
) -> SceneViewsPlan:
    def fail(msg: str) -> None:
        record_gate("plan-scene-views", False, [msg])
        raise ModelRetry(msg)

    text = plan.sheetPrompt.strip()
    if not _GRID_2X2_RE.search(text):
        fail("sheetPrompt 必须明确写出 2×2 四宫格无外边框 + 极细黑十字线版式要求。")
    if not _SCENE_EMPTY_RE.search(text):
        fail("sheetPrompt 必须明确写出无人空景（画面中没有任何人物或剪影）。")
    for name in ctx.deps.forbidden_names:
        if name and name in text:
            fail(f"sheetPrompt 中出现了角色名「{name}」，场景多视角必须为无人空景，请删除。")
    if ctx.deps.world is not None:
        taboos = detect_world_taboos(text, ctx.deps.world)
        if taboos:
            fail(
                f"sheetPrompt 中出现了不符合世界观（{ctx.deps.world.era}）的违禁物件/用词"
                f"「{'、'.join(taboos)}」，请删除或改为明确排除。"
            )
    record_gate("plan-scene-views", True)
    return plan


async def plan_scene_views(
    model: Model,
    *,
    scene_name: str,
    scene_description: str,
    scene_prompt: str,
    main_image_url: str,
    ratio: str,
    visual_style: str,
    world: World | None = None,
    clues: Sequence[str] = (),
    forbidden_names: Sequence[str] = (),
    usage: RunUsage | None = None,
) -> SceneViewsPlan:
    """Use a multimodal LLM to inspect the scene main image and author a 2x2 prompt."""
    payload: dict[str, object] = {
        "sceneName": scene_name,
        "ratio": ratio,
        "visualStyle": visual_style,
        "description": scene_description,
        "originalPrompt": scene_prompt,
        "clues": [c for c in clues if c][:10],
    }
    if world is not None:
        payload["world"] = {
            "kind": world.kind,
            "era": world.era,
            "baseline": world.baseline,
        }

    payload_json = prompt(payload)
    user_input: str | list[UserContent] = payload_json
    clean_url = (main_image_url or "").strip()
    if clean_url.startswith(("http://", "https://")):
        user_input = [
            payload_json,
            f"【参考图1 · 场景主图（最高视觉权威）：{scene_name}】",
            ImageUrl(url=_oss_vision_url(clean_url)),
        ]

    agent = Agent(
        model,
        deps_type=SceneViewsPlanContext,
        output_type=PromptedOutput(SceneViewsPlan),
        instructions=skill_instructions("plan-scene-views"),
        model_settings=MODEL_SETTINGS,
        retries=3,
    )
    agent.output_validator(_verify_scene_views_plan)

    result, _, _ = await _run_agent_with_visual_fallback(
        agent,
        user_input,
        text_fallback=payload_json,
        deps=SceneViewsPlanContext(
            forbidden_names=tuple(n.strip() for n in forbidden_names if n and n.strip()),
            world=world,
        ),
        usage=usage,
    )
    return result.output
