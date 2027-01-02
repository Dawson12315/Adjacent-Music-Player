"""One act's name, or two artists on one song (1 Jan 2027).

"Hale & Wren" in an artist tag may be a duo, or Hale and Wren on a song
together. A file cannot say which, and read alone it is two artists: the
song is Hale's, Wren is credited, and a duo's records end up under half its
name.

The library can say. Where Hale is credited on a song that does not write
"Hale & Wren", or Wren is, they are two artists. Where neither is named
anywhere else, that is one act's name, and its songs, its credit and its
records go under it. Decided over the whole library after every scan, so
that the order files arrive in does not matter, and decided again each
time: the day a song of Wren's own arrives, the two are parted.

Nothing here knows any one name. Every artist and album carries a name no
other test uses: the passes that run after a scan look at the whole library.
"""

import json

from scanner_corpus import T
from tests.test_scanner_whole_library import _old_row, _put, _rows, _scan

from app.utils.artist_parsing import joined_names, split_artist_names


def _by_title(db_session_factory, library) -> dict:
    return {row["title"]: row for row in _rows(db_session_factory, library).values()}


# --- What a field may be joining -------------------------------------------------


def test_a_field_lists_the_stretches_an_ampersand_joins():
    def stretches(text):
        return [(stretch, names) for stretch, names, _, _ in joined_names(text)]

    assert stretches("Hale & Wren") == [("Hale & Wren", ["Hale", "Wren"])]
    assert stretches("Hale, Wren & Finch") == [
        ("Wren & Finch", ["Wren", "Finch"]),
        ("Hale, Wren & Finch", ["Hale", "Wren", "Finch"]),
    ]
    # Whether the stretch stands by itself, and whether it is the field.
    assert [flags[2:] for flags in joined_names("Ada Vale; Hale & Wren")] == [(True, False)]
    assert [flags[2:] for flags in joined_names("Ada Vale, Hale & Wren")] == [(False, False), (True, True)]
    # A man's suffix is part of his name.
    assert stretches("Sammy Vale, Jr. & Ori Penn") == [("Sammy Vale, Jr. & Ori Penn", ["Sammy Vale, Jr.", "Ori Penn"])]
    # Nothing to ask of a name the reader already keeps whole, or of one
    # with nothing joined in it.
    for whole in ["Hollis Vane & His Herons", "Ada Vale", "Hale &", "7 & 11", "Ada Vale, Ben Roan", "Ada Vale and Ben Roan"]:
        assert joined_names(whole) == [], whole


def test_a_field_is_read_with_the_acts_it_is_told_of():
    acts = {"hale & wren", "hale, wren & finch"}

    def known(name: str) -> bool:
        return name.casefold() in acts

    for field, alone, told in [
        ("Hale & Wren", ["Hale", "Wren"], ["Hale & Wren"]),
        ("Ada Vale, Hale & Wren", ["Ada Vale", "Hale", "Wren"], ["Ada Vale", "Hale & Wren"]),
        ("Hale & Wren & Ada Vale", ["Hale", "Wren", "Ada Vale"], ["Hale & Wren", "Ada Vale"]),
        ("Hale, Wren & Finch", ["Hale", "Wren", "Finch"], ["Hale, Wren & Finch"]),
        ("Ada Vale & Ben Roan", ["Ada Vale", "Ben Roan"], ["Ada Vale", "Ben Roan"]),
    ]:
        # A file read alone is told nothing.
        assert split_artist_names(field) == alone, field
        assert split_artist_names(field, known) == told, field


# --- A library of files ----------------------------------------------------------


def test_a_pair_named_nowhere_apart_is_one_act(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Osric Penhallow & Thea Quennell" / "Marram (2019)"
    for number, title in enumerate(["Dunlin", "Sanderling", "Knot"], start=1):
        _put(
            album / f"{number:02d} - {title}.flac",
            T(title=title, artist="Osric Penhallow & Thea Quennell", albumartist="Osric Penhallow & Thea Quennell", album="Marram", track=number),
        )
    # And on somebody else's song, as a guest.
    _put(
        library / "Ysolde Farran" / "Groyne (2021)" / "01 - Shingle.flac",
        T(title="Shingle (feat. Osric Penhallow & Thea Quennell)", artist="Ysolde Farran", album="Groyne", track=1),
    )
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)

    for title in ["Dunlin", "Sanderling", "Knot"]:
        row = rows[title]
        assert row["artist"] == "Osric Penhallow & Thea Quennell", title
        assert row["credits"] == ["Osric Penhallow & Thea Quennell"], title
        assert row["album_artist"] == "Osric Penhallow & Thea Quennell", title
        # Noted as the scanner's own: a later reading may change it.
        assert row["record"]["artist"][:2] == ["tag", "Osric Penhallow & Thea Quennell"]
        assert row["record"]["_seen"]["acts"] == ["Osric Penhallow & Thea Quennell"]
    assert rows["Shingle"]["artist"] == "Ysolde Farran"
    assert rows["Shingle"]["credits"] == ["Ysolde Farran", "Osric Penhallow & Thea Quennell"]

    # Nothing is left to do: a second scan changes no row.
    before = _rows(db_session_factory, library)
    _scan(library, monkeypatch)
    assert _rows(db_session_factory, library) == before


def test_two_artists_on_one_song_stay_two(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # The first has songs of their own.
    _put(library / "Ludo Carnforth" / "Saltmarsh (2018)" / "01 - Eelgrass.flac", T(title="Eelgrass", artist="Ludo Carnforth", album="Saltmarsh", track=1))
    _put(library / "Ludo Carnforth" / "Saltmarsh (2018)" / "02 - Glasswort.flac", T(title="Glasswort", artist="Ludo Carnforth & Mirabel Ashby", album="Saltmarsh", track=2))
    # Only the second has.
    _put(library / "Singles" / "Piers Dunwoody & Sunniva Orme - Samphire.flac", T(title="Samphire", artist="Piers Dunwoody & Sunniva Orme"))
    _put(library / "Sunniva Orme" / "Thrift (2020)" / "01 - Sea Pink.flac", T(title="Sea Pink", artist="Sunniva Orme", album="Thrift", track=1))
    # One is a guest somewhere, which is a song without the other.
    _put(library / "Singles" / "Hartley Vine & Wenna Trescothick - Purslane.flac", T(title="Purslane", artist="Hartley Vine & Wenna Trescothick"))
    _put(library / "Singles" / "Corin Maddox - Orache.flac", T(title="Orache (feat. Wenna Trescothick)", artist="Corin Maddox"))
    # And two who are written the other way round on another song.
    _put(library / "Singles" / "Ansel Borrowby & Edda Linton - Sea Kale.flac", T(title="Sea Kale", artist="Ansel Borrowby & Edda Linton"))
    _put(library / "Singles" / "Edda Linton & Ansel Borrowby - Sea Holly.flac", T(title="Sea Holly", artist="Edda Linton & Ansel Borrowby"))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)

    assert (rows["Glasswort"]["artist"], rows["Glasswort"]["credits"]) == ("Ludo Carnforth", ["Ludo Carnforth", "Mirabel Ashby"])
    assert (rows["Samphire"]["artist"], rows["Samphire"]["credits"]) == ("Piers Dunwoody", ["Piers Dunwoody", "Sunniva Orme"])
    assert (rows["Purslane"]["artist"], rows["Purslane"]["credits"]) == ("Hartley Vine", ["Hartley Vine", "Wenna Trescothick"])
    assert rows["Sea Kale"]["credits"] == ["Ansel Borrowby", "Edda Linton"]
    assert rows["Sea Holly"]["credits"] == ["Edda Linton", "Ansel Borrowby"]
    for row in rows.values():
        assert "acts" not in (row["record"].get("_seen") or {})


def test_the_end_of_a_longer_list_is_not_an_act_without_a_song_of_its_own(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # Three artists on one song, none of them anywhere else: not one
    # artist and a duo, and not one act of three.
    _put(library / "Singles" / "Thrift.flac", T(title="Thrift Hollow", artist="Jory Pascoe, Keziah Rundle & Lowen Tregear"))
    _put(library / "Singles" / "Squill.flac", T(title="Squill Down", artist="Merryn Angove & Nessa Curnow & Perran Oates"))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert rows["Thrift Hollow"]["credits"] == ["Jory Pascoe", "Keziah Rundle", "Lowen Tregear"]
    assert rows["Squill Down"]["credits"] == ["Merryn Angove", "Nessa Curnow", "Perran Oates"]

    # With songs that are the pair's own, the list ends in that act.
    _put(library / "Keziah Rundle & Lowen Tregear" / "Spurrey (2017)" / "01 - Campion.flac", T(title="Campion", artist="Keziah Rundle & Lowen Tregear", album="Spurrey", track=1))
    _put(library / "Keziah Rundle & Lowen Tregear" / "Spurrey (2017)" / "02 - Catchfly.flac", T(title="Catchfly", artist="Keziah Rundle & Lowen Tregear", album="Spurrey", track=2))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert rows["Campion"]["credits"] == ["Keziah Rundle & Lowen Tregear"]
    assert rows["Thrift Hollow"]["credits"] == ["Jory Pascoe", "Keziah Rundle & Lowen Tregear"]
    assert rows["Thrift Hollow"]["artist"] == "Jory Pascoe"
    assert rows["Squill Down"]["credits"] == ["Merryn Angove", "Nessa Curnow", "Perran Oates"]


def test_a_pair_the_library_names_on_several_records_is_one_act(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # A duo with no record of its own here, only ever somebody's guests:
    # named at the end of a list, in a guest list and in a title, on three
    # people's records, and neither of them anywhere without the other.
    _put(
        library / "Arthek Bolitho" / "Marram (2011)" / "01 - Swale.flac",
        T(title="Swale", artist="Arthek Bolitho, Hedra Trevaskis & Ia Vellanoweth", albumartist="Arthek Bolitho", album="Marram", track=1),
    )
    _put(
        library / "Casworon Dyer" / "Glasswort (2013)" / "03 - Saltpan.flac",
        T(title="Saltpan", artist="Casworon Dyer feat. Hedra Trevaskis & Ia Vellanoweth", albumartist="Casworon Dyer", album="Glasswort", track=3),
    )
    _put(
        library / "Gerens Ead" / "Sea Blite (2016)" / "02 - Creekhead.flac",
        T(title="Creekhead (feat. Hedra Trevaskis & Ia Vellanoweth)", artist="Gerens Ead", albumartist="Gerens Ead", album="Sea Blite", track=2),
    )
    # And behind a word that joins names, on a song of someone the library
    # has songs by alone (so that the word joins two artists).
    _put(library / "Ruan Sara" / "Eelgrass (2014)" / "01 - Wrack.flac", T(title="Wrack Bed", artist="Ruan Sara", album="Eelgrass", track=1))
    _put(library / "Singles" / "Ruan Sara vs Hedra Trevaskis & Ia Vellanoweth - Tideway.flac", T(title="Tideway", artist="Ruan Sara vs Hedra Trevaskis & Ia Vellanoweth"))

    # Two guests who play all through one record are two guests: one
    # record says they were in the room, not that they are an act.
    for number in (1, 2, 3):
        _put(
            library / "Kitto Nance" / "Sea Aster (2018)" / f"{number:02d} - Pan {number}.flac",
            T(title=f"Salt Pan {number}", artist="Kitto Nance feat. Lowena Opie & Morwen Pengelly", albumartist="Kitto Nance", album="Sea Aster", track=number),
        )
    # And so are two on one song, in the two places it is kept.
    for folder, number in (("Sea Rush (2019)", 4), ("Sea Rush - Single (2019)", 1)):
        _put(
            library / "Piran Treloar" / folder / f"{number:02d} - Rill.flac",
            T(title="Rill", artist="Piran Treloar feat. Tegen Udy & Wella Venton", albumartist="Piran Treloar", album=folder.split(" (")[0], track=number),
        )

    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert rows["Swale"]["credits"] == ["Arthek Bolitho", "Hedra Trevaskis & Ia Vellanoweth"]
    assert rows["Saltpan"]["credits"] == ["Casworon Dyer", "Hedra Trevaskis & Ia Vellanoweth"]
    assert rows["Creekhead"]["credits"] == ["Gerens Ead", "Hedra Trevaskis & Ia Vellanoweth"]
    assert (rows["Tideway"]["artist"], rows["Tideway"]["credits"]) == ("Ruan Sara", ["Ruan Sara", "Hedra Trevaskis & Ia Vellanoweth"])
    for number in (1, 2, 3):
        assert rows[f"Salt Pan {number}"]["credits"] == ["Kitto Nance", "Lowena Opie", "Morwen Pengelly"]
    assert rows["Rill"]["credits"] == ["Piran Treloar", "Tegen Udy", "Wella Venton"]

    # Read again, it is the same; and the day one of them has a song of
    # their own, they are two people who have played together.
    _scan(library, monkeypatch, reread=True)
    assert {title: row["credits"] for title, row in _by_title(db_session_factory, library).items()} == {
        title: row["credits"] for title, row in rows.items()
    }
    _put(library / "Ia Vellanoweth" / "Orache (2021)" / "01 - Strand.flac", T(title="Strand Flat", artist="Ia Vellanoweth", album="Orache", track=1))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert rows["Swale"]["credits"] == ["Arthek Bolitho", "Hedra Trevaskis", "Ia Vellanoweth"]
    assert rows["Saltpan"]["credits"] == ["Casworon Dyer", "Hedra Trevaskis", "Ia Vellanoweth"]
    assert rows["Creekhead"]["credits"] == ["Gerens Ead", "Hedra Trevaskis", "Ia Vellanoweth"]
    assert rows["Tideway"]["credits"] == ["Ruan Sara", "Hedra Trevaskis", "Ia Vellanoweth"]


def test_three_names_are_one_act_where_they_keep_together(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Tamsin, Ughtred & Verity" / "Bladderwrack (2016)"
    _put(album / "01 - Kelp.flac", T(title="Kelp Line", artist="Tamsin Hext, Ughtred Jago & Verity Kitto", album="Bladderwrack", track=1))
    _scan(library, monkeypatch)
    assert _by_title(db_session_factory, library)["Kelp Line"]["credits"] == ["Tamsin Hext", "Ughtred Jago", "Verity Kitto"]

    _put(album / "02 - Wrack.flac", T(title="Wrack Line", artist="Tamsin Hext, Ughtred Jago & Verity Kitto", album="Bladderwrack", track=2))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    for title in ["Kelp Line", "Wrack Line"]:
        assert rows[title]["artist"] == "Tamsin Hext, Ughtred Jago & Verity Kitto", title
        assert rows[title]["credits"] == ["Tamsin Hext, Ughtred Jago & Verity Kitto"], title


def test_an_act_is_parted_the_day_one_of_them_has_a_song_of_their_own(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Branwell Odgers & Clemmie Pender" / "Sea Rocket (2015)"
    for number, title in enumerate(["Strandline", "Foredune"], start=1):
        _put(
            album / f"{number:02d} - {title}.flac",
            T(title=title, artist="Branwell Odgers & Clemmie Pender", albumartist="Branwell Odgers & Clemmie Pender", album="Sea Rocket", track=number),
        )
    _scan(library, monkeypatch)
    first = _rows(db_session_factory, library)
    assert {row["artist"] for row in first.values()} == {"Branwell Odgers & Clemmie Pender"}
    assert {row["album_artist"] for row in first.values()} == {"Branwell Odgers & Clemmie Pender"}

    _put(library / "Clemmie Pender" / "Yellow Horn (2022)" / "01 - Slack.flac", T(title="Dune Slack", artist="Clemmie Pender", album="Yellow Horn", track=1))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    for title in ["Strandline", "Foredune"]:
        row = rows[title]
        assert row["artist"] == "Branwell Odgers", title
        assert row["credits"] == ["Branwell Odgers", "Clemmie Pender"], title
        assert row["album_artist"] == "Branwell Odgers", title
        assert row["record"]["artist"][:2] == ["tag", "Branwell Odgers"]
        assert "acts" not in (row["record"].get("_seen") or {}) and "act_artist" not in (row["record"].get("_seen") or {})
    assert rows["Dune Slack"]["credits"] == ["Clemmie Pender"]


def test_the_order_files_arrive_in_does_not_matter(tmp_path, monkeypatch, db_session_factory):
    # The solo record first, then the song together: the same end.
    library = tmp_path / "library"
    _put(library / "Denzil Rosewarne" / "Lyme Grass (2014)" / "01 - Blowout.flac", T(title="Blowout Ridge", artist="Denzil Rosewarne", album="Lyme Grass", track=1))
    _scan(library, monkeypatch)
    _put(library / "Singles" / "Together.flac", T(title="Embryo Dune", artist="Elowen Sandercock & Denzil Rosewarne"))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert rows["Embryo Dune"]["credits"] == ["Elowen Sandercock", "Denzil Rosewarne"]

    # The songs of an act a scan at a time: two artists while there is one
    # song to go on, one act from the second, whichever comes first.
    for number, title in enumerate(["Grey Dune", "Yellow Dune", "Fixed Dune"], start=1):
        _put(library / "Fenella Tangye & Gawen Uren" / "Dunes (2013)" / f"{number:02d} - {title}.flac", T(title=title, artist="Fenella Tangye & Gawen Uren", album="Dunes", track=number))
        _scan(library, monkeypatch)
        rows = _by_title(db_session_factory, library)
        credits = {tuple(rows[name]["credits"]) for name in ["Grey Dune", "Yellow Dune", "Fixed Dune"][:number]}
        assert credits == ({("Fenella Tangye", "Gawen Uren")} if number == 1 else {("Fenella Tangye & Gawen Uren",)})


def test_one_song_together_is_two_artists_in_every_version_of_it(tmp_path, monkeypatch, db_session_factory):
    # Two people nobody has anything else by, and one song: nothing says
    # they are an act, and a library of singles is full of such pairs.
    library = tmp_path / "library"
    for name, title in [
        ("one", "Slipway"),
        ("two", "Slipway (Remix)"),
        ("three", "Slipway - Radio Edit"),
        ("four", "Slipway [Live] (2019)"),
    ]:
        _put(library / "Singles" / f"{name}.flac", T(title=title, artist="Gerens Nankivell & Hyacinth Opie"))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert {tuple(row["credits"]) for row in rows.values()} == {("Gerens Nankivell", "Hyacinth Opie")}
    assert {row["artist"] for row in rows.values()} == {"Gerens Nankivell"}


def test_an_artist_somebody_typed_or_looked_up_is_left_alone(tmp_path, monkeypatch, db_session_factory):
    from app.models.track import Track

    library = tmp_path / "library"
    album = library / "Hedrek Vosper & Ibbie Wearne" / "Marram Hollow (2012)"
    for number, title in enumerate(["Wind Shadow", "Sand Sheet", "Deflation"], start=1):
        _put(album / f"{number:02d} - {title}.flac", T(title=title, artist="Hedrek Vosper & Ibbie Wearne", album="Marram Hollow", track=number))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert {tuple(row["credits"]) for row in rows.values()} == {("Hedrek Vosper & Ibbie Wearne",)}

    # Somebody says the first song is Hedrek's, with Ibbie credited.
    db = db_session_factory()
    try:
        from app.models.track_artist import TrackArtist

        track = db.get(Track, rows["Wind Shadow"]["id"])
        record = json.loads(track.scan_record)
        track.artist = "Hedrek Vosper"
        record["artist"] = ["edit", "Hedrek Vosper"]
        record.get("_seen", {}).pop("acts", None)
        track.scan_record = json.dumps(record)
        db.query(TrackArtist).filter(TrackArtist.track_id == track.id).delete()
        db.add(TrackArtist(track_id=track.id, artist_name="Hedrek Vosper", position=0))
        db.add(TrackArtist(track_id=track.id, artist_name="Ibbie Wearne", position=1))
        db.commit()
    finally:
        db.close()
    _put(album / "04 - Slip Face.flac", T(title="Slip Face", artist="Hedrek Vosper & Ibbie Wearne", album="Marram Hollow", track=4))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert (rows["Wind Shadow"]["artist"], rows["Wind Shadow"]["credits"]) == ("Hedrek Vosper", ["Hedrek Vosper", "Ibbie Wearne"])
    assert rows["Wind Shadow"]["record"]["artist"][:2] == ["edit", "Hedrek Vosper"]
    # The song still writes the pair's name: the others are still the act's.
    for title in ["Sand Sheet", "Deflation", "Slip Face"]:
        assert rows[title]["credits"] == ["Hedrek Vosper & Ibbie Wearne"], title


def test_reading_every_file_again_ends_where_it_began(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Jenifer Yelland & Kit Zennor" / "Blown Sand (2011)"
    for number, title in enumerate(["Saltation", "Creep"], start=1):
        _put(
            album / f"{number:02d} - {title}.flac",
            T(title=title, artist="Jenifer Yelland & Kit Zennor", albumartist="Jenifer Yelland & Kit Zennor", album="Blown Sand", track=number),
        )
    _put(library / "Singles" / "Loveday Angwin - Suspension.flac", T(title="Suspension (feat. Jenifer Yelland & Kit Zennor)", artist="Loveday Angwin"))
    _scan(library, monkeypatch)
    before = _rows(db_session_factory, library)
    assert {row["album_artist"] for path, row in before.items() if "Blown Sand" in path} == {"Jenifer Yelland & Kit Zennor"}

    def shown(rows):
        return {path: {name: row[name] for name in ("title", "artist", "album", "album_artist", "credits")} for path, row in rows.items()}

    _scan(library, monkeypatch, reread=True)
    again = _rows(db_session_factory, library)
    assert shown(again) == shown(before)
    assert all(row["record"]["_seen"]["acts"] == ["Jenifer Yelland & Kit Zennor"] for row in again.values())
    # And nothing is left over for the next scan, or the next reading.
    _scan(library, monkeypatch)
    assert _rows(db_session_factory, library) == again
    _scan(library, monkeypatch, reread=True)
    assert _rows(db_session_factory, library) == again


def test_a_name_read_from_a_file_name_is_asked_the_same(tmp_path, monkeypatch, db_session_factory):
    # No tags at all: the artist is in the file's name.
    library = tmp_path / "library"
    _put(library / "Mawgan Bolitho & Nonna Chegwin - Ripple Mark.mp3")
    _put(library / "Mawgan Bolitho & Nonna Chegwin - Swash Mark.mp3")
    _put(library / "Oby Dungey & Pascow Eva - Rill Mark.mp3")
    _put(library / "Pascow Eva - Backwash.mp3")
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert rows["Ripple Mark"]["artist"] == "Mawgan Bolitho & Nonna Chegwin"
    assert rows["Swash Mark"]["credits"] == ["Mawgan Bolitho & Nonna Chegwin"]
    assert rows["Rill Mark"]["credits"] == ["Oby Dungey", "Pascow Eva"]


def test_songs_already_in_the_library_are_looked_over_once_without_a_file_being_read(tmp_path, monkeypatch, db_session_factory):
    from app.db_migrations import settle_credits_once
    from app.models.app_setting import AppSetting
    from app.models.track_artist import TrackArtist

    library = tmp_path / "library"
    paths = []
    for number, title in enumerate(["Berm", "Cusp"], start=1):
        path = _put(library / "Rosen Floyd & Senara Goss" / "Foreshore" / f"{number:02d} - {title}.flac")
        paths.append(path)
        # As the build before left it: the song the first half's, the
        # second credited, the record under half the name.
        track_id = _old_row(
            db_session_factory, path, title, "Rosen Floyd", album="Foreshore", track_number=number,
            raw=(title, "Rosen Floyd & Senara Goss", "Foreshore"), album_artist="Rosen Floyd",
        )
        db = db_session_factory()
        try:
            db.add(TrackArtist(track_id=track_id, artist_name="Senara Goss", position=1))
            db.commit()
        finally:
            db.close()
    for path in paths:
        path.unlink()

    db = db_session_factory()
    try:
        settings = db.query(AppSetting).order_by(AppSetting.id.asc()).first()
        if settings is not None:
            settings.credits_settled = None
            db.commit()
    finally:
        db.close()
    settle_credits_once()

    rows = _by_title(db_session_factory, library)
    for title in ["Berm", "Cusp"]:
        assert rows[title]["artist"] == "Rosen Floyd & Senara Goss", title
        assert rows[title]["credits"] == ["Rosen Floyd & Senara Goss"], title
        assert rows[title]["album_artist"] == "Rosen Floyd & Senara Goss", title

    # Once: the flag is set, and a second start does nothing.
    db = db_session_factory()
    try:
        assert db.query(AppSetting).order_by(AppSetting.id.asc()).first().credits_settled is True
    finally:
        db.close()


# --- Who a song bills, and who the Artists list shows ----------------------------


def _billing(db_session_factory, library) -> dict:
    """song title -> {credited name: how the song bills them}."""
    from app.models.track import Track
    from app.models.track_artist import TrackArtist

    db = db_session_factory()
    try:
        found: dict = {}
        rows = (
            db.query(Track.title, TrackArtist.artist_name, TrackArtist.billing)
            .join(TrackArtist, TrackArtist.track_id == Track.id)
            .filter(Track.file_path.like(f"{library}%"))
        )
        for title, name, billing in rows:
            found.setdefault(title, {})[name] = billing
        return found
    finally:
        db.close()


def _listed(db_session_factory, **options) -> set:
    from app.routes.artists import listed_artists

    db = db_session_factory()
    try:
        return {name for (name,) in listed_artists(db, **options).all()}
    finally:
        db.close()


def test_a_record_two_people_made_lists_both_and_a_guest_is_not_listed(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # Talan has records of his own, so "Talan Bray & Ursell Coad" is two
    # artists; and the record they made together is billed to both.
    _put(library / "Talan Bray" / "Ebb (2010)" / "01 - Neap Hour.flac", T(title="Neap Hour", artist="Talan Bray", album="Ebb", track=1))
    joint = library / "Talan Bray" / "Neap (2012)"
    for number, title in enumerate(["Low Water", "Spring Tide", "Flood"], start=1):
        _put(joint / f"{number:02d} - {title}.flac", T(title=title, artist="Talan Bray & Ursell Coad", albumartist="Talan Bray & Ursell Coad", album="Neap", track=number))
    # One song of his own record bills somebody beside him, one names a
    # guest, and one lists people the way some taggers write guests.
    _put(library / "Talan Bray" / "Ebb (2010)" / "02 - Overfalls.flac", T(title="Overfalls", artist="Talan Bray & Vyvyan Dyer", album="Ebb", track=2))
    _put(library / "Talan Bray" / "Ebb (2010)" / "03 - Race.flac", T(title="Tide Race (feat. Wilmot Eddy)", artist="Talan Bray", album="Ebb", track=3))
    _put(library / "Talan Bray" / "Ebb (2010)" / "04 - Eddy.flac", T(title="Back Eddy", artist="Talan Bray; Ximena Foss; Yestin Gill", album="Ebb", track=4))
    _scan(library, monkeypatch)

    billing = _billing(db_session_factory, library)
    assert billing["Low Water"] == {"Talan Bray": 2, "Ursell Coad": 2}
    assert billing["Overfalls"] == {"Talan Bray": 2, "Vyvyan Dyer": 1}
    assert billing["Tide Race"] == {"Talan Bray": 2, "Wilmot Eddy": 0}
    assert billing["Back Eddy"] == {"Talan Bray": 2, "Ximena Foss": 1, "Yestin Gill": 1}

    listed = _listed(db_session_factory)
    assert {"Talan Bray", "Ursell Coad"} <= listed
    assert not {"Vyvyan Dyer", "Wilmot Eddy", "Ximena Foss", "Yestin Gill"} & listed
    # Everyone is a name the library can still list, and a page of songs.
    assert {"Vyvyan Dyer", "Wilmot Eddy", "Ximena Foss", "Yestin Gill", "Ursell Coad"} <= _listed(db_session_factory, guests=True)


def test_a_song_added_to_a_record_counts_for_the_others(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    _put(library / "Zennor Hoskin" / "Fetch (2009)" / "01 - Swell.flac", T(title="Ground Swell", artist="Zennor Hoskin", album="Fetch", track=1))
    album = library / "Zennor Hoskin" / "Seiche (2011)"
    # Three songs of five are billed to both: the record is both's.
    for number, title in enumerate(["Standing Wave", "Node", "Antinode"], start=1):
        _put(album / f"{number:02d} - {title}.flac", T(title=title, artist="Zennor Hoskin & Avis Jewell", album="Seiche", track=number))
    for number, title in enumerate(["Bore", "Surge"], start=4):
        _put(album / f"{number:02d} - {title}.flac", T(title=title, artist="Zennor Hoskin", album="Seiche", track=number))
    _scan(library, monkeypatch)
    assert "Avis Jewell" in _listed(db_session_factory)

    # Two more of his own: she is on three of seven now, a guest on his record.
    for number, title in enumerate(["Rip", "Undertow"], start=6):
        _put(album / f"{number:02d} - {title}.flac", T(title=title, artist="Zennor Hoskin", album="Seiche", track=number))
    _scan(library, monkeypatch)
    assert "Avis Jewell" not in _listed(db_session_factory)
    assert _billing(db_session_factory, library)["Node"] == {"Zennor Hoskin": 2, "Avis Jewell": 1}


def test_one_song_of_somebody_elses_record_is_not_theirs(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    _put(library / "Bethan Kneebone" / "Drift (2008)" / "01 - Longshore.flac", T(title="Longshore", artist="Bethan Kneebone", albumartist="Bethan Kneebone", album="Drift", track=1))
    # One song kept from a longer record of hers (its own tags count it:
    # song 4 of 9). Whoever the artist field puts beside her is billed on
    # one song of her record, as a guest is. (What a single says, and a
    # record whose album artist names both: test_scanner_joined_names.)
    _put(
        library / "Bethan Kneebone" / "Spit (2013)" / "04 - Spit.flac",
        T(title="Spit Head", artist="Bethan Kneebone & Cador Lanyon", albumartist="Bethan Kneebone", album="Spit", raw={"TRACKNUMBER": "4/9"}),
    )
    _scan(library, monkeypatch)
    listed = _listed(db_session_factory)
    assert "Bethan Kneebone" in listed and "Cador Lanyon" not in listed
    assert _billing(db_session_factory, library)["Spit Head"] == {"Bethan Kneebone": 2, "Cador Lanyon": 1}


# --- A leader and a band, and an act spelled two ways ----------------------------


def test_a_leader_and_a_band_with_one_song_are_one_act(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # One song is enough for a name that reads as a leader's and a band's,
    # where neither is named anywhere else. Two people with one song
    # together are still two artists.
    _put(library / "Singles" / "one.flac", T(title="Overwash", artist="Ebrel Nance & The Gannets"))
    _put(library / "Singles" / "two.flac", T(title="Backbarrier", artist="Gwenna Pascoe & Hyacinth Retallack"))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert (rows["Overwash"]["artist"], rows["Overwash"]["credits"]) == ("Ebrel Nance & The Gannets", ["Ebrel Nance & The Gannets"])
    assert rows["Backbarrier"]["credits"] == ["Gwenna Pascoe", "Hyacinth Retallack"]

    # The day the leader has a song alone, the library shows two artists.
    _put(library / "Singles" / "three.flac", T(title="Flood Tide Delta", artist="Ebrel Nance"))
    _scan(library, monkeypatch)
    assert _by_title(db_session_factory, library)["Overwash"]["credits"] == ["Ebrel Nance", "The Gannets"]


def test_an_act_written_with_and_on_one_song_is_still_the_act(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    for number, title in enumerate(["Swash Bar", "Ridge", "Runnel Head"], start=1):
        _put(library / "Singles" / f"{number}.flac", T(title=title, artist="Isolde Tangye & Jacca Uglow"))
    # One file spells the join out: the whole name, credited as one, is
    # not the two of them standing apart.
    _put(library / "Singles" / "4.flac", T(title="Low Tide Terrace", artist="Isolde Tangye and Jacca Uglow"))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    for title in ["Swash Bar", "Ridge", "Runnel Head", "Low Tide Terrace"]:
        assert rows[title]["credits"] == ["Isolde Tangye & Jacca Uglow"], title


# --- A name drawn with slashes ---------------------------------------------------


def test_a_slash_that_draws_a_letter_is_part_of_the_name():
    from app.services.metadata_normalizer import normalize_artist_list, normalize_primary_artist
    from app.utils.artist_parsing import split_guest_names

    # Tight against a backslash or an upright, a slash is a stroke.
    assert split_artist_names("Thane/\\/yre") == ["Thane/\\/yre"]
    assert split_artist_names("Orlo Fenwick, Thane/\\/yre") == ["Orlo Fenwick", "Thane/\\/yre"]
    assert split_artist_names("|/|ara; Ada Vale") == ["|/|ara", "Ada Vale"]
    assert split_artist_names("M/\\RA/Ada Vale") == ["M/\\RA", "Ada Vale"]
    assert normalize_primary_artist("Thane/\\/yre & Orlo Fenwick") == "Thane/\\/yre"
    assert normalize_artist_list("Ada Vale feat. Thane/\\/yre") == ["Ada Vale", "Thane/\\/yre"]
    assert split_guest_names("Thane/\\/yre, Ada Vale/Ben Roan") == ["Thane/\\/yre", "Ada Vale", "Ben Roan"]
    # Between two names it is what it always was.
    assert split_artist_names("Ada Vale/Ben Roan") == ["Ada Vale", "Ben Roan"]
    assert split_artist_names("Ada Vale / Ben Roan") == ["Ada Vale", "Ben Roan"]


def test_a_name_drawn_with_slashes_is_one_artist_in_a_library(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    _put(library / "Loose" / "one.flac", T(title="Cuspate", artist="Emblyn/\\/oon"))
    _put(library / "Loose" / "two.flac", T(title="Foreland", artist="Ferris Penrose, Emblyn/\\/oon"))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert (rows["Cuspate"]["artist"], rows["Cuspate"]["credits"]) == ("Emblyn/\\/oon", ["Emblyn/\\/oon"])
    assert rows["Foreland"]["credits"] == ["Ferris Penrose", "Emblyn/\\/oon"]
