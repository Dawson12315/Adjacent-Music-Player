"""What MusicBrainz may fill in for a file that does not say, and what it
may not (services/metadata_lookup.py).

Never the network: MusicBrainz here is a catalogue made up in the test.
"""

import json
import os
import shutil
from pathlib import Path

import pytest

from scanner_corpus import write_tags
from tests.conftest import SETUP_TOKEN

from app.services import metadata_lookup, musicbrainz
from app.services.metadata_lookup import fit, listing_of, loose
from app.services.track_resolution import is_placeholder_title

FIXTURES = Path(__file__).parent / "fixtures" / "audio"
VARIOUS = "89ad4ac3-39f7-470e-963a-56509c546377"


def _release(release_id, title, artist, discs, date="2004-03-01", first=None, various=False, status="Official"):
    """A release as MusicBrainz sends one. `discs` is a list of discs, each
    a list of (title, seconds) or (title, seconds, artist)."""
    credit = [{"name": artist, "joinphrase": "", "artist": {"id": VARIOUS if various else f"id-of-{artist}", "name": artist}}]
    media = []
    for position, disc in enumerate(discs, start=1):
        tracks = []
        for number, entry in enumerate(disc, start=1):
            name, seconds = entry[0], entry[1]
            by = entry[2] if len(entry) > 2 else artist
            tracks.append({
                "position": number,
                "number": str(number),
                "title": name,
                "length": None if seconds is None else int(seconds * 1000),
                "artist-credit": [{"name": by, "joinphrase": "", "artist": {"id": f"id-of-{by}", "name": by}}],
                "recording": {"id": f"rec-{release_id}-{position}-{number}", "title": name},
            })
        media.append({"position": position, "format": "CD", "track-count": len(tracks), "tracks": tracks})
    return {
        "id": release_id,
        "title": title,
        "status": status,
        "date": date,
        "artist-credit": credit,
        "release-group": {"id": f"group-{release_id}", "first-release-date": first or date},
        "track-count": sum(len(disc) for disc in discs),
        "media": media,
    }


class Catalogue:
    """A MusicBrainz that knows only what a test tells it."""

    def __init__(self):
        self.releases = []
        self.by_lengths = []
        self.recordings = []
        self.calls = []

    def search_releases(self, album, artist=None, track_count=None, limit=10):
        self.calls.append(("search_releases", album, artist, track_count))
        return [
            {key: value for key, value in release.items() if key != "media"}
            | {"media": [{"format": "CD", "track-count": medium["track-count"]} for medium in release["media"]]}
            for release in self.releases
            if loose(release["title"]) == loose(album)
        ]

    def release_with_tracks(self, release_id):
        self.calls.append(("release_with_tracks", release_id))
        return next((release for release in self.releases if release["id"] == release_id), None)

    def releases_by_lengths(self, lengths):
        self.calls.append(("releases_by_lengths", [round(length) for length in lengths]))
        return list(self.by_lengths)

    def search_recordings(self, title, artist, limit=5):
        self.calls.append(("search_recordings", title, artist))
        return [
            {"id": f"rec-{known_title}", "title": known_title, "artist-credit": [{"name": known_artist, "joinphrase": ""}]}
            for known_title, known_artist in self.recordings
            if loose(known_title) == loose(title) and loose(known_artist) == loose(artist)
        ]

    def recording_by_id(self, recording_id):
        self.calls.append(("recording_by_id", recording_id))
        return next(
            (
                {"id": recording_id, "title": known_title, "artist-credit": [{"name": known_artist, "joinphrase": ""}]}
                for known_title, known_artist in self.recordings
                if f"rec-{known_title}" == recording_id
            ),
            None,
        )

    def asked(self, name):
        return [call for call in self.calls if call[0] == name]


@pytest.fixture()
def catalogue(monkeypatch):
    made = Catalogue()
    for name in ("search_releases", "release_with_tracks", "releases_by_lengths", "search_recordings", "recording_by_id"):
        monkeypatch.setattr(musicbrainz, name, getattr(made, name))
    return made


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
    write_tags(path, tags, "")
    return path


def _scan(library, monkeypatch, **options):
    from app.services import scanner

    monkeypatch.setattr(scanner, "start_musicbrainz_backfill_background", lambda: False)
    return scanner.scan_directory(str(library), limit=1000, **options)


def _rows(db_session_factory, library) -> dict:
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
            rows[os.path.basename(track.file_path)] = {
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
                "checked": track.lookup_checked_at,
            }
        return rows
    finally:
        db.close()


def _lengths(db_session_factory, library, seconds: dict) -> None:
    """Give the rows the lengths real songs would have (every fixture file
    is the same fraction of a second long)."""
    from app.models.track import Track

    db = db_session_factory()
    try:
        for track in db.query(Track).filter(Track.file_path.like(f"{library}%")).all():
            name = os.path.basename(track.file_path)
            if name in seconds:
                track.duration_seconds = seconds[name]
        db.commit()
    finally:
        db.close()


def _look_up(db_session_factory, folder) -> dict:
    db = db_session_factory()
    try:
        return metadata_lookup.look_up_folder(db, str(folder), metadata_lookup.Spellings(db))
    finally:
        db.close()


SALT = [("First Light on the Weir", 201.0), ("Cinder Path", 187.4), ("Nine Tin Roofs", 244.9), ("The Long Portage", 312.2)]


def _unnamed_record(tmp_path, monkeypatch, db_session_factory, tags=None):
    """Harrow Lane's "Salt Almanac", ripped with no names for its songs."""
    library = tmp_path / "library"
    folder = library / "Harrow Lane" / "Salt Almanac"
    for number in range(1, 5):
        _put(folder / f"Track {number:02d}.mp3", (tags or {}).get(number))
    _scan(library, monkeypatch)
    _lengths(db_session_factory, library, {f"Track {n:02d}.mp3": SALT[n - 1][1] + 0.6 for n in range(1, 5)})
    return library, folder


# --- What a placeholder is ----------------------------------------------------


@pytest.mark.parametrize("title", ["Track 01", "track01", "01", "7", "AudioTrack 03", "Audio Track 12", "Titel 4", "Piste 02", "Untitled", "Unknown", "", None])
def test_a_rippers_name_for_a_song_is_no_title(title):
    assert is_placeholder_title(title)


@pytest.mark.parametrize("title", ["First Light on the Weir", "7 Years", "1979", "Track Record", "Song 2 Blues", "Untitled Hymn", "99 Problems", "Intro"])
def test_a_title_that_only_looks_like_one_is_a_title(title):
    assert not is_placeholder_title(title)


# --- A record known by its names ----------------------------------------------


def test_titles_the_files_do_not_give_come_from_the_record_the_folders_name(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory)
    before = _rows(db_session_factory, library)
    assert before["Track 01.mp3"]["title"] == "Track 01"
    assert (before["Track 01.mp3"]["artist"], before["Track 01.mp3"]["album"], before["Track 01.mp3"]["year"]) == ("Harrow Lane", "Salt Almanac", None)

    catalogue.releases = [_release("r-salt", "Salt Almanac", "Harrow Lane", [SALT], date="2009-06-01", first="2004-03-01")]
    result = _look_up(db_session_factory, folder)
    assert result == {"tracks_filled": 4, "fields_filled": 8}

    rows = _rows(db_session_factory, library)
    assert [rows[f"Track {n:02d}.mp3"]["title"] for n in range(1, 5)] == [name for name, _seconds in SALT]
    # The year the record first came out, not the year of this pressing.
    assert {row["year"] for row in rows.values()} == {2004}
    # What the folders said is as it was, and still the folders'.
    for row in rows.values():
        assert (row["artist"], row["album"]) == ("Harrow Lane", "Salt Almanac")
        assert row["record"]["album"][0] == "folder"
        assert row["checked"] is not None
    noted = rows["Track 02.mp3"]["record"]["title"]
    assert noted[:2] == ["lookup", "Cinder Path"]
    assert noted[2]["was"] == ["filename", "Track 02"] and noted[2]["from"] == "release/r-salt"
    # Asked by name and count, and one release fetched.
    assert catalogue.asked("search_releases") == [("search_releases", "Salt Almanac", "Harrow Lane", 4)]
    assert len(catalogue.asked("release_with_tracks")) == 1


def test_what_a_tag_says_is_never_changed(tmp_path, monkeypatch, db_session_factory, catalogue):
    tags = {2: {"title": "Cinder Path", "date": "1999"}, 3: {"title": "Nine Tin Roofs (Demo)", "date": "1987"}}
    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory, tags)
    catalogue.releases = [_release("r-salt", "Salt Almanac", "Harrow Lane", [SALT])]
    _look_up(db_session_factory, folder)

    rows = _rows(db_session_factory, library)
    assert rows["Track 02.mp3"]["year"] == 1999 and rows["Track 02.mp3"]["record"]["year"][0] == "tag"
    assert (rows["Track 03.mp3"]["title"], rows["Track 03.mp3"]["year"]) == ("Nine Tin Roofs (Demo)", 1987)
    assert rows["Track 03.mp3"]["record"]["title"][0] == "tag"
    # The files beside them, which say nothing, are filled.
    assert (rows["Track 01.mp3"]["title"], rows["Track 01.mp3"]["year"]) == ("First Light on the Weir", 2004)


def test_an_artist_the_files_name_differently_ends_the_match(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory, {3: {"albumartist": "Some Other Band"}})
    catalogue.releases = [_release("r-salt", "Salt Almanac", "Harrow Lane", [SALT])]
    assert _look_up(db_session_factory, folder)["fields_filled"] == 0


def test_what_a_person_typed_is_never_changed(tmp_path, monkeypatch, db_session_factory, catalogue):
    from app.models.track import Track

    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory)
    before = _rows(db_session_factory, library)
    db = db_session_factory()
    track = db.query(Track).filter(Track.id == before["Track 04.mp3"]["id"]).one()
    track.year = 1971
    db.commit()
    db.close()

    catalogue.releases = [_release("r-salt", "Salt Almanac", "Harrow Lane", [SALT])]
    _look_up(db_session_factory, folder)
    rows = _rows(db_session_factory, library)
    assert rows["Track 04.mp3"]["year"] == 1971
    assert rows["Track 04.mp3"]["title"] == "The Long Portage"


def test_a_title_the_release_does_not_have_ends_the_match(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory, {3: {"title": "Some Other Song"}})
    catalogue.releases = [_release("r-salt", "Salt Almanac", "Harrow Lane", [SALT])]
    assert _look_up(db_session_factory, folder) == {"tracks_filled": 0, "fields_filled": 0}
    assert _rows(db_session_factory, library)["Track 01.mp3"]["title"] == "Track 01"


@pytest.mark.parametrize(
    "tracks",
    [
        # One song four seconds out.
        [SALT[0], SALT[1], ("Nine Tin Roofs", 249.6), SALT[3]],
        # One song the release gives no length for.
        [SALT[0], SALT[1], ("Nine Tin Roofs", None), SALT[3]],
        # A song more.
        SALT + [("Hidden Song", 61.0)],
    ],
)
def test_a_release_that_is_nearly_the_record_is_not_the_record(tmp_path, monkeypatch, db_session_factory, catalogue, tracks):
    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory)
    catalogue.releases = [_release("r-near", "Salt Almanac", "Harrow Lane", [tracks])]
    assert _look_up(db_session_factory, folder)["fields_filled"] == 0
    assert {row["title"] for row in _rows(db_session_factory, library).values()} == {"Track 01", "Track 02", "Track 03", "Track 04"}


def test_a_record_of_the_same_name_by_someone_else_is_not_taken(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory)
    catalogue.releases = [_release("r-other", "Salt Almanac", "Quarry Bell", [SALT])]
    assert _look_up(db_session_factory, folder)["fields_filled"] == 0
    assert catalogue.asked("release_with_tracks") == []


def test_too_few_files_are_not_asked_about(tmp_path, monkeypatch, db_session_factory, catalogue):
    library = tmp_path / "library"
    folder = library / "Harrow Lane" / "Two Songs"
    _put(folder / "Track 01.mp3")
    _put(folder / "Track 02.mp3")
    _scan(library, monkeypatch)
    _look_up(db_session_factory, folder)
    assert catalogue.calls == []


def test_one_disc_of_a_set_is_matched_to_that_disc(tmp_path, monkeypatch, db_session_factory, catalogue):
    library = tmp_path / "library"
    folder = library / "Harrow Lane" / "The Ferry Years" / "CD2"
    for number in range(1, 4):
        _put(folder / f"Track {number:02d}.flac")
    _scan(library, monkeypatch)
    second = [("Ferry at Dusk", 150.0), ("Low Water", 171.0), ("The Mooring Song", 199.0)]
    _lengths(db_session_factory, library, {f"Track {n:02d}.flac": second[n - 1][1] for n in range(1, 4)})
    first = [("Ferry at Dawn", 140.0), ("High Water", 161.0), ("Gangway", 189.0), ("Rope", 99.0)]
    catalogue.releases = [_release("r-ferry", "The Ferry Years", "Harrow Lane", [first, second], first="1996-01-01")]
    _look_up(db_session_factory, folder)
    rows = _rows(db_session_factory, library)
    assert [rows[f"Track {n:02d}.flac"]["title"] for n in range(1, 4)] == ["Ferry at Dusk", "Low Water", "The Mooring Song"]
    assert {row["disc_number"] for row in rows.values()} == {2}
    assert {row["year"] for row in rows.values()} == {1996}


# --- A disc known only by how long its songs are --------------------------------


TIDE = [("Slack Tide", 181.0), ("Kelp", 203.5), ("Breakwater", 240.2), ("Gull Parliament", 95.0), ("Spring Flood", 301.7), ("Neap", 222.2)]


def _unnamed_disc(tmp_path, monkeypatch, db_session_factory, folder_name=None):
    library = tmp_path / "library"
    folder = library / folder_name if folder_name else library
    for number in range(1, 7):
        _put(folder / f"Track {number:02d}.mp3")
    _scan(library, monkeypatch)
    _lengths(db_session_factory, library, {f"Track {n:02d}.mp3": TIDE[n - 1][1] - 0.8 for n in range(1, 7)})
    return library, folder


def test_a_disc_with_no_names_at_all_is_found_by_its_lengths(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_disc(tmp_path, monkeypatch, db_session_factory)
    before = _rows(db_session_factory, library)["Track 03.mp3"]
    assert (before["artist"], before["album"]) == (None, None)

    catalogue.by_lengths = [
        _release("r-tide-uk", "Tidewrack", "Marsh Lamp", [TIDE], date="2011-05-02", first="2011-05-02"),
        _release("r-tide-us", "Tidewrack", "Marsh Lamp", [TIDE], date="2012-02-14", first="2011-05-02"),
    ]
    _look_up(db_session_factory, folder)
    rows = _rows(db_session_factory, library)
    row = rows["Track 03.mp3"]
    assert (row["title"], row["artist"], row["album"], row["year"]) == ("Breakwater", "Marsh Lamp", "Tidewrack", 2011)
    # One artist's record needs no album artist beside the artist.
    assert not row["album_artist"]
    assert row["credits"] == ["Marsh Lamp"]
    assert row["record"]["artist"][2]["from"] == "release/r-tide-uk"
    # Only the lengths went out: no name, because there was none.
    assert catalogue.asked("search_releases") == []
    assert catalogue.asked("releases_by_lengths") == [("releases_by_lengths", [180, 203, 239, 94, 301, 221])]


def test_discs_of_the_same_lengths_that_are_different_records_fill_nothing(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_disc(tmp_path, monkeypatch, db_session_factory)
    catalogue.by_lengths = [
        _release("r-tide", "Tidewrack", "Marsh Lamp", [TIDE]),
        _release("r-else", "Something Else Entirely", "Quarry Bell", [[(f"Song {n}", seconds) for n, (_name, seconds) in enumerate(TIDE, 1)]]),
    ]
    assert _look_up(db_session_factory, folder)["fields_filled"] == 0
    assert _rows(db_session_factory, library)["Track 01.mp3"]["artist"] is None


def test_a_box_set_that_holds_the_disc_does_not_stop_the_record_being_named(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_disc(tmp_path, monkeypatch, db_session_factory)
    other = [(f"Earlier Song {n}", 200.0 + n) for n in range(1, 9)]
    catalogue.by_lengths = [
        _release("r-box", "The Marsh Lamp Box", "Marsh Lamp", [other, TIDE], date="2019-11-01", first="2019-11-01"),
        _release("r-tide", "Tidewrack", "Marsh Lamp", [TIDE], date="2011-05-02", first="2011-05-02"),
    ]
    _look_up(db_session_factory, folder)
    row = _rows(db_session_factory, library)["Track 03.mp3"]
    # The record these six files are the whole of, not the box it was sold in again.
    assert (row["title"], row["artist"], row["album"], row["year"]) == ("Breakwater", "Marsh Lamp", "Tidewrack", 2011)
    assert row["record"]["album"][2]["from"] == "release/r-tide"


def test_a_disc_found_only_in_sets_of_different_names_gets_its_songs_and_no_record_name(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_disc(tmp_path, monkeypatch, db_session_factory)
    other = [(f"Earlier Song {n}", 200.0 + n) for n in range(1, 9)]
    catalogue.by_lengths = [
        _release("r-box", "The Marsh Lamp Box", "Marsh Lamp", [other, TIDE], date="2019-11-01", first="2019-11-01"),
        _release("r-set", "Two Albums", "Marsh Lamp", [TIDE, other], date="2021-03-01", first="2021-03-01"),
    ]
    _look_up(db_session_factory, folder)
    row = _rows(db_session_factory, library)["Track 03.mp3"]
    assert (row["title"], row["artist"]) == ("Breakwater", "Marsh Lamp")
    # Which set it came from is not something the lengths can say.
    assert (row["album"], row["year"]) == (None, None)


def test_pressings_that_differ_on_one_song_leave_that_song_alone(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_disc(tmp_path, monkeypatch, db_session_factory)
    other = list(TIDE)
    other[3] = ("Gull Parliament (Reprise)", 95.0)
    catalogue.by_lengths = [_release("r-a", "Tidewrack", "Marsh Lamp", [TIDE]), _release("r-b", "Tidewrack", "Marsh Lamp", [other], date="2015-01-01")]
    _look_up(db_session_factory, folder)
    rows = _rows(db_session_factory, library)
    assert rows["Track 04.mp3"]["title"] == "Track 04"
    assert rows["Track 04.mp3"]["artist"] == "Marsh Lamp"
    assert rows["Track 05.mp3"]["title"] == "Spring Flood"


def test_a_folder_name_that_finds_nothing_falls_back_to_the_lengths(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_disc(tmp_path, monkeypatch, db_session_factory, "rip of the blue disc")
    assert _rows(db_session_factory, library)["Track 01.mp3"]["album"] == "rip of the blue disc"
    catalogue.by_lengths = [_release("r-tide", "Tidewrack", "Marsh Lamp", [TIDE])]
    _look_up(db_session_factory, folder)
    row = _rows(db_session_factory, library)["Track 02.mp3"]
    # The songs and the artist are filled; the album the folder gave stays.
    assert (row["title"], row["artist"], row["album"]) == ("Kelp", "Marsh Lamp", "rip of the blue disc")
    assert len(catalogue.asked("search_releases")) == 1


def test_loose_songs_are_not_sent_as_if_they_were_a_disc(tmp_path, monkeypatch, db_session_factory, catalogue):
    library = tmp_path / "library"
    for index in range(7):
        _put(library / f"Some Act {index} - Some Song {index}.mp3")
    _scan(library, monkeypatch)
    _look_up(db_session_factory, library)
    assert catalogue.asked("releases_by_lengths") == []
    assert catalogue.asked("search_releases") == []


# --- A name that could be either way round ------------------------------------


def _loose(tmp_path, monkeypatch, db_session_factory, name="Tin Weather - Glass Harbour.mp3"):
    library = tmp_path / "library"
    _put(library / name)
    _scan(library, monkeypatch)
    row = _rows(db_session_factory, library)[name]
    assert row["record"]["artist"][0] == "filename order"
    return library, name


def test_a_name_known_only_the_other_way_round_is_turned(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, name = _loose(tmp_path, monkeypatch, db_session_factory)
    catalogue.recordings = [("Tin Weather", "Glass Harbour")]
    _look_up(db_session_factory, library)
    row = _rows(db_session_factory, library)[name]
    assert (row["title"], row["artist"], row["credits"]) == ("Tin Weather", "Glass Harbour", ["Glass Harbour"])
    assert row["record"]["artist"][2]["was"] == ["filename order", "Tin Weather"]
    assert row["record"]["title"][2]["from"] == "recording/rec-Tin Weather"


def test_a_name_known_the_way_it_was_read_stands_and_is_settled(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, name = _loose(tmp_path, monkeypatch, db_session_factory)
    catalogue.recordings = [("Glass Harbour", "Tin Weather")]
    _look_up(db_session_factory, library)
    row = _rows(db_session_factory, library)[name]
    assert (row["title"], row["artist"]) == ("Glass Harbour", "Tin Weather")
    assert row["record"]["artist"] == ["filename", "Tin Weather"]


@pytest.mark.parametrize("known", [[], [("Tin Weather", "Glass Harbour"), ("Glass Harbour", "Tin Weather")]])
def test_a_name_known_both_ways_or_neither_is_left_as_it_was_read(tmp_path, monkeypatch, db_session_factory, catalogue, known):
    library, name = _loose(tmp_path, monkeypatch, db_session_factory)
    catalogue.recordings = known
    _look_up(db_session_factory, library)
    row = _rows(db_session_factory, library)[name]
    assert (row["title"], row["artist"]) == ("Glass Harbour", "Tin Weather")
    assert row["record"]["artist"][0] == "filename order"


# --- Seeing it, and putting it back -------------------------------------------


def test_every_filled_field_is_listed_and_can_be_put_back_for_good(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory)
    catalogue.releases = [_release("r-salt", "Salt Almanac", "Harrow Lane", [SALT])]
    _look_up(db_session_factory, folder)
    ids = {name: row["id"] for name, row in _rows(db_session_factory, library).items()}

    db = db_session_factory()
    listed = metadata_lookup.list_changes(db, limit=500)
    mine = {item["track_id"]: item for item in listed["changes"] if item["track_id"] in ids.values()}
    assert len(mine) == 4
    second = mine[ids["Track 02.mp3"]]
    # Named with its folder: a ripped disc's files are all called "Track 02".
    assert second["file"] == f"{folder.name}/Track 02.mp3"
    assert {(change["field"], change["was"], change["now"]) for change in second["changes"]} == {("title", "Track 02", "Cinder Path"), ("year", None, 2004)}
    assert all(change["from"] == "release/r-salt" for change in second["changes"])

    assert metadata_lookup.undo(db, [ids["Track 02.mp3"]]) == 1
    db.close()
    rows = _rows(db_session_factory, library)
    assert (rows["Track 02.mp3"]["title"], rows["Track 02.mp3"]["year"]) == ("Track 02", None)
    assert rows["Track 02.mp3"]["record"]["title"] == ["filename", "Track 02"]
    assert sorted(rows["Track 02.mp3"]["record"]["_lookup"]["declined"]) == ["title", "year"]
    assert rows["Track 03.mp3"]["title"] == "Nine Tin Roofs"

    # Asked again, the song that was put back stays as its owner left it.
    _look_up(db_session_factory, folder)
    rows = _rows(db_session_factory, library)
    assert (rows["Track 02.mp3"]["title"], rows["Track 02.mp3"]["year"]) == ("Track 02", None)
    # And a re-read of the library does not forget that.
    _scan(library, monkeypatch, reread=True)
    _lengths(db_session_factory, library, {f"Track {n:02d}.mp3": SALT[n - 1][1] for n in range(1, 5)})
    _look_up(db_session_factory, folder)
    rows = _rows(db_session_factory, library)
    assert (rows["Track 02.mp3"]["title"], rows["Track 02.mp3"]["year"]) == ("Track 02", None)
    assert rows["Track 03.mp3"]["title"] == "Nine Tin Roofs"


def test_putting_back_a_turned_name_restores_the_credits(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, name = _loose(tmp_path, monkeypatch, db_session_factory)
    catalogue.recordings = [("Tin Weather", "Glass Harbour")]
    _look_up(db_session_factory, library)
    track_id = _rows(db_session_factory, library)[name]["id"]
    db = db_session_factory()
    assert metadata_lookup.undo(db, [track_id]) == 1
    db.close()
    row = _rows(db_session_factory, library)[name]
    assert (row["title"], row["artist"], row["credits"]) == ("Glass Harbour", "Tin Weather", ["Tin Weather"])
    _look_up(db_session_factory, library)
    assert _rows(db_session_factory, library)[name]["artist"] == "Tin Weather"


def test_a_field_changed_by_hand_after_it_was_filled_is_kept_by_the_undo(tmp_path, monkeypatch, db_session_factory, catalogue):
    from app.models.track import Track

    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory)
    catalogue.releases = [_release("r-salt", "Salt Almanac", "Harrow Lane", [SALT])]
    _look_up(db_session_factory, folder)
    track_id = _rows(db_session_factory, library)["Track 01.mp3"]["id"]
    db = db_session_factory()
    db.query(Track).filter(Track.id == track_id).one().title = "First Light (my spelling)"
    db.commit()
    assert metadata_lookup.undo(db, [track_id]) == 1
    db.close()
    row = _rows(db_session_factory, library)["Track 01.mp3"]
    assert row["title"] == "First Light (my spelling)" and row["record"]["title"][0] == "edit"
    assert row["year"] is None


# --- Reading the library again --------------------------------------------------


def test_a_reread_keeps_what_was_filled_until_the_file_says_it_itself(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory)
    catalogue.releases = [_release("r-salt", "Salt Almanac", "Harrow Lane", [SALT])]
    _look_up(db_session_factory, folder)

    _scan(library, monkeypatch, reread=True)
    rows = _rows(db_session_factory, library)
    assert rows["Track 03.mp3"]["title"] == "Nine Tin Roofs" and rows["Track 03.mp3"]["year"] == 2004
    assert rows["Track 03.mp3"]["record"]["title"][0] == "lookup"

    # The day the file is tagged, the tag is what counts.
    target = folder / "Track 03.mp3"
    write_tags(target, {"title": "Nine Tin Rooves", "date": "2005"}, "")
    stat = target.stat()
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert (rows["Track 03.mp3"]["title"], rows["Track 03.mp3"]["year"]) == ("Nine Tin Rooves", 2005)
    assert rows["Track 03.mp3"]["record"]["title"] == ["tag", "Nine Tin Rooves"]
    assert rows["Track 04.mp3"]["title"] == "The Long Portage"


def test_a_reread_keeps_a_name_that_was_turned(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, name = _loose(tmp_path, monkeypatch, db_session_factory)
    catalogue.recordings = [("Tin Weather", "Glass Harbour")]
    _look_up(db_session_factory, library)
    _scan(library, monkeypatch, reread=True)
    row = _rows(db_session_factory, library)[name]
    assert (row["title"], row["artist"], row["credits"]) == ("Tin Weather", "Glass Harbour", ["Glass Harbour"])


def test_a_name_the_library_already_spells_its_own_way_is_kept(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_disc(tmp_path, monkeypatch, db_session_factory)
    _put(library / "Sóley Wickerloom" / "Other Record" / "01 Reed Bed.mp3", {"artist": "Sóley Wickerloom", "album": "Other Record", "title": "Reed Bed"})
    _scan(library, monkeypatch)
    _lengths(db_session_factory, library, {f"Track {n:02d}.mp3": TIDE[n - 1][1] for n in range(1, 7)})
    catalogue.by_lengths = [_release("r-wicker", "Tidewrack", "Soley Wickerloom", [TIDE])]
    _look_up(db_session_factory, folder)
    row = _rows(db_session_factory, library)["Track 01.mp3"]
    assert (row["artist"], row["credits"]) == ("Sóley Wickerloom", ["Sóley Wickerloom"])


def test_a_compilation_is_filed_under_various_artists_with_each_songs_own_artist(tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_disc(tmp_path, monkeypatch, db_session_factory)
    songs = [(name, seconds, f"Act {index}") for index, (name, seconds) in enumerate(TIDE, 1)]
    catalogue.by_lengths = [_release("r-comp", "Harbour Lights Vol. 1", "Various Artists", [songs], various=True)]
    _look_up(db_session_factory, folder)
    rows = _rows(db_session_factory, library)
    assert rows["Track 02.mp3"]["artist"] == "Act 2"
    assert {row["album_artist"] for row in rows.values()} == {"Various Artists"}
    assert {row["album"] for row in rows.values()} == {"Harbour Lights Vol. 1"}


# --- Fitting, by itself -------------------------------------------------------


def _row(index, title, length, track_number=None, path=None):
    return metadata_lookup.Row(
        id=index, path=path or f"/music/x/{index:02d}.mp3", title=title, artist=None, album=None, album_artist=None,
        track_number=track_number, disc_number=None, year=None, length=length, record={},
    )


def test_files_out_of_order_are_matched_by_their_titles():
    listing = listing_of(_release("r", "Tidewrack", "Marsh Lamp", [TIDE]))
    rows = [_row(index, name, seconds, path=f"/music/x/{name}.mp3") for index, (name, seconds) in enumerate(reversed(TIDE), 1)]
    pairs = fit(rows, listing, 2.0)
    assert pairs and all(row.title == track.title for row, track in pairs)


def test_numbered_files_are_matched_by_their_numbers_not_their_names():
    listing = listing_of(_release("r", "Tidewrack", "Marsh Lamp", [TIDE]))
    rows = [_row(n, f"Track {n}", TIDE[n - 1][1], track_number=n, path=f"/music/x/{chr(120 - n)}.mp3") for n in range(1, 7)]
    pairs = fit(rows, listing, 2.0)
    assert [track.title for _row_, track in sorted(pairs, key=lambda pair: pair[0].track_number)] == [name for name, _s in TIDE]


def test_a_release_with_no_tracks_listed_is_no_listing():
    assert listing_of({"id": "r", "title": "Tidewrack", "media": [{"position": 1, "track-count": 6}]}) is None
    assert listing_of({}) is None


# --- Off unless switched on -----------------------------------------------------


def test_nothing_is_asked_after_a_scan_unless_an_admin_switched_it_on(admin, monkeypatch):
    started = []
    monkeypatch.setattr(metadata_lookup, "start_background", lambda: started.append(True) or {"started": True, "reason": "started"})
    settings = admin.get("/api/settings").json()
    assert settings["lookup_enabled"] is False
    assert metadata_lookup.start_after_scan() is False
    assert started == []

    refused = admin.post("/api/scan/lookups/run")
    assert refused.status_code == 409

    try:
        assert admin.put("/api/settings", json={**settings, "lookup_enabled": True}).json()["lookup_enabled"] is True
        # A client built before the switch existed leaves it out, and must
        # not switch it off by doing so.
        older = {key: value for key, value in settings.items() if key != "lookup_enabled"}
        assert admin.put("/api/settings", json=older).json()["lookup_enabled"] is True
        assert metadata_lookup.start_after_scan() is True
        assert admin.post("/api/scan/lookups/run").status_code == 202
        assert len(started) == 2
    finally:
        assert admin.put("/api/settings", json={**settings, "lookup_enabled": False}).json()["lookup_enabled"] is False


def test_the_api_lists_what_was_filled_and_puts_it_back(admin, tmp_path, monkeypatch, db_session_factory, catalogue):
    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory)
    catalogue.releases = [_release("r-salt", "Salt Almanac", "Harrow Lane", [SALT])]
    _look_up(db_session_factory, folder)
    ids = {row["id"] for row in _rows(db_session_factory, library).values()}

    listed = admin.get("/api/scan/lookups?limit=500").json()
    assert listed["enabled"] is False and listed["status"]["running"] is False
    mine = [item for item in listed["changes"] if item["track_id"] in ids]
    assert len(mine) == 4 and listed["total"] >= 4
    assert "file_path" not in mine[0]

    assert admin.post("/api/scan/lookups/undo", json={}).status_code == 400
    undone = admin.post("/api/scan/lookups/undo", json={"track_ids": sorted(ids)[:1]})
    assert undone.json() == {"undone": 1}
    assert admin.post("/api/scan/lookups/undo", json={"all": True}).json()["undone"] >= 3
    assert {row["title"] for row in _rows(db_session_factory, library).values()} == {"Track 01", "Track 02", "Track 03", "Track 04"}
    assert [item for item in admin.get("/api/scan/lookups?limit=500").json()["changes"] if item["track_id"] in ids] == []


def test_the_lookup_routes_are_the_admins(client, admin):
    admin.post("/api/auth/logout")
    try:
        for method, path in (("get", "/api/scan/lookups"), ("post", "/api/scan/lookups/run"), ("post", "/api/scan/lookups/stop")):
            assert getattr(client, method)(path).status_code in (401, 403)
        assert client.post("/api/scan/lookups/undo", json={"all": True}).status_code in (401, 403)
    finally:
        client.post("/api/auth/login", json={"username": "admin", "password": "test-password-1"})


def test_the_job_goes_over_the_folders_that_lack_something_and_then_leaves_them(tmp_path, monkeypatch, db_session_factory, catalogue):
    from app.services import scan_runner

    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory)
    catalogue.releases = [_release("r-salt", "Salt Almanac", "Harrow Lane", [SALT])]
    monkeypatch.setattr(scan_runner, "is_scan_running", lambda: False)
    db = db_session_factory()
    assert str(folder) in metadata_lookup._folders_to_ask(db)
    db.close()

    outcome = metadata_lookup.run()
    assert outcome["result"] == "completed" and outcome["tracks_filled"] >= 4
    assert _rows(db_session_factory, library)["Track 01.mp3"]["title"] == "First Light on the Weir"
    # Asked once; not again until a month has gone by.
    db = db_session_factory()
    assert str(folder) not in metadata_lookup._folders_to_ask(db)
    db.close()

    # A scan under way makes it wait: the scan starts it again when it ends.
    monkeypatch.setattr(scan_runner, "is_scan_running", lambda: True)
    assert metadata_lookup.run()["result"] in ("paused", "completed")


# --- MusicBrainz busy, which it often is ----------------------------------------


class _Answer:
    def __init__(self, status, body=None, retry_after=None):
        self.status_code = status
        self._body = body
        self.headers = {"Retry-After": retry_after} if retry_after else {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise musicbrainz.requests.HTTPError(str(self.status_code))


def _answers(monkeypatch, answers):
    """MusicBrainz answering in this order, and no waiting between tries."""
    asked, waits = [], []

    class _Session:
        def get(self, url, params=None, timeout=None):
            asked.append((url, dict(params or {})))
            return answers[min(len(asked), len(answers)) - 1]

    monkeypatch.setattr(musicbrainz, "session", _Session())
    monkeypatch.setattr(musicbrainz, "_respect_rate_limit", lambda: None)
    monkeypatch.setattr(musicbrainz.time, "sleep", waits.append)
    return asked, waits


def test_a_busy_musicbrainz_is_waited_for_and_asked_again(monkeypatch):
    busy = _Answer(503, {"error": "busy"}, retry_after="3")
    asked, waits = _answers(monkeypatch, [busy, busy, _Answer(200, {"releases": [{"id": "r", "title": "Salt Almanac"}]})])
    found = musicbrainz.search_releases("Salt Almanac", "Harrow Lane", 4)
    assert [release["id"] for release in found] == ["r"]
    assert len(asked) == 3 and waits == [3.0, 4.0]
    # Asked for by name, artist and count, and nothing else.
    assert asked[0][1]["query"] == 'release:"Salt Almanac" AND artist:"Harrow Lane" AND (tracks:4 OR tracksmedium:4)'


def test_a_musicbrainz_that_stays_busy_is_not_an_answer_of_nothing(monkeypatch):
    asked, _waits = _answers(monkeypatch, [_Answer(503, {"error": "busy"})])
    with pytest.raises(musicbrainz.Unavailable):
        musicbrainz.release_with_tracks("r-salt")
    assert len(asked) == 5

    _asked, _waits = _answers(monkeypatch, [_Answer(404, {"error": "Not Found"})])
    assert musicbrainz.release_with_tracks("r-none") is None


def test_a_folder_musicbrainz_gave_no_answer_for_is_asked_about_again(tmp_path, monkeypatch, db_session_factory, catalogue):
    from app.services import scan_runner

    library, folder = _unnamed_record(tmp_path, monkeypatch, db_session_factory)
    monkeypatch.setattr(scan_runner, "is_scan_running", lambda: False)

    def busy(*_args, **_kwargs):
        raise musicbrainz.Unavailable("HTTP 503")

    monkeypatch.setattr(musicbrainz, "search_releases", busy)
    monkeypatch.setattr(musicbrainz, "search_recordings", busy)
    monkeypatch.setattr(musicbrainz, "releases_by_lengths", busy)
    assert metadata_lookup.run()["result"] in ("unavailable", "completed")
    rows = _rows(db_session_factory, library)
    assert rows["Track 01.mp3"]["title"] == "Track 01" and rows["Track 01.mp3"]["checked"] is None
    db = db_session_factory()
    assert str(folder) in metadata_lookup._folders_to_ask(db)
    db.close()
