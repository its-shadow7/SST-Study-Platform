"""Structured JSON logging and secret/PII redaction filter."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import re
from typing import Any, Dict


_SECRET_PATTERNS = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), r"\1[REDACTED]"),
    (
        re.compile(
            r"((?:sst_access|sst_refresh|sst_csrf|token|password|secret|api_key)\s*[=:]\s*)[^\s,;\"']+",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    (
        re.compile(r"(mongodb(?:\+srv)?://[^:\s/]+:)[^@\s]+(@)", re.IGNORECASE),
        r"\1[REDACTED]\2",
    ),
)


def redact_sensitive_text(value: str) -> str:
    """Scrub bearer tokens, session cookies, credentials, and MongoDB passwords."""
    result = value
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


class SensitiveDataFilter(logging.Filter):
    """Redacts sensitive credentials/tokens from log records before emission."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = redact_sensitive_text(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON for log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive_text(record.getMessage()),
        }
        request_id = getattr(record, "request_id", None)
        if request_id:
            payload["request_id"] = request_id
        if record.exc_info:
            payload["exception"] = redact_sensitive_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=True)


def configure_logging(json_logs: bool = False, level: int = logging.INFO) -> None:
    """Configure root logging with redaction filter and optional JSON formatting."""
    root = logging.getLogger()
    root.setLevel(level)
    if not root.handlers:
        root.addHandler(logging.StreamHandler())

    redaction_filter = SensitiveDataFilter()
    formatter: logging.Formatter = (
        JsonLogFormatter()
        if json_logs
        else logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    )
    for handler in root.handlers:
        handler.setFormatter(formatter)
        if not any(isinstance(f, SensitiveDataFilter) for f in handler.filters):
            handler.addFilter(redaction_filter)
