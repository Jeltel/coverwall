import json

import pytest
import requests

from app import sources
from app.sources import deezer, lastfm, listenbrainz
from app.sources.base import SourceError


class FakeResponse:
    def __init__(self, status=200, payload=None, content=b"img", content_type="image/jpeg"):
        self.status_code = status
        self._payload = payload
        if payload is not None:
            content, content_type = json.dumps(payload).encode(), "application/json"
        self.content = content
        self.headers = {"Content-Type": content_type}

    def json(self):
        return json.loads(self.content)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


@pytest.fixture
def net(monkeypatch):
    """Route Session.get to a handler per host; count calls."""
    routes, calls = {}, []

    def fake_get(self, url, params=None, timeout=None, **_):
        calls.append(url)
        for prefix, handler in routes.items():
            if url.startswith(prefix):
                return handler(url, params or {})
        return FakeResponse(200)  # any image download

    monkeypatch.setattr(requests.Session, "get", fake_get)
    monkeypatch.setattr(deezer.limiter, "wait", lambda: None)
    return routes, calls


# ---- Last.fm ---------------------------------------------------------------

def lfm_album(i, plays, img="https://lastfm.freetls.fastly.net/i/u/300x300/abc{}.jpg"):
    return {"name": f"Album {i}", "playcount": str(plays), "artist": {"name": f"Artist {i}"},
            "image": [{"size": "small", "#text": "x"}, {"size": "extralarge", "#text": img.format(i)}]}


def test_lastfm_helpers():
    assert lastfm.best_image([{"size": "mega", "#text": f"https://a/{lastfm.PLACEHOLDER}.png"}]) is None
    assert lastfm.best_image([{"size": "large", "#text": "L"}, {"size": "mega", "#text": "M"}]) == "M"
    assert lastfm.full_size("https://l/i/u/300x300/abc.jpg") == "https://l/i/u/770x0/abc.jpg"
    assert lastfm.full_size("https://l/i/u/abc.png") == "https://l/i/u/770x0/abc.png"


def test_lastfm_fetch_and_errors(net):
    routes, _ = net

    def api(url, p):
        if p["api_key"] == "nopro":
            return FakeResponse(403, {"error": 33, "message": "Pro Required"})
        if p["user"] == "nobody":
            return FakeResponse(404, {"error": 6, "message": "User not found"})
        albums = [lfm_album(i, 100 - i) for i in range(3)]
        return FakeResponse(200, {"topalbums": {"album": albums, "@attr": {"totalPages": "1"}}})

    routes[lastfm.API_URL] = api
    with requests.Session() as s:
        got = lastfm.fetch(s, "jeltel", "12month", 50, api_key="key")
        assert [e.playcount for e in got] == [100, 99, 98]
        assert got[0].image_url == "https://lastfm.freetls.fastly.net/i/u/770x0/abc0.jpg"
        with pytest.raises(SourceError, match="Last.fm Pro"):
            lastfm.fetch(s, "jeltel", "12month", 50, api_key="nopro")
        with pytest.raises(SourceError, match="User not found"):
            lastfm.fetch(s, "nobody", "12month", 50, api_key="key")
        with pytest.raises(SourceError, match="API key"):
            lastfm.fetch(s, "jeltel", "12month", 50, api_key="")


# ---- ListenBrainz ----------------------------------------------------------

def lb_group(i, plays, caa=True):
    return {"artist_name": f"Artist {i}", "release_group_name": f"Album {i}", "listen_count": plays,
            "caa_release_mbid": f"mbid-{i}" if caa else None, "caa_id": 1000 + i if caa else None}


def test_listenbrainz_fetch(net):
    routes, _ = net
    seen = {}

    def api(url, p):
        seen.update(p, url=url)
        if "/nobody/" in url:
            return FakeResponse(404, {"code": 404, "error": "Cannot find user: nobody"})
        if "/newbie/" in url:
            return FakeResponse(204, content=b"")
        return FakeResponse(200, {"payload": {"release_groups": [lb_group(0, 50), lb_group(1, 20, caa=False)]}})

    routes["https://api.listenbrainz.org/"] = api
    with requests.Session() as s:
        got = listenbrainz.fetch(s, "jeltel", "3month", 100)
        assert seen["range"] == "quarter" and seen["count"] == 100 and seen["offset"] == 0
        assert got[0].image_url == "https://coverartarchive.org/release/mbid-0/1000-1200.jpg"
        assert got[1].image_url is None and got[1].playcount == 20
        with pytest.raises(SourceError, match="no user"):
            listenbrainz.fetch(s, "nobody", "7day", 10)
        with pytest.raises(SourceError, match="no statistics"):
            listenbrainz.fetch(s, "newbie", "7day", 10)

    routes["https://api.listenbrainz.org/"] = lambda url, p: FakeResponse(
        200, content=b"<html>Verifying your browser</html>", content_type="text/html; charset=utf-8")
    with requests.Session() as s:
        with pytest.raises(SourceError, match="try again in a minute"):
            listenbrainz.fetch(s, "jeltel", "7day", 10, api_key="tok")
        assert s.headers["Authorization"] == "Token tok"


# ---- Deezer ----------------------------------------------------------------

def test_deezer_user_id():
    assert deezer.user_id("12345") == "12345"
    assert deezer.user_id("https://www.deezer.com/nl/profile/987?utm=x") == "987"
    with pytest.raises(SourceError, match="profile"):
        deezer.user_id("jeltel")


def test_deezer_fetch_and_search(net):
    routes, _ = net

    def api(url, p):
        if "/user/1/" in url:
            return FakeResponse(200, {"error": {"type": "DataException", "message": "no data", "code": 800}})
        if "search" in url:
            return FakeResponse(200, {"data": [{"cover_xl": "https://dz/found.jpg"}]})
        items = [{"title": f"Album {i}", "artist": {"name": f"A{i}"}, "cover_xl": f"https://dz/{i}.jpg"}
                 for i in range(4)]
        return FakeResponse(200, {"data": items, "total": 4})

    routes["https://api.deezer.com/"] = api
    with requests.Session() as s:
        got = deezer.fetch(s, "https://www.deezer.com/en/profile/42", "overall", 10)
        assert [e.playcount for e in got] == [4, 3, 2, 1]  # rank stands in for plays
        assert got[0].image_url == "https://dz/0.jpg"
        with pytest.raises(SourceError, match="no albums"):
            deezer.fetch(s, "1", "overall", 10)
        assert deezer.find_cover(s, "Radiohead", "OK Computer") == "https://dz/found.jpg"


# ---- cache -----------------------------------------------------------------

def test_cache_fills_missing_covers_and_reuses(tmp_path, net):
    routes, calls = net
    lb_calls = []

    def lb(url, p):
        lb_calls.append(p)
        return FakeResponse(200, {"payload": {"release_groups": [
            lb_group(0, 50), lb_group(1, 20, caa=False), lb_group(2, 10), lb_group(3, 5)]}})

    routes["https://api.listenbrainz.org/"] = lb
    routes["https://api.deezer.com/search"] = lambda url, p: FakeResponse(200, {"data": [{"cover_xl": "https://dz/x.jpg"}]})
    routes["https://coverartarchive.org/release/mbid-3"] = lambda url, p: FakeResponse(200, content=b"<html>", content_type="text/html")

    cache = sources.CoverCache(tmp_path)
    steps = []
    albums = cache.albums("listenbrainz", "jeltel", "12month", 50, progress=lambda s, f: steps.append(s))
    # album 3 served HTML instead of an image, so it is left out
    assert [a.album for a in albums] == ["Album 0", "Album 1", "Album 2"]
    assert albums[1].image_url == "https://dz/x.jpg"
    assert all((cache.covers / a.file).exists() for a in albums)
    assert any("missing covers" in s for s in steps)

    downloads = len(calls)
    assert cache.albums("listenbrainz", "jeltel", "12month", 50) == albums
    assert len(lb_calls) == 1 and len(calls) == downloads  # served from cache

    cache.albums("listenbrainz", "jeltel", "12month", 50, refresh=True)
    assert len(lb_calls) == 2
    saved = json.loads((tmp_path / "cache" / "listenbrainz_jeltel_12month_50.json").read_text())
    assert saved[0]["artist"] == "Artist 0"


def test_cache_errors(tmp_path):
    cache = sources.CoverCache(tmp_path)
    with pytest.raises(SourceError, match="unknown source"):
        cache.albums("spotify", "x", "7day", 10)
    with pytest.raises(SourceError, match="enter a"):
        cache.albums("listenbrainz", "  ", "7day", 10)


# ---- local folders ---------------------------------------------------------

def make_folder(root, name, files):
    d = root / name
    d.mkdir(parents=True)
    for f in files:
        (d / f).write_bytes(b"img")
    return d


def test_local_collections_and_pick(tmp_path):
    from app.sources import local
    root = tmp_path / "local"
    make_folder(root, "lastfm", ["Tool - Lateralus.jpg", "Bonobo - Migration.PNG", "notes.txt"])
    make_folder(root, "empty", ["readme.md"])
    make_folder(root, ".hidden", ["x.jpg"])

    assert local.collections(root) == [{"name": "lastfm", "count": 2}]
    assert local.collections(tmp_path / "missing") == []
    assert local.split_name(root / "lastfm" / "Tool - Lateralus.jpg") == ("Tool", "Lateralus")
    assert local.split_name(root / "x" / "Just a name.jpg") == ("", "Just a name")
    assert len(local.pick(root, "lastfm", 1)) == 1
    assert len(local.pick(root, "lastfm", 100)) == 2
    for bad in ("", "..", "../local/lastfm/..", "nope", "lastfm/../.."):
        with pytest.raises(SourceError):
            local.pick(root, bad, 10)
    with pytest.raises(SourceError, match="no images"):
        local.pick(root, "empty", 10)


def test_cache_serves_local_folder(tmp_path, net):
    _, calls = net
    root = tmp_path / "local"
    make_folder(root, "lastfm", ["A - B.jpg", "C - D.jpg"])
    cache = sources.CoverCache(tmp_path, local_dir=root)
    albums = cache.albums("local", "lastfm", "12month", 50)
    assert sorted(a.album for a in albums) == ["B", "D"]
    assert all((cache.covers / a.file).exists() for a in albums)  # absolute paths
    assert calls == []  # nothing fetched from the internet


def test_shrink_large_covers():
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (3000, 3000), "red").save(buf, "PNG")
    small = sources.shrink(buf.getvalue())
    assert Image.open(io.BytesIO(small)).size == (1200, 1200)
    buf = io.BytesIO()
    Image.new("RGB", (500, 500), "red").save(buf, "JPEG")
    assert sources.shrink(buf.getvalue()) == buf.getvalue()
    assert sources.shrink(b"not an image") == b"not an image"
    buf = io.BytesIO()
    Image.new("RGB", (400, 400), "blue").save(buf, "PNG")
    assert Image.open(io.BytesIO(sources.shrink(buf.getvalue()))).format == "JPEG"


def test_lastfm_cover_fallback(tmp_path, net):
    routes, calls = net
    url = "https://lastfm-img.freetls.fastly.net/i/u/770x0/abc.png"
    assert lastfm.alternatives(url) == ["https://lastfm-img.freetls.fastly.net/i/u/abc.png",
                                        "https://lastfm-img.freetls.fastly.net/i/u/300x300/abc.png"]
    assert lastfm.alternatives("https://dz/x.jpg") == []
    routes[url] = lambda u, p: FakeResponse(404, content=b"")
    routes["https://lastfm-img.freetls.fastly.net/i/u/abc.png"] = lambda u, p: FakeResponse(404, content=b"")
    cache = sources.CoverCache(tmp_path)
    album = sources.Album("A", "B", 1, url, sources.cover_filename(url))
    cache._download(requests.Session(), [album], lambda *_: None)
    assert (cache.covers / album.file).exists()
    assert calls[-1].endswith("/300x300/abc.png")
