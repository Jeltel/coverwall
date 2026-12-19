"""Shared pieces for the music sources."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import requests

USER_AGENT = "coverwall/1.0"
TIMEOUT = 20

# Periods as the web interface knows them. Sources map these to their own names.
PERIODS = ("7day", "1month", "3month", "6month", "12month", "overall")


class SourceError(Exception):
    """A problem worth showing to the user as is."""


@dataclass
class Entry:
    """One album as a source reports it."""
    artist: str
    album: str
    playcount: int
    image_url: str | None  # None: look the cover up elsewhere


def get_json(session: requests.Session, url: str, *, service: str, **kwargs) -> tuple[int, dict]:
    """GET a JSON document. Returns (status, body); body is {} for an empty answer."""
    try:
        # Without an explicit Accept some gateways (ListenBrainz) answer with an HTML check page.
        r = session.get(url, timeout=TIMEOUT, headers={"Accept": "application/json"}, **kwargs)
    except requests.RequestException as e:
        raise SourceError(f"Could not reach {service}: {e.__class__.__name__}") from e
    if r.status_code == 204 or not r.content:
        return r.status_code, {}
    if r.headers.get("Content-Type", "").startswith("text/html"):
        # e.g. a "verifying your browser" page when the service is busy
        raise SourceError(f"{service} is busy or held the request back; try again in a minute")
    try:
        return r.status_code, r.json()
    except ValueError:
        raise SourceError(f"{service} answered with HTTP {r.status_code}") from None


class RateLimiter:
    """At most `per_second` calls per second, shared between threads."""

    def __init__(self, per_second: float):
        self.interval = 1.0 / per_second
        self.lock = threading.Lock()
        self.next = 0.0

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            delay = self.next - now
            self.next = max(now, self.next) + self.interval
        if delay > 0:
            time.sleep(delay)
