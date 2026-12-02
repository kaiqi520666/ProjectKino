from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class _RequestBodyTooLargeError(Exception):
    pass


class RequestBodyLimitMiddleware:
    """ASGI 请求体体积硬上限守卫，防止超大 Payload 触发内存峰值。"""

    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self.max_bytes <= 0:
            await self.app(scope, receive, send)
            return

        content_length_raw: bytes | None = None
        for header_name, header_value in scope.get("headers") or ():
            if header_name.lower() == b"content-length":
                content_length_raw = header_value
                break

        if content_length_raw is not None:
            try:
                declared_length = int(content_length_raw.decode("ascii").strip())
            except (UnicodeDecodeError, ValueError):
                declared_length = -1
            if declared_length > self.max_bytes:
                await self._send_too_large(scope, receive, send)
                return

        received_bytes = 0
        response_started = False

        async def guarded_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                if body:
                    received_bytes += len(body)
                    if received_bytes > self.max_bytes:
                        raise _RequestBodyTooLargeError()
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, guarded_receive, tracked_send)
        except _RequestBodyTooLargeError:
            if response_started:
                return
            await self._send_too_large(scope, receive, send)

    async def _send_too_large(self, scope: Scope, receive: Receive, send: Send) -> None:
        msg = "请求体超出大小限制"
        path = str(scope.get("path") or "")
        if path == "/v1" or path.startswith("/v1/"):
            content = {
                "error": {
                    "message": msg,
                    "type": "invalid_request_error",
                    "param": None,
                    "code": "payload_too_large",
                }
            }
        else:
            content = {"code": "payload_too_large", "message": msg, "detail": msg, "data": None}
        response = JSONResponse(status_code=413, content=content)
        await response(scope, receive, send)
