"""Who the Artists list lists (1 Jan 2027).

A song's credits name everyone on it, and since 31 Dec 2026 that includes a
guest its title names ("Salt (feat. Ada Vale)"). The list of artists was
read off every credit, so a library of 50,000 songs listed some 2,500
people who are only ever a guest on somebody else's song, most of them
once.

The list is now the artists who have a song of their own: a name that is
some song's artist, or the artist of the record a song is on. A guest is
still credited under the song and still has a page, reached from there.
The list, its pages, its A to Z positions and its search agree with each
other, and `guests=true` asks for everyone.
"""

import pytest

from tests.test_letter_index import _agrees
from tests.test_pass_p import _admin, _make_track
from tests.test_pass_r import _walk_pages

OWN = "Garrick Thornlea"
GUEST = "Odalys Venterhout"
ON_THEIR_RECORD = "Wendeline Brack"
# (path, artist, album artist, credits in order)
SONGS = [
    ("/lib/listed-1.flac", OWN, None, [OWN, GUEST]),
    ("/lib/listed-2.flac", OWN, None, [OWN]),
    # The record is Wendeline Brack's; this song on it is sung by another.
    ("/lib/listed-3.flac", "Ismay Cotterell", ON_THEIR_RECORD, ["Ismay Cotterell", ON_THEIR_RECORD]),
    # Someone with songs of their own is a guest here, and is listed.
    ("/lib/listed-4.flac", "Perrin Ashdown", None, ["Perrin Ashdown", OWN, GUEST]),
    # A name written in other capitals than the song's artist is the same name.
    ("/lib/listed-5.flac", "QUILLON VANE", None, ["Quillon Vane"]),
]


@pytest.fixture(scope="module")
def listed(client, db_session_factory):
    from app.models.track import Track
    from app.models.track_artist import TrackArtist

    _admin(client)
    ids = []
    db = db_session_factory()
    try:
        for index, (path, artist, album_artist, credits) in enumerate(SONGS):
            track_id = _make_track(
                db_session_factory, path, title=f"Listed {index}", artist=artist, album="Sluice Gate", album_artist=album_artist
            )
            ids.append(track_id)
            for position, name in enumerate(credits):
                db.add(TrackArtist(track_id=track_id, artist_name=name, position=position))
        db.commit()
    finally:
        db.close()
    yield ids

    db = db_session_factory()
    try:
        db.query(TrackArtist).filter(TrackArtist.track_id.in_(ids)).delete(synchronize_session=False)
        db.query(Track).filter(Track.id.in_(ids)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def _names(rows):
    return [row["name"] for row in rows]


def test_a_name_that_is_only_ever_a_guest_is_not_listed(client, listed):
    names = client.get("/api/artists").json()
    for name in (OWN, "Ismay Cotterell", "Perrin Ashdown", "Quillon Vane"):
        assert name in names
    # Whose record a song is on is an artist of the library too.
    assert ON_THEIR_RECORD in names
    assert GUEST not in names

    mobile = client.get("/api/mobile/artists").json()
    assert GUEST not in _names(mobile)
    assert [name for name in names if name in _names(mobile)] == names


def test_an_artist_is_counted_with_the_songs_they_are_a_guest_on(client, listed):
    ours = next(row for row in client.get("/api/mobile/artists").json() if row["name"] == OWN)
    assert ours["trackCount"] == 3


def test_everyone_is_listed_when_asked_for(client, listed):
    assert GUEST in client.get("/api/artists", params={"guests": True}).json()
    everyone = client.get("/api/mobile/artists", params={"guests": True}).json()
    assert GUEST in _names(everyone)
    theirs = next(row for row in everyone if row["name"] == GUEST)
    assert theirs["trackCount"] == 2


def test_the_pages_the_letters_and_the_search_agree_with_the_list(client, listed):
    flat = client.get("/api/mobile/artists").json()
    paged, total = _walk_pages(client, "/api/mobile/artists", 2)
    assert total == len(flat)
    assert _names(paged) == _names(flat)

    # Every letter's position is a position in this list, guests left out.
    _agrees(flat, client.get("/api/mobile/artists/letters").json())

    # The list's own search finds who is in the list.
    found = client.get("/api/mobile/artists/section-index", params={"section": "G", "search": "thornlea"}).json()
    assert found["found"] and found["artist_name"] == OWN and found["total"] == 1
    missing = client.get("/api/mobile/artists/section-index", params={"section": "O", "search": "venterhout"}).json()
    assert not missing["found"] and missing["total"] == 0
    asked = client.get(
        "/api/mobile/artists/section-index", params={"section": "O", "search": "venterhout", "guests": True}
    ).json()
    assert asked["found"] and asked["artist_name"] == GUEST

    everyone = client.get("/api/mobile/artists", params={"guests": True}).json()
    assert set(_names(flat)) < set(_names(everyone)) and GUEST in _names(everyone)
    page = client.get("/api/mobile/artists", params={"guests": True, "limit": 2, "offset": 0}).json()
    assert page["total"] == len(everyone) and _names(page["items"]) == _names(everyone)[:2]
    assert client.get("/api/mobile/artists/letters", params={"guests": True}).json()["total"] == len(everyone)


def test_a_guest_still_has_a_page_of_the_songs_they_are_on(client, listed):
    answer = client.get(f"/api/mobile/artists/{GUEST}/tracks")
    assert answer.status_code == 200, answer.text
    rows = answer.json()
    rows = rows["items"] if isinstance(rows, dict) else rows
    assert sorted(row["title"] for row in rows) == ["Listed 0", "Listed 3"]
