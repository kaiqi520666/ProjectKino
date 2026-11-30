from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import model_validator

from app.core.schemas import CamelModel
from app.modules.jobs.error_sanitizer import (
    sanitize_user_job_error,
    sanitize_user_result_payload,
)


class JobOut(CamelModel):
    id: UUID
    project_id: UUID | None = None
    canvas_id: UUID | None = None
    job_type: str
    target_id: str | None = None
    status: str
    step_index: int
    step_total: int
    step_label: str
    progress: int
    result_payload: dict[str, Any] | None = None
    job_meta: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    usage_summary: dict[str, Any] | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @model_validator(mode="after")
    def _sanitize_for_user(self) -> "JobOut":
        self.error_message = sanitize_user_job_error(
            self.error_code, self.error_message, job_type=self.job_type
        )
        self.result_payload = sanitize_user_result_payload(self.result_payload)
        return self


class JobListOut(CamelModel):
    items: list[JobOut]
