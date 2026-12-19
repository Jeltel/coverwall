"""Where the albums come from, and the shared cover cache."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

import requests

from . import deezer, lastfm, listenbrainz, local
from .base import PERIODS, USER_AGENT, TIMEOUT, Entry, SourceError

__all__ = ["SOURCES", "PERIODS", "Album", "CoverCache", "SourceError"]


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    module: object
    has_periods: bool
    needs_key: bool
    user_label: str
    user_hint: str
    has_playcounts: bool = True  # False: tile sizes are random


SOURCES = {
    s.key: s
    for s in (
        Source("listenbrainz", "ListenBrainz", listenbrainz, True, False, "ListenBrainz user",
               "Free. Turn on ListenBrainz in Pano Scrobbler (or another scrobbler) to fill it."),
        Source("lastfm", "Last.fm", lastfm, True, True, "Last.fm user",
               "Needs an API key from an account with Last.fm Pro (since December 2026)."),
        Source("deezer", "Deezer", deezer, False, False, "Deezer profile",
               "Profile number or link, e.g. deezer.com/profile/12345678. No periods: "
               "Deezer gives one overall top list."),
        Source("local", "Folder", local, False, False, "Folder",
               "Cover images in a subfolder of data/local/ (e.g. an old cover cache). "
               "Tile sizes are random.", has_playcounts=False),
    )
}


@dataclass
class Album:
    artist: str
    album: str
    playcount: int
    image_url: str
    file: str  # file name in the covers folder, or an absolute path for local folders


def cover_filename(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:20] + ".jpg"


class CoverCache:
    """Album lists in data/cache/*.json, cover images in data/covers/ (shared by all sources)."""

    def __init__(self, data_dir: Path, api_keys: dict[str, str] | None = None, max_age: float = 6 * 3600,
                 local_dir: Path | None = None):
        self.api_keys = api_keys or {}
        self.local = local_dir or data_dir / "local"
        self.max_age = max_age
        self.lists = data_dir / "cache"
        self.covers = data_dir / "covers"
        self.lists.mkdir(parents=True, exist_ok=True)
        self.covers.mkdir(parents=True, exist_ok=True)

    def _list_path(self, source: str, user: str, period: str, limit: int) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", user.lower())[:80]
        return self.lists / f"{source}_{safe}_{period}_{limit}.json"

    def albums(
        self,
        source: str,
        user: str,
        period: str,
        limit: int,
        *,
        refresh: bool = False,
        progress: Callable[[str, float], None] | None = None,
    ) -> list[Album]:
        """Albums with a cover on disk, asking the source again when the list is stale."""
        if source not in SOURCES:
            raise SourceError(f"unknown source {source!r}")
        src = SOURCES[source]
        user = user.strip()
        if not user:
            raise SourceError(f"enter a {src.user_label}")
        if source == "local":
            files = local.pick(self.local, user, limit)
            return [Album(*local.split_name(f), 0, "", str(f)) for f in files]
        if not src.has_periods:
            period = "overall"
        report = progress or (lambda *_: None)
        path = self._list_path(source, user, period, limit)

        fresh = path.exists() and time.time() - path.stat().st_mtime < self.max_age
        if fresh and not refresh:
            albums = [Album(**a) for a in json.loads(path.read_text("utf-8"))]
            if albums and all((self.covers / a.file).exists() for a in albums):
                return albums

        report(f"Asking {src.name} for your top albums", 0.0)
        with requests.Session() as s:
            s.headers["User-Agent"] = USER_AGENT
            entries: list[Entry] = src.module.fetch(s, user, period, limit, api_key=self.api_keys.get(source, ""))
            if not entries:
                raise SourceError(f"{src.name} has no albums for {user} in this period")

            # Covers the source has no artwork for: try Deezer search.
            missing_art = [e for e in entries if not e.image_url]
            if missing_art:
                report(f"Looking up {len(missing_art)} missing covers", 0.05)
                with ThreadPoolExecutor(max_workers=4) as pool:
                    found = pool.map(lambda e: deezer.find_cover(s, e.artist, e.album), missing_art)
                    for e, url in zip(missing_art, found):
                        e.image_url = url

            albums = [Album(e.artist, e.album, e.playcount, e.image_url, cover_filename(e.image_url))
                      for e in entries if e.image_url]
            seen: set[str] = set()  # one tile per cover, keeping the highest ranked
            albums = [a for a in albums if not (a.file in seen or seen.add(a.file))]
            self._download(s, albums, report)

        albums = [a for a in albums if (self.covers / a.file).exists()]
        if not albums:
            raise SourceError("could not download any covers")
        path.write_text(json.dumps([asdict(a) for a in albums], ensure_ascii=False, indent=1), "utf-8")
        return albums

    def _download(self, session: requests.Session, albums: list[Album], report) -> None:
        missing = [a for a in albums if not (self.covers / a.file).exists()]
        if not missing:
            return
        done = 0
        lock = threading.Lock()

        def fetch(a: Album) -> None:
            nonlocal done
            try:
                r = session.get(a.image_url, timeout=TIMEOUT)
                r.raise_for_status()
                if not r.headers.get("Content-Type", "image/").startswith("image/"):
                    return
                tmp = self.covers / (a.file + ".part")
                tmp.write_bytes(r.content)
                tmp.replace(self.covers / a.file)
            except (requests.RequestException, OSError):
                pass  # an album without a cover is simply left out
            finally:
                with lock:
                    done += 1
                    report(f"Downloading covers ({done}/{len(missing)})", 0.1 + 0.4 * done / len(missing))

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(fetch, missing))
