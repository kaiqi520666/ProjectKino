from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = structlog.get_logger(__name__)


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def _is_openai_api_path(request: Request) -> bool:
    path = request.url.path
    return path == "/v1" or path.startswith("/v1/")


def _openai_error_type(status_code: int, code: str | None = None) -> str:
    if status_code == 401:
        return "authentication_error"
    if status_code == 402 or code == "insufficient_credits":
        return "insufficient_credits_error"
    if status_code == 403:
        return "permission_error"
    if status_code == 404:
        return "not_found_error"
    if status_code == 429:
        return "rate_limit_error"
    if status_code in (400, 422):
        return "invalid_request_error"
    if status_code >= 500:
        return "server_error"
    return "api_error"


def _openai_error_json(
    *,
    status_code: int,
    code: str | None,
    message: str,
    param: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "message": message,
                "type": _openai_error_type(status_code, code),
                "param": param,
                "code": code,
            }
        },
        headers=headers,
    )


def register_errors(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        if _is_openai_api_path(request):
            param = exc.details.get("param") if isinstance(exc.details, dict) else None
            return _openai_error_json(
                status_code=exc.status_code,
                code=exc.code,
                message=exc.message,
                param=str(param) if isinstance(param, str) else None,
                headers=exc.headers,
            )
        body: dict[str, Any] = {
            "code": exc.code,
            "message": exc.message,
            "detail": exc.message,
            "data": exc.details,
        }
        return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else None
        msg = "请求参数校验失败"
        loc = ""
        if first:
            loc = ".".join(str(part) for part in first.get("loc", []) if part != "body")
            err = first.get("msg", "")
            msg = f"参数 {loc} 无效：{err}" if loc else f"参数无效：{err}"
        if _is_openai_api_path(request):
            return _openai_error_json(
                status_code=400,
                code="invalid_request_error",
                message=msg,
                param=loc or None,
            )
        return JSONResponse(
            status_code=422,
            content={"code": "validation_error", "message": msg, "detail": msg, "data": None},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        msg = exc.detail if isinstance(exc.detail, str) else "请求失败"
        if _is_openai_api_path(request):
            return _openai_error_json(
                status_code=exc.status_code,
                code=f"http_{exc.status_code}",
                message=msg,
                headers=exc.headers,
            )
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": f"http_{exc.status_code}", "message": msg, "detail": msg, "data": None},
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_exception", exception_type=type(exc).__name__)
        msg = "服务内部错误，请稍后重试"
        if _is_openai_api_path(request):
            return _openai_error_json(
                status_code=500,
                code="internal_error",
                message=msg,
            )
        return JSONResponse(
            status_code=500,
            content={"code": "internal_error", "message": msg, "detail": msg, "data": None},
        )
