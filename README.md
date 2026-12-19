# Coverwall

Turn the albums you listen to most into a desktop (or phone) wallpaper: a mosaic of album covers in tiles of 1×1, 2×2 and 3×3, where the albums you play more get bigger tiles.

![Coverwall: settings on the left, the latest wallpaper and the gallery on the right](docs/screenshot.png)

It runs as a small web app. Pick a source and a screen size, watch the live preview while you adjust the look, press **Generate**, and save or download the result. Only the wallpapers you save or download stay in the gallery.

## Sources

| Source | What it uses | Periods | Needs |
|---|---|---|---|
| **ListenBrainz** | Your top albums (release groups) | 7 days to all time | A free [ListenBrainz](https://listenbrainz.org) account |
| **Deezer** | Your profile's top albums | One overall list | A public Deezer profile |
| **Last.fm** | Your top albums | 7 days to all time | An API key from an account with **Last.fm Pro** |
| **History file** | An export of your listening history | Any period or date range | An export file (see below) |
| **Folder** | Cover images you already have | – | A folder in `data/local/` |

**Last.fm:** since 1 December 2026 Last.fm only answers read calls when the account that owns the API key has Pro. Without it the app shows a clear message instead of a wallpaper.

**No Pro?** If you scrobble with [Pano Scrobbler](https://github.com/kawaiiDango/pano-scrobbler) (or Web Scrobbler, MusicBee, and so on), turn on ListenBrainz next to Last.fm. From then on every play goes to both. ListenBrainz calculates its statistics about once a day, so a new account needs a day before the first wallpaper.

**History file:** upload an export of your listening history in the page (**Add export file…**), or put it in a subfolder of `data/history/`. Each subfolder is a collection; you can add later exports to it, and plays that appear in more than one file count once. Supported:

| Export | How to get it |
|---|---|
| Last.fm scrobbles, JSON (best: includes cover links) or CSV | [lastfm.ghan.nl/export](https://lastfm.ghan.nl/export/): type *Scrobbles*. Works without Last.fm Pro |
| Spotify extended streaming history | Spotify account → Privacy → *Extended streaming history* (takes days to weeks) |
| Spotify account data (`StreamingHistory*.json`) | Same page, *Account data*. Has no album names: tracks are matched to albums through Deezer |
| YouTube Music via Google Takeout (`watch-history.json`) | [takeout.google.com](https://takeout.google.com): *YouTube and YouTube Music → history*, format JSON. Also matched through Deezer |

The first time a file is read takes a few seconds (a 120 MB Last.fm export with 150,000 scrobbles takes about 4 seconds and 600 MB of memory); after that a compact index is used. Besides the usual periods you can pick any date range, such as 2010 to 2012.

**Folder:** every subfolder of `data/local/` with images (`.jpg`, `.png`, `.webp`) is a collection you can pick in the page, for example an old cover cache. There are no play counts, so tile sizes are random. Name files `Artist - Album.jpg` if you like; the name is only stored, not shown.

Covers come from Last.fm, the [Cover Art Archive](https://coverartarchive.org) (ListenBrainz) or Deezer. When ListenBrainz has no artwork for an album, the app looks it up on Deezer.

## Run it

You need Docker with the compose plugin.

```sh
git clone https://github.com/Jeltel/coverwall.git
cd coverwall
cp .env.example .env      # fill in your user names
mkdir data                # covers, cache and wallpapers end up here
docker compose up -d --build
```

Open <http://localhost:8080>.

### Settings (`.env`)

| Variable | Meaning |
|---|---|
| `DEFAULT_SOURCE` | `listenbrainz`, `deezer` or `lastfm`: the source selected when you open the page |
| `LISTENBRAINZ_USER` | Your ListenBrainz user name |
| `LISTENBRAINZ_TOKEN` | Optional: your user token from [listenbrainz.org/settings](https://listenbrainz.org/settings/) |
| `DEEZER_USER` | The number in your profile link, as in `deezer.com/profile/12345678` |
| `LASTFM_USER` | Your Last.fm user name |
| `HISTORY_DIR` | Optional: where history collections live (default `data/history`) |
| `LOCAL_DIR` | Optional: where the folder collections live (default `data/local` in the data volume) |
| `LASTFM_API_KEY` | A key from [last.fm/api/account/create](https://www.last.fm/api/account/create) (owner needs Pro) |

The user names only fill in the form; you can type any other name in the page.

### Behind a reverse proxy

The app listens on port 8080 and has no login of its own. To put it behind a reverse proxy such as Nginx Proxy Manager on a shared Docker network, add a `docker-compose.override.yaml` (it is in `.gitignore`):

```yaml
services:
  coverwall:
    ports: !reset []
    networks: [proxy]

networks:
  proxy:
    external: true
```

Then point the proxy at `coverwall:8080`.

## Options in the page

- **Preview:** shows every setting at once (grid, tile sizes, gap, brightness, black and white), drawn in the browser with sample covers from your own cover cache. **Whole screen** shows the full wallpaper scaled down; **Actual size** shows the top-left corner at 100%, so you see how big the tiles and gaps really are. **Shuffle** draws another random layout. The real wallpaper uses your albums and its own layout.
- **Size:** presets from Full HD to 4K and ultrawide, or any width and height. Use **Rotate** for a portrait screen.
- **This device:** open the page on the phone or screen you want a wallpaper for and press **This device** to fill in its resolution. Set the browser zoom to 100% first; at any other zoom the browser reports a different size. Phones and tablets get a portrait size.
- **Tile size (about):** the edge of the smallest tile. The grid always fills the screen exactly with whole covers: the app picks columns and rows close to this size, so a tile may become 95 × 96 px instead of 90. The last pixel or two of a not-quite-square tile go into the black gap; anything more is cropped from the cover. On screens where the size divides evenly (QHD with 80 px) the tiles are exactly square.
- **Bigger tiles for albums you play more:** weights the tile size by play count. Without it the sizes are random.
- **Largest tile:** 1×1 gives an even grid.
- **Brightness:** wallpapers are dimmed to 60% by default, so icons stay readable.
- **Gap:** the black line between tiles.
- **Every album appears once.** With few albums the tiles get bigger; if they still cannot fill the screen, the page tells you and suggests a tile size that works.
- **Black and white:** makes the wallpaper itself black and white. **B&W** in the gallery downloads a black-and-white copy of a colour wallpaper.
- **Saving:** a new wallpaper is not in the gallery until you press **Save to gallery** or download it. Unsaved ones are removed after an hour.
- **Seed:** the same seed with the same albums gives the same layout. **Reuse** in the gallery copies all settings of an earlier wallpaper.

Album lists are cached for 6 hours and covers are kept, so a second wallpaper is quick. Tick **Fetch fresh data** to ask the source again.

## Development

```sh
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest
DATA_DIR=data uvicorn app.main:app --reload --port 8080
```

Or run the tests in Docker: `docker build --target test .`

| Path | What it does |
|---|---|
| `app/collage.py` | Layout (which album goes where, and how big) and drawing |
| `app/sources/` | One module per source, plus the shared cover cache |
| `app/main.py` | The web API and background jobs |
| `app/static/` | The page; plain HTML, CSS and JavaScript, no build step |

## License

MIT. Album artwork belongs to its owners: the wallpapers you make are for your own use.
