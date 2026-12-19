"""Collage layout and rendering.

The canvas is a grid of `cols` x `rows` cells. Each album becomes a square tile
of 1x1 up to `max_size` x `max_size` cells. Albums you play more often are more
likely to get a big tile when weighting is on.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from PIL import Image, ImageEnhance, ImageOps

# Weights for tile sizes 1, 2, 3 when playcount weighting is off.
FLAT_WEIGHTS = (0.1, 0.4, 0.5)


@dataclass(frozen=True)
class Tile:
    x: int  # column of the top-left cell
    y: int  # row of the top-left cell
    size: int  # edge length in cells
    album: int  # index into the album list


def size_weights(q: float) -> tuple[float, float, float]:
    """Weights for tile sizes 1, 2, 3 for an album at relative position q.

    q is 0 for the least played album in the list and 1 for the most played.
    Top albums mostly get 3x3, the middle 2x2, the bottom mostly 1x1.
    """
    q = min(1.0, max(0.0, q))
    return (
        0.05 + 2.0 * (1 - q) ** 2,
        0.5 + 0.5 * (1 - abs(2 * q - 1)),
        0.02 + 3.0 * q ** 3,
    )


def relative_positions(playcounts: Sequence[int]) -> list[float]:
    """Each album's place in the list from 0 (least played) to 1 (most played); ties share a place."""
    n = len(playcounts)
    if n == 1:
        return [1.0]
    order = sorted(range(n), key=lambda i: playcounts[i])
    q = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and playcounts[order[j + 1]] == playcounts[order[i]]:
            j += 1
        for k in range(i, j + 1):
            q[order[k]] = (i + j) / 2 / (n - 1)
        i = j + 1
    return q


def _largest_fit(occupied: list[list[bool]], x: int, y: int, max_size: int) -> int:
    """Largest square that fits with its top-left corner at (x, y)."""
    rows, cols = len(occupied), len(occupied[0])
    best = 0
    for size in range(1, max_size + 1):
        if y + size > rows or x + size > cols:
            break
        # Only the new right column and bottom row need checking.
        edge = [(x + size - 1, yy) for yy in range(y, y + size)]
        edge += [(xx, y + size - 1) for xx in range(x, x + size - 1)]
        if any(occupied[yy][xx] for xx, yy in edge):
            break
        best = size
    return best


def layout(
    cols: int,
    rows: int,
    playcounts: Sequence[int],
    *,
    weighting: bool = True,
    max_size: int = 3,
    rng: random.Random | None = None,
) -> list[Tile]:
    """Fill the whole grid with tiles. Albums repeat only after all were used."""
    if cols < 1 or rows < 1:
        raise ValueError("grid must be at least 1x1")
    if not playcounts:
        raise ValueError("no albums to place")
    rng = rng or random.Random()
    max_size = max(1, min(max_size, 3))
    positions = relative_positions(playcounts)

    occupied = [[False] * cols for _ in range(rows)]
    pool: list[int] = []
    tiles: list[Tile] = []

    for y in range(rows):
        for x in range(cols):
            if occupied[y][x]:
                continue
            if not pool:
                pool = list(range(len(playcounts)))
                rng.shuffle(pool)
            album = pool.pop()

            fits = _largest_fit(occupied, x, y, max_size)
            weights = size_weights(positions[album]) if weighting else FLAT_WEIGHTS
            size = rng.choices(range(1, fits + 1), weights=weights[:fits])[0]

            for yy in range(y, y + size):
                for xx in range(x, x + size):
                    occupied[yy][xx] = True
            tiles.append(Tile(x, y, size, album))
    return tiles


def grid_size(width: int, height: int, tile_px: int) -> tuple[int, int]:
    return max(1, width // tile_px), max(1, height // tile_px)


def render(
    tiles: Sequence[Tile],
    covers: Sequence[Path | str],
    width: int,
    height: int,
    tile_px: int,
    *,
    gap: int = 1,
    brightness: float = 0.6,
    progress: Callable[[float], None] | None = None,
) -> Image.Image:
    """Draw the tiles. The grid is centred when the size is not a multiple of tile_px."""
    cols, rows = grid_size(width, height, tile_px)
    off_x = (width - cols * tile_px) // 2
    off_y = (height - rows * tile_px) // 2
    canvas = Image.new("RGB", (width, height))

    sources: dict[int, Image.Image] = {}
    scaled: dict[tuple[int, int], Image.Image] = {}
    for n, t in enumerate(tiles):
        edge = max(1, t.size * tile_px - 2 * gap)
        key = (t.album, edge)
        if key not in scaled:
            if t.album not in sources:
                try:
                    with Image.open(covers[t.album]) as im:
                        side = min(im.size)  # crop non-square covers to the centre
                        sources[t.album] = ImageOps.fit(im.convert("RGB"), (side, side), Image.LANCZOS)
                except (OSError, ValueError):  # unreadable image: a dark tile instead
                    sources[t.album] = Image.new("RGB", (8, 8), (40, 40, 40))
            scaled[key] = sources[t.album].resize((edge, edge), Image.LANCZOS)
        canvas.paste(scaled[key], (off_x + t.x * tile_px + gap, off_y + t.y * tile_px + gap))
        if progress and n % 50 == 0:
            progress(n / len(tiles))

    if brightness != 1.0:
        canvas = ImageEnhance.Brightness(canvas).enhance(brightness)
    return canvas
