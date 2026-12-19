import importlib
import time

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

    def fake_albums(self, source, user, period, limit, refresh=False, progress=None):
        out = []
        for i, colour in enumerate(["red", "green", "blue", "white"]):
            a = sources.Album(f"A{i}", f"B{i}", 10 * (i + 1), f"u{i}", f"c{i}.jpg")
            Image.new("RGB", (300, 300), colour).save(self.covers / a.file)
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
    assert set(by_key) == {"lastfm", "listenbrainz", "deezer", "local"}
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

    items = client.get("/api/wallpapers").json()
    assert items[0]["file"] == name
    assert items[0]["source"] == "deezer" and items[0]["seed"] == 7 and items[0]["albums"] == 4 and items[0]["width"] == 640

    r = client.get(f"/wallpapers/{name}?download=true")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert client.get(f"/thumbs/{name}").status_code == 200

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

    body = {"source": "local", "user": "old", "width": 640, "height": 360, "tile": 40, "weighting": True}
    job = wait(client, client.post("/api/generate", json=body).json()["id"])
    assert job["status"] == "done", job
    meta = client.get("/api/wallpapers").json()[0]
    assert meta["weighting"] is False and meta["albums"] == 4
