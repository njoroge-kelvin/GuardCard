"""Central structured (JSON) logging with automatic PAN / secret redaction.

Defence in depth: the application never intends to log a PAN (request bodies are never logged and
validation errors don't echo input), but anything that does reach a log record -- message text,
extra fields, exception tracebacks, uvicorn access lines with query strings -- is scrubbed here.
"""

import contextvars
import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any, TextIO

from app.core.config import settings

REDACTED = "[REDACTED]"
request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)

# 13-19 digits, optionally separated by single spaces/dashes, not part of a longer digit run.
# Deliberately shape-based (no Luhn check): a mistyped or test PAN must still never be logged.
_PAN_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_BEARER_RE = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]+")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*")
_KV_RE = re.compile(
    r"(?i)\b(password|passwd|pan|cvv|cvc|cvv2|secret|api[_-]?key|access[_-]?token|refresh[_-]?token|authorization)"
    r"""(["']?\s*[:=]\s*["']?)[^\s&"',}]+"""
)
SENSITIVE_KEYS = frozenset(
    {
        "password",
        "passwd",
        "pan",
        "cvv",
        "cvc",
        "cvv2",
        "secret",
        "api_key",
        "apikey",
        "authorization",
        "access_token",
        "refresh_token",
        "card_number",
        "number",
        "jwt_keys",
        "encryption_keys",
        "fingerprint_key",
    }
)


def redact(text: str) -> str:
    text = _PAN_RE.sub(REDACTED, text)
    text = _BEARER_RE.sub(r"\1" + REDACTED, text)
    text = _JWT_RE.sub(REDACTED, text)
    return _KV_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)


def redact_value(value: Any, key: str | None = None) -> Any:
    if key is not None and key.lower() in SENSITIVE_KEYS:
        return REDACTED
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, (bool, float)) or value is None:
        return value
    if isinstance(value, int):
        return REDACTED if len(str(abs(value))) >= 13 else value
    if isinstance(value, dict):
        return {str(k): redact_value(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [redact_value(v) for v in value]
    return redact(str(value))


_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
    "message",
    "asctime",
    "taskName",
}


class RedactingJsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        if (rid := request_id_var.get()) is not None:
            entry["request_id"] = rid
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                entry[key] = redact_value(value, key)
        if record.exc_info:
            entry["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, default=str)


def configure_logging(stream: TextIO | None = None, level: str | None = None) -> logging.Handler:
    """Install the JSON handler on the root logger and route uvicorn's loggers through it."""
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(RedactingJsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level or settings.LOG_LEVEL)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True
    return handler
