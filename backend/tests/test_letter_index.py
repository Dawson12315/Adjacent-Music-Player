"""Where each letter starts in the album and artist lists.

A television's A to Z strip jumps by position: it asks once where every
letter begins and then reads the list from there. So the positions have to
be positions in the list exactly as it is paged, in whichever order the
database on hand thinks is alphabetical.
"""

import pytest

from app.services.letter_index import letter_index, section_of
from tests.test_pass_p import _admin, _make_track


def test_a_name_files_under_its_first_letter():
    assert section_of("Metallica") == "M"
    assert section_of("  metallica") == "M"
    assert section_of("Édith Piaf") == "E", "an accented letter files under the letter"
    assert section_of("2Pac") == "#"
    assert section_of("(Hed) P.E.") == "#"
    assert section_of("") is None
    assert section_of(None) is None


def test_the_index_is_the_first_position_of_each_section():
    names = ["10cc", "2Pac", "ABBA", "a-ha", "Beck", None, "", "Muse", "Mogwai", "!!!"]
    assert letter_index(names) == {"#": 0, "A": 2, "B": 4, "M": 7}


SHELF = [
    ("Quarterflash Test", "Quiet Letters"),
    ("quiet riot test", "quite another"),
    ("Xavier Test", "Xylophone Letters"),
    ("Zebra Test", "Zenith Letters"),
    ("99 Test", "99 Letters"),
]


@pytest.fixture(scope="module")
def shelf(client, db_session_factory):
    from app.models.track import Track
    from app.models.track_artist import TrackArtist

    _admin(client)
    ids = [
        _make_track(db_session_factory, f"/lib/letters-{index}.flac", title=f"Letter {index}", artist=artist, album=album)
        for index, (artist, album) in enumerate(SHELF)
    ]
    # The artist list is read from each track's performers, which a scan writes.
    db = db_session_factory()
    try:
        for track_id, (artist, _album) in zip(ids, SHELF):
            db.add(TrackArtist(track_id=track_id, artist_name=artist, position=0))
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


def _agrees(listed, answer):
    """Every position given is where that section first appears in the list."""
    names = [item["name"] for item in listed]
    assert answer["total"] == len(names)
    assert answer["letters"] == letter_index(names)
    for section, position in answer["letters"].items():
        assert section_of(names[position]) == section
        assert all(section_of(name) != section for name in names[:position])


def test_album_letters_are_positions_in_the_album_list(client, shelf):
    answer = client.get("/api/mobile/albums/letters")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    _agrees(client.get("/api/mobile/albums").json(), body)
    assert {"Q", "X", "Z", "#"} <= set(body["letters"])

    # And the position is one a page can be asked for.
    page = client.get("/api/mobile/albums", params={"limit": 1, "offset": body["letters"]["X"]}).json()
    assert page["items"][0]["name"] == "Xylophone Letters"


def test_artist_letters_are_positions_in_the_artist_list(client, shelf):
    answer = client.get("/api/mobile/artists/letters")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    _agrees(client.get("/api/mobile/artists").json(), body)

    page = client.get("/api/mobile/artists", params={"limit": 1, "offset": body["letters"]["Z"]}).json()
    assert page["items"][0]["name"] == "Zebra Test"


def test_the_letters_route_is_not_mistaken_for_an_album_or_an_artist(client, shelf):
    # "letters" is also a perfectly good name for a record.
    tracks = client.get("/api/mobile/albums/letters/tracks")
    assert tracks.status_code in (200, 404)
    assert isinstance(client.get("/api/mobile/albums/letters").json().get("letters"), dict)
    assert isinstance(client.get("/api/mobile/artists/letters").json().get("letters"), dict)


def test_the_letters_need_a_signed_in_person(client):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as stranger:
        assert stranger.get("/api/mobile/albums/letters").status_code == 401
        assert stranger.get("/api/mobile/artists/letters").status_code == 401
