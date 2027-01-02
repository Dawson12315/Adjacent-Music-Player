"""Two artists, or one act's name, where a word joins them (1 Jan 2027).

"Corwin Ashgrove and Mabyn Trescothick", "Corwin Ashgrove x Mabyn
Trescothick", "Corwin Ashgrove with Mabyn Trescothick": two artists on one
song, or one act called that ("Tides and I"). Nothing in the words says
which, so a file read alone keeps the name whole, and a library of
singles ends up with an artist of that name beside the two it has.

The library can say. Where it credits one of the two on some other song,
the name joins two artists: the song is the first one's, and the other is
billed beside them. Where it has neither anywhere else, the name stays as
it is written. A band's name behind an "and" stays with its leader's.
Decided over the whole library after every scan, and again each time.

And what the files' own tags settle without the library: the list of a
song's artists, one by one, that some taggers write beside the artist
field; and a disc number an older build read off a file's name.

Nothing here knows any one name. Every artist and album carries a name no
other test uses: the passes that run after a scan look at the whole library.
"""

import json

from scanner_corpus import T
from tag_writer import write_id3
from tests.test_scanner_acts import _billing, _by_title, _listed
from tests.test_scanner_whole_library import _edit, _old_row, _put, _rows, _scan

from app.services.metadata import extract_track_metadata
from app.utils.artist_parsing import PROTECTED_ARTIST_NAMES, begins_a_band, word_joined


def _seen(row: dict) -> dict:
    return (row["record"] or {}).get("_seen") or {}


# --- What a name may be joining --------------------------------------------------


def test_a_name_lists_the_names_a_word_joins():
    def names(text):
        return [(piece, banded) for piece, banded, _ in word_joined(text)]

    assert names("Hale and Wren") == [("Hale", False), ("Wren", False)]
    assert names("Marlow Finch x Ada Vale X Ori Penn") == [("Marlow Finch", False), ("Ada Vale", False), ("Ori Penn", False)]
    assert names("Marlow Finch vs. Ada Vale") == [("Marlow Finch", False), ("Ada Vale", False)]
    assert names("Marlow Finch con Ada Vale") == [("Marlow Finch", False), ("Ada Vale", False)]
    assert names("Marlow Finch Duet with Ada Vale") == [("Marlow Finch", False), ("Ada Vale", False)]
    # A band's name behind an "and" says so; behind a "with" it is a name
    # like any other.
    assert names("Ada Vale and The Low Tide") == [("Ada Vale", False), ("The Low Tide", True)]
    assert names("Ada Vale y Los Mareas") == [("Ada Vale", False), ("Los Mareas", True)]
    assert names("Ada Vale with The Low Tide") == [("Ada Vale", False), ("The Low Tide", False)]
    # Where each stands, for cutting the name as it is written.
    assert [place for _, _, place in word_joined("Ada Vale   and The Low Tide")] == [(0, 8), (13, 25)]
    # Nothing to ask of a name with no word joining anything, of one the
    # reader already keeps whole, or of one that is only half a name.
    for whole in ["Ada Vale", "Andy Vale", "Hollis Vane and His Herons", "Hale and", "and Wren", "Hale and Hale", "Hale & Wren"]:
        assert word_joined(whole) == [], whole
    # An act the reader keeps whole as written with an "&" is the same act
    # with another language's "and"; with an "x" it is two names again.
    known = next(name for name in sorted(PROTECTED_ARTIST_NAMES) if name.count(" & ") == 1 and "," not in name)
    assert word_joined(known.replace(" & ", " y ")) == [] and word_joined(known.replace(" & ", " und ")) == []
    assert len(word_joined(known.replace(" & ", " x "))) == 2
    assert begins_a_band("The Low Tide") and begins_a_band("los Mareas")
    assert not begins_a_band("The") and not begins_a_band("Theo Vale")


# --- A library of files ----------------------------------------------------------


def test_a_name_joined_by_a_word_is_two_artists_where_the_library_has_one_apart(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    _put(library / "Corwin Ashgrove" / "Eelgrass (2016)" / "01 - Mudflat.flac", T(title="Mudflat", artist="Corwin Ashgrove", albumartist="Corwin Ashgrove", album="Eelgrass", track=1))
    single = library / "Corwin Ashgrove and Mabyn Trescothick" / "Glasswort (2019)"
    _put(single / "01 - Glasswort.flac", T(title="Glasswort", artist="Corwin Ashgrove and Mabyn Trescothick", albumartist="Corwin Ashgrove and Mabyn Trescothick", album="Glasswort", track=1))
    # Every word that joins, and three names.
    for number, (title, artist) in enumerate(
        [
            ("Cordgrass", "Corwin Ashgrove x Elowen Baragwanath"),
            ("Sea Blite", "Corwin Ashgrove vs. Elowen Baragwanath"),
            ("Sea Aster", "Corwin Ashgrove with Elowen Baragwanath"),
            ("Thrift", "Elowen Baragwanath X Corwin Ashgrove X Jowan Curnow"),
            ("Samphire", "Jowan Curnow + Corwin Ashgrove"),
        ],
        start=1,
    ):
        _put(library / "Loose Ends" / f"{number:02d} - {title}.flac", T(title=title, artist=artist))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)

    joint = rows["Glasswort"]
    assert (joint["artist"], joint["credits"], joint["album_artist"]) == ("Corwin Ashgrove", ["Corwin Ashgrove", "Mabyn Trescothick"], "Corwin Ashgrove")
    assert joint["record"]["artist"][:2] == ["tag", "Corwin Ashgrove"]
    assert _seen(joint)["parted"] == {"Corwin Ashgrove and Mabyn Trescothick": ["Corwin Ashgrove", "Mabyn Trescothick"]}
    assert rows["Cordgrass"]["credits"] == ["Corwin Ashgrove", "Elowen Baragwanath"]
    assert rows["Sea Blite"]["credits"] == ["Corwin Ashgrove", "Elowen Baragwanath"]
    assert rows["Sea Aster"]["credits"] == ["Corwin Ashgrove", "Elowen Baragwanath"]
    assert (rows["Thrift"]["artist"], rows["Thrift"]["credits"]) == ("Elowen Baragwanath", ["Elowen Baragwanath", "Corwin Ashgrove", "Jowan Curnow"])
    assert rows["Samphire"]["credits"] == ["Jowan Curnow", "Corwin Ashgrove"]

    # Nobody is an artist called by the whole line, and everyone billed on
    # a song that is theirs is listed.
    listed = _listed(db_session_factory)
    assert not {name for name in listed if "Corwin Ashgrove" in name and name != "Corwin Ashgrove"}
    assert {"Corwin Ashgrove", "Mabyn Trescothick", "Elowen Baragwanath", "Jowan Curnow"} <= listed

    # Settled: nothing to do at the next scan, or at the next reading.
    again = _rows(db_session_factory, library)
    _scan(library, monkeypatch)
    assert _rows(db_session_factory, library) == again
    _scan(library, monkeypatch, reread=True)
    assert _rows(db_session_factory, library) == again


def test_a_name_joined_by_a_word_stays_whole_where_the_library_has_neither_apart(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    for number, title in enumerate(["Strandflat", "Skerry"], start=1):
        _put(
            library / "Tamsin Vear and Jory Polglaze" / "Tidal Rapids (2013)" / f"{number:02d} - {title}.flac",
            T(title=title, artist="Tamsin Vear and Jory Polglaze", albumartist="Tamsin Vear and Jory Polglaze", album="Tidal Rapids", track=number),
        )
    _put(library / "Loose Ends" / "Meriasek Hendra x Wella Kitto - Holm.flac", T(title="Holm", artist="Meriasek Hendra x Wella Kitto"))
    # A guest of that name is credited as it is written, too.
    _put(library / "Loose Ends" / "Ysella Laity - Ait.flac", T(title="Ait (feat. Nessa Mundy and I)", artist="Ysella Laity"))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    for title in ["Strandflat", "Skerry"]:
        assert (rows[title]["artist"], rows[title]["credits"], rows[title]["album_artist"]) == (
            "Tamsin Vear and Jory Polglaze", ["Tamsin Vear and Jory Polglaze"], "Tamsin Vear and Jory Polglaze",
        ), title
        assert "parted" not in _seen(rows[title])
    assert rows["Holm"]["credits"] == ["Meriasek Hendra x Wella Kitto"]
    assert rows["Ait"]["credits"] == ["Ysella Laity", "Nessa Mundy and I"]


def test_a_band_behind_an_and_stays_with_its_leader(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # The leader has records alone, and the band none.
    _put(library / "Keverne Olver" / "Ebb Delta (2009)" / "01 - Shoal.flac", T(title="Shoal", artist="Keverne Olver", album="Ebb Delta", track=1))
    for number, title in enumerate(["Flood Ramp", "Spillover"], start=1):
        _put(
            library / "Keverne Olver and The Saltings" / "Washover (2012)" / f"{number:02d} - {title}.flac",
            T(title=title, artist="Keverne Olver and The Saltings", albumartist="Keverne Olver and The Saltings", album="Washover", track=number),
        )
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    for title in ["Flood Ramp", "Spillover"]:
        assert rows[title]["credits"] == ["Keverne Olver and The Saltings"], title
        assert rows[title]["album_artist"] == "Keverne Olver and The Saltings", title

    # The day the band has a song of its own, they are two.
    _put(library / "The Saltings" / "Breach (2015)" / "01 - Inlet.flac", T(title="Inlet", artist="The Saltings", album="Breach", track=1))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    for title in ["Flood Ramp", "Spillover"]:
        assert (rows[title]["artist"], rows[title]["credits"]) == ("Keverne Olver", ["Keverne Olver", "The Saltings"]), title
        assert rows[title]["album_artist"] == "Keverne Olver", title


def test_the_order_files_arrive_in_and_leave_in_does_not_matter(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    joint = library / "Loose Ends" / "Pasco Nancarrow and Rosenwyn Oates - Swale.flac"
    _put(joint, T(title="Swale", artist="Pasco Nancarrow and Rosenwyn Oates"))
    _scan(library, monkeypatch)
    assert _by_title(db_session_factory, library)["Swale"]["credits"] == ["Pasco Nancarrow and Rosenwyn Oates"]

    # Her own song arrives: the two are parted.
    solo = _put(library / "Rosenwyn Oates" / "Saltern (2020)" / "01 - Brine Pan.flac", T(title="Brine Pan", artist="Rosenwyn Oates", album="Saltern", track=1))
    _scan(library, monkeypatch)
    row = _by_title(db_session_factory, library)["Swale"]
    assert (row["artist"], row["credits"]) == ("Pasco Nancarrow", ["Pasco Nancarrow", "Rosenwyn Oates"])

    # It leaves the library again, and nothing shows them apart: at the
    # next scan that reads anything the name is put back as the file
    # writes it, and nothing is left of the parting.
    from app.models.track import Track
    from app.models.track_artist import TrackArtist

    db = db_session_factory()
    try:
        gone = db.query(Track).filter(Track.file_path == str(solo)).one()
        db.query(TrackArtist).filter(TrackArtist.track_id == gone.id).delete()
        db.delete(gone)
        db.commit()
    finally:
        db.close()
    solo.unlink()
    _put(library / "Teudar Rodda" / "Carr (2022)" / "01 - Fen.flac", T(title="Fen", artist="Teudar Rodda", album="Carr", track=1))
    _scan(library, monkeypatch)
    row = _by_title(db_session_factory, library)["Swale"]
    assert (row["artist"], row["credits"]) == ("Pasco Nancarrow and Rosenwyn Oates", ["Pasco Nancarrow and Rosenwyn Oates"])
    assert not {"parted", "parted_artist"} & set(_seen(row))


def test_an_artist_somebody_typed_is_not_parted(tmp_path, monkeypatch, db_session_factory):
    from app.models.track import Track

    library = tmp_path / "library"
    _put(library / "Loose Ends" / "Sowena Pellow and Talek Quick - Rhyne.flac", T(title="Rhyne", artist="Sowena Pellow and Talek Quick"))
    _put(library / "Loose Ends" / "Sowena Pellow and Talek Quick - Reen.flac", T(title="Reen", artist="Sowena Pellow and Talek Quick"))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)

    # Somebody says the first song's artist is what the file writes.
    db = db_session_factory()
    try:
        track = db.get(Track, rows["Rhyne"]["id"])
        record = json.loads(track.scan_record)
        record["artist"] = ["edit", "Sowena Pellow and Talek Quick"]
        track.scan_record = json.dumps(record)
        db.commit()
    finally:
        db.close()
    _put(library / "Talek Quick" / "Leat (2018)" / "01 - Sluice.flac", T(title="Sluice", artist="Talek Quick", album="Leat", track=1))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert rows["Rhyne"]["credits"] == ["Sowena Pellow and Talek Quick"]
    assert rows["Reen"]["credits"] == ["Sowena Pellow", "Talek Quick"]


def test_a_parting_is_heard_by_the_names_an_ampersand_joins(tmp_path, monkeypatch, db_session_factory):
    # "Ursula Rowse & Vyvyan Sandercock" twice over and nowhere apart is
    # one act, until "Ursula Rowse and Wenna Tippett" is shown to be two
    # artists: that is Ursula named without Vyvyan. One scan says all of it.
    library = tmp_path / "library"
    for number, title in enumerate(["Fleet", "Gutway"], start=1):
        _put(library / "Loose Ends" / f"Ursula Rowse & Vyvyan Sandercock - {title}.flac", T(title=title, artist="Ursula Rowse & Vyvyan Sandercock"))
    _put(library / "Loose Ends" / "Ursula Rowse and Wenna Tippett - Pill.flac", T(title="Pill", artist="Ursula Rowse and Wenna Tippett"))
    _put(library / "Wenna Tippett" / "Creek Head (2021)" / "01 - Ooze.flac", T(title="Ooze", artist="Wenna Tippett", album="Creek Head", track=1))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert rows["Pill"]["credits"] == ["Ursula Rowse", "Wenna Tippett"]
    for title in ["Fleet", "Gutway"]:
        assert rows[title]["credits"] == ["Ursula Rowse", "Vyvyan Sandercock"], title
    again = _rows(db_session_factory, library)
    _scan(library, monkeypatch)
    assert _rows(db_session_factory, library) == again


def test_a_record_filed_under_a_duet_is_its_first_artists(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    _put(
        library / "Zelah Uren" / "Duets from the Slipway (2007)" / "01 - Hard.flac",
        T(title="Hard Standing", artist="Zelah Uren Duet with Austol Varcoe", albumartist="Zelah Uren Duet with Austol Varcoe", album="Duets from the Slipway", track=1),
    )
    _scan(library, monkeypatch)
    row = _by_title(db_session_factory, library)["Hard Standing"]
    assert (row["artist"], row["credits"], row["album_artist"]) == ("Zelah Uren", ["Zelah Uren", "Austol Varcoe"], "Zelah Uren")


def test_songs_already_in_the_library_are_parted_once_without_a_file_being_read(tmp_path, monkeypatch, db_session_factory):
    from app.db_migrations import settle_credits_once
    from app.models.app_setting import AppSetting

    library = tmp_path / "library"
    joint = _put(library / "Loose Ends" / "Bryok Wearne and Cheten Yeo - Saltmarsh.flac")
    solo = _put(library / "Cheten Yeo" / "Pan (2017)" / "01 - Creeklet.flac")
    _old_row(db_session_factory, joint, "Saltmarsh", "Bryok Wearne and Cheten Yeo", raw=("Saltmarsh", "Bryok Wearne and Cheten Yeo", None))
    _old_row(db_session_factory, solo, "Creeklet", "Cheten Yeo", album="Pan", track_number=1, raw=("Creeklet", "Cheten Yeo", "Pan"))
    joint.unlink()
    solo.unlink()

    db = db_session_factory()
    try:
        settings = db.query(AppSetting).order_by(AppSetting.id.asc()).first()
        if settings is not None:
            settings.credits_settled = None
            db.commit()
    finally:
        db.close()
    settle_credits_once()
    row = _by_title(db_session_factory, library)["Saltmarsh"]
    assert (row["artist"], row["credits"]) == ("Bryok Wearne", ["Bryok Wearne", "Cheten Yeo"])


# --- The artists a file lists one by one -----------------------------------------


def test_a_file_gives_its_list_of_artists_and_what_it_says_of_its_release(tmp_path):
    path = _put(
        tmp_path / "one.flac",
        T(title="Ebb", artist="Hale & Wren feat. Ada Vale", album="Tide", raw={
            "ARTISTS": ["Hale & Wren", "Ada Vale"], "RELEASETYPE": "single", "MEDIA": "Digital Media",
            "BARCODE": "0 12345-67890 5", "DISCTOTAL": "1", "MUSICBRAINZ_ALBUMID": "3f0e6c1a-0000-4000-8000-000000000001",
        }),
    )
    read = extract_track_metadata(str(path))
    assert read["artist_list"] == ["Hale & Wren", "Ada Vale"]
    assert read["release"] == {
        "id": "3f0e6c1a-0000-4000-8000-000000000001", "code": "012345678905", "media": "digitalmedia", "discs": 1, "kind": "single",
    }
    # One name is no list (some taggers write the whole artist line there),
    # and a file that says nothing of its release says nothing.
    lone = _put(tmp_path / "two.flac", T(title="Ebb", artist="Hale & Wren", album="Tide", raw={"ARTISTS": "Hale & Wren"}))
    read = extract_track_metadata(str(lone))
    assert read["artist_list"] is None and read["release"] == {}
    # The same from an MP3's own frames, whatever the tagger's words for it.
    mp3 = _put(tmp_path / "three.mp3", T(title="Ebb", artist="Hale & Wren", album="Tide"))
    write_id3(mp3, [("TXXX", b"\x03ARTISTS\x00Hale\x00Wren"), ("TXXX", b"\x03Release Type\x00Maxi-Single"), ("TMED", b"\x03Vinyl")], keep=True)
    read = extract_track_metadata(str(mp3))
    assert read["artist_list"] == ["Hale", "Wren"]
    assert read["release"] == {"media": "vinyl", "kind": "single"}


def test_what_a_release_type_says():
    from app.services.metadata import release_kind

    for values, kind in [
        (["Single"], "single"), (["Maxi-Single"], "single"), (["CDM"], "single"),
        (["EP"], "ep"), (["E", "P"], "ep"), (["Mini-Album"], "ep"),
        (["album"], "album"), (["album", "compilation"], "album"), (["CD (LP)"], "album"),
        # What a download's notes call it says nothing of its kind.
        (["Normal release"], None), (["Retail"], None), (["Deluxe Edition"], None), ([], None),
    ]:
        assert release_kind(values) == kind, values


def test_a_files_own_list_says_how_its_artist_field_is_cut(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # The list names guests the field and the title leave out.
    _put(library / "Loose Ends" / "one.flac", T(title="Warp", artist="Demelza Angove", raw={"ARTISTS": ["Demelza Angove", "Enyon Bosanko"]}))
    # It says a name with an "&" in it is one act's, whoever the library has.
    _put(library / "Loose Ends" / "two.flac", T(title="Silt", artist="Fenella Chenoweth & Gawen Dunstan feat. Hedra Ede", raw={"ARTISTS": ["Fenella Chenoweth & Gawen Dunstan", "Hedra Ede"]}))
    _put(library / "Loose Ends" / "three.flac", T(title="Tidal Flat", artist="Fenella Chenoweth & Gawen Dunstan"))
    _put(library / "Loose Ends" / "four.flac", T(title="Levee", artist="Gawen Dunstan"))
    # A field run together is read with it.
    _put(library / "Loose Ends" / "five.flac", T(title="Crevasse", artist="Ia Freethyfeat.Jago Goldsworthy", raw={"ARTISTS": ["Ia Freethy", "Jago Goldsworthy"]}))
    # A list that names other people than the field does says nothing.
    _put(library / "Loose Ends" / "six.flac", T(title="Splay", artist="Kerra Hocking", raw={"ARTISTS": ["Lowenna Ivey", "Madern Jose"]}))
    _scan(library, monkeypatch)
    rows = _by_title(db_session_factory, library)
    assert rows["Warp"]["credits"] == ["Demelza Angove", "Enyon Bosanko"]
    assert rows["Silt"]["credits"] == ["Fenella Chenoweth & Gawen Dunstan", "Hedra Ede"]
    assert rows["Tidal Flat"]["credits"] == ["Fenella Chenoweth & Gawen Dunstan"]
    assert rows["Levee"]["credits"] == ["Gawen Dunstan"]
    assert (rows["Crevasse"]["artist"], rows["Crevasse"]["credits"]) == ("Ia Freethy", ["Ia Freethy", "Jago Goldsworthy"])
    assert rows["Splay"]["credits"] == ["Kerra Hocking"]
    # Who the list adds is a guest: named on the song, not in the Artists list.
    assert _billing(db_session_factory, library)["Warp"]["Enyon Bosanko"] == 0
    assert "Enyon Bosanko" not in _listed(db_session_factory)

    again = _rows(db_session_factory, library)
    _scan(library, monkeypatch, reread=True)
    assert _rows(db_session_factory, library) == again


# --- Who a single is by ----------------------------------------------------------


def test_a_single_is_theirs_whom_its_artist_field_bills(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    _put(library / "Nolwenn Kessell" / "Foreset (2010)" / "01 - Topset.flac", T(title="Topset", artist="Nolwenn Kessell", albumartist="Nolwenn Kessell", album="Foreset", track=1))
    # The single's own album artist names both.
    _put(library / "Nolwenn Kessell" / "Bottomset (2014)" / "01 - Bottomset.flac", T(title="Bottomset", artist="Nolwenn Kessell & Ondine Lobb", albumartist="Nolwenn Kessell & Ondine Lobb", album="Bottomset", track=1))
    # It names her alone, which says where the single is shelved and not
    # who made it: the artist field does.
    _put(library / "Nolwenn Kessell" / "Prodelta (2016)" / "01 - Prodelta.flac", T(title="Prodelta", artist="Nolwenn Kessell & Petroc Magor", albumartist="Nolwenn Kessell", album="Prodelta", raw={"TRACKNUMBER": "1/1"}))
    # No album artist, or no record at all: the artist field is all there is.
    _put(library / "Nolwenn Kessell" / "Distributary (2018)" / "01 - Distributary.flac", T(title="Distributary", artist="Nolwenn Kessell & Queenie Nankervis", album="Distributary", track=1))
    _put(library / "Loose Ends" / "Avulsion.flac", T(title="Avulsion", artist="Nolwenn Kessell, Ruan Opie"))
    _scan(library, monkeypatch)

    billing = _billing(db_session_factory, library)
    assert billing["Bottomset"] == {"Nolwenn Kessell": 2, "Ondine Lobb": 2}
    assert billing["Prodelta"] == {"Nolwenn Kessell": 2, "Petroc Magor": 2}
    assert billing["Distributary"] == {"Nolwenn Kessell": 2, "Queenie Nankervis": 2}
    assert billing["Avulsion"] == {"Nolwenn Kessell": 2, "Ruan Opie": 2}
    listed = _listed(db_session_factory)
    assert {"Nolwenn Kessell", "Ondine Lobb", "Petroc Magor", "Queenie Nankervis", "Ruan Opie"} <= listed

    again = _billing(db_session_factory, library)
    _scan(library, monkeypatch, reread=True)
    assert _billing(db_session_factory, library) == again


def test_a_title_has_the_last_word_on_a_guest(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    own = library / "Senara Tregear" / "Levee (2012)"
    _put(own / "01 - Crevasse.flac", T(title="Crevasse", artist="Senara Tregear", albumartist="Senara Tregear", album="Levee", track=1))
    # As the files of some shops come: every name in the artist field, a
    # comma between them, and the guest named as one in the title.
    single = library / "Senara Tregear" / "Backwater (2019)"
    _put(single / "01 - Backwater.flac", T(title="Backwater (feat. Tamsyn Uglow)", artist="Senara Tregear, Tamsyn Uglow", albumartist="Senara Tregear", album="Backwater", track=1))
    # The same on most of a record: still a guest on each song of it.
    record = library / "Senara Tregear" / "Meander (2021)"
    for number in (1, 2, 3):
        title = f"Bend {number} (feat. Wenna Vosper)" if number < 3 else "Bend 3"
        artist = "Senara Tregear; Wenna Vosper" if number < 3 else "Senara Tregear"
        _put(record / f"{number:02d} - Bend {number}.flac", T(title=title, artist=artist, albumartist="Senara Tregear", album="Meander", track=number))
    # And someone the title does not name is billed as the field bills them.
    _put(library / "Senara Tregear" / "Thalweg (2022)" / "01 - Thalweg.flac", T(title="Thalweg (feat. Tamsyn Uglow)", artist="Senara Tregear, Ysella Hocking, Tamsyn Uglow", album="Thalweg", track=1))
    _scan(library, monkeypatch)

    billing = _billing(db_session_factory, library)
    assert billing["Backwater"] == {"Senara Tregear": 2, "Tamsyn Uglow": 0}
    assert billing["Bend 1"] == {"Senara Tregear": 2, "Wenna Vosper": 0}
    assert billing["Thalweg"] == {"Senara Tregear": 2, "Ysella Hocking": 2, "Tamsyn Uglow": 0}
    listed = _listed(db_session_factory)
    assert {"Senara Tregear", "Ysella Hocking"} <= listed
    assert not {"Tamsyn Uglow", "Wenna Vosper"} & listed


def test_one_song_of_a_longer_record_is_no_single(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    kept = library / "Kept Songs"
    # One song kept from a record, by what its own tags count: song
    # nine, or one of twelve. Nobody says whose record it was.
    _put(kept / "Jago Pascoe & Kerensa Rowe - Saltings.flac", T(title="Saltings", artist="Jago Pascoe & Kerensa Rowe", album="Marsh Hours", raw={"TRACKNUMBER": "9"}))
    _put(kept / "Jago Pascoe & Lowenna Teague - Fleet.flac", T(title="Fleet", artist="Jago Pascoe & Lowenna Teague", album="Low Water", raw={"TRACKNUMBER": "1/12"}))
    # Unless they call the release a single: a song and the versions of it.
    _put(
        kept / "Jago Pascoe & Morwenna Uren - Creek.flac",
        T(title="Creek (Radio Edit)", artist="Jago Pascoe & Morwenna Uren", album="Creek", raw={"TRACKNUMBER": "2/3", "RELEASETYPE": "single"}),
    )
    # A song whose tags name no album is on no record that it knows of,
    # whatever number stands in front of it in somebody's folder.
    _put(kept / "07 - Jago Pascoe & Oriel Wearne - Leat.flac", T(title="Leat", artist="Jago Pascoe & Oriel Wearne", raw={"TRACKNUMBER": "7"}))
    # And unless the record's own album artist names them.
    _put(
        kept / "Jago Pascoe & Nessa Varcoe - Pill.flac",
        T(title="Pill", artist="Jago Pascoe & Nessa Varcoe", albumartist="Jago Pascoe & Nessa Varcoe", album="Two on the Pill", raw={"TRACKNUMBER": "5/10"}),
    )
    _scan(library, monkeypatch)

    billing = _billing(db_session_factory, library)
    assert billing["Saltings"] == {"Jago Pascoe": 2, "Kerensa Rowe": 1}
    assert billing["Fleet"] == {"Jago Pascoe": 2, "Lowenna Teague": 1}
    assert billing["Creek (Radio Edit)"] == {"Jago Pascoe": 2, "Morwenna Uren": 2}
    assert billing["Pill"] == {"Jago Pascoe": 2, "Nessa Varcoe": 2}
    assert billing["Leat"] == {"Jago Pascoe": 2, "Oriel Wearne": 2}
    listed = _listed(db_session_factory)
    assert {"Jago Pascoe", "Morwenna Uren", "Nessa Varcoe", "Oriel Wearne"} <= listed
    assert not {"Kerensa Rowe", "Lowenna Teague"} & listed


def test_the_first_start_bills_the_songs_already_there_as_a_scan_would(tmp_path, monkeypatch, db_session_factory):
    from app.db_migrations import settle_credits_once
    from app.models.app_setting import AppSetting
    from app.models.track_artist import TrackArtist

    library = tmp_path / "library"
    path = _put(library / "Derwa Trewhella" / "Shoal (2019)" / "01 - Shoal.flac")
    # As the build before left it: the second name billed beside the first,
    # as the artist field writes them, though the title calls them a guest.
    track_id = _old_row(
        db_session_factory, path, "Shoal Water", "Derwa Trewhella", album="Shoal", track_number=1,
        raw=("Shoal Water (feat. Elestren Fry)", "Derwa Trewhella, Elestren Fry", "Shoal"), album_artist="Derwa Trewhella",
    )
    db = db_session_factory()
    try:
        db.query(TrackArtist).filter(TrackArtist.track_id == track_id).update({TrackArtist.billing: 2})
        db.add(TrackArtist(track_id=track_id, artist_name="Elestren Fry", position=1, billing=1))
        settings = db.query(AppSetting).order_by(AppSetting.id.asc()).first()
        if settings is not None:
            settings.credits_settled = None
        db.commit()
    finally:
        db.close()
    path.unlink()

    settle_credits_once()
    assert _billing(db_session_factory, library)["Shoal Water"] == {"Derwa Trewhella": 2, "Elestren Fry": 0}


# --- A disc number an older build read off a file's name -------------------------


def test_what_an_older_build_read_as_a_disc():
    from app.services.older_readers import older_name_disc

    assert older_name_disc("Marlow Finch - 12-12 - 01 - Salt") == 12
    assert older_name_disc("Marlow Finch - 2-07 - Salt") == 2
    assert older_name_disc("2-07 Salt") == 2
    for name in ["Marlow Finch - Low Tide - 07 - Salt", "07 Salt", "112 - Salt", "1999 - Salt", "Salt", "Marlow Finch - Salt - 07", ""]:
        assert older_name_disc(name) is None, name


def test_a_disc_number_an_older_build_read_off_the_name_goes_on_a_reread(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # A record called "12:12": "12-12" in its files' names, and no disc tag.
    folder = library / "Sidwell Prisk" / "12-12 (2019)"
    ids = []
    for number, title in enumerate(["Noon", "Midnight"], start=1):
        path = _put(folder / f"Sidwell Prisk - 12-12 - {number:02d} - {title}.flac", T(title=title, artist="Sidwell Prisk", albumartist="Sidwell Prisk", album="12:12", track=number))
        track_id = _old_row(
            db_session_factory, path, title, "Sidwell Prisk", album="12:12", track_number=number,
            raw=(title, "Sidwell Prisk", "12:12"), album_artist="Sidwell Prisk",
        )
        _edit(db_session_factory, track_id, disc_number=12)
        ids.append(track_id)
    # A disc number no file name explains is somebody's, and is kept.
    other = _put(library / "Sidwell Prisk" / "Vespers (2021)" / "01 - Compline.flac", T(title="Compline", artist="Sidwell Prisk", albumartist="Sidwell Prisk", album="Vespers", track=1))
    kept = _old_row(db_session_factory, other, "Compline", "Sidwell Prisk", album="Vespers", track_number=1, raw=("Compline", "Sidwell Prisk", "Vespers"), album_artist="Sidwell Prisk")
    _edit(db_session_factory, kept, disc_number=3)

    _scan(library, monkeypatch, reread=True)
    rows = _by_title(db_session_factory, library)
    assert [rows[title]["disc_number"] for title in ["Noon", "Midnight"]] == [None, None]
    assert [rows[title]["track_number"] for title in ["Noon", "Midnight"]] == [1, 2]
    assert rows["Compline"]["disc_number"] == 3
