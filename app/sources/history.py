"""Exported listening history: real play counts over any period, without an API.

Each subfolder of the history directory is one collection; it may hold several
export files (for example a full export plus later ones). Plays that appear in
more than one file are counted once.

Supported files:
- Last.fm scrobbles from lastfm.ghan.nl / mainstream.ghan.nl, as JSON or CSV
- Spotify "Extended streaming history" (Streaming_History_Audio_*.json)
- Spotify "Account data" streaming history (StreamingHistory*.json, no albums)
- Google Takeout YouTube history (watch-history.json), YouTube Music entries only

Files without album names (Spotify account data, Takeout) are matched to an
album through Deezer search; the answers are kept in a lookup file.
"""
from __future__ import annotations

import csv
import io
import json
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator

import requests

from . import deezer
from .base import PERIODS, Entry, SourceError
from .lastfm import best_image, full_size

NAME = "History file"
EXTENSIONS = {".json", ".csv"}
INDEX_FILE = ".index.json"
INDEX_VERSION = 2  # 2: cover links at 770 px
LOOKUP_FILE = "lookups.json"
PERIOD_SECONDS = {
    "7day": 7 * 86400,
    "1month": 30 * 86400,
    "3month": 91 * 86400,
    "6month": 182 * 86400,
    "12month": 365 * 86400,
    "overall": None,
}
assert set(PERIOD_SECONDS) == set(PERIODS)
MIN_SPOTIFY_MS = 30_000  # Spotify counts a stream from 30 seconds
MAX_LOOKUPS = 400  # Deezer searches per wallpaper for plays without an album


@dataclass
class Play:
    uts: int
    artist: str
    album: str  # "" when the file does not say
    track: str
    image: str | None = None


# ---- reading files ---------------------------------------------------------

def iter_json_array(text: str) -> Iterator[object]:
    """Yield the elements of a top-level JSON array one at a time, to keep memory low."""
    decoder = json.JSONDecoder()
    i = text.index("[") + 1
    n = len(text)
    while True:
        while i < n and text[i] in " \t\r\n,":
            i += 1
        if i >= n or text[i] == "]":
            return
        item, i = decoder.raw_decode(text, i)
        yield item


def _lastfm_track(t: dict) -> Play | None:
    if not isinstance(t, dict) or not t.get("date"):
        return None  # "now playing" has no date
    image = best_image(t.get("image", []))
    return Play(
        uts=int(t["date"]["uts"]),
        artist=(t.get("artist") or {}).get("#text") or (t.get("artist") or {}).get("name", ""),
        album=(t.get("album") or {}).get("#text", ""),
        track=t.get("name", ""),
        image=full_size(image) if image else None,
    )


def _iso_to_uts(value: str) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def parse_json(text: str) -> Iterator[Play]:
    items = iter_json_array(text)
    first = next(items, None)
    if first is None:
        return
    rest = items

    def all_items():
        yield first
        yield from rest

    # Last.fm via ghan.nl: a list of pages ({"track": [...]}) or of track lists
    if isinstance(first, list) or (isinstance(first, dict) and "track" in first and "@attr" in first):
        for page in all_items():
            tracks = page.get("track", []) if isinstance(page, dict) else page
            for t in tracks if isinstance(tracks, list) else [tracks]:
                p = _lastfm_track(t)
                if p:
                    yield p
        return

    if not isinstance(first, dict):
        raise SourceError("unknown JSON file: expected a list of plays")

    # Spotify extended streaming history
    if "ts" in first and "ms_played" in first:
        for s in all_items():
            if not s.get("master_metadata_track_name") or (s.get("ms_played") or 0) < MIN_SPOTIFY_MS:
                continue  # podcasts, skips
            yield Play(_iso_to_uts(s["ts"]), s.get("master_metadata_album_artist_name") or "",
                       s.get("master_metadata_album_album_name") or "", s["master_metadata_track_name"])
        return

    # Spotify account data
    if "endTime" in first and "trackName" in first:
        for s in all_items():
            if (s.get("msPlayed") or 0) < MIN_SPOTIFY_MS:
                continue
            uts = int(datetime.strptime(s["endTime"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp())
            yield Play(uts, s.get("artistName", ""), "", s.get("trackName", ""))
        return

    # Google Takeout watch history
    if "header" in first and "time" in first:
        for s in all_items():
            if s.get("header") != "YouTube Music":
                continue
            title = re.sub(r"^Watched ", "", s.get("title", ""))
            subtitles = s.get("subtitles") or []
            artist = re.sub(r" - Topic$", "", subtitles[0].get("name", "")) if subtitles else ""
            if title and artist:
                yield Play(_iso_to_uts(s["time"]), artist, "", title)
        return

    raise SourceError("unknown JSON file: not a Last.fm, Spotify or Google Takeout export")


def parse_csv(text: str) -> Iterator[Play]:
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or not {"uts", "artist", "album", "track"} <= set(reader.fieldnames):
        raise SourceError("unknown CSV file: expected the lastfm.ghan.nl columns (uts, artist, album, track)")
    for row in reader:
        if row["uts"]:
            yield Play(int(row["uts"]), row["artist"], row["album"], row["track"])


def parse_file(path: Path) -> Iterator[Play]:
    text = path.read_text("utf-8-sig")
    if path.suffix.lower() == ".csv":
        return parse_csv(text)
    return parse_json(text)


# ---- index -----------------------------------------------------------------

def key(*parts: str) -> str:
    return "\t".join(p.strip().casefold() for p in parts)


@dataclass
class Index:
    """Compact form of a collection: albums, tracks without album, and when each was played."""
    albums: list[list] = field(default_factory=list)  # [artist, album, image or None]
    plays: list[list[int]] = field(default_factory=list)  # [uts, album index]
    tracks: list[list[str]] = field(default_factory=list)  # [artist, track]
    track_plays: list[list[int]] = field(default_factory=list)  # [uts, track index]

    @property
    def count(self) -> int:
        return len(self.plays) + len(self.track_plays)

    def span(self) -> tuple[int, int] | None:
        times = [p[0] for p in self.plays] + [p[0] for p in self.track_plays]
        return (min(times), max(times)) if times else None


def files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir()
                  if p.is_file() and p.suffix.lower() in EXTENSIONS and not p.name.startswith("."))


def _signature(paths: list[Path]) -> list:
    return [[p.name, p.stat().st_size, int(p.stat().st_mtime)] for p in paths]


def build_index(paths: Iterable[Path]) -> Index:
    idx = Index()
    album_ids: dict[str, int] = {}
    track_ids: dict[str, int] = {}
    seen: set[tuple[int, str]] = set()
    for path in paths:
        for p in parse_file(path):
            dedupe = (p.uts, key(p.artist, p.track))
            if dedupe in seen:
                continue
            seen.add(dedupe)
            if p.album:
                k = key(p.artist, p.album)
                i = album_ids.get(k)
                if i is None:
                    i = album_ids[k] = len(idx.albums)
                    idx.albums.append([p.artist, p.album, p.image])
                elif p.image and not idx.albums[i][2]:
                    idx.albums[i][2] = p.image
                idx.plays.append([p.uts, i])
            elif p.artist and p.track:
                k = key(p.artist, p.track)
                i = track_ids.get(k)
                if i is None:
                    i = track_ids[k] = len(idx.tracks)
                    idx.tracks.append([p.artist, p.track])
                idx.track_plays.append([p.uts, i])
    return idx


def load_index(folder: Path) -> Index:
    """The collection's index, rebuilt when its files changed."""
    paths = files(folder)
    if not paths:
        raise SourceError(f"the folder {folder.name!r} has no export files (.json or .csv)")
    cache = folder / INDEX_FILE
    sig = _signature(paths)
    if cache.exists():
        try:
            data = json.loads(cache.read_text("utf-8"))
            if data.get("version") == INDEX_VERSION and data.get("files") == sig:
                return Index(**data["index"])
        except (ValueError, TypeError, KeyError):
            pass
    idx = build_index(paths)
    tmp = cache.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": INDEX_VERSION, "files": sig, "index": idx.__dict__},
                              ensure_ascii=False, separators=(",", ":")), "utf-8")
    tmp.replace(cache)
    return idx


def collections(root: Path) -> list[dict]:
    """Subfolders with export files, with their play count and date range when indexed."""
    if not root.is_dir():
        return []
    out = []
    for d in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        paths = files(d)
        if not paths:
            continue
        info: dict = {"name": d.name, "files": [p.name for p in paths]}
        cache = d / INDEX_FILE
        try:
            data = json.loads(cache.read_text("utf-8")) if cache.exists() else {}
            if data.get("files") == _signature(paths):
                idx = Index(**data["index"])
                span = idx.span()
                info |= {"plays": idx.count, "first": span[0] if span else None, "last": span[1] if span else None}
        except (ValueError, TypeError, KeyError):
            pass
        out.append(info)
    return out


def folder(root: Path, name: str) -> Path:
    name = name.strip()
    path = (root / name).resolve()
    if not name or path.parent != root.resolve() or not path.is_dir():
        raise SourceError(f"no history folder called {name!r}")
    return path


# ---- counting --------------------------------------------------------------

def time_range(period: str, date_from: date | None, date_to: date | None, now: float | None = None) -> tuple[int, int]:
    """Start and end (unix time) to count plays in. A date range wins over the period."""
    end = 2**62
    if date_from or date_to:
        start = int(datetime.combine(date_from, datetime.min.time(), timezone.utc).timestamp()) if date_from else 0
        if date_to:
            end = int(datetime.combine(date_to, datetime.max.time(), timezone.utc).timestamp())
        return start, end
    seconds = PERIOD_SECONDS.get(period)
    if period not in PERIOD_SECONDS:
        raise SourceError(f"unknown period {period!r}")
    return (int((now or time.time()) - seconds) if seconds else 0), end


class Lookups:
    """Deezer answers for 'which album is this track on', kept between runs."""

    def __init__(self, path: Path):
        self.path = path
        try:
            self.data: dict = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.changed = False

    def get(self, session: requests.Session, artist: str, track: str) -> list | None:
        k = key(artist, track)
        if k not in self.data:
            self.data[k] = deezer.find_track_album(session, artist, track)
            self.changed = True
        return self.data[k]

    def save(self) -> None:
        if self.changed:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False), "utf-8")
            tmp.replace(self.path)


def top_albums(
    idx: Index,
    start: int,
    end: int,
    limit: int,
    *,
    session: requests.Session | None = None,
    lookups: Lookups | None = None,
    progress: Callable[[str, float], None] | None = None,
) -> list[Entry]:
    counts = Counter(i for uts, i in idx.plays if start <= uts <= end)
    albums: dict[str, list] = {}  # key -> [artist, album, image, plays]
    for i, n in counts.items():
        artist, album, image = idx.albums[i]
        albums[key(artist, album)] = [artist, album, image, n]

    track_counts = Counter(i for uts, i in idx.track_plays if start <= uts <= end)
    if track_counts and session is not None and lookups is not None:
        # Only tracks played often enough to matter next to the albums already in the top list.
        album_counts = sorted((a[3] for a in albums.values()), reverse=True)
        threshold = album_counts[limit - 1] if len(album_counts) >= limit else 0
        minimum = max(2, threshold // 4)
        todo = [i for i, n in track_counts.most_common(MAX_LOOKUPS) if n >= minimum]
        for done, i in enumerate(todo, 1):
            artist, track = idx.tracks[i]
            found = lookups.get(session, artist, track)
            if progress and done % 10 == 0:
                progress(f"Matching tracks to albums ({done}/{len(todo)})", 0.05 * done / len(todo))
            if not found:
                continue
            a_artist, a_title, cover = found
            k = key(a_artist, a_title)
            if k in albums:
                albums[k][3] += track_counts[i]
                albums[k][2] = albums[k][2] or cover
            else:
                albums[k] = [a_artist, a_title, cover, track_counts[i]]
        lookups.save()

    ranked = sorted(albums.values(), key=lambda a: a[3], reverse=True)[:limit]
    return [Entry(artist, album, plays, image) for artist, album, image, plays in ranked]


def fetch(session: requests.Session, root: Path, name: str, period: str, limit: int, *,
          date_from: date | None = None, date_to: date | None = None,
          lookups_path: Path | None = None, progress=None) -> list[Entry]:
    report = progress or (lambda *_: None)
    report("Reading your listening history", 0.0)
    idx = load_index(folder(root, name))
    start, end = time_range(period, date_from, date_to)
    lookups = Lookups(lookups_path or root / LOOKUP_FILE)
    entries = top_albums(idx, start, end, limit, session=session, lookups=lookups, progress=report)
    if not entries:
        raise SourceError("no plays with an album in this period")
    return entries
