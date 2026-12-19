import importlib
import json
import time
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LASTFM_API_KEY", "key")
    monkeypatch.setenv("LASTFM_USER", "jeltel")
    from app import main, sources
    main = importlib.reload(main)

    def fake_albums(self, source, user, period, limit, refresh=False, progress=None, **_):
        out = []
        for i in range(40):
            a = sources.Album(f"A{i}", f"B{i}", 10 * (i + 1), f"u{i}", f"c{i}.jpg")
            Image.new("RGB", (300, 300), (i * 6, 100, 200)).save(self.covers / a.file)
            out.append(a)
        return out

    monkeypatch.setattr(sources.CoverCache, "albums", fake_albums)
    return TestClient(main.app)


def wait(client, job_id):
    for _ in range(100):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_config(client):
    cfg = client.get("/api/config").json()
    assert cfg["defaults"]["users"]["lastfm"] == "jeltel"
    assert cfg["defaults"]["source"] == "listenbrainz"
    by_key = {s["key"]: s for s in cfg["sources"]}
    assert set(by_key) == {"lastfm", "listenbrainz", "deezer", "local", "history"}
    assert by_key["lastfm"]["available"] is True and by_key["deezer"]["has_periods"] is False
    assert {"width": 3840, "height": 2160} in [{k: p[k] for k in ("width", "height")} for p in cfg["presets"]]


def test_index(client):
    r = client.get("/")
    assert r.status_code == 200 and "Coverwall" in r.text
    assert client.get("/static/app.js").status_code == 200


def test_generate_gallery_delete(client):
    body = {"source": "deezer", "user": "42", "period": "12month", "limit": 50, "width": 640, "height": 360, "tile": 40, "seed": 7}
    job = wait(client, client.post("/api/generate", json=body).json()["id"])
    assert job["status"] == "done", job
    name = job["file"]
    new = job["wallpaper"]
    assert new["file"] == name and new["saved"] is False
    assert new["source"] == "deezer" and new["seed"] == 7 and new["albums"] == 40 and new["width"] == 640

    # generated, but not in the gallery until it is saved
    assert client.get("/api/wallpapers").json() == []
    assert client.get(f"/wallpapers/{name}").status_code == 200
    assert client.get(f"/thumbs/{name}").status_code == 200
    saved = client.post(f"/api/wallpapers/{name}/save").json()
    assert saved["saved"] is True and saved["seed"] == 7
    assert client.post(f"/api/wallpapers/{name}/save").json()["saved"] is True  # twice is fine
    items = client.get("/api/wallpapers").json()
    assert [i["file"] for i in items] == [name] and items[0]["albums"] == 40

    r = client.get(f"/wallpapers/{name}?download=true")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]

    assert client.delete(f"/api/wallpapers/{name}").json() == {"ok": True}
    assert client.get("/api/wallpapers").json() == []
    assert client.get(f"/wallpapers/{name}").status_code == 404


def test_validation_and_paths(client):
    bad = {"user": "x", "width": 100, "height": 360}
    assert client.post("/api/generate", json=bad).status_code == 422
    assert client.post("/api/generate", json={"user": "x", "width": 640, "height": 360, "period": "x"}).status_code == 422
    assert client.post("/api/generate", json={"user": "x", "width": 640, "height": 360, "source": "x"}).status_code == 422
    assert client.get("/wallpapers/..%2F.env").status_code == 404
    assert client.delete("/api/wallpapers/evil.jpg").status_code == 404
    assert client.get("/api/jobs/nope").status_code == 404


def test_lastfm_error_reaches_job(client, monkeypatch):
    from app import sources

    def boom(*a, **k):
        raise sources.SourceError("Last.fm: User not found")

    monkeypatch.setattr(sources.CoverCache, "albums", boom)
    job_id = client.post("/api/generate", json={"user": "nobody", "width": 640, "height": 360}).json()["id"]
    job = wait(client, job_id)
    assert job["status"] == "error" and "User not found" in job["error"]


def test_local_folder_uses_random_sizes(tmp_path, client, monkeypatch):
    from app import main, sources
    monkeypatch.undo()  # back to the real CoverCache.albums
    folder = tmp_path / "local" / "old"
    folder.mkdir(parents=True)
    for i, colour in enumerate(["red", "green", "blue"]):
        Image.new("RGB", (100, 100), colour).save(folder / f"Artist {i} - Album {i}.jpg")
    (folder / "Broken - File.jpg").write_bytes(b"not an image")

    cfg = client.get("/api/config").json()
    assert cfg["folders"] == [{"name": "old", "count": 4}]
    assert {s["key"]: s for s in cfg["sources"]}["local"]["has_playcounts"] is False

    body = {"source": "local", "user": "old", "width": 640, "height": 360, "tile": 160, "weighting": True}
    job = wait(client, client.post("/api/generate", json=body).json()["id"])
    assert job["status"] == "done", job
    meta = job["wallpaper"]
    assert meta["weighting"] is False and meta["albums"] == 4


def test_history_upload_and_generate(tmp_path, client, monkeypatch):
    import requests
    from app import sources
    monkeypatch.undo()  # back to the real CoverCache.albums

    def fake_get(self, url, **kwargs):
        from io import BytesIO

        class R:
            status_code = 200
            headers = {"Content-Type": "image/jpeg"}

            def raise_for_status(self):
                pass

        buf = BytesIO()
        Image.new("RGB", (60, 60), "purple").save(buf, "JPEG")
        r = R()
        r.content = buf.getvalue()
        return r

    monkeypatch.setattr(requests.Session, "get", fake_get)
    now = int(time.time())
    export = [{"track": [
        {"artist": {"#text": f"Artist {i}"}, "album": {"#text": f"Album {i}"}, "name": "t",
         "image": [{"size": "extralarge", "#text": f"https://lastfm-img.freetls.fastly.net/i/u/300x300/{i}.jpg"}],
         "date": {"uts": str(now - i * 60)}} for i in range(6)], "@attr": {"page": "1"}}]

    r = client.put("/api/history/lastfm/recenttracks-me-1.json", content=json.dumps(export))
    assert r.status_code == 200 and r.json()["plays"] == 6
    cfg = client.get("/api/config").json()
    assert cfg["histories"][0]["name"] == "lastfm" and cfg["histories"][0]["plays"] == 6

    bad = client.put("/api/history/other/notes.json", content=json.dumps([{"foo": 1}]))
    assert bad.status_code == 422 and "unknown JSON" in bad.json()["detail"]
    assert [h["name"] for h in client.get("/api/config").json()["histories"]] == ["lastfm"]
    assert client.put("/api/history/..%2Fx/a.json", content="[]").status_code in (404, 422)
    assert client.put("/api/history/ok/evil.exe", content="x").status_code == 422

    body = {"source": "history", "user": "lastfm", "period": "7day", "width": 640, "height": 360,
            "tile": 160, "date_from": "2000-01-01"}
    job = wait(client, client.post("/api/generate", json=body).json()["id"])
    assert job["status"] == "done", job
    meta = job["wallpaper"]
    assert meta["albums"] == 6 and meta["weighting"] is True and meta["date_from"] == "2000-01-01"


def test_too_few_albums_gives_a_clear_message(client):
    body = {"source": "deezer", "user": "42", "width": 2560, "height": 1440, "tile": 40}
    job = wait(client, client.post("/api/generate", json=body).json()["id"])
    assert job["status"] == "error"
    assert "Not enough albums: 40 albums cannot fill a 64 × 36 grid" in job["error"]
    assert "tile size of about" in job["error"]


def test_grayscale_download_and_phones(client):
    body = {"source": "deezer", "user": "42", "width": 640, "height": 360, "tile": 80}
    name = wait(client, client.post("/api/generate", json=body).json()["id"])["file"]
    r = client.get(f"/wallpapers/{name}?gray=true&download=true")
    assert r.status_code == 200 and name[:-4] + "-gray.jpg" in r.headers["content-disposition"]
    from io import BytesIO
    img = Image.open(BytesIO(r.content))
    assert img.mode == "L" and img.size == (640, 360)
    assert client.get(f"/wallpapers/{name}?gray=true").content == r.content  # cached copy
    client.delete(f"/api/wallpapers/{name}")
    assert client.get(f"/wallpapers/{name}?gray=true").status_code == 404

    phones = client.get("/api/config").json()["phones"]
    assert {"brand": "Apple", "model": "iPhone 17 Pro Max", "width": 1320, "height": 2868} in phones
    assert all(p["width"] < p["height"] for p in phones)


def test_phone_size_is_filled_and_page_is_versioned(client):
    body = {"source": "deezer", "user": "42", "width": 1224, "height": 2700, "tile": 200}
    job = wait(client, client.post("/api/generate", json=body).json()["id"])
    assert job["status"] == "done", job
    from io import BytesIO
    img = Image.open(BytesIO(client.get(f"/wallpapers/{job['file']}").content))
    assert img.size == (1224, 2700)

    html = client.get("/").text
    assert "{{v}}" not in html and "/static/app.js?v=" in html
    fp5 = [p for p in client.get("/api/config").json()["phones"] if p["model"] == "Fairphone 5"]
    assert fp5 == [{"brand": "Fairphone", "model": "Fairphone 5", "width": 1224, "height": 2700}]


def test_download_keeps_and_unsaved_ones_expire(client):
    from app import main
    body = {"source": "deezer", "user": "42", "width": 640, "height": 360, "tile": 80, "seed": 1}
    kept = wait(client, client.post("/api/generate", json=body).json()["id"])["file"]
    dropped = wait(client, client.post("/api/generate", json=body).json()["id"])["file"]
    assert kept != dropped and client.get("/api/wallpapers").json() == []

    assert client.get(f"/wallpapers/{kept}?download=true&gray=true").status_code == 200
    assert [i["file"] for i in client.get("/api/wallpapers").json()] == [kept]

    assert client.get(f"/wallpapers/{dropped}?gray=true").status_code == 200  # viewing keeps nothing
    main._prune_pending(max_age=-1)
    assert client.get(f"/wallpapers/{dropped}").status_code == 404
    assert not any(main.PENDING.iterdir()) and not (main.GRAY / dropped).exists()
    assert client.get(f"/wallpapers/{kept}").status_code == 200  # saved ones are never pruned


def test_black_and_white_option(client):
    body = {"source": "deezer", "user": "42", "width": 640, "height": 360, "tile": 80, "gray": True}
    job = wait(client, client.post("/api/generate", json=body).json()["id"])
    assert job["status"] == "done" and job["wallpaper"]["gray"] is True
    from io import BytesIO
    assert Image.open(BytesIO(client.get(f"/wallpapers/{job['file']}").content)).mode == "L"
    assert client.get("/api/config").json()["defaults"]["gray"] is False


def test_samples_for_the_preview(tmp_path, client):
    from app import main
    assert client.get("/api/samples").json() == []
    for i in range(3):
        Image.new("RGB", (900, 600), (i * 80, 50, 50)).save(main.cache.covers / f"c{i}.jpg")
    (main.cache.covers / "broken.jpg").write_bytes(b"no image")
    (main.cache.covers / "half.jpg.part").write_bytes(b"x")
    names = client.get("/api/samples").json()
    assert len(names) == 3 and client.get("/api/samples").json() == names
    r = client.get(f"/samples/{names[0]}")
    assert r.status_code == 200 and Image.open(BytesIO(r.content)).size == (300, 300)
    assert client.get("/samples/..%2F.env").status_code == 404
