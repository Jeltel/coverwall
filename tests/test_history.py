import json
import os
from datetime import date

import pytest

from app.sources import history
from app.sources.base import SourceError

DAY = 86400
NOW = 1_800_000_000


def lfm(uts, artist, album, track, img="abc"):
    t = {"artist": {"mbid": "", "#text": artist}, "album": {"mbid": "", "#text": album}, "name": track,
         "image": [{"size": "extralarge", "#text": f"https://lastfm-img.freetls.fastly.net/i/u/300x300/{img}.jpg"}
                   if img else {"size": "extralarge", "#text": ""}],
         "date": {"uts": str(uts), "#text": "x"}}
    return t


def write(folder, name, data):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_text(data if isinstance(data, str) else json.dumps(data), "utf-8")
    return p


def test_lastfm_json_new_and_old_layout(tmp_path):
    now_playing = {"artist": {"#text": "X"}, "album": {"#text": "Y"}, "name": "Z", "@attr": {"nowplaying": "true"}}
    new = [{"track": [now_playing, lfm(NOW, "Oceansize", "Effloresce", "Massive Bereavement")], "@attr": {"page": "1"}}]
    old = [[lfm(NOW - DAY, "Amplifier", "The Octopus", "Minion's Song", img="")]]
    a = list(history.parse_file(write(tmp_path, "new.json", new)))
    b = list(history.parse_file(write(tmp_path, "old.json", old)))
    assert [(p.artist, p.album, p.track) for p in a] == [("Oceansize", "Effloresce", "Massive Bereavement")]
    assert a[0].image == "https://lastfm-img.freetls.fastly.net/i/u/770x0/abc.jpg"
    assert b[0].album == "The Octopus" and b[0].image is None


def test_lastfm_csv(tmp_path):
    text = ('uts,utc_time,artist,artist_mbid,album,album_mbid,track,track_mbid\r\n'
            f'"{NOW}","x","Refused","","The Shape of Punk to Come","","New Noise",""\r\n')
    plays = list(history.parse_file(write(tmp_path, "s.csv", text)))
    assert plays[0].uts == NOW and plays[0].album == "The Shape of Punk to Come"
    with pytest.raises(SourceError, match="CSV"):
        list(history.parse_file(write(tmp_path, "bad.csv", "a,b\n1,2\n")))


def test_spotify_and_takeout(tmp_path):
    extended = [
        {"ts": "2026-03-01T10:00:00Z", "ms_played": 200000, "master_metadata_track_name": "Song",
         "master_metadata_album_artist_name": "Artist", "master_metadata_album_album_name": "Album"},
        {"ts": "2026-03-01T11:00:00Z", "ms_played": 5000, "master_metadata_track_name": "Skipped",
         "master_metadata_album_artist_name": "Artist", "master_metadata_album_album_name": "Album"},
        {"ts": "2026-03-01T12:00:00Z", "ms_played": 900000, "master_metadata_track_name": None,
         "episode_name": "A podcast"},
    ]
    basic = [{"endTime": "2026-03-01 10:00", "artistName": "Artist", "trackName": "Song", "msPlayed": 180000}]
    takeout = [
        {"header": "YouTube Music", "title": "Watched Song", "subtitles": [{"name": "Artist - Topic"}],
         "time": "2026-03-01T10:00:00.123Z"},
        {"header": "YouTube", "title": "Watched a cat video", "subtitles": [{"name": "Cats"}],
         "time": "2026-03-01T10:00:00Z"},
    ]
    e = list(history.parse_file(write(tmp_path, "Streaming_History_Audio_2026.json", extended)))
    assert [(p.artist, p.album, p.track) for p in e] == [("Artist", "Album", "Song")]
    s = list(history.parse_file(write(tmp_path, "StreamingHistory0.json", basic)))
    assert (s[0].artist, s[0].album, s[0].track) == ("Artist", "", "Song")
    t = list(history.parse_file(write(tmp_path, "watch-history.json", takeout)))
    assert [(p.artist, p.track) for p in t] == [("Artist", "Song")]
    with pytest.raises(SourceError, match="unknown JSON"):
        list(history.parse_file(write(tmp_path, "other.json", [{"foo": 1}])))


def test_index_dedupes_across_files_and_rebuilds_on_change(tmp_path):
    folder = tmp_path / "lastfm"
    first = [{"track": [lfm(NOW, "A", "One", "t1"), lfm(NOW - 10, "A", "One", "t2")], "@attr": {}}]
    write(folder, "export-1.json", first)
    idx = history.load_index(folder)
    assert idx.count == 2 and len(idx.albums) == 1

    # a later export overlaps with the first one
    second = [{"track": [lfm(NOW + 50, "B", "Two", "t3"), lfm(NOW, "A", "One", "t1")], "@attr": {}}]
    p = write(folder, "export-2.json", second)
    os.utime(p, (NOW, NOW))
    idx = history.load_index(folder)
    assert idx.count == 3 and len(idx.albums) == 2
    assert idx.span() == (NOW - 10, NOW + 50)

    info = history.collections(tmp_path)
    assert info[0]["name"] == "lastfm" and info[0]["plays"] == 3
    assert info[0]["files"] == ["export-1.json", "export-2.json"]


def test_time_range():
    assert history.time_range("7day", None, None, now=NOW) == (NOW - 7 * DAY, 2**62)
    assert history.time_range("overall", None, None)[0] == 0
    start, end = history.time_range("7day", date(2010, 1, 1), date(2012, 12, 31))
    assert start == 1262304000 and end == 1356998399  # dates win over the period
    with pytest.raises(SourceError):
        history.time_range("forever", None, None)


class FakeLookups:
    def __init__(self, answers):
        self.answers, self.asked, self.saved = answers, [], False

    def get(self, session, artist, track):
        self.asked.append(track)
        return self.answers.get(track)

    def save(self):
        self.saved = True


def test_top_albums_counts_and_matches_tracks():
    idx = history.Index(
        albums=[["A", "One", "img1"], ["B", "Two", None]],
        plays=[[NOW, 0]] * 5 + [[NOW, 1]] * 3 + [[NOW - 400 * DAY, 1]] * 10,
        tracks=[["B", "loose"], ["C", "single"], ["D", "once"]],
        track_plays=[[NOW, 0]] * 4 + [[NOW, 1]] * 2 + [[NOW, 2]],
    )
    lookups = FakeLookups({"loose": ["B", "Two", "img2"], "single": ["C", "Single", "img3"]})
    top = history.top_albums(idx, NOW - 30 * DAY, NOW, 10, session=object(), lookups=lookups)
    assert [(e.album, e.playcount, e.image_url) for e in top] == [
        ("Two", 7, "img2"), ("One", 5, "img1"), ("Single", 2, "img3")]
    assert "once" not in lookups.asked and lookups.saved  # played once: not worth a search

    all_time = history.top_albums(idx, 0, 2**62, 1)
    assert [(e.album, e.playcount) for e in all_time] == [("Two", 13)]


def test_fetch_errors(tmp_path):
    with pytest.raises(SourceError, match="no history folder"):
        history.fetch(None, tmp_path, "nope", "overall", 10)
    (tmp_path / "empty").mkdir()
    with pytest.raises(SourceError, match="no export files"):
        history.fetch(None, tmp_path, "empty", "overall", 10)
    write(tmp_path / "old", "x.json", [{"track": [lfm(1000, "A", "B", "c")], "@attr": {}}])
    with pytest.raises(SourceError, match="no plays"):
        history.fetch(None, tmp_path, "old", "7day", 10)
