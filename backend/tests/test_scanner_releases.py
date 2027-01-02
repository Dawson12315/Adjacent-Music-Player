"""Two releases under one name (1 Jan 2027).

A music manager files what it downloads by the album its tags name. A
single is tagged with the album it led to, so the album's folder ends up
holding both: two songs at track 1, two at track 2, and a list that shows
every place twice. The names of the files do not help, since both releases
were named by the same rule.

The tags part them. Each file says how many songs its release has ("1/11"
beside "1/3"), or some lie in the record's disc folders and some loose
beside those. Two such sets that claim the same places and have a song in
common are an album and its single, and the smaller is shown as a record
of its own, called by its size as a shop does. With no song in common they
are the parts of one record, and stay one.

And where those say nothing, what else the tags say of a release does:
what kind it is ("Single", "EP"), its barcode, what it was ripped from,
how many discs it has. The same tags name the smaller one, and tell a
shorter edition of a record from a second copy of some of its files.

Every artist and album here carries a name no other test uses.
"""

import os

from scanner_corpus import T
from tests.test_scanner_whole_library import _put, _rows, _scan

from app.services.metadata import extract_track_metadata


def _albums(rows: dict) -> dict:
    """album -> the places its songs take, in order."""
    found: dict = {}
    for row in rows.values():
        found.setdefault(row["album"], []).append((row["disc_number"] or 1, row["track_number"]))
    return {album: sorted(places) for album, places in found.items()}


def _numbered(total: int, number: int) -> dict:
    return {"TRACKNUMBER": f"{number}/{total}"}


def test_a_file_says_how_many_songs_its_release_has(tmp_path):
    for name, raw, total in [
        ("slash.flac", {"TRACKNUMBER": "3/11"}, 11),
        ("own.flac", {"TRACKNUMBER": "3", "TRACKTOTAL": "11"}, 11),
        ("other.flac", {"TRACKNUMBER": "3", "TOTALTRACKS": "4"}, 4),
        ("none.flac", {"TRACKNUMBER": "3"}, None),
        ("junk.flac", {"TRACKNUMBER": "3/x"}, None),
    ]:
        path = _put(tmp_path / name, T(title="Ebb", artist="Ada Vale", album="Tide", raw=raw))
        read = extract_track_metadata(str(path))
        assert (read["track_number"], read["track_total"]) == (3, total), name


def test_an_album_and_its_single_in_one_folder_are_two_records(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    folder = library / "Isolde Marchbanks" / "Tidewrack (2022)"
    for number, title in enumerate(["Strand", "Tidewrack", "Cobble", "Shingle Bank", "Swash"], start=1):
        _put(folder / f"Isolde Marchbanks - Tidewrack - {number:02d} - {title}.flac", T(title=title, artist="Isolde Marchbanks", album="Tidewrack", date="2022", raw=_numbered(5, number)))
    # The single, filed into the album's folder and named by the same rule.
    for number, title in enumerate(["Tidewrack", "Tidewrack (Dusk Remix)", "Tidewrack (Live)"], start=1):
        _put(folder / f"Isolde Marchbanks - Tidewrack - {number:02d} - {title} [single].flac", T(title=title, artist="Isolde Marchbanks", album="Tidewrack", date="2022", raw=_numbered(3, number)))

    result = _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert result["separated"] == 3
    assert _albums(rows) == {
        "Tidewrack": [(1, 1), (1, 2), (1, 3), (1, 4), (1, 5)],
        "Tidewrack - Single": [(1, 1), (1, 2), (1, 3)],
    }
    single = [row for row in rows.values() if row["album"] == "Tidewrack - Single"]
    assert {row["title"] for row in single} == {"Tidewrack", "Tidewrack (Dusk Remix)", "Tidewrack (Live)"}
    assert all(row["record"]["album"] == ["release", "Tidewrack - Single"] for row in single)

    # Settled: nothing more to do, and reading every file again decides the same.
    assert _scan(library, monkeypatch)["separated"] == 0
    _scan(library, monkeypatch, reread=True)
    assert _albums(_rows(db_session_factory, library)) == _albums(rows)
    assert _scan(library, monkeypatch)["separated"] == 0


def test_the_smaller_release_is_called_by_its_size_or_its_year(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # Five songs of seven: an EP, as shops count.
    folder = library / "Lorcan Whitlow" / "Saltings Lane (2020)"
    for number in range(1, 9):
        _put(folder / f"{number:02d} - Lane {number}.flac", T(title=f"Lane {number}", artist="Lorcan Whitlow", album="Saltings Lane", date="2020", raw=_numbered(8, number)))
    for number in range(1, 6):
        _put(folder / f"{number:02d} - Lane {number} (Demo).flac", T(title=f"Lane {number} (Demo)", artist="Lorcan Whitlow", album="Saltings Lane", date="2020", raw=_numbered(5, number)))
    # Years apart: called by its year, as two folders of one name are.
    folder = library / "Lorcan Whitlow" / "Creek Mouth (2015)"
    for number in range(1, 5):
        _put(folder / f"{number:02d} - Creek {number}.flac", T(title=f"Creek {number}", artist="Lorcan Whitlow", album="Creek Mouth", date="2015", raw=_numbered(4, number)))
    for number in range(1, 3):
        _put(folder / f"{number:02d} - Creek {number} - Single Version.flac", T(title=f"Creek {number} - Single Version", artist="Lorcan Whitlow", album="Creek Mouth", date="2014", raw=_numbered(2, number)))
    # The standard record beside the longer one: called by its count.
    folder = library / "Lorcan Whitlow" / "Sea Wall (2018)"
    for number in range(1, 11):
        _put(folder / f"{number:02d} - Wall {number} (Deluxe).flac", T(title=f"Wall {number}", artist="Lorcan Whitlow", album="Sea Wall", date="2018", raw=_numbered(10, number)))
    for number in range(1, 8):
        _put(folder / f"{number:02d} - Wall {number}.flac", T(title=f"Wall {number}", artist="Lorcan Whitlow", album="Sea Wall", date="2018", raw=_numbered(7, number)))

    _scan(library, monkeypatch)
    albums = _albums(_rows(db_session_factory, library))
    assert sorted(albums) == ["Creek Mouth", "Creek Mouth (2014)", "Saltings Lane", "Saltings Lane - EP", "Sea Wall", "Sea Wall (7 songs)"]
    assert all(len(places) == len(set(places)) for places in albums.values())
    assert (len(albums["Saltings Lane"]), len(albums["Saltings Lane - EP"])) == (8, 5)
    assert (len(albums["Sea Wall"]), len(albums["Sea Wall (7 songs)"])) == (10, 7)


def test_a_single_lying_loose_beside_the_records_discs(tmp_path, monkeypatch, db_session_factory):
    # No file says how many songs its release has: where the files lie does.
    library = tmp_path / "library"
    folder = library / "Perpetua Rook" / "Overfalls (2001)"
    for disc in (1, 2):
        for number in range(1, 4):
            _put(folder / f"CD {disc:02d}" / f"{number:02d} - Fall {disc}{number}.flac", T(title=f"Fall {disc}{number}", artist="Perpetua Rook", album="Overfalls", track=number, disc=disc))
    _put(folder / "01 - Fall 21.flac", T(title="Fall 21", artist="Perpetua Rook", album="Overfalls", track=1, disc=1))
    _put(folder / "02 - Fall 21 (Edit).flac", T(title="Fall 21 (Edit)", artist="Perpetua Rook", album="Overfalls", track=2, disc=1))

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert _albums(rows) == {
        "Overfalls": [(1, 1), (1, 2), (1, 3), (2, 1), (2, 2), (2, 3)],
        "Overfalls - Single": [(1, 1), (1, 2)],
    }


def test_the_parts_of_one_record_stay_one_record(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # Two discs in one folder, no disc in any tag, each counted from one
    # with a total of its own: nothing in common, so one record still.
    folder = library / "Quentin Ashdown" / "Ebb Tide Sessions"
    for number in range(1, 5):
        _put(folder / f"{number:02d} - Morning {number}.flac", T(title=f"Morning {number}", artist="Quentin Ashdown", album="Ebb Tide Sessions", raw=_numbered(4, number)))
    for number in range(1, 4):
        _put(folder / f"{number:02d} - Evening {number}.flac", T(title=f"Evening {number}", artist="Quentin Ashdown", album="Ebb Tide Sessions", raw=_numbered(3, number)))
    # A record with no clash at all, whatever its totals say.
    other = library / "Quentin Ashdown" / "Neap Sessions"
    for number in range(1, 4):
        _put(other / f"{number:02d} - Neap {number}.flac", T(title=f"Neap {number}", artist="Quentin Ashdown", album="Neap Sessions", raw=_numbered(3 if number < 3 else 9, number)))
    # And two copies of one record with nothing to part them.
    twice = library / "Quentin Ashdown" / "Spring Sessions"
    for number in range(1, 3):
        _put(twice / f"{number:02d} - Spring {number}.flac", T(title=f"Spring {number}", artist="Quentin Ashdown", album="Spring Sessions", raw=_numbered(2, number)))
        _put(twice / f"{number:02d} - Spring {number} (1).flac", T(title=f"Spring {number}", artist="Quentin Ashdown", album="Spring Sessions", raw=_numbered(2, number)))

    # A second copy of a record's folder, and a folder with one of its
    # files copied out: the same songs in the same places, by the same tags.
    record = library / "Quentin Ashdown" / "Slack Sessions (2015)"
    for number in range(1, 4):
        _put(record / f"{number:02d} - Slack {number}.flac", T(title=f"Slack {number}", artist="Quentin Ashdown", album="Slack Sessions", track=number, date="2015"))
        _put(library / "Quentin Ashdown" / "Slack Sessions (2015) copy" / f"{number:02d} - Slack {number}.flac", T(title=f"Slack {number}", artist="Quentin Ashdown", album="Slack Sessions", track=number, date="2015"))
    _put(library / "Quentin Ashdown" / "Slack Sessions (2015) backup" / "01 - Slack 1.flac", T(title="Slack 1", artist="Quentin Ashdown", album="Slack Sessions", track=1, date="2015"))

    result = _scan(library, monkeypatch)
    assert result["separated"] == 0
    assert sorted(_albums(_rows(db_session_factory, library))) == ["Ebb Tide Sessions", "Neap Sessions", "Slack Sessions", "Spring Sessions"]


def test_a_single_whose_song_opens_the_album_is_still_a_single(tmp_path, monkeypatch, db_session_factory):
    # The same title in the same place as the album's first song: what
    # says it is no copy is its tags counting one song, not four.
    library = tmp_path / "library"
    folder = library / "Valentin Greaves" / "Headland (2016)"
    for number, title in enumerate(["Headland", "Wave-cut", "Stack", "Arch"], start=1):
        _put(folder / f"{number:02d} - {title}.flac", T(title=title, artist="Valentin Greaves", album="Headland", date="2016", raw=_numbered(4, number)))
    _put(folder / "01 - Headland (single).flac", T(title="Headland", artist="Valentin Greaves", album="Headland", date="2016", raw=_numbered(1, 1)))
    # And one in a folder of its own, under another artist so that the two
    # do not meet: its tags count two songs.
    other = library / "Wystan Crowhurst"
    for number, title in enumerate(["Foreland", "Ness", "Point"], start=1):
        _put(other / "Foreland (2016)" / f"{number:02d} - {title}.flac", T(title=title, artist="Wystan Crowhurst", album="Foreland", date="2016", raw=_numbered(3, number)))
    _put(other / "Foreland (2020)" / "01 - Foreland.flac", T(title="Foreland", artist="Wystan Crowhurst", album="Foreland", date="2016", raw=_numbered(2, 1)))

    _scan(library, monkeypatch)
    assert _albums(_rows(db_session_factory, library)) == {
        "Headland": [(1, 1), (1, 2), (1, 3), (1, 4)],
        "Headland - Single": [(1, 1)],
        "Foreland": [(1, 1), (1, 2), (1, 3)],
        "Foreland - Single": [(1, 1)],
    }


def test_a_folder_that_says_it_is_the_second_disc_is_the_second_disc(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    artist = library / "Rosalind Thackeray"
    for number in range(1, 5):
        _put(artist / "Sandbar (2007)" / f"{number:02d} - Bar {number}.flac", T(title=f"Bar {number}", artist="Rosalind Thackeray", album="Sandbar", track=number, disc=1, date="2007"))
    # Beside it, not inside it; every tag says disc 1 of "Sandbar".
    for number in range(1, 4):
        _put(artist / "Sandbar Disc 2 (2009)" / f"{number:02d} - Spit {number}.flac", T(title=f"Spit {number}", artist="Rosalind Thackeray", album="Sandbar", track=number, disc=1, date="2007"))

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert _albums(rows) == {"Sandbar": [(1, 1), (1, 2), (1, 3), (1, 4), (2, 1), (2, 2), (2, 3)]}
    second = rows[os.path.join("Rosalind Thackeray", "Sandbar Disc 2 (2009)", "01 - Spit 1.flac")]
    assert second["record"]["disc_number"] == ["folder", 2]

    _scan(library, monkeypatch, reread=True)
    assert _albums(_rows(db_session_factory, library)) == _albums(rows)


def test_a_single_in_a_folder_of_its_own_with_nothing_else_to_call_it_by(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    artist = library / "Sebastian Orrery"
    for number, title in enumerate(["Groyne", "Longshore Drift", "Breakwater"], start=1):
        _put(artist / "Longshore Drift (2019)" / f"{number:02d} - {title}.flac", T(title=title, artist="Sebastian Orrery", album="Longshore Drift", track=number, date="2019"))
    # The same name, the same year in its tag, another year on its folder.
    _put(artist / "Longshore Drift (2023)" / "01 - Longshore Drift.flac", T(title="Longshore Drift (feat. Ottilie Crane)", artist="Sebastian Orrery", album="Longshore Drift", date="2019", raw=_numbered(1, 1)))

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert _albums(rows) == {"Longshore Drift": [(1, 1), (1, 2), (1, 3)], "Longshore Drift - Single": [(1, 1)]}


def test_an_album_someone_named_by_hand_is_theirs(tmp_path, monkeypatch, db_session_factory):
    import json

    from app.models.track import Track

    library = tmp_path / "library"
    folder = library / "Theodora Lisle" / "Backshore (2021)"
    for number, title in enumerate(["Backshore", "Berm Crest", "Runnel"], start=1):
        _put(folder / f"{number:02d} - {title}.flac", T(title=title, artist="Theodora Lisle", album="Backshore", date="2021", raw=_numbered(3, number)))
    path = _put(folder / "01 - Backshore (Edit).flac", T(title="Backshore (Edit)", artist="Theodora Lisle", album="Backshore", date="2021", raw=_numbered(1, 1)))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    edit = rows[os.path.relpath(path, library)]
    assert edit["album"] == "Backshore - Single"

    # Someone puts it back with the album; a later reading leaves it there.
    db = db_session_factory()
    try:
        track = db.get(Track, edit["id"])
        record = json.loads(track.scan_record)
        track.album = "Backshore"
        record["album"] = ["edit", "Backshore"]
        track.scan_record = json.dumps(record)
        db.commit()
    finally:
        db.close()
    _scan(library, monkeypatch, reread=True)
    assert _rows(db_session_factory, library)[os.path.relpath(path, library)]["album"] == "Backshore"


def test_what_the_files_names_and_folders_settle_is_one_record(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # A song that came from its single (its tag still says 1 of 1) and was
    # filed as the album's third: the file's name gives it a place nobody
    # else has, so it is the album's third song and no single.
    folder = library / "Ursula Penhale" / "Ebb Channel (2017)"
    for number, title in [(1, "Channel"), (2, "Ebb Channel"), (4, "Gut")]:
        _put(folder / f"{number:02d} - {title}.flac", T(title=title, artist="Ursula Penhale", album="Ebb Channel", date="2017", raw=_numbered(4, number)))
    _put(folder / "03 - Ebb Channel (Single Mix).flac", T(title="Ebb Channel (Single Mix)", artist="Ursula Penhale", album="Ebb Channel", date="2017", raw=_numbered(1, 1)))
    # Two discs in folders of their own, every tag saying disc 1, and a
    # song on both: the folders say which disc, and it is one record.
    box = library / "Ursula Penhale" / "Flood Channel (2019)"
    for disc, count in ((1, 4), (2, 3)):
        for number in range(1, count + 1):
            title = "Flood Channel" if number == 1 else f"Reach {disc}{number}"
            title = f"{title} (Reprise)" if (disc, number) == (2, 1) else title
            _put(box / f"CD {disc:02d}" / f"{number:02d} - {title}.flac", T(title=title, artist="Ursula Penhale", album="Flood Channel", disc=1, date="2019", raw=_numbered(count, number)))

    result = _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert result["separated"] == 0
    assert _albums(rows) == {
        "Ebb Channel": [(1, 1), (1, 2), (1, 3), (1, 4)],
        "Flood Channel": [(1, 1), (1, 2), (1, 3), (1, 4), (2, 1), (2, 2), (2, 3)],
    }
    assert rows[os.path.join("Ursula Penhale", "Ebb Channel (2017)", "03 - Ebb Channel (Single Mix).flac")]["track_number"] == 3


# --- What else the tags say of a release ------------------------------------------


def _typed(kind: str, number: int, total: int | None = None) -> dict:
    return {"TRACKNUMBER": f"{number}/{total}" if total else str(number), "RELEASETYPE": kind}


def test_a_release_is_called_what_its_own_tags_say_it_is(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    artist = library / "Ottoline Verran"
    # Years before the album, in a folder of its own: its tags call it a
    # single, and so is it called, not by its year.
    for number, title in enumerate(["Rip Current", "Feeder", "Neck", "Rip Head"], start=1):
        _put(artist / "Rip Current (2004)" / f"{number:02d} - {title}.flac", T(title=title, artist="Ottoline Verran", album="Rip Current", date="2004", raw=_typed("album", number, 4)))
    for number, title in enumerate(["Rip Current", "Rip Current (Radio Edit)"], start=1):
        _put(artist / "Rip Current (2003)" / f"{number:02d} - {title}.flac", T(title=title, artist="Ottoline Verran", album="Rip Current", date="2003", raw=_typed("single", number, 2)))
    # Two songs the tags call an EP, and five of seven they call an album:
    # the tags' word, not the count.
    for number in range(1, 8):
        _put(artist / "Surf Beat (2010)" / f"{number:02d} - Beat {number}.flac", T(title=f"Beat {number}", artist="Ottoline Verran", album="Surf Beat", date="2010", raw=_typed("album", number, 7)))
    for number in range(1, 3):
        _put(artist / "Surf Beat (2011)" / f"{number:02d} - Beat {number} (Dub).flac", T(title=f"Beat {number} (Dub)", artist="Ottoline Verran", album="Surf Beat", date="2010", raw=_typed("EP", number, 2)))
    for number in range(1, 8):
        _put(artist / "Edge Wave (2014)" / f"{number:02d} - Wave {number} (Long).flac", T(title=f"Wave {number} (Long)", artist="Ottoline Verran", album="Edge Wave", date="2014", raw=_typed("album", number, 7)))
    for number in range(1, 6):
        _put(artist / "Edge Wave (2015)" / f"{number:02d} - Wave {number}.flac", T(title=f"Wave {number}", artist="Ottoline Verran", album="Edge Wave", date="2014", raw=_typed("Album", number, 5)))

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    albums = _albums(rows)
    assert sorted(albums) == ["Edge Wave", "Edge Wave (5 songs)", "Rip Current", "Rip Current - Single", "Surf Beat", "Surf Beat - EP"]
    assert [len(albums[name]) for name in sorted(albums)] == [7, 5, 4, 2, 7, 2]

    _scan(library, monkeypatch, reread=True)
    assert _albums(_rows(db_session_factory, library)) == albums
    assert _scan(library, monkeypatch)["separated"] == 0


def test_the_kind_of_release_parts_two_in_one_folder_that_count_no_songs(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # No file says how many songs its release has, and all lie together:
    # four say "album", two say "single", and two songs claim each place.
    folder = library / "Ambrose Keast" / "Proxigean Tide (2012)"
    for number, title in enumerate(["Proxigean Tide", "Perigee", "Syzygy", "Apogee"], start=1):
        _put(folder / f"{number:02d} - {title}.flac", T(title=title, artist="Ambrose Keast", album="Proxigean Tide", date="2012", raw=_typed("album", number)))
    for number, title in enumerate(["Syzygy", "Syzygy (Instrumental)"], start=1):
        _put(folder / f"{number:02d} - {title} (single).flac", T(title=title, artist="Ambrose Keast", album="Proxigean Tide", date="2012", raw=_typed("single", number)))
    # A twelve-inch filed with half the album: its tags number each side
    # from 1 and count nothing, and its files' names count it through.
    folder = library / "Leofric Tremayne" / "Neap Range (1999)"
    for number, title in enumerate(["Neap Range", "Slack Water", "High Stand", "Turn of Tide"], start=1):
        _put(folder / f"Leofric Tremayne - Neap Range - {number:02d} - {title}.flac", T(title=title, artist="Leofric Tremayne", album="Neap Range", date="1999", raw=_typed("Album", number, 8)))
    for number, (title, tagged) in enumerate([("Neap Range (Club Mix)", 1), ("Neap Range", 2), ("Neap Range (Dub)", 1), ("Neap Range (Radio Edit)", 2)], start=1):
        _put(folder / f"Leofric Tremayne - Neap Range - {number:02d} - {title} [12in].flac", T(title=title, artist="Leofric Tremayne", album="Neap Range", date="1999", raw={"TRACKNUMBER": str(tagged), "RELEASE TYPE": "Maxi-Single"}))

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert _albums(rows) == {
        "Proxigean Tide": [(1, 1), (1, 2), (1, 3), (1, 4)],
        "Proxigean Tide - Single": [(1, 1), (1, 2)],
        "Neap Range": [(1, 1), (1, 2), (1, 3), (1, 4)],
        "Neap Range - Single": [(1, 1), (1, 2), (1, 3), (1, 4)],
    }
    twelve = {row["title"]: row["track_number"] for row in rows.values() if row["album"] == "Neap Range - Single"}
    assert twelve == {"Neap Range (Club Mix)": 1, "Neap Range": 2, "Neap Range (Dub)": 3, "Neap Range (Radio Edit)": 4}

    # Settled, and the same at every reading.
    assert _scan(library, monkeypatch)["separated"] == 0
    _scan(library, monkeypatch, reread=True)
    assert _albums(_rows(db_session_factory, library)) == _albums(rows)


def test_a_shorter_edition_is_a_record_and_a_second_copy_is_not(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"

    def two_discs(artist: str, album: str):
        for disc, titles in ((1, ["Amphidrome", "Node Line", "Cotidal"]), (2, ["Corange", "Kelvin Wave", "Seiche"])):
            for number, title in enumerate(titles, start=1):
                _put(
                    library / artist / f"{album} (2009)" / f"CD{disc}" / f"{number:02d} - {title}.flac",
                    T(title=title, artist=artist, album=album, track=number, disc=disc, date="2009", raw={"DISCTOTAL": "2", "MEDIA": "CD", "BARCODE": "5012345678900"}),
                )

    # Song for song the first disc of the longer edition, in a folder of
    # its own: its tags say one disc, from a download, with another barcode.
    two_discs("Hesper Angear", "Tidal Datum")
    for number, title in enumerate(["Amphidrome", "Node Line", "Cotidal"], start=1):
        _put(
            library / "Hesper Angear" / "Tidal Datum (2010)" / f"{number:02d} - {title}.flac",
            T(title=title, artist="Hesper Angear", album="Tidal Datum", track=number, date="2009", raw={"DISCTOTAL": "1", "MEDIA": "Digital Media", "BARCODE": "5099999999900", "RELEASETYPE": "ep"}),
        )
    # The same files over again, tagged as the record is: a second copy.
    two_discs("Ignatius Carveth", "Chart Datum")
    for number, title in enumerate(["Amphidrome", "Node Line", "Cotidal"], start=1):
        _put(
            library / "Ignatius Carveth" / "Chart Datum (2010)" / f"{number:02d} - {title}.flac",
            T(title=title, artist="Ignatius Carveth", album="Chart Datum", track=number, disc=1, date="2009", raw={"DISCTOTAL": "2", "MEDIA": "CD", "BARCODE": "5012345678900"}),
        )
    # And a stray copy of one song, from somewhere that tags none of it.
    _put(library / "Ignatius Carveth" / "Chart Datum (2009)" / "CD2" / "02 - Kelvin Wave (copy).flac", T(title="Kelvin Wave", artist="Ignatius Carveth", album="Chart Datum", track=2, disc=2, date="2009"))

    _scan(library, monkeypatch)
    albums = _albums(_rows(db_session_factory, library))
    assert albums["Tidal Datum"] == [(1, 1), (1, 2), (1, 3), (2, 1), (2, 2), (2, 3)]
    assert albums["Tidal Datum - EP"] == [(1, 1), (1, 2), (1, 3)]
    assert sorted(albums) == ["Chart Datum", "Tidal Datum", "Tidal Datum - EP"]
    assert len(albums["Chart Datum"]) == 10


def test_a_shorter_edition_tagged_as_the_longer_is_told_by_its_files(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    titles = ["Ebb Channel", "Flood Mark", "Slack Tide", "Overfall", "Eddy Line", "Tide Rip", "Back Eddy", "Standing Wave"]

    def record(artist: str, album: str, folder: str, numbers, note: str | None = None, total: int | None = None):
        """Some songs of one record: tagged alike in every folder, but for
        a note that says nothing of the release (so that the files are
        other files) and, where one is given, a count of its songs."""
        for number in numbers:
            raw = {"TRACKNUMBER": f"{number}/{total}" if total else str(number)}
            if note:
                raw["ENCODEDBY"] = note
            _put(library / artist / folder / f"{number:02d} - {titles[number - 1]}.flac", T(title=titles[number - 1], artist=artist, album=album, date="2014", raw=raw))

    # The record from its first song to where a shorter edition ends, in
    # files of its own: that edition, though no tag says so.
    record("Perran Sowden", "Equinox Range", "Equinox Range (2014)", range(1, 9))
    record("Perran Sowden", "Equinox Range", "Equinox Range (2015)", range(1, 6), note="bought again from another shop")
    # The very files over again: a second copy of some of them.
    record("Rosen Tyack", "Quarter Range", "Quarter Range (2014)", range(1, 9))
    record("Rosen Tyack", "Quarter Range", "Quarter Range (2015)", range(1, 6))
    # Other files, but songs out of the middle of it: no edition starts there.
    record("Sulien Vage", "Mean Range", "Mean Range (2014)", range(1, 9))
    record("Sulien Vage", "Mean Range", "Mean Range (2015)", range(3, 6), note="bought again from another shop")
    # Other files from the first song on, whose own tags count eight songs:
    # some of the record, by their own word.
    record("Talan Wicks", "Ordinary Range", "Ordinary Range (2014)", range(1, 9), total=8)
    record("Talan Wicks", "Ordinary Range", "Ordinary Range (2015)", range(1, 6), note="bought again from another shop", total=8)
    # One song is one song.
    record("Ursell Yelland", "Diurnal Range", "Diurnal Range (2014)", range(1, 9))
    record("Ursell Yelland", "Diurnal Range", "Diurnal Range (2015)", range(1, 2), note="bought again from another shop")
    # And in the record's own folder, a second file for a song is that:
    # the first songs over again for a player that wants another format.
    record("Veryan Zennor", "Great Range", "Great Range (2014)", range(1, 9))
    for number in (1, 2, 3):
        _put(
            library / "Veryan Zennor" / "Great Range (2014)" / f"{number:02d} - {titles[number - 1]} (portable).mp3",
            T(title=titles[number - 1], artist="Veryan Zennor", album="Great Range", track=number, date="2014"),
        )

    _scan(library, monkeypatch)
    albums = _albums(_rows(db_session_factory, library))
    assert albums["Equinox Range"] == [(1, number) for number in range(1, 9)]
    assert albums["Equinox Range - EP"] == [(1, number) for number in range(1, 6)]
    assert len(albums["Quarter Range"]) == 13
    assert len(albums["Mean Range"]) == 11
    assert len(albums["Ordinary Range"]) == 13
    assert len(albums["Diurnal Range"]) == 9
    assert len(albums["Great Range"]) == 11
    assert sorted(albums) == ["Diurnal Range", "Equinox Range", "Equinox Range - EP", "Great Range", "Mean Range", "Ordinary Range", "Quarter Range"]

    # Read again, it is the same.
    _scan(library, monkeypatch, reread=True)
    assert _albums(_rows(db_session_factory, library)) == albums

