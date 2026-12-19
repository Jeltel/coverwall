"""Local folders with cover images, e.g. an old cover cache.

Each subfolder of the local directory is one collection. There are no play
counts, so tile sizes are random.
"""
from __future__ import annotations

import random
from pathlib import Path

from .base import SourceError

NAME = "Local folder"
EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def images(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS)


def collections(root: Path) -> list[dict]:
    """Subfolders that hold at least one image, with their image count."""
    if not root.is_dir():
        return []
    out = []
    for d in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        n = len(images(d))
        if n:
            out.append({"name": d.name, "count": n})
    return out


def folder(root: Path, name: str) -> Path:
    """The collection folder, refusing anything outside the local directory."""
    name = name.strip()
    path = (root / name).resolve()
    if not name or path.parent != root.resolve() or not path.is_dir():
        raise SourceError(f"no folder called {name!r} in the local covers folder")
    return path


def split_name(path: Path) -> tuple[str, str]:
    """'Artist - Album.jpg' -> ('Artist', 'Album')."""
    artist, sep, album = path.stem.partition(" - ")
    return (artist, album) if sep else ("", path.stem)


def pick(root: Path, name: str, limit: int, rng: random.Random | None = None) -> list[Path]:
    files = images(folder(root, name))
    if not files:
        raise SourceError(f"the folder {name!r} has no images")
    if len(files) > limit:
        files = (rng or random.Random()).sample(files, limit)
    return files
