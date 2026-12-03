import re
from typing import Any

_IMAGE_JOB_TYPES = frozenset({"asset_image", "canvas_image", "api_image"})
_VIDEO_JOB_TYPES = frozenset({"clip_video", "canvas_video", "api_video"})
_TEXT_JOB_TYPES = frozenset(
    {
        "canvas_text",
        "script_generate",
        "script_regenerate",
        "episode_rewrite",
        "episode_append",
        "assets_extract",
        "storyboard_generate",
    }
)

_INTERNAL_LEAK_RE = re.compile(
    r"沧元|苍渊|moonflow|openrouter|meaicc|cangyuan|\bcc\b|阿里云|\boss\b|"
    r"供应商|上游|人工核对|api\s*key|管理后台|\[http\s*\d{3}\]|http\s*\d{3}|"
    r"https?://|traceback|exception:|agentrunerror|httpx\.",
    re.IGNORECASE,
)

_CHINESE_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")

_SAFETY_RE = re.compile(
    r"nsfw|safety|policy|sensitive|violat|prohibit|moderation|inappropriate|"
    r"porn|nudity|violence|harmful|敏感|违规|审核|涉黄|违禁|安全策略|内容安全|不当内容",
    re.IGNORECASE,
)
_OVERLOAD_RE = re.compile(
    r"\b(?:429|503)\b|overload|too many requests|rate\s*limit|busy|capacity|"
    r"exhausted|throttl|繁忙|限流|拥挤|过载",
    re.IGNORECASE,
)
_TIMEOUT_RE = re.compile(
    r"\b(?:502|504)\b|timeout|timed\s*out|bad\s*gateway|gateway|connection|"
    r"reset\s*by\s*peer|\beof\b|network|超时|中断|网关",
    re.IGNORECASE,
)
_PARAM_RE = re.compile(
    r"\b(?:400|422)\b|invalid|unsupported|aspect|ratio|duration|resolution|"
    r"dimension|format|image_url|too\s*large|too\s*long|参数|比例|尺寸|分辨率|格式|时长|过大|过长",
    re.IGNORECASE,
)
_AUTH_QUOTA_RE = re.compile(
    r"\b(?:401|402|403)\b|unauthorized|forbidden|insufficient|quota|balance|"
    r"credit|api\s*key|billing",
    re.IGNORECASE,
)

_SAFE_BUSINESS_ERROR_CODES = frozenset(
    {
        "prompt_missing",
        "prompt_has_removed_reference",
        "unsupported_image_reference",
        "reference_images_exceed_limit",
        "reference_videos_not_supported",
        "reference_videos_exceed_limit",
        "reference_audios_not_supported",
        "reference_audios_exceed_limit",
        "duration_out_of_range",
        "prompt_exceeds_model_limit",
        "insufficient_credits",
        "model_not_found",
        "image_model_unavailable",
        "video_model_unavailable",
        "invalid_image_tier",
        "invalid_image_ratio",
        "invalid_video_resolution",
        "invalid_video_ratio",
        "assets_required",
        "project_not_found",
        "episode_not_found",
        "clip_not_found",
        "canvas_target_missing",
        "empty_llm_output",
    }
)


def _domain_label(job_type: str | None) -> tuple[str, bool]:
    if job_type in _IMAGE_JOB_TYPES:
        return "图片", True
    if job_type in _VIDEO_JOB_TYPES:
        return "视频", True
    if job_type in _TEXT_JOB_TYPES:
        return "文本", False
    return "内容", False


def _classify_upstream_error(raw: str, domain: str, is_media: bool) -> str:
    if _SAFETY_RE.search(raw):
        return "内容未通过安全审核，请修改提示词或参考素材后重试"
    if _OVERLOAD_RE.search(raw):
        return "当前生成队列繁忙，请稍后重试" if is_media else "当前请求较多，请稍后重试"
    if _TIMEOUT_RE.search(raw):
        return f"{domain}生成超时，请稍后重试"
    if _PARAM_RE.search(raw):
        return "生成参数或素材格式暂不支持，请调整后重试"
    if _AUTH_QUOTA_RE.search(raw):
        return f"{domain}生成服务暂不可用，请稍后重试"
    return f"{domain}生成失败，请稍后重试"


def sanitize_user_result_payload(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    """剔除仅限管理员核对排查的上游原始链接，不直接暴露给普通用户。"""
    if payload is None or "upstreamUrl" not in payload:
        return payload
    cleaned = {k: v for k, v in payload.items() if k != "upstreamUrl"}
    return cleaned or None


def sanitize_user_job_error(
    error_code: str | None,
    error_message: str | None,
    *,
    job_type: str | None = None,
) -> str | None:
    """将内部任务错误脱敏为面向用户的中性中文提示，同时保留数据库原始错误供后台排查。"""
    if not error_message or not error_message.strip():
        return None
    msg = error_message.strip()
    domain, is_media = _domain_label(job_type)

    if error_code in {"provider_not_configured", "llm_provider_unavailable", "llm_api_key_missing"}:
        return f"{domain}生成服务暂未就绪，请稍后重试或联系客服"
    if error_code in {"oss_not_configured", "oss_invalid"}:
        return "云端存储服务暂未就绪，请稍后重试或联系客服"
    if error_code == "oss_transfer_failed":
        return f"{domain}已生成，但保存失败，系统将自动核对处理"
    if error_code == "providerConnectFailed":
        return f"{domain}生成服务网络连接失败，已自动退回积分，请稍后重试"
    if error_code == "submissionUnknown":
        if "超时" in msg or "中断" in msg:
            return f"{domain}生成请求超时，请勿重复提交，稍后查看结果"
        return f"{domain}生成状态确认中，系统核对后将自动结算或退回积分"
    if error_code == "poll_timeout":
        return f"{domain}生成超时，系统核对结果后将自动结算或退回积分"
    if error_code in {"poll_failed", "queryFailed", "result_url_missing"}:
        return f"{domain}生成状态同步异常，系统核对结果后将自动结算或退回积分"
    if error_code == "worker_lease_expired":
        if "未获取到供应商任务号" in msg or "人工核对" in msg:
            return "任务执行中断，系统核对结果后将自动结算或退回积分"
        if "继续生成剩余分集" in msg:
            return "后台服务波动，已暂停自动恢复，请点击继续生成剩余分集"
        return "任务执行中断，请重新发起"
    if error_code in {"provider_failed", "providerRejected", "llm_failed"}:
        if error_code == "provider_failed" and msg == "视频任务被供应商拒绝":
            return "视频生成请求未通过校验，请调整提示词或参考素材后重试"
        return _classify_upstream_error(msg, domain, is_media)
    if error_code in _SAFE_BUSINESS_ERROR_CODES and not _INTERNAL_LEAK_RE.search(msg):
        return msg

    if _INTERNAL_LEAK_RE.search(msg) or not _CHINESE_CHAR_RE.search(msg):
        return _classify_upstream_error(msg, domain, is_media)
    return msg
