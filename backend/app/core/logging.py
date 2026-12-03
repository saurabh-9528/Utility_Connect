"""Structured JSON logging with automatic PII, token, and secret redaction."""

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

_REDACTED = "[REDACTED]"

_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_BEARER_RE = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b")
_KV_SECRET_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|jwt_secret|refresh_token|access_token|"
    r"token_hash|authorization|cookie|set-cookie|demo_pin|demo_pin_hash)\b\s*[:=]\s*([^\s,;\"']+)"
)

_SENSITIVE_FIELD_NAMES = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "secret",
        "jwt_secret",
        "jwt_secret_previous",
        "demo_pin",
        "demo_pin_hash",
        "token",
        "access_token",
        "refresh_token",
        "token_hash",
        "authorization",
        "cookie",
        "set-cookie",
        "set_cookie",
        "x-api-key",
    }
)

_STANDARD_RECORD_ATTRS = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "taskName",
    }
)


def mask_email(value: str) -> str:
    """Mask email local-part while preserving the domain for diagnostics."""
    return _EMAIL_RE.sub(r"\1***@\2", value)


def redact_sensitive_text(text: str) -> str:
    """Redact tokens, authorization headers, secrets, and mask emails in free-form text."""
    redacted = _BEARER_RE.sub(rf"\1 {_REDACTED}", text)
    redacted = _JWT_RE.sub(_REDACTED, redacted)
    redacted = _KV_SECRET_RE.sub(rf"\1={_REDACTED}", redacted)
    return mask_email(redacted)


def sanitize_log_value(value: Any, key_hint: str | None = None) -> Any:
    """Recursively redact sensitive keys/values in structured log payloads."""
    if key_hint is not None and key_hint.strip().lower() in _SENSITIVE_FIELD_NAMES:
        return _REDACTED

    if isinstance(value, dict):
        return {
            str(k): sanitize_log_value(v, key_hint=str(k))
            for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [sanitize_log_value(item) for item in value]
    if isinstance(value, str):
        return redact_sensitive_text(value)
    return value


class StructuredJsonFormatter(logging.Formatter):
    """Format log records as single-line JSON with PII and credential redaction."""

    def format(self, record: logging.LogRecord) -> str:
        """Render a log record as redacted JSON."""
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "module": record.module,
            "message": redact_sensitive_text(record.getMessage()),
        }

        if record.exc_info and record.exc_info[0] is not None:
            exc_type = record.exc_info[0].__name__
            exc_msg = redact_sensitive_text(str(record.exc_info[1])) if record.exc_info[1] else ""
            payload["exception"] = {"type": exc_type, "message": exc_msg}

        extras: dict[str, Any] = {}
        for key, val in record.__dict__.items():
            if key in _STANDARD_RECORD_ATTRS or key.startswith("_"):
                continue
            extras[key] = sanitize_log_value(val, key_hint=key)
        if extras:
            payload["context"] = extras

        return json.dumps(payload, default=str, ensure_ascii=True)


def configure_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure the root `utility_connect` logger with the JSON redacting formatter."""
    app_logger = logging.getLogger("utility_connect")
    app_logger.setLevel(level)
    app_logger.handlers.clear()

    handler = logging.StreamHandler()
    handler.setFormatter(StructuredJsonFormatter())
    app_logger.addHandler(handler)
    app_logger.propagate = False
    return app_logger
