"""Radio does not play a song twice in two days, while it has others.

A track radio has played is kept off radio for two days: on the station
that played it and on the listener's other stations, because someone who
starts three stations in an evening is one person hearing one evening of
music. It comes back sooner only when the station has nothing else that
belongs on it, and then what played longest ago comes back first.

The library here is one big genre (thirty artists, five tracks each) and a
corner in a genre of its own (six artists, five each).
"""

from datetime import datetime, timedelta

import pytest

from app.services import radio
from tests.test_for_you_rules import _user_id
from tests.test_pass_p import _admin, _make_track
from tests.test_radio import _invalidate, _next, _station
from tests.test_track_numbers_and_dismissals import _credit

GENRE = "HoldGenre"
CORNER = "HoldCornerGenre"


@pytest.fixture(scope="module")
def hold_library(client, db_session_factory):
    _admin(client)
    wide, corner = [], []
    for i in range(150):
        artist = f"Hold Act {i % 30:02d}"
        track_id = _make_track(db_session_factory, f"/lib/hold-w-{i}.flac", title=f"Hold {i:03d}", artist=artist, album=f"Hold Album {i % 30:02d}")
        _credit(db_session_factory, [track_id], artist, genre=GENRE)
        wide.append(track_id)
    for i in range(30):
        artist = f"Corner Act {i % 6}"
        track_id = _make_track(db_session_factory, f"/lib/hold-c-{i}.flac", title=f"Corner {i:02d}", artist=artist, album=f"Corner Album {i % 6}")
        _credit(db_session_factory, [track_id], artist, genre=CORNER)
        corner.append(track_id)
    _invalidate()

    yield {"user_id": _user_id(db_session_factory), "wide": wide, "corner": corner}

    from app.models.track import Track
    from app.models.track_artist import TrackArtist
    from app.models.track_genre import TrackGenre

    ids = wide + corner
    db = db_session_factory()
    try:
        for model in (TrackArtist, TrackGenre):
            db.query(model).filter(model.track_id.in_(ids)).delete(synchronize_session=False)
        db.query(Track).filter(Track.id.in_(ids)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()
    _invalidate()


@pytest.fixture(autouse=True)
def no_stations(db_session_factory):
    """Each test starts with nothing played: stations, their memory and their lineups are the thing under test."""
    yield
    from app.models.radio_station import RadioStation, RadioStationFeedback, RadioStationPlay

    db = db_session_factory()
    try:
        for model in (RadioStationPlay, RadioStationFeedback, RadioStation):
            db.query(model).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def _ids(answer):
    return [track["id"] for track in answer["tracks"]]


def _played(client, station_id, track_ids):
    response = client.post(f"/api/radio/stations/{station_id}/played", json={"track_ids": list(track_ids)})
    assert response.status_code == 200, response.text


def _age(db_session_factory, track_ids, hours):
    """Say these were played `hours` ago, on whichever station played them."""
    from app.models.radio_station import RadioStationPlay

    db = db_session_factory()
    try:
        db.query(RadioStationPlay).filter(RadioStationPlay.track_id.in_(list(track_ids))).update(
            {RadioStationPlay.played_at: datetime.utcnow() - timedelta(hours=hours)}, synchronize_session=False
        )
        db.commit()
    finally:
        db.close()


def test_a_long_session_on_one_station_never_plays_a_song_twice(client, hold_library):
    """Five batches back to back, every track played: a hundred songs, each
    once. A batch that came up short used to let back everything but the
    last fifty, ahead of the genre's other hundred tracks."""
    station = _station(client, seed_type="track", seed_track_id=hold_library["wide"][0])
    heard = []
    for _ in range(5):
        batch = _ids(_next(client, station["id"], exclude_track_ids=",".join(map(str, heard[-40:]))))
        assert len(batch) == 20
        assert not set(batch) & set(heard), "a song came round again while the genre had others"
        _played(client, station["id"], batch)
        heard += batch
    assert len(set(heard)) == 100


def test_what_one_station_played_stays_off_the_listeners_other_stations(client, hold_library):
    first = _station(client, seed_type="track", seed_track_id=hold_library["wide"][0])
    heard = _ids(_next(client, first["id"]))
    _played(client, first["id"], heard)

    # A different seed in the same genre: left alone it would reach for much the same songs.
    seed = next(track_id for track_id in hold_library["wide"] if track_id not in heard)
    second = _station(client, seed_type="track", seed_track_id=seed)
    batch = _ids(_next(client, second["id"]))
    assert len(batch) == 20
    assert batch[0] == seed
    assert not set(batch) & set(heard)


def test_a_seed_another_station_played_still_opens_its_own_station(client, hold_library):
    first = _station(client, seed_type="track", seed_track_id=hold_library["wide"][0])
    heard = _ids(_next(client, first["id"]))
    _played(client, first["id"], heard)

    # The listener asks for the radio of a song they have just heard: it plays first, as asked.
    second = _station(client, seed_type="track", seed_track_id=heard[5])
    batch = _ids(_next(client, second["id"]))
    assert batch[0] == heard[5]
    assert not set(batch[1:]) & set(heard)


def test_an_artists_station_opens_with_the_artist_even_when_all_of_them_just_played(client, hold_library):
    artist_tracks = hold_library["wide"][0:150:30]  # Hold Act 00's five
    other = _station(client, seed_type="track", seed_track_id=hold_library["wide"][1])
    _played(client, other["id"], artist_tracks)

    station = _station(client, seed_type="artist", seed_artist="Hold Act 00")
    batch = _ids(_next(client, station["id"]))
    assert batch[0] in artist_tracks, "the listener asked for this artist"
    assert not set(batch[1:]) & set(artist_tracks)


def test_another_listeners_radio_holds_nothing_of_mine(client, db_session_factory, hold_library):
    from app.models.radio_station import RadioStation, RadioStationPlay

    db = db_session_factory()
    try:
        theirs = RadioStation(user_id=hold_library["user_id"] + 999, seed_type="track", seed_track_id=hold_library["wide"][3], seed_key="track:x", name="Theirs")
        db.add(theirs)
        db.flush()
        for track_id in hold_library["wide"][:40]:
            db.add(RadioStationPlay(station_id=theirs.id, track_id=track_id, played_at=datetime.utcnow()))
        db.commit()
        assert radio.held_track_ids(db, hold_library["user_id"]) == set()
        assert len(radio.held_track_ids(db, hold_library["user_id"] + 999)) == 40
    finally:
        db.close()


def test_the_hold_is_two_days(client, db_session_factory, hold_library):
    station = _station(client, seed_type="track", seed_track_id=hold_library["wide"][0])
    heard = _ids(_next(client, station["id"]))
    _played(client, station["id"], heard)

    db = db_session_factory()
    try:
        assert radio.held_track_ids(db, hold_library["user_id"]) == set(heard)
        _age(db_session_factory, heard[:10], 47)
        assert radio.held_track_ids(db, hold_library["user_id"]) == set(heard)
        _age(db_session_factory, heard[:10], 49)
        assert radio.held_track_ids(db, hold_library["user_id"]) == set(heard[10:])
    finally:
        db.close()


def test_a_day_of_radio_is_all_remembered(client, db_session_factory, hold_library):
    """The memory used to be the newest 200 plays and no more. A long day
    on one station is more than that, and every one of them is held."""
    from app.models.radio_station import RadioStation, RadioStationPlay

    station = _station(client, seed_type="track", seed_track_id=hold_library["wide"][0])
    everything = hold_library["wide"] + hold_library["corner"]
    db = db_session_factory()
    try:
        row = db.query(RadioStation).filter(RadioStation.id == station["id"]).one()
        # 150 played three days ago, then 30 more today: 180, under the 200.
        radio.record_plays(db, row, everything[:150])
        _age(db_session_factory, everything[:150], 72)
        radio.record_plays(db, row, everything[150:])
        assert db.query(RadioStationPlay).filter_by(station_id=row.id).count() == 180
        # Now a long day: 150 again, and 100 of them twice over.
        radio.record_plays(db, row, everything[:150])
        assert db.query(RadioStationPlay).filter_by(station_id=row.id).count() == 180
        assert len(radio.held_track_ids(db, hold_library["user_id"])) == 180
    finally:
        db.close()


def test_plays_older_than_the_hold_are_trimmed_to_the_memory(client, db_session_factory, hold_library, monkeypatch):
    from app.models.radio_station import RadioStation, RadioStationPlay

    monkeypatch.setattr(radio, "MEMORY", 20)
    station = _station(client, seed_type="track", seed_track_id=hold_library["wide"][0])
    db = db_session_factory()
    try:
        row = db.query(RadioStation).filter(RadioStation.id == station["id"]).one()
        radio.record_plays(db, row, hold_library["wide"][:60])
        # All within the hold: all kept, though the memory is twenty.
        assert db.query(RadioStationPlay).filter_by(station_id=row.id).count() == 60
        _age(db_session_factory, hold_library["wide"][:60], 72)
        radio.record_plays(db, row, hold_library["wide"][60:65])
        # The five new ones, and the newest fifteen of the old to make twenty.
        assert db.query(RadioStationPlay).filter_by(station_id=row.id).count() == 20
    finally:
        db.close()


def test_when_nothing_else_belongs_what_played_longest_ago_comes_back_first(client, db_session_factory, hold_library):
    """The corner is thirty tracks. Another station of the listener's played
    ten of them yesterday morning and ten more half an hour ago. This
    station takes the ten nobody has played, then yesterday's, and leaves
    the last hour's alone: there is still the rest of the library before
    those."""
    corner = hold_library["corner"]
    seed, fresh, yesterday, just_now = corner[0], corner[1:10], corner[10:20], corner[20:30]

    other = _station(client, seed_type="track", seed_track_id=hold_library["wide"][0])
    _played(client, other["id"], yesterday)
    _age(db_session_factory, yesterday, 30)
    _played(client, other["id"], just_now)
    _age(db_session_factory, just_now, 0.5)

    station = _station(client, seed_type="track", seed_track_id=seed)
    answer = _next(client, station["id"])
    batch = _ids(answer)
    reasons = {track["id"]: track["reason"] for track in answer["tracks"]}
    assert len(batch) == 20
    assert batch[0] == seed
    assert set(fresh) <= set(batch), "what nobody has played comes before anything that has"
    back = set(batch) & set(yesterday)
    assert back, "with nothing else in the corner, yesterday's come back"
    assert not set(batch) & set(just_now), "the last hour's stay out while anything else will do"
    assert all(reasons[track_id].startswith("Back around to") for track_id in back)
    assert answer["thin"] is True and answer["reach"] in ("again", "artist", "listener", "library")


def test_a_song_comes_back_before_the_station_plays_something_that_does_not_belong(client, db_session_factory, hold_library):
    corner = hold_library["corner"]
    seed, others = corner[0], corner[1:]
    other = _station(client, seed_type="track", seed_track_id=hold_library["wide"][0])
    _played(client, other["id"], others)
    _age(db_session_factory, others, 30)

    station = _station(client, seed_type="track", seed_track_id=seed)
    answer = _next(client, station["id"])
    batch = _ids(answer)
    reasons = {track["id"]: track["reason"] for track in answer["tracks"]}
    # Twenty-nine corner tracks, all played yesterday. They come back, as far as
    # the caps on artists let a batch be six artists; the wide genre's unplayed
    # hundreds only make up what is left.
    assert batch[0] == seed
    back = set(batch) & set(others)
    assert len(back) >= 10
    assert all(reasons[track_id].startswith("Back around to") for track_id in back)
    assert answer["thin"] is True


def test_coming_back_to_a_station_carries_on_with_what_has_not_played(client, hold_library):
    station = _station(client, seed_type="track", seed_track_id=hold_library["wide"][0])
    first = _ids(_next(client, station["id"]))
    _played(client, station["id"], first[:5])

    # Whole, for a client reading the reasons for a queue it already has: from the track the listener got to.
    whole = _ids(client.get(f"/api/radio/stations/{station['id']}/lineup").json())
    assert whole == first[4:]

    # For a client about to start the station: the fifth has been heard too.
    unplayed = client.get(f"/api/radio/stations/{station['id']}/lineup", params={"unplayed": 1}).json()
    assert _ids(unplayed) == first[5:]
    assert unplayed["resumable"] is True

    # Another station plays three of what was left: they are gone from it as well.
    other = _station(client, seed_type="track", seed_track_id=hold_library["wide"][1])
    _played(client, other["id"], first[7:10])
    unplayed = client.get(f"/api/radio/stations/{station['id']}/lineup", params={"unplayed": 1}).json()
    assert _ids(unplayed) == first[5:7] + first[10:]

    # Everything left has played: nothing to carry on with, and the client asks for a fresh batch.
    _played(client, other["id"], first)
    unplayed = client.get(f"/api/radio/stations/{station['id']}/lineup", params={"unplayed": 1}).json()
    assert unplayed["tracks"] == [] and unplayed["resumable"] is False
