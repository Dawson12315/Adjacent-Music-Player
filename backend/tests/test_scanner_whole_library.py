"""What a scan of a whole, well-tagged library of 50,000 songs showed up
(27 Dec 2026), and the rules that came of it.

Four faults, none of them about one library:

* a record whose songs are all by one artist was filed under "Various
  Artists" because a tag said "VA" or one song carried a compilation flag;
* "(Instrumental)" and its like were taken off titles, leaving a song and
  its instrumental under one name;
* the scanner carried a list of artists and albums to show under another
  name, written by hand for one library and applied to all of them;
* two songs of one album could share a place: tags that clash, tags that
  name a record's sides, two releases under one name, discs in folders
  named after their medium.

Every artist and album here carries a name no other test uses: the passes
that run after a scan look at the whole library.
"""

import json
import os
import shutil
from pathlib import Path

import pytest

from scanner_corpus import T, write_tags
from tests.conftest import SETUP_TOKEN

from app.services.filename_metadata import disc_folder_number, is_disc_folder
from app.services.metadata import parse_position, parse_side
from app.services.metadata_normalizer import (
    normalize_album,
    normalize_artist_list,
    normalize_artist_name,
    normalize_primary_artist,
    normalize_title,
)

FIXTURES = Path(__file__).parent / "fixtures" / "audio"


@pytest.fixture()
def admin(client):
    client.post(
        "/api/auth/setup-admin",
        json={"setup_token": SETUP_TOKEN, "username": "admin", "password": "test-password-1"},
    )
    login = client.post("/api/auth/login", json={"username": "admin", "password": "test-password-1"})
    assert login.status_code == 200
    return client


def _put(path: Path, tags: dict | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(FIXTURES / f"untagged{path.suffix.lower()}", path)
    if tags:
        # A tag is text, whatever it counts.
        tags = {key: str(value) if key in ("track", "disc", "date") and value is not None else value for key, value in tags.items()}
    write_tags(path, tags, "")
    return path


def _scan(library, monkeypatch, **options):
    from app.services import scanner

    monkeypatch.setattr(scanner, "start_musicbrainz_backfill_background", lambda: False)
    return scanner.scan_directory(str(library), limit=1000, **options)


def _rows(db_session_factory, library) -> dict:
    """path under the library -> a plain copy of its row."""
    from app.models.track import Track
    from app.models.track_artist import TrackArtist

    db = db_session_factory()
    try:
        rows = {}
        for track in db.query(Track).filter(Track.file_path.like(f"{library}%")).all():
            credits = [
                credit.artist_name
                for credit in db.query(TrackArtist).filter(TrackArtist.track_id == track.id).order_by(TrackArtist.position)
            ]
            rows[os.path.relpath(track.file_path, library)] = {
                "id": track.id,
                "title": track.title,
                "artist": track.artist,
                "album": track.album,
                "album_artist": track.album_artist,
                "track_number": track.track_number,
                "disc_number": track.disc_number,
                "year": track.year,
                "record": json.loads(track.scan_record) if track.scan_record else None,
                "credits": credits,
            }
        return rows
    finally:
        db.close()


def _old_row(db_session_factory, path: Path, title, artist, album=None, track_number=0, raw=(None, None, None), album_artist=None):
    """A row exactly as a build from before scan records left it."""
    from app.models.track import Track
    from app.models.track_artist import TrackArtist

    db = db_session_factory()
    try:
        stat = path.stat()
        track = Track(
            title=title, artist=artist, album=album, track_number=track_number, album_artist=album_artist,
            raw_title=raw[0], raw_artist=raw[1], raw_album=raw[2],
            file_path=str(path), file_size=stat.st_size, file_mtime_ns=stat.st_mtime_ns,
        )
        db.add(track)
        db.flush()
        if artist:
            db.add(TrackArtist(track_id=track.id, artist_name=artist, position=0))
        db.commit()
        return track.id
    finally:
        db.close()


def _edit(db_session_factory, track_id: int, **values):
    """What PUT /tracks/{id} leaves behind: the row changed, the scan record not."""
    from app.models.track import Track

    db = db_session_factory()
    try:
        track = db.query(Track).filter(Track.id == track_id).one()
        for name, value in values.items():
            setattr(track, name, value)
        db.commit()
    finally:
        db.close()


def _owner(row: dict) -> str:
    """The artist a row's record is filed under."""
    return row["album_artist"] or row["artist"]


def _places(rows: dict, album: str) -> list:
    return sorted((row["disc_number"] or 1, row["track_number"]) for row in rows.values() if row["album"] == album)


# --- A record by one artist is that artist's ------------------------------------


def _record(folder: Path, album: str, songs: list, **shared):
    """Files "NN - Title.flac" in `folder`: each song (title, artist) or
    (title, artist, own tags)."""
    for number, song in enumerate(songs, start=1):
        title, artist = song[0], song[1]
        own = song[2] if len(song) > 2 else {}
        tags = {"title": title, "artist": artist, "album": album, "track": number, **shared, **own}
        _put(folder / f"{number:02d} - {title}.flac", T(**tags))


def test_a_record_by_one_artist_is_theirs_whatever_calls_it_a_compilation(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    songs = [(f"Ferry Song {n}", "Ottoline Reyes") for n in range(1, 6)]
    # The album-artist tag says "VA".
    _record(library / "Ottoline Reyes" / "Tidewater Hymnal (2014)", "Tidewater Hymnal", songs, albumartist="VA")
    # Every song carries the compilation flag.
    _record(library / "Ottoline Reyes" / "Quarry Lights (2016)", "Quarry Lights", songs, compilation=True)
    # One song of the six carries it.
    one_flag = [(f"Lantern Song {n}", "Ottoline Reyes", {"compilation": n == 4}) for n in range(1, 7)]
    _record(library / "Ottoline Reyes" / "Saltmarsh Almanac (2018)", "Saltmarsh Almanac", one_flag)

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert len(rows) == 16
    assert {(_owner(row), row["album_artist"]) for row in rows.values()} == {("Ottoline Reyes", "")}
    noted = {row["record"]["album_artist"][0] for row in rows.values() if row["album"] == "Tidewater Hymnal"}
    assert noted == {"one artist"}

    # Reading every file again decides the same.
    again = _scan(library, monkeypatch, reread=True)
    assert again["reread"] == 16
    assert {_owner(row) for row in _rows(db_session_factory, library).values()} == {"Ottoline Reyes"}
    # And a scan with nothing new changes nothing.
    assert _scan(library, monkeypatch)["regrouped"] == 0


def test_a_real_compilation_stays_one(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    many = [("Low Road", "Ines Varga"), ("High Road", "Tobin Achterberg"), ("No Road", "Mirela Stanek"), ("Back Road", "Ines Varga")]
    _record(library / "Compilations" / "Harbour Radio Presents (2009)", "Harbour Radio Presents", many, albumartist="Various Artists")
    # Two songs kept out of a long compilation, both by one artist: tracks
    # 7 and 23 say nothing about the other twenty-one.
    picked = library / "Compilations" / "Northern Lines Sampler (2011)"
    for number, title in ((7, "Slow Train"), (23, "Fast Train")):
        _put(picked / f"{number:02d} - {title}.flac", T(title=title, artist="Ines Varga", album="Northern Lines Sampler", albumartist="Various Artists", track=number))
    # One song of a compilation, alone in its folder.
    _put(library / "Compilations" / "Coastal Mix (2012)" / "04 - Driftwood.flac", T(title="Driftwood", artist="Mirela Stanek", album="Coastal Mix", albumartist="VA", track=4))

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert {_owner(row) for row in rows.values()} == {"Various Artists"}


def test_a_flag_on_one_song_does_not_move_a_record_that_is_mostly_one_artists(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    songs = [(f"Weir Song {n}", "Pascoe Ferreira") for n in range(1, 6)] + [("Weir Song 6", "Lucinda Maroney", {"compilation": True})]
    _record(library / "Pascoe Ferreira" / "Millrace (2003)", "Millrace", songs)

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert {_owner(row) for row in rows.values()} == {"Pascoe Ferreira"}
    # The guest's song is still theirs, on Pascoe Ferreira's record.
    guest = rows[os.path.join("Pascoe Ferreira", "Millrace (2003)", "06 - Weir Song 6.flac")]
    assert (guest["artist"], guest["album_artist"]) == ("Lucinda Maroney", "Pascoe Ferreira")


def test_various_artists_set_by_hand_stays(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    songs = [(f"Kiln Song {n}", "Anselm Okafor") for n in range(1, 5)]
    _record(library / "Anselm Okafor" / "Brickfield (1997)", "Brickfield", songs)
    _scan(library, monkeypatch)
    for row in _rows(db_session_factory, library).values():
        _edit(db_session_factory, row["id"], album_artist="Various Artists")

    _scan(library, monkeypatch, reread=True)
    assert {_owner(row) for row in _rows(db_session_factory, library).values()} == {"Various Artists"}


# --- A title keeps what tells two songs apart -----------------------------------


def test_a_title_keeps_its_version_and_gives_up_only_its_guest():
    assert normalize_title("Undertow (Instrumental)") == "Undertow (Instrumental)"
    assert normalize_title("Undertow [A Capella]") == "Undertow [A Capella]"
    assert normalize_title("Undertow (Live Version)") == "Undertow (Live Version)"
    assert normalize_title("Undertow (feat. Someone) (Instrumental)") == "Undertow (Instrumental)"
    assert normalize_title("Undertow feat. Someone") == "Undertow"


def test_a_song_and_its_instrumental_are_two_titles(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    folder = library / "Marguerite Oyelaran" / "Coldwater Sessions (2020)"
    for number, title in enumerate(("Undertow", "Breakwater", "Undertow (Instrumental)", "Breakwater (Instrumental)"), start=1):
        _put(folder / f"{number:02d} - {title}.flac", T(title=title, artist="Marguerite Oyelaran", album="Coldwater Sessions", track=number))

    _scan(library, monkeypatch)
    titles = sorted(row["title"] for row in _rows(db_session_factory, library).values())
    assert titles == ["Breakwater", "Breakwater (Instrumental)", "Undertow", "Undertow (Instrumental)"]


def test_a_title_an_older_build_cut_short_comes_back_on_a_reread(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    folder = library / "Leopold Nwosu" / "Signal Fires (2015)"
    cut = _put(folder / "02 - Embers (Instrumental).flac", T(title="Embers (Instrumental)", artist="Leopold Nwosu", album="Signal Fires", track=2))
    typed = _put(folder / "03 - Ashes.flac", T(title="Ashes (Instrumental)", artist="Leopold Nwosu", album="Signal Fires", track=3))
    _old_row(db_session_factory, cut, "Embers", "Leopold Nwosu", "Signal Fires", 2, raw=("Embers (Instrumental)", "Leopold Nwosu", "Signal Fires"))
    # This one someone retitled by hand.
    _old_row(db_session_factory, typed, "Ashes, Quietly", "Leopold Nwosu", "Signal Fires", 3, raw=("Ashes (Instrumental)", "Leopold Nwosu", "Signal Fires"))

    # The first scan after the update renames nothing.
    assert _scan(library, monkeypatch)["topped_up"] == 2
    rows = _rows(db_session_factory, library)
    assert sorted(row["title"] for row in rows.values()) == ["Ashes, Quietly", "Embers"]

    _scan(library, monkeypatch, reread=True)
    rows = _rows(db_session_factory, library)
    assert sorted(row["title"] for row in rows.values()) == ["Ashes, Quietly", "Embers (Instrumental)"]


# --- A name is shown as the file gives it ---------------------------------------


def test_no_artist_or_album_is_shown_under_another_name():
    # Each of these was on the list older builds carried.
    assert normalize_primary_artist("The Rolling Stones") == "The Rolling Stones"
    assert normalize_artist_name("Ke$ha") == "Ke$ha"
    assert normalize_artist_name("Bring Me The Horizon") == "Bring Me The Horizon"
    assert normalize_album("Recess") == "Recess"
    assert normalize_album("BULLY") == "BULLY"
    # What still happens is not about any one name: a name a file's name
    # cannot spell is the known name again, an all-lower-case name gets
    # capitals unless the act writes itself small.
    assert normalize_artist_name("AC_DC") == "AC/DC"
    assert normalize_artist_list("ACDC") == ["AC/DC"]
    assert normalize_artist_name("marlow finch") == "Marlow Finch"
    assert normalize_artist_name("blackbear") == "blackbear"


def _older_library(tmp_path, db_session_factory, artist=("The Bee Gees", "Bee Gees"), album=("Recess", "recess")):
    """Two albums as a build from before 27 Dec 2026 left them: the artist
    and one album shown under the names its list gave them (`artist` and
    `album`: as the files give it, as that build showed it), and one artist
    given capitals the act does not use."""
    library = tmp_path / "library"
    bee = library / artist[1] / "Lamplight Years (1974)"
    for number in (1, 2, 3):
        path = _put(bee / f"{number:02d} - Lamp {number}.flac", T(title=f"Lamp {number}", artist=artist[0], album="Lamplight Years", track=number))
        _old_row(db_session_factory, path, f"Lamp {number}", artist[1], "Lamplight Years", number, raw=(f"Lamp {number}", artist[0], "Lamplight Years"))
    small = library / "Corvin Aldaine" / f"{album[0]} (2019)"
    path = _put(small / "01 - Bell.flac", T(title="Bell", artist="Corvin Aldaine", album=album[0], track=1))
    _old_row(db_session_factory, path, "Bell", "Corvin Aldaine", album[1], 1, raw=("Bell", "Corvin Aldaine", album[0]))
    lower = library / "blackbear" / "Night Bus (2021)"
    path = _put(lower / "01 - Stop.flac", T(title="Stop", artist="blackbear", album="Night Bus", track=1))
    _old_row(db_session_factory, path, "Stop", "Blackbear", "Night Bus", 1, raw=("Stop", "blackbear", "Night Bus"))
    return library


def test_a_library_keeps_the_names_an_older_build_gave_it(tmp_path, monkeypatch, db_session_factory):
    library = _older_library(tmp_path, db_session_factory)

    # The update: nothing is renamed, and the names the old list gave are
    # marked as kept, with what the files say beside them.
    assert _scan(library, monkeypatch)["topped_up"] == 5
    rows = _rows(db_session_factory, library)
    lamp = rows[os.path.join("Bee Gees", "Lamplight Years (1974)", "01 - Lamp 1.flac")]
    assert (lamp["artist"], lamp["credits"]) == ("Bee Gees", ["Bee Gees"])
    assert lamp["record"]["artist"][:2] == ["renamed", "Bee Gees"]
    assert lamp["record"]["artist"][2]["was"] == ["tag", "The Bee Gees"]
    bell = rows[os.path.join("Corvin Aldaine", "Recess (2019)", "01 - Bell.flac")]
    assert bell["album"] == "recess" and bell["record"]["album"][:2] == ["renamed", "recess"]

    # Reading every file again keeps them too; the capitals an old rule
    # gave an act that writes itself small were never anyone's choice.
    _scan(library, monkeypatch, reread=True)
    rows = _rows(db_session_factory, library)
    assert {row["artist"] for row in rows.values()} == {"Bee Gees", "Corvin Aldaine", "blackbear"}
    assert rows[os.path.join("Corvin Aldaine", "Recess (2019)", "01 - Bell.flac")]["album"] == "recess"

    # An album added later joins the artist as the library shows them.
    later = library / "Bee Gees" / "Harbour Years (1979)"
    _put(later / "01 - Quay.flac", T(title="Quay", artist="The Bee Gees", album="Harbour Years", track=1))
    assert _scan(library, monkeypatch)["added"] == 1
    quay = _rows(db_session_factory, library)[os.path.join("Bee Gees", "Harbour Years (1979)", "01 - Quay.flac")]
    assert (quay["artist"], quay["credits"]) == ("Bee Gees", ["Bee Gees"])


def test_a_record_stays_with_its_artist_under_the_name_the_library_keeps(admin, tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # As an older build left it: the artist under the name its list gave,
    # and no artist stored for the record, which was the same act's.
    album = library / "Red Hot Chili Peppers" / "Saltmarsh Years (1991)"
    for number in (1, 2):
        path = _put(album / f"{number:02d} - Reed {number}.flac", T(title=f"Reed {number}", artist="The Red Hot Chili Peppers", album="Saltmarsh Years", albumartist="The Red Hot Chili Peppers", track=number))
        _old_row(db_session_factory, path, f"Reed {number}", "Red Hot Chili Peppers", "Saltmarsh Years", number, raw=(f"Reed {number}", "The Red Hot Chili Peppers", "Saltmarsh Years"))
    # A song of that record by someone else: the record's artist was stored,
    # under the list's name.
    path = _put(album / "03 - Sedge.flac", T(title="Sedge", artist="Petronella Vasquez", album="Saltmarsh Years", albumartist="The Red Hot Chili Peppers", track=3))
    _old_row(db_session_factory, path, "Sedge", "Petronella Vasquez", "Saltmarsh Years", 3, raw=("Sedge", "Petronella Vasquez", "Saltmarsh Years"), album_artist="Red Hot Chili Peppers")
    # And one whose record artist that build did not take at all.
    path = _put(album / "04 - Rush.flac", T(title="Rush", artist="Petronella Vasquez", album="Saltmarsh Years", albumartist="The Red Hot Chili Peppers", track=4))
    _old_row(db_session_factory, path, "Rush", "Petronella Vasquez", "Saltmarsh Years", 4, raw=("Rush", "Petronella Vasquez", "Saltmarsh Years"))

    def owners():
        return {_owner(row) for row in _rows(db_session_factory, library).values()}

    # The update, and then every file read again: one artist, one name.
    _scan(library, monkeypatch)
    assert owners() == {"Red Hot Chili Peppers"}
    _scan(library, monkeypatch, reread=True)
    assert owners() == {"Red Hot Chili Peppers"}
    rows = _rows(db_session_factory, library)
    assert rows[os.path.join("Red Hot Chili Peppers", "Saltmarsh Years (1991)", "03 - Sedge.flac")]["artist"] == "Petronella Vasquez"

    # A record added later joins them, and is listed with the rest.
    later = library / "Red Hot Chili Peppers" / "Tidewrack (1995)"
    _put(later / "01 - Kelp.flac", T(title="Kelp", artist="The Red Hot Chili Peppers", album="Tidewrack", albumartist="The Red Hot Chili Peppers", track=1))
    _scan(library, monkeypatch)
    assert owners() == {"Red Hot Chili Peppers"}
    _scan(library, monkeypatch, reread=True)
    assert owners() == {"Red Hot Chili Peppers"}
    names = {(name["field"], name["shown"], name["in_files"]): name["tracks"] for name in admin.get("/api/scan/kept-names").json()["names"]}
    assert names[("artist", "Red Hot Chili Peppers", "The Red Hot Chili Peppers")] == 5

    # Put back, all of it is as the files say, and stays so.
    back = admin.post("/api/scan/kept-names/put-back", json={"names": [{"field": "artist", "shown": "Red Hot Chili Peppers", "in_files": "The Red Hot Chili Peppers"}]})
    assert back.json() == {"changed": 5}
    assert owners() == {"The Red Hot Chili Peppers"}
    _scan(library, monkeypatch, reread=True)
    assert owners() == {"The Red Hot Chili Peppers"}
    rows = _rows(db_session_factory, library)
    kelp = rows[os.path.join("Red Hot Chili Peppers", "Tidewrack (1995)", "01 - Kelp.flac")]
    assert (kelp["artist"], kelp["credits"], kelp["album_artist"]) == ("The Red Hot Chili Peppers", ["The Red Hot Chili Peppers"], "The Red Hot Chili Peppers")


def test_a_new_library_never_sees_those_names(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    _put(library / "The Eagles" / "Lantern Years (1975)" / "01 - Wick.flac", T(title="Wick", artist="The Eagles", album="Lantern Years", track=1))
    _put(library / "Corvin Aldaine" / "Whatever (2020)" / "01 - Shrug.flac", T(title="Shrug", artist="Corvin Aldaine", album="Whatever", track=1))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert {(row["artist"], row["album"]) for row in rows.values()} == {("The Eagles", "Lantern Years"), ("Corvin Aldaine", "Whatever")}
    assert all(row["record"]["artist"][0] == "tag" for row in rows.values())


def test_kept_names_are_listed_and_put_back(admin, tmp_path, monkeypatch, db_session_factory):
    library = _older_library(tmp_path, db_session_factory, ("The Black Eyed Peas", "Black Eyed Peas"), ("Willow", "willow"))
    _scan(library, monkeypatch)

    listed = admin.get("/api/scan/kept-names")
    assert listed.status_code == 200 and listed.headers["cache-control"] == "no-store"
    names = {(name["field"], name["shown"], name["in_files"]): name["tracks"] for name in listed.json()["names"]}
    assert names[("artist", "Black Eyed Peas", "The Black Eyed Peas")] == 3
    assert names[("album", "willow", "Willow")] == 1
    # Capitals were never on the list.
    assert not any(shown == "Blackbear" for _, shown, _ in names)

    assert admin.post("/api/scan/kept-names/put-back", json={}).status_code == 400
    back = admin.post("/api/scan/kept-names/put-back", json={"names": [{"field": "artist", "shown": "Black Eyed Peas", "in_files": "The Black Eyed Peas"}]})
    assert back.status_code == 200 and back.json() == {"changed": 3}

    rows = _rows(db_session_factory, library)
    lamp = rows[os.path.join("Black Eyed Peas", "Lamplight Years (1974)", "02 - Lamp 2.flac")]
    assert (lamp["artist"], lamp["credits"], lamp["record"]["artist"]) == ("The Black Eyed Peas", ["The Black Eyed Peas"], ["tag", "The Black Eyed Peas"])
    # The album was not asked for, and is kept.
    assert rows[os.path.join("Corvin Aldaine", "Willow (2019)", "01 - Bell.flac")]["album"] == "willow"
    left = {(name["field"], name["shown"]) for name in admin.get("/api/scan/kept-names").json()["names"]}
    assert ("artist", "Black Eyed Peas") not in left and ("album", "willow") in left

    # Put back, a name is the file's: a re-read leaves it, and so does the
    # rest going back.
    _scan(library, monkeypatch, reread=True)
    assert admin.post("/api/scan/kept-names/put-back", json={"all": True}).json()["changed"] >= 1
    rows = _rows(db_session_factory, library)
    assert rows[os.path.join("Corvin Aldaine", "Willow (2019)", "01 - Bell.flac")]["album"] == "Willow"
    assert rows[os.path.join("Black Eyed Peas", "Lamplight Years (1974)", "02 - Lamp 2.flac")]["artist"] == "The Black Eyed Peas"


def test_kept_names_are_the_admins(admin):
    client = admin
    health = client.get("/api/health").json()
    assert health["api_version"] >= 29 and "scan-kept-names" in health["capabilities"]
    client.post("/api/auth/logout")
    try:
        assert client.get("/api/scan/kept-names").status_code in (401, 403)
        assert client.post("/api/scan/kept-names/put-back", json={"all": True}).status_code in (401, 403)
    finally:
        client.post("/api/auth/login", json={"username": "admin", "password": "test-password-1"})


# --- Every song has a place of its own ------------------------------------------


def test_a_side_is_not_a_track_number():
    assert [parse_side(text) for text in ("A1", "b02", "C-3", "B 2", "A", "AA", "AA2")] == ["A1", "B2", "C3", "B2", "A", "AA", "AA2"]
    # A number, a number of a total, and what is neither.
    assert [parse_side(text) for text in ("7", "7/12", "07", "CD1", "1A", "", None, 3)] == [None] * 8
    assert parse_position("7/12") == 7


def test_a_record_tagged_by_its_sides_is_counted_through(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # The names carry the running number: it is the place.
    named = library / "Isolde Marchetti" / "Greenwater (1971)"
    for number, (side, title) in enumerate((("A1", "Reed"), ("A2", "Rush"), ("B1", "Sedge"), ("B2", "Willow")), start=1):
        _put(named / f"{number:02d} - {title}.flac", T(title=title, artist="Isolde Marchetti", album="Greenwater", track=side))
    # The names carry nothing: the sides are counted through, side by side.
    bare = library / "Isolde Marchetti" / "Blackwater (1973)"
    for side, title in (("B2", "Otter"), ("A1", "Heron"), ("B1", "Kingfisher"), ("A2", "Grebe"), ("A3", "Coot")):
        _put(bare / f"{title}.flac", T(title=title, artist="Isolde Marchetti", album="Blackwater", track=side))
    # A single's two sides.
    single = library / "Isolde Marchetti" / "Mill Pond (1972)"
    for side, title in (("A", "Mill Pond"), ("B", "Mill Race")):
        _put(single / f"{title}.flac", T(title=title, artist="Isolde Marchetti", album="Mill Pond", track=side))

    result = _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    by_title = {row["title"]: row["track_number"] for row in rows.values()}
    assert [by_title[title] for title in ("Reed", "Rush", "Sedge", "Willow")] == [1, 2, 3, 4]
    assert [by_title[title] for title in ("Heron", "Grebe", "Coot", "Kingfisher", "Otter")] == [1, 2, 3, 4, 5]
    assert (by_title["Mill Pond"], by_title["Mill Race"]) == (1, 2)
    assert result["placed"] == 2  # Blackwater's second side, moved behind its first

    # Settled: another scan and a re-read leave every place where it is.
    assert _scan(library, monkeypatch)["placed"] == 0
    _scan(library, monkeypatch, reread=True)
    again = {row["title"]: row["track_number"] for row in _rows(db_session_factory, library).values()}
    assert again == by_title


def test_where_tags_clash_the_numbers_in_the_names_are_the_order(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    clash = library / "Benedikt Halloran" / "Ropewalk (2006)"
    for number, tagged in ((1, 1), (2, 2), (3, 3), (4, 3), (5, 5)):
        _put(clash / f"{number:02d} - Strand {number}.flac", T(title=f"Strand {number}", artist="Benedikt Halloran", album="Ropewalk", track=tagged))
    # No clash: the tags stand, whatever the names count.
    calm = library / "Benedikt Halloran" / "Sailloft (2008)"
    for number in (1, 2, 3):
        _put(calm / f"{number + 10:02d} - Seam {number}.flac", T(title=f"Seam {number}", artist="Benedikt Halloran", album="Sailloft", track=number))

    result = _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert _places(rows, "Ropewalk") == [(1, 1), (1, 2), (1, 3), (1, 4), (1, 5)]
    assert rows[os.path.join("Benedikt Halloran", "Ropewalk (2006)", "04 - Strand 4.flac")]["record"]["track_number"] == ["filename", 4]
    assert _places(rows, "Sailloft") == [(1, 1), (1, 2), (1, 3)]
    assert result["placed"] == 1


def test_a_place_set_by_hand_is_not_moved(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    folder = library / "Rosalind Achebe" / "Chandlery (2012)"
    for number in (1, 2, 3):
        _put(folder / f"{number:02d} - Tallow {number}.flac", T(title=f"Tallow {number}", artist="Rosalind Achebe", album="Chandlery", track=number))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    # Someone moves the third song to the front, where the first already is.
    _edit(db_session_factory, rows[os.path.join("Rosalind Achebe", "Chandlery (2012)", "03 - Tallow 3.flac")]["id"], track_number=1)

    assert _scan(library, monkeypatch, reread=True)["placed"] == 0
    assert _places(_rows(db_session_factory, library), "Chandlery") == [(1, 1), (1, 1), (1, 2)]


def test_a_disc_folder_is_named_after_its_medium():
    for name, disc in (
        ("CD-R 01", 1), ("Shellac 02", 2), ("Hybrid SACD (CD layer) 01", 1), ("Hybrid SACD (SACD layer, 2 channels) 02", 2),
        ('12" Vinyl 02', 2), ('7" Shellac 1', 1), ("Digital Media 03", 3), ("DVD-Audio 02", 2), ("Blu-ray 1", 1),
        ("Cassette 01", 1), ("Reel-to-reel 01", 1), ("Compact Disc 2", 2),
    ):
        assert is_disc_folder(name) and disc_folder_number(name) == disc, name
    # What a record or a folder is called, with a number after it.
    for name in ("Other 01", "Live 2019", "Greatest Hits 2", "Abbey Road 12", "Session 01", "Tape 2", "Vinyl", "1989"):
        assert not is_disc_folder(name), name


def test_discs_in_folders_named_after_their_medium_are_one_record(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Thaddeus Okonkwo" / "Lighthouse Tapes (1988)"
    for disc, medium in ((1, "CD-R 01"), (2, "CD-R 02")):
        for number in (1, 2, 3):
            title = f"Beam {disc}-{number}"
            _put(album / medium / f"{number:02d} - {title}.flac", T(title=title, artist="Thaddeus Okonkwo", album="Lighthouse Tapes", track=number))
    # And the same with nothing in the tags at all.
    bare = library / "Thaddeus Okonkwo" / "Foghorn Tapes (1989)"
    for disc, medium in ((1, "Shellac 01"), (2, "Shellac 02")):
        for number in (1, 2):
            _put(bare / medium / f"{number:02d} - Horn {disc}-{number}.flac")

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert _places(rows, "Lighthouse Tapes") == [(1, 1), (1, 2), (1, 3), (2, 1), (2, 2), (2, 3)]
    assert _places(rows, "Foghorn Tapes") == [(1, 1), (1, 2), (2, 1), (2, 2)]
    assert {row["year"] for row in rows.values() if row["album"] == "Foghorn Tapes"} == {1989}


def test_where_every_disc_is_tagged_disc_one_the_folders_say_which_it_is(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # Each disc was tagged as a release of its own: "1" on all of them.
    box = library / "Evander Lindqvist" / "Tollhouse Box (1994)"
    for disc in (1, 2, 3):
        for number in (1, 2):
            title = f"Toll {disc}-{number}"
            _put(box / f"CD {disc:02d}" / f"{number:02d} - {title}.flac", T(title=title, artist="Evander Lindqvist", album="Tollhouse Box", track=number, disc=1))
    # Tags that agree with the folders, or that clash nowhere, are the tags'.
    calm = library / "Evander Lindqvist" / "Gatehouse Box (1996)"
    for disc in (1, 2):
        for number in (1, 2):
            title = f"Gate {disc}-{number}"
            _put(calm / f"CD {disc:02d}" / f"{number + (disc - 1) * 2:02d} - {title}.flac", T(title=title, artist="Evander Lindqvist", album="Gatehouse Box", track=number + (disc - 1) * 2, disc=1))

    # A song lying loose beside the disc folders has no place of its own
    # to be given; the discs are still told apart.
    loose = library / "Evander Lindqvist" / "Weighbridge Box (1999)"
    for disc in (1, 2):
        for number in (1, 2):
            title = f"Weigh {disc}-{number}"
            _put(loose / f"CD {disc:02d}" / f"{number:02d} - {title}.flac", T(title=title, artist="Evander Lindqvist", album="Weighbridge Box", track=number, disc=1))
    _put(loose / "01 - Weigh In.flac", T(title="Weigh In", artist="Evander Lindqvist", album="Weighbridge Box", track=1, disc=1))

    result = _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert _places(rows, "Tollhouse Box") == [(1, 1), (1, 2), (2, 1), (2, 2), (3, 1), (3, 2)]
    assert _places(rows, "Gatehouse Box") == [(1, 1), (1, 2), (1, 3), (1, 4)]
    assert _places(rows, "Weighbridge Box") == [(1, 1), (1, 1), (1, 2), (2, 1), (2, 2)]
    assert result["placed"] == 6
    # Settled, and decided the same when every file is read again.
    assert _scan(library, monkeypatch)["placed"] == 0
    _scan(library, monkeypatch, reread=True)
    assert _places(_rows(db_session_factory, library), "Tollhouse Box") == [(1, 1), (1, 2), (2, 1), (2, 2), (3, 1), (3, 2)]


# --- Two releases under one name -------------------------------------------------


def test_a_single_filed_beside_its_album_is_its_own_record(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    artist = library / "Henrietta Bjornstad"
    for number in range(1, 6):
        _put(artist / "Glass Harbour (2024)" / f"{number:02d} - Pane {number}.flac", T(title=f"Pane {number}", artist="Henrietta Bjornstad", album="Glass Harbour", track=number, date="2024"))
    # The single, in a folder of its own, tagged with the album it led to.
    _put(artist / "Night Ferry (2024)" / "01 - Pane 3.flac", T(title="Pane 3", artist="Henrietta Bjornstad", album="Glass Harbour", track=3, date="2024"))

    result = _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert result["separated"] == 1
    assert _places(rows, "Glass Harbour") == [(1, 1), (1, 2), (1, 3), (1, 4), (1, 5)]
    single = rows[os.path.join("Henrietta Bjornstad", "Night Ferry (2024)", "01 - Pane 3.flac")]
    assert (single["album"], single["record"]["album"]) == ("Night Ferry", ["release", "Night Ferry"])

    # Settled: nothing more to do, and a re-read decides the same.
    assert _scan(library, monkeypatch)["separated"] == 0
    _scan(library, monkeypatch, reread=True)
    rows = _rows(db_session_factory, library)
    assert rows[os.path.join("Henrietta Bjornstad", "Night Ferry (2024)", "01 - Pane 3.flac")]["album"] == "Night Ferry"
    assert _places(rows, "Glass Harbour") == [(1, 1), (1, 2), (1, 3), (1, 4), (1, 5)]


def test_a_single_beside_an_album_named_after_its_artist(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    artist = library / "Juniper Castellane"
    # The album carries the artist's name, so the artist's folder does too:
    # that does not make the folders in it the parts of one record.
    for number in range(1, 5):
        _put(artist / "Juniper Castellane (2010)" / f"{number:02d} - Leaf {number}.flac", T(title=f"Leaf {number}", artist="Juniper Castellane", album="Juniper Castellane", track=number, date="2010"))
    _put(artist / "Paper Boats (2010)" / "01 - Leaf 2.flac", T(title="Leaf 2", artist="Juniper Castellane", album="Juniper Castellane", track=2, date="2010"))
    for number in (1, 2):
        _put(artist / "Second Growth (2013)" / f"{number:02d} - Ring {number}.flac", T(title=f"Ring {number}", artist="Juniper Castellane", album="Second Growth", track=number, date="2013"))

    result = _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert result["separated"] == 1
    assert _places(rows, "Juniper Castellane") == [(1, 1), (1, 2), (1, 3), (1, 4)]
    assert rows[os.path.join("Juniper Castellane", "Paper Boats (2010)", "01 - Leaf 2.flac")]["album"] == "Paper Boats"


def test_two_records_of_one_name_years_apart_are_two_albums(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    artist = library / "Cornelius Adebayo"
    for number in range(1, 5):
        _put(artist / "Open Water (1998)" / f"{number:02d} - First {number}.flac", T(title=f"First {number}", artist="Cornelius Adebayo", album="Open Water", track=number, date="1998"))
    for number in range(1, 4):
        _put(artist / "Open Water (2011)" / f"{number:02d} - Second {number}.flac", T(title=f"Second {number}", artist="Cornelius Adebayo", album="Open Water", track=number, date="2011"))

    result = _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert result["separated"] == 3
    assert _places(rows, "Open Water") == [(1, 1), (1, 2), (1, 3), (1, 4)]
    assert _places(rows, "Open Water (2011)") == [(1, 1), (1, 2), (1, 3)]


def test_what_is_not_two_releases_stays_one_album(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # One record in two folders that claim different places.
    artist = library / "Wilhelmina Sarpong"
    for number in range(1, 4):
        _put(artist / "Long Reach (2001)" / f"{number:02d} - Mile {number}.flac", T(title=f"Mile {number}", artist="Wilhelmina Sarpong", album="Long Reach", track=number, date="2001"))
    for number in range(4, 6):
        _put(artist / "Long Reach, the rest (2001)" / f"{number:02d} - Mile {number}.flac", T(title=f"Mile {number}", artist="Wilhelmina Sarpong", album="Long Reach", track=number, date="2001"))
    # The parts of one record, in folders inside the record's own.
    parts = library / "Wilhelmina Sarpong" / "Wide Water (2004)"
    for part in ("Studio", "Stage"):
        for number in (1, 2):
            _put(parts / part / f"{number:02d} - {part} {number}.flac", T(title=f"{part} {number}", artist="Wilhelmina Sarpong", album="Wide Water", track=number, date="2004"))
    # A record someone named by hand keeps the name they gave it.
    other = library / "Wilhelmina Sarpong"
    for number in (1, 2):
        _put(other / "Short Reach (1995)" / f"{number:02d} - Yard {number}.flac", T(title=f"Yard {number}", artist="Wilhelmina Sarpong", album="Short Reach", track=number, date="1995"))
        _put(other / "Short Reach (2015)" / f"{number:02d} - Yard {number} again.flac", T(title=f"Yard {number} again", artist="Wilhelmina Sarpong", album="Reach Again", track=number, date="2015"))
    _scan(library, monkeypatch)
    for path, row in _rows(db_session_factory, library).items():
        if "Short Reach (2015)" in path:
            _edit(db_session_factory, row["id"], album="Short Reach")

    result = _scan(library, monkeypatch, reread=True)
    rows = _rows(db_session_factory, library)
    assert result["separated"] == 0
    assert _places(rows, "Long Reach") == [(1, 1), (1, 2), (1, 3), (1, 4), (1, 5)]
    assert len([row for row in rows.values() if row["album"] == "Wide Water"]) == 4
    assert len([row for row in rows.values() if row["album"] == "Short Reach"]) == 4
