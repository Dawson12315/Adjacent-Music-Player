"""Rules that came out of naming conventions the scanner had not been shown.

A set of 120 libraries, each named the way one program, shop or habit names
files, was written by someone who had not seen the scanner and scanned
without its tags. What it got wrong was put right as general rules, and
these hold each of them beside the name that looks the same and must be
left alone. (A second, a third, a fourth and a fifth set did the same, in
test_scanner_unshown_second.py, test_scanner_unshown_third.py,
test_scanner_unshown_fourth.py and test_scanner_unshown_fifth.py; a sixth,
scanned once and never read, measures them all: see docs/library-scan.md.)

Every name here is invented.
"""

from pathlib import Path

import pytest

from app.services.filename_metadata import (
    FolderContext,
    FolderTree,
    KnownNames,
    parse_filename,
    parse_folders,
    strip_name_junk,
)
from app.services.track_resolution import resolve_track_fields


def _read(name: str, context: FolderContext | None = None) -> tuple:
    parts = parse_filename(f"/library/x/{name}.mp3", context)
    return (parts.artist, parts.album, parts.title, parts.track_number, parts.disc_number)


def _folder(names: tuple, **known) -> dict:
    context = FolderContext(stems=names, **known)
    return {name: _read(name, context) for name in names}


def _tree(base: Path, *paths: str) -> None:
    for path in paths:
        target = base / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()


def _context(target: Path, **known) -> FolderContext:
    folder = target.parent
    return FolderContext(
        stems=tuple(sorted(entry.stem for entry in folder.iterdir() if entry.is_file())),
        subfolders=tuple(sorted(entry.name for entry in folder.iterdir() if entry.is_dir())),
        tree=FolderTree(),
        **known,
    )


def _folders(base: Path, path: str, **known):
    _tree(base, path)
    target = base / path
    return parse_folders(str(target), str(base), _context(target, **known))


def _resolved(base: Path, path: str, **known) -> dict:
    target = base / path
    return resolve_track_fields({}, str(target), str(base), context=_context(target, **known))


# --- What a name is written with ----------------------------------------------


def test_numbers_and_brackets_typed_full_width_are_read_and_the_letters_are_left():
    read = _folder(("０１．Salt", "０２．Ember", "０３．Low Tide"))
    assert read["０１．Salt"] == (None, None, "Salt", 1, None)
    assert read["０３．Low Tide"] == (None, None, "Low Tide", 3, None)
    # A title typed that way is how it is styled.
    assert _read("Marlow Finch - ＳＡＬＴ")[:3] == ("Marlow Finch", None, "ＳＡＬＴ")


def test_a_name_saved_the_way_an_address_writes_it_is_read_as_what_it_says():
    assert _read("Marlow%20Finch%20-%20Salt%20%28Live%29")[:3] == ("Marlow Finch", None, "Salt (Live)")
    # A name with spaces in it is not an address.
    assert _read("Marlow Finch - 100%20 Proof")[2] == "100%20 Proof"


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Marlow Finch - Salt [98 BPM]", ("Marlow Finch", "Salt")),
        ("Marlow Finch - Salt [Free DL]", ("Marlow Finch", "Salt")),
        ("Marlow Finch - Salt [OUT NOW]", ("Marlow Finch", "Salt")),
        ("Premiere_ Marlow Finch - Salt", ("Marlow Finch", "Salt")),
        ("songbarn.net_Marlow_Finch_-_Salt", ("Marlow Finch", "Salt")),
        ("4417802_Marlow_Finch_-_Salt", ("Marlow Finch", "Salt")),
        # The id an older downloader joins to the end with a bare dash.
        ("Marlow Finch - Salt (Official Video)-dQ7xLm2pK9s", ("Marlow Finch", "Salt")),
        ("Marlow Finch - Salt-aB3dE5fG7hI", ("Marlow Finch", "Salt")),
        # A word of eleven letters after a dash is a word.
        ("Marlow Finch - Salt-Lighthouses", ("Marlow Finch", "Salt-Lighthouses")),
        # What a bracket says about the song stays.
        ("Marlow Finch - Salt [Live]", ("Marlow Finch", "Salt [Live]")),
    ],
)
def test_what_a_download_or_a_shop_leaves_on_a_name(name, expected):
    assert (_read(name)[0], _read(name)[2]) == expected


def test_a_key_and_a_tempo_together_at_one_end_are_neither_a_number_nor_a_name():
    assert _read("8A - 124 - Marlow Finch - Salt") == ("Marlow Finch", None, "Salt", None, None)
    assert _read("Marlow Finch - Salt - 124 - 8A") == ("Marlow Finch", None, "Salt", None, None)
    # One of them alone may be anything: nothing is dropped.
    assert "124" in " ".join(str(part) for part in _read("124 - Marlow Finch - Salt"))


def test_a_field_that_says_nothing_is_known_names_no_artist():
    assert _read("NA - Marlow Finch - Salt")[:3] == ("Marlow Finch", None, "Salt")


def test_what_only_a_copy_is_called_is_dropped_wherever_it_stands():
    assert _read("Copy of Marlow Finch - Salt")[:3] == ("Marlow Finch", None, "Salt")
    assert _read("Marlow Finch - Salt - Copy")[:3] == ("Marlow Finch", None, "Salt")
    # A second download, on a name with no track number in front.
    assert _read("Marlow Finch - Salt (1)")[:3] == ("Marlow Finch", None, "Salt")
    # On a numbered track of a record it may be what the track is called.
    read = _folder(("01 Salt", "02 Ember", "03 Intro (2)"))
    assert read["03 Intro (2)"] == (None, None, "Intro (2)", 3, None)


# --- Numbers --------------------------------------------------------------------


def test_a_run_of_numbers_with_no_gap_is_a_record_s_wherever_it_starts():
    read = _folder(("8 Salt", "9 Ember", "10 Low Tide", "11 Lanterns"))
    assert read["8 Salt"] == (None, None, "Salt", 8, None)
    assert read["11 Lanterns"] == (None, None, "Lanterns", 11, None)
    # Numbers that are part of what songs are called do not run.
    loose = _folder(("7 Years", "99 Problems", "1979", "Salt"))
    assert loose["7 Years"][2] == "7 Years"
    assert loose["99 Problems"][2] == "99 Problems"


def test_a_folder_numbered_three_digits_wide_goes_past_a_hundred():
    names = ("001 - Ada Vale - Salt", "002 - Tin Weather - Ember", "099 - Sister Juniper - Glass", "100 - Marlow Finch - Low Tide")
    read = _folder(names)
    assert read[names[3]] == ("Marlow Finch", None, "Low Tide", 100, None)
    assert read[names[0]] == ("Ada Vale", None, "Salt", 1, None)
    # Without the padded ones beside it, a hundred is not a position.
    alone = _folder(("100 - Marlow Finch - Low Tide", "Ada Vale - Salt", "Tin Weather - Ember"))
    assert alone["100 - Marlow Finch - Low Tide"][3] is None


def test_a_number_between_bare_dashes_is_the_track_s_and_the_dash_before_it_a_separator():
    names = ("Marlow Finch-Glass Harbor-01-Salt", "Marlow Finch-Glass Harbor-02-Ember", "Marlow Finch-Glass Harbor-03-Low Tide")
    read = _folder(names)
    assert read[names[0]] == ("Marlow Finch", "Glass Harbor", "Salt", 1, None)
    assert read[names[2]] == ("Marlow Finch", "Glass Harbor", "Low Tide", 3, None)
    # A dash in a name typed without a space is in a word.
    joined = _folder(("Ada-Vale-01-Salt and Iron", "Ada-Vale-02-Ember Days", "Ada-Vale-03-Low Tide"))
    assert joined["Ada-Vale-01-Salt and Iron"] == ("Ada-Vale", None, "Salt and Iron", 1, None)


def test_the_name_in_front_of_another_s_number_says_where_a_longer_one_is_cut():
    names = (
        "Marlow Finch-01-Salt", "Marlow Finch-02-Ember", "Marlow Finch-03-Lanterns",
        "Marlow Finch-Glass Harbor-01-Low Tide", "Ada Vale-Tin Weather-Iron Days-01-Glass",
    )
    read = _folder(names)
    assert read["Marlow Finch-Glass Harbor-01-Low Tide"] == ("Marlow Finch", "Glass Harbor", "Low Tide", 1, None)
    # Two dashes and nothing known: left whole, not guessed at.
    assert read["Ada Vale-Tin Weather-Iron Days-01-Glass"][2] == "Glass"
    assert read["Ada Vale-Tin Weather-Iron Days-01-Glass"][1] is None


def test_letters_from_a_on_are_a_record_s_sides():
    assert _folder(("A - Salt", "B - Ember")) == {"A - Salt": (None, None, "Salt", 1, None), "B - Ember": (None, None, "Ember", 2, None)}
    # Not from A on: something else.
    assert _folder(("A - Salt", "C - Ember"))["C - Ember"][3] is None


# --- Which field is which ---------------------------------------------------------


def test_a_record_of_many_artists_that_carries_its_label_first():
    names = (
        "Harrow Records - Tape Two - 01 Ada Vale - Low Tide",
        "Harrow Records - Tape Two - 02 Marlow Finch - Salt",
        "Harrow Records - Tape Two - 03 Tin Weather - Glass",
    )
    read = _folder(names)
    assert read[names[0]] == ("Ada Vale", "Tape Two", "Low Tide", 1, None)
    assert read[names[1]] == ("Marlow Finch", "Tape Two", "Salt", 2, None)
    # An artist the tags beside it name stays the artist, whatever follows.
    kept = _folder(names, tag_artists=("Harrow Records",))
    assert kept[names[0]][0] == "Harrow Records"


def test_the_record_said_again_beside_the_artist():
    read = _folder(
        ("Marlow Finch (Glass Harbor) - 01 - Salt", "Marlow Finch (Glass Harbor) - 02 - Ember"),
        folder_artist="Marlow Finch",
        folder_album="Glass Harbor",
    )
    assert read["Marlow Finch (Glass Harbor) - 01 - Salt"] == ("Marlow Finch", "Glass Harbor", "Salt", 1, None)
    # A bracket that is not the record is part of the name.
    other = _folder(("Marlow Finch (Trio) - 01 - Salt", "Marlow Finch (Trio) - 02 - Ember"), folder_album="Glass Harbor")
    assert other["Marlow Finch (Trio) - 01 - Salt"][0] == "Marlow Finch (Trio)"


def test_a_work_and_its_movement_are_a_title_not_an_artist_and_a_title():
    names = ("01 Concerto No. 1 in G - I. Allegro", "02 Concerto No. 1 in G - II. Adagio", "03 Concerto No. 1 in G - III. Rondo")
    read = _folder(names, folder_artist="Ines Carvalho", folder_album="Concerto No. 1 (Harrow Philharmonic, 1987)")
    assert read[names[0]] == (None, None, "Concerto No. 1 in G - I. Allegro", 1, None)
    # The same names in a folder that is some other record: "Artist -
    # Title" is how names are written.
    other = _folder(names, folder_artist="Ines Carvalho", folder_album="Glass Harbor")
    assert other[names[0]][0] == "Concerto No. 1 in G"


def test_a_record_s_name_with_its_disc_on_it_is_still_the_record():
    names = (
        "01 - Marlow Finch - Glass Harbor (Disc 2) - Salt",
        "02 - Marlow Finch - Glass Harbor (Disc 2) - Ember",
        "03 - Marlow Finch - Glass Harbor (Disc 2) - Low Tide",
    )
    read = _folder(names, folder_artist="Marlow Finch", folder_album="Glass Harbor")
    assert read[names[0]] == ("Marlow Finch", "Glass Harbor", "Salt", 1, 2)


def test_a_guest_on_one_song_of_an_artist_s_record():
    names = ("01. Salt", "02. Ember", "03. Marlow Finch & Ada Vale - Low Tide")
    read = _folder(names, folder_artist="Marlow Finch", folder_album="Glass Harbor")
    assert read[names[2]] == ("Marlow Finch & Ada Vale", None, "Low Tide", 3, None)
    # Two people neither of whom the folder names: a title with a dash.
    other = ("01. Salt", "02. Ember", "03. Ada Vale & Tin Weather - Low Tide")
    assert _folder(other, folder_artist="Marlow Finch", folder_album="Glass Harbor")[other[2]] == (
        None, None, "Ada Vale & Tin Weather - Low Tide", 3, None,
    )


def test_a_name_typed_tight_beside_names_that_carry_the_same_artist():
    names = ("Marlow Finch - Salt", "Marlow Finch - Ember", "Marlow Finch-Low Tide")
    read = _folder(names)
    assert read["Marlow Finch-Low Tide"][:3] == ("Marlow Finch", None, "Low Tide")
    # Nothing beside it names anybody: the dash is left in the title.
    assert _read("Stoneham-Low Tide")[:3] == (None, None, "Stoneham-Low Tide")


def test_the_name_a_release_ends_in_is_no_part_of_a_title():
    names = ("01-marlow_finch-salt-mossa", "02-marlow_finch-ember-mossa", "03-marlow_finch-low_tide-mossa")
    read = _folder(names, folder_name="Marlow_Finch-Glass_Harbor-2004-MOSSA")
    assert read[names[0]][2] == "Salt"
    assert read[names[2]][2] == "Low Tide"
    # The folder does not end in it: it is part of what the files say.
    other = _folder(names, folder_name="Marlow_Finch-Glass_Harbor-2004-QLT")
    assert other[names[0]][2] != "Salt"


# --- Folders --------------------------------------------------------------------


@pytest.mark.parametrize(
    "folder, album, year, disc",
    [
        ("Glass Harbor [CD2]", "Glass Harbor", None, 2),
        ("Glass Harbor (2004) [CD 2]", "Glass Harbor", 2004, 2),
        ("Glass Harbor [24B-96kHz]", "Glass Harbor", None, None),
        ("Glass Harbor [MP3 320K]", "Glass Harbor", None, None),
        ("Glass Harbor [7 Inch Vinyl]", "Glass Harbor", None, None),
        ("Glass Harbor [248113907]", "Glass Harbor", None, None),
        ("Glass Harbor [HBR003]", "Glass Harbor", None, None),
        ("Glass Harbor（２００４）", "Glass Harbor", 2004, None),
        ("[2015.08.12] Glass Harbor", "Glass Harbor", 2015, None),
        # What an edition is called stays.
        ("Glass Harbor [Deluxe]", "Glass Harbor [Deluxe]", None, None),
        ("Glass Harbor (Live at Harrow)", "Glass Harbor (Live at Harrow)", None, None),
    ],
)
def test_what_a_record_s_folder_is_labelled_with(tmp_path, folder, album, year, disc):
    parts = _folders(tmp_path, f"Marlow Finch/{folder}/01 Salt.mp3")
    assert (parts.artist, parts.album, parts.year, parts.disc_number) == ("Marlow Finch", album, year, disc)


@pytest.mark.parametrize(
    "folder, expected",
    [
        ("(Post-Rock) Marlow Finch - Glass Harbor - 2010, FLAC (tracks+.cue), lossless", ("Marlow Finch", "Glass Harbor", 2010)),
        ("(Folk) [CD] Marlow Finch - Glass Harbor - 2008, MP3, 320 kbps", ("Marlow Finch", "Glass Harbor", 2008)),
        ("[Marlow Finch] Glass Harbor", ("Marlow Finch", "Glass Harbor", None)),
        ("Marlow_Finch-Glass_Harbor-(HBR003)-WEB-2019-MOSSA", ("Marlow Finch", "Glass Harbor", 2019)),
        ("Marlow_Finch-Glass_Harbor-2CD-2003-MOSSA", ("Marlow Finch", "Glass Harbor", 2003)),
        # "Taylor Swift - 1989", where the year is written too.
        ("Marlow Finch - 1957 (2003)", ("Marlow Finch", "1957", 2003)),
        # A format in square brackets is not whose record it is.
        ("[FLAC] Glass Harbor", (None, "Glass Harbor", None)),
        ("[Folk] Glass Harbor", (None, "[Folk] Glass Harbor", None)),
    ],
)
def test_a_folder_that_names_the_artist_and_the_record_under_its_labels(tmp_path, folder, expected):
    _tree(tmp_path, f"{folder}/02 Ember.mp3", f"{folder}/03 Low Tide.mp3")
    parts = _folders(tmp_path, f"{folder}/01 Salt.mp3")
    assert (parts.artist, parts.album, parts.year) == expected


def test_shelves_that_are_stepped_over(tmp_path):
    # The channel a video site keeps an artist's records on.
    parts = _folders(tmp_path, "Marlow Finch - Topic/Glass Harbor/01 Salt.mp3")
    assert (parts.artist, parts.album) == ("Marlow Finch", "Glass Harbor")
    # The same record in another format, inside the record's folder.
    parts = _folders(tmp_path, "Ada Vale/Low Tide Season/MP3 320/01 Salt.mp3")
    assert (parts.artist, parts.album) == ("Ada Vale", "Low Tide Season")
    # Songs that belong to no record, one folder per artist.
    parts = _folders(tmp_path, "Non-Album/Tin Weather/Salt.mp3")
    assert (parts.artist, parts.album) == ("Tin Weather", None)
    # The folder a player files songs in when it knows no record for them.
    parts = _folders(tmp_path, "Music/Sister Juniper/Unknown Album/Salt.mp3")
    assert (parts.artist, parts.album) == ("Sister Juniper", None)
    # Where files were taken from or are kept: no record.
    for shelf in ("Crate", "DJ Pool", "SoundCloud", "shared"):
        parts = _folders(tmp_path, f"{shelf}/Ada Vale - Salt.mp3")
        assert (parts.artist, parts.album) == (None, None), shelf


def test_one_disc_s_songs_that_a_ripper_knew_no_names_for_stay_together(tmp_path):
    parts = _folders(tmp_path, "Unknown Artist/Unknown Album (3-14-2009 6-22-41 PM)/01 Track 1.mp3")
    assert (parts.artist, parts.album) == (None, "Unknown Album (3-14-2009 6-22-41 PM)")


def test_a_library_filed_by_the_kind_of_release(tmp_path):
    path = "ep/Marlow Finch - Glass Harbor/01. Marlow Finch - Salt.flac"
    _tree(tmp_path, path, "ep/Marlow Finch - Glass Harbor/02. Marlow Finch - Ember.flac", "album/Ada Vale - Low Tide Season/01. Ada Vale - Iron.flac")
    read = _resolved(tmp_path, path)
    assert (read["artist"], read["album"], read["title"], read["track_number"]) == ("Marlow Finch", "Glass Harbor", "Salt", 1)
    # An artist the library has by that name keeps their folder.
    _tree(tmp_path, "Demos/Glass Harbor/01 Salt.mp3", "Demos/Glass Harbor/02 Ember.mp3")
    target = tmp_path / "Demos/Glass Harbor/01 Salt.mp3"
    parts = parse_folders(str(target), str(tmp_path), _context(target, known=KnownNames(["Demos"])))
    assert (parts.artist, parts.album) == ("Demos", "Glass Harbor")


def test_a_soundtrack_s_folder_names_the_record_not_an_artist(tmp_path):
    name = "Port Aldry - Original Motion Picture Soundtrack"
    parts = _folders(tmp_path, f"Various Artists/{name}/01 - Salt.mp3")
    assert (parts.artist, parts.album, parts.various) == (None, name, True)
    parts = _folders(tmp_path, f"{name}/01 - Salt.mp3")
    assert (parts.artist, parts.album) == (None, name)
    # Anything else on a shelf of records by many people is a record's
    # whole name too; off it, "Artist - Album" is how a folder is written.
    parts = _folders(tmp_path, "Various Artists/Harrow Records - Tape Two/01 - Salt.mp3")
    assert (parts.artist, parts.album) == (None, "Harrow Records - Tape Two")
    parts = _folders(tmp_path, "Marlow Finch - Glass Harbor/01 - Salt.mp3")
    assert (parts.artist, parts.album) == ("Marlow Finch", "Glass Harbor")


def test_a_playlist_s_folder_is_no_record_and_its_numbers_are_the_list_s(tmp_path):
    paths = [
        "Playlists/Sunday Morning/001 - Ada Vale - Salt.mp3",
        "Playlists/Sunday Morning/002 - Marlow Finch - Ember.mp3",
        "Playlists/Sunday Morning/003 - Tin Weather - Glass.mp3",
    ]
    _tree(tmp_path, *paths)
    read = _resolved(tmp_path, paths[1])
    assert (read["artist"], read["title"], read["album"], read["track_number"]) == ("Marlow Finch", "Ember", None, 0)


def test_junk_rules_leave_a_tag_alone():
    # A title that came from a tag is somebody's typing: only whole
    # download brackets go from it, as before.
    assert strip_name_junk("Copy of Salt", tagged=True) == "Copy of Salt"
    assert strip_name_junk("Premiere: Salt", tagged=True) == "Premiere: Salt"
    assert strip_name_junk("songbarn.net Salt", tagged=True) == "songbarn.net Salt"
