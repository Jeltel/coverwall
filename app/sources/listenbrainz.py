"""ListenBrainz: top release groups (albums) per period, covers from the Cover Art Archive.

Free and without an API key. Scrobblers like Pano Scrobbler can send your plays
to ListenBrainz next to Last.fm. Statistics are recalculated about once a day.
"""
from __future__ import annotations

from urllib.parse import quote

import requests

from .base import PERIODS, Entry, SourceError, get_json

NAME = "ListenBrainz"
API_URL = "https://api.listenbrainz.org/1/stats/user/{user}/release-groups"
CAA_URL = "https://coverartarchive.org/release/{mbid}/{caa_id}-1200.jpg"
PAGE_SIZE = 1000
RANGES = {
    "7day": "week",
    "1month": "month",
    "3month": "quarter",
    "6month": "half_yearly",
    "12month": "year",
    "overall": "all_time",
}
assert set(RANGES) == set(PERIODS)


def cover_url(item: dict) -> str | None:
    mbid, caa_id = item.get("caa_release_mbid"), item.get("caa_id")
    if mbid and caa_id:
        return CAA_URL.format(mbid=mbid, caa_id=caa_id)
    return None


def fetch(session: requests.Session, user: str, period: str, limit: int, *, api_key: str = "", **_) -> list[Entry]:
    if period not in RANGES:
        raise SourceError(f"unknown period {period!r}")
    if api_key:  # optional user token from listenbrainz.org/settings
        session.headers["Authorization"] = f"Token {api_key}"
    url = API_URL.format(user=quote(user, safe=""))
    items: list[dict] = []
    while len(items) < limit:
        params = {"range": RANGES[period], "count": min(PAGE_SIZE, limit - len(items)), "offset": len(items)}
        status, data = get_json(session, url, service=NAME, params=params)
        if status == 404:
            raise SourceError(f"ListenBrainz: no user called {user!r}")
        if status == 204 and not items:
            raise SourceError("ListenBrainz has no statistics for this period yet "
                              "(they are calculated about once a day)")
        if status >= 400:
            raise SourceError(f"ListenBrainz: {data.get('error') or f'HTTP {status}'}")
        batch = data.get("payload", {}).get("release_groups", [])
        items += batch
        if len(batch) < params["count"]:
            break

    return [
        Entry(
            artist=i.get("artist_name", ""),
            album=i.get("release_group_name", ""),
            playcount=int(i.get("listen_count", 0) or 0),
            image_url=cover_url(i),
        )
        for i in items[:limit]
    ]
