from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import uuid4

from pydantic_ai import Agent, ModelRetry, PromptedOutput, RunContext, RunUsage
from pydantic_ai.models import Model
from pydantic_ai.models.openrouter import OpenRouterModelSettings

from app.modules.llm_engine.provider import SHARED_USAGE_LIMITS
from app.modules.llm_engine.schema import Record, Text
from app.modules.llm_engine.script_gen import prompt

STORY_ASSIST_MIN_CHARACTERS = 1
STORY_ASSIST_MAX_CHARACTERS = 4
STORY_ASSIST_DEFAULT_CHARACTERS = 2

STORY_ASSIST_MIN_SCENES = 1
STORY_ASSIST_MAX_SCENES = 3
STORY_ASSIST_DEFAULT_SCENES = 2

STORY_ASSIST_MIN_PROPS = 0
STORY_ASSIST_MAX_PROPS = 3
STORY_ASSIST_DEFAULT_PROPS = 2

_EMPTY_PROP_MARKERS: frozenset[str] = frozenset(
    {"无", "没有", "暂无", "无物品", "无道具", "none", "null", "n/a", "-"}
)

STORY_ASSIST_GENRES: tuple[str, ...] = (
    "玄幻",
    "剧情",
    "奇幻",
    "科幻",
    "冒险",
    "动作",
    "爱情",
    "年代",
    "传奇",
    "成长",
    "家庭",
    "家族",
    "萌宝",
    "悬疑",
    "惊悚",
    "恐怖",
    "志怪",
    "古装",
    "都市",
    "青春",
    "喜剧",
    "灾难",
    "战争",
    "魔幻",
)
STORY_ASSIST_GENRE_SET: frozenset[str] = frozenset(STORY_ASSIST_GENRES)

STORY_ASSIST_MODEL_SETTINGS = OpenRouterModelSettings(
    timeout=120,
    max_tokens=4096,
    temperature=0.45,
    openrouter_reasoning={"enabled": True, "effort": "low"},
    openrouter_usage={"include": True},
)


class StoryAssistIdea(Record):
    name: Text
    story: Text


class _StoryAssistDraft(Record):
    characters: list[str]
    scenes: list[str]
    props: list[str]
    name: Text
    story: Text


@dataclass(frozen=True)
class _StoryAssistContext:
    character_count: int
    scene_count: int
    prop_count: int


def _build_story_assist_instructions(
    *,
    character_count: int,
    scene_count: int,
    prop_count: int,
) -> str:
    if character_count == 1:
        char_field_desc = "- characters：数组，必须恰好 1 个元素（仅 1 位核心主角的姓名）；\n"
        char_rule = (
            "1. 【严格 1 位出场主角（独角戏），绝不偷渡第 2 人】：\n"
            "   - 全篇仅允许 characters 中的这 1 位主角出场，通过其鲜明外貌/着装、"
            "与环境/异象/内心的张力对抗完成完整起承转合；\n"
            "   - 严禁在正文中引入第 2 位出场人物、对手、配角、围观者或电话另一端具名对话者；"
            "结尾悬念用环境意象（风雪、警笛、灯灭、雷声、异响、震动）收尾。\n"
        )
    else:
        char_field_desc = (
            f"- characters：数组，必须恰好 {character_count} 个元素"
            f"（{character_count} 位核心出场角色的姓名）；\n"
        )
        char_rule = (
            f"1. 【严格 {character_count} 位出场角色，绝不偷渡第 {character_count + 1} 人】：\n"
            f"   - 全篇只允许 characters 中的 {character_count} 人出场，清楚交代人物关系、"
            "鲜明外貌/着装视觉反差与核心冲突；\n"
            "   - 即使遇到「萌宝 / 家庭 / 家族 / 战争 / 灾难」等常见群像题材，"
            f"也必须聚焦在这 {character_count} 人的核心关系内推进剧情；\n"
            f"   - 严禁在正文中引入第 {character_count + 1} 位出场配角、追兵、人群、围观者或额外具名人物；"
            "结尾悬念用环境意象（风雪、警笛、灯灭、雷声、震动）而非额外人物收尾。\n"
        )

    if scene_count == 1:
        scene_field_desc = "- scenes：数组，必须恰好 1 个元素（全篇唯一核心主场景名）；\n"
        scene_rule = (
            "2. 【严格 1 个核心主场景，绝不切出到第 2 个空间】：\n"
            "   - 全篇所有动作、冲突升级、反转与结尾定格悬念都在 scenes[0] 这一处独立物理空间内完成，"
            "依靠光影变化、机位景别与人物调度拉开层次；\n"
            "   - 严禁离开该空间去往走廊、门外、街道、电梯等任何第 2 个物理地点。\n"
        )
    elif scene_count == 2:
        scene_field_desc = "- scenes：数组，必须恰好 2 个元素（前半场主场景名、后半场主场景名）；\n"
        scene_rule = (
            "2. 【严格 2 个高反差主场景，绝不偷渡第 3 个空间】：\n"
            "   - 前半段（约占一半篇幅）集中在 scenes[0] 完成开场钩子与第一轮交锋；\n"
            "   - 后半段（约占一半篇幅）直接硬切入 scenes[1] 完成高潮对峙、反转与结尾定格悬念；\n"
            "   - 两场景空间结构与光影冷暖对比强烈、均适合四视图多机位调度且戏份基本均分；\n"
            "   - 严禁在两场之间来回碎切；电梯/车厢/走廊/过道/长街本身就占用 1 个场景名额，"
            "绝不能写出「电梯 -> 走廊 -> 客厅」这类 3 个独立物理空间。\n"
        )
    else:
        scene_field_desc = (
            f"- scenes：数组，必须恰好 {scene_count} 个元素"
            f"（按剧情推进顺序的 {scene_count} 个独立主场景名）；\n"
        )
        scene_rule = (
            f"2. 【严格 {scene_count} 个独立主场景，绝不偷渡第 {scene_count + 1} 个空间】：\n"
            f"   - 按起承转合依次推进 scenes[0] → scenes[1] → scenes[2] 共 {scene_count} 个独立主场景，"
            "每个场景空间结构与光影氛围鲜明区分、均承载实质冲突；\n"
            "   - 严禁在场景间无意义来回碎切；电梯/车厢/走廊/过道/长街本身就占用 1 个场景名额，"
            f"绝不允许清单之外出现第 {scene_count + 1} 个独立物理空间。\n"
        )

    if prop_count == 0:
        prop_field_desc = "- props：必须返回空数组 []（本剧不设任何独立物品/道具）；\n"
        prop_rule = (
            "3. 【零独立物品/道具（props 必须为空数组 []）】：\n"
            "   - 全篇纯靠人物表演、台词交锋、肢体动作与环境光影推进剧情；\n"
            "   - 严禁在 story 正文中写入任何需要特写、手持交互、传递或驱动剧情的具名物品"
            "（如兵器、信物、怀表、玉佩、密信、手电、钥匙、箱包、装置等），"
            "避免下游剧本或资产被迫额外建卡；服饰仅作人物穿搭描述，固定家具归入场景环境。\n"
        )
    else:
        prop_field_desc = (
            f"- props：数组，必须恰好 {prop_count} 个元素（全篇仅有的 {prop_count} 件核心物品/道具名称）；\n"
        )
        prop_rule = (
            f"3. 【严格 {prop_count} 件核心道具，全篇合并计数】：\n"
            "   - 全篇所有会被手持、特写、互动或推动剧情的兵器、信物、容器、文件、证物、装置等，"
            f"全部合并计入 props 的 {prop_count} 件上限，"
            f"绝不允许清单之外再出现第 {prop_count + 1} 件具名可手持物件！\n"
            "   - 服饰只作人物外观穿搭描述，不写成独立交互道具。\n"
        )

    return (
        "你是 FrameDrama 资深影视短剧编剧。请根据用户选择的 1–3 个题材组合、画风与内容语言，"
        "为一部 1 集（约 60 秒）的高品质电影感短剧构思「项目名称」和「故事梗概」。\n"
        "请先锁定核心清单，再写出故事正文，严格返回 JSON：\n"
        f"{char_field_desc}"
        f"{scene_field_desc}"
        f"{prop_field_desc}"
        "- name：2–10 字的高质感短剧片名，凝练有画面感与钩子，不要带书名号《》或引号；\n"
        "- story：240–380 字的自然流畅叙事型故事正文"
        "（只写故事内容本身，不要自己加「角色：」「场景：」等标题行）。\n\n"
        "必须严格遵守以下影视制作边界规范（任何一条都不能突破）：\n"
        f"{char_rule}"
        f"{scene_rule}"
        f"{prop_rule}"
        "4. 【下游生图/生视频内容安全】：\n"
        "   - 「恐怖 / 惊悚 / 悬疑」走氛围悬疑、心理压迫与奇观异象；\n"
        "   - 「动作 / 战争 / 灾难」走克制电影感武打或架空危机对峙；\n"
        "   - 严禁血腥断肢、大量鲜血、尸体特写或现实敏感暴力元素，确保下游生图与视频模型顺畅通过。\n"
        "5. 【题材有机融合与原创度】：自然融合用户所选题材与画风气质，结合 variationSeed 给出新鲜原创故事。"
    )


def _clean_story_name(raw: str) -> str:
    cleaned = raw.strip().strip("《》「」『』\"'“”")
    return cleaned[:40].strip()


def _dedupe_nonempty(items: Sequence[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in items:
        item = raw.strip()
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _clean_story_body(raw: str) -> str:
    text = raw.strip()
    for prefix in ("故事：", "故事:", "故事梗概：", "故事梗概:"):
        if text.startswith(prefix):
            text = text[len(prefix) :].strip()
    return text


def format_structured_story(
    *,
    characters: Sequence[str],
    scenes: Sequence[str],
    props: Sequence[str],
    story_body: str,
) -> str:
    body = _clean_story_body(story_body)
    props_text = "、".join(props) if props else "无"
    return (
        f"角色：{'、'.join(characters)}\n"
        f"场景：{'、'.join(scenes)}\n"
        f"物品：{props_text}\n"
        f"故事：{body}"
    )[:1800]


def _verify_story_assist_draft(
    ctx: RunContext[_StoryAssistContext], draft: _StoryAssistDraft
) -> _StoryAssistDraft:
    want_chars = ctx.deps.character_count
    want_scenes = ctx.deps.scene_count
    want_props = ctx.deps.prop_count

    chars = _dedupe_nonempty(draft.characters)
    scenes = _dedupe_nonempty(draft.scenes)
    raw_props = _dedupe_nonempty(draft.props)
    props = [item for item in raw_props if item.lower() not in _EMPTY_PROP_MARKERS]

    errors: list[str] = []
    if len(chars) != want_chars:
        errors.append(f"characters 必须恰好 {want_chars} 位核心角色，当前为 {len(chars)} 位：{chars}")
    if len(scenes) != want_scenes:
        errors.append(f"scenes 必须恰好 {want_scenes} 个核心主场景，当前为 {len(scenes)} 个：{scenes}")
    if len(props) != want_props:
        if want_props == 0:
            errors.append(f"props 必须为空数组 []（无独立物品），当前为 {len(props)} 件：{props}")
        else:
            errors.append(
                f"props 必须恰好 {want_props} 件核心物品（兵器/信物/文件合并计数），"
                f"当前为 {len(props)} 件：{props}"
            )
    story = _clean_story_body(draft.story)
    if len(story) < 120:
        errors.append("story 过短，请写出完整流畅的 240–380 字故事正文")
    for ch in chars:
        if ch not in story:
            errors.append(f"角色「{ch}」未出现在 story 正文中")
    if not _clean_story_name(draft.name):
        errors.append("name 不能为空")
    if errors:
        raise ModelRetry("；".join(errors) + "。请严格修正清单与正文后重新返回完整 JSON。")
    return _StoryAssistDraft(
        characters=chars,
        scenes=scenes,
        props=props,
        name=draft.name,
        story=story,
    )


async def assist_story_idea(
    model: Model,
    *,
    genres: Sequence[str],
    visual_style: str = "",
    visual_style_label: str = "",
    language: str = "zh-CN",
    character_count: int = STORY_ASSIST_DEFAULT_CHARACTERS,
    scene_count: int = STORY_ASSIST_DEFAULT_SCENES,
    prop_count: int = STORY_ASSIST_DEFAULT_PROPS,
    usage: RunUsage | None = None,
) -> StoryAssistIdea:
    safe_chars = max(STORY_ASSIST_MIN_CHARACTERS, min(STORY_ASSIST_MAX_CHARACTERS, int(character_count)))
    safe_scenes = max(STORY_ASSIST_MIN_SCENES, min(STORY_ASSIST_MAX_SCENES, int(scene_count)))
    safe_props = max(STORY_ASSIST_MIN_PROPS, min(STORY_ASSIST_MAX_PROPS, int(prop_count)))

    agent = Agent(
        model,
        deps_type=_StoryAssistContext,
        output_type=PromptedOutput(_StoryAssistDraft),
        instructions=_build_story_assist_instructions(
            character_count=safe_chars,
            scene_count=safe_scenes,
            prop_count=safe_props,
        ),
        model_settings=STORY_ASSIST_MODEL_SETTINGS,
        retries=2,
    )
    agent.output_validator(_verify_story_assist_draft)

    prop_desc = "0件独立道具(无交互物品)" if safe_props == 0 else f"{safe_props}件核心道具(全篇合并计数)"
    payload: dict[str, object] = {
        "genres": list(genres),
        "language": language,
        "targetCounts": {
            "characters": safe_chars,
            "scenes": safe_scenes,
            "props": safe_props,
        },
        "targetFormat": f"1集 / 约60秒 / 严格{safe_chars}角色 + {safe_scenes}核心主场景 + {prop_desc}",
        "variationSeed": uuid4().hex[:8],
    }
    if visual_style.strip():
        payload["visualStyle"] = visual_style.strip()
    if visual_style_label.strip():
        payload["visualStylePrompt"] = visual_style_label.strip()

    result = await agent.run(
        prompt(payload),
        deps=_StoryAssistContext(
            character_count=safe_chars,
            scene_count=safe_scenes,
            prop_count=safe_props,
        ),
        usage=usage,
        usage_limits=SHARED_USAGE_LIMITS,
    )
    out = result.output
    name = _clean_story_name(out.name)
    formatted_story = format_structured_story(
        characters=out.characters,
        scenes=out.scenes,
        props=out.props,
        story_body=out.story,
    )
    return StoryAssistIdea(
        name=name or f"{genres[0]}短剧",
        story=formatted_story,
    )
