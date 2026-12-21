"""Lightweight per-request timing instrumentation and secure Server-Timing exposure."""
from contextlib import contextmanager
from contextvars import ContextVar, Token
import hmac
import threading
import time
from typing import Dict, Iterator, Optional
from fastapi import Request

from api.core.config import settings

_TRACKED_METRICS = ("db_user", "db_note", "db_wait", "auth_work", "ser", "app")


class RequestTimer:
    """
    Thread-safe per-request accumulator for granular request stage durations.

    Tracked metrics (milliseconds):
    - ``db_user``: repository execution time for ``users.get_by_sub()``.
    - ``db_note``: repository execution time for note lookup (``get_by_id()`` or ``get_access_meta()``).
    - ``db_wait``: actual wall-clock time spent waiting on database operations (concurrent
      submission wait window for parallel lookups, plus any sequential DB waits).
    - ``auth_work``: JWT verification and in-memory user/note authorization work, excluding DB waiting.
    - ``ser``: response serialization time.
    - ``app``: other non-overlapping application processing time.
    - ``total``: total backend request duration.

    Note on overlapping timings: ``db_user`` and ``db_note`` overlap inside ``db_wait`` when
    submitted concurrently. Never sum ``db_user + db_note`` to estimate ``db_wait``, and never
    add ``db_user`` or ``db_note`` on top of ``db_wait`` when reconciling ``total``.
    """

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

    @contextmanager
    def measure_sequential_db(self, metric: str) -> Iterator[None]:
        """Measures a sequential DB lookup and adds the duration once to both `metric` and `db_wait`."""
        start = time.perf_counter()
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            if elapsed_ms < 0:
                elapsed_ms = 0.0
            with self._lock:
                self._durations_ms[metric] = self._durations_ms.get(metric, 0.0) + elapsed_ms
                self._durations_ms["db_wait"] = (
                    self._durations_ms.get("db_wait", 0.0) + elapsed_ms
                )

    def snapshot(self, total_ms: float) -> Dict[str, float]:
        """Returns rounded millisecond metrics for headers and internal structured logs."""
        with self._lock:
            db_user_ms = round(self._durations_ms.get("db_user", 0.0), 2)
            db_note_ms = round(self._durations_ms.get("db_note", 0.0), 2)
            db_wait_ms = round(self._durations_ms.get("db_wait", 0.0), 2)
            auth_work_ms = round(self._durations_ms.get("auth_work", 0.0), 2)
            ser_ms = round(self._durations_ms.get("ser", 0.0), 2)
            explicit_app_ms = self._durations_ms.get("app", 0.0)

        clean_total = round(max(0.0, total_ms), 2)
        if explicit_app_ms > 0.0:
            app_ms = round(explicit_app_ms, 2)
        else:
            # Non-overlapping spans: `auth_work` excludes DB waiting, while `db_user`/`db_note`
            # overlap inside `db_wait` during parallel lookups.
            app_ms = round(
                max(0.0, clean_total - auth_work_ms - db_wait_ms - ser_ms),
                2,
            )

        return {
            "db_user": db_user_ms,
            "db_note": db_note_ms,
            "db_wait": db_wait_ms,
            "auth_work": auth_work_ms,
            "ser": ser_ms,
            "app": app_ms,
            "total": clean_total,
        }

    def format_server_timing(self, total_ms: float) -> str:
        """Formats metrics into a valid HTTP Server-Timing header value."""
        metrics = self.snapshot(total_ms)
        return (
            f"db_user;dur={metrics['db_user']:.2f}, "
            f"db_note;dur={metrics['db_note']:.2f}, "
            f"db_wait;dur={metrics['db_wait']:.2f}, "
            f"auth_work;dur={metrics['auth_work']:.2f}, "
            f"ser;dur={metrics['ser']:.2f}, "
            f"app;dur={metrics['app']:.2f}, "
            f"total;dur={metrics['total']:.2f}"
        )

    def to_log_dict(self, total_ms: float) -> Dict[str, float]:
        """Returns numeric timing metrics safe for internal structured logs (zero PII)."""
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


@contextmanager
def measure_sequential_db(metric: str) -> Iterator[None]:
    """Measures a sequential DB query once under both `metric` and `db_wait`."""
    timer = _request_timer_var.get()
    if timer is None:
        yield
        return
    with timer.measure_sequential_db(metric):
        yield


def should_expose_server_timing(request: Request, cfg=None) -> bool:
    """
    Determines whether `Server-Timing` should be attached to this HTTP response.

    - Development defaults to enabled (`ENABLE_SERVER_TIMING` unset or True).
    - Production disables exposure by default unless `ENABLE_SERVER_TIMING=True`,
      or the request supplies `X-Debug-Timing` matching a non-empty configured
      `SERVER_TIMING_DEBUG_TOKEN` using constant-time comparison.
    """
    active_cfg = cfg or settings
    explicit_flag = getattr(active_cfg, "ENABLE_SERVER_TIMING", None)
    if explicit_flag is True:
        return True
    if explicit_flag is None and not (
        getattr(active_cfg, "is_deployed", False) or getattr(active_cfg, "is_production", False)
    ):
        return True

    configured_secret = (getattr(active_cfg, "SERVER_TIMING_DEBUG_TOKEN", "") or "").strip()
    if len(configured_secret) < 24:
        return False

    provided_header = (request.headers.get("x-debug-timing") or "").strip()
    if not provided_header:
        return False

    return hmac.compare_digest(
        provided_header.encode("utf-8"),
        configured_secret.encode("utf-8"),
    )
