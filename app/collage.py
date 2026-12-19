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


class NotEnoughAlbums(ValueError):
    """The grid cannot be filled without using an album twice."""

    def __init__(self, albums: int, cells: int):
        super().__init__(f"{albums} albums cannot fill {cells} cells without repeating one")
        self.albums = albums
        self.cells = cells


# Each retry leans harder towards big tiles, so fewer albums fill the grid.
SIZE_BIAS = (0, 0.5, 1, 2, 4, 8, 16)


def layout(
    cols: int,
    rows: int,
    playcounts: Sequence[int],
    *,
    weighting: bool = True,
    max_size: int = 3,
    rng: random.Random | None = None,
) -> list[Tile]:
    """Fill the whole grid with tiles, using every album at most once.

    Raises NotEnoughAlbums when there are too few albums for the grid.
    """
    if cols < 1 or rows < 1:
        raise ValueError("grid must be at least 1x1")
    if not playcounts:
        raise ValueError("no albums to place")
    rng = rng or random.Random()
    max_size = max(1, min(max_size, 3))
    cells = cols * rows
    if len(playcounts) * max_size ** 2 < cells:
        raise NotEnoughAlbums(len(playcounts), cells)

    seed = rng.random()
    positions = relative_positions(playcounts)
    for bias in SIZE_BIAS:
        tiles = _fill(cols, rows, playcounts, positions, weighting, max_size, bias,
                      random.Random(f"{seed}/{bias}"))
        if tiles is not None:
            return tiles
    raise NotEnoughAlbums(len(playcounts), cells)


def _fill(cols, rows, playcounts, positions, weighting, max_size, bias, rng) -> list[Tile] | None:
    """One attempt; None when the albums run out before the grid is full."""
    occupied = [[False] * cols for _ in range(rows)]
    pool = list(range(len(playcounts)))
    rng.shuffle(pool)
    tiles: list[Tile] = []

    for y in range(rows):
        for x in range(cols):
            if occupied[y][x]:
                continue
            if not pool:
                return None
            album = pool.pop()

            fits = _largest_fit(occupied, x, y, max_size)
            weights = size_weights(positions[album]) if weighting else FLAT_WEIGHTS
            weights = [w * (s * s) ** bias for s, w in enumerate(weights[:fits], 1)]
            size = rng.choices(range(1, fits + 1), weights=weights)[0]

            for yy in range(y, y + size):
                for xx in range(x, x + size):
                    occupied[yy][xx] = True
            tiles.append(Tile(x, y, size, album))
    return tiles


def suggest_tile(width: int, height: int, albums: int, tile_px: int) -> int:
    """A tile size (multiple of 5) at which these albums comfortably fill the screen."""
    t = max(tile_px, 20)
    while t < 1000:
        cols, rows = grid_size(width, height, t)
        if cols * rows <= albums * 4:  # on average a 2x2 tile per album
            return t
        t += 5
    return 1000


def grid_size(width: int, height: int, tile_px: int) -> tuple[int, int]:
    """Columns and rows that fill width x height exactly with cells close to tile_px and square.

    The cells are width/cols by height/rows pixels, so they need not be whole or perfectly
    square; the choice keeps them within a few percent of square.
    """
    base = max(1, round(width / max(1, tile_px)))
    best = None
    for cols in range(max(1, base - 1), base + 2):
        cw = width / cols
        rows = max(1, round(height / cw))
        ch = height / rows
        score = (abs(cw - ch) / cw, abs(cw - tile_px))
        if best is None or score < best[0]:
            best = (score, cols, rows)
    return best[1], best[2]


def cell_edges(width: int, height: int, cols: int, rows: int) -> tuple[list[int], list[int]]:
    """Pixel positions of the grid lines; cells differ by at most 1 px and fill the image."""
    return ([round(i * width / cols) for i in range(cols + 1)],
            [round(j * height / rows) for j in range(rows + 1)])


# Up to this many pixels of a non-square cell go into the black gap; the rest is cropped.
MAX_SMUGGLE = 2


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
    """Draw the tiles edge to edge over the whole image."""
    cols, rows = grid_size(width, height, tile_px)
    xs, ys = cell_edges(width, height, cols, rows)
    canvas = Image.new("RGB", (width, height))

    sources: dict[int, Image.Image] = {}
    scaled: dict[tuple[int, int, int], Image.Image] = {}
    for n, t in enumerate(tiles):
        left, right = xs[t.x], xs[t.x + t.size]
        top, bottom = ys[t.y], ys[t.y + t.size]
        w = max(1, right - left - 2 * gap)
        h = max(1, bottom - top - 2 * gap)
        # A cell a little off square: hide up to MAX_SMUGGLE px in the black gap, crop the rest.
        # Without a gap there is no black line to hide them in, so everything is cropped.
        smuggle = MAX_SMUGGLE if gap > 0 else 0
        if w > h:
            w -= min(w - h, smuggle)
        elif h > w:
            h -= min(h - w, smuggle)
        key = (t.album, w, h)
        if key not in scaled:
            if t.album not in sources:
                try:
                    with Image.open(covers[t.album]) as im:
                        side = min(im.size)  # crop non-square covers to the centre
                        sources[t.album] = ImageOps.fit(im.convert("RGB"), (side, side), Image.LANCZOS)
                except (OSError, ValueError):  # unreadable image: a dark tile instead
                    sources[t.album] = Image.new("RGB", (8, 8), (40, 40, 40))
            scaled[key] = ImageOps.fit(sources[t.album], (w, h), Image.LANCZOS)
        # centre the cover in its cell, so the smuggled pixels split over both sides
        canvas.paste(scaled[key], (left + (right - left - w) // 2, top + (bottom - top - h) // 2))
        if progress and n % 50 == 0:
            progress(n / len(tiles))

    if brightness != 1.0:
        canvas = ImageEnhance.Brightness(canvas).enhance(brightness)
    return canvas
