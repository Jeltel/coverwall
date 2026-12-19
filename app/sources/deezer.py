"""Deezer: a profile's top albums, plus cover search for the other sources.

Deezer no longer gives out API keys, but these public calls need none. The
chart has no periods and no playcounts: the position in the list stands in for
the playcount.
"""
from __future__ import annotations

import re

import requests

from .base import Entry, RateLimiter, SourceError, get_json

NAME = "Deezer"
CHART_URL = "https://api.deezer.com/user/{user_id}/charts/albums"
SEARCH_URL = "https://api.deezer.com/search/album"
PAGE_SIZE = 100
# Deezer allows 50 calls per 5 seconds; stay well below.
limiter = RateLimiter(per_second=6)


def user_id(value: str) -> str:
    """Accept a numeric id or a profile URL like https://www.deezer.com/en/profile/12345."""
    value = value.strip()
    m = re.search(r"profile/(\d+)", value) or re.fullmatch(r"(\d+)", value)
    if not m:
        raise SourceError("Deezer needs the number from your profile link, "
                          "like deezer.com/profile/12345678")
    return m.group(1)


def _get(session: requests.Session, url: str, params: dict) -> dict:
    limiter.wait()
    status, data = get_json(session, url, service=NAME, params=params)
    err = data.get("error")
    if err:
        if err.get("code") == 800:
            raise SourceError("Deezer: no albums found. Check the profile number "
                              "and that your listening data is public")
        raise SourceError(f"Deezer: {err.get('message', 'unknown error')}")
    if status >= 400:
        raise SourceError(f"Deezer answered with HTTP {status}")
    return data


def fetch(session: requests.Session, user: str, period: str, limit: int, **_) -> list[Entry]:
    url = CHART_URL.format(user_id=user_id(user))
    items: list[dict] = []
    while len(items) < limit:
        data = _get(session, url, {"limit": PAGE_SIZE, "index": len(items)})
        batch = data.get("data", [])
        items += batch
        if not batch or "next" not in data:
            break
    items = items[:limit]
    n = len(items)
    return [
        Entry(
            artist=i.get("artist", {}).get("name", ""),
            album=i.get("title", ""),
            playcount=n - rank,  # top of the chart counts most
            image_url=i.get("cover_xl") or i.get("cover_big"),
        )
        for rank, i in enumerate(items)
    ]


def find_cover(session: requests.Session, artist: str, album: str) -> str | None:
    """Best guess at a cover for an album some other source has no artwork for."""
    if not artist or not album:
        return None
    query = f'artist:"{artist}" album:"{album}"'
    try:
        data = _get(session, SEARCH_URL, {"q": query, "limit": 1})
    except SourceError:
        return None
    hits = data.get("data", [])
    return (hits[0].get("cover_xl") or hits[0].get("cover_big")) if hits else None


TRACK_SEARCH_URL = "https://api.deezer.com/search/track"


def find_track_album(session: requests.Session, artist: str, track: str) -> list | None:
    """[album artist, album title, cover url] for a track, or None when Deezer does not know it."""
    if not artist or not track:
        return None
    try:
        data = _get(session, TRACK_SEARCH_URL, {"q": f'artist:"{artist}" track:"{track}"', "limit": 1})
    except SourceError:
        return None
    hits = data.get("data", [])
    if not hits:
        return None
    album = hits[0].get("album") or {}
    if not album.get("title"):
        return None
    return [(hits[0].get("artist") or {}).get("name") or artist, album["title"],
            album.get("cover_xl") or album.get("cover_big")]
