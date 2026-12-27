"""Rules that came out of a third set of naming conventions.

Sixty libraries named in rarer ways (programs' default names, recorders,
placeholders in other languages, series, split records, names damaged in
transit) were written by someone who had seen neither the scanner nor the
first two sets. The scanner was run on them once, blind, and scored 35.8%;
what it got wrong was then read and put right as general rules. These hold
each rule beside the name that looks the same and must be left alone. (The
fourth set, which measured them, has since been read too: see
test_scanner_unshown_fourth.py and docs/library-scan.md.)

Every name here is invented.
"""

from pathlib import Path

import pytest

from app.services.filename_metadata import (
    FolderContext,
    FolderTree,
    _as_written,
    _DISC_AND_TRACK_ID,
    _without_template_brackets,
    disc_folder_number,
    is_disc_folder,
    is_hidden_name,
    is_various_name,
    parse_filename,
    placeholder_kind,
)
from app.services.scanner import is_excluded_path
from app.services.track_resolution import meaningful_album, meaningful_artist, resolve_track_fields


def _row(base: Path, paths: list, which: int = 0, tags: dict | None = None) -> dict:
    """What one file of a library made of `paths` (empty files) comes out as."""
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
    row = resolve_track_fields(dict(tags or {}), str(target), str(base), context=context)
    row["track_number"] = row["track_number"] or None
    return row


def _named(row: dict) -> tuple:
    return (row["artist"], row["album"], row["title"], row["track_number"])


def _rows(base: Path, paths: list) -> list:
    return [_named(_row(base, paths, which)) for which in range(len(paths))]


# --- A pile of loose songs is not a record --------------------------------------


def test_unnumbered_names_that_each_say_who_plays_are_loose_songs(tmp_path):
    paths = ["Saved/Marlow Finch - Salt.mp3", "Saved/Ada Vale - Low Tide.mp3", "Saved/Tin Weather - Reeds.mp3"]
    assert _rows(tmp_path, paths) == [
        ("Marlow Finch", None, "Salt", None),
        ("Ada Vale", None, "Low Tide", None),
        ("Tin Weather", None, "Reeds", None),
    ]


def test_so_are_they_when_one_artist_plays_them_all(tmp_path):
    paths = ["Odd Lot/Marlow Finch - Salt.mp3", "Odd Lot/Marlow Finch - Kelp.mp3", "Odd Lot/Marlow Finch - Reeds.mp3"]
    assert _named(_row(tmp_path, paths)) == ("Marlow Finch", None, "Salt", None)


def test_numbered_names_in_the_same_folder_are_a_record(tmp_path):
    paths = ["Harbor Lights/01 - Marlow Finch - Salt.mp3", "Harbor Lights/02 - Ada Vale - Kelp.mp3"]
    assert _named(_row(tmp_path, paths)) == ("Marlow Finch", "Harbor Lights", "Salt", 1)


def test_a_folder_under_its_artist_is_a_record_however_the_names_are_written(tmp_path):
    paths = [
        "Marlow Finch/Glass Harbor/Marlow Finch - Salt.mp3",
        "Marlow Finch/Glass Harbor/Marlow Finch - Kelp.mp3",
        "Marlow Finch/Low Tide/Marlow Finch - Reeds.mp3",
    ]
    assert _named(_row(tmp_path, paths)) == ("Marlow Finch", "Glass Harbor", "Salt", None)


def test_a_folder_with_the_year_it_came_out_on_it_is_a_record(tmp_path):
    paths = ["Harbor Lights (2004)/Marlow Finch - Salt.mp3", "Harbor Lights (2004)/Ada Vale - Kelp.mp3"]
    row = _row(tmp_path, paths)
    assert (row["album"], row["year"]) == ("Harbor Lights", 2004)


def test_a_folder_filed_under_various_artists_is_a_record(tmp_path):
    paths = [
        "Various Artists/Harbor Lights/Marlow Finch - Salt.mp3",
        "Various Artists/Harbor Lights/Ada Vale - Kelp.mp3",
    ]
    row = _row(tmp_path, paths)
    assert (row["artist"], row["album"], row["album_artist"]) == ("Marlow Finch", "Harbor Lights", "Various Artists")


# --- What a program writes where it was told nothing ----------------------------


@pytest.mark.parametrize(
    "name, kind",
    [
        ("Unknown Artist", "artist"),
        ("Artiste inconnu", "artist"),
        ("Unbekannter Interpret", "artist"),
        ("Artista desconocido", "artist"),
        ("Unknown_Artist", "artist"),
        ("[no artist]", "artist"),
        ("不明なアーティスト", "artist"),
        ("Unbekanntes Album", "album"),
        ("Álbum desconocido", "album"),
        ("Album inconnu", "album"),
        ("[non-album tracks]", "album"),
        ("[standalone recordings]", "album"),
        ("Unknown Title", "title"),
        ("[unknown]", "any"),
        ("<Unknown>", "any"),
    ],
)
def test_a_placeholder_is_known_in_the_languages_programs_are_sold_in(name, kind):
    assert placeholder_kind(name) == kind


@pytest.mark.parametrize(
    "name", ["Unknown Harbor", "No Tide", "Untitled", "The Unknown", "Album", "Artist", "Inconnu", "Marlow Finch", ""]
)
def test_a_name_with_one_of_those_words_in_it_is_still_a_name(name):
    assert placeholder_kind(name) is None


def test_placeholder_folders_name_nothing(tmp_path):
    paths = ["Music/Artiste inconnu/Album inconnu/01 Piste 01.m4a", "Music/Artiste inconnu/Album inconnu/02 Piste 02.m4a"]
    row = _row(tmp_path, paths)
    assert (row["artist"], row["album"], row["album_artist"], row["track_number"]) == (None, None, None, 1)


def test_a_record_under_a_placeholder_artist_is_a_record_by_nobody_known(tmp_path):
    paths = ["[unknown]/Glass Harbor/01 Salt.mp3", "[unknown]/Glass Harbor/02 Kelp.mp3"]
    assert _named(_row(tmp_path, paths)) == (None, "Glass Harbor", "Salt", 1)


def test_a_folder_named_with_two_placeholders_names_nothing(tmp_path):
    paths = ["Unknown_Artist-Unknown_Album/01.Track_1.ogg", "Unknown_Artist-Unknown_Album/02.Track_2.ogg"]
    row = _row(tmp_path, paths)
    assert (row["artist"], row["album"], row["track_number"]) == (None, None, 1)


def test_a_placeholder_for_the_record_leaves_the_artists_loose_songs(tmp_path):
    row = _row(tmp_path, ["Marlow Finch/[standalone recordings]/Salt.mp3"])
    assert _named(row) == ("Marlow Finch", None, "Salt", None)


def test_an_artist_whose_name_begins_with_unknown_keeps_it(tmp_path):
    paths = ["Unknown Harbor/Glass Harbor/01 Salt.mp3", "Unknown Harbor/Glass Harbor/02 Kelp.mp3"]
    assert _named(_row(tmp_path, paths)) == ("Unknown Harbor", "Glass Harbor", "Salt", 1)


def test_a_placeholder_in_a_tag_is_no_tag():
    assert meaningful_artist("Artista sconosciuto") is None
    assert meaningful_album("Onbekend album") is None
    assert meaningful_artist("Marlow Finch") == "Marlow Finch"
    assert meaningful_album("No Tide") == "No Tide"


@pytest.mark.parametrize("name", ["VV.AA.", "Разные исполнители", "群星", "(Multiple Artists)", "Various_Artists", "Artistes Divers"])
def test_many_performers_are_said_in_many_languages(name):
    assert is_various_name(name)


@pytest.mark.parametrize("name", ["Varios Días", "Various Positions", "Diverse Harbor", "Marlow Finch"])
def test_a_name_that_begins_like_one_of_them_is_a_name(name):
    assert not is_various_name(name)


def test_various_artists_written_where_the_artist_goes_is_nobodys_name(tmp_path):
    paths = [
        "Various Artists/Harbor Nights [2009]/01 Various Artists - Harbor Nights [2009] - Salt.mp3",
        "Various Artists/Harbor Nights [2009]/02 Various Artists - Harbor Nights [2009] - Kelp.mp3",
    ]
    row = _row(tmp_path, paths)
    assert (row["artist"], row["album"], row["title"], row["album_artist"]) == (None, "Harbor Nights", "Salt", "Various Artists")


# --- Names a machine gave ---------------------------------------------------------


def test_a_rippers_count_is_the_order_of_songs_nobody_named(tmp_path):
    paths = [f"Marlow Finch - Glass Harbor (1999)/audio_{number:02d}.wav" for number in (1, 2, 3)]
    rows = [_row(tmp_path, paths, which) for which in range(3)]
    assert [(row["artist"], row["album"], row["track_number"], row["year"]) for row in rows] == [
        ("Marlow Finch", "Glass Harbor", 1, 1999),
        ("Marlow Finch", "Glass Harbor", 2, 1999),
        ("Marlow Finch", "Glass Harbor", 3, 1999),
    ]


def test_a_word_and_a_count_is_never_an_artist_and_a_title(tmp_path):
    paths = [f"Marlow Finch - Glass Harbor/split-track{number:02d}.flac" for number in (1, 2, 3)]
    row = _row(tmp_path, paths, 1)
    assert (row["artist"], row["album"], row["track_number"]) == ("Marlow Finch", "Glass Harbor", 2)


def test_a_recorders_count_is_not_a_record_and_its_folder_not_a_name(tmp_path):
    paths = ["Card/MUSIC/ZOOM0007.wav", "Card/MUSIC/ZOOM0008.wav", "Card/MUSIC/ZOOM0011.wav"]
    row = _row(tmp_path, paths)
    assert (row["artist"], row["album"], row["title"], row["track_number"]) == (None, None, "ZOOM0007", None)


def test_a_file_named_by_the_clock_was_filed_by_nobody(tmp_path):
    paths = ["Mixer/Takes/2019-08-30_07h41m26s.wav", "Mixer/Takes/2019-08-30_07h41m26spart2.wav"]
    row = _row(tmp_path, paths)
    assert (row["artist"], row["album"], row["track_number"], row["year"]) == (None, None, None, None)


def test_songs_called_by_a_word_and_a_number_keep_their_names_and_their_folders(tmp_path):
    paths = [f"Marlow Finch/Glass Harbor/Etude {number}.mp3" for number in (1, 2, 3)]
    assert _rows(tmp_path, paths) == [
        ("Marlow Finch", "Glass Harbor", "Etude 1", 1),
        ("Marlow Finch", "Glass Harbor", "Etude 2", 2),
        ("Marlow Finch", "Glass Harbor", "Etude 3", 3),
    ]


def test_numbers_that_do_not_count_from_one_are_part_of_what_the_songs_are_called(tmp_path):
    paths = ["Marlow Finch/Glass Harbor/Nocturne 5.mp3", "Marlow Finch/Glass Harbor/Nocturne 7.mp3"]
    assert _named(_row(tmp_path, paths)) == ("Marlow Finch", "Glass Harbor", "Nocturne 5", None)


def test_a_day_with_no_time_of_day_is_somebodys_filing_not_a_recorders_stamp(tmp_path):
    names = ("2004-05-12", "2004-06-01")
    assert not parse_filename("/library/Marlow Finch/2004-05-12.flac", FolderContext(stems=names)).unnamed
    stamped = ("2019-08-30_07h41m26s", "2021-03-15_09h02m44s")
    assert parse_filename("/library/Takes/2019-08-30_07h41m26s.wav", FolderContext(stems=stamped)).unnamed
    # And concerts filed by their day under their artist stay the artist's.
    paths = ["Marlow Finch/Live/2004-05-12.flac", "Marlow Finch/Live/2004-06-01.flac", "Marlow Finch/Glass Harbor/01 Salt.mp3"]
    assert _row(tmp_path, paths)["artist"] == "Marlow Finch"


def test_a_count_in_the_name_of_a_file_with_a_title_tag_is_not_its_number(tmp_path):
    paths = [f"Glass Harbor/credit {number:02d}.mp3" for number in (1, 2, 3)]
    row = _row(tmp_path, paths, 1, tags={"title": "Kelp", "artist": "Marlow Finch", "album": "Glass Harbor"})
    assert _named(row) == ("Marlow Finch", "Glass Harbor", "Kelp", None)


# --- What is left on a name by the programs it passed through -----------------


def _read(name: str, beside: tuple = ()) -> tuple:
    names = (name,) + tuple(beside)
    parts = parse_filename(f"/library/x/{name}.mp3", FolderContext(stems=names))
    return (parts.artist, parts.album, parts.title, parts.track_number, parts.disc_number)


@pytest.mark.parametrize(
    "name, read",
    [
        ("Marlow Finch - Salt.flac", ("Marlow Finch", None, "Salt", None, None)),
        ("Marlow Finch - Salt.mp3-", ("Marlow Finch", None, "Salt", None, None)),
        ("rec-2016-11-02-19h42m07s-Marlow Finch - Salt", ("Marlow Finch", None, "Salt", None, None)),
        ("rec-2016-11-02-19h42m07s-03 Salt.flac-", (None, None, "Salt", 3, None)),
        ("[Marlow Finch]-[Salt [Demo]]", ("Marlow Finch", None, "Salt [Demo]", None, None)),
        ("Marlow Finch - Salt (128kbit_AAC)", ("Marlow Finch", None, "Salt", None, None)),
        ("Marlow Finch - Salt(MP3_160K)", ("Marlow Finch", None, "Salt", None, None)),
        ("Marlow Finch - Salt (Official Video) (152kbit_Opus)", ("Marlow Finch", None, "Salt", None, None)),
        ("03 Salt (Dana's conflicted copy 2019-03-14)", (None, None, "Salt", 3, None)),
        ("03 Salt.sync-conflict-20210314-221503-K7QWXYZ", (None, None, "Salt", 3, None)),
        ("Marlow Finch - Salt (HBK2207-15)", ("Marlow Finch", None, "Salt", None, None)),
    ],
)
def test_marks_of_a_converter_a_recorder_a_downloader_and_a_sync_program_go(name, read):
    assert _read(name) == read


@pytest.mark.parametrize(
    "name, title",
    [
        ("Marlow Finch - Salt (Live at the Timber Yard)", "Salt (Live at the Timber Yard)"),
        ("Marlow Finch - Salt [Demo]", "Salt [Demo]"),
        ("Marlow Finch - Mr. Wav", "Mr. Wav"),
        ("Marlow Finch - 2004-05-12 Salt", "2004-05-12 Salt"),
    ],
)
def test_what_says_which_recording_it_is_stays(name, title):
    assert _read(name)[2] == title


def test_a_template_needs_every_field_in_brackets():
    assert _without_template_brackets("[Marlow Finch]-[Salt]") == "Marlow Finch - Salt"
    assert _without_template_brackets("[Salt]") == "[Salt]"
    assert _without_template_brackets("[Marlow Finch] Salt [Demo]") == "[Marlow Finch] Salt [Demo]"


def test_a_second_copy_of_a_numbered_song_is_the_song(tmp_path):
    paths = [
        "Marlow Finch/Glass Harbor/01 Salt.m4a",
        "Marlow Finch/Glass Harbor/01 Salt 1.m4a",
        "Marlow Finch/Glass Harbor/02 Pier 1.m4a",
        "Marlow Finch/Glass Harbor/03 Kelp-HARBOR-4K2M9QX.m4a",
        "Marlow Finch/Glass Harbor/03 Kelp.m4a",
    ]
    rows = {Path(path).stem: _row(tmp_path, paths, which)["title"] for which, path in enumerate(paths)}
    assert rows == {
        "01 Salt": "Salt",
        "01 Salt 1": "Salt",
        # No "02 Pier" beside it: the number is in its name.
        "02 Pier 1": "Pier 1",
        "03 Kelp-HARBOR-4K2M9QX": "Kelp",
        "03 Kelp": "Kelp",
    }


def test_underscores_between_fields_in_names_that_have_spaces(tmp_path):
    paths = [
        "Marlow Finch/Glass Harbor/Marlow Finch_Glass Harbor_01_Salt Again.flac",
        "Marlow Finch/Glass Harbor/Marlow Finch_Glass Harbor_02_Low Tide.flac",
    ]
    assert _rows(tmp_path, paths) == [
        ("Marlow Finch", "Glass Harbor", "Salt Again", 1),
        ("Marlow Finch", "Glass Harbor", "Low Tide", 2),
    ]


def test_underscores_beside_dashes_stand_for_spaces(tmp_path):
    paths = [
        "Tin Weather/Glass Harbor/tin weather_-_01_-_the long way round.mp3",
        "Tin Weather/Glass Harbor/tin weather_-_02_-_cold open.mp3",
    ]
    rows = _rows(tmp_path, paths)
    assert [(row[0], row[1], row[2].casefold(), row[3]) for row in rows] == [
        ("Tin Weather", "Glass Harbor", "the long way round", 1),
        ("Tin Weather", "Glass Harbor", "cold open", 2),
    ]


def test_a_code_every_name_begins_with_is_the_librarys_stamp(tmp_path):
    paths = [
        "Stock/HL_Salt - Marlow Finch.mp3",
        "Stock/HL_Kelp - Marlow Finch.mp3",
        "Stock/HL_Reeds - Ada Vale.mp3",
        "Stock/HL_Foam - Ada Vale.mp3",
    ]
    assert _named(_row(tmp_path, paths, 3)) == ("Ada Vale", None, "Foam", None)
    assert _named(_row(tmp_path, paths, 0)) == ("Marlow Finch", None, "Salt", None)


def test_a_catalogues_number_for_a_song_is_not_who_plays_it(tmp_path):
    paths = ["Sing/HBK041-07 - Marlow Finch - Salt.mp3", "Sing/HBK041-08 - Ada Vale - Low Tide.mp3"]
    assert _rows(tmp_path, paths) == [("Marlow Finch", None, "Salt", None), ("Ada Vale", None, "Low Tide", None)]
    # The numbers composers' works are known by are not catalogue numbers.
    assert not _DISC_AND_TRACK_ID.match("BWV1007-1")
    assert not _DISC_AND_TRACK_ID.match("Op27-2")


# --- Numbers as they are written ------------------------------------------------


def _numbered(tmp_path, names: list) -> list:
    paths = [f"Marlow Finch/Glass Harbor/{name}.mp3" for name in names]
    rows = [_row(tmp_path, paths, which) for which in range(len(paths))]
    return [(row["artist"], row["title"], row["track_number"], row["disc_number"]) for row in rows]


def test_the_track_before_the_first_is_not_an_artist(tmp_path):
    read = _numbered(tmp_path, ["00 - Yard Call", "01 - Salt", "02 - Kelp"])
    assert read[0] == ("Marlow Finch", "Yard Call", None, None)
    assert read[1] == ("Marlow Finch", "Salt", 1, None)


def test_two_parts_of_one_position_share_its_number(tmp_path):
    read = _numbered(tmp_path, ["04 - Salt", "05a - Kelp", "05b - Reeds", "06 - Foam"])
    assert read[1] == ("Marlow Finch", "Kelp", 5, None)
    assert read[2] == ("Marlow Finch", "Reeds", 5, None)


def test_a_letter_after_one_number_only_is_left_alone(tmp_path):
    read = _numbered(tmp_path, ["01 - Salt", "02 - Kelp", "50s Night"])
    assert read[2][1] == "50s Night"


def test_a_position_written_with_how_many_there_are(tmp_path):
    assert _numbered(tmp_path, ["1 of 3 - Salt", "2 of 3 - Kelp", "3 of 3 - Reeds"]) == [
        ("Marlow Finch", "Salt", 1, None),
        ("Marlow Finch", "Kelp", 2, None),
        ("Marlow Finch", "Reeds", 3, None),
    ]
    assert _numbered(tmp_path / "again", ["01-03 Salt", "02-03 Kelp", "03-03 Reeds"]) == [
        ("Marlow Finch", "Salt", 1, None),
        ("Marlow Finch", "Kelp", 2, None),
        ("Marlow Finch", "Reeds", 3, None),
    ]


def test_a_disc_and_a_track_are_still_a_disc_and_a_track(tmp_path):
    assert _numbered(tmp_path, ["1-01 Salt", "1-02 Kelp", "2-01 Reeds", "2-02 Foam"]) == [
        ("Marlow Finch", "Salt", 1, 1),
        ("Marlow Finch", "Kelp", 2, 1),
        ("Marlow Finch", "Reeds", 1, 2),
        ("Marlow Finch", "Foam", 2, 2),
    ]


def test_a_number_three_digits_wide_in_front_of_the_last_field(tmp_path):
    paths = [
        "Full albums/Marlow Finch - Glass Harbor (Full Album) - 001 Salt [kT3vQx8LmZo].opus",
        "Full albums/Marlow Finch - Glass Harbor (Full Album) - 002 Low Tide [kT3vQx8LmZo].opus",
        "Full albums/Marlow Finch - Glass Harbor (Full Album) - 003 Reeds [kT3vQx8LmZo].opus",
    ]
    assert _rows(tmp_path, paths) == [
        ("Marlow Finch", "Glass Harbor", "Salt", 1),
        ("Marlow Finch", "Glass Harbor", "Low Tide", 2),
        ("Marlow Finch", "Glass Harbor", "Reeds", 3),
    ]


# --- Names damaged on the way ---------------------------------------------------


@pytest.mark.parametrize(
    "damaged, written",
    [
        ("Br├╝der Hafen", "Brüder Hafen"),
        ("Fr├╝hst├╝ck", "Frühstück"),
        ("Îðêåñòð", "Оркестр"),
        ("Îðêåñòð Marlow", "Оркестр Marlow"),
    ],
)
def test_two_more_alphabets_a_name_was_misread_in(damaged, written):
    assert _as_written(damaged) == written


@pytest.mark.parametrize("name", ["Löwe Möwe", "Café Öl", "Señor Añejo", "Þórs Rós", "Zoë Élan", "Оркестр"])
def test_a_name_that_was_read_right_is_left_as_it_is(name):
    assert _as_written(name) == name


# --- Folders ----------------------------------------------------------------------


def test_folders_called_by_a_number_from_one_are_the_records_discs(tmp_path):
    paths = [
        "Marlow Finch/Glass Harbor/1/01 Salt.mp3",
        "Marlow Finch/Glass Harbor/2/01 Kelp.mp3",
    ]
    rows = [_row(tmp_path, paths, which) for which in range(2)]
    assert [(row["artist"], row["album"], row["disc_number"]) for row in rows] == [
        ("Marlow Finch", "Glass Harbor", 1),
        ("Marlow Finch", "Glass Harbor", 2),
    ]


def test_numbered_folders_that_do_not_count_from_one_are_not_discs(tmp_path):
    paths = ["Marlow Finch/Glass Harbor/1/01 Salt.mp3", "Marlow Finch/Glass Harbor/7/01 Kelp.mp3"]
    assert _row(tmp_path, paths)["disc_number"] is None


def test_a_disc_folder_may_say_what_is_on_it():
    assert is_disc_folder("CD III (Bonus)") and disc_folder_number("CD III (Bonus)") == 3
    assert is_disc_folder("Disc 2 [Live]") and disc_folder_number("Disc 2 [Live]") == 2
    assert is_disc_folder("Disc 1 of 2") and disc_folder_number("Disc 1 of 2") == 1
    # A record's name with a bracket on it is a record.
    assert not is_disc_folder("Volume 2 (2009)")
    assert not is_disc_folder("Glass Harbor (Bonus)")


def test_two_folders_that_end_in_one_name_are_that_artists(tmp_path):
    paths = ["Glass Harbor - Marlow Finch/01 Salt.mp3", "Low Tide - Marlow Finch/01 Reeds.mp3"]
    assert _named(_row(tmp_path, paths)) == ("Marlow Finch", "Glass Harbor", "Salt", 1)
    assert _named(_row(tmp_path, paths, 1)) == ("Marlow Finch", "Low Tide", "Reeds", 1)


def test_two_folders_that_end_in_what_records_are_called_are_two_artists(tmp_path):
    paths = ["Marlow Finch - Greatest Hits/01 Salt.mp3", "Ada Vale - Greatest Hits/01 Reeds.mp3"]
    assert _named(_row(tmp_path, paths)) == ("Marlow Finch", "Greatest Hits", "Salt", 1)
    assert _named(_row(tmp_path, paths, 1)) == ("Ada Vale", "Greatest Hits", "Reeds", 1)


def test_the_count_of_a_series_parts_is_not_whose_they_are(tmp_path):
    paths = [
        "Die Hafenbande/Folge 21 - Das Boot/01 - Nebel.mp3",
        "Die Hafenbande/Folge 22 - Der Kran/01 - Regen.mp3",
    ]
    assert _named(_row(tmp_path, paths)) == ("Die Hafenbande", "Folge 21 - Das Boot", "Nebel", 1)
    assert _named(_row(tmp_path, paths, 1)) == ("Die Hafenbande", "Folge 22 - Der Kran", "Regen", 1)


def test_volumes_with_discs_or_years_of_their_own_are_records_of_a_series(tmp_path):
    paths = [
        "Harbor Nights/Volume 3/01 - Marlow Finch - Salt.mp3",
        "Harbor Nights/Volume 3/02 - Ada Vale - Kelp.mp3",
        "Harbor Nights/Volume 3/03 - Tin Weather - Foam.mp3",
        "Harbor Nights/Volume 4 (2009)/CD1/01 - Sister Juniper - Reeds.mp3",
        "Harbor Nights/Volume 4 (2009)/CD2/01 - Marlow Finch - Wrack.mp3",
        "Harbor Nights/Volume 4 (2009)/CD2/02 - Ada Vale - Ember.mp3",
        "Harbor Nights/Volume 4 (2009)/CD2/03 - Tin Weather - Spray.mp3",
    ]
    first = _row(tmp_path, paths)
    assert (first["artist"], first["album"], first["title"], first["disc_number"]) == (
        "Marlow Finch", "Harbor Nights Volume 3", "Salt", None,
    )
    fourth = _row(tmp_path, paths, 4)
    assert (fourth["artist"], fourth["album"], fourth["disc_number"], fourth["year"]) == (
        "Marlow Finch", "Harbor Nights Volume 4", 2, 2009,
    )
    # One name alone cannot say whether its dash parts an artist from a
    # title: nobody, then, and not the series.
    alone = _row(tmp_path, paths, 3)
    assert (alone["artist"], alone["album"], alone["disc_number"]) == (None, "Harbor Nights Volume 4", 1)


def test_volumes_of_one_artists_series_are_that_artists_records(tmp_path):
    paths = [
        "Marlow Finch/Volume 1 (2004)/01 Salt.mp3",
        "Marlow Finch/Volume 1 (2004)/02 Kelp.mp3",
        "Marlow Finch/Volume 2 (2006)/01 Reeds.mp3",
    ]
    row = _row(tmp_path, paths)
    assert (row["artist"], row["album"], row["title"], row["year"]) == ("Marlow Finch", "Volume 1", "Salt", 2004)


def test_volumes_with_nothing_of_their_own_stay_the_discs_of_one_record(tmp_path):
    paths = [
        "Marlow Finch/Glass Harbor/Volume 1/01 Salt.mp3",
        "Marlow Finch/Glass Harbor/Volume 2/01 Kelp.mp3",
    ]
    row = _row(tmp_path, paths, 1)
    assert (row["artist"], row["album"], row["disc_number"]) == ("Marlow Finch", "Glass Harbor", 2)


@pytest.mark.parametrize(
    "folder, album, year",
    [
        ("Marlow Finch - Glass Harbor (Hosted by DJ Reeds) [tapeattic.com]", "Glass Harbor", None),
        ("Marlow Finch - Glass Harbor ('97)", "Glass Harbor", 1997),
        ("Marlow Finch - Glass Harbor {2003}", "Glass Harbor", 2003),
        ("Marlow Finch - Glass Harbor (1988, remastered 2011)", "Glass Harbor (remastered 2011)", 1988),
        ("Marlow Finch - 2004-05-12 - The Orpheum, Port Aldry (SBD)", "The Orpheum, Port Aldry", 2004),
        ("Marlow.Finch.-.[Glass.Harbor].专辑.(MP3)", "Glass Harbor", None),
        ("(HF12) [Marlow Finch] Glass Harbor [MP3 320K]", "Glass Harbor", None),
        # Left as they were:
        ("Marlow Finch - Glass Harbor (Live)", "Glass Harbor (Live)", None),
        ("Marlow Finch - Glass Harbor (Deluxe Edition)", "Glass Harbor (Deluxe Edition)", None),
    ],
)
def test_what_a_record_folder_is_decorated_with(tmp_path, folder, album, year):
    row = _row(tmp_path, [f"{folder}/01 Salt.mp3", f"{folder}/02 Kelp.mp3"])
    assert (row["artist"], row["album"], row["year"]) == ("Marlow Finch", album, year)


def test_a_record_two_acts_share(tmp_path):
    folder = "Marlow Finch + Ada Vale - Borrowed Tools (2008)"
    paths = [
        f"{folder}/01 Marlow Finch - Salt.mp3",
        f"{folder}/02 Marlow Finch - Kelp.mp3",
        f"{folder}/03 Ada Vale - Reeds.mp3",
        f"{folder}/04 Ada Vale - Foam.mp3",
    ]
    first, third = _row(tmp_path, paths, 0), _row(tmp_path, paths, 2)
    assert (first["artist"], first["album"], first["title"], first["album_artist"]) == (
        "Marlow Finch", "Borrowed Tools", "Salt", "Marlow Finch + Ada Vale",
    )
    assert (third["artist"], third["album"], third["title"], third["album_artist"]) == (
        "Ada Vale", "Borrowed Tools", "Reeds", "Marlow Finch + Ada Vale",
    )


# --- Names that begin with full stops -------------------------------------------


def test_a_name_that_begins_with_several_full_stops_is_not_hidden():
    assert is_hidden_name(".cache") and is_hidden_name(".DS_Store") and is_hidden_name("...")
    assert not is_hidden_name("...And the Tide Came In")
    assert not is_hidden_name("..And Again")
    assert not is_excluded_path(("...And the Tide Came In", "...Until It Went", "01 Salt.mp3"))
    assert is_excluded_path((".cache", "01 Salt.mp3"))
    assert is_excluded_path(("Marlow Finch", "._01 Salt.mp3"))
