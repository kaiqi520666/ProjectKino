import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.modules.llm_engine.schema import SceneCard, World

_HAS_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_ZH_HALF_PUNCT_MAP = {
    ",": "，",
    ";": "；",
    "?": "？",
    "!": "！",
}
_ZH_HALF_PUNCT_RE = re.compile(r"([\u4e00-\u9fff》」』）】”’])([,;?!])")

_BASELINE_SPLIT_RE = re.compile(r"[；;。，,]")
_BASELINE_NEG_PREFIX_RE = re.compile(
    r"^(?:并)?(?:绝对|严禁|严格)?(?:无|没有|禁|禁止|不得出现|不可出现|不许出现|不要出现|不得|不可|不许|不要)\s*"
)
_BASELINE_NEG_TRIGGER_RE = re.compile(
    r"(?:严禁|禁止|不得出现|不可出现|不许出现|不要出现|没有|不得|不可|不许|不要|无|禁)"
)
_BASELINE_ITEM_SPLIT_RE = re.compile(r"[、和及与/]+")
_GENERIC_BASELINE_WORDS = frozenset(
    {
        "现代",
        "科技",
        "设施",
        "物件",
        "元素",
        "物品",
        "道具",
        "装饰",
        "器材",
        "产品",
        "织物",
        "设备",
        "工具",
        "一切",
        "任何",
        "现代科技",
        "现代设施",
        "现代物件",
        "现代元素",
        "现代物品",
        "现代织物",
        "现代设备",
        "现代电器",
    }
)

HISTORICAL_TABOOS: tuple[str, ...] = (
    "手机",
    "智能手机",
    "微信",
    "支付宝",
    "二维码",
    "扫一扫",
    "朋友圈",
    "抖音",
    "外卖",
    "快递员",
    "监控摄像头",
    "刷卡",
    "网购",
    "蓝牙",
    "无线耳机",
    "笔记本电脑",
    "平板电脑",
    "LED屏",
    "电梯",
    "高铁",
    "新能源汽车",
    "短视频",
    "直播间",
    "热搜",
    "弹窗",
    "APP",
    "WiFi",
)

RETRO_ERA_RE = re.compile(r"19[5-9]\d|200[0-4]|(?:五|六|七|八|九|50|60|70|80|90)[十0]?年代")
MODERN_RETRO_TABOOS: tuple[str, ...] = (
    "微信",
    "支付宝",
    "二维码",
    "扫一扫",
    "朋友圈",
    "抖音",
    "美团",
    "网约车",
    "滴滴",
    "健康码",
    "短视频",
    "直播间",
    "热搜",
    "蓝牙耳机",
    "智能手机",
    "高铁",
    "刷脸支付",
)

_NEGATION_CONTEXT_RE = re.compile(r"(无|没有|禁止|不许|别|未见|非)")

AI_CLICHE_PHRASES: tuple[str, ...] = (
    "空气仿佛凝固",
    "时间仿佛静止",
    "嘴角勾起一抹",
    "眸色一沉",
    "眼中闪过一丝",
    "眼底闪过一丝",
    "一抹不易察觉",
    "不由得心头一震",
    "心中掀起惊涛骇浪",
    "宛如一潭死水",
    "如坠冰窟",
    "仿佛被抽干了所有力气",
    "空气中弥漫着",
    "陷入了死一般的寂静",
    "意味深长地笑",
    "冷笑一声说道",
)


def normalize_zh_punctuation(text: str) -> str:
    """将紧跟在中文后的半角 , ; ? ! 规范为全角中文标点，不改数字/英文/协议标记。"""
    if not text or not _HAS_CJK_RE.search(text):
        return text
    return _ZH_HALF_PUNCT_RE.sub(
        lambda m: f"{m.group(1)}{_ZH_HALF_PUNCT_MAP[m.group(2)]}",
        text,
    )


def _baseline_forbidden_terms(baseline: str) -> list[str]:
    """仅从世界观 baseline 的否定子句中提取违禁物件，绝不把前面的肯定描写误判为违禁词。"""
    terms: list[str] = []
    for clause in _BASELINE_SPLIT_RE.split(baseline or ""):
        clause = clause.strip()
        if not clause:
            continue
        trigger = _BASELINE_NEG_TRIGGER_RE.search(clause)
        if not trigger:
            continue
        # 仅截取否定触发词之后的内容（如「走廊无窗、无自然光」->「无窗、无自然光」）
        neg_segment = clause[trigger.start() :].strip()
        cleaned = _BASELINE_NEG_PREFIX_RE.sub("", neg_segment)
        for part in _BASELINE_ITEM_SPLIT_RE.split(cleaned):
            term = _BASELINE_NEG_PREFIX_RE.sub("", part.strip()).strip()
            if 2 <= len(term) <= 6 and term not in _GENERIC_BASELINE_WORDS:
                terms.append(term)
    return terms


def _is_ascii_word(term: str) -> bool:
    return term.isascii()


def _matches_term_without_negation(text: str, term: str) -> bool:
    if _is_ascii_word(term):
        pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", re.IGNORECASE)
    elif term.isascii() is False and any(ch.isascii() and ch.isalnum() for ch in term):
        pattern = re.compile(re.escape(term), re.IGNORECASE)
    else:
        pattern = re.compile(re.escape(term))

    for match in pattern.finditer(text):
        prefix = text[max(0, match.start() - 4) : match.start()]
        if _NEGATION_CONTEXT_RE.search(prefix):
            continue
        return True
    return False


def detect_world_taboos(text: str, world: "World | None") -> list[str]:
    """检测文本中是否出现与 world.kind / era / baseline 冲突的时代外物件或用词。"""
    if world is None or not text:
        return []

    candidates: list[str] = _baseline_forbidden_terms(world.baseline)
    if world.kind == "historical":
        candidates.extend(HISTORICAL_TABOOS)
    elif world.kind == "modern" and RETRO_ERA_RE.search(world.era or ""):
        candidates.extend(MODERN_RETRO_TABOOS)

    hits: list[str] = []
    for term in dict.fromkeys(candidates):
        if _matches_term_without_negation(text, term):
            hits.append(term)
    return hits


def detect_ai_cliches(text: str) -> list[str]:
    """检测高精度书面 AI 套话，返回命中的去重有序列表。"""
    if not text:
        return []
    return [phrase for phrase in AI_CLICHE_PHRASES if phrase in text]


_EXPLICIT_LOCATION_CUT_RE = re.compile(
    r"(?:转场(?:到|至)|(?:画面|镜头|场景)\s*(?:切到|切至|切回|切换(?:到|至|回)|转到|转至|转回)\s*"
    r"(?:另|室外|室内|门外|院外|街上|街头|楼下|楼上|家中|次日|另一))"
)
_EXPLICIT_CUT_PREFIX_RE = re.compile(
    r"(?:画面|镜头|场景)\s*(?:切到|切至|切回|切换(?:到|至|回)|转到|转至|转回)\s*[^\n，。；]{0,6}$"
)
_ACTIVE_LOC_VERB_RE = re.compile(
    r"(?:切到|切至|切回|转回|转到|切换(?:到|至|回)|来到|回到|走入|走进|走回|坐在|站在|在)"
)
_PASSIVE_OR_DIRECTION_RE = re.compile(
    r"(?:望向|看向|朝|向|通往|传来|离开|想起|提起|说起|从)"
)


def detect_in_scene_location_cut(
    text: str,
    current_scene_id: str,
    outline_scenes: "Sequence[SceneCard]",
) -> str | None:
    """检测动作或节拍摘要是否在同一场内偷切到了另一物理地点。"""
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    explicit = _EXPLICIT_LOCATION_CUT_RE.search(cleaned)
    if explicit:
        return f"出现跨空间切场表述「{explicit.group(0)}」"

    scene_names = {card.id: card.name.strip() for card in outline_scenes}
    current_name = scene_names.get(current_scene_id, "")
    for card in outline_scenes:
        card_name = card.name.strip()
        if len(card_name) >= 2:
            for match in re.finditer(re.escape(card_name), cleaned):
                cut_prefix = cleaned[max(0, match.start() - 14) : match.start()]
                if _EXPLICIT_CUT_PREFIX_RE.search(cut_prefix):
                    return f"出现场内切景表述「{cut_prefix.strip()}{card_name}」"
        if card.id == current_scene_id or len(card_name) < 3:
            continue
        if current_name and (card_name in current_name or current_name in card_name):
            continue
        for match in re.finditer(re.escape(card_name), cleaned):
            prefix = cleaned[max(0, match.start() - 8) : match.start()]
            if _ACTIVE_LOC_VERB_RE.search(prefix) and not _PASSIVE_OR_DIRECTION_RE.search(prefix):
                return f"动作描写疑似偷切到另一场景「{card_name}」（{card.id}）"
    return None
