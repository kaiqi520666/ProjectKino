from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.modules.admin.schemas import AdminJobItemOut
from app.modules.canvas.models import Canvas
from app.modules.canvas.service import patch_canvas_node_error
from app.modules.jobs.error_sanitizer import (
    sanitize_user_job_error,
    sanitize_user_result_payload,
)
from app.modules.jobs.models import Job
from app.modules.jobs.schemas import JobOut


def test_sanitize_user_job_error_maps_internal_codes_and_preserves_safe_business_errors():
    assert (
        sanitize_user_job_error(
            "provider_not_configured", "尚未配置 CC 视频供应商 API Key", job_type="canvas_video"
        )
        == "视频生成服务暂未就绪，请稍后重试或联系客服"
    )
    assert (
        sanitize_user_job_error(
            "llm_provider_unavailable",
            "未配置可用的 OpenRouter 文本模型，请先在管理后台启用并填写 API Key",
            job_type="canvas_text",
        )
        == "文本生成服务暂未就绪，请稍后重试或联系客服"
    )
    assert (
        sanitize_user_job_error("oss_not_configured", "尚未配置阿里云 OSS", job_type="canvas_image")
        == "云端存储服务暂未就绪，请稍后重试或联系客服"
    )
    assert (
        sanitize_user_job_error(
            "oss_transfer_failed",
            "供应商已出图，但转存阿里云 OSS 失败：ConnectionResetError",
            job_type="canvas_image",
        )
        == "图片已生成，但保存失败，系统将自动核对处理"
    )
    assert (
        sanitize_user_job_error(
            "submissionUnknown",
            "视频供应商网络请求超时或中断，请勿重复提交",
            job_type="canvas_video",
        )
        == "视频生成请求超时，请勿重复提交，稍后查看结果"
    )
    assert (
        sanitize_user_job_error(
            "submissionUnknown",
            "缺少供应商任务编号，转人工核对",
            job_type="canvas_image",
        )
        == "图片生成状态确认中，系统核对后将自动结算或退回积分"
    )
    assert (
        sanitize_user_job_error(
            "poll_timeout",
            "视频生成轮询超时，待人工核对供应商结果",
            job_type="canvas_video",
        )
        == "视频生成超时，系统核对结果后将自动结算或退回积分"
    )
    assert (
        sanitize_user_job_error(
            "worker_lease_expired",
            "后台执行超时或进程中断，未获取到供应商任务号，已转人工核对（冻结积分暂保留）",
            job_type="canvas_video",
        )
        == "任务执行中断，系统核对结果后将自动结算或退回积分"
    )

    # 上游原始报错按类别脱敏
    assert (
        sanitize_user_job_error(
            "provider_failed",
            "[HTTP 400] prompt contains NSFW / safety policy violation",
            job_type="canvas_image",
        )
        == "内容未通过安全审核，请修改提示词或参考素材后重试"
    )
    assert (
        sanitize_user_job_error(
            "providerRejected",
            "[HTTP 503] system cpu overloaded (current: 92.9%)",
            job_type="canvas_video",
        )
        == "当前生成队列繁忙，请稍后重试"
    )
    assert (
        sanitize_user_job_error(
            "llm_failed",
            "模型调用失败 (HTTP 429)：Rate limit reached on OpenRouter",
            job_type="canvas_text",
        )
        == "当前请求较多，请稍后重试"
    )
    assert (
        sanitize_user_job_error(
            "llm_failed",
            "模型调用失败 (HTTP 504)：upstream request timeout",
            job_type="canvas_text",
        )
        == "文本生成超时，请稍后重试"
    )
    assert (
        sanitize_user_job_error(
            "provider_failed",
            "[HTTP 422] invalid aspect ratio 99:1",
            job_type="canvas_image",
        )
        == "生成参数或素材格式暂不支持，请调整后重试"
    )
    assert (
        sanitize_user_job_error(
            "providerRejected",
            "[HTTP 401] insufficient quota for api key",
            job_type="canvas_video",
        )
        == "视频生成服务暂不可用，请稍后重试"
    )
    assert (
        sanitize_user_job_error("ReadTimeout", "httpx.ReadTimeout on api.meaicc.com", job_type="canvas_video")
        == "视频生成超时，请稍后重试"
    )

    # 业务校验错误原文保留
    assert (
        sanitize_user_job_error(
            "prompt_has_removed_reference",
            "提示词包含已移除的引用（陈国栋），请先删除或重新 @ 引用素材后再生成",
            job_type="canvas_video",
        )
        == "提示词包含已移除的引用（陈国栋），请先删除或重新 @ 引用素材后再生成"
    )
    assert (
        sanitize_user_job_error("insufficient_credits", "积分不足，请充值后再试", job_type="canvas_image")
        == "积分不足，请充值后再试"
    )


def test_job_out_sanitizes_user_fields_while_admin_item_keeps_raw_diagnostics():
    now = datetime.now(UTC)
    raw_error = "[HTTP 503] system cpu overloaded on https://api.meaicc.com/v1"
    raw_upstream_url = "https://cc.example/raw-secret-temp.mp4"
    job = Job(
        id=uuid4(),
        user_id=7,
        canvas_id=uuid4(),
        job_type="canvas_video",
        target_id="node-1",
        status="review",
        step_index=3,
        step_total=4,
        step_label="任务已恢复，正在同步生成进度...",
        progress=85,
        provider_task_id="cc-task-999",
        input_payload={"modelId": "cc-sd2-fast-720"},
        result_payload={"upstreamUrl": raw_upstream_url, "videoKey": "framedrama/7/v.mp4"},
        error_code="oss_transfer_failed",
        error_message=raw_error,
        created_at=now,
    )

    user_out = JobOut.model_validate(job)
    assert user_out.error_message == "视频已生成，但保存失败，系统将自动核对处理"
    assert user_out.result_payload == {"videoKey": "framedrama/7/v.mp4"}
    assert "upstreamUrl" not in (user_out.result_payload or {})

    # 仅含 upstreamUrl 时，用户端应完全剔除为 None
    assert sanitize_user_result_payload({"upstreamUrl": raw_upstream_url}) is None

    # 数据库原对象 & 管理后台出参必须完整保留原始错误信息与 upstreamUrl
    assert job.error_message == raw_error
    assert job.result_payload == {"upstreamUrl": raw_upstream_url, "videoKey": "framedrama/7/v.mp4"}
    admin_out = AdminJobItemOut(
        id=job.id,
        user_id=job.user_id,
        user_email="user@example.com",
        user_nickname="测试用户",
        canvas_id=job.canvas_id,
        job_type=job.job_type,
        target_id=job.target_id,
        status=job.status,
        step_index=job.step_index,
        step_total=job.step_total,
        step_label=job.step_label,
        progress=job.progress,
        provider_task_id=job.provider_task_id,
        input_payload=job.input_payload,
        result_payload=job.result_payload,
        error_code=job.error_code,
        error_message=job.error_message,
        created_at=job.created_at,
    )
    assert admin_out.error_message == raw_error
    assert admin_out.result_payload is not None
    assert admin_out.result_payload["upstreamUrl"] == raw_upstream_url


class _FakeCanvasSession:
    def __init__(self, canvas: Canvas) -> None:
        self._canvas = canvas

    async def scalar(self, _stmt):
        return self._canvas

    async def flush(self) -> None:
        return None


@pytest.mark.asyncio
async def test_patch_canvas_node_error_writes_sanitized_last_error():
    canvas_id = uuid4()
    job_id = uuid4()
    canvas = Canvas(
        id=canvas_id,
        user_id=1,
        name="测试画布",
        graph_data={
            "nodes": [{"id": "n-img", "type": "image-generation", "position": {"x": 0, "y": 0}, "data": {}}],
            "edges": [],
        },
        version=1,
    )
    session = _FakeCanvasSession(canvas)
    ok = await patch_canvas_node_error(
        session,  # type: ignore[arg-type]
        canvas_id=canvas_id,
        node_id="n-img",
        error_message="供应商已出图，但转存阿里云 OSS 失败：ReadTimeout",
        job_id=job_id,
        error_code="oss_transfer_failed",
        job_type="canvas_image",
    )
    assert ok is True
    node_data = canvas.graph_data["nodes"][0]["data"]
    assert node_data["lastError"] == "图片已生成，但保存失败，系统将自动核对处理"
    assert node_data["lastJobId"] == str(job_id)
