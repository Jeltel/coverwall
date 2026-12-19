import random

import pytest
from PIL import Image

from app import collage


def coverage(tiles, cols, rows):
    grid = [[0] * cols for _ in range(rows)]
    for t in tiles:
        assert t.x >= 0 and t.y >= 0
        assert t.x + t.size <= cols and t.y + t.size <= rows, t
        for y in range(t.y, t.y + t.size):
            for x in range(t.x, t.x + t.size):
                grid[y][x] += 1
    return grid


@pytest.mark.parametrize("cols,rows", [(1, 1), (2, 7), (32, 18), (43, 18), (96, 54)])
@pytest.mark.parametrize("weighting", [True, False])
def test_every_cell_covered_once_and_no_album_twice(cols, rows, weighting):
    plays = [random.randint(1, 500) for _ in range(cols * rows // 2 + 1)]
    tiles = collage.layout(cols, rows, plays, weighting=weighting, rng=random.Random(1))
    assert all(c == 1 for row in coverage(tiles, cols, rows) for c in row)
    albums = [t.album for t in tiles]
    assert len(albums) == len(set(albums))


def test_large_canvas_needs_no_recursion():
    # 3840x2160 with 40px tiles = 96 x 54 = 5184 cells
    cols, rows = collage.grid_size(3840, 2160, 40)
    tiles = collage.layout(cols, rows, [1] * 3000, rng=random.Random(0))
    assert sum(t.size ** 2 for t in tiles) == cols * rows


def test_same_seed_same_layout():
    plays = list(range(1, 501))
    a = collage.layout(40, 20, plays, rng=random.Random(42))
    b = collage.layout(40, 20, plays, rng=random.Random(42))
    c = collage.layout(40, 20, plays, rng=random.Random(43))
    assert a == b
    assert a != c


def test_too_few_albums_is_refused():
    # 32 x 18 = 576 cells; even 3x3 tiles everywhere need 64 albums
    with pytest.raises(collage.NotEnoughAlbums) as err:
        collage.layout(32, 18, [1] * 60, rng=random.Random(1))
    assert err.value.albums == 60 and err.value.cells == 576
    with pytest.raises(collage.NotEnoughAlbums):
        collage.layout(10, 10, [1] * 99, max_size=1)


def test_few_albums_fill_the_grid_with_bigger_tiles():
    # 75 albums for 576 cells: only possible with mostly 3x3 tiles, found by the retries
    tiles = collage.layout(32, 18, [1] * 75, rng=random.Random(3))
    assert sum(t.size ** 2 for t in tiles) == 576
    assert len({t.album for t in tiles}) == len(tiles)
    assert sum(1 for t in tiles if t.size == 3) > 40


def test_max_size_respected():
    tiles = collage.layout(20, 20, [10_000] * 200, max_size=2, rng=random.Random(5))
    assert max(t.size for t in tiles) == 2


def test_weighting_favours_heavy_albums():
    plays = [1] * 4000 + [2000] * 4000
    tiles = collage.layout(150, 150, plays, rng=random.Random(9))
    light = [t.size for t in tiles if plays[t.album] == 1]
    heavy = [t.size for t in tiles if plays[t.album] == 2000]
    assert sum(heavy) / len(heavy) > sum(light) / len(light) + 0.5


def test_suggest_tile():
    # 50 albums on 2560x1440: at 80px that is 576 cells, more than 50 x 4
    t = collage.suggest_tile(2560, 1440, 50, 80)
    cols, rows = collage.grid_size(2560, 1440, t)
    assert t % 5 == 0 and cols * rows <= 200
    assert collage.suggest_tile(2560, 1440, 1000, 80) == 80


def test_size_weights_follow_position():
    low, mid, high = collage.size_weights(0), collage.size_weights(0.5), collage.size_weights(1)
    assert high[2] > mid[2] > low[2] and high[0] < mid[0] < low[0]
    assert max(mid) == mid[1]  # the middle mostly gets 2x2


def test_relative_positions():
    assert collage.relative_positions([5]) == [1.0]
    assert collage.relative_positions([10, 30, 20]) == [0.0, 1.0, 0.5]
    assert collage.relative_positions([7, 7, 9]) == [0.25, 0.25, 1.0]


def test_heavy_listener_still_gets_a_mix():
    # absolute play counts used to give everyone with many plays nothing but 3x3
    plays = list(range(1000, 7000, 10))
    tiles = collage.layout(32, 18, plays, rng=random.Random(4))
    sizes = [t.size for t in tiles]
    assert {1, 2, 3} <= set(sizes)
    assert sizes.count(1) >= 10


def test_empty_input_rejected():
    with pytest.raises(ValueError):
        collage.layout(10, 10, [])


def test_render(tmp_path):
    covers = []
    for i, colour in enumerate(["red", "green", "blue"]):
        p = tmp_path / f"{i}.jpg"
        Image.new("RGB", (300, 200 if i == 0 else 300), colour).save(p)  # first one not square
        covers.append(p)
    cols, rows = collage.grid_size(330, 200, 50)  # 6 x 4, 30px horizontal slack
    tiles = [collage.Tile(x, y, 1, (x + y) % 3) for y in range(rows) for x in range(cols)]
    img = collage.render(tiles, covers, 330, 200, 50, gap=1, brightness=1.0)
    assert img.size == (330, 200)
    assert img.getpixel((5, 100)) == (0, 0, 0)  # left slack stays black
    assert img.getpixel((15, 0)) == (0, 0, 0)  # gap line
    assert img.getpixel((15 + 25, 25)) != (0, 0, 0)  # inside the first tile

    dim = collage.render(tiles, covers, 330, 200, 50, gap=1, brightness=0.5)
    assert sum(dim.getpixel((40, 25))) < sum(img.getpixel((40, 25)))
