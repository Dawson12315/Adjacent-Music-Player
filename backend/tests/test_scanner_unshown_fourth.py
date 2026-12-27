"""Rules that came out of a fourth set of naming conventions.

Sixty libraries in two halves (thirty named the everyday way programs and
people name files, thirty in rarer habits) were written by people who had
seen neither the scanner nor the earlier sets. The scanner was run on each
half once, blind, and scored 86.6% and 57.9%; what it got wrong was then
read and put right as general rules. These hold each rule beside the name
that looks the same and must be left alone. (A fifth set, written the same
way, measured them and was then read in its turn: see
test_scanner_unshown_fifth.py and docs/library-scan.md.)

Every name here is invented.
"""

from pathlib import Path

import pytest

from app.services.filename_metadata import (
    FolderContext,
    FolderTree,
    _is_new_folder,
    _plain_marks,
    _tidy_stem,
    _without_codes,
    strip_name_junk,
)
from app.services.track_resolution import resolve_track_fields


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


# --- Some of a record's songs ---------------------------------------------------


def test_a_two_digit_number_is_a_position_where_the_rest_are_written_with_a_nought(tmp_path):
    paths = [
        "Ada Vale/Glass Harbor/01 Salt.mp3",
        "Ada Vale/Glass Harbor/02 Kelp.mp3",
        "Ada Vale/Glass Harbor/06 Reeds.mp3",
        "Ada Vale/Glass Harbor/10 Last Bus Home.mp3",
    ]
    assert _rows(tmp_path, paths) == [
        ("Ada Vale", "Glass Harbor", "Salt", 1),
        ("Ada Vale", "Glass Harbor", "Kelp", 2),
        ("Ada Vale", "Glass Harbor", "Reeds", 6),
        ("Ada Vale", "Glass Harbor", "Last Bus Home", 10),
    ]


def test_a_number_past_what_a_record_runs_to_stays_in_the_name(tmp_path):
    paths = [
        "Marlow Finch/Reeds/01 Salt.mp3",
        "Marlow Finch/Reeds/02 Kelp.mp3",
        "Marlow Finch/Reeds/10 Last Bus Home.mp3",
        "Marlow Finch/Reeds/99 Paper Boats.mp3",
    ]
    rows = _rows(tmp_path, paths)
    assert rows[2] == ("Marlow Finch", "Reeds", "Last Bus Home", 10)
    assert rows[3][2] == "99 Paper Boats"


def test_numbers_with_no_nought_among_them_stay_in_what_the_songs_are_called(tmp_path):
    paths = ["Sister Juniper/Foam/10 Years.mp3", "Sister Juniper/Foam/11 Things.mp3", "Sister Juniper/Foam/Salt.mp3"]
    assert [row[2] for row in _rows(tmp_path, paths)] == ["10 Years", "11 Things", "Salt"]


def test_a_number_two_names_share_does_not_make_the_rest_positions(tmp_path):
    paths = ["Marlow Finch/Reeds/01 Salt.mp3", "Marlow Finch/Reeds/01 Kelp.mp3", "Marlow Finch/Reeds/10 Things I Said.mp3"]
    assert _named(_row(tmp_path, paths, 2))[2] == "10 Things I Said"


# --- Folders that name nothing ---------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["new folder", "new folder (2)", "neuer ordner", "untitled folder 3", "nouveau dossier", "nueva carpeta", "nova pasta (3)", "新建文件夹"],
)
def test_the_name_a_system_gives_a_new_folder_names_nothing(name):
    assert _is_new_folder(name)


@pytest.mark.parametrize("name", ["new folder blues", "new folders", "newfolder", "new folder 2024x"])
def test_a_name_that_begins_like_one_is_a_name(name):
    assert not _is_new_folder(name)


def test_songs_in_a_new_folder_have_no_record(tmp_path):
    paths = ["Neuer Ordner/01 Salt.mp3", "Neuer Ordner/02 Kelp.mp3", "New Folder Blues/01 Salt.mp3", "New Folder Blues/02 Kelp.mp3"]
    assert _rows(tmp_path, paths) == [
        (None, None, "Salt", 1),
        (None, None, "Kelp", 2),
        (None, "New Folder Blues", "Salt", 1),
        (None, "New Folder Blues", "Kelp", 2),
    ]


@pytest.mark.parametrize(
    "path, artist, album",
    [
        ("Música/Álbumes/Ada Vale/Glass Harbor/01 Salt.mp3", "Ada Vale", "Glass Harbor"),
        ("Musik/Alben/Die Hafenbande/Kai/01 Ebbe.mp3", "Die Hafenbande", "Kai"),
        ("Музыка/Альбомы/Tin Weather/Low Tide/01 Salt.mp3", "Tin Weather", "Low Tide"),
        ("Mes documents/Ma musique/Sister Juniper/Foam/01 Salt.mp3", "Sister Juniper", "Foam"),
        ("Music/Media.localized/Music/Ada Vale/Glass Harbor/01 Salt.m4a", "Ada Vale", "Glass Harbor"),
        ("untitled folder 3/Tin Weather/Glass Harbor/01 Salt.mp3", "Tin Weather", "Glass Harbor"),
    ],
)
def test_shelves_and_system_folders_in_other_languages_are_no_artist(tmp_path, path, artist, album):
    row = _row(tmp_path, [path])
    assert (row["artist"], row["album"]) == (artist, album)


def test_a_shelf_of_singles_under_an_artist_is_no_record(tmp_path):
    assert _named(_row(tmp_path, ["Ada Vale/Sencillos/Orilla.mp3"])) == ("Ada Vale", None, "Orilla", None)


def test_a_programs_own_folders_say_nothing_of_the_songs_in_them(tmp_path):
    paths = ["Chatter/Media/Chatter Audio/Marlow Finch - Salt.mp3", "Chatter/Media/Chatter Audio/Ada Vale - Kelp.mp3"]
    assert _rows(tmp_path, paths) == [("Marlow Finch", None, "Salt", None), ("Ada Vale", None, "Kelp", None)]


def test_a_record_called_after_its_artist_and_something_more_is_a_record(tmp_path):
    paths = ["Ada Vale/Ada Vale Live/01 Salt.mp3", "Ada Vale/Ada Vale Live/02 Kelp.mp3"]
    assert _named(_row(tmp_path, paths)) == ("Ada Vale", "Ada Vale Live", "Salt", 1)


def test_a_phones_folders_of_sounds_are_no_record_unless_an_artist_made_one(tmp_path):
    paths = ["Notifications/Chime.ogg", "Alarms/Dawn.ogg", "Ada Vale/Alarms/01 Salt.mp3", "Ada Vale/Alarms/02 Kelp.mp3"]
    assert _rows(tmp_path, paths) == [
        (None, None, "Chime", None),
        (None, None, "Dawn", None),
        ("Ada Vale", "Alarms", "Salt", 1),
        ("Ada Vale", "Alarms", "Kelp", 2),
    ]


# --- What a download leaves on a name ---------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "Salt (Letra)",
        "Salt (Con Letra)",
        "Salt (Clipe Oficial)",
        "Salt (Video Oficial)",
        "Salt (Áudio Oficial)",
        "Salt (Clip Officiel)",
        "Salt (Paroles)",
        "Salt (Offizielles Video)",
        "Salt (Legendado)",
        "Salt [Официальное видео]",
        "Salt (官方MV)",
        "Salt (歌词)",
    ],
)
def test_lyrics_video_and_official_go_in_the_languages_they_are_written_in(name):
    assert strip_name_junk(name) == "Salt"


@pytest.mark.parametrize(
    "name",
    ["Salt (Letra de Cambio)", "Salt (Paroles et Musique)", "Salt (Con Calma)", "Salt (Ao Vivo)", "Salt (En Vivo)", "Salt (Testo a Fronte)"],
)
def test_a_bracket_with_one_of_those_words_and_more_is_part_of_the_name(name):
    assert strip_name_junk(name) == name


@pytest.mark.parametrize("title", ["Salt (Letra)", "Salt (Paroles)", "Salt (Video y Audio)", "Salt (youtube, kT3vQx8LmZo)"])
def test_a_title_somebody_typed_into_a_tag_keeps_them(title):
    assert strip_name_junk(title, tagged=True) == title


@pytest.mark.parametrize(
    "name, read",
    [
        ("Salt - Marlow Finch (youtube, kT3vQx8LmZo)", "Salt - Marlow Finch"),
        ("Salt (soundcloud, 1902233471)", "Salt"),
        ("Salt (youtube, dQwXgRkLmZo)", "Salt"),
        ("[1712043388] Marlow Finch - Salt", "Marlow Finch - Salt"),
    ],
)
def test_where_a_song_was_fetched_from_and_what_the_place_calls_it_go(name, read):
    assert strip_name_junk(name) == read


@pytest.mark.parametrize(
    "name",
    ["Salt (vimeo, short)", "Salt (Bandcamp, Edition)", "Salt (Marlow, Finch)", "Salt (Live, 1999)", "[1999] Salt", "[12345] Salt", "(1712043388) Salt"],
)
def test_a_bracket_that_only_looks_like_one_of_those_stays(name):
    assert strip_name_junk(name) == name


def test_a_site_in_front_of_two_more_fields_is_not_the_artist(tmp_path):
    paths = ["Saved/Tunesilo.app - Marlow Finch - Salt.mp3", "Saved/Go.app - Kelp.mp3", "Saved/Ada Vale - Reeds.mp3"]
    assert _rows(tmp_path, paths) == [
        ("Marlow Finch", None, "Salt", None),
        # (A name may end the way an address does.)
        ("Go.app", None, "Kelp", None),
        ("Ada Vale", None, "Reeds", None),
    ]


def test_a_title_alone_in_a_pile_of_downloads_has_no_record(tmp_path):
    paths = [
        "Rips/Marlow Finch - Salt [aB3xK9_dQ2w].mp3",
        "Rips/Ada Vale - Kelp [Zt5mR0p-L1c].mp3",
        "Rips/Tin Weather - Reeds.mp3",
        "Rips/Sister Juniper - Foam.mp3",
        "Rips/Low Tide (Acoustic Cover).mp3",
    ]
    assert _named(_row(tmp_path, paths, 4)) == (None, None, "Low Tide (Acoustic Cover)", None)


def test_titles_alone_in_a_record_s_folder_are_the_record_s(tmp_path):
    paths = ["Ada Vale/Glass Harbor/Salt.mp3", "Ada Vale/Glass Harbor/Kelp.mp3", "Ada Vale/Glass Harbor/Reeds.mp3"]
    assert _named(_row(tmp_path, paths)) == ("Ada Vale", "Glass Harbor", "Salt", None)


def test_a_song_put_among_numbered_tracks_nobody_named_says_who_plays_it(tmp_path):
    paths = [
        "Unknown Artist/Unknown Album/01 Track 01.mp3",
        "Unknown Artist/Unknown Album/02 Track 02.mp3",
        "Unknown Artist/Unknown Album/Marlow Finch - Salt.mp3",
    ]
    assert _named(_row(tmp_path, paths, 2)) == ("Marlow Finch", None, "Salt", None)


def test_an_unnumbered_name_with_a_dash_in_a_records_folder_is_no_artist_and_title(tmp_path):
    paths = ["Glass Harbor/01 Salt.mp3", "Glass Harbor/02 Kelp.mp3", "Glass Harbor/03 Reeds.mp3", "Glass Harbor/Bonus - Live Jam.mp3"]
    assert _named(_row(tmp_path, paths, 3)) == (None, "Glass Harbor", "Bonus - Live Jam", None)


# --- Numbers written other ways -------------------------------------------------------


def test_a_number_that_is_announced_is_a_position(tmp_path):
    paths = [
        "Ada Vale/Glass Harbor/No. 01 - Salt.mp3",
        "Ada Vale/Glass Harbor/No. 02 - Kelp.mp3",
        "Ada Vale/Glass Harbor/No. 03 - No. 9 Rope.mp3",
    ]
    assert _rows(tmp_path, paths) == [
        ("Ada Vale", "Glass Harbor", "Salt", 1),
        ("Ada Vale", "Glass Harbor", "Kelp", 2),
        ("Ada Vale", "Glass Harbor", "No. 9 Rope", 3),
    ]


@pytest.mark.parametrize("lead", ["Nr. {} - ", "Nº {} ", "N° {} - ", "Núm. {} - "])
def test_it_is_announced_in_other_languages_too(tmp_path, lead):
    paths = [f"Die Hafenbande/Kai/{lead.format(number)}{title}.mp3" for number, title in ((1, "Ebbe"), (2, "Flut"), (3, "Priel"))]
    assert _rows(tmp_path, paths) == [
        ("Die Hafenbande", "Kai", "Ebbe", 1),
        ("Die Hafenbande", "Kai", "Flut", 2),
        ("Die Hafenbande", "Kai", "Priel", 3),
    ]


def test_a_song_called_number_one_something_keeps_its_name(tmp_path):
    assert _named(_row(tmp_path, ["Odd Lot/No. 1 Party Anthem.mp3"]))[2:] == ("No. 1 Party Anthem", None)
    paths = ["Ada Vale/Low Tide/01 Salt.mp3", "Ada Vale/Low Tide/02 No. 1 Party Anthem.mp3", "Ada Vale/Low Tide/03 No. 5.mp3"]
    assert [row[2:] for row in _rows(tmp_path / "numbered", paths)] == [("Salt", 1), ("No. 1 Party Anthem", 2), ("No. 5", 3)]
    assert _named(_row(tmp_path / "loose", ["Saved/Tin Weather - No. 5 Polka.mp3"])) == ("Tin Weather", None, "No. 5 Polka", None)


@pytest.mark.parametrize(
    "name, read",
    [
        ("① Salt", "01 Salt"),
        ("⑩ Kelp", "10 Kelp"),
        ("⑴ Reeds", "01 Reeds"),
        ("❶ Foam", "01 Foam"),
        ("٠١ - Salt", "01 - Salt"),
        ("०३ Kelp", "03 Kelp"),
        ("01、Salt", "01. Salt"),
    ],
)
def test_a_number_drawn_as_one_sign_or_in_another_scripts_digits_is_a_number(name, read):
    assert _plain_marks(name) == read


@pytest.mark.parametrize("name", ["½ Full", "三 Salt", "Ⅳ Salt", "Salt ①"])
def test_what_is_no_whole_number_at_the_front_is_left_as_written(name):
    assert _plain_marks(name) == name


def test_circled_numbers_count_a_records_songs(tmp_path):
    paths = ["Löwe Möwe/Kai/① Ebbe.mp3", "Löwe Möwe/Kai/② Flut.mp3", "Löwe Möwe/Kai/③ Priel.mp3"]
    assert _rows(tmp_path, paths) == [
        ("Löwe Möwe", "Kai", "Ebbe", 1),
        ("Löwe Möwe", "Kai", "Flut", 2),
        ("Löwe Möwe", "Kai", "Priel", 3),
    ]


# --- Characters a page or an address escaped -----------------------------------------


@pytest.mark.parametrize(
    "name, read",
    [
        ("Sister Juniper &amp; Co", "Sister Juniper & Co"),
        ("Don&#39;t Feed the Gulls", "Don't Feed the Gulls"),
        ("&quot;Reeds&quot;", '"Reeds"'),
        ("Caf%C3%A9 del Faro", "Café del Faro"),
        ("Salt %26 Kelp", "Salt & Kelp"),
    ],
)
def test_escaped_characters_are_put_back(name, read):
    assert _without_codes(name) == read


@pytest.mark.parametrize(
    "name",
    ["100%25 Sure", "50%Off", "Salt &amp Kelp", "AT&T", "Rock &notes; Salt", "A%2FB", "&#47;", "Salt%20Kelp x"],
)
def test_what_is_no_escaped_letter_or_mark_is_left_alone(name):
    assert _without_codes(name) == name


def test_an_escaped_name_is_read_as_the_name_it_stands_for(tmp_path):
    paths = ["Saved/Sister Juniper - Don&#39;t Feed the Gulls.mp3", "Saved/Ada Vale - Caf%C3%A9 del Faro.mp3"]
    assert _rows(tmp_path, paths) == [
        ("Sister Juniper", None, "Don't Feed the Gulls", None),
        ("Ada Vale", None, "Café del Faro", None),
    ]


@pytest.mark.parametrize(
    "name, read",
    [("01-Late Ferry.complete", "01-Late Ferry"), ("Salt.part", "Salt"), ("Mr. Complete", "Mr. Complete"), (".complete", ".complete")],
)
def test_how_far_a_program_got_with_a_file_is_not_in_its_name(name, read):
    assert _tidy_stem(name) == read


def test_a_name_that_ends_in_such_a_word_with_a_capital_keeps_it():
    assert "Temp" in _tidy_stem("Vol.Temp")
    assert "Part" in _tidy_stem("Two.Part")


# --- What a folder is decorated with ----------------------------------------------


@pytest.mark.parametrize(
    "folder, album, year",
    [
        ("[1993][EP][Remix] Glass Harbor", "Glass Harbor", 1993),
        ("Glass Harbor [2001][OST]", "Glass Harbor", 2001),
        # A bracket that is no kind of release is part of the name...
        ("[Salt][Kelp] Low Tide", "[Salt][Kelp] Low Tide", None),
        # ... and so is which recording it is, written apart from the year.
        ("Reeds [Live] [2004]", "Reeds [Live]", 2004),
    ],
)
def test_the_year_and_kinds_of_release_in_brackets_side_by_side_are_no_part_of_the_name(tmp_path, folder, album, year):
    row = _row(tmp_path, [f"Ada Vale/{folder}/01 Salt.mp3"])
    assert (row["artist"], row["album"], row["year"]) == ("Ada Vale", album, year)


@pytest.mark.parametrize(
    "folder, artist, album, year",
    [
        ("Tin_Weather-Glass_Harbor-DE-2005-GRP", "Tin Weather", "Glass Harbor", 2005),
        ("Tin_Weather-Glass_Harbor-Reissue-CD-FLAC-2011-GRP", "Tin Weather", "Glass Harbor", 2011),
        # (A record may be called by two letters: only after the record.)
        ("Tin_Weather-DE-2005-GRP", "Tin Weather", "DE", 2005),
    ],
)
def test_what_a_release_is_labelled_with_between_its_name_and_its_year_goes(tmp_path, folder, artist, album, year):
    paths = [f"{folder}/01-tin_weather-salt.mp3", f"{folder}/02-tin_weather-kelp.mp3"]
    row = _row(tmp_path, paths)
    assert (row["artist"], row["album"], row["title"], row["year"]) == (artist, album, "Salt", year)


@pytest.mark.parametrize(
    "folder, artist, album, year",
    [
        ("Tin Weather - Glass Harbor [2009] [320 Kbps] [MEGA]", "Tin Weather", "Glass Harbor", 2009),
        ("Sister Juniper - Foam (2014) CD Completo by DJ Reeds", "Sister Juniper", "Foam", 2014),
        ("Marlow Finch - Low Tide (Álbum Completo) (2016) [1 Link]", "Marlow Finch", "Low Tide", 2016),
        ("Pier 1 (SNES) (gamerip) (1995)", None, "Pier 1", 1995),
        ("Tin Weather - Reeds (Mediafire)", "Tin Weather", "Reeds", None),
        ("Ada Vale - Low Tide [Drive]", "Ada Vale", "Low Tide", None),
        # (In round brackets it may be what the record is called.)
        ("Ada Vale - Glass Harbor (Drive)", "Ada Vale", "Glass Harbor (Drive)", None),
        # Records called by the same words keep them.
        ("Ada Vale - Mega (2011)", "Ada Vale", "Mega", 2011),
        ("Ada Vale - Drive [2011]", "Ada Vale", "Drive", 2011),
        ("Marlow Finch - Complete (2016)", "Marlow Finch", "Complete", 2016),
        ("Tin Weather - Glass Harbor (Deluxe Edition) (2004)", "Tin Weather", "Glass Harbor (Deluxe Edition)", 2004),
    ],
)
def test_where_a_record_was_kept_for_fetching_is_no_part_of_its_name(tmp_path, folder, artist, album, year):
    row = _row(tmp_path, [f"{folder}/01 Salt.mp3"])
    assert (row["artist"], row["album"], row["title"], row["year"]) == (artist, album, "Salt", year)


# --- The record in a bracket beside the artist ---------------------------------------


def test_the_record_in_a_bracket_after_the_artist_in_the_artists_folder(tmp_path):
    paths = [
        "Sister Juniper/Sister Juniper (Low Tide) - 01 - Salt.ogg",
        "Sister Juniper/Sister Juniper (Low Tide) - 02 - Kelp.ogg",
        "Sister Juniper/Sister Juniper (Glass Harbor) - 01 - Reeds.ogg",
        "Sister Juniper/Sister Juniper (Glass Harbor) - 02 - Foam.ogg",
    ]
    assert _rows(tmp_path, paths) == [
        ("Sister Juniper", "Low Tide", "Salt", 1),
        ("Sister Juniper", "Low Tide", "Kelp", 2),
        ("Sister Juniper", "Glass Harbor", "Reeds", 1),
        ("Sister Juniper", "Glass Harbor", "Foam", 2),
    ]


def test_the_same_where_the_artist_has_one_record(tmp_path):
    paths = [f"Tin Weather/Tin Weather (Foam) - 0{number} - {title}.ogg" for number, title in ((1, "Salt"), (2, "Kelp"), (3, "Reeds"))]
    assert _rows(tmp_path, paths) == [
        ("Tin Weather", "Foam", "Salt", 1),
        ("Tin Weather", "Foam", "Kelp", 2),
        ("Tin Weather", "Foam", "Reeds", 3),
    ]


def test_a_bracket_that_says_which_recording_is_no_record(tmp_path):
    paths = ["Tin Weather/Tin Weather (Live) - 01 - Salt.ogg", "Tin Weather/Tin Weather (Live) - 02 - Kelp.ogg"]
    assert _row(tmp_path, paths)["album"] != "Live"
