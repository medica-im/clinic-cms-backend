"""The lists that flag links and addresses, refreshed from public feeds.

Kept locally so that checking a message never sends its links anywhere.
URLhaus is left out: its exports now need an abuse.ch key.
"""
import logging
from dataclasses import dataclass
from typing import Awaitable, Callable, Literal

import httpx

from messaging import store

logger = logging.getLogger(__name__)

# Fewer entries than this is a broken feed, not a clean internet.
MIN_ENTRIES = 20


@dataclass(frozen=True)
class Feed:
    url: str
    kind: Literal["host", "url"]


SOURCES = {
    "phishing_database": Feed(
        "https://raw.githubusercontent.com/Phishing-Database/Phishing.Database/master/phishing-domains-ACTIVE.txt",
        "host",
    ),
    # Where https://openphish.com/feed.txt redirects.
    "openphish": Feed("https://raw.githubusercontent.com/openphish/public_feed/refs/heads/main/feed.txt", "url"),
}
DISPOSABLE_URL = (
    "https://raw.githubusercontent.com/disposable-email-domains/disposable-email-domains/main/"
    "disposable_email_blocklist.conf"
)

Fetch = Callable[[str], Awaitable[str]]


async def fetch(url: str) -> str:
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.text


def parse(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


async def _entries(name: str, url: str, get: Fetch) -> list[str] | None:
    try:
        entries = parse(await get(url))
    except (OSError, httpx.HTTPError) as error:
        logger.warning("feed %s not fetched, its previous list stays: %s", name, error)
        return None
    if len(entries) < MIN_ENTRIES:
        logger.warning("feed %s has only %d entries, its previous list stays", name, len(entries))
        return None
    return entries


async def sync_all(get: Fetch = fetch) -> dict[str, int | None]:
    """Each list's new size, or None where the previous one was kept."""
    counts: dict[str, int | None] = {}
    for name, feed in SOURCES.items():
        entries = await _entries(name, feed.url, get)
        if entries is not None:
            await store.replace_blocklist(
                name, hosts=entries if feed.kind == "host" else [], urls=entries if feed.kind == "url" else []
            )
        counts[name] = None if entries is None else len(entries)
    domains = await _entries("disposable", DISPOSABLE_URL, get)
    if domains is not None:
        await store.replace_disposable_domains(domains)
    counts["disposable"] = None if domains is None else len(domains)
    return counts
