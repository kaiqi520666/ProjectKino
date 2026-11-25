import logging
import sys
from typing import Any

import structlog

_SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "api_key",
    "apikey",
    "access_key_secret",
    "accesskeysecret",
    "secret",
    "token",
    "authorization",
    "cookie",
}


def _redact_value(value: Any, *, _depth: int = 0) -> Any:
    if _depth >= 8:
        return value
    if isinstance(value, dict):
        return {
            k: "***"
            if isinstance(k, str) and k.lower() in _SENSITIVE_KEYS
            else _redact_value(v, _depth=_depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item, _depth=_depth + 1) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_value(item, _depth=_depth + 1) for item in value)
    return value


def _redact_sensitive(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    for key in list(event_dict.keys()):
        if isinstance(key, str) and key.lower() in _SENSITIVE_KEYS:
            event_dict[key] = "***"
        else:
            event_dict[key] = _redact_value(event_dict[key])
    return event_dict


def configure_logging(level: str = "INFO") -> None:
    log_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", stream=sys.stderr, level=log_level, force=True)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _redact_sensitive,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
        cache_logger_on_first_use=True,
    )
