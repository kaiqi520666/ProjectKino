"""External OpenAI-compatible API routes mounted under /v1."""

from app.api.open_v1.routes import router

__all__ = ["router"]
