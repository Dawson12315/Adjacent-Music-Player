"""Rules that came out of a second set of naming conventions.

Sixty more libraries, named the ways the first set had not covered
(labels' numbers, recorders, download programs' folders, other scripts,
names damaged in transit), were written by someone who had seen neither
the scanner nor the first round of rules. The scanner was run on them
once and scored before anything was changed; what it got wrong was then
put right as general rules. These hold each rule beside the name that
looks the same and must be left alone. (The third set, which measured
them, has since been read too: see test_scanner_unshown_third.py and
docs/library-scan.md.)

Every name here is invented.
"""

from pathlib import Path

import pytest

from app.services.filename_metadata import FolderContext, FolderTree, parse_filename, split_folder_year
from app.services.track_resolution import resolve_track_fields


def _read(name: str, context: FolderContext | None = None) -> tuple:
    parts = parse_filename(f"/library/x/{name}.mp3", context)
    return (parts.artist, parts.album, parts.title, parts.track_number, parts.disc_number)


def _folder(names: tuple, **known) -> dict:
    context = FolderContext(stems=names, **known)
    return {name: _read(name, context) for name in names}


def _resolved(base: Path, paths: list, which: int = 0) -> tuple:
    """The row of one file in a library made of `paths` (empty files)."""
    for path in paths:
        target = base / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()
    target = base / paths[which]
    folder = target.parent
    context = FolderContext(
        stems=tuple(sorted(entry.stem for entry in folder.iterdir() if entry.is_file())),
        subfolders=tuple(sorted(entry.name for entry in folder.iterdir() if entry.is_dir())),
        tree=FolderTree(),
    )
    row = resolve_track_fields({}, str(target), str(base), context=context)
    return (row["artist"], row["album"], row["title"], row["track_number"] or None, row.get("year"))


# --- What stands in front of a record's name and is no part of it --------------


def test_the_order_somebody_keeps_an_artists_records_in_is_not_a_name(tmp_path):
    paths = ["Marlow Finch/01 - Glass Harbor/01 Salt.mp3", "Marlow Finch/02 - Low Tide/01 Reeds.mp3"]
    assert _resolved(tmp_path, paths)[:3] == ("Marlow Finch", "Glass Harbor", "Salt")
    assert _resolved(tmp_path, paths, 1)[:3] == ("Marlow Finch", "Low Tide", "Reeds")


def test_a_number_that_is_an_acts_name_stays_one(tmp_path):
    # Nothing above it, and nothing beside it counted the same way.
    assert _resolved(tmp_path, ["311 - Glass Harbor/01 Salt.mp3"])[:2] == ("311", "Glass Harbor")


def test_a_number_before_the_artist_is_a_place_where_the_folders_beside_it_count_on(tmp_path):
    paths = ["03 Marlow Finch - Glass Harbor/01 Salt.mp3", "04 Ada Vale - Low Tide/01 Reeds.mp3"]
    assert _resolved(tmp_path, paths)[:2] == ("Marlow Finch", "Glass Harbor")
    assert _resolved(tmp_path, paths, 1)[:2] == ("Ada Vale", "Low Tide")


def test_the_same_number_on_every_folder_is_part_of_a_name(tmp_path):
    paths = ["10 Years - Glass Harbor/01 Salt.mp3", "10 Years - Low Tide/01 Reeds.mp3"]
    assert _resolved(tmp_path, paths)[:2] == ("10 Years", "Glass Harbor")


@pytest.mark.parametrize(
    "folder, expected",
    [
        # What a label files a record under.
        ("[HBR012] Marlow Finch - Glass Harbor (2004)", ("Marlow Finch", "Glass Harbor", 2004)),
        ("HBR027 - Marlow Finch - Glass Harbor", ("Marlow Finch", "Glass Harbor", None)),
        # What kind of release it is.
        ("[EP] Marlow Finch – Glass Harbor [FLAC 24bit]", ("Marlow Finch", "Glass Harbor", None)),
        ("[Album] Marlow Finch - Glass Harbor (2019.03.14) [MP3 320k]", ("Marlow Finch", "Glass Harbor", 2019)),
        # A date in the same place is the record's.
        ("[2015.08.12] Marlow Finch - Glass Harbor [FLAC]", ("Marlow Finch", "Glass Harbor", 2015)),
        # A kind of music after the year, a format with no bracket round it.
        ("Marlow Finch - Glass Harbor (2011) - Indie Folk", ("Marlow Finch", "Glass Harbor", 2011)),
        ("Marlow Finch - Glass Harbor 2009 320kbps", ("Marlow Finch", "Glass Harbor", 2009)),
        ("Marlow Finch - Glass Harbor @320", ("Marlow Finch", "Glass Harbor", None)),
        ("Marlow Finch - Glass Harbor (2012) FLAC", ("Marlow Finch", "Glass Harbor", 2012)),
        # A year at the end with nothing after it may be the record's name.
        ("Marlow Finch - Harbor Annual 2004", ("Marlow Finch", "Harbor Annual 2004", None)),
        # A word that is also a format's name, in a title.
        ("Marlow Finch - Magnum Opus", ("Marlow Finch", "Magnum Opus", None)),
        # A release named without spaces: a bracket is one thing, whatever
        # dashes it has, and a size is no name.
        ("Marlow_Finch-Glass_Harbor-(HBR-044)-12INCH_VINYL-1998-GRP", ("Marlow Finch", "Glass Harbor", 1998)),
    ],
)
def test_what_a_record_folder_is_labelled_with(tmp_path, folder, expected):
    read = _resolved(tmp_path, [f"{folder}/01 Salt.mp3", f"{folder}/02 Ember.mp3", f"{folder}/03 Kelp.mp3"])
    assert (read[0], read[1], read[4]) == expected


def test_a_year_counted_the_thai_way_is_read_on_a_thai_name_only():
    assert split_folder_year("ท่าเรือแก้ว (2558)") == ("ท่าเรือแก้ว", 2015)
    assert split_folder_year("Glass Harbor (2558)") == ("Glass Harbor (2558)", None)


def test_a_record_named_in_the_marks_a_title_is_quoted_in(tmp_path):
    assert _resolved(tmp_path, ["纸船乐团《玻璃港》(2013)/01.盐.mp3"]) == ("纸船乐团", "玻璃港", "盐", 1, 2013)


def test_a_name_written_the_way_an_address_is_has_dashes_for_spaces(tmp_path):
    read = _resolved(tmp_path, ["glass-harbor-at-night/01 - salt.mp3", "glass-harbor-at-night/02 - ember.mp3"])
    assert (read[0], read[1].casefold()) == (None, "glass harbor at night")
    # Capitals, an underscore or a year say the dashes stand between names.
    read = _resolved(tmp_path, ["Marlow_Finch-Glass_Harbor-2004/01 Salt.mp3"])
    assert read[:2] == ("Marlow Finch", "Glass Harbor")


# --- Whether the folder above a record is its artist ---------------------------


def test_a_record_that_names_an_artist_the_files_name_too_outvotes_the_folder_above(tmp_path):
    paths = [
        "From Dave/Marlow Finch - Glass Harbor/Marlow Finch - 01 - Salt.mp3",
        "From Dave/Marlow Finch - Glass Harbor/Marlow Finch - 02 - Ember.mp3",
    ]
    assert _resolved(tmp_path, paths)[:3] == ("Marlow Finch", "Glass Harbor", "Salt")


def test_a_record_with_a_dash_in_its_name_stays_its_artists(tmp_path):
    paths = ["Ada Vale/Glass Harbor - Live/01 Salt.mp3", "Ada Vale/Glass Harbor - Live/02 Ember.mp3"]
    assert _resolved(tmp_path, paths)[:2] == ("Ada Vale", "Glass Harbor - Live")


def test_folders_that_hold_other_peoples_records_are_shelves(tmp_path):
    paths = [
        "Shared/dave/Marlow Finch - Glass Harbor/01 Salt.mp3",
        "Shared/erin/Ada Vale - Low Tide/01 Reeds.mp3",
        "Shared/erin/Tin Weather - Kelp Line/01 Foam.mp3",
    ]
    assert _resolved(tmp_path, paths)[:2] == ("Marlow Finch", "Glass Harbor")
    assert _resolved(tmp_path, paths, 2)[:2] == ("Tin Weather", "Kelp Line")


def test_a_loose_song_on_a_shelf_of_other_peoples_records_has_no_record_and_its_own_artist(tmp_path):
    paths = ["From Dave/Marlow Finch - Kelp.mp3", "From Dave/Marlow Finch - Glass Harbor/01 Salt.mp3"]
    assert _resolved(tmp_path, paths)[:3] == ("Marlow Finch", None, "Kelp")


def test_a_record_filed_under_a_labels_number_stands_on_the_labels_shelf(tmp_path):
    read = _resolved(tmp_path, ["Harrow Records/HBR027 - Marlow Finch - Glass Harbor/01. Salt.mp3"])
    assert read[:2] == ("Marlow Finch", "Glass Harbor")
    read = _resolved(tmp_path, ["Harrow Records/[HBR012] Ada Vale - Low Tide (2004)/01 Reeds.mp3"])
    assert read[:2] == ("Ada Vale", "Low Tide")


def test_a_folder_unpacked_into_one_of_its_own_name_is_one_folder(tmp_path):
    twice = "Marlow Finch - Glass Harbor (2017)/Marlow Finch - Glass Harbor (2017)/01 - Salt.mp3"
    assert _resolved(tmp_path, [twice]) == ("Marlow Finch", "Glass Harbor", "Salt", 1, 2017)
    assert _resolved(tmp_path, ["Ada Vale - Low Tide/Low Tide/01 Reeds.flac"])[:2] == ("Ada Vale", "Low Tide")
    # A record called after its artist is two folders of one name.
    assert _resolved(tmp_path, ["Tin Weather/Tin Weather/01 Foam.flac"])[:2] == ("Tin Weather", "Tin Weather")


def test_what_a_record_keeps_apart_in_a_folder_inside_it_is_more_of_the_record(tmp_path):
    paths = ["Marlow Finch/Glass Harbor/Bonus Tracks/01 Kelp.mp3", "Marlow Finch/Glass Harbor/01 Salt.mp3"]
    assert _resolved(tmp_path, paths)[:3] == ("Marlow Finch", "Glass Harbor", "Kelp")
    # In the artist's own folder, where no songs lie, it is a record.
    paths = ["Ada Vale/Demos/01 Kelp.mp3", "Ada Vale/Low Tide/01 Reeds.mp3"]
    assert _resolved(tmp_path, paths)[:2] == ("Ada Vale", "Demos")


def test_names_written_for_sorting_are_said_the_right_way_round_where_the_shelf_is_written_so(tmp_path):
    paths = ["Finch, Marlow/Glass Harbor/01 Salt.mp3", "Vale, Ada/Low Tide/01 Reeds.mp3"]
    assert _resolved(tmp_path, paths)[:2] == ("Marlow Finch", "Glass Harbor")


def test_one_name_with_a_comma_among_others_is_left_as_it_is_written(tmp_path):
    paths = ["Finch, Marlow/Glass Harbor/01 Salt.mp3", "Tin Weather/Low Tide/01 Reeds.mp3", "Sister Juniper/Kelp/01 Foam.mp3"]
    assert _resolved(tmp_path, paths)[0] == "Finch, Marlow"


def test_a_library_filed_by_kind_of_music_has_shelves_not_artists(tmp_path):
    paths = [
        "Krautrock/Marlow Finch/Salt.ogg",
        "Krautrock/Marlow Finch/Glass Harbor/01 - Ember.ogg",
        "Ambient/Ada Vale/Low Tide/01 - Reeds.ogg",
    ]
    assert _resolved(tmp_path, paths)[:3] == ("Marlow Finch", None, "Salt")
    assert _resolved(tmp_path, paths, 1)[:2] == ("Marlow Finch", "Glass Harbor")


def test_an_act_whose_name_ends_like_a_kind_of_music_keeps_its_folder(tmp_path):
    paths = ["Bedrock/Glass Harbor/01 Salt.mp3", "Ada Vale/Low Tide/01 Reeds.mp3", "Tin Weather/Kelp/01 Foam.mp3"]
    assert _resolved(tmp_path, paths)[:2] == ("Bedrock", "Glass Harbor")


# --- Folders that name nothing ---------------------------------------------------


@pytest.mark.parametrize(
    "paths, expected",
    [
        # A program's own folder, a format's, a download folder in another language.
        (["Audacity/Marlow Finch - Glass Harbor/01-Salt.wav", "Audacity/Marlow Finch - Glass Harbor/02-Ember.wav"],
         ("Marlow Finch", "Glass Harbor", "Salt")),
        (["vorbis/Marlow Finch (2010) Glass Harbor/01 - Salt.ogg"], ("Marlow Finch", "Glass Harbor", "Salt")),
        (["下载/Marlow Finch - Salt.mp3"], ("Marlow Finch", None, "Salt")),
        (["เพลง/Marlow Finch - Salt.mp3"], ("Marlow Finch", None, "Salt")),
        (["split/Marlow Finch - 01 - Salt.mp3", "split/Marlow Finch - 02 - Ember.mp3"], ("Marlow Finch", None, "Salt")),
        (["Soulseek Downloads/complete/Marlow Finch/Glass Harbor/01 Salt.mp3"], ("Marlow Finch", "Glass Harbor", "Salt")),
        # The folders a recorder or a player counts its files into.
        (["H6/FOLDER01/ZOOM0001/ZOOM0001_LR.wav"], (None, None, "ZOOM0001 LR")),
        (["iPod_Control/Music/F17/QWMC.mp3"], (None, None, "QWMC")),
        # The same words under an artist are records.
        (["Marlow Finch/Split/01 Salt.mp3"], ("Marlow Finch", "Split", "Salt")),
        (["Marlow Finch/Complete/01 Salt.mp3"], ("Marlow Finch", "Complete", "Salt")),
        (["Marlow Finch/B52/01 Salt.mp3"], ("Marlow Finch", "B52", "Salt")),
    ],
)
def test_folders_that_name_nothing_and_the_same_words_where_they_do(tmp_path, paths, expected):
    assert _resolved(tmp_path, paths)[:3] == expected


# --- Names damaged on the way ------------------------------------------------------


def test_a_name_read_in_the_wrong_alphabet_is_read_as_it_was_written(tmp_path):
    read = _resolved(tmp_path, ["SeÃ±or Finch/CanciÃ³n del Faro/01 - MaÃ±ana.mp3"])
    assert read[:3] == ("Señor Finch", "Canción del Faro", "Mañana")


def test_a_name_that_was_read_right_is_not_touched(tmp_path):
    assert _resolved(tmp_path, ["Café Finch/Ça Ira/01 - Mañana.mp3"])[:3] == ("Café Finch", "Ça Ira", "Mañana")
    # Capitals that only look like the damage.
    assert _resolved(tmp_path, ["SÃO Finch/Glass Harbor/01 - Salt.mp3"])[0] == "SÃO Finch"


# --- What every name in a folder carries --------------------------------------------


def test_a_mark_in_capitals_on_the_end_of_every_name_is_not_in_any_title():
    names = ("01-01-Marlow_Finch-Salt-SMR", "01-02-Marlow_Finch-Ember-SMR", "01-03-Marlow_Finch-Low_Tide-SMR")
    read = _folder(names, folder_artist="Marlow Finch", folder_album="Glass Harbor")
    assert [read[name][2] for name in names] == ["Salt", "Ember", "Low Tide"]
    # Where the names end differently, each end is its own.
    names = ("01-Marlow_Finch-Salt-SMR", "02-Marlow_Finch-Ember-GRP", "03-Marlow_Finch-Low_Tide-XYZ")
    assert "SMR" in _folder(names)[names[0]][2]


def test_a_labels_number_in_front_of_every_name_goes_where_the_folder_carries_it_too():
    names = ("hbr031_01_marlow_finch_-_salt", "hbr031_02_marlow_finch_-_ember", "hbr031_03_marlow_finch_-_low_tide")
    read = _folder(names, folder_name="[hbr031] Marlow Finch - Glass Harbor")
    assert read[names[0]][2:4] == ("Salt", 1)
    assert read[names[0]][0].casefold() == "marlow finch"
    # A folder that does not carry it says nothing about what it is.
    assert _folder(names, folder_name="Glass Harbor")[names[0]][0] == "hbr031"


def test_whose_song_and_off_what_record_in_a_bracket_in_front_of_every_name():
    names = (
        "(Marlow Finch - Glass Harbor) 01 - Salt",
        "(Marlow Finch - Glass Harbor) 02 - Ember",
        "(Marlow Finch - Glass Harbor) 03 - Low Tide",
    )
    assert _folder(names)[names[2]] == ("Marlow Finch", "Glass Harbor", "Low Tide", 3, None)


def test_a_number_in_brackets_between_dashes_is_the_tracks():
    names = ("Marlow Finch - (01) - Salt", "Marlow Finch - (02) - Ember")
    assert _folder(names)[names[1]] == ("Marlow Finch", None, "Ember", 2, None)


def test_a_year_in_brackets_in_front_of_the_record_in_a_name_is_its_year():
    parts = parse_filename("/library/x/Marlow Finch - [2004] Glass Harbor - 01 - Salt.mp3")
    assert (parts.artist, parts.album, parts.title, parts.track_number, parts.year) == (
        "Marlow Finch", "Glass Harbor", "Salt", 1, 2004,
    )


@pytest.mark.parametrize("name", ["Marlow Finch - Salt [q6]", "Marlow Finch - Salt (vinyl rip)"])
def test_how_a_file_was_made_is_not_in_its_title(name):
    assert _read(name)[:3] == ("Marlow Finch", None, "Salt")
    assert _read("Marlow Finch - Salt (Q)")[2] == "Salt (Q)"


# --- Which field is the artist ------------------------------------------------------


def test_songs_with_no_number_are_by_the_names_that_come_round_again():
    names = ("Salt - Marlow Finch", "Ember - Marlow Finch", "Kelp - Ada Vale", "Foam - Ada Vale")
    read = _folder(names)
    assert read["Salt - Marlow Finch"][:3] == ("Marlow Finch", None, "Salt")
    assert read["Foam - Ada Vale"][:3] == ("Ada Vale", None, "Foam")


def test_songs_that_all_differ_in_both_places_are_written_artist_first():
    names = ("Marlow Finch - Salt", "Ada Vale - Kelp", "Tin Weather - Foam", "Sister Juniper - Reeds")
    assert _folder(names)["Ada Vale - Kelp"][:3] == ("Ada Vale", None, "Kelp")


def test_unnumbered_songs_by_a_few_people_are_theirs_whatever_the_folder_is_called():
    # A station's folder, a friend's: nothing vouches for its name.
    names = ("Marlow Finch - Salt", "Marlow Finch - Ember", "Ada Vale - Kelp", "Ada Vale - Foam")
    read = _folder(names, folder_artist="Radio Harrow", folder_album="Night Lounge")
    assert read["Marlow Finch - Ember"][:3] == ("Marlow Finch", None, "Ember")
    assert read["Ada Vale - Kelp"][:3] == ("Ada Vale", None, "Kelp")


def test_a_records_numbered_titles_with_a_dash_in_them_stay_whole():
    names = ("01 Glass Harbor - Part One", "02 Glass Harbor - Part Two", "03 Low Tide - Part One")
    read = _folder(names, folder_artist="Marlow Finch", folder_album="Suites")
    assert read[names[0]] == (None, None, "Glass Harbor - Part One", 1, None)
    # So do a work's movements, which come round again as artists do not.
    names = ("Suite in G - Allegro", "Suite in G - Andante", "Suite in D - Allegro")
    read = _folder(names, folder_artist="Marlow Finch", folder_album="Suites")
    assert read[names[1]][:3] == (None, None, "Suite in G - Andante")


def test_two_records_each_counted_from_one_in_a_folder_are_in_their_artists_folder():
    names = ("Glass Harbor - 01 - Salt", "Glass Harbor - 02 - Ember", "Low Tide - 01 - Reeds", "Low Tide - 02 - Kelp")
    read = _folder(names, possible_artist="Marlow Finch")
    assert read["Glass Harbor - 02 - Ember"] == ("Marlow Finch", "Glass Harbor", "Ember", 2, None)
    assert read["Low Tide - 01 - Reeds"] == ("Marlow Finch", "Low Tide", "Reeds", 1, None)


def test_one_name_in_front_of_the_numbers_is_still_read_as_the_artist():
    names = ("Glass Harbor - 01 - Salt", "Glass Harbor - 02 - Ember", "Glass Harbor - 03 - Reeds")
    assert _folder(names, possible_artist="Marlow Finch")[names[0]][0] == "Glass Harbor"
    # And a record of many artists counts on from one to the next.
    names = ("Marlow Finch - 01 - Salt", "Ada Vale - 02 - Reeds", "Tin Weather - 03 - Kelp")
    assert _folder(names, possible_artist="Harbour Songs")[names[1]][:3] == ("Ada Vale", None, "Reeds")


def test_a_name_in_the_brackets_east_asian_names_are_written_in():
    names = ("【风筝电台】午夜的洗衣房", "【风筝电台】七楼的月亮", "纸伞乐团 -《屋顶上的自行车》", "纸伞乐团《没有窗帘的夏天》(Live)")
    read = _folder(names)
    assert read["【风筝电台】七楼的月亮"][:3] == ("风筝电台", None, "七楼的月亮")
    assert read["纸伞乐团 -《屋顶上的自行车》"][:3] == ("纸伞乐团", None, "屋顶上的自行车")
    assert read["纸伞乐团《没有窗帘的夏天》(Live)"][:3] == ("纸伞乐团", None, "没有窗帘的夏天 (Live)")
    # One such bracket alone may be anything, and is left on the title.
    assert _folder(("【风筝电台】午夜的洗衣房", "Salt"))["【风筝电台】午夜的洗衣房"][0] is None


# --- A dash in a title is not a new field ---------------------------------------
# (The rule for a label's compilation took these for one. Found by reading
# a well-named library with its tags taken away.)


def _record(tmp_path, titles: list, disc: str = "CD 02") -> list:
    paths = [
        f"Marlow Finch/Glass Harbor (1971)/{disc}/Marlow Finch - Glass Harbor - {number:02d} - {title}.flac"
        for number, title in enumerate(titles, 1)
    ]
    return [_resolved(tmp_path, paths, which)[:4] for which in range(len(paths))]


def test_a_dash_inside_a_bracket_separates_nothing(tmp_path):
    titles = ["Salt", "Ember", "Kelp", "Tide (rehearsal take – with count-in)", "Wrack “Old Tom” (demo – other tuning)"]
    read = _record(tmp_path, titles)
    assert read[3] == ("Marlow Finch", "Glass Harbor", "Tide (rehearsal take - with count-in)", 4)
    assert read[4] == ("Marlow Finch", "Glass Harbor", "Wrack “Old Tom” (demo - other tuning)", 5)
    assert read[0] == ("Marlow Finch", "Glass Harbor", "Salt", 1)


def test_a_disc_of_concert_recordings_each_with_a_place_and_a_date_is_its_artists(tmp_path):
    titles = [
        "Salt (live at Port Aldry Hall, Aldry - 3 March 2001)",
        "Ember (live at Harrow Dome, Harrow - 9 June 2001)",
        "Kelp (live at the Quay, Stowe - 21 July 2001)",
        "Reeds #2 (live at Le Phare, Marsh - 30 August 2001)",
    ]
    read = _record(tmp_path, titles, disc="Digital Media 16")
    assert [row[0] for row in read] == ["Marlow Finch"] * 4
    assert read[1][2] == "Ember (live at Harrow Dome, Harrow - 9 June 2001)"


def test_a_few_titles_with_a_dash_among_many_without_are_titles(tmp_path):
    titles = ["Salt", "Ember", "Kelp", "Reeds", "Foam", "Tide", "Interlude 1 - Salt Again", "Interlude 2 - Ember", "Interlude 3 - Kelp"]
    read = _record(tmp_path, titles)
    assert read[6] == ("Marlow Finch", "Glass Harbor", "Interlude 1 - Salt Again", 7)
    assert read[8] == ("Marlow Finch", "Glass Harbor", "Interlude 3 - Kelp", 9)


def test_a_labels_tape_where_every_name_has_somebody_else_behind_the_number_is_still_theirs():
    names = (
        "Harrow Records - Tape Two - 01 Ada Vale - Low Tide",
        "Harrow Records - Tape Two - 02 Tin Weather - Kelp Line",
        "Harrow Records - Tape Two - 03 Sister Juniper - Foam",
    )
    read = _folder(names)
    assert read[names[0]][:4] == ("Ada Vale", "Tape Two", "Low Tide", 1)
    assert read[names[2]][:4] == ("Sister Juniper", "Tape Two", "Foam", 3)


def test_a_bracket_that_is_never_closed_joins_nothing():
    from app.services.filename_metadata import _whole_brackets

    assert _whole_brackets(("Salt (live", "Aldry", "1997)")) == ("Salt (live - Aldry - 1997)",)
    assert _whole_brackets(("Salt (", "Ember", "Kelp", "Reeds)")) == ("Salt (", "Ember", "Kelp", "Reeds)")
    assert _whole_brackets(("Salt)", "Ember (")) == ("Salt)", "Ember (")
    assert _whole_brackets(("Salt (live)", "Ember")) == ("Salt (live)", "Ember")
