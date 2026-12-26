"""The scanner sweep of December 2026: what a file, its name and its folder
are read as, and what a scan does to a library that is already there.

The corpus test (test_scanner_corpus.py) holds the scanner to its score on
whole libraries; these hold the single rules, and the promises made about
rows that already exist: an older row's names wait for a re-read, a name
changed by hand survives one, a copy is not a second song, a guest does not
split an album.

Every artist and album here carries a name no other test uses: the passes
that run after a scan look at the whole library.
"""

import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

import scanner_corpus
from scanner_corpus import T, cover_bytes, write_tags
from tests.conftest import SETUP_TOKEN

from app.services.filename_metadata import (
    FolderContext,
    disc_folder_number,
    is_disc_folder,
    parse_filename,
    parse_folders,
    split_disc_suffix,
    split_folder_year,
    strip_name_junk,
)
from app.services.metadata import extract_embedded_cover, extract_track_metadata, repair_legacy_text
from app.services.metadata_normalizer import normalize_artist_list, normalize_artist_name, normalize_title
from app.services.track_resolution import folder_consensus, resolve_track_fields

FIXTURES = Path(__file__).parent / "fixtures" / "audio"

NO_TAGS = {
    key: None
    for key in ("title", "artist", "album", "album_artist", "genre", "track_number", "disc_number", "duration_seconds")
}


def _put(path: Path, tags: dict | None = None, style: str = "") -> Path:
    """A fixture file at `path`, tagged as the corpus tags its files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(FIXTURES / f"untagged{path.suffix.lower()}", path)
    write_tags(path, tags, style)
    return path


def _scan(library, monkeypatch, **options):
    from app.services import scanner

    monkeypatch.setattr(scanner, "start_musicbrainz_backfill_background", lambda: False)
    return scanner.scan_directory(str(library), limit=1000, **options)


def _rows(db_session_factory, library) -> dict:
    """name of file -> a plain copy of its row."""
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
                "scan_version": track.scan_version,
                "record": json.loads(track.scan_record) if track.scan_record else None,
                "credits": credits,
            }
        return rows
    finally:
        db.close()


def _old_row(db_session_factory, path: Path, title, artist, album=None, track_number=0, raw=(None, None, None)):
    """A row exactly as a scanner from before this sweep left it."""
    from app.models.track import Track
    from app.models.track_artist import TrackArtist

    db = db_session_factory()
    try:
        stat = path.stat()
        track = Track(
            title=title, artist=artist, album=album, track_number=track_number,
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


def _touch_later(path: Path):
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))


@pytest.fixture()
def covers_dir(tmp_path, monkeypatch):
    from app.services import library_covers

    folder = tmp_path / "uploads" / "albums"
    monkeypatch.setattr(library_covers, "ALBUM_ARTWORK_DIR", str(folder))
    return folder


@pytest.fixture()
def admin(client):
    client.post(
        "/api/auth/setup-admin",
        json={"setup_token": SETUP_TOKEN, "username": "admin", "password": "test-password-1"},
    )
    login = client.post("/api/auth/login", json={"username": "admin", "password": "test-password-1"})
    assert login.status_code == 200
    return client


# --- The name of a file -------------------------------------------------------


@pytest.mark.parametrize(
    "name, expected",
    [
        # (artist, album, title, track, disc)
        ("Queen - Bohemian Rhapsody (Official Video).mp3", ("Queen", None, "Bohemian Rhapsody", None, None)),
        ("Radiohead - Creep [HD] [dQw4w9WgXcQ].mp3", ("Radiohead", None, "Creep", None, None)),
        ("the_weeknd_-_blinding_lights.mp3", ("the weeknd", None, "Blinding Lights", None, None)),
        ("Daft Punk - Discovery - 03 - Digital Love.mp3", ("Daft Punk", "Discovery", "Digital Love", 3, None)),
        ("01. Intro.flac", (None, None, "Intro", 1, None)),
        ("(05) Song.mp3", (None, None, "Song", 5, None)),
        ("1-03 Song.mp3", (None, None, "Song", 3, 1)),
        ("track 07.mp3", (None, None, "track 07", 7, None)),
        # Names that begin with a number are names.
        ("50 Cent - In Da Club.mp3", ("50 Cent", None, "In Da Club", None, None)),
        ("311 - Down.mp3", ("311", None, "Down", None, None)),
        ("07 - 21 Savage - a lot.mp3", (None, None, "21 Savage - a lot", 7, None)),
        ("1-800-273-8255.mp3", (None, None, "1-800-273-8255", None, None)),
        ("9 to 5.mp3", (None, None, "9 to 5", 9, None)),
        # Nothing says which side of a tight hyphen is the artist.
        ("Adele-Hello.mp3", (None, None, "Adele-Hello", None, None)),
    ],
)
def test_a_name_read_alone(name, expected):
    parts = parse_filename(f"/lib/x/{name}")
    assert (parts.artist, parts.album, parts.title, parts.track_number, parts.disc_number) == expected


def test_a_name_read_beside_its_folder():
    # "NN - Someone - Something" with different someones: a compilation.
    hits = FolderContext(stems=("07 - 21 Savage - a lot", "08 - Dua Lipa - Levitating", "09 - Lizzo - Juice"))
    parts = parse_filename("/lib/Hits/07 - 21 Savage - a lot.mp3", hits)
    assert (parts.artist, parts.title, parts.track_number) == ("21 Savage", "a lot", 7)

    # Under an artist's folder, "NN - A - B" is a title with a dash in it
    # unless A is that artist.
    album = FolderContext(stems=("03 - Suite - Part One",), folder_artist="Someone Else")
    assert parse_filename("/lib/Someone Else/Album/03 - Suite - Part One.mp3", album).title == "Suite - Part One"

    # 101, 102 … 201: the first digit is the disc.
    discs = FolderContext(stems=("101 First", "102 Second", "201 Third"))
    parts = parse_filename("/lib/a/201 Third.mp3", discs)
    assert (parts.title, parts.track_number, parts.disc_number) == ("Third", 1, 2)
    # Two singles by acts called 112 and 311 are not a two-disc set.
    singles = FolderContext(stems=("112 - Peaches & Cream", "311 - Down"))
    assert parse_filename("/lib/a/311 - Down.mp3", singles).artist == "311"

    # "1 Intro", "2 …", "3 …": positions, in a folder numbered that way
    # throughout; a folder of singles that happen to start with numbers is not.
    numbered = FolderContext(stems=("1 Intro", "2 Seven Nation Army", "3 Black Math"))
    parts = parse_filename("/lib/a/2 Seven Nation Army.mp3", numbered)
    assert (parts.title, parts.track_number) == ("Seven Nation Army", 2)
    loose = FolderContext(stems=("7 Rings", "21 Guns", "1 Thing"))
    assert parse_filename("/lib/a/7 Rings.mp3", loose).title == "7 Rings"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Song (Official Music Video)", "Song"),
        ("Song [Official Audio]", "Song"),
        ("Song (Lyrics)", "Song"),
        ("Song [HQ]", "Song"),
        ("Song (320kbps)", "Song"),
        # What says which recording it is stays.
        ("Song (Live at Wembley)", "Song (Live at Wembley)"),
        ("Song (Remastered 2011)", "Song (Remastered 2011)"),
        ("Song (feat. X)", "Song (feat. X)"),
    ],
)
def test_download_brackets_leave_a_name_and_real_ones_stay(text, expected):
    assert strip_name_junk(text) == expected


# --- The folders above it -----------------------------------------------------


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Abbey Road (1969)", ("Abbey Road", 1969)),
        ("1969 - Abbey Road", ("Abbey Road", 1969)),
        ("[1997] OK Computer", ("OK Computer", 1997)),
        ("OK Computer [FLAC]", ("OK Computer", None)),
        # An album called a year, and one that starts with one.
        ("2001", ("2001", None)),
        ("1989 (Deluxe)", ("1989 (Deluxe)", None)),
    ],
)
def test_a_year_on_a_folder(name, expected):
    assert split_folder_year(name) == expected


def test_disc_folders_and_disc_suffixes():
    assert split_disc_suffix("The Wall (Disc 2)") == ("The Wall", 2)
    assert split_disc_suffix("The Wall CD1") == ("The Wall", 1)
    assert split_disc_suffix("Mellon Collie [Disc 1]") == ("Mellon Collie", 1)
    # A volume is a different record, not a disc of this one.
    assert split_disc_suffix("Album Vol. 2") == ("Album Vol. 2", None)
    assert split_disc_suffix("Blue") == ("Blue", None)

    for name, number in (("CD1", 1), ("Disc 2", 2), ("disc02", 2), ("CD 01", 1), ("12 Vinyl 01", 1), ("Disc 1 - Dawn", 1)):
        assert is_disc_folder(name) and disc_folder_number(name) == number, name
    assert not is_disc_folder("Bonus")


@pytest.mark.parametrize(
    "path, expected",
    [
        # (artist, album, year, disc, various)
        ("/lib/Pink Floyd/The Wall (1979)/CD2/03 Hey You.flac", ("Pink Floyd", "The Wall", 1979, 2, False)),
        ("/lib/Various Artists/Now 45 (2000)/07 Song.mp3", (None, "Now 45", 2000, None, True)),
        # An album named what a library's top folder is usually named.
        ("/lib/Madonna/Music/01 Music.mp3", ("Madonna", "Music", None, None, False)),
        ("/lib/loose.mp3", (None, None, None, None, False)),
    ],
)
def test_the_folders_above_a_file(path, expected):
    parts = parse_folders(path, "/lib")
    assert (parts.artist, parts.album, parts.year, parts.disc_number, parts.various) == expected


# --- What the tags, the name and the folder make together ---------------------


def _resolve(path, **tags):
    return resolve_track_fields({**NO_TAGS, **tags}, path, "/lib")


def test_a_tag_that_says_nothing_is_no_tag():
    fields = _resolve(
        "/lib/Real Band/Real Album (2004)/03 - Real Song.mp3",
        title="Track 03", artist="Unknown Artist", album="Unknown Album",
    )
    assert (fields["title"], fields["artist"], fields["album"], fields["track_number"], fields["year"]) == (
        "Real Song", "Real Band", "Real Album", 3, 2004
    )
    assert fields["sources"]["artist"] == "folder"
    # What the file said is still kept beside what was made of it.
    assert fields["raw_artist"] == "Unknown Artist"


def test_a_video_channel_is_not_an_artist():
    assert _resolve("/lib/a.mp3", title="Song", artist="Dua Lipa - Topic")["artist"] == "Dua Lipa"
    assert _resolve("/lib/a.mp3", title="Song", artist="TheWeekndVEVO")["artist"] == "TheWeeknd"
    fields = _resolve("/lib/The Weeknd - Save Your Tears.mp3", title="The Weeknd - Save Your Tears (Official Video)", artist="TheWeekndVEVO")
    assert (fields["artist"], fields["title"]) == ("The Weeknd", "Save Your Tears")


def test_an_artist_pasted_into_the_title_tag_is_read_out_of_it():
    fields = _resolve("/lib/x.mp3", title="Lizzo - Juice (Official Video)")
    assert (fields["artist"], fields["title"], fields["sources"]["artist"]) == ("Lizzo", "Juice", "title tag")
    # With an artist tag of its own, a dash in the title is a dash in the title.
    fields = _resolve("/lib/x.mp3", title="Suite - Part One", artist="Someone")
    assert (fields["artist"], fields["title"]) == ("Someone", "Suite - Part One")


def test_a_disc_written_into_the_album_tag_is_a_disc_number():
    fields = _resolve("/lib/x.mp3", title="Song", artist="Someone", album="Double Album (CD1)")
    assert (fields["album"], fields["disc_number"], fields["sources"]["disc_number"]) == ("Double Album", 1, "album tag")
    # A disc number in its own tag wins.
    fields = _resolve("/lib/x.mp3", title="Song", artist="Someone", album="Set (Disc 2)", disc_number=3)
    assert (fields["album"], fields["disc_number"]) == ("Set", 3)


def test_a_name_that_ends_in_jr_is_one_artist():
    # (Until December 2026 the comma made two artists of it, one of them
    # called "Jr.".)
    assert normalize_artist_list("Orrin Blackwood, Jr.") == ["Orrin Blackwood, Jr."]
    assert normalize_artist_list("Orrin Blackwood, Sr") == ["Orrin Blackwood, Sr"]
    assert normalize_artist_list("Orrin Blackwood, III") == ["Orrin Blackwood, III"]
    assert normalize_artist_list("Ada Vale, Orrin Blackwood, Jr., Juno Reyes") == ["Ada Vale", "Orrin Blackwood, Jr.", "Juno Reyes"]
    assert normalize_artist_list("Orrin Blackwood, Jr. & Ada Vale") == ["Orrin Blackwood, Jr.", "Ada Vale"]
    # A comma between two names still separates them.
    assert normalize_artist_list("Orrin Blackwood, Ada Vale") == ["Orrin Blackwood", "Ada Vale"]
    assert normalize_artist_list("Orrin Blackwood, Iverson") == ["Orrin Blackwood", "Iverson"]


def test_various_artists_is_one_name_however_it_is_spelled():
    for spelling in ("VA", "V.A.", "Various", "various artists"):
        fields = _resolve("/lib/x.mp3", title="Song", artist="Someone", album="Hits", album_artist=spelling)
        assert fields["album_artist"] == "Various Artists", spelling
    fields = _resolve("/lib/x.mp3", title="Song", artist="Someone", album="Hits", compilation=True)
    assert (fields["album_artist"], fields["sources"]["album_artist"]) == ("Various Artists", "compilation flag")
    # A compilation flag does not outrank an album artist that is stated.
    fields = _resolve("/lib/x.mp3", title="Song", artist="Someone", album="Hits", album_artist="Someone", compilation=True)
    assert fields["album_artist"] == "Someone"


def test_the_year_comes_from_the_tag_then_the_folder():
    assert _resolve("/lib/A/B (1999)/01 x.mp3", title="x", artist="A", album="B", year=2001)["year"] == 2001
    fields = _resolve("/lib/A/B (1999)/01 x.mp3", title="x", artist="A", album="B")
    assert (fields["year"], fields["sources"]["year"]) == (1999, "folder")


def test_what_the_tagged_files_in_a_folder_agree_on():
    tagged = [
        {"album": "Kid A", "artist": "Radiohead", "album_artist": None, "year": 2000},
        {"album": "Kid A", "artist": "Radiohead", "album_artist": None, "year": 2000},
        {"album": "Kid A", "artist": "Radiohead", "album_artist": None, "year": 2000},
    ]
    agreed = folder_consensus(tagged, files_in_folder=4)
    assert (agreed.album, agreed.artist, agreed.year) == ("Kid A", "Radiohead", 2000)

    # One tagged file is not agreement, and neither are two that differ.
    assert folder_consensus(tagged[:1], files_in_folder=4).album is None
    split = tagged[:2] + [{"album": "Amnesiac", "artist": "Radiohead", "album_artist": None, "year": 2001}]
    assert folder_consensus(split, files_in_folder=4).album is None
    # Nor a few tagged files in a folder full of others.
    assert folder_consensus(tagged[:2], files_in_folder=9).album is None

    # The untagged fourth file takes the album from the three beside it.
    context = FolderContext(stems=("01 a", "02 b", "03 c", "04 - Idioteque"))
    fields = resolve_track_fields(dict(NO_TAGS), "/lib/stuff/04 - Idioteque.mp3", "/lib", context=context, siblings=agreed)
    assert (fields["title"], fields["artist"], fields["album"], fields["track_number"]) == ("Idioteque", "Radiohead", "Kid A", 4)
    assert fields["sources"]["album"] == "siblings"


# --- Artists' names -----------------------------------------------------------


def test_artist_names_in_their_awkward_spellings():
    assert normalize_artist_name("ac dc") == "AC/DC"
    assert normalize_artist_name("ACDC") == "AC/DC"
    # Acts that write themselves small stay small.
    assert normalize_artist_name("a-ha") == "a-ha"
    assert normalize_artist_name("mgk") == "mgk"
    # "f/" and "w/" are guests.
    assert normalize_artist_list("Artist f/ Guest") == ["Artist", "Guest"]
    assert normalize_artist_list("Artist w/ Guest") == ["Artist", "Guest"]
    # Filed under T.
    assert normalize_artist_list("Beatles, The") == ["The Beatles"]
    # A band is not two people, however its commas and ampersands are typed.
    assert normalize_artist_list("Earth Wind & Fire") == ["Earth, Wind & Fire"]
    assert normalize_artist_list("Years & Years") == ["Years & Years"]
    assert normalize_artist_list("Simon & Garfunkel") == ["Simon & Garfunkel"]


def test_a_guest_taken_out_of_a_title_leaves_no_empty_bracket():
    assert normalize_title("Fiesta (With Someone Feat. A Guest)") == "Fiesta (With Someone)"
    assert normalize_title("Song (feat. X) (Remix)") == "Song (Remix)"
    assert normalize_title("A (Live) [2011 Remaster]") == "A (Live) [2011 Remaster]"


# --- Reading the file ---------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("BeyoncÃ©", "Beyoncé"),          # UTF-8 read as Latin-1
        ("Êèíî", "Кино"),                # Windows Cyrillic read as Latin-1
        ("Don\x92t Stop", "Don’t Stop"),  # Windows-1252 curly quote
        ("Mötley Crüe", "Mötley Crüe"),   # already right
        ("Sigur Rós", "Sigur Rós"),
        ("ÆßÀïÏã", "ÆßÀïÏã"),            # Chinese in GBK: cannot be told without being told
    ],
)
def test_text_in_an_old_code_page(text, expected, monkeypatch):
    monkeypatch.delenv("LEGACY_TAG_ENCODING", raising=False)
    assert repair_legacy_text(text) == expected


def test_a_named_code_page_reads_what_cannot_be_guessed(monkeypatch):
    monkeypatch.setenv("LEGACY_TAG_ENCODING", "gbk")
    assert repair_legacy_text("ÆßÀïÏã") == "七里香"
    assert repair_legacy_text("Mötley Crüe") == "Mötley Crüe"
    assert repair_legacy_text("BeyoncÃ©") == "Beyoncé"


@pytest.mark.parametrize("extension", ["mp3", "flac", "m4a", "ogg", "opus", "wav", "aiff", "wma"])
def test_the_year_the_compilation_flag_and_the_cover_are_read_from_every_container(extension, tmp_path):
    path = _put(
        tmp_path / f"song.{extension}",
        T("Song", "Someone", "Album", track="2", date="1987-05-04", compilation=True, cover="red"),
    )
    metadata = extract_track_metadata(str(path))
    assert metadata["year"] == 1987
    assert metadata["track_number"] == 2
    # WAV and AIFF carry their tags as ID3, which has the flag; every one
    # of them carries the picture.
    assert metadata["compilation"] is True
    assert extract_embedded_cover(str(path)) == cover_bytes("red")
    assert extract_embedded_cover(str(FIXTURES / f"untagged.{extension}")) is None


@pytest.mark.parametrize("style", ["id3v1", "apev2", "v23"])
def test_older_tag_formats_on_an_mp3_are_read(style, tmp_path):
    path = _put(tmp_path / "song.mp3", T("Old Song", "Old Band", "Old Album", track="4"), style)
    metadata = extract_track_metadata(str(path))
    assert (metadata["title"], metadata["artist"], metadata["album"], metadata["track_number"]) == ("Old Song", "Old Band", "Old Album", 4)


def test_a_wav_with_only_a_riff_info_block_is_read(tmp_path):
    path = _put(tmp_path / "song.wav", T("Wave Song", "Wave Band", "Wave Album"), "riff-info")
    metadata = extract_track_metadata(str(path))
    assert (metadata["title"], metadata["artist"], metadata["album"]) == ("Wave Song", "Wave Band", "Wave Album")


# --- A library that is already there ------------------------------------------


def test_an_older_rows_names_wait_for_a_reread_and_its_gaps_are_filled_at_once(db_session_factory, tmp_path, monkeypatch, covers_dir):
    library = tmp_path / "upgrade"
    ripped = _put(library / "Sweep Upgrade Band" / "Sweep Upgrade Album (2019)" / "CD2" / "03 - Ripped.flac")
    video = _put(
        library / "downloads" / "video.mp3",
        T("Sweep Upgrade Singer - Downloaded (Official Video)", "SweepUpgradeSingerVEVO"),
    )
    corrected = _put(library / "downloads" / "corrected.mp3", T("wrong name in the file", "Sweep Upgrade Other"))

    _old_row(db_session_factory, ripped, "Ripped", "Sweep Upgrade Band", "Sweep Upgrade Album", track_number=3)
    _old_row(
        db_session_factory, video, "Sweep Upgrade Singer - Downloaded (Official Video)", "SweepUpgradeSingerVEVO",
        raw=("Sweep Upgrade Singer - Downloaded (Official Video)", "SweepUpgradeSingerVEVO", None),
    )
    # Someone corrected this one in Adjacent long ago.
    _old_row(
        db_session_factory, corrected, "The Right Name", "Sweep Upgrade Other",
        raw=("wrong name in the file", "Sweep Upgrade Other", None),
    )

    # The first scan after the update: nothing is renamed, the gaps are filled.
    result = _scan(library, monkeypatch)
    assert (result["added"], result["topped_up"], result["reread"]) == (0, 3, 0)
    rows = _rows(db_session_factory, library)
    assert (rows["03 - Ripped.flac"]["year"], rows["03 - Ripped.flac"]["disc_number"]) == (2019, 2)
    assert rows["video.mp3"]["title"] == "Sweep Upgrade Singer - Downloaded (Official Video)"
    assert rows["video.mp3"]["artist"] == "SweepUpgradeSingerVEVO"
    assert all(row["scan_version"] == 2 for row in rows.values())

    # And the scan after that has nothing left to do.
    again = _scan(library, monkeypatch)
    assert (again["topped_up"], again["healed"], again["refreshed"]) == (0, 0, 0)

    # Asked to read everything again: what a reader put there follows the
    # file as it is read today, what a person put there stays.
    result = _scan(library, monkeypatch, reread=True)
    assert result["reread"] == 3
    rows = _rows(db_session_factory, library)
    assert (rows["video.mp3"]["title"], rows["video.mp3"]["artist"]) == ("Downloaded", "Sweep Upgrade Singer")
    assert rows["video.mp3"]["credits"] == ["Sweep Upgrade Singer"]
    assert rows["corrected.mp3"]["title"] == "The Right Name"
    assert rows["corrected.mp3"]["record"]["title"][0] == "edit"
    assert rows["03 - Ripped.flac"]["title"] == "Ripped"


def test_a_name_changed_in_adjacent_survives_a_reread_until_the_files_tag_for_it_changes(
    db_session_factory, tmp_path, monkeypatch, covers_dir
):
    library = tmp_path / "edits"
    song = _put(
        library / "Sweep Edit Band" / "Sweep Edit Album" / "01 Alpha.mp3",
        T("Alpha", "Sweep Edit Band", "Sweep Edit Album", track="1"),
    )
    assert _scan(library, monkeypatch)["added"] == 1
    row = _rows(db_session_factory, library)["01 Alpha.mp3"]
    assert row["record"]["title"] == ["tag", "Alpha"]

    _edit(db_session_factory, row["id"], title="Alpha (as I like it)")
    assert _scan(library, monkeypatch, reread=True)["reread"] == 1
    assert _rows(db_session_factory, library)["01 Alpha.mp3"]["title"] == "Alpha (as I like it)"

    # The album tag is edited in the file: the album follows, the title is
    # still the one typed in Adjacent.
    write_tags(song, T("Alpha", "Sweep Edit Band", "Sweep Edit Album (Deluxe)", track="1"))
    _touch_later(song)
    assert _scan(library, monkeypatch)["refreshed"] == 1
    row = _rows(db_session_factory, library)["01 Alpha.mp3"]
    assert (row["title"], row["album"]) == ("Alpha (as I like it)", "Sweep Edit Album (Deluxe)")

    # The title tag itself is edited: the newest word on the title is the file's.
    write_tags(song, T("Beta", "Sweep Edit Band", "Sweep Edit Album (Deluxe)", track="1"))
    _touch_later(song)
    _scan(library, monkeypatch)
    assert _rows(db_session_factory, library)["01 Alpha.mp3"]["title"] == "Beta"

    # An album taken off by hand stays off; an artist taken off does not,
    # because a song with no artist at all is nobody's correction.
    _edit(db_session_factory, row["id"], album=None, artist=None)
    _scan(library, monkeypatch, reread=True)
    row = _rows(db_session_factory, library)["01 Alpha.mp3"]
    assert (row["album"], row["artist"], row["credits"]) == (None, "Sweep Edit Band", ["Sweep Edit Band"])


def test_copies_beside_their_original_are_not_second_songs(db_session_factory, tmp_path, monkeypatch, covers_dir):
    library = tmp_path / "copies"
    album = library / "Sweep Copy Band" / "Sweep Copy Album"
    tags = dict(artist="Sweep Copy Band", album="Sweep Copy Album")

    original = _put(album / "01 One.mp3", T("One", track="1", **tags))
    shutil.copyfile(original, album / "01 One (1).mp3")
    shutil.copyfile(original, album / "01 One - Copy.mp3")
    shutil.copyfile(original, album / "Copy of 01 One.mp3")
    # Named like a copy, and a different recording.
    _put(album / "02 Two.mp3", T("Two", track="2", **tags))
    _put(album / "02 Two (1).mp3", T("Two (Live)", track="3", **tags))
    # Named like a copy with nothing to be a copy of.
    _put(album / "04 Four (1).mp3", T("Four", track="4", **tags))
    # The same song kept in two formats: the lossless one is the song.
    _put(album / "05 Five.flac", T("Five", track="5", **tags))
    _put(album / "05 Five.mp3", T("Five", track="5", **tags))

    result = _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert set(rows) == {"01 One.mp3", "02 Two.mp3", "02 Two (1).mp3", "04 Four (1).mp3", "05 Five.flac"}
    assert (result["added"], result["copies_skipped"]) == (5, 4)

    # They are passed over every time, not imported on a later look.
    again = _scan(library, monkeypatch)
    assert (again["added"], again["copies_skipped"]) == (0, 4)


def test_a_guest_does_not_split_an_album_and_a_compilation_is_one_record(db_session_factory, tmp_path, monkeypatch, covers_dir):
    library = tmp_path / "grouping"

    guests = library / "Sweep Group Singer" / "Sweep Group Album"
    for number, artist in enumerate(["Sweep Group Singer"] * 3 + ["Sweep Group Guest"], start=1):
        _put(guests / f"{number:02d} Song {number}.mp3", T(f"Song {number}", artist, "Sweep Group Album", track=str(number)))

    hits = library / "Sweep Group Hits"
    for number, artist in enumerate(["Sweep Group A", "Sweep Group B", "Sweep Group C", "Sweep Group D"], start=1):
        _put(hits / f"{number:02d} Hit {number}.mp3", T(f"Hit {number}", artist, "Sweep Group Hits", track=str(number)))

    # Three artists' singles off three records of one name, in one folder:
    # each is track 1 of its own record.
    singles = library / "Sweep Group Singles"
    for artist in ("Sweep Group X", "Sweep Group Y", "Sweep Group Z"):
        _put(singles / f"{artist} - Single.mp3", T("Single", artist, "Sweep Group Greatest", track="1"))

    result = _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)

    record_artist = lambda row: row["album_artist"] or row["artist"]  # noqa: E731
    assert {record_artist(rows[f"{n:02d} Song {n}.mp3"]) for n in range(1, 5)} == {"Sweep Group Singer"}
    assert rows["04 Song 4.mp3"]["artist"] == "Sweep Group Guest", "the track keeps its own artist"
    assert {record_artist(rows[f"{n:02d} Hit {n}.mp3"]) for n in range(1, 5)} == {"Various Artists"}
    assert {record_artist(rows[f"Sweep Group {x} - Single.mp3"]) for x in "XYZ"} == {"Sweep Group X", "Sweep Group Y", "Sweep Group Z"}
    assert result["regrouped"] >= 5

    # Settled: the next scan regroups nothing, and neither does a re-read.
    assert _scan(library, monkeypatch)["regrouped"] == 0
    assert _scan(library, monkeypatch, reread=True)["regrouped"] == 0
    assert _rows(db_session_factory, library) == rows

    # A re-read that stops before its last pass leaves the albums whole.
    from app.services import scanner

    with monkeypatch.context() as stopped:
        stopped.setattr(scanner, "infer_album_artists", lambda db, folders: 0)
        _scan(library, monkeypatch, reread=True)
    assert _rows(db_session_factory, library) == rows

    # What the pass decided, it decides again when the folder changes: a
    # fifth file arrives that says whose compilation this is.
    _put(
        hits / "05 Hit 5.mp3",
        T("Hit 5", "Sweep Group E", "Sweep Group Hits", albumartist="Sweep Group Curator", track="5"),
    )
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert {record_artist(rows[f"{n:02d} Hit {n}.mp3"]) for n in range(1, 6)} == {"Sweep Group Curator"}


def test_a_cover_in_the_files_or_beside_them_becomes_the_albums_cover(db_session_factory, tmp_path, monkeypatch, covers_dir):
    from app.models.album_artwork import AlbumArtwork
    from app.models.track import Track
    from app.services.track_responses import build_track_responses

    library = tmp_path / "covers"
    inside = library / "Sweep Cover Band" / "Sweep Cover Inside"
    for number in (1, 2):
        _put(inside / f"0{number} In {number}.mp3", T(f"In {number}", "Sweep Cover Band", "Sweep Cover Inside", track=str(number), cover="red"))

    beside = library / "Sweep Cover Band" / "Sweep Cover Beside"
    for number in (1, 2):
        _put(beside / f"0{number} By {number}.flac", T(f"By {number}", "Sweep Cover Band", "Sweep Cover Beside", track=str(number)))
    (beside / "back.jpg").write_bytes(cover_bytes("green"))
    (beside / "Folder.jpg").write_bytes(cover_bytes("blue"))

    # A folder of loose songs with a picture in it: the picture is nobody's cover.
    loose = library / "Sweep Cover Loose"
    for number, album in enumerate(["Sweep Cover L1", "Sweep Cover L2", "Sweep Cover L3"], start=1):
        _put(loose / f"song {number}.mp3", T(f"Loose {number}", f"Sweep Cover Artist {number}", album))
    (loose / "cover.jpg").write_bytes(cover_bytes("yellow") if "yellow" in scanner_corpus.COVER_FILES else cover_bytes("green"))

    result = _scan(library, monkeypatch)
    assert result["covers"] == 2

    def covers():
        db = db_session_factory()
        try:
            tracks = db.query(Track).filter(Track.file_path.like(f"{library}%")).order_by(Track.id).all()
            found = {}
            for track, response in zip(tracks, build_track_responses(db, tracks)):
                data = None
                if response.artwork_path:
                    data = (covers_dir / os.path.basename(response.artwork_path)).read_bytes()
                found[os.path.basename(track.file_path)] = hashlib.md5(data).hexdigest() if data else None
            return found
        finally:
            db.close()

    digest = lambda name: hashlib.md5(cover_bytes(name)).hexdigest()  # noqa: E731
    found = covers()
    assert found["01 In 1.mp3"] == found["02 In 2.mp3"] == digest("red")
    assert found["01 By 1.flac"] == found["02 By 2.flac"] == digest("blue")
    assert found["song 1.mp3"] is None

    # A cover that is already there is never replaced: the picture in the
    # folder changes, a re-read runs, and the album keeps the one it has.
    (beside / "Folder.jpg").write_bytes(cover_bytes("green"))
    assert _scan(library, monkeypatch, reread=True)["covers"] == 0
    assert covers()["01 By 1.flac"] == digest("blue")

    db = db_session_factory()
    try:
        assert db.query(AlbumArtwork).filter(AlbumArtwork.album_name.like("Sweep Cover%")).count() == 2
    finally:
        db.close()


def test_a_new_file_takes_the_spelling_the_library_already_uses(db_session_factory, tmp_path, monkeypatch, covers_dir):
    library = tmp_path / "spellings"
    album = library / "Sweep Spelling Band" / "Sweep Spelling Album"
    for number in (1, 2, 3):
        _put(album / f"0{number} S{number}.mp3", T(f"S{number}", "Sweep Spelling Band", "Sweep Spelling Album", track=str(number)))
    _scan(library, monkeypatch)

    # Bought later, tagged by someone else.
    _put(library / "new" / "late.mp3", T("Late", "SWEEP SPELLING BAND", "Sweep Spelling Album", track="4"))
    result = _scan(library, monkeypatch)
    assert result["added"] == 1
    late = _rows(db_session_factory, library)["late.mp3"]
    assert (late["artist"], late["credits"]) == ("Sweep Spelling Band", ["Sweep Spelling Band"])
    assert result["respelled"]["artists"] >= 1

    # The three that were there are not touched by it.
    rows = _rows(db_session_factory, library)
    assert {rows[f"0{n} S{n}.mp3"]["artist"] for n in (1, 2, 3)} == {"Sweep Spelling Band"}


# --- What the clients are told ------------------------------------------------


def test_the_server_says_it_reads_years_and_can_read_again(client):
    health = client.get("/api/health").json()
    assert health["api_version"] >= 27
    assert {"track-year", "scan-reread"} <= set(health["capabilities"])


def test_a_tracks_year_is_in_its_response(admin, db_session_factory, tmp_path, monkeypatch, covers_dir):
    library = tmp_path / "years"
    _put(library / "Sweep Year Band" / "Sweep Year Album" / "01 Then.mp3", T("Then", "Sweep Year Band", "Sweep Year Album", track="1", date="1994"))
    _scan(library, monkeypatch)
    track_id = _rows(db_session_factory, library)["01 Then.mp3"]["id"]
    assert admin.get(f"/api/tracks/{track_id}").json()["year"] == 1994


def test_the_scan_route_hands_a_reread_on_and_progress_reports_it(admin, monkeypatch):
    from app.routes import scan as scan_route
    from app.services import scan_runner

    asked = {}

    def fake_start(limit, **options):
        asked.update(limit=limit, **options)
        return {"started": True, "reason": ""}

    monkeypatch.setattr(scan_route, "start_scan_background", fake_start)
    assert admin.post("/api/scan?limit=5&reread=true").status_code == 200
    assert asked == {"limit": 5, "reread": True}
    asked.clear()
    assert admin.post("/api/scan?limit=5").status_code == 200
    assert asked == {"limit": 5, "reread": False}

    progress = admin.get("/api/scan/progress").json()
    assert "reread" in progress and "summary" in progress

    # The runner hands it to the scan and keeps what the scan did.
    seen = {}

    def fake_scan(base_path, limit=20, progress_callback=None, within=None, reread=False):
        seen["reread"] = reread
        return {"added": 0, "moved": 0, "refreshed": 0, "files_seen": 3, "healed": 0, "topped_up": 0, "reread": 3,
                "copies_skipped": 1, "regrouped": 0, "covers": 2, "respelled": {"artists": 0, "albums": 0}}

    monkeypatch.setattr(scan_runner, "scan_directory", fake_scan)
    scan_runner._run_scan(10, reread=True)
    assert seen["reread"] is True
    progress = admin.get("/api/scan/progress").json()
    assert progress["last_result"] == "completed"
    assert (progress["summary"]["reread"], progress["summary"]["copies_skipped"], progress["summary"]["covers"]) == (3, 1, 2)
