"""Lightweight per-request timing instrumentation for Server-Timing headers and logs."""
from contextlib import contextmanager
from contextvars import ContextVar, Token
import threading
import time
from typing import Dict, Iterator, Optional

_TRACKED_METRICS = ("auth", "db", "ser", "app")


class RequestTimer:
    """Thread-safe per-request accumulator for Server-Timing stage durations."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._durations_ms: Dict[str, float] = {name: 0.0 for name in _TRACKED_METRICS}

    def add(self, metric: str, duration_ms: float) -> None:
        """Accumulates duration in milliseconds under a tracked stage metric."""
        if duration_ms < 0:
            duration_ms = 0.0
        with self._lock:
            self._durations_ms[metric] = self._durations_ms.get(metric, 0.0) + duration_ms

    @contextmanager
    def measure(self, metric: str) -> Iterator[None]:
        """Context manager measuring elapsed wall-clock milliseconds for a stage."""
        start = time.perf_counter()
        try:
            yield
        finally:
            self.add(metric, (time.perf_counter() - start) * 1000.0)

    def snapshot(self, total_ms: float) -> Dict[str, float]:
        """Returns rounded millisecond totals for auth, db, ser, app, and total."""
        with self._lock:
            auth_ms = round(self._durations_ms.get("auth", 0.0), 2)
            db_ms = round(self._durations_ms.get("db", 0.0), 2)
            ser_ms = round(self._durations_ms.get("ser", 0.0), 2)
            explicit_app_ms = self._durations_ms.get("app", 0.0)

        clean_total = round(max(0.0, total_ms), 2)
        if explicit_app_ms > 0.0:
            app_ms = round(explicit_app_ms, 2)
        else:
            # `auth` includes the user DB lookup, so derive `app` from non-overlapping spans.
            app_ms = round(max(0.0, clean_total - db_ms - ser_ms), 2)

        return {
            "auth": auth_ms,
            "db": db_ms,
            "ser": ser_ms,
            "app": app_ms,
            "total": clean_total,
        }

    def format_server_timing(self, total_ms: float) -> str:
        """Formats metrics into a valid HTTP Server-Timing header value."""
        metrics = self.snapshot(total_ms)
        return (
            f"auth;dur={metrics['auth']:.2f}, "
            f"db;dur={metrics['db']:.2f}, "
            f"ser;dur={metrics['ser']:.2f}, "
            f"app;dur={metrics['app']:.2f}, "
            f"total;dur={metrics['total']:.2f}"
        )

    def to_log_dict(self, total_ms: float) -> Dict[str, float]:
        """Returns numeric timing metrics safe for structured request logs (zero PII)."""
        return self.snapshot(total_ms)


_request_timer_var: ContextVar[Optional[RequestTimer]] = ContextVar(
    "sst_request_timer", default=None
)


def start_request_timer() -> tuple[RequestTimer, Token[Optional[RequestTimer]]]:
    """Starts a fresh RequestTimer for the active request and returns (timer, token)."""
    timer = RequestTimer()
    token = _request_timer_var.set(timer)
    return timer, token


def get_request_timer() -> Optional[RequestTimer]:
    """Returns the active RequestTimer for this context, if any."""
    return _request_timer_var.get()


def reset_request_timer(token: Token[Optional[RequestTimer]]) -> None:
    """Restores the previous RequestTimer context variable state."""
    _request_timer_var.reset(token)


@contextmanager
def measure_stage(metric: str) -> Iterator[None]:
    """Measures a stage when a RequestTimer is active; no-op outside HTTP requests."""
    timer = _request_timer_var.get()
    if timer is None:
        yield
        return
    with timer.measure(metric):
        yield
