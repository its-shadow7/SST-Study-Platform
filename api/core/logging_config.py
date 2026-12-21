"""Structured JSON logging and secret/PII redaction filter."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import re
from typing import Any, Dict


_SECRET_PATTERNS = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(Basic\s+)[A-Za-z0-9+/=]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"((?:X-Amz-)?Signature\s*=\s*)[0-9a-fA-F]{16,}", re.IGNORECASE), r"\1[REDACTED]"),
    (
        re.compile(
            r'(["\']?(?:access_token|refresh_token|csrf_token|sst_access|sst_refresh|sst_csrf|token|password|secret|api_key)["\']?\s*[=:]\s*["\']?)[^"\'\s,;}\]]+',
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    (
        re.compile(
            r'(["\']?(?:x-csrf-token|x-smoke-secret|x-debug-timing)["\']?\s*[=:]\s*["\']?)[^"\'\r\n,}\]]+',
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    (
        re.compile(r"(/c/)[A-Za-z0-9\-_.~+/=]+(?=/|\?|\s|$)", re.IGNORECASE),
        r"\1[REDACTED]",
    ),
    (
        re.compile(r"(mongodb(?:\+srv)?://[^:\s/@]+:)[^\s]+(@[^\s/]+)", re.IGNORECASE),
        r"\1[REDACTED]\2",
    ),
    (
        re.compile(r"(rediss?://[^:\s/@]*:)[^\s/@]+(@[^\s/]+)", re.IGNORECASE),
        r"\1[REDACTED]\2",
    ),
    (re.compile(r"\bsk-[A-Za-z0-9\-_]{16,}\b"), "[REDACTED]"),
)


def redact_sensitive_text(value: str) -> str:
    """Scrub bearer tokens, cookies, JSON secrets, capability URLs, headers, and MongoDB URIs."""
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
            if record.exc_text:
                record.exc_text = redact_sensitive_text(record.exc_text)
        except Exception:
            pass
        return True


class RedactingTextFormatter(logging.Formatter):
    """Plain-text formatter that redacts secrets in both messages and exception tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_sensitive_text(super().format(record))


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON for log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        raw_msg = record.getMessage()
        redacted_msg = redact_sensitive_text(raw_msg)
        payload: Dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
        }
        parsed_obj: Any = None
        stripped = redacted_msg.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                candidate = json.loads(stripped)
                if isinstance(candidate, dict):
                    parsed_obj = candidate
            except Exception:
                parsed_obj = None
        if parsed_obj is not None:
            for k, v in parsed_obj.items():
                if k not in ("timestamp", "level", "logger"):
                    payload[k] = v
        else:
            payload["message"] = redacted_msg

        request_id = getattr(record, "request_id", None)
        if request_id and "request_id" not in payload:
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
        else RedactingTextFormatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    )
    for handler in root.handlers:
        if type(handler).__name__ != "LogCaptureHandler":
            handler.setFormatter(formatter)
        if not any(isinstance(f, SensitiveDataFilter) for f in handler.filters):
            handler.addFilter(redaction_filter)
