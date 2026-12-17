"""Shared pieces for all job-site scrapers."""
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

from ..config import REQUEST_DELAY_SECONDS, USER_AGENT


class SourceBlocked(Exception):
    """The site refused us (403, captcha, bot check). We stop instead of retrying or working around it."""


@dataclass
class RawJob:
    source: str
    external_id: str
    title: str
    url: str
    company: str = ""
    location: str = ""
    description: str = ""
    posted_text: str = ""
    posted_at: str | None = None          # ISO timestamp (UTC) when known
    extra: dict = field(default_factory=dict)


class Fetcher:
    """One polite HTTP client per scan: fixed delay between requests, no retries on refusal."""

    def __init__(self):
        self.client = httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "he-IL,he;q=0.9,en;q=0.8"},
            follow_redirects=True,
            timeout=30,
        )
        self._last = 0.0

    def get(self, url: str, params: dict | None = None, delay: float | None = None) -> str:
        wait = (delay or REQUEST_DELAY_SECONDS) - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        r = self.client.get(url, params=params)
        self._last = time.monotonic()
        body = r.text
        if r.status_code in (403, 429) or "cf-error-details" in body or "<title>Just a moment" in body:
            raise SourceBlocked(f"{r.url.host} refused the request (HTTP {r.status_code})")
        r.raise_for_status()
        return body

    def close(self):
        self.client.close()


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


_HE_UNITS = [
    (r"דק", 1 / 60), (r"שעה|שעות", 1), (r"יום|ימים", 24), (r"שבוע|שבועות", 24 * 7), (r"חודש|חודשים", 24 * 30),
]


def hebrew_age_to_iso(text: str) -> str | None:
    """'לפני 3 שעות' / 'פורסם לפני יומיים' -> ISO timestamp. Returns None if it can't tell."""
    t = clean(text)
    if not t:
        return None
    if "יומיים" in t:
        hours = 48
    elif "שעתיים" in t:
        hours = 2
    else:
        m = re.search(r"(\d+)", t)
        n = int(m.group(1)) if m else 1
        hours = None
        for pattern, unit in _HE_UNITS:
            if re.search(pattern, t):
                hours = n * unit
                break
        if hours is None:
            return None
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="minutes")
