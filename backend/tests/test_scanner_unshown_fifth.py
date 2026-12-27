"""Rules that came out of a fifth set of naming conventions.

Sixty more libraries in two halves, written by people who had seen neither
the scanner nor the earlier sets. Run once, blind, the scanner scored 92.0%
on the everyday half and 41.3% on the rare one, where it named the wrong
artist for 109 files of 322. This round was about those: a wrong artist
does more harm than an empty one. What it got wrong was read and put right
as general rules, and these hold each rule beside the name that looks the
same and must be left alone. (A sixth set, written the same way and never
read, measures them: see docs/library-scan.md.)

Every name here is invented.
"""

from pathlib import Path

import pytest

from app.services.filename_metadata import (
    FolderContext,
    FolderTree,
    _differ_by_a_count,
    _is_tempo_shelf,
    _says_only_what_it_holds,
    _tidy_stem,
    strip_name_junk,
)
from app.services.track_resolution import resolve_track_fields


def _row(base: Path, paths: list, which: int = 0) -> dict:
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
    row = resolve_track_fields({}, str(target), str(base), context=context)
    row["track_number"] = row["track_number"] or None
    row["disc_number"] = row.get("disc_number") or None
    return row


def _named(row: dict) -> tuple:
    return (row["artist"], row["album"], row["title"], row["track_number"])


def _rows(base: Path, paths: list) -> list:
    return [_named(_row(base, paths, which)) for which in range(len(paths))]


# --- Folders that say what they hold, not whose it is --------------------------


@pytest.mark.parametrize(
    "name",
    [
        "itunes export 2019",
        "phone backup",
        "my music collection",
        "old laptop music",
        "music from usb",
        "spotify downloads",
        "from odo's laptop",
    ],
)
def test_a_folder_called_after_what_is_kept_in_it_names_nothing(name):
    assert _says_only_what_it_holds(name)


@pytest.mark.parametrize(
    "name",
    [
        "the music",
        "music",
        "the baker's music",
        "the sound of music",
        "music for airports",
        "songs of the tide",
        "backup singers",
        "library hours",
        "car seat headrest",
        "the downloads",
        "digital music",
    ],
)
def test_a_name_that_has_such_a_word_in_it_is_a_name(name):
    assert not _says_only_what_it_holds(name)


def test_an_export_or_a_backup_above_the_library_is_stepped_over(tmp_path):
    paths = [
        "iTunes Export 2019/Ada Vale/Glass Harbor/01 Salt.mp3",
        "Phone Backup/Music/Tin Weather - Foam.mp3",
        "My Music Collection/Sister Juniper/Reeds/01 Kelp.mp3",
        "From Odo's laptop/Marlow Finch - Ember.mp3",
        "zz - to tag/Ada Vale - Late Ferry.mp3",
    ]
    assert _rows(tmp_path, paths) == [
        ("Ada Vale", "Glass Harbor", "Salt", 1),
        ("Tin Weather", None, "Foam", None),
        ("Sister Juniper", "Reeds", "Kelp", 1),
        ("Marlow Finch", None, "Ember", None),
        ("Ada Vale", None, "Late Ferry", None),
    ]


def test_an_artist_called_like_a_shelf_is_still_an_artist(tmp_path):
    paths = [
        "The Music/Welcome Ashore/01 Salt.mp3",
        "Marlow Finch/Music/01 Salt.mp3",
        "ZZ Top Hat/Eliminated/01 Salt.mp3",
    ]
    assert [row[:2] for row in _rows(tmp_path, paths)] == [
        ("The Music", "Welcome Ashore"),
        ("Marlow Finch", "Music"),
        ("ZZ Top Hat", "Eliminated"),
    ]


def test_a_person_s_own_folder_on_a_computer_is_not_who_plays(tmp_path):
    paths = ["Users/odo/Music/Ada Vale/Low Tide/01 Salt.mp3", "Users/odo/Music/02 Foam.mp3"]
    assert _rows(tmp_path, paths) == [("Ada Vale", "Low Tide", "Salt", 1), (None, None, "Foam", 2)]


def test_what_stands_above_the_folder_called_music_is_where_it_is_kept(tmp_path):
    # Empty rather than the name of a person or a drive. (The price: an
    # artist's folder that holds a folder called "Music" with records in
    # it loses the artist.)
    paths = ["odo/Music/Glass Harbor/01 Salt.mp3", "odo/Music/Glass Harbor/02 Kelp.mp3"]
    assert _rows(tmp_path, paths) == [(None, "Glass Harbor", "Salt", 1), (None, "Glass Harbor", "Kelp", 2)]


def test_the_folder_a_phone_gives_a_program_and_the_way_to_it(tmp_path):
    paths = [
        "Android/data/com.tunesilo.player/files/Music/Ada Vale - Salt.mp3",
        "Android/media/com.tunesilo.player/Tin Weather - Foam.mp3",
    ]
    assert _rows(tmp_path, paths) == [("Ada Vale", None, "Salt", None), ("Tin Weather", None, "Foam", None)]


@pytest.mark.parametrize("name, expected", [("120-130", True), ("128 bpm", True), ("90-100", True), ("20-20", False), ("1989-1994", False), ("100-200", False)])
def test_a_shelf_of_songs_sorted_by_their_speed(name, expected):
    assert _is_tempo_shelf(name) is expected


def test_songs_sorted_by_speed_and_a_record_called_by_two_numbers(tmp_path):
    paths = ["Sets/120-130/Ada Vale - Salt.mp3", "Sets/128 BPM/Tin Weather - Foam.mp3", "20-20/01 Salt.mp3", "20-20/02 Kelp.mp3"]
    assert _rows(tmp_path, paths) == [
        ("Ada Vale", None, "Salt", None),
        ("Tin Weather", None, "Foam", None),
        (None, "20-20", "Salt", 1),
        (None, "20-20", "Kelp", 2),
    ]


def test_a_shop_s_number_for_a_download_and_a_ripper_s_for_a_disc_name_nobody(tmp_path):
    paths = [
        "HRW031D-mp3/01 Salt.mp3",
        "HRW031D-mp3/02 Kelp.mp3",
        "ripper/ripper-7b0c2e1f/track_01.ogg",
        "ripper/ripper-7b0c2e1f/track_02.ogg",
        "CD_REC/TRK_001.mp3",
        "CD_REC/TRK_002.mp3",
    ]
    rows = _rows(tmp_path, paths)
    assert rows[0] == (None, None, "Salt", 1)
    assert [row[0] for row in rows] == [None] * 6
    assert rows[4][:2] == (None, None)


def test_a_name_typed_with_underlines_is_still_a_name(tmp_path):
    paths = ["Low_Tide/01 Salt.mp3", "new_music/Ada Vale - Salt.mp3"]
    assert _rows(tmp_path, paths) == [(None, "Low Tide", "Salt", 1), ("Ada Vale", None, "Salt", None)]


def test_above_shelves_of_kinds_of_music_stands_nobody(tmp_path):
    paths = [
        "Dave/Rock/Low Tide/01 Salt.mp3",
        "Dave/Rock/Low Tide/02 Kelp.mp3",
        "Dave/Jazz/Foam/01 Salt.mp3",
        "Dave/Jazz/Foam/02 Kelp.mp3",
    ]
    assert [row[:2] for row in _rows(tmp_path, paths)] == [(None, "Low Tide"), (None, "Low Tide"), (None, "Foam"), (None, "Foam")]


def test_the_takes_of_a_song_being_made_are_nobody_s_record(tmp_path):
    paths = [
        "Low Tide Project/Samples/Recorded/0002 5-Audio.wav",
        "Low Tide Project/Low Tide.wav",
        "Pier 1/Audio Files/Vox Lead_01.wav",
        "Pier 1/Bounced Files/Pier 1.wav",
    ]
    assert [row[:2] for row in _rows(tmp_path, paths)] == [(None, None)] * 4


def test_a_shelf_or_a_record_called_like_a_program_s_folder(tmp_path):
    paths = ["Audio Files/Ada Vale/Low Tide/01 Salt.mp3", "Tin Weather/Samples/01 Salt.mp3"]
    assert [row[:2] for row in _rows(tmp_path, paths)] == [("Ada Vale", "Low Tide"), ("Tin Weather", "Samples")]


def test_the_number_a_site_knows_each_folder_by(tmp_path):
    paths = [
        "game/Songs/418832 Marlow Finch - Salt/audio.mp3",
        "game/Songs/907155 Marlow Finch - Ember/audio.mp3",
        "game/Songs/551209 Ada Vale - Kelp/audio.mp3",
    ]
    assert [row[:2] for row in _rows(tmp_path, paths)] == [("Marlow Finch", "Salt"), ("Marlow Finch", "Ember"), ("Ada Vale", "Kelp")]


def test_a_name_that_begins_with_a_long_number(tmp_path):
    # One such folder, with nothing beside it that carries another number.
    assert _named(_row(tmp_path, ["10000 Lanterns - Psalms/01 Salt.mp3"]))[:2] == ("10000 Lanterns", "Psalms")


def test_the_eight_letters_an_old_system_kept_of_a_name(tmp_path):
    paths = ["BACKUP~1/TINWEA~1/LOWTID~1/01SALT~1.mp3", "BACKUP~1/TINWEA~1/LOWTID~1/02KELP~1.mp3"]
    assert _rows(tmp_path, paths) == [("TINWEA", "LOWTID", "SALT", 1), ("TINWEA", "LOWTID", "KELP", 2)]


def test_songs_of_a_year_keep_the_year_and_take_no_record_from_it(tmp_path):
    paths = ["Oldies/1962/Ada Vale - Salt.mp3", "Oldies/1962/Tin Weather - Foam.mp3"]
    row = _row(tmp_path, paths)
    assert _named(row) == ("Ada Vale", None, "Salt", None)
    assert row["year"] == 1962


def test_a_record_called_by_a_year_under_its_artist(tmp_path):
    paths = ["Sister Juniper/1989/01 Salt.mp3", "Sister Juniper/1989/02 Kelp.mp3"]
    assert _named(_row(tmp_path, paths))[:2] == ("Sister Juniper", "1989")


# --- A record kept in pieces, and kept twice -----------------------------------


def test_a_disc_in_the_record_s_own_language(tmp_path):
    paths = [
        "Ada Vale/Glass Harbor/Disco 1/01 Salt.mp3",
        "Ada Vale/Glass Harbor/Disco 2/01 Kelp.mp3",
        "Sister Juniper/Шторм/Диск 1/01 Чай.mp3",
        "Sister Juniper/Шторм/Диск 2/01 Вечер.mp3",
    ]
    rows = [_row(tmp_path, paths, which) for which in range(4)]
    assert [(row["album"], row["disc_number"]) for row in rows] == [
        ("Glass Harbor", 1),
        ("Glass Harbor", 2),
        ("Шторм", 1),
        ("Шторм", 2),
    ]


def test_a_record_called_like_a_disc(tmp_path):
    # Nothing beside it is the rest of the discs.
    row = _row(tmp_path, ["Tin Weather/Disco 2/01 Salt.mp3"])
    assert (row["artist"], row["album"], row["disc_number"]) == ("Tin Weather", "Disco 2", None)


def test_the_acts_of_a_work_are_its_discs_where_each_is_counted_from_one(tmp_path):
    paths = [
        "Marlow Finch/The Breakwater/Act 1/01 Salt.mp3",
        "Marlow Finch/The Breakwater/Act 1/02 Foam.mp3",
        "Marlow Finch/The Breakwater/Act 2/01 Kelp.mp3",
        "Marlow Finch/The Breakwater/Act 2/02 Reeds.mp3",
    ]
    rows = [_row(tmp_path, paths, which) for which in range(4)]
    assert [(row["album"], row["disc_number"], row["track_number"]) for row in rows] == [
        ("The Breakwater", 1, 1),
        ("The Breakwater", 1, 2),
        ("The Breakwater", 2, 1),
        ("The Breakwater", 2, 2),
    ]


def test_parts_counted_through_are_one_disc(tmp_path):
    paths = [
        "Ada Vale/The Ferry/Teil 1/01 Salt.mp3",
        "Ada Vale/The Ferry/Teil 1/02 Foam.mp3",
        "Ada Vale/The Ferry/Teil 2/03 Kelp.mp3",
        "Ada Vale/The Ferry/Teil 2/04 Reeds.mp3",
    ]
    rows = [_row(tmp_path, paths, which) for which in range(4)]
    assert [(row["album"], row["disc_number"], row["track_number"]) for row in rows] == [
        ("The Ferry", None, 1),
        ("The Ferry", None, 2),
        ("The Ferry", None, 3),
        ("The Ferry", None, 4),
    ]


def test_an_act_beside_another_record_is_a_record(tmp_path):
    paths = ["Tin Weather/Act 1/01 Salt.mp3", "Tin Weather/Act 1/02 Foam.mp3", "Tin Weather/Low Tide/01 Kelp.mp3"]
    assert [row[1] for row in _rows(tmp_path, paths)] == ["Act 1", "Act 1", "Low Tide"]


def test_a_copy_of_a_folder_is_called_what_the_folder_is(tmp_path):
    paths = [
        "Ada Vale/Foam/01 Salt.mp3",
        "Ada Vale/Foam/02 Kelp.mp3",
        "Ada Vale/Foam (1)/01 Salt.mp3",
        "Ada Vale/Foam (1)/02 Kelp.mp3",
        "Ada Vale/Reeds/01 Salt.mp3",
        "Ada Vale/Reeds - Copy/01 Salt.mp3",
    ]
    assert [row[1] for row in _rows(tmp_path, paths)] == ["Foam", "Foam", "Foam", "Foam", "Reeds", "Reeds"]


def test_a_second_record_of_the_same_name_holds_other_songs(tmp_path):
    paths = [
        "Tin Weather/Glass Harbor/01 Salt.mp3",
        "Tin Weather/Glass Harbor (2)/01 Ember.mp3",
        "Tin Weather/Glass Harbor (2)/02 Late Ferry.mp3",
    ]
    assert [row[1] for row in _rows(tmp_path, paths)] == ["Glass Harbor", "Glass Harbor (2)", "Glass Harbor (2)"]


# --- What a folder's name is decorated with ------------------------------------


@pytest.mark.parametrize(
    "folder, artist, album, year",
    [
        # A dash inside a bracket separates nothing.
        ("Ada Vale - Glass Harbor (Live - Port Aldry)", "Ada Vale", "Glass Harbor (Live - Port Aldry)", None),
        ("Tin Weather - Foam [OK - Go]", "Tin Weather", "Foam [OK - Go]", None),
        # Where and how a copy came out, as a tagger writes it.
        ("Ada Vale/Low Tide (2004, GB, CD)", "Ada Vale", "Low Tide", 2004),
        ("Tin Weather/Foam (2004-03-01, GB, Harrow Records, CD)", "Tin Weather", "Foam", 2004),
        # A country alone, and a label and a year, are kept as written.
        ("Ada Vale/Low Tide (US)", "Ada Vale", "Low Tide (US)", None),
        ("Tin Weather/Kelp (Harrow Records, 2004)", "Tin Weather", "Kelp (Harrow Records, 2004)", 2004),
        # The kind of release, in the square bracket a tagger puts it in.
        ("Ada Vale/Low Tide [single]", "Ada Vale", "Low Tide", None),
        ("Ada Vale/Foam [album]", "Ada Vale", "Foam", None),
        ("Ada Vale/Reeds [Promo]", "Ada Vale", "Reeds", None),
        # Which recording it is stays.
        ("Ada Vale/Kelp [Live]", "Ada Vale", "Kelp [Live]", None),
        ("Ada Vale/Ember [Deluxe]", "Ada Vale", "Ember [Deluxe]", None),
        # The year a tagger writes where it has none.
        ("Ada Vale - Low Tide (0000)", "Ada Vale", "Low Tide", None),
        # Whoever put the copy out, after the format.
        ("Ada Vale - Greatest Hits (2010) [Mp3 320kbps] [TuneSilo]", "Ada Vale", "Greatest Hits", 2010),
        ("Ada Vale/Kelp [FLAC] [x0r]", "Ada Vale", "Kelp", None),
        ("Ada Vale/Foam [FLAC] [Deluxe]", "Ada Vale", "Foam [FLAC] [Deluxe]", None),
    ],
)
def test_what_a_record_s_folder_carries_beside_its_name(tmp_path, folder, artist, album, year):
    row = _row(tmp_path, [f"{folder}/01 Salt.mp3", f"{folder}/02 Kelp.mp3"])
    assert (row["artist"], row["album"], row["year"]) == (artist, album, year)


@pytest.mark.parametrize(
    "path, artist, album, year",
    [
        ("Ada Vale - Discografía (1994-2020)/1994 - Low Tide/01 Salt.mp3", "Ada Vale", "Low Tide", 1994),
        ("Tin Weather Diskografie/Foam (2001)/01 Salt.mp3", "Tin Weather", "Foam", 2001),
        ("Marlow Finch - Дискография/2004 - Glass Harbor/01 Salt.mp3", "Marlow Finch", "Glass Harbor", 2004),
    ],
)
def test_all_of_an_artist_s_records_in_any_language(tmp_path, path, artist, album, year):
    row = _row(tmp_path, [path])
    assert (row["artist"], row["album"], row["year"]) == (artist, album, year)


def test_a_disc_with_a_name_of_its_own_in_the_bracket(tmp_path):
    paths = [
        "Ada Vale - Low Tide (disc 1 of 2 - The Day Sessions)/01 Kelp.mp3",
        "Ada Vale - Low Tide (disc 2 of 2 - The Night Sessions)/01 Salt.mp3",
    ]
    rows = [_row(tmp_path, paths, which) for which in range(2)]
    assert [(row["artist"], row["album"], row["disc_number"]) for row in rows] == [
        ("Ada Vale", "Low Tide", 1),
        ("Ada Vale", "Low Tide", 2),
    ]


def test_a_shop_s_download_typed_with_hyphens_for_spaces(tmp_path):
    paths = [
        "Marlow-Finch_Glass-Harbor-At-Dusk/01_Salt and Sand.mp3",
        "Marlow-Finch_Glass-Harbor-At-Dusk/02_Ember.mp3",
        "The-Tin-Weather-Trio_Pier-One/The Tin Weather Trio_Pier One_CD1/01_Foam.mp3",
        "The-Tin-Weather-Trio_Pier-One/The Tin Weather Trio_Pier One_CD2/01_Late Ferry.mp3",
    ]
    rows = [_row(tmp_path, paths, which) for which in range(4)]
    assert [_named(row) for row in rows] == [
        ("Marlow Finch", "Glass Harbor At Dusk", "Salt and Sand", 1),
        ("Marlow Finch", "Glass Harbor At Dusk", "Ember", 2),
        ("The Tin Weather Trio", "Pier One", "Foam", 1),
        ("The Tin Weather Trio", "Pier One", "Late Ferry", 1),
    ]
    assert [row["disc_number"] for row in rows] == [None, None, 1, 2]


def test_a_releaser_s_folder_is_read_the_releaser_s_way(tmp_path):
    # A year among the hyphens, and files typed the same way.
    paths = ["Band-Some_Album-2008-GRP/01-band-salt-grp.mp3", "Band-Some_Album-2008-GRP/02-band-ember-grp.mp3"]
    row = _row(tmp_path, paths)
    assert (row["artist"], row["album"], row["year"]) == ("Band", "Some Album", 2008)


def test_a_folder_called_what_only_a_record_is_called_is_nobody(tmp_path):
    paths = [
        "Kelp OST/Kelp OST - 01 - Tide.ogg",
        "Kelp OST/Kelp OST - 02 - Foam.ogg",
        "Pier 1 Original Soundtrack/Pier 1 Original Soundtrack - 01 - Tide.ogg",
        "Pier 1 Original Soundtrack/Pier 1 Original Soundtrack - 02 - Foam.ogg",
    ]
    assert _rows(tmp_path, paths) == [
        (None, "Kelp OST", "Tide", 1),
        (None, "Kelp OST", "Foam", 2),
        (None, "Pier 1 Original Soundtrack", "Tide", 1),
        (None, "Pier 1 Original Soundtrack", "Foam", 2),
    ]


def test_an_artist_s_folder_whose_files_say_the_artist_again(tmp_path):
    paths = ["Tin Weather/Tin Weather - 01 - Salt.mp3", "Tin Weather/Tin Weather - 02 - Kelp.mp3"]
    assert _rows(tmp_path, paths) == [("Tin Weather", None, "Salt", 1), ("Tin Weather", None, "Kelp", 2)]


def test_an_underline_beside_a_dash_is_the_slash_between_two_acts(tmp_path):
    paths = [
        "Ada Vale _ Tin Weather - Split/01 - Ada Vale - Salt.mp3",
        "Ada Vale _ Tin Weather - Split/02 - Tin Weather - Foam.mp3",
        "Ada Vale _ Tin Weather - Split/03 - Tin Weather - Reeds.mp3",
    ]
    rows = [_row(tmp_path, paths, which) for which in range(3)]
    assert [_named(row) for row in rows] == [
        ("Ada Vale", "Split", "Salt", 1),
        ("Tin Weather", "Split", "Foam", 2),
        ("Tin Weather", "Split", "Reeds", 3),
    ]
    assert {row["album_artist"] for row in rows} == {"Ada Vale / Tin Weather"}


def test_an_underline_alone_stands_between_the_artist_and_the_record(tmp_path):
    assert _named(_row(tmp_path, ["Sister Juniper _ Low Tide/01 Salt.mp3"]))[:2] == ("Sister Juniper", "Low Tide")


def test_a_name_written_as_an_address_with_its_year_is_one_name_and_nobody_s(tmp_path):
    paths = ["hd-glass-harbor-2011/01. Salt.flac", "hd-glass-harbor-2011/02. Ember.flac"]
    row = _row(tmp_path, paths)
    assert (row["artist"], row["year"], row["title"]) == (None, 2011, "Salt")


# --- What a file's name is made of ---------------------------------------------


def test_the_artist_and_the_record_run_together_in_front_of_the_number(tmp_path):
    paths = ["Ada Vale/Low Tide/Ada Vale Low Tide - 01 - Salt.mp3", "Ada Vale/Low Tide/Ada Vale Low Tide - 02 - Kelp.mp3"]
    assert _rows(tmp_path, paths) == [("Ada Vale", "Low Tide", "Salt", 1), ("Ada Vale", "Low Tide", "Kelp", 2)]


def test_a_record_with_no_letters_in_its_name(tmp_path):
    # Found on a real library: "!" has nothing to compare, and is not said
    # twice.
    paths = ["Tin Weather/! (2018)/CD 01/Tin Weather - ! - 01 - Salt.flac", "Tin Weather/! (2018)/CD 01/Tin Weather - ! - 02 - Kelp.flac"]
    assert _rows(tmp_path, paths) == [("Tin Weather", "!", "Salt", 1), ("Tin Weather", "!", "Kelp", 2)]


def test_who_plays_in_a_bracket_after_the_number(tmp_path):
    paths = ["Mix/01 [Ada Vale] Salt.mp3", "Mix/02 [Tin Weather] Foam.mp3", "Mix/03 [Sister Juniper] Reeds.mp3"]
    assert [(row[0], row[2], row[3]) for row in _rows(tmp_path, paths)] == [
        ("Ada Vale", "Salt", 1),
        ("Tin Weather", "Foam", 2),
        ("Sister Juniper", "Reeds", 3),
    ]


def test_which_recording_in_a_bracket_after_the_number(tmp_path):
    paths = [
        "Marlow Finch/Glass Harbor/01 [Demo] Salt.mp3",
        "Marlow Finch/Glass Harbor/02 [Live] Kelp.mp3",
        "Marlow Finch/Glass Harbor/03 [Demo] Foam.mp3",
    ]
    assert {row[0] for row in _rows(tmp_path, paths)} == {"Marlow Finch"}


def test_a_song_by_somebody(tmp_path):
    paths = [
        "Loose/Salt by Ada Vale.mp3",
        "Loose/Foam by Ada Vale.mp3",
        "Loose/Reeds by Tin Weather.mp3",
        "Loose/Kelp by Tin Weather.mp3",
    ]
    assert [(row[0], row[2]) for row in _rows(tmp_path, paths)] == [
        ("Ada Vale", "Salt"),
        ("Ada Vale", "Foam"),
        ("Tin Weather", "Reeds"),
        ("Tin Weather", "Kelp"),
    ]


def test_by_in_what_a_song_is_called(tmp_path):
    paths = ["Songs/Stand by Me.mp3", "Songs/Side by Side.mp3", "Songs/Day by Day.mp3"]
    assert [(row[0], row[2]) for row in _rows(tmp_path, paths)] == [
        (None, "Stand by Me"),
        (None, "Side by Side"),
        (None, "Day by Day"),
    ]


def test_a_slash_s_stand_in_between_the_song_and_who_plays(tmp_path):
    # The side that comes round again is the artists.
    paths = [
        "Saved/Salt／Ada Vale.mp3",
        "Saved/Foam／Ada Vale.mp3",
        "Saved/Reeds／Tin Weather.mp3",
        "Saved/Kelp／Tin Weather.mp3",
    ]
    assert [(row[0], row[2]) for row in _rows(tmp_path, paths)] == [
        ("Ada Vale", "Salt"),
        ("Ada Vale", "Foam"),
        ("Tin Weather", "Reeds"),
        ("Tin Weather", "Kelp"),
    ]


def test_a_slash_s_stand_in_inside_a_name(tmp_path):
    paths = ["Kept/DC／AC - Salt.mp3", "Kept/DC／AC - Foam.mp3"]
    assert [(row[0], row[2]) for row in _rows(tmp_path, paths)] == [("DC／AC", "Salt"), ("DC／AC", "Foam")]


def test_years_on_loose_songs_are_years_where_more_than_one_has_one(tmp_path):
    paths = ["Bin/Ada Vale - Salt (2004).mp3", "Bin/Tin Weather - Foam (1999).mp3", "Bin/Sister Juniper - Reeds.mp3"]
    rows = [_row(tmp_path, paths, which) for which in range(3)]
    assert [(row["title"], row["year"]) for row in rows] == [("Salt", 2004), ("Foam", 1999), ("Reeds", None)]


def test_the_time_a_backup_was_made_is_no_part_of_a_name(tmp_path):
    paths = ["Copy/Ada Vale - Salt (2019_03_14 10_22_31 UTC).mp3", "Copy/Tin Weather - Foam (2019_03_14 10_22_31 UTC).mp3"]
    assert [(row[0], row[2]) for row in _rows(tmp_path, paths)] == [("Ada Vale", "Salt"), ("Tin Weather", "Foam")]


def test_the_record_in_front_of_the_number_where_many_play(tmp_path):
    paths = ["Dump/Harbor Nights - 03 - Various Artists - Salt.mp3", "Dump/Harbor Nights - 04 - Various Artists - Foam.mp3"]
    assert _rows(tmp_path, paths) == [(None, "Harbor Nights", "Salt", 3), (None, "Harbor Nights", "Foam", 4)]


def test_the_artist_in_front_of_the_number_where_a_title_has_a_dash(tmp_path):
    paths = ["Heap/Marlow Finch - 03 - Suite - Allegro.mp3", "Heap/Marlow Finch - 04 - Suite - Gigue.mp3"]
    assert [(row[0], row[2]) for row in _rows(tmp_path, paths)] == [
        ("Marlow Finch", "Suite - Allegro"),
        ("Marlow Finch", "Suite - Gigue"),
    ]


def test_where_a_splitter_cut_a_long_recording_is_nobody(tmp_path):
    paths = [
        "tape transfers/radio_show_tape_03_00m_00s__05m_00s.mp3",
        "tape transfers/radio_show_tape_03_05m_00s__10m_00s.mp3",
    ]
    assert [row[:2] for row in _rows(tmp_path, paths)] == [(None, None), (None, None)]


# --- The parts of one thing, and which recording --------------------------------


def test_fields_that_differ_by_a_count_and_nothing_else():
    assert _differ_by_a_count(["chapter one", "chapter two", "chapter three"])
    assert _differ_by_a_count(["part 1", "part 2"])
    assert not _differ_by_a_count(["harbor 182", "tide 41"])
    assert not _differ_by_a_count(["2", "3"])


def test_the_chapters_of_a_book_are_not_who_reads_it(tmp_path):
    paths = [
        "Marlow Finch/The Book/01 Chapter One - The Harbor.mp3",
        "Marlow Finch/The Book/02 Chapter Two - The Tide.mp3",
        "Marlow Finch/The Book/03 Chapter Three - The Ferry.mp3",
    ]
    assert _rows(tmp_path, paths) == [
        ("Marlow Finch", "The Book", "Chapter One - The Harbor", 1),
        ("Marlow Finch", "The Book", "Chapter Two - The Tide", 2),
        ("Marlow Finch", "The Book", "Chapter Three - The Ferry", 3),
    ]


@pytest.mark.parametrize("word", ["Part", "Chapter", "Episode", "Side", "Volume", "Teil", "Глава"])
def test_a_piece_and_its_count_in_front_of_a_name_is_where_it_comes(tmp_path, word):
    paths = [f"Heap/{word} 1 - The Harbor.mp3", f"Heap/{word} 2 - The Tide.mp3", f"Heap/{word} 3 - The Ferry.mp3"]
    assert [(row[0], row[2], row[3]) for row in _rows(tmp_path, paths)] == [
        (None, f"{word} 1 - The Harbor", 1),
        (None, f"{word} 2 - The Tide", 2),
        (None, f"{word} 3 - The Ferry", 3),
    ]


def test_a_band_called_by_a_word_and_a_number(tmp_path):
    paths = [
        "Heap/Section 25 - Salt.mp3",
        "Heap/Section 25 - Foam.mp3",
        "Heap/Level 42 - Kelp.mp3",
        "Heap/Harbor 182 - Reeds.mp3",
    ]
    assert [(row[0], row[2]) for row in _rows(tmp_path, paths)] == [
        ("Section 25", "Salt"),
        ("Section 25", "Foam"),
        ("Level 42", "Kelp"),
        ("Harbor 182", "Reeds"),
    ]


def test_songs_and_which_recording_of_each_under_their_artist(tmp_path):
    paths = [
        "Sister Juniper/On Stage/01 Salt - Live.mp3",
        "Sister Juniper/On Stage/02 Foam - Live.mp3",
        "Sister Juniper/On Stage/03 Reeds - Acoustic.mp3",
    ]
    assert [row[0] for row in _rows(tmp_path, paths)] == ["Sister Juniper"] * 3


def test_every_file_names_somebody_else_under_whoever_put_it_together(tmp_path):
    paths = [
        "DJ Kelp/Summer Mix/01 Ada Vale - Salt.mp3",
        "DJ Kelp/Summer Mix/02 Tin Weather - Foam.mp3",
        "DJ Kelp/Summer Mix/03 Sister Juniper - Reeds.mp3",
    ]
    assert _rows(tmp_path, paths) == [
        ("Ada Vale", "Summer Mix", "Salt", 1),
        ("Tin Weather", "Summer Mix", "Foam", 2),
        ("Sister Juniper", "Summer Mix", "Reeds", 3),
    ]


# --- What a download leaves on a name -------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        # What a page's title goes on to say, after a bar.
        ("Salt ｜ Official Video", "Salt"),
        ("Salt | Lyrics", "Salt"),
        ("This | That", "This | That"),
        # The same with the brackets a converter took off.
        ("Ember Official Video", "Ember"),
        ("Ember Official Music Video HD", "Ember"),
        ("Unofficial Video", "Unofficial Video"),
        ("It's Official", "It's Official"),
        ("Home Video", "Home Video"),
        # The mark one player's downloads carry.
        ("Salt [mqms2]", "Salt"),
    ],
)
def test_what_a_page_or_a_player_adds_to_a_name(text, expected):
    assert strip_name_junk(text) == expected


def test_the_two_spaces_a_converter_s_site_leaves_where_a_dash_stood():
    assert _tidy_stem("y2mate.com - Marlow Finch  Salt Official Music Video") == "Marlow Finch - Salt"
    # Typed by hand, two spaces are a slip.
    assert _tidy_stem("Tin Weather  Salt") == "Tin Weather Salt"
