"""One reading of a name, not a list of patterns.

The scanner reads a file from everything there is at once: its tags, its
own name, the names beside it in the folder, the folders above it and the
folders beside those. These hold the general rules of that reading, each
with a name it must read and, beside it, the name that looks the same and
must be left alone. `test_scanner_formats.py` holds the whole of it to its
score on formats made at random.

Every name here is invented.
"""

import shutil
from pathlib import Path

import pytest

from app.services.filename_metadata import (
    FolderContext,
    FolderTree,
    KnownNames,
    disc_folder_number,
    is_disc_folder,
    parse_filename,
    parse_folders,
    split_disc_suffix,
    split_folder_year,
)

FIXTURES = Path(__file__).parent / "fixtures" / "audio"


def _read(name: str, context: FolderContext | None = None) -> tuple:
    parts = parse_filename(f"/library/x/{name}.mp3", context)
    return (parts.artist, parts.album, parts.title, parts.track_number, parts.disc_number)


def _folder(names: tuple, **known) -> dict:
    context = FolderContext(stems=names, **known)
    return {name: _read(name, context) for name in names}


# --- A name by itself ---------------------------------------------------------


@pytest.mark.parametrize(
    "name, expected",
    [
        # A number written the way a track's is leads the last field…
        ("Marlow Finch - 01 Salt", ("Marlow Finch", None, "Salt", 1, None)),
        ("Marlow Finch - 3. Salt", ("Marlow Finch", None, "Salt", 3, None)),
        # …and one that is not, begins a title.
        ("Marlow Finch - 99 Problems", ("Marlow Finch", None, "99 Problems", None, None)),
        ("Marlow Finch - 10 Years", ("Marlow Finch", None, "10 Years", None, None)),
        # What a download leaves at either end, in a bracket or not.
        ("Marlow Finch - Salt - YouTube", ("Marlow Finch", None, "Salt", None, None)),
        ("Marlow Finch - Ember 320kbps", ("Marlow Finch", None, "Ember", None, None)),
        ("www.tunehall.example - Marlow Finch - Kerosene", ("Marlow Finch", None, "Kerosene", None, None)),
        # Words that only look like fields.
        ("Stand by Me", (None, None, "Stand by Me", None, None)),
        ("Song for “Emma”", (None, None, "Song for “Emma”", None, None)),
    ],
)
def test_a_name_with_nothing_beside_it(name, expected):
    assert _read(name) == expected


def test_a_year_in_a_bracket_at_the_end_of_a_title_is_read_and_stays_on_it():
    # It may be the year, and it may be part of what the song is called
    # ("Reunion (1999)"): the title keeps it either way.
    parts = parse_filename("/library/x/Marlow Finch - Salt (2004).mp3")
    assert (parts.artist, parts.title, parts.year) == ("Marlow Finch", "Salt (2004)", 2004)
    # What an edition is called is not a year.
    kept = parse_filename("/library/x/Marlow Finch - Salt (Remastered 2011).mp3")
    assert (kept.title, kept.year) == ("Salt (Remastered 2011)", None)
    # Every name in the folder ends in the same one: the record's year,
    # written on each file, and no part of any title.
    names = ("01 Salt (2004)", "02 Ember (2004)", "03 Lanterns (2004)")
    context = FolderContext(stems=names)
    read = [parse_filename(f"/library/x/{name}.mp3", context) for name in names]
    assert [(parts.title, parts.year) for parts in read] == [("Salt", 2004), ("Ember", 2004), ("Lanterns", 2004)]
    # One of them only: its own.
    mixed = ("01 Salt (2004)", "02 Ember", "03 Lanterns")
    context = FolderContext(stems=mixed)
    assert parse_filename("/library/x/01 Salt (2004).mp3", context).title == "Salt (2004)"


def test_what_a_download_leaves_is_dropped_from_a_name_and_less_of_it_from_a_tag():
    from app.services.filename_metadata import strip_name_junk

    # "Explicit" says which version a song is: it stays, on a name and in a tag.
    assert strip_name_junk("Salt [Explicit]") == "Salt [Explicit]"
    assert strip_name_junk("Salt [Explicit]", tagged=True) == "Salt [Explicit]"
    assert strip_name_junk("Salt (Official Video)", tagged=True) == "Salt"
    # Where a file came from is dropped from a name; someone typed a tag.
    assert strip_name_junk("Salt [YouTube]") == "Salt"
    assert strip_name_junk("Salt [YouTube]", tagged=True) == "Salt [YouTube]"
    assert strip_name_junk("Salt 320kbps") == "Salt"
    assert strip_name_junk("Salt 320kbps", tagged=True) == "Salt 320kbps"


def test_a_record_called_by_a_number_is_not_the_track():
    # Alone: the number written the way a track's is, else the one nearest
    # the title.
    assert _read("Marlow Finch - 21 - 02 - Ember") == ("Marlow Finch", "21", "Ember", 2, None)
    assert _read("Marlow Finch - 9 - 10 - Ember") == ("Marlow Finch", "9", "Ember", 10, None)
    assert _read("Marlow Finch - 10-10 - 06 - Ember") == ("Marlow Finch", "10-10", "Ember", 6, None)
    assert _read("Marlow Finch - Glass Harbor - 03 - 7 - More") == ("Marlow Finch", "Glass Harbor", "7 - More", 3, None)
    # In a folder: the one that changes from file to file.
    names = ("Marlow Finch - 21 - 01 - Salt", "Marlow Finch - 21 - 02 - Ember", "Marlow Finch - 21 - 21 - Lanterns")
    read = _folder(names)
    assert [read[name][3] for name in names] == [1, 2, 21]
    assert {read[name][1] for name in names} == {"21"}


def test_two_numbers_that_both_change_the_one_that_counts_up_is_the_track():
    names = ("Marlow Finch - 1 - 7 - More", "Marlow Finch - 2 - 22 - Things", "Marlow Finch - 3 - 99 - Lanterns")
    read = _folder(names)
    assert [read[name][3] for name in names] == [1, 2, 3]
    assert [read[name][2] for name in names] == ["7 - More", "22 - Things", "99 - Lanterns"]


def test_the_track_before_the_first_has_no_number_and_keeps_its_title():
    names = ("Marlow Finch - Glass Harbor - 00 - Salt", "Marlow Finch - Glass Harbor - 01 - Ember", "Marlow Finch - Glass Harbor - 02 - Lanterns")
    read = _folder(names)
    assert read[names[0]] == ("Marlow Finch", "Glass Harbor", "Salt", None, None)


# --- What the names of a folder show together ---------------------------------


def test_a_number_after_words_the_whole_folder_shares_is_the_track():
    names = ("Marlow Finch - Glass Harbor 01 Salt", "Marlow Finch - Glass Harbor 02 Ember", "Marlow Finch - Glass Harbor 03 Lanterns")
    read = _folder(names, folder_artist="Marlow Finch", folder_album="Glass Harbor")
    assert read[names[0]] == ("Marlow Finch", "Glass Harbor", "Salt", 1, None)
    assert read[names[2]] == ("Marlow Finch", "Glass Harbor", "Lanterns", 3, None)


def test_titles_that_begin_with_numbers_are_not_a_numbered_folder():
    names = ("Marlow Finch - 7 Rings", "Marlow Finch - 99 Problems", "Marlow Finch - 21 Guns", "Marlow Finch - 22")
    read = _folder(names)
    assert [read[name][2:4] for name in names] == [("7 Rings", None), ("99 Problems", None), ("21 Guns", None), ("22", None)]
    assert {read[name][0] for name in names} == {"Marlow Finch"}


def test_a_word_for_a_number_is_not_an_artist():
    names = ("Track 01 - Salt", "Track 02 - Ember", "Track 03 - Lanterns")
    read = _folder(names)
    assert read[names[0]] == (None, None, "Salt", 1, None)


def test_a_disc_and_a_track_or_a_number_and_a_numeric_title():
    # Every file says a disc and a track: that is what they are.
    discs = _folder(("01-01 Glass Harbor", "01-02 Low Tide", "02-01 Salt", "02-02 Lanterns"))
    assert discs["02-01 Salt"] == (None, None, "Salt", 1, 2)
    hundreds = _folder(("101 Glass Harbor", "102 Low Tide", "201 Salt", "202 Lanterns"))
    assert hundreds["202 Lanterns"] == (None, None, "Lanterns", 2, 2)
    # A few among plainly numbered files: a number and a title that is one.
    plain = _folder(("01-Intro", "02-7", "03-Salt", "04-22"))
    assert plain["02-7"] == (None, None, "7", 2, None)
    assert plain["04-22"] == (None, None, "22", 4, None)


def test_a_dash_with_no_spaces_separates_where_the_folder_agrees():
    names = ("Marlow Finch-Glass Harbor", "Marlow Finch-Low Tide", "Marlow Finch-Salt", "Marlow Finch-Lanterns")
    read = _folder(names)
    assert read[names[0]][:3] == ("Marlow Finch", None, "Glass Harbor")
    # One such name alone could be one word.
    assert _read("Half-Light")[:3] == (None, None, "Half-Light")


def test_a_name_with_no_spaces_is_cut_at_the_artist_the_folder_names():
    names = ("01_Marlow_Finch_Salt", "02_Marlow_Finch_Ember", "03_Marlow_Finch_Low_Tide")
    read = _folder(names, folder_artist="Marlow Finch", folder_album="Glass Harbor")
    assert read[names[2]] == ("Marlow Finch", None, "Low Tide", 3, None)
    # With no artist known, nothing says where the name ends.
    alone = _folder(names)
    assert alone[names[2]] == (None, None, "Marlow Finch Low Tide", 3, None)


def test_a_second_copy_is_named_as_the_file_it_copies():
    names = ("01 Salt", "01 Salt (2)", "02 Ember", "02 Ember - Copy", "03 Intro (2)")
    read = _folder(names)
    assert read["01 Salt (2)"] == read["01 Salt"] == (None, None, "Salt", 1, None)
    assert read["02 Ember - Copy"] == (None, None, "Ember", 2, None)
    # Nothing beside it to be a copy of: "(2)" is part of what it is called.
    assert read["03 Intro (2)"] == (None, None, "Intro (2)", 3, None)


def test_quotes_brackets_and_by_mean_an_artist_only_where_one_is_known():
    names = ("Marlow Finch “Salt”", "Salt by Marlow Finch", "Stand by Me", "Ember [Glass Harbor]")
    read = _folder(names, folder_artist="Marlow Finch", folder_album="Glass Harbor")
    assert read[names[0]][:3] == ("Marlow Finch", None, "Salt")
    assert read[names[1]][:3] == ("Marlow Finch", None, "Salt")
    assert read[names[2]][:3] == (None, None, "Stand by Me")
    assert read[names[3]][:3] == (None, "Glass Harbor", "Ember")


def test_an_artist_known_only_from_the_library_does_not_split_a_title_at_by():
    known = KnownNames(["Lumen"])
    assert _read("Carried by Lumen", FolderContext(stems=("Carried by Lumen",), known=known))[:3] == (
        None,
        None,
        "Carried by Lumen",
    )


# --- A record's folder --------------------------------------------------------


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Glass Harbor (2004-05-12)", ("Glass Harbor", 2004)),
        ("Glass Harbor [12.05.2004]", ("Glass Harbor", 2004)),
        ("Glass Harbor (May 2004)", ("Glass Harbor", 2004)),
        ("Glass Harbor (May 12, 2004)", ("Glass Harbor", 2004)),
        ("Glass Harbor - 2004-05-12", ("Glass Harbor", 2004)),
        ("Glass Harbor (Released 2004)", ("Glass Harbor", 2004)),
        ("Glass Harbor © 2004", ("Glass Harbor", 2004)),
        ("Glass Harbor (2004) (2CD)", ("Glass Harbor", 2004)),
        # A release note keeps its place on the name; its year is the year.
        ("Glass Harbor (Harrow Records, 2004)", ("Glass Harbor (Harrow Records, 2004)", 2004)),
        # What an edition is called is not when the record came out.
        ("Glass Harbor (2004 Remaster)", ("Glass Harbor (2004 Remaster)", None)),
        ("Glass Harbor (Live, 1999)", ("Glass Harbor (Live, 1999)", None)),
        # Formats, and numbers that only look like one.
        ("Glass Harbor (2004) [FLAC 24-96]", ("Glass Harbor", 2004)),
        ("Glass Harbor [24-96]", ("Glass Harbor", None)),
        ("Glass Harbor (320)", ("Glass Harbor", None)),
        ("Glass Harbor (2+12)", ("Glass Harbor (2+12)", None)),
        ("Glass Harbor (24)", ("Glass Harbor (24)", None)),
        # Numbers that are part of a name.
        ("Best of 1999-2004", ("Best of 1999-2004", None)),
        ("Glass Harbor (Mayday)", ("Glass Harbor (Mayday)", None)),
        ("1989", ("1989", None)),
    ],
)
def test_when_a_record_came_out(name, expected):
    assert split_folder_year(name) == expected


def test_a_disc_counted_in_words_and_a_record_called_volume_one():
    assert [disc_folder_number(name) for name in ("Disc One", "CD II", "Disc 1 of 2", "Disc One - Morning")] == [1, 2, 1, 1]
    # Folders named after the medium, as a tagger files a box set.
    media = ("Digital Media 03", "Enhanced CD 01", "12 Vinyl 02", '7" Vinyl 1', "Hybrid SACD 1", "Blu-ray 2", "DVD-Video 01")
    assert [disc_folder_number(name) for name in media] == [3, 1, 2, 1, 1, 2, 1]
    # …and what records are called.
    assert not any(is_disc_folder(name) for name in ("Tape 2", "LP 1", "Digital 3", "Video 2", "Media 2", "Vinyl"))
    assert split_disc_suffix("Glass Harbor (Disc 1 of 2)") == ("Glass Harbor", 1)
    assert split_disc_suffix("Glass Harbor Disc Two") == ("Glass Harbor", 2)
    # "Volume One", "Part Two": what records are called.
    assert not is_disc_folder("Volume One")
    assert not is_disc_folder("Part Two")
    assert split_disc_suffix("Mercy Disco") == ("Mercy Disco", None)


@pytest.mark.parametrize(
    "path, expected",
    [
        # (artist, album, year, disc)
        # A year between dashes with no spaces around them.
        ("Marlow Finch-Glass Harbor-2004/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, None)),
        ("Marlow Finch-2004-Glass Harbor/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, None)),
        ("Marlow Finch/Glass Harbor_2004/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, None)),
        # …and a dash that is part of a name.
        ("Marlow Finch/Blink-182/01.mp3", ("Marlow Finch", "Blink-182", None, None)),
        ("Marlow Finch/Best of 1999-2004/01.mp3", ("Marlow Finch", "Best of 1999-2004", None, None)),
        # What a release is labelled with, as a field or after the year.
        ("Marlow Finch - Glass Harbor - 2004 - FLAC/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, None)),
        ("Marlow Finch - Glass Harbor (2004) WEB/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, None)),
        ("Marlow Finch - Glass Harbor (2004) - FLAC/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, None)),
        ("Marlow Finch - Vinyl/01.mp3", ("Marlow Finch", "Vinyl", None, None)),
        # Discs.
        ("Marlow Finch/Glass Harbor (2004)/Disc One/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, 1)),
        ("Marlow Finch/Glass Harbor (2004)/Digital Media 03/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, 3)),
        ("Marlow Finch/Glass Harbor (2004) CD1/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, 1)),
        ("Marlow Finch/Glass Harbor (2004)/Glass Harbor - CD2/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, 2)),
        # A folder that says again what the two above it say.
        ("Marlow Finch/Glass Harbor (2004)/Marlow Finch - Glass Harbor/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, None)),
        # …but a record named after its artist is a record.
        ("Marlow Finch/Marlow Finch/01.mp3", ("Marlow Finch", "Marlow Finch", None, None)),
        ("Marlow Finch/Marlow Finch II/01.mp3", ("Marlow Finch", "Marlow Finch II", None, None)),
        # The artist's name again, and a mark no name has in it.
        ("Marlow Finch/Marlow Finch_Glass Harbor_2004/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, None)),
        ("Marlow Finch/Marlow Finch 2004 Glass Harbor/01.mp3", ("Marlow Finch", "Glass Harbor", 2004, None)),
        # An artist's folder, told apart or decorated.
        ("Marlow Finch [UK]/Glass Harbor/01.mp3", ("Marlow Finch", "Glass Harbor", None, None)),
        ("Marlow Finch (band)/Glass Harbor/01.mp3", ("Marlow Finch", "Glass Harbor", None, None)),
        ("Artists/Marlow Finch/Glass Harbor/01.mp3", ("Marlow Finch", "Glass Harbor", None, None)),
        # With nobody known, these are what they are called.
        ("Stand by Me/01.mp3", (None, "Stand by Me", None, None)),
        ("Summer 2004 Tour/01.mp3", (None, "Summer 2004 Tour", None, None)),
    ],
)
def test_a_record_folder_with_nothing_known(path, expected):
    parts = parse_folders(f"/library/{path}", "/library")
    assert (parts.artist, parts.album, parts.year, parts.disc_number) == expected


@pytest.mark.parametrize(
    "path",
    [
        "Glass Harbor by Marlow Finch/01.mp3",
        "Glass Harbor (Marlow Finch)/01.mp3",
        "Glass Harbor - Marlow Finch/01.mp3",
        "Glass Harbor (2004) - Marlow Finch/01.mp3",
        "Marlow Finch 2004 Glass Harbor/01.mp3",
        "[Marlow Finch] Glass Harbor/01.mp3",
        "Marlow Finch-Glass Harbor/01.mp3",
    ],
)
def test_a_record_folder_written_any_way_round_once_the_artist_is_known(path):
    context = FolderContext(stems=("01",), known=KnownNames(["Marlow Finch"]))
    parts = parse_folders(f"/library/{path}", "/library", context)
    assert (parts.artist, parts.album) == ("Marlow Finch", "Glass Harbor")


def _tree(root: Path, folders: list[str]) -> FolderContext:
    for folder in folders:
        (root / folder).mkdir(parents=True, exist_ok=True)
    return FolderContext(stems=("01",), tree=FolderTree())


def test_a_bare_year_on_a_folder_is_a_year_where_the_library_is_filed_that_way(tmp_path):
    # Two of an artist's records dated the same way.
    context = _tree(tmp_path / "a", ["Marlow Finch/2004 Glass Harbor", "Marlow Finch/2006 Low Tide"])
    parts = parse_folders(str(tmp_path / "a/Marlow Finch/2004 Glass Harbor/01.mp3"), str(tmp_path / "a"), context)
    assert (parts.artist, parts.album, parts.year) == ("Marlow Finch", "Glass Harbor", 2004)

    # One record each, and the artists around it are filed the same way.
    context = _tree(tmp_path / "b", ["Marlow Finch/2004 Glass Harbor", "Ada Vale/2006 Low Tide", "Juno Reyes/1999 Kerosene"])
    parts = parse_folders(str(tmp_path / "b/Marlow Finch/2004 Glass Harbor/01.mp3"), str(tmp_path / "b"), context)
    assert (parts.album, parts.year) == ("Glass Harbor", 2004)

    # One record by itself: "1989 Was Loud" may be what it is called.
    context = _tree(tmp_path / "c", ["Marlow Finch/1989 Was Loud"])
    parts = parse_folders(str(tmp_path / "c/Marlow Finch/1989 Was Loud/01.mp3"), str(tmp_path / "c"), context)
    assert (parts.album, parts.year) == ("1989 Was Loud", None)

    # A year at the end takes more agreement: "Ibiza Annual 2004" is a name.
    context = _tree(tmp_path / "d", ["Marlow Finch/Glass Harbor 2004", "Ada Vale/Low Tide 2006"])
    parts = parse_folders(str(tmp_path / "d/Marlow Finch/Glass Harbor 2004/01.mp3"), str(tmp_path / "d"), context)
    assert (parts.album, parts.year) == ("Glass Harbor 2004", None)
    context = _tree(tmp_path / "e", ["Marlow Finch/Glass Harbor 2004", "Ada Vale/Low Tide 2006", "Juno Reyes/Kerosene 1999"])
    parts = parse_folders(str(tmp_path / "e/Marlow Finch/Glass Harbor 2004/01.mp3"), str(tmp_path / "e"), context)
    assert (parts.album, parts.year) == ("Glass Harbor", 2004)


def test_nothing_outside_the_library_is_listed(tmp_path):
    # A record at the top of the library has no artists' folders around it
    # to ask: the folders beside the library are not the library's.
    (tmp_path / "library" / "2004 Glass Harbor").mkdir(parents=True)
    (tmp_path / "elsewhere" / "2006 Low Tide").mkdir(parents=True)
    (tmp_path / "elsewhere" / "1999 Kerosene").mkdir(parents=True)
    tree = FolderTree()
    context = FolderContext(stems=("01",), tree=tree)
    parts = parse_folders(str(tmp_path / "library/2004 Glass Harbor/01.mp3"), str(tmp_path / "library"), context)
    assert parts.year is None
    assert all(str(tmp_path / "library") in folder for folder in tree._folders)


# --- A tag that lost a character -----------------------------------------------


def test_a_tag_with_a_lost_character_is_mended_from_the_name_and_never_guessed(tmp_path):
    from app.services.track_resolution import resolve_track_fields

    library = tmp_path / "library"
    path = library / "Måne Vintern" / "Über Nacht (2004)" / "Måne Vintern - Über Nacht - 03 - Señal.flac"
    damaged = {"artist": "M\ufffdne Vintern", "album": "\ufffdber Nacht", "title": "Se\ufffdal", "track_number": 3}
    read = resolve_track_fields(dict(damaged), str(path), str(library))
    assert (read["artist"], read["album"], read["title"]) == ("Måne Vintern", "Über Nacht", "Señal")

    # Nothing beside it spells the same thing whole: the tag stays as it is.
    elsewhere = library / "Downloads" / "track.flac"
    kept = resolve_track_fields(dict(damaged), str(elsewhere), str(library))
    assert kept["artist"] == "M\ufffdne Vintern"
    # A tag that is mostly lost is not enough to go on: the folder's artist
    # may be someone else.
    mostly = dict(damaged, artist="\ufffd\ufffd\ufffd\ufffdn")
    assert resolve_track_fields(mostly, str(path), str(library))["artist"] == "\ufffd\ufffd\ufffd\ufffdn"
    # A name that is something else is not taken for it.
    other = library / "Mine Vintner" / "Uber Nachte" / "03 - Sedan.flac"
    assert resolve_track_fields(dict(damaged), str(other), str(library))["album"] == "\ufffdber Nacht"


# --- A scan, end to end -------------------------------------------------------


def test_the_folders_year_stands_before_one_on_a_files_name(db_session_factory, tmp_path, monkeypatch):
    from app.models.track import Track
    from app.services import scanner

    library = tmp_path / "library"
    names = ("Orla Whitcombe - Tidewater 01 Saltmarsh (2011)", "Orla Whitcombe - Tidewater 02 Reedbed", "Orla Whitcombe - Tidewater 03 Low Bridge")
    for name in names:
        target = library / "Orla Whitcombe" / "Tidewater (2004)" / f"{name}.mp3"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(FIXTURES / "untagged.mp3", target)
        # Every file its own length, so none is taken for a copy of another.
        with target.open("ab") as handle:
            handle.write(bytes(len(name)))
    monkeypatch.setattr(scanner, "start_musicbrainz_backfill_background", lambda: False)
    scanner.scan_directory(str(library), limit=100)

    db = db_session_factory()
    try:
        rows = db.query(Track).filter(Track.file_path.like(f"{library}%")).order_by(Track.track_number).all()
        read = [(row.artist, row.album, row.title, row.track_number, row.year) for row in rows]
    finally:
        db.close()
    assert read == [
        ("Orla Whitcombe", "Tidewater", "Saltmarsh (2011)", 1, 2004),
        ("Orla Whitcombe", "Tidewater", "Reedbed", 2, 2004),
        ("Orla Whitcombe", "Tidewater", "Low Bridge", 3, 2004),
    ]
