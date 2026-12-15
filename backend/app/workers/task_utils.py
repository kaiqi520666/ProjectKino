import asyncio
import math
from decimal import Decimal
from typing import Any

from pydantic_ai.exceptions import AgentRunError

from app.core.errors import AppError


def resolve_provider_duration_seconds(
    configuration: dict[str, Any] | None,
    key: str,
    *,
    default_seconds: float,
    min_seconds: float,
    max_seconds: float,
) -> float:
    """将供应商毫秒配置解析为带安全上下限的秒数，缺失或非法值回退默认值。"""
    raw = (configuration or {}).get(key)
    seconds = default_seconds
    if raw is not None and not isinstance(raw, bool):
        try:
            ms = float(raw)
        except (TypeError, ValueError):
            ms = float("nan")
        if math.isfinite(ms) and ms > 0:
            seconds = ms / 1000.0
    return max(min_seconds, min(seconds, max_seconds))

_IMAGE_SEMAPHORES: dict[tuple[int, int], asyncio.Semaphore] = {}

_VIDEO_SEMAPHORES: dict[tuple[int, int], asyncio.Semaphore] = {}

_VIDEO_DOWNLOAD_SEMAPHORES: dict[tuple[int, int], asyncio.Semaphore] = {}

_API_IMAGE_SEMAPHORES: dict[tuple[int, int], asyncio.Semaphore] = {}

_API_VIDEO_SEMAPHORES: dict[tuple[int, int], asyncio.Semaphore] = {}

_API_VIDEO_DOWNLOAD_SEMAPHORES: dict[tuple[int, int], asyncio.Semaphore] = {}

def _get_image_semaphore(limit: int) -> asyncio.Semaphore:
    bounded = max(1, int(limit))
    key = (id(asyncio.get_running_loop()), bounded)
    sem = _IMAGE_SEMAPHORES.get(key)
    if sem is None:
        sem = asyncio.Semaphore(bounded)
        _IMAGE_SEMAPHORES[key] = sem
    return sem

def _get_video_semaphore(limit: int) -> asyncio.Semaphore:
    bounded = max(1, int(limit))
    key = (id(asyncio.get_running_loop()), bounded)
    sem = _VIDEO_SEMAPHORES.get(key)
    if sem is None:
        sem = asyncio.Semaphore(bounded)
        _VIDEO_SEMAPHORES[key] = sem
    return sem

def _get_video_download_semaphore(limit: int) -> asyncio.Semaphore:
    bounded = max(1, int(limit))
    key = (id(asyncio.get_running_loop()), bounded)
    sem = _VIDEO_DOWNLOAD_SEMAPHORES.get(key)
    if sem is None:
        sem = asyncio.Semaphore(bounded)
        _VIDEO_DOWNLOAD_SEMAPHORES[key] = sem
    return sem


def _get_api_image_semaphore(limit: int) -> asyncio.Semaphore:
    bounded = max(1, int(limit))
    key = (id(asyncio.get_running_loop()), bounded)
    sem = _API_IMAGE_SEMAPHORES.get(key)
    if sem is None:
        sem = asyncio.Semaphore(bounded)
        _API_IMAGE_SEMAPHORES[key] = sem
    return sem


def _get_api_video_semaphore(limit: int) -> asyncio.Semaphore:
    bounded = max(1, int(limit))
    key = (id(asyncio.get_running_loop()), bounded)
    sem = _API_VIDEO_SEMAPHORES.get(key)
    if sem is None:
        sem = asyncio.Semaphore(bounded)
        _API_VIDEO_SEMAPHORES[key] = sem
    return sem


def _get_api_video_download_semaphore(limit: int) -> asyncio.Semaphore:
    bounded = max(1, int(limit))
    key = (id(asyncio.get_running_loop()), bounded)
    sem = _API_VIDEO_DOWNLOAD_SEMAPHORES.get(key)
    if sem is None:
        sem = asyncio.Semaphore(bounded)
        _API_VIDEO_DOWNLOAD_SEMAPHORES[key] = sem
    return sem

def _format_error(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, AppError):
        return exc.code, exc.message
    if isinstance(exc, AgentRunError):
        status = getattr(exc, "status_code", None)
        head = f"模型调用失败 (HTTP {status})" if status else type(exc).__name__
        cause = exc.__cause__
        detail = f"{head}：{str(cause)[:1000]}" if cause else f"{head}：{str(exc)[:1000]}"
        return "llm_failed", detail
    return type(exc).__name__, str(exc)[:1000] or "任务执行失败"

def _merge_usage_summary(
    existing: dict[str, Any] | None,
    step_usage: dict[str, Any],
) -> dict[str, Any]:
    if not existing:
        return dict(step_usage)
    prev_in = int(existing.get("inputTokens") or 0)
    prev_cache = int(existing.get("cacheReadTokens") or 0)
    prev_out = int(existing.get("outputTokens") or 0)
    prev_cost = Decimal(str(existing.get("cost") or "0"))

    add_in = int(step_usage.get("inputTokens") or 0)
    add_cache = int(step_usage.get("cacheReadTokens") or 0)
    add_out = int(step_usage.get("outputTokens") or 0)
    add_cost = Decimal(str(step_usage.get("cost") or "0"))

    merged = dict(step_usage)
    merged["inputTokens"] = prev_in + add_in
    merged["cacheReadTokens"] = prev_cache + add_cache
    merged["outputTokens"] = prev_out + add_out
    merged["cost"] = str((prev_cost + add_cost).quantize(Decimal("0.0001")))
    return merged

def _format_llm_charge_reason(job_type: str, detail: str | None = None) -> str:
    """将内部 LLM 任务类型与步骤标识格式化为面向用户的中文账单说明。"""
    if job_type in ("script_generate", "script_regenerate"):
        is_regen = job_type == "script_regenerate"
        if detail == "outline":
            return "重生成全剧大纲" if is_regen else "全剧大纲规划"
        if detail and detail.startswith("ep") and detail[2:].isdigit():
            ep_no = int(detail[2:])
            return f"第 {ep_no} 集剧本重写" if is_regen else f"第 {ep_no} 集剧本生成"
        return "重生成剧本" if is_regen else "剧本生成"
    if job_type == "script_episode_regenerate":
        return "单集剧本重写"
    if job_type == "assets_extract":
        return "项目资产识别"
    if job_type == "storyboard_generate":
        if detail == "clip_regenerate":
            return "片段分镜重绘"
        if detail == "all":
            return "全剧分镜规划"
        return "单集分镜规划"
    if job_type == "canvas_text":
        return "画布文本生成"
    return "文本模型生成"
