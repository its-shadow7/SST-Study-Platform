"""Pluggable content moderation providers with explicit availability and fallback policy."""
import asyncio
from dataclasses import dataclass, field
import json
import logging
import os
import re
import threading
import time
from typing import Dict, List, Literal, Optional, Protocol, Sequence
import httpx

from api.core.config import settings

logger = logging.getLogger("api.core.moderation_providers")

ProviderStatus = Literal["checked", "disabled", "unavailable"]

_FAILURE_LOG_INTERVAL_SECONDS = 60.0
_obs_lock = threading.Lock()
_last_provider_state: Dict[str, tuple[str, Optional[str]]] = {}
_last_failure_log_ts: Dict[str, float] = {}
_openai_async_clients: Dict[asyncio.AbstractEventLoop, httpx.AsyncClient] = {}
_openai_clients_lock = threading.Lock()


def _get_openai_async_client() -> httpx.AsyncClient:
    """Return a loop-local pooled AsyncClient for OpenAI moderation requests."""
    loop = asyncio.get_running_loop()
    with _openai_clients_lock:
        for dead_loop in [lp for lp in _openai_async_clients if lp.is_closed()]:
            _openai_async_clients.pop(dead_loop, None)
        client = _openai_async_clients.get(loop)
        if client is None or client.is_closed:
            client = httpx.AsyncClient(
                timeout=4.0,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
            _openai_async_clients[loop] = client
        return client


async def _discard_openai_client_for_current_loop() -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    with _openai_clients_lock:
        client = _openai_async_clients.pop(loop, None)
    if client is not None and not client.is_closed:
        try:
            await client.aclose()
        except Exception as exc:
            logger.warning("Failed to close discarded OpenAI moderation HTTP client: %s", exc)


async def close_moderation_clients() -> None:
    """Close shared HTTP client resources used by moderation providers."""
    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    with _openai_clients_lock:
        client = _openai_async_clients.pop(current_loop, None) if current_loop else None
        for dead_loop in [lp for lp in list(_openai_async_clients.keys()) if lp.is_closed()]:
            _openai_async_clients.pop(dead_loop, None)

    if client is not None and not client.is_closed:
        try:
            await client.aclose()
        except Exception as exc:
            logger.warning("Failed to close OpenAI moderation HTTP client: %s", exc)


def reset_moderation_observability() -> None:
    """Resets throttled moderation failure/state-transition tracking (useful in tests)."""
    with _obs_lock:
        _last_provider_state.clear()
        _last_failure_log_ts.clear()


def _record_provider_observation(
    provider: str,
    status: ProviderStatus,
    error_code: Optional[str] = None,
) -> None:
    """
    Logs provider state transitions and rate-limits repeated identical failure logs
    without ever recording submitted comment content or secrets.
    """
    state_key = (status, error_code)
    now = time.monotonic()
    policy = getattr(settings, "MODERATION_UNAVAILABLE_POLICY", "quarantine")

    should_log = False
    is_warning = status == "unavailable"
    with _obs_lock:
        prev = _last_provider_state.get(provider)
        _last_provider_state[provider] = state_key
        if status == "unavailable":
            fail_key = f"{provider}:{error_code or 'unknown'}"
            last_ts = _last_failure_log_ts.get(fail_key, 0.0)
            if prev != state_key or (now - last_ts) >= _FAILURE_LOG_INTERVAL_SECONDS:
                _last_failure_log_ts[fail_key] = now
                should_log = True
        elif prev is not None and prev != state_key:
            should_log = True

    if not should_log:
        return

    payload = json.dumps(
        {
            "event": "moderation_provider_state",
            "provider": provider,
            "status": status,
            "error_code": error_code,
            "policy": policy,
        }
    )
    if is_warning:
        logger.warning(payload)
    else:
        logger.info(payload)


@dataclass
class ModerationProviderResult:
    """Outcome of evaluating comment text with a single moderation provider."""

    provider: str
    status: ProviderStatus
    reasons: List[str] = field(default_factory=list)
    error_code: Optional[str] = None


@dataclass
class ModerationEvaluation:
    """Aggregated moderation decision across all configured providers."""

    reasons: List[str]
    status: ProviderStatus
    should_quarantine: bool
    provider_results: List[ModerationProviderResult] = field(default_factory=list)


class ModerationProvider(Protocol):
    name: str

    async def evaluate(self, text: str) -> List[str]:
        ...


def check_spam_heuristics(text: str) -> List[str]:
    """Evaluates comment text against rule-based spam, scam, and character-flood patterns."""
    reasons = []
    lower = text.lower()

    if re.search(r"(.)\1{7,}", text):
        reasons.append("spam/character-flood")

    spam_patterns = [
        r"\b(free\s+robux|free\s+crypto|free\s+bitcoin|buy\s+crypto|airdrop)\b",
        r"\b(t\.me\/|telegram\.me\/|wa\.me\/|whatsapp\.com\/channel\/)",
        r"\b(casino|betting|slots|win\s+real\s+money|prize\s+money)\b",
        r"\b(viagra|cialis|enhancement\s+pills)\b",
        r"\b(click\s+here\s+to\s+claim|claim\s+your\s+reward|earn\s+\$\d+)\b",
    ]
    for pattern in spam_patterns:
        if re.search(pattern, lower):
            reasons.append("spam/promotional")
            break

    urls = re.findall(r"https?://\S+|www\.\S+", lower)
    if len(urls) >= 3 or (
        len(urls) >= 1
        and any(
            bad in url
            for url in urls
            for bad in ["crypto", "airdrop", "claim", "free", "bonus", "gift", "freemoney", "t.me"]
        )
    ):
        reasons.append("spam/suspicious-links")

    return reasons


class SpamHeuristicProvider:
    name = "spam_heuristics"

    async def evaluate_detailed(self, text: str) -> ModerationProviderResult:
        reasons = check_spam_heuristics(text)
        return ModerationProviderResult(provider=self.name, status="checked", reasons=reasons)

    async def evaluate(self, text: str) -> List[str]:
        return (await self.evaluate_detailed(text)).reasons


class OpenAIModerationProvider:
    name = "openai_moderation"

    async def evaluate_detailed(self, text: str) -> ModerationProviderResult:
        enabled_cfg = getattr(settings, "OPENAI_MODERATION_ENABLED", None)
        api_key = (
            getattr(settings, "OPENAI_API_KEY", None) or os.getenv("OPENAI_API_KEY", "")
        ).strip()

        if enabled_cfg is False or (enabled_cfg is None and not api_key):
            _record_provider_observation(self.name, "disabled")
            return ModerationProviderResult(provider=self.name, status="disabled", reasons=[])

        if enabled_cfg is True and not api_key:
            _record_provider_observation(self.name, "unavailable", "missing_api_key")
            return ModerationProviderResult(
                provider=self.name,
                status="unavailable",
                reasons=[],
                error_code="missing_api_key",
            )

        try:
            client = _get_openai_async_client()
            resp = await client.post(
                "https://api.openai.com/v1/moderations",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={"input": text},
            )
        except httpx.TimeoutException:
            _record_provider_observation(self.name, "unavailable", "timeout")
            return ModerationProviderResult(
                provider=self.name, status="unavailable", reasons=[], error_code="timeout"
            )
        except httpx.RequestError:
            _record_provider_observation(self.name, "unavailable", "connection_error")
            return ModerationProviderResult(
                provider=self.name,
                status="unavailable",
                reasons=[],
                error_code="connection_error",
            )
        except Exception:
            await _discard_openai_client_for_current_loop()
            _record_provider_observation(self.name, "unavailable", "unexpected_error")
            return ModerationProviderResult(
                provider=self.name,
                status="unavailable",
                reasons=[],
                error_code="unexpected_error",
            )

        if resp.status_code != 200:
            code = f"http_{resp.status_code}"
            _record_provider_observation(self.name, "unavailable", code)
            return ModerationProviderResult(
                provider=self.name, status="unavailable", reasons=[], error_code=code
            )

        try:
            data = resp.json()
            results = data.get("results") if isinstance(data, dict) else None
            if (
                not isinstance(results, list)
                or not results
                or not isinstance(results[0], dict)
                or not isinstance(results[0].get("categories"), dict)
            ):
                raise ValueError("Malformed moderation payload")
            categories = results[0]["categories"]
            flagged = [str(cat) for cat, is_flagged in categories.items() if is_flagged is True]
        except Exception:
            _record_provider_observation(self.name, "unavailable", "malformed_response")
            return ModerationProviderResult(
                provider=self.name,
                status="unavailable",
                reasons=[],
                error_code="malformed_response",
            )

        _record_provider_observation(self.name, "checked")
        return ModerationProviderResult(provider=self.name, status="checked", reasons=flagged)

    async def evaluate(self, text: str) -> List[str]:
        return (await self.evaluate_detailed(text)).reasons


class CompositeModerationPipeline:
    """
    Runs all moderation providers, distinguishes checked/disabled/unavailable states,
    and applies MODERATION_UNAVAILABLE_POLICY when a configured provider fails.
    """

    def __init__(self, providers: Sequence[ModerationProvider]):
        self._providers = list(providers)

    async def evaluate_detailed(self, text: str) -> ModerationEvaluation:
        if not text:
            return ModerationEvaluation(reasons=[], status="checked", should_quarantine=False)

        results: List[ModerationProviderResult] = []
        raw_reasons: List[str] = []

        for provider in self._providers:
            detailed_fn = getattr(provider, "evaluate_detailed", None)
            if callable(detailed_fn):
                res = await detailed_fn(text)
            else:
                legacy_reasons = await provider.evaluate(text)
                res = ModerationProviderResult(
                    provider=getattr(provider, "name", "custom"),
                    status="checked",
                    reasons=list(legacy_reasons or []),
                )
            results.append(res)
            raw_reasons.extend(res.reasons)

        has_unavailable = any(r.status == "unavailable" for r in results)
        has_disabled = any(r.status == "disabled" for r in results)

        if has_unavailable:
            overall_status: ProviderStatus = "unavailable"
        elif has_disabled:
            overall_status = "disabled"
        else:
            overall_status = "checked"

        policy = getattr(settings, "MODERATION_UNAVAILABLE_POLICY", "quarantine")
        should_quarantine = bool(raw_reasons) or (has_unavailable and policy == "quarantine")
        if has_unavailable and policy == "quarantine":
            raw_reasons.append("moderation/provider_unavailable")

        deduped_reasons = list(dict.fromkeys(raw_reasons))
        return ModerationEvaluation(
            reasons=deduped_reasons,
            status=overall_status,
            should_quarantine=should_quarantine,
            provider_results=results,
        )

    async def evaluate(self, text: str) -> List[str]:
        return (await self.evaluate_detailed(text)).reasons


default_moderation_pipeline = CompositeModerationPipeline(
    [
        SpamHeuristicProvider(),
        OpenAIModerationProvider(),
    ]
)
