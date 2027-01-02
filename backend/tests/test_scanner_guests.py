"""A guest a title names is a credit of the song (31 Dec 2026).

A title often carries who else plays on the song: "Salt (feat. Ada Vale)".
The words were always taken off the title, and the name was then shown
nowhere unless the artist tag happened to repeat it. On a library of 50,000
songs that was 3,450 songs whose guest had vanished.

Now the name moves: off the title, onto the song's credits, in the order
the title gives. Nothing here knows any one name. A list of guests is cut
where its names end, by the shape of the text and by what the library
itself holds; and the songs already in a library get their guests from the
title tag each row keeps, without a file being opened.

Every artist and album here carries a name no other test uses: the passes
that run after a scan look at the whole library.
"""

import json
import os

import pytest

from folder_order import list_folders_by_name
from scanner_corpus import T
from tests.test_scanner_whole_library import _old_row, _put, _rows, _scan

from app.services.filename_metadata import KnownNames
from app.services.metadata_normalizer import normalize_artist_list, normalize_primary_artist, normalize_title, title_guests
from app.utils.artist_parsing import extract_featured_artists, split_guest_names


# --- What a title gives up -------------------------------------------------------


def test_a_title_gives_up_its_guests_as_names():
    for title, shown, guests in [
        ("Salt (feat. Ada Vale)", "Salt", ["Ada Vale"]),
        ("Salt [ft. Ada Vale]", "Salt", ["Ada Vale"]),
        ("Salt (Featuring Ada Vale & Ben Roan)", "Salt", ["Ada Vale", "Ben Roan"]),
        ("Salt feat. Ada Vale", "Salt", ["Ada Vale"]),
        ("Salt ft. Ada Vale (Remix)", "Salt (Remix)", ["Ada Vale"]),
        # Two credits on one title are one list.
        ("Salt (feat. Ada Vale) [feat. Ben Roan]", "Salt", ["Ada Vale", "Ben Roan"]),
        # A credit inside another bracket leaves the bracket.
        ("Salt (With Cy Dunmore Feat. Ada Vale)", "Salt (With Cy Dunmore)", ["Ada Vale"]),
        # What else stands in brackets is not a guest.
        ("Salt (feat. Ada Vale) (Produced By Cy Dunmore)", "Salt (Produced By Cy Dunmore)", ["Ada Vale"]),
        # A name all in small letters is a name typed in a hurry.
        ("salt (feat. ada vale)", "salt", ["Ada Vale"]),
        ("Salt (feat. )", "Salt", []),
        # A note in brackets on a guest is not part of their name; a name
        # written with a bracket is.
        ("Salt (feat. Ada Vale [of Low Tide] & Ben Roan)", "Salt", ["Ada Vale", "Ben Roan"]),
        ("Salt (feat. Ada Vale (of Low Tide))", "Salt", ["Ada Vale"]),
        ("Salt (feat. (Q)uill Vale)", "Salt", ["(Q)uill Vale"]),
        ("Salt [feat. [Q]uill Vale] (Live)", "Salt (Live)", ["[Q]uill Vale"]),
    ]:
        assert normalize_title(title) == shown, title
        assert title_guests(title) == guests, title


def test_a_credit_without_its_dot_is_still_a_credit():
    # Whole records are tagged "Title Feat Guest".
    assert (normalize_title("Salt Feat Ada Vale"), title_guests("Salt Feat Ada Vale")) == ("Salt", ["Ada Vale"])
    assert title_guests("Salt feat Ada Vale, Ben Roan") == ["Ada Vale", "Ben Roan"]
    assert title_guests("Salt - Remix. feat Ada Vale & Ben Roan") == ["Ada Vale", "Ben Roan"]
    assert normalize_title("Salt - Remix. feat Ada Vale & Ben Roan") == "Salt - Remix."
    # The word written twice is written once.
    assert title_guests("Salt feat feat. Ada Vale") == ["Ada Vale"]


def test_what_is_not_a_credit_stays_in_the_title():
    for title in [
        "A Feat Of Daring",  # the English word
        "No Mean Feat",
        "The Feat",
        "Defeat",
        "Left Hand Free",
        "Soft ft",
        "6 Ft Under",  # a length
        "6 ft. Under",
        "10 Ft. Tall",
    ]:
        assert normalize_title(title) == title, title
        assert title_guests(title) == [], title
    # After words, "ft." is a credit again.
    assert (normalize_title("Room 69 ft. Ada Vale"), title_guests("Room 69 ft. Ada Vale")) == ("Room 69", ["Ada Vale"])
    assert title_guests("Salt 2 feat. Ada Vale") == ["Ada Vale"]


def test_a_title_that_is_only_a_credit_keeps_its_name_and_credits_nobody():
    for title in ["feat. Ada Vale", "Featuring Ada Vale", "(ft. Ada Vale)"]:
        assert normalize_title(title) == title
        assert title_guests(title) == []


def test_a_dash_ends_a_list_of_guests():
    # "- Live" is the song's, not the end of somebody's name.
    assert normalize_title("Salt feat. Ada Vale - Live") == "Salt - Live"
    assert title_guests("Salt feat. Ada Vale - Live") == ["Ada Vale"]
    # A hyphen inside a name is the name.
    assert title_guests("Salt feat. Jim-E Vale") == ["Jim-E Vale"]


# --- Where a list of guests is cut -----------------------------------------------


def test_a_guest_list_is_cut_where_its_names_end():
    for listed, names in [
        ("Ada Vale", ["Ada Vale"]),
        ("Ada Vale & Ben Roan", ["Ada Vale", "Ben Roan"]),
        ("Ada Vale, Ben Roan and Cy Dunmore", ["Ada Vale", "Ben Roan", "Cy Dunmore"]),
        ("Ada Vale, Ben Roan, and Cy Dunmore", ["Ada Vale", "Ben Roan", "Cy Dunmore"]),
        ("Ada Vale And Ben Roan And Cy Dunmore", ["Ada Vale", "Ben Roan", "Cy Dunmore"]),
        ("Ada Vale/Ben Roan / Cy Dunmore", ["Ada Vale", "Ben Roan", "Cy Dunmore"]),
        ("Ada Vale; Ben Roan", ["Ada Vale", "Ben Roan"]),
        ("Ada Vale W/ Ben Roan", ["Ada Vale", "Ben Roan"]),
        # A name twice is one guest; stray separators name nobody.
        ("Ada Vale & ada vale", ["Ada Vale"]),
        (" , Ada Vale & ", ["Ada Vale"]),
        ("", []),
    ]:
        assert split_guest_names(listed) == names, listed


def test_a_name_with_a_separator_in_it_is_one_guest():
    # By its shape: a man's suffix, a leader and the band that is theirs.
    assert split_guest_names("Hollis Vane, Jr. & Ada Vale") == ["Hollis Vane, Jr.", "Ada Vale"]
    assert split_guest_names("Ada Vale and the Low Tide") == ["Ada Vale and the Low Tide"]
    assert split_guest_names("Ben Roan, Ada Vale & Her Low Tide") == ["Ben Roan", "Ada Vale & Her Low Tide"]
    assert split_guest_names("Low Tide, The") == ["The Low Tide"]
    # By the library: an act it has under that name, whole or inside a list.
    library = {"vale & roan", "cy, the dunmore"}

    def known(name: str) -> bool:
        return name.casefold() in library

    assert split_guest_names("Vale & Roan", known) == ["Vale & Roan"]
    assert split_guest_names("Vale & Roan & Mara Quillon", known) == ["Vale & Roan", "Mara Quillon"]
    assert split_guest_names("Mara Quillon, Cy, The Dunmore & Ada Vale", known) == ["Mara Quillon", "Cy, The Dunmore", "Ada Vale"]
    # Without a library that has them, they are two people.
    assert split_guest_names("Vale & Roan") == ["Vale", "Roan"]


def test_and_and_its_sign_are_one_word_to_the_library():
    # However a credit writes the "and" in an act's name, it is the act
    # the library has.
    library = KnownNames(["Vale and Roan", "Mara & The Quillons"])
    assert split_guest_names("Vale & Roan", library.has_act) == ["Vale & Roan"]
    assert split_guest_names("Vale And Roan, Cy Dunmore", library.has_act) == ["Vale And Roan", "Cy Dunmore"]
    assert split_guest_names("Mara and the Quillons & Cy Dunmore", library.has_act) == ["Mara and the Quillons", "Cy Dunmore"]
    # Two people the library has under no such name stay two.
    assert split_guest_names("Vale & Dunmore", library.has_act) == ["Vale", "Dunmore"]
    assert not library.has_act("") and not library.has_act(None)


def test_a_lone_letter_stays_with_the_name_before_it_unless_the_library_has_it():
    # "Tides and I" is a name that ends in a word, however the "and" is
    # written; no list in this code says so.
    assert split_guest_names("Tides and I") == ["Tides and I"]
    assert split_guest_names("Tides & I") == ["Tides & I"]
    assert split_guest_names("Ada Vale, Tides and I") == ["Ada Vale", "Tides and I"]
    # A library with an artist called by that letter has two names there.
    library = KnownNames(["Q", "Ada Vale"])
    assert split_guest_names("Ada Vale and Q", library.has_act) == ["Ada Vale", "Q"]
    assert split_guest_names("Ada Vale & Q", library.has_act) == ["Ada Vale", "Q"]
    assert split_guest_names("Tides and I", library.has_act) == ["Tides and I"]
    # A letter after a comma was always a name of its own.
    assert split_guest_names("Ada Vale, Q") == ["Ada Vale", "Q"]


def test_a_guest_in_the_artist_tag_is_cut_the_same_way():
    assert extract_featured_artists("Mara Quillon feat. Hollis Vane, Jr. & Ada Vale") == ["Hollis Vane, Jr.", "Ada Vale"]
    assert normalize_artist_list("Mara Quillon feat. Ada Vale, Ben Roan and Cy Dunmore") == [
        "Mara Quillon", "Ada Vale", "Ben Roan", "Cy Dunmore",
    ]
    # And with the library's help, where there is a library to ask.
    library = KnownNames(["Vale and Roan"])
    assert normalize_artist_list("Mara Quillon feat. Vale & Roan", library.has_act) == ["Mara Quillon", "Vale & Roan"]
    assert normalize_artist_list("Mara Quillon feat. Vale & Roan") == ["Mara Quillon", "Vale", "Roan"]


def test_a_name_that_is_one_act_is_one_act_inside_a_list_of_artists():
    # An artist tag is a list too. It was cut at every "&" and comma unless
    # the whole of it was one act's name, so an act named beside another
    # came out as its halves, and the song as the first half's.
    assert normalize_artist_list("Simon & Garfunkel, Ada Vale") == ["Simon & Garfunkel", "Ada Vale"]
    assert normalize_primary_artist("Simon & Garfunkel, Ada Vale") == "Simon & Garfunkel"
    assert normalize_artist_list("Ada Vale & Earth, Wind & Fire") == ["Ada Vale", "Earth, Wind & Fire"]
    assert normalize_artist_list("Ada Vale; Earth Wind & Fire, Ben Roan") == ["Ada Vale", "Earth, Wind & Fire", "Ben Roan"]
    assert normalize_artist_list("Ada Vale, Low Tide, The") == ["Ada Vale", "The Low Tide"]
    assert normalize_artist_list("Ada Vale, Hollis Vane, Jr. & Ben Roan") == ["Ada Vale", "Hollis Vane, Jr.", "Ben Roan"]
    # Names that are nobody's one name are cut as they always were.
    assert normalize_artist_list("Ada Vale, Ben Roan & Cy Dunmore") == ["Ada Vale", "Ben Roan", "Cy Dunmore"]
    assert normalize_artist_list("Ada Vale & Ben Roan") == ["Ada Vale", "Ben Roan"]
    # Who a song's own artist is does not depend on what the library holds:
    # the library is asked about guests only.
    library = KnownNames(["Ada Vale & Ben Roan"])
    assert normalize_artist_list("Ada Vale & Ben Roan", library.has_act) == ["Ada Vale", "Ben Roan"]


# --- A scan ----------------------------------------------------------------------


def test_a_guest_in_a_title_is_a_credit_of_the_song(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Orrin Thackeray" / "Tidewrack (2019)"
    _put(album / "01 - Kelp.flac", T(title="Kelp (feat. Sunniva Aldous & Brom Hesketh)", artist="Orrin Thackeray", album="Tidewrack", track=1))
    _put(album / "02 - Shingle.flac", T(title="Shingle", artist="Orrin Thackeray", album="Tidewrack", track=2))
    # A file with no tags at all says it in its name.
    _put(library / "Orrin Thackeray - Groyne (feat. Sunniva Aldous).mp3")

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    kelp = rows[os.path.join("Orrin Thackeray", "Tidewrack (2019)", "01 - Kelp.flac")]
    assert (kelp["title"], kelp["artist"]) == ("Kelp", "Orrin Thackeray")
    assert kelp["credits"] == ["Orrin Thackeray", "Sunniva Aldous", "Brom Hesketh"]
    assert kelp["record"]["_seen"]["title_guests"] == ["Sunniva Aldous", "Brom Hesketh"]
    assert rows[os.path.join("Orrin Thackeray", "Tidewrack (2019)", "02 - Shingle.flac")]["credits"] == ["Orrin Thackeray"]
    groyne = rows["Orrin Thackeray - Groyne (feat. Sunniva Aldous).mp3"]
    assert (groyne["title"], groyne["credits"]) == ("Groyne", ["Orrin Thackeray", "Sunniva Aldous"])

    # A second scan changes nothing, and neither does reading every file again.
    _scan(library, monkeypatch)
    assert _rows(db_session_factory, library) == rows
    _scan(library, monkeypatch, reread=True)
    again = _rows(db_session_factory, library)
    for name, row in rows.items():
        shown = {field: value for field, value in row.items() if field != "record"}
        assert {field: value for field, value in again[name].items() if field != "record"} == shown, name
        assert again[name]["record"].get("_seen") == row["record"].get("_seen"), name


def test_a_songs_own_artist_comes_before_its_guests_wherever_it_is_shown(tmp_path, monkeypatch, db_session_factory):
    from app.models.track import Track
    from app.services.track_responses import build_track_responses

    library = tmp_path / "library"
    album = library / "Zenobia Wray" / "Undertow Road (2020)"
    # Every guest sorts before the artist: the order is the credit's, not the alphabet's.
    _put(album / "01 - Culvert.flac", T(title="Culvert (feat. Mungo Trevelyan & Abel Corcoran)", artist="Zenobia Wray", album="Undertow Road", track=1))
    _scan(library, monkeypatch)

    from app.models.track_artist import TrackArtist

    db = db_session_factory()
    try:
        track = db.query(Track).filter(Track.file_path.like(f"{library}%")).one()
        assert [credit.artist_name for credit in track.track_artists] == ["Zenobia Wray", "Mungo Trevelyan", "Abel Corcoran"]
        assert build_track_responses(db, [track])[0].artists == ["Zenobia Wray", "Mungo Trevelyan", "Abel Corcoran"]

        # Nor is it the order the rows happen to lie in: written again last
        # to first, they still come back as they are credited.
        track_id = track.id
        db.query(TrackArtist).filter(TrackArtist.track_id == track_id).delete()
        for position, name in reversed(list(enumerate(["Zenobia Wray", "Mungo Trevelyan", "Abel Corcoran"]))):
            db.add(TrackArtist(track_id=track_id, artist_name=name, position=position))
            db.flush()
        db.commit()
        db.expire_all()
        track = db.query(Track).filter(Track.id == track_id).one()
        assert build_track_responses(db, [track])[0].artists == ["Zenobia Wray", "Mungo Trevelyan", "Abel Corcoran"]
    finally:
        db.close()


def test_a_guest_is_credited_once(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Perpetua Lindqvist" / "Hawser (2021)"
    # The artist tag says it too, under other capitals.
    _put(album / "01 - Bight.flac", T(title="Bight (feat. Ulric Fenwright)", artist="Perpetua Lindqvist feat. ULRIC FENWRIGHT", album="Hawser", track=1))
    # The artist tag joins the two.
    _put(album / "02 - Splice.flac", T(title="Splice (feat. Ulric Fenwright)", artist="Perpetua Lindqvist & Ulric Fenwright", album="Hawser", track=2))
    # The guest is the song's own artist.
    _put(album / "03 - Whipping.flac", T(title="Whipping (feat. Perpetua Lindqvist)", artist="Perpetua Lindqvist", album="Hawser", track=3))

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    for name in ("01 - Bight.flac", "02 - Splice.flac"):
        credits = rows[os.path.join("Perpetua Lindqvist", "Hawser (2021)", name)]["credits"]
        assert [credit.casefold() for credit in credits] == ["perpetua lindqvist", "ulric fenwright"], name
    assert rows[os.path.join("Perpetua Lindqvist", "Hawser (2021)", "03 - Whipping.flac")]["credits"] == ["Perpetua Lindqvist"]


def test_a_guest_never_stands_as_the_songs_artist(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    _put(library / "zzyx 0451.flac", T(title="Fathom (feat. Isolde Marchbank)"))

    _scan(library, monkeypatch)
    row = _rows(db_session_factory, library)["zzyx 0451.flac"]
    assert (row["title"], row["artist"], row["credits"]) == ("Fathom", None, [])


def test_a_guest_takes_the_spelling_the_library_uses(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    own = library / "THADDEUS ØRNFELT" / "Scree (2018)"
    for number in (1, 2, 3):
        _put(own / f"{number:02d} - Talus {number}.flac", T(title=f"Talus {number}", artist="THADDEUS ØRNFELT", album="Scree", track=number))
    _scan(library, monkeypatch)

    other = library / "Wilhelmina Craddock" / "Moraine (2022)"
    _put(other / "01 - Esker.flac", T(title="Esker (feat. Thaddeus Ørnfelt)", artist="Wilhelmina Craddock", album="Moraine", track=1))
    _scan(library, monkeypatch)
    esker = _rows(db_session_factory, library)[os.path.join("Wilhelmina Craddock", "Moraine (2022)", "01 - Esker.flac")]
    assert esker["credits"] == ["Wilhelmina Craddock", "THADDEUS ØRNFELT"]


def test_a_guest_the_library_has_as_one_act_is_one_guest(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # An act whose name reads like two people, with records of its own.
    duo = library / "Quennell and Strake" / "Fetch (2016)"
    _put(duo / "01 - Swell.flac", T(title="Swell", artist="Quennell and Strake", album="Fetch", track=1))
    _scan(library, monkeypatch)

    other = library / "Ottoline Barrowby" / "Lee Shore (2023)"
    _put(other / "01 - Reach.flac", T(title="Reach (feat. Quennell and Strake)", artist="Ottoline Barrowby", album="Lee Shore", track=1))
    _put(other / "02 - Tack.flac", T(title="Tack (feat. Jessamy Rook, Quennell And Strake)", artist="Ottoline Barrowby", album="Lee Shore", track=2))
    # Two people the library has never heard of are two people.
    _put(other / "03 - Gybe.flac", T(title="Gybe (feat. Jessamy Rook and Corin Pask)", artist="Ottoline Barrowby", album="Lee Shore", track=3))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert rows[os.path.join("Ottoline Barrowby", "Lee Shore (2023)", "01 - Reach.flac")]["credits"] == ["Ottoline Barrowby", "Quennell and Strake"]
    assert rows[os.path.join("Ottoline Barrowby", "Lee Shore (2023)", "02 - Tack.flac")]["credits"] == [
        "Ottoline Barrowby", "Jessamy Rook", "Quennell and Strake",
    ]
    assert rows[os.path.join("Ottoline Barrowby", "Lee Shore (2023)", "03 - Gybe.flac")]["credits"] == [
        "Ottoline Barrowby", "Jessamy Rook", "Corin Pask",
    ]


def test_a_guest_is_the_act_the_library_has_however_the_credit_writes_it(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    duo = library / "Corbin and Sedgwick" / "Slipway (2014)"
    _put(duo / "01 - Hawser.flac", T(title="Hawser", artist="Corbin and Sedgwick", album="Slipway", track=1))
    _scan(library, monkeypatch)

    other = library / "Maelys Thornbury" / "Dunlin Water (2022)"
    # In a title, with the sign; in the artist tag; and in capitals.
    _put(other / "01 - Ebb.flac", T(title="Ebb (feat. Corbin & Sedgwick)", artist="Maelys Thornbury", album="Dunlin Water", track=1))
    _put(other / "02 - Flood.flac", T(title="Flood", artist="Maelys Thornbury feat. Corbin & Sedgwick", album="Dunlin Water", track=2))
    _put(other / "03 - Slack.flac", T(title="Slack (feat. CORBIN AND SEDGWICK, Ysolde Marrack)", artist="Maelys Thornbury", album="Dunlin Water", track=3))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    folder = os.path.join("Maelys Thornbury", "Dunlin Water (2022)")
    # One act, under the one spelling the library has for it.
    assert rows[os.path.join(folder, "01 - Ebb.flac")]["credits"] == ["Maelys Thornbury", "Corbin and Sedgwick"]
    assert rows[os.path.join(folder, "02 - Flood.flac")]["credits"] == ["Maelys Thornbury", "Corbin and Sedgwick"]
    assert rows[os.path.join(folder, "03 - Slack.flac")]["credits"] == ["Maelys Thornbury", "Corbin and Sedgwick", "Ysolde Marrack"]
    assert {row["artist"] for path, row in rows.items() if path.startswith(folder)} == {"Maelys Thornbury"}


def test_an_act_named_beside_another_in_the_artist_tag_is_the_songs_artist(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Simon & Garfunkel" / "Groynefield Sessions (2024)"
    _put(album / "01 - Groyne.flac", T(title="Groyne", artist="Simon & Garfunkel, Tamsin Orrelby", albumartist="Simon & Garfunkel", album="Groynefield Sessions", track=1))
    _put(album / "02 - Shingle.flac", T(title="Shingle", artist="Simon & Garfunkel", albumartist="Simon & Garfunkel", album="Groynefield Sessions", track=2))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    first = rows[os.path.join("Simon & Garfunkel", "Groynefield Sessions (2024)", "01 - Groyne.flac")]
    assert (first["artist"], first["credits"]) == ("Simon & Garfunkel", ["Simon & Garfunkel", "Tamsin Orrelby"])
    assert {(row["album_artist"] or row["artist"], row["album"]) for row in rows.values()} == {("Simon & Garfunkel", "Groynefield Sessions")}
    # And nothing moves on a second look, or when every file is read again.
    _scan(library, monkeypatch)
    assert _rows(db_session_factory, library) == rows


# --- Songs already in the library ------------------------------------------------


def _as_an_earlier_build_left_it(db_session_factory, library) -> None:
    """Take the rows under `library` back to how a build before 31 Dec 2026
    left them: the guest gone from the credits, and no note of it kept."""
    from app.models.track import Track
    from app.models.track_artist import TrackArtist

    db = db_session_factory()
    try:
        for track in db.query(Track).filter(Track.file_path.like(f"{library}%")).all():
            record = json.loads(track.scan_record)
            guests = (record.get("_seen") or {}).pop("title_guests", None) or []
            if not record.get("_seen"):
                record.pop("_seen", None)
            track.scan_record = json.dumps(record, ensure_ascii=False)
            for credit in db.query(TrackArtist).filter(TrackArtist.track_id == track.id).all():
                if credit.artist_name in guests:
                    db.delete(credit)
        db.commit()
    finally:
        db.close()


def _credit_guests(db_session_factory) -> dict:
    from app.services.library_grouping import credit_title_guests

    db = db_session_factory()
    try:
        return credit_title_guests(db)
    finally:
        db.close()


def test_songs_already_in_the_library_get_their_guests_without_a_file_being_read(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Leofric Amberley" / "Saltings (2020)"
    _put(album / "01 - Creek.flac", T(title="Creek (feat. Damaris Yeoland)", artist="Leofric Amberley", album="Saltings", track=1))
    _put(album / "02 - Sluice.flac", T(title="Sluice feat. Damaris Yeoland, Ignatius Pell", artist="Leofric Amberley", album="Saltings", track=2))
    _put(album / "03 - Fleet.flac", T(title="Fleet", artist="Leofric Amberley", album="Saltings", track=3))
    _scan(library, monkeypatch)
    read_today = _rows(db_session_factory, library)

    _as_an_earlier_build_left_it(db_session_factory, library)
    before = _rows(db_session_factory, library)
    assert {tuple(row["credits"]) for row in before.values()} == {("Leofric Amberley",)}

    # The files are gone: nothing is opened.
    for path in album.iterdir():
        path.unlink()
    done = _credit_guests(db_session_factory)
    assert done["songs"] >= 2 and done["credits"] >= 3
    # Exactly what reading the files gives.
    assert _rows(db_session_factory, library) == read_today

    # Once is enough, and a credit taken off by hand afterwards stays off.
    assert _credit_guests(db_session_factory) == {"songs": 0, "credits": 0}
    from app.models.track_artist import TrackArtist

    creek = read_today[os.path.join("Leofric Amberley", "Saltings (2020)", "01 - Creek.flac")]
    db = db_session_factory()
    try:
        db.query(TrackArtist).filter(TrackArtist.track_id == creek["id"], TrackArtist.artist_name == "Damaris Yeoland").delete()
        db.commit()
    finally:
        db.close()
    assert _credit_guests(db_session_factory) == {"songs": 0, "credits": 0}
    rows = _rows(db_session_factory, library)
    assert rows[os.path.join("Leofric Amberley", "Saltings (2020)", "01 - Creek.flac")]["credits"] == ["Leofric Amberley"]


def test_a_guest_put_back_is_spelled_as_the_library_spells_them(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    own = library / "Ysolde VANTERPOOL" / "Carrack (2017)"
    for number in (1, 2):
        _put(own / f"{number:02d} - Spar {number}.flac", T(title=f"Spar {number}", artist="Ysolde VANTERPOOL", album="Carrack", track=number))
    other = library / "Barnaby Truscott" / "Lugger (2019)"
    _put(other / "01 - Thwart.flac", T(title="Thwart (feat. ysolde vanterpool)", artist="Barnaby Truscott", album="Lugger", track=1))
    _scan(library, monkeypatch)
    _as_an_earlier_build_left_it(db_session_factory, library)
    # (What was removed is the credit as the scan had spelled it.)
    thwart = os.path.join("Barnaby Truscott", "Lugger (2019)", "01 - Thwart.flac")
    from app.models.track_artist import TrackArtist

    db = db_session_factory()
    try:
        row_id = _rows(db_session_factory, library)[thwart]["id"]
        db.query(TrackArtist).filter(TrackArtist.track_id == row_id, TrackArtist.position > 0).delete()
        db.commit()
    finally:
        db.close()

    _credit_guests(db_session_factory)
    assert _rows(db_session_factory, library)[thwart]["credits"] == ["Barnaby Truscott", "Ysolde VANTERPOOL"]


def test_the_boot_job_runs_once(tmp_path, monkeypatch, db_session_factory):
    from app.db_migrations import credit_guests_once
    from app.models.app_setting import AppSetting

    library = tmp_path / "library"
    album = library / "Godfrey Penhallow" / "Spindrift (2015)"
    _put(album / "01 - Spume.flac", T(title="Spume (feat. Clemency Orde)", artist="Godfrey Penhallow", album="Spindrift", track=1))
    _scan(library, monkeypatch)
    spume = os.path.join("Godfrey Penhallow", "Spindrift (2015)", "01 - Spume.flac")

    def forget(done):
        db = db_session_factory()
        try:
            settings = db.query(AppSetting).order_by(AppSetting.id.asc()).first()
            if settings is None:
                settings = AppSetting()
                db.add(settings)
            settings.title_guests_credited = done
            db.commit()
        finally:
            db.close()

    # An install from before: its songs lack their guests, and it has not run.
    _as_an_earlier_build_left_it(db_session_factory, library)
    forget(None)
    credit_guests_once()
    assert _rows(db_session_factory, library)[spume]["credits"] == ["Godfrey Penhallow", "Clemency Orde"]
    db = db_session_factory()
    try:
        assert db.query(AppSetting).order_by(AppSetting.id.asc()).first().title_guests_credited is True
    finally:
        db.close()

    # It has run: a second boot leaves the library alone.
    _as_an_earlier_build_left_it(db_session_factory, library)
    credit_guests_once()
    assert _rows(db_session_factory, library)[spume]["credits"] == ["Godfrey Penhallow"]
    # (Put right again, for whatever test comes after.)
    _credit_guests(db_session_factory)


def test_a_topped_up_song_gains_its_guest_and_changes_nothing_else(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Hesper Dunwoody" / "Backwash (2014)"
    path = _put(album / "01 - Undertow.flac", T(title="Undertow (feat. Lorcan Vey)", artist="HESPER DUNWOODY", album="Backwash", track=1))
    # As a build from before scan records left it: someone had retyped the artist.
    _old_row(db_session_factory, path, "Undertow", "Hesper Dunwoody", "Backwash", 1, raw=("Undertow (feat. Lorcan Vey)", "HESPER DUNWOODY", "Backwash"))

    assert _scan(library, monkeypatch)["topped_up"] == 1
    row = _rows(db_session_factory, library)[os.path.join("Hesper Dunwoody", "Backwash (2014)", "01 - Undertow.flac")]
    assert (row["title"], row["artist"], row["album"]) == ("Undertow", "Hesper Dunwoody", "Backwash")
    assert row["credits"] == ["Hesper Dunwoody", "Lorcan Vey"]


def test_a_reread_adds_a_guest_beside_an_artist_someone_typed(tmp_path, monkeypatch, db_session_factory):
    from app.models.track import Track
    from app.models.track_artist import TrackArtist

    library = tmp_path / "library"
    album = library / "Araminta Fell" / "Neap (2013)"
    _put(album / "01 - Ebb.flac", T(title="Ebb (feat. Piers Gallowglass)", artist="Araminta Fell", album="Dunlin Water", track=1))
    _scan(library, monkeypatch)
    ebb = os.path.join("Araminta Fell", "Neap (2013)", "01 - Ebb.flac")
    _as_an_earlier_build_left_it(db_session_factory, library)

    # Someone corrects the artist in Adjacent: the row and its credit change, its record does not.
    db = db_session_factory()
    try:
        track = db.query(Track).filter(Track.id == _rows(db_session_factory, library)[ebb]["id"]).one()
        track.artist = "Araminta Fell-Okonkwo"
        db.query(TrackArtist).filter(TrackArtist.track_id == track.id).delete()
        db.add(TrackArtist(track_id=track.id, artist_name="Araminta Fell-Okonkwo", position=0))
        db.commit()
    finally:
        db.close()

    _scan(library, monkeypatch, reread=True)
    row = _rows(db_session_factory, library)[ebb]
    assert row["artist"] == "Araminta Fell-Okonkwo"
    assert row["credits"] == ["Araminta Fell-Okonkwo", "Piers Gallowglass"]


def test_a_bracket_an_earlier_build_cut_a_guest_out_of_is_tidied(tmp_path, monkeypatch, db_session_factory):
    import json

    from app.models.track import Track

    library = tmp_path / "library"
    album = library / "Perpetua Lindqvist" / "Holm Sound (2015)"
    inside = _put(album / "01 - Skerry.flac", T(title="Skerry (Dusk Remix feat. Ozias Thornbury)", artist="Perpetua Lindqvist", album="Holm Sound", track=1))
    alone = _put(album / "02 - Voe.flac", T(title="Voe (feat. Ozias Thornbury)", artist="Perpetua Lindqvist", album="Holm Sound", track=2))
    typed = _put(album / "03 - Geo.flac", T(title="Geo (Dusk Remix feat. Ozias Thornbury)", artist="Perpetua Lindqvist", album="Holm Sound", track=3))
    # As an earlier build left them: the guest gone, the space before it
    # and the bracket around it still there.
    _old_row(db_session_factory, inside, "Skerry (Dusk Remix )", "Perpetua Lindqvist", "Holm Sound", 1, raw=("Skerry (Dusk Remix feat. Ozias Thornbury)", "Perpetua Lindqvist", "Holm Sound"))
    _old_row(db_session_factory, alone, "Voe ( )", "Perpetua Lindqvist", "Holm Sound", 2, raw=("Voe (feat. Ozias Thornbury)", "Perpetua Lindqvist", "Holm Sound"))
    # And one someone retitled by hand, odd spacing and all.
    _old_row(db_session_factory, typed, "Geo (The Long One )", "Perpetua Lindqvist", "Holm Sound", 3, raw=("Geo (Dusk Remix feat. Ozias Thornbury)", "Perpetua Lindqvist", "Holm Sound"))

    # The update renames nothing.
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert sorted(row["title"] for row in rows.values()) == ["Geo (The Long One )", "Skerry (Dusk Remix )", "Voe ( )"]
    # And knows which of them are the earlier build's doing.
    assert sorted(row["record"]["title"][0] for row in rows.values()) == ["edit", "tag", "tag"]

    # A library whose record was made by the build before this one holds
    # such a title as a correction: the re-read tidies it all the same.
    db = db_session_factory()
    try:
        for track in db.query(Track).filter(Track.file_path.in_([str(inside), str(alone)])):
            record = json.loads(track.scan_record)
            record["title"] = ["edit", None]
            track.scan_record = json.dumps(record)
        db.commit()
    finally:
        db.close()

    _scan(library, monkeypatch, reread=True)
    rows = _rows(db_session_factory, library)
    assert sorted(row["title"] for row in rows.values()) == ["Geo (The Long One )", "Skerry (Dusk Remix)", "Voe"]
    assert {tuple(row["credits"]) for row in rows.values()} == {("Perpetua Lindqvist", "Ozias Thornbury")}
    _scan(library, monkeypatch, reread=True)
    assert _rows(db_session_factory, library) == rows


def test_a_title_an_earlier_build_read_differently_follows_the_file(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Ludovic Hargreave" / "Overfalls (2012)"
    dashed = _put(album / "01 - Race.flac", T(title="Race feat. Sidony Marrable - Live", artist="Ludovic Hargreave", album="Overfalls", track=1))
    undotted = _put(album / "02 - Eddy.flac", T(title="Eddy Feat Sidony Marrable", artist="Ludovic Hargreave", album="Overfalls", track=2))
    typed = _put(album / "03 - Bore.flac", T(title="Bore feat. Sidony Marrable - Live", artist="Ludovic Hargreave", album="Overfalls", track=3))
    # As earlier builds left them: "- Live" lost with the guest, the credit without a dot left in.
    _old_row(db_session_factory, dashed, "Race", "Ludovic Hargreave", "Overfalls", 1, raw=("Race feat. Sidony Marrable - Live", "Ludovic Hargreave", "Overfalls"))
    _old_row(db_session_factory, undotted, "Eddy Feat Sidony Marrable", "Ludovic Hargreave", "Overfalls", 2, raw=("Eddy Feat Sidony Marrable", "Ludovic Hargreave", "Overfalls"))
    # And one someone retitled by hand.
    _old_row(db_session_factory, typed, "Bore (The Severn One)", "Ludovic Hargreave", "Overfalls", 3, raw=("Bore feat. Sidony Marrable - Live", "Ludovic Hargreave", "Overfalls"))

    # The update renames nothing, and every song has its guest.
    assert _scan(library, monkeypatch)["topped_up"] == 3
    rows = _rows(db_session_factory, library)
    assert sorted(row["title"] for row in rows.values()) == ["Bore (The Severn One)", "Eddy Feat Sidony Marrable", "Race"]
    assert {tuple(row["credits"]) for row in rows.values()} == {("Ludovic Hargreave", "Sidony Marrable")}

    # Reading every file again: the earlier builds' titles follow the file, the typed one stays.
    _scan(library, monkeypatch, reread=True)
    rows = _rows(db_session_factory, library)
    assert sorted(row["title"] for row in rows.values()) == ["Bore (The Severn One)", "Eddy", "Race - Live"]
    assert {tuple(row["credits"]) for row in rows.values()} == {("Ludovic Hargreave", "Sidony Marrable")}


def test_a_guest_is_shown_under_the_name_the_library_keeps(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # A library from before 27 Dec 2026 shows this act under the name that
    # build's list gave it, and keeps it.
    kept = library / "We the Kings" / "Wrack Line (2009)"
    for number in (1, 2):
        path = _put(kept / f"{number:02d} - Strand {number}.flac", T(title=f"Strand {number}", artist="We The Kings", album="Wrack Line", track=number))
        _old_row(db_session_factory, path, f"Strand {number}", "We the Kings", "Wrack Line", number, raw=(f"Strand {number}", "We The Kings", "Wrack Line"))
    _scan(library, monkeypatch)
    strand = _rows(db_session_factory, library)[os.path.join("We the Kings", "Wrack Line (2009)", "01 - Strand 1.flac")]
    assert strand["record"]["artist"][:2] == ["renamed", "We the Kings"]

    # A new song credits them as its file spells them.
    other = library / "Evadne Sorrell" / "Holdfast (2024)"
    _put(other / "01 - Stipe.flac", T(title="Stipe (feat. We The Kings)", artist="Evadne Sorrell", album="Holdfast", track=1))
    _scan(library, monkeypatch)
    stipe = _rows(db_session_factory, library)[os.path.join("Evadne Sorrell", "Holdfast (2024)", "01 - Stipe.flac")]
    assert stipe["credits"] == ["Evadne Sorrell", "We the Kings"]


# --- A record's artist and whoever is joined to them -----------------------------


def test_on_their_own_record_an_artist_joined_to_another_is_artist_and_guest(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Isadora Quaife" / "Duets from the Quay (2011)"
    joined = [
        ("Isadora Quaife with Benedict Lowry", ["Isadora Quaife", "Benedict Lowry"]),
        ("Isadora Quaife Duet With Benedict Lowry", ["Isadora Quaife", "Benedict Lowry"]),
        ("Isadora Quaife And The Brackwater Four", ["Isadora Quaife", "The Brackwater Four"]),
        ("Isadora Quaife X Corisande Pym X Tobias Wherry", ["Isadora Quaife", "Corisande Pym", "Tobias Wherry"]),
        ("Isadora Quaife vs. Benedict Lowry", ["Isadora Quaife", "Benedict Lowry"]),
        # The title says it again: once is enough.
        ("Isadora Quaife and Benedict Lowry", ["Isadora Quaife", "Benedict Lowry"]),
    ]
    for number, (artist, _) in enumerate(joined, start=1):
        title = f"Mooring {number}" + (" (feat. Benedict Lowry)" if number == 6 else "")
        _put(album / f"{number:02d} - Mooring {number}.flac", T(title=title, artist=artist, albumartist="Isadora Quaife", album="Duets from the Quay", track=number))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    for number, (_, credits) in enumerate(joined, start=1):
        row = rows[os.path.join("Isadora Quaife", "Duets from the Quay (2011)", f"{number:02d} - Mooring {number}.flac")]
        assert (row["artist"], row["credits"]) == ("Isadora Quaife", credits), number
    # One record, under its artist.
    assert {(row["album_artist"] or row["artist"], row["album"]) for row in rows.values()} == {("Isadora Quaife", "Duets from the Quay")}


def test_a_name_that_joins_two_is_left_whole_where_nothing_says_whose_record_it_is(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # An act whose name reads like two: its records are its own.
    band = library / "Gorse and the Whinchats" / "Heathland (2010)"
    _put(band / "01 - Furze.flac", T(title="Furze", artist="Gorse and the Whinchats", albumartist="Gorse and the Whinchats", album="Heathland", track=1))
    # No album artist at all.
    loose = library / "Peregrine Aske with Lettice Vaudrey" / "Saltways (2012)"
    _put(loose / "01 - Brine.flac", T(title="Brine", artist="Peregrine Aske with Lettice Vaudrey", album="Saltways", track=1))
    # (A duet says what it is, whoever the record is filed under. Other
    # people: the library that has these two apart reads "Peregrine Aske
    # with Lettice Vaudrey" as the two of them, see test_scanner_joined_names.)
    _put(loose / "02 - Spume.flac", T(title="Spume", artist="Ottilie Penrice Duet with Casimir Trewin", album="Saltways", track=2))
    # A record that is someone else's.
    other = library / "Melisande Croft" / "Foreshore (2013)"
    _put(other / "01 - Wrack.flac", T(title="Wrack", artist="Gorse and the Whinchats", albumartist="Melisande Croft", album="Foreshore", track=1))

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert rows[os.path.join("Gorse and the Whinchats", "Heathland (2010)", "01 - Furze.flac")]["credits"] == ["Gorse and the Whinchats"]
    assert rows[os.path.join("Peregrine Aske with Lettice Vaudrey", "Saltways (2012)", "01 - Brine.flac")]["credits"] == ["Peregrine Aske with Lettice Vaudrey"]
    assert rows[os.path.join("Peregrine Aske with Lettice Vaudrey", "Saltways (2012)", "02 - Spume.flac")]["credits"] == ["Ottilie Penrice", "Casimir Trewin"]
    assert rows[os.path.join("Melisande Croft", "Foreshore (2013)", "01 - Wrack.flac")]["credits"] == ["Gorse and the Whinchats"]


# --- One artist, one spelling ----------------------------------------------------


def test_what_two_spellings_of_an_artist_share():
    from app.services.library_grouping import artist_key

    for one, other in [
        ("Cee-Lo Vane", "CeeLo Vane"),
        ("J.I.V", "JIV"),
        ("Vale + Roan", "Vale & Roan"),
        ("Vale and Roan", "Vale & Roan"),
        ("Va$e", "Vase"),
        ("V!le", "Vile"),
        ("Hollis Vane, Jr.", "Hollis Vane Jr"),
        ("Panic! In The Vale", "Panic In The Vale"),
        ("VÅLE", "vale"),
    ]:
        assert artist_key(one) == artist_key(other), (one, other)
    for one, other in [
        ("The Low Tide", "Low Tide"),  # two artists, unless a library shows they are one
        ("Vale", "Vales"),
        ("+", "and"),  # a name that is only a sign is only ever itself
        ("!!!", "iii"),
        ("$", "s"),
    ]:
        assert artist_key(one) != artist_key(other), (one, other)


def test_a_new_file_takes_the_spelling_the_library_has(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    own = library / "Thornback Rays" / "Shoal (2015)"
    for number in (1, 2, 3):
        _put(own / f"{number:02d} - Fin {number}.flac", T(title=f"Fin {number}", artist="Thornback Rays", album="Shoal", track=number))
    dollar = library / "Dab$ter Lowe" / "Spawn (2016)"
    for number in (1, 2):
        _put(dollar / f"{number:02d} - Roe {number}.flac", T(title=f"Roe {number}", artist="Dab$ter Lowe", album="Spawn", track=number))
    _scan(library, monkeypatch)

    later = library / "Thornback Rays" / "Skate (2018)"
    _put(later / "01 - Wing.flac", T(title="Wing", artist="Thornback-Rays", album="Skate", track=1))
    _put(later / "02 - Barb.flac", T(title="Barb (feat. Dabster Lowe)", artist="Thorn-back Rays", album="Skate", track=2))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    wing = rows[os.path.join("Thornback Rays", "Skate (2018)", "01 - Wing.flac")]
    assert (wing["artist"], wing["credits"]) == ("Thornback Rays", ["Thornback Rays"])
    barb = rows[os.path.join("Thornback Rays", "Skate (2018)", "02 - Barb.flac")]
    assert (barb["artist"], barb["credits"]) == ("Thornback Rays", ["Thornback Rays", "Dab$ter Lowe"])


def test_a_leading_the_is_one_artist_only_where_the_library_shows_it(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"

    def record(folder, artist, album, count=3, first=1):
        for number in range(first, first + count):
            _put(library / folder / f"{number:02d} - Song {number}.flac", T(title=f"{album} {number}", artist=artist, album=album, track=number))

    # Records under both spellings, in the folder named for the artist.
    record(os.path.join("Gannet Colony", "Stack (2011)"), "Gannet Colony", "Stack", count=4)
    record(os.path.join("Gannet Colony", "Skerry (2013)"), "The Gannet Colony", "Skerry", count=2)
    # One record whose songs carry both.
    record(os.path.join("Albums", "Holm (2014)"), "Fulmar Drift", "Holm", count=3)
    record(os.path.join("Albums", "Holm (2014)"), "The Fulmar Drift", "Holm", count=1, first=4)
    # Two artists: each with records and a folder of their own.
    record(os.path.join("Petrel", "Burrow (2001)"), "Petrel", "Burrow", count=3)
    record(os.path.join("The Petrel", "Squall (1997)"), "The Petrel", "Squall", count=3)
    # Two artists in a folder that is nobody's.
    record(os.path.join("Albums", "Ness (2003)"), "Shearwater Line", "Ness", count=3)
    record(os.path.join("Albums", "Voe (2005)"), "The Shearwater Line", "Voe", count=3)

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    artists = {}
    for path, row in rows.items():
        artists.setdefault(os.path.dirname(path), set()).add(row["artist"])
    assert artists[os.path.join("Gannet Colony", "Stack (2011)")] == {"Gannet Colony"}
    assert artists[os.path.join("Gannet Colony", "Skerry (2013)")] == {"Gannet Colony"}
    assert artists[os.path.join("Albums", "Holm (2014)")] == {"Fulmar Drift"}
    assert artists[os.path.join("Petrel", "Burrow (2001)")] == {"Petrel"}
    assert artists[os.path.join("The Petrel", "Squall (1997)")] == {"The Petrel"}
    assert artists[os.path.join("Albums", "Ness (2003)")] == {"Shearwater Line"}
    assert artists[os.path.join("Albums", "Voe (2005)")] == {"The Shearwater Line"}
    # And it holds through a second look and a re-read.
    _scan(library, monkeypatch, reread=True)
    again = _rows(db_session_factory, library)
    assert {path: row["artist"] for path, row in again.items()} == {path: row["artist"] for path, row in rows.items()}


def test_an_artist_someone_typed_is_not_respelled(tmp_path, monkeypatch, db_session_factory):
    from app.models.track import Track
    from app.models.track_artist import TrackArtist

    library = tmp_path / "library"
    own = library / "Garfish Union" / "Needle (2014)"
    for number in (1, 2, 3):
        _put(own / f"{number:02d} - Beak {number}.flac", T(title=f"Beak {number}", artist="Garfish Union", album="Needle", track=number))
    _scan(library, monkeypatch)
    first = os.path.join("Garfish Union", "Needle (2014)", "01 - Beak 1.flac")

    db = db_session_factory()
    try:
        track = db.query(Track).filter(Track.id == _rows(db_session_factory, library)[first]["id"]).one()
        track.artist = "The Gar-Fish Union"
        db.query(TrackArtist).filter(TrackArtist.track_id == track.id).delete()
        db.add(TrackArtist(track_id=track.id, artist_name="The Gar-Fish Union", position=0))
        db.commit()
    finally:
        db.close()

    _scan(library, monkeypatch, reread=True)
    row = _rows(db_session_factory, library)[first]
    assert (row["artist"], row["credits"]) == ("The Gar-Fish Union", ["The Gar-Fish Union"])


def test_the_guests_after_a_records_artist_are_read_as_a_guest_list_is(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    # The library has an act whose name holds the word that joins names.
    act = library / "Sedge and Sallow" / "Fenland (2009)"
    _put(act / "01 - Reed.flac", T(title="Reed", artist="Sedge and Sallow", album="Fenland", track=1))
    album = library / "Orlando Teasel" / "Company (2017)"
    joined = [
        ("Orlando Teasel with Sedge and Sallow", ["Orlando Teasel", "Sedge and Sallow"]),
        # A name that ends in a word, not a list of two.
        ("Orlando Teasel And Tides And I", ["Orlando Teasel", "Tides And I"]),
        # A leader and a band are one guest.
        ("Orlando Teasel with Hesper Flood and the Marshlights", ["Orlando Teasel", "Hesper Flood and the Marshlights"]),
        ("Orlando Teasel And Ysolde Quick And Barnaby Thrale", ["Orlando Teasel", "Ysolde Quick", "Barnaby Thrale"]),
    ]
    for number, (artist, _) in enumerate(joined, start=1):
        _put(album / f"{number:02d} - Guest {number}.flac", T(title=f"Guest {number}", artist=artist, albumartist="Orlando Teasel", album="Company", track=number))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    for number, (_, credits) in enumerate(joined, start=1):
        row = rows[os.path.join("Orlando Teasel", "Company (2017)", f"{number:02d} - Guest {number}.flac")]
        assert (row["artist"], row["credits"]) == ("Orlando Teasel", credits), number


@pytest.mark.parametrize(
    "backwards, guest_first, act_first",
    [
        # (whose record names the act, the act): the record is met before
        # the act's own folder in the first pair, after it in the second.
        (False, ("Alder Voss", "Rush and Reedmace"), ("Wilkie Stone", "Fern and Foxglove")),
        (True, ("Yarrow Kemp", "Birch and Bilberry"), ("Callum Dray", "Thrift and Tansy")),
    ],
)
def test_an_act_named_as_a_guest_is_one_whichever_folder_is_met_first(tmp_path, monkeypatch, db_session_factory, backwards, guest_first, act_first):
    library = tmp_path / "library"
    for host, act in (guest_first, act_first):
        _put(library / act / "Own Record (2009)" / "01 - Own.flac", T(title=f"{act} Song", artist=act, album=f"{act} Record", track=1))
        album = library / host / "Company Kept (2017)"
        _put(album / "01 - Field.flac", T(title=f"{host} One", artist=f"{host} with {act}", albumartist=host, album=f"{host} Company", track=1))
        _put(album / "02 - Title.flac", T(title=f"{host} Two (feat. {act})", artist=host, albumartist=host, album=f"{host} Company", track=2))
    list_folders_by_name(monkeypatch, backwards)
    _scan(library, monkeypatch)

    def read() -> dict:
        rows = _rows(db_session_factory, library)
        return {path: (row["artist"], row["album_artist"], row["credits"]) for path, row in rows.items()}

    first = read()
    for host, act in (guest_first, act_first):
        own = first[os.path.join(act, "Own Record (2009)", "01 - Own.flac")]
        assert (own[0], own[2]) == (act, [act]), act
        for name in ("01 - Field.flac", "02 - Title.flac"):
            assert first[os.path.join(host, "Company Kept (2017)", name)] == (host, host, [host, act]), (host, name)

    # And read again in the other order, nothing moves.
    list_folders_by_name(monkeypatch, not backwards)
    _scan(library, monkeypatch, reread=True)
    assert read() == first


def test_an_act_that_arrives_after_the_song_that_names_it_is_still_one(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    album = library / "Ewan Marsh" / "Drove Road (2018)"
    _put(album / "01 - Drove.flac", T(title="Drove", artist="Ewan Marsh with Gorse and Heather", albumartist="Ewan Marsh", album="Drove Road", track=1))
    _scan(library, monkeypatch)
    # Nothing says so yet: two guests, as a list of them reads.
    row = _rows(db_session_factory, library)[os.path.join("Ewan Marsh", "Drove Road (2018)", "01 - Drove.flac")]
    assert row["credits"] == ["Ewan Marsh", "Gorse", "Heather"]

    # The act's own record is added to the library: one act, on both.
    _put(library / "Gorse and Heather" / "Heathland (2011)" / "01 - Ling.flac", T(title="Ling", artist="Gorse and Heather", album="Heathland", track=1))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert rows[os.path.join("Gorse and Heather", "Heathland (2011)", "01 - Ling.flac")]["credits"] == ["Gorse and Heather"]
    assert rows[os.path.join("Ewan Marsh", "Drove Road (2018)", "01 - Drove.flac")]["credits"] == ["Ewan Marsh", "Gorse and Heather"]

    # Where one of the two has songs of their own, the name is two people
    # who played together, on the guest list and on the record alike.
    _put(library / "Isla Penrose" / "Saltings (2019)" / "01 - Samphire.flac", T(title="Samphire", artist="Isla Penrose with Dock and Plantain", albumartist="Isla Penrose", album="Saltings", track=1))
    _put(library / "Dock and Plantain" / "Wayside (2012)" / "01 - Mugwort.flac", T(title="Mugwort", artist="Dock and Plantain", album="Wayside", track=1))
    _put(library / "Plantain" / "Alone (2015)" / "01 - Ribwort.flac", T(title="Ribwort", artist="Plantain", album="Alone", track=1))
    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    assert rows[os.path.join("Isla Penrose", "Saltings (2019)", "01 - Samphire.flac")]["credits"] == ["Isla Penrose", "Dock", "Plantain"]
    assert rows[os.path.join("Dock and Plantain", "Wayside (2012)", "01 - Mugwort.flac")]["credits"] == ["Dock", "Plantain"]


def test_an_artist_credited_twice_under_two_spellings_is_credited_once(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    own = library / "Ruddock" / "Netting (2012)"
    for number in (1, 2, 3):
        _put(own / f"{number:02d} - Mesh {number}.flac", T(title=f"Mesh {number}", artist="Ruddock", album="Netting", track=number))
    _put(own / "04 - Mesh 4.flac", T(title="Mesh 4", artist="Rud-dock & Ruddock & Linnet Pell", album="Netting", track=4))
    _scan(library, monkeypatch)
    row = _rows(db_session_factory, library)[os.path.join("Ruddock", "Netting (2012)", "04 - Mesh 4.flac")]
    assert (row["artist"], row["credits"]) == ("Ruddock", ["Ruddock", "Linnet Pell"])
    _scan(library, monkeypatch, reread=True)
    again = _rows(db_session_factory, library)[os.path.join("Ruddock", "Netting (2012)", "04 - Mesh 4.flac")]
    assert (again["artist"], again["credits"]) == ("Ruddock", ["Ruddock", "Linnet Pell"])


# --- Sung with ---------------------------------------------------------------------


def test_who_a_song_is_sung_with_is_a_credit_where_the_library_has_them(tmp_path, monkeypatch, db_session_factory):
    from app.models.track import Track
    from app.models.track_artist import TrackArtist

    library = tmp_path / "library"
    own = library / "Cuthbert Nane" / "Causeway (2019)"
    titles = [
        "Ebb (with Philippa Orme)",  # an artist of this library
        "Flow (With You)",  # a song's name
        "Slack [With Philippa Orme & Jocasta Wray]",  # one known name is enough for the list
        "Neap (with Jocasta Wray)",  # known by the title before
        "Spring (Duet With Ambrose Tull)",  # a duet says so itself
        "Surge (with Strings)",  # nobody
        "Bore (with philippa-orme) [Live]",  # spelled as the library spells her
    ]
    for number, title in enumerate(titles, start=1):
        _put(own / f"{number:02d} - Tide {number}.flac", T(title=title, artist="Cuthbert Nane", album="Causeway", track=number))
    hers = library / "Philippa Orme" / "Strand (2016)"
    _put(hers / "01 - Shingle.flac", T(title="Shingle", artist="Philippa Orme", album="Strand", track=1))

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)

    def song(number):
        return rows[os.path.join("Cuthbert Nane", "Causeway (2019)", f"{number:02d} - Tide {number}.flac")]

    assert [song(number)["credits"] for number in range(1, 8)] == [
        ["Cuthbert Nane", "Philippa Orme"],
        ["Cuthbert Nane"],
        ["Cuthbert Nane", "Philippa Orme", "Jocasta Wray"],
        ["Cuthbert Nane", "Jocasta Wray"],
        ["Cuthbert Nane", "Ambrose Tull"],
        ["Cuthbert Nane"],
        ["Cuthbert Nane", "Philippa Orme"],
    ]
    # The title keeps its words, and the song is still its artist's.
    assert [song(number)["title"] for number in range(1, 8)] == titles
    assert {song(number)["artist"] for number in range(1, 8)} == {"Cuthbert Nane"}

    # Nothing moves on a second look, or when every file is read again.
    _scan(library, monkeypatch)
    assert _rows(db_session_factory, library) == rows
    _scan(library, monkeypatch, reread=True)
    again = _rows(db_session_factory, library)
    assert {path: row["credits"] for path, row in again.items()} == {path: row["credits"] for path, row in rows.items()}

    # A credit taken off by hand stays off.
    from app.services.library_grouping import credit_with_guests

    db = db_session_factory()
    try:
        db.query(TrackArtist).filter(TrackArtist.track_id == song(1)["id"], TrackArtist.artist_name == "Philippa Orme").delete()
        db.commit()
        assert credit_with_guests(db) == {"songs": 0, "credits": 0}
    finally:
        db.close()
    _scan(library, monkeypatch)
    assert _rows(db_session_factory, library)[os.path.join("Cuthbert Nane", "Causeway (2019)", "01 - Tide 1.flac")]["credits"] == ["Cuthbert Nane"]


def test_who_a_song_is_sung_with_in_the_language_its_title_is_written_in(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    own = library / "Evaristo Quintanar" / "Marea Baja (2018)"
    titles = [
        ("Orilla (con Remedios Ibarra)", ["Remedios Ibarra"]),  # Spanish, Italian
        ("Rivage (avec Remedios Ibarra)", ["Remedios Ibarra"]),  # French
        ("Ufer [mit Remedios Ibarra & Anselmo Duarte]", ["Remedios Ibarra", "Anselmo Duarte"]),  # German
        ("Margem (com Anselmo Duarte)", ["Anselmo Duarte"]),  # Portuguese; known by the title before
        ("Praia (part. Remedios Ibarra)", ["Remedios Ibarra"]),
        ("Duna (a d\u00fao con Cipriano Olmedo)", ["Cipriano Olmedo"]),  # a duet says so itself
        ("Dune (en duo avec Leocadia Ferrand)", ["Leocadia Ferrand"]),
        # Songs' names, in the same words.
        ("Calma (Con Calma)", []),
        ("Nacht (Mit Dir)", []),
        ("Noite (Com Voc\u00ea)", []),
        ("Nuit (Avec Toi)", []),
        ("Serie (Part. 2)", []),
        ("Onda (Com Truise Remix)", []),
        # Not a bracket that opens with the word.
        ("Falcon (Live in Concord)", []),
    ]
    for number, (title, _) in enumerate(titles, start=1):
        _put(own / f"{number:02d} - Pista {number}.flac", T(title=title, artist="Evaristo Quintanar", album="Marea Baja", track=number))
    _put(library / "Remedios Ibarra" / "Pleamar (2015)" / "01 - Resaca.flac", T(title="Resaca", artist="Remedios Ibarra", album="Pleamar", track=1))

    _scan(library, monkeypatch)
    rows = _rows(db_session_factory, library)
    for number, (title, guests) in enumerate(titles, start=1):
        row = rows[os.path.join("Evaristo Quintanar", "Marea Baja (2018)", f"{number:02d} - Pista {number}.flac")]
        assert row["credits"] == ["Evaristo Quintanar"] + guests, title
        assert row["title"] == title


def test_a_name_joined_by_another_language_s_and_is_left_as_it_is_written():
    # "y", "e", "et" and "und" join the two halves of a duo's name, and
    # stand inside one artist's name, far more often than they join two
    # artists: no list is cut at them.
    for written in ["Remedios y Anselmo", "Toro y Luna", "Bruna e Matteo", "Colette et Bastien", "Wiebke und Torben"]:
        assert split_guest_names(written) == [written]
        assert normalize_artist_list(written) == [written]
        assert title_guests(f"Orilla (feat. {written})") == [written]


def test_a_song_gains_who_it_is_sung_with_when_they_arrive(tmp_path, monkeypatch, db_session_factory):
    library = tmp_path / "library"
    own = library / "Leofric Hythe" / "Staithe (2020)"
    _put(own / "01 - Quay.flac", T(title="Quay (with Undine Rasp)", artist="Leofric Hythe", album="Staithe", track=1))
    _scan(library, monkeypatch)
    path = os.path.join("Leofric Hythe", "Staithe (2020)", "01 - Quay.flac")
    assert _rows(db_session_factory, library)[path]["credits"] == ["Leofric Hythe"]

    hers = library / "Undine Rasp" / "Weir (2021)"
    _put(hers / "01 - Sluice.flac", T(title="Sluice", artist="Undine Rasp", album="Weir", track=1))
    _scan(library, monkeypatch)
    assert _rows(db_session_factory, library)[path]["credits"] == ["Leofric Hythe", "Undine Rasp"]


def test_songs_already_in_the_library_gain_who_they_are_sung_with_at_boot(tmp_path, monkeypatch, db_session_factory):
    from app.models.track_artist import TrackArtist
    from app.services.library_grouping import credit_with_guests

    library = tmp_path / "library"
    own = library / "Godric Staw" / "Lode (2018)"
    _put(own / "01 - Fen.flac", T(title="Fen (with Sunniva Kell)", artist="Godric Staw", album="Lode", track=1))
    hers = library / "Sunniva Kell" / "Mere (2017)"
    _put(hers / "01 - Carr.flac", T(title="Carr", artist="Sunniva Kell", album="Mere", track=1))
    _scan(library, monkeypatch)
    path = os.path.join("Godric Staw", "Lode (2018)", "01 - Fen.flac")
    row = _rows(db_session_factory, library)[path]
    assert row["credits"] == ["Godric Staw", "Sunniva Kell"]

    # As an older build left it: no such credit, and no note of one.
    import json as _json
    from app.models.track import Track

    db = db_session_factory()
    try:
        db.query(TrackArtist).filter(TrackArtist.track_id == row["id"], TrackArtist.artist_name == "Sunniva Kell").delete()
        track = db.query(Track).filter(Track.id == row["id"]).one()
        record = _json.loads(track.scan_record)
        record.get("_seen", {}).pop("with_guests", None)
        track.scan_record = _json.dumps(record)
        db.commit()
        assert credit_with_guests(db) == {"songs": 1, "credits": 1}
        assert credit_with_guests(db) == {"songs": 0, "credits": 0}
    finally:
        db.close()
    assert _rows(db_session_factory, library)[path]["credits"] == ["Godric Staw", "Sunniva Kell"]
