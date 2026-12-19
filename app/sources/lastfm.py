"""Last.fm: top albums per period.

Since December 2026 Last.fm only answers read calls when the owner of the API
key has a Pro subscription.
"""
from __future__ import annotations

import re

import requests

from .base import PERIODS, Entry, SourceError, get_json

NAME = "Last.fm"
API_URL = "https://ws.audioscrobbler.com/2.0/"
# Last.fm serves this grey star when an album has no artwork.
PLACEHOLDER = "2a96cbd8b46e442fc41c2b86b821562f"
SIZE_PRIORITY = ("mega", "extralarge", "large", "medium", "small")
PAGE_SIZE = 200


def best_image(images: list[dict]) -> str | None:
    """URL of the largest image Last.fm offers, or None when there is no real cover."""
    by_size = {img.get("size"): img.get("#text") for img in images or []}
    for size in SIZE_PRIORITY:
        url = by_size.get(size)
        if url and PLACEHOLDER not in url:
            return url
    return None


def full_size(url: str) -> str:
    """Ask the image server for 770 px instead of the size in the URL (like /300x300/).

    Without a size segment Last.fm serves the original upload, which can be 4000 px and 9 MB.
    """
    return re.sub(r"/i/u/(?:[^/]+/)?([^/]+)$", r"/i/u/770x0/\1", url)


def alternatives(url: str) -> list[str]:
    """Other sizes to try when the 770 px version of a cover is missing."""
    m = re.search(r"/i/u/770x0/([^/]+)$", url)
    if not m or "lastfm" not in url:
        return []
    base = url[: m.start()]
    return [f"{base}/i/u/{m.group(1)}", f"{base}/i/u/300x300/{m.group(1)}"]


def _call(session: requests.Session, api_key: str, **params) -> dict:
    params |= {"api_key": api_key, "format": "json"}
    status, data = get_json(session, API_URL, service=NAME, params=params)
    if "error" in data:
        code = data["error"]
        msg = data.get("message", "unknown error")
        if code in (10, 26):
            msg = "the API key is invalid"
        elif code == 33:
            msg = ("since December 2026 the read API only works when the owner of the "
                   "API key has Last.fm Pro. Try ListenBrainz or Deezer instead")
        raise SourceError(f"Last.fm: {msg}")
    if status >= 400:
        raise SourceError(f"Last.fm answered with HTTP {status}")
    return data


def fetch(session: requests.Session, user: str, period: str, limit: int, *, api_key: str = "") -> list[Entry]:
    if not api_key:
        raise SourceError("no Last.fm API key set (LASTFM_API_KEY)")
    if period not in PERIODS:
        raise SourceError(f"unknown period {period!r}")
    raw: list[dict] = []
    page = 1
    while len(raw) < limit:
        data = _call(session, api_key, method="user.getTopAlbums", user=user,
                     period=period, limit=PAGE_SIZE, page=page)
        top = data.get("topalbums", {})
        batch = top.get("album", [])
        raw += batch
        if not batch or page >= int(top.get("@attr", {}).get("totalPages", 1)):
            break
        page += 1

    entries = []
    for a in raw[:limit]:
        url = best_image(a.get("image", []))
        entries.append(Entry(
            artist=a.get("artist", {}).get("name", ""),
            album=a.get("name", ""),
            playcount=int(a.get("playcount", 0) or 0),
            image_url=full_size(url) if url else None,
        ))
    return entries
