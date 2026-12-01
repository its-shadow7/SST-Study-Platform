"""Pluggable content moderation providers for comment safety screening."""
import logging
import os
import re
from typing import List, Protocol, Sequence
import httpx

from api.core.config import settings

logger = logging.getLogger("api.core.moderation_providers")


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

    async def evaluate(self, text: str) -> List[str]:
        return check_spam_heuristics(text)


class OpenAIModerationProvider:
    name = "openai_moderation"

    async def evaluate(self, text: str) -> List[str]:
        api_key = getattr(settings, "OPENAI_API_KEY", None) or os.getenv("OPENAI_API_KEY", "").strip()
        if not api_key:
            return []

        flagged: List[str] = []
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/moderations",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json={"input": text},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    results = data.get("results", [])
                    if results:
                        categories = results[0].get("categories", {})
                        flagged.extend(cat for cat, is_flagged in categories.items() if is_flagged is True)
                else:
                    logger.error("OpenAI Moderation API returned %s: %s", resp.status_code, resp.text)
        except Exception as exc:
            logger.error("Moderation API request failed: %s", exc)
        return flagged


class CompositeModerationPipeline:
    """Runs an ordered sequence of ModerationProvider implementations and deduplicates flags."""

    def __init__(self, providers: Sequence[ModerationProvider]):
        self._providers = list(providers)

    async def evaluate(self, text: str) -> List[str]:
        if not text:
            return []
        reasons: List[str] = []
        for provider in self._providers:
            reasons.extend(await provider.evaluate(text))
        return list(dict.fromkeys(reasons))


default_moderation_pipeline = CompositeModerationPipeline(
    [
        SpamHeuristicProvider(),
        OpenAIModerationProvider(),
    ]
)
