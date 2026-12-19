"""Web interface for the coverwall generator."""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from io import BytesIO
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from . import collage, phones
from .sources import PERIODS, SOURCES, CoverCache, SourceError, history, local

DATA_DIR = Path(os.environ.get("DATA_DIR", "data"))
API_KEYS = {
    "lastfm": os.environ.get("LASTFM_API_KEY", "").strip(),
    "listenbrainz": os.environ.get("LISTENBRAINZ_TOKEN", "").strip(),  # optional
}
DEFAULT_USERS = {key: os.environ.get(f"{key.upper()}_USER", "").strip() for key in SOURCES}
DEFAULT_SOURCE = os.environ.get("DEFAULT_SOURCE", "listenbrainz").strip()
if DEFAULT_SOURCE not in SOURCES:
    DEFAULT_SOURCE = "listenbrainz"
LOCAL_DIR = Path(os.environ.get("LOCAL_DIR", DATA_DIR / "local"))
HISTORY_DIR = Path(os.environ.get("HISTORY_DIR", DATA_DIR / "history"))
MAX_UPLOAD = 1024 * 1024 * 1024  # 1 GB
UPLOAD_NAME_RE = re.compile(r"^[A-Za-z0-9 ._()-]{1,120}\.(json|csv)$", re.IGNORECASE)
COLLECTION_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
STATIC = Path(__file__).parent / "static"
WALLPAPERS = DATA_DIR / "wallpapers"
THUMBS = WALLPAPERS / "thumbs"
PENDING = WALLPAPERS / ".new"  # generated but not saved or downloaded yet
GRAY = WALLPAPERS / ".gray"
PENDING_MAX_AGE = 3600  # unsaved wallpapers are removed after an hour
SAMPLES = DATA_DIR / "samples"
SAMPLE_COUNT = 60
SAMPLE_RE = re.compile(r"^[0-9a-f]{16}\.jpg$")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
NAME_RE = re.compile(r"^[0-9]{8}-[0-9]{6}(-[0-9]+)?_[0-9]+x[0-9]+\.jpg$")

PRESETS = [
    {"name": "Full HD", "width": 1920, "height": 1080},
    {"name": "QHD", "width": 2560, "height": 1440},
    {"name": "Ultrawide", "width": 3440, "height": 1440},
    {"name": "4K", "width": 3840, "height": 2160},
    {"name": "Super ultrawide", "width": 5120, "height": 1440},
]
DEFAULTS = {
    "source": DEFAULT_SOURCE, "users": DEFAULT_USERS, "period": "12month", "limit": 200,
    "width": 2560, "height": 1440, "tile": 80,
    "weighting": True, "brightness": 0.6, "gap": 1, "max_size": 3, "gray": False,
}

app = FastAPI(title="Coverwall", docs_url=None, redoc_url=None)
for folder in (WALLPAPERS, THUMBS, PENDING, SAMPLES):
    folder.mkdir(parents=True, exist_ok=True)
cache = CoverCache(DATA_DIR, API_KEYS, local_dir=LOCAL_DIR, history_dir=HISTORY_DIR)
HISTORY_DIR.mkdir(parents=True, exist_ok=True)
worker = ThreadPoolExecutor(max_workers=1)  # one render at a time keeps memory use flat
jobs: dict[str, dict] = {}
jobs_lock = threading.Lock()


class GenerateRequest(BaseModel):
    source: str = "listenbrainz"
    user: str = Field(min_length=1, max_length=200)
    period: str = "12month"
    limit: int = Field(200, ge=5, le=1000)
    width: int = Field(ge=320, le=7680)
    height: int = Field(ge=320, le=7680)
    tile: int = Field(80, ge=20, le=1000)
    weighting: bool = True
    brightness: float = Field(0.6, ge=0.1, le=1.0)
    gap: int = Field(1, ge=0, le=20)
    max_size: int = Field(3, ge=1, le=3)
    gray: bool = False
    seed: int | None = Field(None, ge=0, le=2**31 - 1)
    refresh: bool = False
    date_from: date | None = None  # history files only; overrides the period
    date_to: date | None = None


def _update(job_id: str, **fields) -> None:
    with jobs_lock:
        jobs[job_id].update(fields)


def _unique_name(width: int, height: int) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name, n = f"{stamp}_{width}x{height}.jpg", 1
    while (WALLPAPERS / name).exists() or (PENDING / name).exists():
        n += 1
        name = f"{stamp}-{n}_{width}x{height}.jpg"
    return name


def _run(job_id: str, req: GenerateRequest) -> None:
    try:
        def fetch_progress(step: str, frac: float) -> None:
            _update(job_id, step=step, progress=round(0.5 * frac, 3))

        albums = cache.albums(req.source, req.user, req.period, req.limit,
                              refresh=req.refresh, progress=fetch_progress,
                              date_from=req.date_from, date_to=req.date_to)

        _update(job_id, step="Laying out tiles", progress=0.5)
        seed = req.seed if req.seed is not None else random.randrange(2**31)
        cols, rows = collage.grid_size(req.width, req.height, req.tile)
        weighting = req.weighting and SOURCES[req.source].has_playcounts
        tiles = collage.layout(cols, rows, [a.playcount for a in albums], weighting=weighting,
                               max_size=req.max_size, rng=random.Random(seed))

        covers = [cache.covers / a.file for a in albums]
        image = collage.render(
            tiles, covers, req.width, req.height, req.tile, gap=req.gap, brightness=req.brightness,
            progress=lambda f: _update(job_id, step="Drawing", progress=round(0.55 + 0.4 * f, 3)),
        )

        if req.gray:
            image = ImageOps.grayscale(image)

        _update(job_id, step="Saving", progress=0.96)
        _prune_pending()
        name = _unique_name(req.width, req.height)
        # It stays in PENDING until it is saved or downloaded, so the gallery only holds keepers.
        image.save(PENDING / name, "JPEG", quality=95, optimize=True)
        meta = req.model_dump(mode="json", exclude={"refresh"}) | {
            "weighting": weighting, "seed": seed, "albums": len(albums), "tiles": len(tiles), "created": time.time(),
        }
        (PENDING / f"{name}.json").write_text(json.dumps(meta, indent=1), "utf-8")
        _update(job_id, status="done", step="Done", progress=1.0, file=name,
                wallpaper={"file": name, "saved": False, "size": (PENDING / name).stat().st_size, **meta})
    except collage.NotEnoughAlbums as e:
        tile = collage.suggest_tile(req.width, req.height, e.albums, req.tile)
        cols, rows = collage.grid_size(req.width, req.height, req.tile)
        _update(job_id, status="error", error=(
            f"Not enough albums: {e.albums} albums cannot fill a {cols} × {rows} grid without "
            f"repeating one. Choose more albums or a longer period, or a tile size of about {tile} px."))
    except SourceError as e:
        _update(job_id, status="error", error=str(e))
    except Exception as e:  # noqa: BLE001 - surface anything else to the UI too
        _update(job_id, status="error", error=f"Something went wrong: {e}")


@app.get("/api/config")
def config():
    sources = [
        {"key": s.key, "name": s.name, "has_periods": s.has_periods, "user_label": s.user_label,
         "hint": s.user_hint,
         "available": not s.needs_key or bool(API_KEYS.get(s.key)),
         "has_playcounts": s.has_playcounts}
        for s in SOURCES.values()
    ]
    return {"presets": PRESETS, "periods": PERIODS, "sources": sources, "defaults": DEFAULTS,
            "folders": local.collections(LOCAL_DIR), "histories": history.collections(HISTORY_DIR),
            "phones": phones.as_list()}


@app.post("/api/generate")
def generate(req: GenerateRequest):
    if req.period not in PERIODS:
        raise HTTPException(422, "unknown period")
    if req.source not in SOURCES:
        raise HTTPException(422, "unknown source")
    job_id = uuid.uuid4().hex[:12]
    with jobs_lock:
        # forget finished jobs older than an hour
        cutoff = time.time() - 3600
        for k in [k for k, j in jobs.items() if j["created"] < cutoff and j["status"] != "running"]:
            del jobs[k]
        jobs[job_id] = {"id": job_id, "status": "running", "step": "Waiting", "progress": 0.0,
                        "created": time.time()}
    worker.submit(_run, job_id, req)
    return {"id": job_id}


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    with jobs_lock:
        if job_id not in jobs:
            raise HTTPException(404, "unknown job")
        return dict(jobs[job_id])


def _checked(name: str) -> Path:
    """The wallpaper's file, saved or still pending."""
    if not NAME_RE.match(name):
        raise HTTPException(404, "not found")
    for folder in (WALLPAPERS, PENDING):
        if (folder / name).is_file():
            return folder / name
    raise HTTPException(404, "not found")


def _remove(folder: Path, name: str) -> None:
    for path in (folder / name, folder / f"{name}.json", THUMBS / name, GRAY / name):
        path.unlink(missing_ok=True)


def _prune_pending(max_age: float = PENDING_MAX_AGE) -> None:
    """Forget wallpapers that were generated but never saved or downloaded."""
    cutoff = time.time() - max_age
    for path in PENDING.glob("*.jpg"):
        if path.stat().st_mtime < cutoff:
            _remove(PENDING, path.name)


def _make_thumb(name: str) -> None:
    with Image.open(WALLPAPERS / name) as im:
        im.thumbnail((480, 480))
        im.save(THUMBS / name, "JPEG", quality=85)


def _meta(path: Path) -> dict:
    meta_path = path.with_name(f"{path.name}.json")
    return json.loads(meta_path.read_text("utf-8")) if meta_path.exists() else {}


def _save(name: str) -> dict:
    """Move a pending wallpaper into the gallery (nothing happens if it is there already)."""
    path = _checked(name)
    if path.parent == PENDING:
        meta_path = PENDING / f"{name}.json"
        if meta_path.exists():
            meta_path.replace(WALLPAPERS / meta_path.name)
        path.replace(WALLPAPERS / name)
        _make_thumb(name)
    path = WALLPAPERS / name
    return {"file": name, "saved": True, "size": path.stat().st_size, **_meta(path)}


@app.get("/api/wallpapers")
def wallpapers():
    items = []
    for path in sorted(WALLPAPERS.glob("*.jpg"), reverse=True):
        if not NAME_RE.match(path.name):
            continue
        items.append({"file": path.name, "saved": True, "size": path.stat().st_size, **_meta(path)})
    return items


@app.post("/api/wallpapers/{name}/save")
def save_wallpaper(name: str):
    return _save(name)


@app.get("/wallpapers/{name}")
def wallpaper(name: str, download: bool = False, gray: bool = False):
    path = _checked(name)
    if download and path.parent == PENDING:  # downloading keeps it, just like saving
        path = WALLPAPERS / _save(name)["file"]
    if not gray:
        return FileResponse(path, media_type="image/jpeg", filename=name if download else None)
    data = _grayscale(path)
    headers = {"Content-Disposition": f'attachment; filename="{name[:-4]}-gray.jpg"'} if download else {}
    return Response(data, media_type="image/jpeg", headers=headers)


def _grayscale(path: Path) -> bytes:
    """A black-and-white copy, made on request and kept next to the original."""
    gray_path = GRAY / path.name
    if gray_path.is_file() and gray_path.stat().st_mtime >= path.stat().st_mtime:
        return gray_path.read_bytes()
    with Image.open(path) as im:
        out = BytesIO()
        ImageOps.grayscale(im).save(out, "JPEG", quality=95, optimize=True)
    gray_path.parent.mkdir(exist_ok=True)
    gray_path.write_bytes(out.getvalue())
    return out.getvalue()


@app.get("/thumbs/{name}")
def thumb(name: str):
    original = _checked(name)
    path = THUMBS / name
    return FileResponse(path if path.is_file() else original, media_type="image/jpeg")


@app.delete("/api/wallpapers/{name}")
def delete_wallpaper(name: str):
    path = _checked(name)
    _remove(path.parent, name)
    return {"ok": True}


@app.get("/api/samples")
def samples():
    """Small covers for the live preview, taken from the covers you already have."""
    have = {p.name for p in SAMPLES.glob("*.jpg")}
    if len(have) < SAMPLE_COUNT:
        candidates = {}
        for folder in (cache.covers, LOCAL_DIR):
            if folder.is_dir():
                for p in folder.rglob("*"):
                    if p.suffix.lower() in IMAGE_SUFFIXES and p.is_file():
                        candidates[hashlib.sha1(str(p).encode()).hexdigest()[:16] + ".jpg"] = p
        fresh = [n for n in candidates if n not in have]
        for n in random.sample(fresh, min(len(fresh), SAMPLE_COUNT - len(have))):
            try:
                with Image.open(candidates[n]) as im:
                    im.draft("RGB", (300, 300))  # JPEG: decode at a smaller size, much faster
                    ImageOps.fit(im.convert("RGB"), (300, 300), Image.LANCZOS).save(SAMPLES / n, "JPEG", quality=85)
                have.add(n)
            except (OSError, ValueError):
                continue
    return sorted(have)


@app.get("/samples/{name}")
def sample(name: str):
    if not SAMPLE_RE.match(name) or not (SAMPLES / name).is_file():
        raise HTTPException(404, "not found")
    return FileResponse(SAMPLES / name, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.put("/api/history/{collection}/{filename}")
async def upload_history(collection: str, filename: str, request: Request):
    """Add an export file to a history collection (the body is the file itself)."""
    if not COLLECTION_RE.match(collection):
        raise HTTPException(422, "collection names may use letters, digits, - and _")
    if not UPLOAD_NAME_RE.match(filename):
        raise HTTPException(422, "upload a .json or .csv file")
    folder = HISTORY_DIR / collection
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / filename
    tmp = folder / f".{filename}.part"
    size = 0
    try:
        with tmp.open("wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(413, "file is larger than 1 GB")
                f.write(chunk)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)

    try:  # read it now, so a wrong file is refused right away and the index is ready
        idx = await run_in_threadpool(history.load_index, folder)
    except (SourceError, ValueError, KeyError) as e:
        target.unlink(missing_ok=True)
        if not history.files(folder):
            for leftover in folder.iterdir():
                leftover.unlink()
            folder.rmdir()
        msg = str(e) if isinstance(e, SourceError) else "this file could not be read"
        raise HTTPException(422, msg)
    return {"collection": collection, "file": filename, "plays": idx.count}


@app.get("/")
def index():
    html = (STATIC / "index.html").read_text("utf-8").replace("{{v}}", STATIC_VERSION)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


def _static_version() -> str:
    """Changes whenever a static file changes, so browsers never keep an old script."""
    digest = hashlib.sha1()
    for path in sorted(STATIC.rglob("*")):
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:10]


STATIC_VERSION = _static_version()
_prune_pending()  # leftovers from before a restart


app.mount("/static", StaticFiles(directory=STATIC), name="static")
