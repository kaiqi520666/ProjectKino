from __future__ import annotations

from collections.abc import Sequence
from uuid import uuid4

from pydantic_ai import Agent, ModelRetry, PromptedOutput, RunUsage
from pydantic_ai.models import Model
from pydantic_ai.models.openrouter import OpenRouterModelSettings

from app.modules.llm_engine.provider import SHARED_USAGE_LIMITS
from app.modules.llm_engine.schema import Record, Text
from app.modules.llm_engine.script_gen import prompt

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


_STORY_ASSIST_INSTRUCTIONS = (
    "你是 FrameDrama 资深影视短剧编剧。请根据用户选择的 1–3 个题材组合、画风与内容语言，"
    "为一部 1 集（约 60 秒）的高品质电影感短剧构思「项目名称」和「故事梗概」。\n"
    "请先锁定核心清单，再写出故事正文，严格返回 JSON：\n"
    "- characters：数组，必须恰好 2 个元素（2 位核心出场角色的姓名）；\n"
    "- scenes：数组，必须恰好 2 个元素（前半场主场景名、后半场主场景名）；\n"
    "- props：数组，必须恰好 2 个元素（全篇仅有的 2 件核心物品/道具名称）；\n"
    "- name：2–10 字的高质感短剧片名，凝练有画面感与钩子，不要带书名号《》或引号；\n"
    "- story：240–380 字的自然流畅叙事型故事正文"
    "（只写故事内容本身，不要自己加「角色：」「场景：」等标题行）。\n\n"
    "必须严格遵守以下影视制作边界规范（任何一条都不能突破）：\n"
    "1. 【严格 2 位出场角色，绝不偷渡第 3 人】：\n"
    "   - 全篇只允许 characters 中的 2 人出场，清楚交代两人身份关系、鲜明外貌/着装视觉反差与核心冲突；\n"
    "   - 即使遇到「萌宝 / 家庭 / 家族 / 战争 / 灾难」等常见群像题材，也必须用双人核心关系切入"
    "（如父女、母子、家族叔侄、敌我两名狙击手/幸存者）；\n"
    "   - 严禁在正文中引入第 3 位出场配角、追兵、人群、围观者或额外具名人物；"
    "结尾悬念用环境意象（风雪、警笛、灯灭、雷声、震动）而非第三批人物收尾。\n"
    "2. 【严格 2 个高反差主场景，绝不偷渡第 3 个空间】：\n"
    "   - 前半段（约占一半篇幅）集中在 scenes[0] 完成开场钩子与第一轮交锋；\n"
    "   - 后半段（约占一半篇幅）直接硬切入 scenes[1] 完成高潮对峙、反转与结尾定格悬念；\n"
    "   - 两场景空间结构与光影冷暖对比强烈、均适合四视图多机位调度且戏份基本均分"
    "（各有正面交锋与对话张力）；\n"
    "   - 严禁在两场之间来回碎切；电梯/车厢/走廊/过道/长街本身就占用 1 个场景名额，"
    "绝不能写出「电梯 -> 走廊 -> 客厅」或「室内 -> 长街 -> 码头」这类 3 个独立物理空间。\n"
    "3. 【严格 2 件核心道具，全篇合并计数】：\n"
    "   - 全篇所有会被手持、特写、互动或推动剧情的兵器、信物、容器、文件、证物、装置等，"
    "全部合并计入 props 的 2 件上限，绝不允许清单之外再出现第 3 件具名可手持物件！\n"
    "   - 例如：若角色兵器已占 1 件，则剧情信物只能再占 1 件；"
    "若 2 件都是兵器，就不要再写密信/玉佩/火把等额外物件。\n"
    "   - 服饰只作人物外观穿搭描述，不写成独立交互道具。\n"
    "4. 【下游生图/生视频内容安全】：\n"
    "   - 「恐怖 / 惊悚 / 悬疑」走氛围悬疑、心理压迫与奇观异象；"
    "「动作 / 战争 / 灾难」走克制电影感武打或架空危机对峙；\n"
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
    return (
        f"角色：{'、'.join(characters)}\n"
        f"场景：{'、'.join(scenes)}\n"
        f"物品：{'、'.join(props)}\n"
        f"故事：{body}"
    )[:1800]


def _verify_story_assist_draft(draft: _StoryAssistDraft) -> _StoryAssistDraft:
    chars = _dedupe_nonempty(draft.characters)
    scenes = _dedupe_nonempty(draft.scenes)
    props = _dedupe_nonempty(draft.props)
    errors: list[str] = []
    if len(chars) != 2:
        errors.append(f"characters 必须恰好 2 位核心角色，当前为 {len(chars)} 位：{chars}")
    if len(scenes) != 2:
        errors.append(f"scenes 必须恰好 2 个核心主场景，当前为 {len(scenes)} 个：{scenes}")
    if len(props) != 2:
        errors.append(
            f"props 必须恰好 2 件核心物品（兵器/信物/文件合并计数），当前为 {len(props)} 件：{props}"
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
    usage: RunUsage | None = None,
) -> StoryAssistIdea:
    agent = Agent(
        model,
        output_type=PromptedOutput(_StoryAssistDraft),
        instructions=_STORY_ASSIST_INSTRUCTIONS,
        model_settings=STORY_ASSIST_MODEL_SETTINGS,
        retries=1,
    )
    agent.output_validator(_verify_story_assist_draft)

    payload: dict[str, object] = {
        "genres": list(genres),
        "language": language,
        "targetFormat": "1集 / 约60秒 / 严格2角色 + 2核心主场景(无第3过渡空间) + 2核心道具(全篇合并计数)",
        "variationSeed": uuid4().hex[:8],
    }
    if visual_style.strip():
        payload["visualStyle"] = visual_style.strip()
    if visual_style_label.strip():
        payload["visualStylePrompt"] = visual_style_label.strip()

    result = await agent.run(prompt(payload), usage=usage, usage_limits=SHARED_USAGE_LIMITS)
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
