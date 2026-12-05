"""Music data: genres, similar artists and similar tracks from ListenBrainz
and MusicBrainz, with the service itself replaced by canned answers."""

from datetime import datetime, timedelta

import pytest

from tests.test_pass_p import _make_track
from tests.conftest import SETUP_TOKEN

PREFIX = "/music-data/"


@pytest.fixture()
def admin(client):
    client.post("/api/auth/setup-admin", json={"setup_token": SETUP_TOKEN, "username": "admin", "password": "test-password-1"})
    assert client.post("/api/auth/login", json={"username": "admin", "password": "test-password-1"}).status_code == 200
    return client


@pytest.fixture(autouse=True)
def _tidy(client, db_session_factory):
    # `client` first: the app's startup creates the tables this module writes to.
    yield
    from app.models.music_similarity import ArtistLookup, ArtistSimilarity, TrackSimilarity
    from app.models.track import Track
    from app.models.track_artist import TrackArtist
    from app.models.track_genre import TrackGenre

    db = db_session_factory()
    try:
        ids = [row.id for row in db.query(Track.id).filter(Track.file_path.like(f"{PREFIX}%"))]
        if ids:
            db.query(TrackSimilarity).filter(TrackSimilarity.source_track_id.in_(ids) | TrackSimilarity.similar_track_id.in_(ids)).delete(synchronize_session=False)
            db.query(TrackGenre).filter(TrackGenre.track_id.in_(ids)).delete(synchronize_session=False)
            db.query(TrackArtist).filter(TrackArtist.track_id.in_(ids)).delete(synchronize_session=False)
            db.query(Track).filter(Track.id.in_(ids)).delete(synchronize_session=False)
        db.query(ArtistSimilarity).filter(ArtistSimilarity.source_artist_key.like("md %")).delete(synchronize_session=False)
        db.query(ArtistLookup).filter(ArtistLookup.artist_key.like("md %")).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def _tag(name, count, genre=True):
    return {"tag": name, "count": count, "genre": genre}


def _genre_rows(db_session_factory, track_id):
    from app.models.track_genre import TrackGenre

    db = db_session_factory()
    try:
        return {row.genre: (row.source, row.weight) for row in db.query(TrackGenre).filter(TrackGenre.track_id == track_id)}
    finally:
        db.close()


def _ok(data):
    from app.services.listenbrainz import Result

    return Result(True, data=data)


# ----------------------------------------------------------------- the genres


def test_a_songs_own_genres_come_first_and_the_artists_only_when_thin():
    from app.services.music_data import genres_from_tags

    rich = genres_from_tags(
        {
            "recording": [_tag("thrash metal", 4), _tag("seen live", 9, genre=False)],
            "release_group": [_tag("heavy metal", 6), _tag("thrash metal", 3), _tag("speed metal", 2)],
            "artist": [_tag("rock", 20), _tag("hard rock", 10)],
        }
    )
    names = [name for name, _weight in rich]
    assert names[0] == "Thrash Metal"  # the song's own tag, full weight
    assert set(names) == {"Thrash Metal", "Heavy Metal", "Speed Metal"}  # three specific: the artist's are not needed
    assert "Seen Live" not in names  # not a genre in MusicBrainz's list
    assert dict(rich)["Thrash Metal"] == 100 and dict(rich)["Heavy Metal"] == 90

    thin = genres_from_tags({"recording": [], "release_group": [_tag("country", 2)], "artist": [_tag("outlaw country", 5), _tag("country", 9)]})
    assert [name for name, _weight in thin] == ["Country", "Outlaw Country"]
    assert dict(thin)["Country"] == 90  # the album's vote outranks the artist's

    assert genres_from_tags({"recording": [_tag("rock", 0)], "release_group": [], "artist": []}) == []


def test_fetched_genres_replace_earlier_fetched_ones_and_leave_the_files_and_hand_set_ones(client, db_session_factory, monkeypatch):
    from app.db_migrations import RETIRED_SOURCE
    from app.models.music_similarity import ArtistLookup
    from app.models.track import Track
    from app.models.track_artist import TrackArtist
    from app.models.track_genre import TrackGenre
    from app.services import music_data

    plain = _make_track(db_session_factory, f"{PREFIX}plain.mp3", title="Plain", artist="MD Alpha", musicbrainz_recording_id="md-rec-1", raw_genre="Rock", genre="Rock")
    hand = _make_track(db_session_factory, f"{PREFIX}hand.mp3", title="Hand", artist="MD Alpha", musicbrainz_recording_id="md-rec-2", genres_set_by="admin")
    unknown = _make_track(db_session_factory, f"{PREFIX}unknown.mp3", title="Unknown", artist="MD Beta", musicbrainz_recording_id="md-rec-4")
    alias_a = _make_track(db_session_factory, f"{PREFIX}alias-a.mp3", title="Alias A", artist="MD Gamma", musicbrainz_recording_id="md-rec-5")
    alias_b = _make_track(db_session_factory, f"{PREFIX}alias-b.mp3", title="Alias B", artist="MD Gamma", musicbrainz_recording_id="md-rec-6")
    db = db_session_factory()
    db.add_all(
        [
            TrackGenre(track_id=plain, genre="Rock", source="file"),
            TrackGenre(track_id=plain, genre="Carried Over", source=RETIRED_SOURCE, weight=40),
            TrackGenre(track_id=plain, genre="Last Time", source="musicbrainz", weight=70),
            TrackGenre(track_id=hand, genre="Country", source="admin"),
        ]
        + [TrackArtist(track_id=track_id, artist_name=name, position=0) for track_id, name in ((plain, "MD Alpha"), (hand, "MD Alpha"), (alias_a, "MD Gamma"), (alias_b, "MD Gamma"))]
    )
    db.commit()
    db.close()

    metal = {"recording": [_tag("thrash metal", 3)], "release_group": [_tag("heavy metal", 2), _tag("rock", 1)], "artist": []}
    answers = {
        "md-rec-1": {"artists": [{"mbid": "md-art-alpha", "name": "MD Alpha"}], "tags": metal},
        "md-rec-2": {"artists": [{"mbid": "md-art-alpha", "name": "MD Alpha"}], "tags": metal},
        # md-rec-4: the catalogue does not know this recording
        "md-rec-5": {"artists": [{"mbid": "md-art-gamma", "name": "Gamma, the MD"}], "tags": {}},
        "md-rec-6": {"artists": [{"mbid": "md-art-gamma", "name": "Gamma, the MD"}], "tags": {}},
    }
    monkeypatch.setattr(music_data.listenbrainz, "recording_metadata", lambda mbids: _ok({m: answers[m] for m in mbids if m in answers}))
    monkeypatch.setattr(music_data.listenbrainz, "recording_popularity", lambda mbids: _ok({"md-rec-1": 5000}))

    db = db_session_factory()
    try:
        summary = music_data.refresh_genres(db)
    finally:
        db.close()
    assert summary["stopped"] is None and summary["tracks_given_genres"] >= 1

    # The carried-over row and last time's fetch are replaced; the file's stays.
    assert _genre_rows(db_session_factory, plain) == {"Rock": ("file", None), "Thrash Metal": ("musicbrainz", 100), "Heavy Metal": ("musicbrainz", 90)}
    # Hand-set: untouched.
    assert _genre_rows(db_session_factory, hand) == {"Country": ("admin", None)}

    db = db_session_factory()
    try:
        tracks = {t.id: t for t in db.query(Track).filter(Track.id.in_([plain, hand, unknown]))}
        assert all(t.music_data_checked_at is not None for t in tracks.values())  # asked, known or not
        assert tracks[plain].listen_count == 5000 and tracks[unknown].listen_count is None
        # A matching name identifies the artist at once; a differing name on
        # a one-artist track needs two tracks to agree.
        assert db.get(ArtistLookup, "md alpha").mbid == "md-art-alpha"
        assert db.get(ArtistLookup, "md gamma").mbid == "md-art-gamma"
        assert db.get(ArtistLookup, "md beta") is None
    finally:
        db.close()

    # Asked recently: not asked again.
    asked: list = []
    monkeypatch.setattr(music_data.listenbrainz, "recording_metadata", lambda mbids: (asked.extend(mbids), _ok({}))[1])
    db = db_session_factory()
    try:
        music_data.refresh_genres(db)
    finally:
        db.close()
    assert not [m for m in asked if m.startswith("md-rec-")]


def test_an_edit_marks_the_genres_as_set_by_hand(admin, db_session_factory):
    from app.models.track import Track
    from app.models.track_genre import TrackGenre

    track_id = _make_track(db_session_factory, f"{PREFIX}edit.mp3", title="Edit", artist="Hand", album="Kept")
    db = db_session_factory()
    db.add(TrackGenre(track_id=track_id, genre="Pop", source="musicbrainz", weight=80))
    db.commit()
    db.close()

    response = admin.patch(f"/api/tracks/{track_id}", json={"title": "Edit", "artist": "Hand", "album": "Kept", "genres": ["Rock", "Hard Rock"]})
    assert response.status_code == 200, response.text
    assert _genre_rows(db_session_factory, track_id) == {"Rock": ("admin", None), "Hard Rock": ("admin", None)}
    db = db_session_factory()
    try:
        track = db.get(Track, track_id)
        assert track.genres_set_by == "admin" and track.genre == "Rock"
    finally:
        db.close()

    # An edit that leaves the genres out does not claim them.
    other_id = _make_track(db_session_factory, f"{PREFIX}title-only.mp3", title="Old", artist="Hand")
    assert admin.patch(f"/api/tracks/{other_id}", json={"title": "New", "artist": "Hand"}).status_code == 200
    db = db_session_factory()
    try:
        assert db.get(Track, other_id).genres_set_by is None
    finally:
        db.close()


# --------------------------------------------------------------- the artists


def test_an_artists_neighbours_replace_what_was_there_and_an_empty_answer_does_not(client, db_session_factory, monkeypatch):
    from app.models.music_similarity import ArtistLookup, ArtistSimilarity
    from app.services import music_data

    db = db_session_factory()
    db.add_all(
        [
            ArtistLookup(artist_key="md one", artist_name="MD One", mbid="md-a-1"),
            ArtistLookup(artist_key="md two", artist_name="MD Two", mbid="md-a-2"),
            ArtistLookup(artist_key="md fresh", artist_name="MD Fresh", mbid="md-a-3", similar_checked_at=datetime.utcnow()),
            ArtistSimilarity(source_artist_key="md one", source_artist_name="MD One", similar_artist_key="md stale", similar_artist_name="MD Stale", match_score=0.9, source="carried"),
            ArtistSimilarity(source_artist_key="md two", source_artist_name="MD Two", similar_artist_key="md kept", similar_artist_name="MD Kept", match_score=0.8, source="carried"),
        ]
    )
    db.commit()
    db.close()

    asked: list[str] = []

    def fake(mbid):
        asked.append(mbid)
        if mbid == "md-a-1":
            return _ok([{"mbid": "n1", "name": "MD Near", "score": 1.0}, {"mbid": "n2", "name": "MD Far", "score": 0.2}, {"mbid": "md-a-1", "name": "MD One", "score": 0.1}])
        return _ok([])

    monkeypatch.setattr(music_data.listenbrainz, "similar_artists", fake)
    db = db_session_factory()
    try:
        summary = music_data.refresh_similar_artists(db)
        rows = {(r.source_artist_key, r.similar_artist_key): (r.source, r.match_score) for r in db.query(ArtistSimilarity).filter(ArtistSimilarity.source_artist_key.like("md %"))}
        lookups = {r.artist_key: r for r in db.query(ArtistLookup).filter(ArtistLookup.artist_key.like("md %"))}
        assert "md-a-3" not in asked  # asked recently
        assert rows == {
            ("md one", "md near"): ("listenbrainz", 1.0),
            ("md one", "md far"): ("listenbrainz", 0.2),
            ("md two", "md kept"): ("carried", 0.8),  # nothing came back: what was there stays
        }
        assert lookups["md one"].similar_count == 2 and lookups["md two"].similar_count == 0
        assert lookups["md one"].similar_checked_at and lookups["md two"].similar_checked_at
        assert summary["artists_asked"] >= 2 and summary["artists_with_neighbours"] >= 1
    finally:
        db.close()


# ---------------------------------------------------------------- the tracks


def test_similar_tracks_are_matched_to_the_library_by_id_or_by_name(client, db_session_factory, monkeypatch):
    from app.models.music_similarity import TrackSimilarity
    from app.models.track import Track
    from app.services import music_data

    seed = _make_track(db_session_factory, f"{PREFIX}seed.mp3", title="Seed", artist="MD Seed", musicbrainz_recording_id="md-s-1", listen_count=9000)
    by_id = _make_track(db_session_factory, f"{PREFIX}by-id.mp3", title="By Id", artist="MD Other", musicbrainz_recording_id="md-s-2")
    by_name = _make_track(db_session_factory, f"{PREFIX}by-name.mp3", title="By Name", artist="MD Other", musicbrainz_recording_id="md-s-3")
    quiet = _make_track(db_session_factory, f"{PREFIX}quiet.mp3", title="Quiet", artist="MD Seed", musicbrainz_recording_id="md-s-4", listen_count=3)
    asked: list[str] = []

    def fake(mbids):
        asked.extend(mbids)
        return _ok(
            {
                "md-s-1": [
                    {"mbid": "md-s-2", "name": "By Id (single version)", "artist": "MD Other", "score": 1.0},
                    {"mbid": "another-version-of-it", "name": "By Name", "artist": "MD Other", "score": 0.5},
                    {"mbid": "not-in-the-library", "name": "Elsewhere", "artist": "Nobody", "score": 0.4},
                ]
            }
        )

    monkeypatch.setattr(music_data.listenbrainz, "similar_recordings", fake)
    db = db_session_factory()
    try:
        summary = music_data.refresh_similar_tracks(db)
        pairs = {r.similar_track_id: (r.match_score, r.source) for r in db.query(TrackSimilarity).filter(TrackSimilarity.source_track_id == seed)}
        assert pairs == {by_id: (1.0, "listenbrainz"), by_name: (0.5, "listenbrainz")}
        assert "md-s-4" not in asked  # too few plays counted for the catalogue to have anything
        assert db.get(Track, seed).similar_checked_at is not None and db.get(Track, quiet).similar_checked_at is None
        assert summary["tracks_with_neighbours"] >= 1
    finally:
        db.close()


def test_a_request_for_similar_tracks_never_mixes_one_family_or_one_artist():
    from app.services.music_data import mixed_batches

    pending = [
        (1, "r1", "Rock", "A"), (2, "r2", "Hard Rock", "B"), (3, "r3", "Hip-Hop", "C"), (4, "r4", "Country", "D"),
        (5, "r5", "Rock", "A"), (6, "r6", "Pop", "C"), (7, "r7", None, "E"), (8, "r8", None, "E"),
    ]
    batches = mixed_batches(pending, 5)
    asked = [track_id for batch in batches for track_id, _mbid in batch]
    assert sorted(asked) == [1, 2, 3, 4, 5, 6, 7, 8]  # every track is asked, once
    family_of = {1: "rock", 2: "rock", 5: "rock", 3: "hip-hop", 4: "country", 6: "pop", 7: "e", 8: "e"}
    artist_of = {1: "A", 5: "A", 2: "B", 3: "C", 6: "C", 4: "D", 7: "E", 8: "E"}
    for batch in batches:
        ids = [track_id for track_id, _mbid in batch]
        assert len(ids) <= 5
        assert len({family_of[i] for i in ids}) == len(ids)  # one per family
        assert len({artist_of[i] for i in ids}) == len(ids)  # one per artist
    assert asked.index(1) < asked.index(2) < asked.index(5)  # most-played first within a family
    assert mixed_batches([], 5) == []


# ------------------------------------------------------------ the client itself


class _Response:
    def __init__(self, payload, status=200, headers=None):
        self._payload, self.status_code, self.headers = payload, status, headers or {}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


@pytest.fixture()
def lb(monkeypatch):
    from app.services import listenbrainz

    monkeypatch.setattr(listenbrainz, "MIN_REQUEST_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(listenbrainz.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(listenbrainz, "_next_allowed_at", 0.0)
    return listenbrainz


def test_the_client_reads_tags_artists_and_plays(lb, monkeypatch):
    sent = []

    def fake(method, url, json=None, params=None, timeout=None):
        sent.append((method, url, json))
        if url.endswith("/metadata/recording/"):
            return _Response(
                {
                    "r1": {
                        "artist": {"artists": [{"artist_mbid": "a1", "name": "Somebody"}]},
                        "tag": {
                            "recording": [{"tag": "trip hop", "count": 3, "genre_mbid": "g1"}],
                            "release_group": [{"tag": "favourites", "count": 2}],
                            "artist": [{"tag": "electronic", "count": 7, "genre_mbid": "g2", "artist_mbid": "a1"}],
                        },
                    }
                }
            )
        return _Response([{"recording_mbid": "r1", "total_listen_count": 1234}, {"recording_mbid": "r2", "total_listen_count": None}])

    monkeypatch.setattr(lb._session, "request", fake)
    meta = lb.recording_metadata(["r1", "r1", "", "r2"])
    assert meta.ok and sent[0][2]["recording_mbids"] == ["r1", "r2"]  # cleaned and de-duplicated
    assert meta.data["r1"]["artists"] == [{"mbid": "a1", "name": "Somebody"}]
    assert meta.data["r1"]["tags"]["recording"] == [{"tag": "trip hop", "count": 3, "genre": True}]
    assert meta.data["r1"]["tags"]["release_group"] == [{"tag": "favourites", "count": 2, "genre": False}]
    assert lb.recording_popularity(["r1", "r2"]).data == {"r1": 1234}


def test_similar_artists_are_scored_within_the_list_and_fall_back_when_the_dataset_is_away(lb, monkeypatch):
    def labs(method, url, json=None, params=None, timeout=None):
        return _Response([
            {"artist_mbid": "seed", "name": "Seed", "score": 99999},
            {"artist_mbid": "far", "name": "Far", "score": 100},
            {"artist_mbid": "near", "name": "Near", "score": 10000},
        ])

    monkeypatch.setattr(lb._session, "request", labs)
    result = lb.similar_artists("seed")
    assert [(row["name"], row["score"]) for row in result.data] == [("Near", 1.0), ("Far", 0.1)]

    def labs_gone(method, url, json=None, params=None, timeout=None):
        if "labs" in url:
            return _Response({}, status=404)
        return _Response({"x1": [{"similar_artist_name": "Fallback One"}], "seed": [{"similar_artist_name": "Seed"}]})

    monkeypatch.setattr(lb._session, "request", labs_gone)
    assert lb.similar_artists("seed").data == [{"mbid": "x1", "name": "Fallback One", "score": 0.6}]


def test_similar_recordings_are_grouped_by_their_seed(lb, monkeypatch):
    rows = [
        {"reference_mbid": "s1", "recording_mbid": "x", "recording_name": "X", "artist_credit_name": "A", "score": 4},
        {"reference_mbid": "s1", "recording_mbid": "y", "recording_name": "Y", "artist_credit_name": "B", "score": 16},
        {"reference_mbid": "s2", "recording_mbid": "z", "recording_name": "Z", "artist_credit_name": "C", "score": 8},
        {"reference_mbid": "s2", "recording_mbid": "s2", "recording_name": "Self", "artist_credit_name": "C", "score": 80},
    ]
    monkeypatch.setattr(lb._session, "request", lambda *a, **k: _Response(rows))
    data = lb.similar_recordings(["s1", "s2"]).data
    assert data["s1"] == [{"mbid": "y", "name": "Y", "score": 1.0, "artist": "B"}, {"mbid": "x", "name": "X", "score": 0.5, "artist": "A"}]
    assert [row["mbid"] for row in data["s2"]] == ["z"]


def test_the_client_backs_off_when_asked_to_and_never_raises(lb, monkeypatch):
    import requests

    calls = []
    monkeypatch.setattr(lb._session, "request", lambda *a, **k: (calls.append(1), _Response({}, status=429, headers={"X-RateLimit-Reset-In": "2"}))[1])
    result = lb.recording_popularity(["r1"])
    assert not result.ok and result.rate_limited and len(calls) == lb.RATE_LIMIT_RETRIES + 1

    def broken(*a, **k):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(lb._session, "request", broken)
    result = lb.recording_metadata(["r1"])
    assert not result.ok and not result.rate_limited and result.error.startswith("network")
    monkeypatch.setattr(lb._session, "request", lambda *a, **k: _Response({}, status=503))
    assert lb.similar_recordings(["r1"]).error == "server: 503"


# ------------------------------------------------------- settings and routes


def test_the_job_is_on_by_default_and_the_card_can_read_and_switch_it(admin, monkeypatch):
    from app.services import music_data

    body = admin.get("/api/settings").json()
    assert body["music_data_enabled"] is True and body["music_data_time"] == "02:00"

    status = admin.get("/api/music-data/status")
    assert status.status_code == 200
    payload = status.json()
    assert payload["job"]["enabled"] is True and payload["job"]["is_running"] is False
    assert {"tracks", "tracks_with_id", "tracks_asked", "artists_identified", "tracks_with_similar_tracks"} <= set(payload)

    # The answer to "start" already says running: the card must not flicker
    # back to "Fetch now" while the thread takes its first turn.
    ran = []
    monkeypatch.setattr(music_data, "_work", lambda budget: ran.append(budget))
    begun = admin.post("/api/music-data/run")
    assert begun.status_code == 202 and begun.json()["started"] is True and begun.json()["is_running"] is True
    music_data._thread.join(timeout=5)
    assert ran
    music_data._set(is_running=False)

    # An older client's save leaves the switch out, and must not turn it off.
    kept = {key: body[key] for key in ("cleanup_enabled", "cleanup_time", "scan_enabled", "scan_time")}
    assert admin.put("/api/settings", json=kept).json()["music_data_enabled"] is True
    off = admin.put("/api/settings", json={**kept, "music_data_enabled": False, "music_data_time": "01:30"}).json()
    assert off["music_data_enabled"] is False and off["music_data_time"] == "01:30"
    assert admin.post("/api/music-data/run").status_code == 409
    assert admin.put("/api/settings", json={**kept, "music_data_enabled": True, "music_data_time": ""}).json()["music_data_time"] == "02:00"

    health = admin.get("/api/health").json()
    assert health["api_version"] >= 19 and "music-data" in health["capabilities"]
    assert health["build"] == "dev"  # outside an image; an image reports its commit


def _old_shape(connection):
    """Give the database what an install from before the change has."""
    from sqlalchemy import text

    for statement in (
        "ALTER TABLE tracks ADD COLUMN lastfm_tags_enriched BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE tracks ADD COLUMN lastfm_checked_at TIMESTAMP",
        "ALTER TABLE app_settings ADD COLUMN lastfm_enrichment_enabled BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE app_settings ADD COLUMN lastfm_enrichment_time VARCHAR",
        "ALTER TABLE app_settings ADD COLUMN lastfm_api_key VARCHAR",
        "ALTER TABLE app_settings ADD COLUMN lastfm_api_secret VARCHAR",
        "ALTER TABLE app_settings ADD COLUMN lastfm_username VARCHAR",
        "ALTER TABLE app_settings ADD COLUMN lastfm_session_key VARCHAR",
        "CREATE TABLE artist_lastfm_similarity (id INTEGER PRIMARY KEY, source_artist_name VARCHAR NOT NULL, source_artist_key VARCHAR NOT NULL, "
        "similar_artist_name VARCHAR NOT NULL, similar_artist_key VARCHAR NOT NULL, match_score FLOAT, source_mbid VARCHAR, similar_mbid VARCHAR)",
        "CREATE TABLE track_lastfm_similarity (id INTEGER PRIMARY KEY, source_track_id INTEGER NOT NULL REFERENCES tracks (id), "
        "similar_track_id INTEGER REFERENCES tracks (id), similar_track_key VARCHAR NOT NULL, match_score FLOAT)",
        "CREATE TABLE artist_lastfm_checks (artist_key VARCHAR PRIMARY KEY, artist_name VARCHAR NOT NULL)",
    ):
        connection.execute(text(statement))


def test_an_upgrade_carries_labels_and_drops_what_the_old_enrichment_left(admin, db_session_factory, monkeypatch):
    from sqlalchemy import inspect, text

    from app.db import engine
    from app.db_migrations import RETIRED_SOURCE, retire_previous_enrichment
    from app.models.app_setting import AppSetting
    from app.models.music_similarity import ArtistSimilarity, TrackSimilarity
    from app.models.track import Track
    from app.models.track_genre import TrackGenre
    from app.services import music_data

    enriched = _make_track(db_session_factory, f"{PREFIX}up-enriched.mp3", title="Up A", artist="MD Carry", raw_genre="Hip-Hop/Rap")
    edited = _make_track(db_session_factory, f"{PREFIX}up-edited.mp3", title="Up B", artist="MD Carry", raw_genre="Rock")
    marked = _make_track(db_session_factory, f"{PREFIX}up-marked.mp3", title="Up C", artist="MD Carry", genres_set_by="admin")
    resaved = _make_track(db_session_factory, f"{PREFIX}up-resaved.mp3", title="Up D", artist="MD Carry", raw_genre="Rap/Hip Hop")
    scanned = _make_track(db_session_factory, f"{PREFIX}up-scanned.mp3", title="Up E", artist="MD Carry", raw_genre="Jazz")
    db = db_session_factory()
    db.add_all(
        [
            # Enrichment wrote to this one: the file's tag (read as two genres by an older version) and two fetched tags.
            TrackGenre(track_id=enriched, genre="Hip-Hop"),
            TrackGenre(track_id=enriched, genre="Rap"),
            TrackGenre(track_id=enriched, genre="West Coast", source="legacy"),
            TrackGenre(track_id=enriched, genre="G-Funk"),
            # Enrichment never wrote to this one, yet it has a genre that is not the file's: somebody's edit.
            TrackGenre(track_id=edited, genre="Shoegaze"),
            TrackGenre(track_id=marked, genre="Country"),
        ]
    )
    db.commit()
    # The scanner's first row with a source, then an edit saved after it by a
    # version that did not yet label edits, on a track enrichment HAD written
    # to: only its age says it is an edit.
    marker = TrackGenre(track_id=scanned, genre="Jazz", source="file")
    db.add(marker)
    db.commit()
    marker_id = marker.id
    db.add_all([TrackGenre(track_id=resaved, genre=name) for name in ("Hip-Hop", "Trap", "Southern Hip-Hop", "Pop Rap")])
    # Earlier tests may have left rows; the carry only fills empty tables.
    db.query(ArtistSimilarity).delete(synchronize_session=False)
    db.query(TrackSimilarity).delete(synchronize_session=False)
    if db.query(AppSetting).first() is None:
        db.add(AppSetting())
    db.commit()
    db.close()

    try:
        with engine.begin() as connection:
            _old_shape(connection)
            connection.execute(text("UPDATE tracks SET lastfm_tags_enriched = TRUE WHERE id IN (:a, :b)"), {"a": enriched, "b": resaved})
            connection.execute(text("UPDATE app_settings SET lastfm_api_key = 'a-key', lastfm_api_secret = 'a-secret', lastfm_session_key = 'a-session'"))
            connection.execute(
                text("INSERT INTO artist_lastfm_similarity (id, source_artist_name, source_artist_key, similar_artist_name, similar_artist_key, match_score) VALUES (1, 'MD Carry', 'md carry', 'MD Friend', 'md friend', 0.7)")
            )
            connection.execute(text("INSERT INTO track_lastfm_similarity (id, source_track_id, similar_track_id, similar_track_key, match_score) VALUES (1, :a, :b, 'k1', 0.6), (2, :a, NULL, 'k2', 0.9)"), {"a": enriched, "b": edited})
            connection.execute(text("INSERT INTO artist_lastfm_checks (artist_key, artist_name) VALUES ('md carry', 'MD Carry')"))
            connection.execute(text("INSERT INTO job_locks (job_name, is_running) VALUES ('lastfm_enrichment', FALSE)"))

        # Other tests share the table and may have left older rows marked
        # "file"; the line is drawn at this test's own marker.
        import app.db_migrations as migrations

        with engine.connect() as connection:
            assert migrations._first_sourced_genre_id(connection) <= marker_id
        monkeypatch.setattr(migrations, "_first_sourced_genre_id", lambda connection: marker_id)
        retire_previous_enrichment()

        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert not {"artist_lastfm_similarity", "track_lastfm_similarity", "artist_lastfm_checks"} & tables
        assert not [c["name"] for c in inspector.get_columns("tracks") if "lastfm" in c["name"]]
        assert not [c["name"] for c in inspector.get_columns("app_settings") if "lastfm" in c["name"]]  # the key and session went with them

        db = db_session_factory()
        try:
            assert db.execute(text("SELECT COUNT(*) FROM job_locks WHERE job_name = 'lastfm_enrichment'")).scalar() == 0
            # Carried, marked with where they came from; only pairs with both ends in the library.
            assert [(r.similar_artist_key, r.source, r.match_score) for r in db.query(ArtistSimilarity).filter(ArtistSimilarity.source_artist_key == "md carry")] == [("md friend", RETIRED_SOURCE, 0.7)]
            assert [(r.similar_track_id, r.source, r.match_score) for r in db.query(TrackSimilarity).filter(TrackSimilarity.source_track_id == enriched)] == [(edited, RETIRED_SOURCE, 0.6)]
            # Every genre row has a source now.
            assert _genre_rows(db_session_factory, enriched) == {"Hip-Hop": ("file", None), "Rap": ("file", None), "West Coast": (RETIRED_SOURCE, None), "G-Funk": (RETIRED_SOURCE, None)}
            assert _genre_rows(db_session_factory, edited) == {"Shoegaze": ("admin", None)}
            assert _genre_rows(db_session_factory, marked) == {"Country": ("admin", None)}
            assert db.get(Track, edited).genres_set_by == "admin"  # the old edit is recognised, and kept for good
            # Saved after sources were recorded, with none: an edit, even though enrichment had written to the track
            # and "Hip-Hop" could pass for a piece of the file's tag.
            assert _genre_rows(db_session_factory, resaved) == {name: ("admin", None) for name in ("Hip-Hop", "Trap", "Southern Hip-Hop", "Pop Rap")}
            assert db.get(Track, resaved).genres_set_by == "admin"
            assert db.get(Track, enriched).genres_set_by is None
        finally:
            db.close()

        retire_previous_enrichment()  # a second boot finds nothing to do
        assert _genre_rows(db_session_factory, enriched)["West Coast"] == (RETIRED_SOURCE, None)

        # Once a run has covered the library, what was carried over goes.
        db = db_session_factory()
        try:
            removed = music_data.remove_retired_rows(db)
            assert removed["genre_rows"] >= 2 and removed["similar_artist_rows"] >= 1 and removed["similar_track_rows"] >= 1
            assert music_data.remove_retired_rows(db) == {"genre_rows": 0, "similar_artist_rows": 0, "similar_track_rows": 0}
        finally:
            db.close()
        assert _genre_rows(db_session_factory, enriched) == {"Hip-Hop": ("file", None), "Rap": ("file", None)}
        assert _genre_rows(db_session_factory, edited) == {"Shoegaze": ("admin", None)}
        assert len(_genre_rows(db_session_factory, resaved)) == 4  # and the edit outlives the clean-up
    finally:
        retire_previous_enrichment()  # whatever happened above, leave no old shape behind for the tests that follow


def test_with_the_job_switched_off_the_carried_rows_do_not_wait_for_it(admin, db_session_factory):
    from app.db_migrations import RETIRED_SOURCE, retire_previous_enrichment
    from app.models.music_similarity import ArtistSimilarity

    db = db_session_factory()
    db.add(ArtistSimilarity(source_artist_key="md off", source_artist_name="MD Off", similar_artist_key="md near", similar_artist_name="MD Near", match_score=0.5, source=RETIRED_SOURCE))
    db.commit()
    db.close()
    body = admin.get("/api/settings").json()
    kept = {key: body[key] for key in ("cleanup_enabled", "cleanup_time", "scan_enabled", "scan_time")}
    try:
        retire_previous_enrichment()  # on: the rows wait for the job to replace them
        db = db_session_factory()
        assert db.query(ArtistSimilarity).filter(ArtistSimilarity.source_artist_key == "md off").count() == 1
        db.close()
        admin.put("/api/settings", json={**kept, "music_data_enabled": False})
        retire_previous_enrichment()
        db = db_session_factory()
        assert db.query(ArtistSimilarity).filter(ArtistSimilarity.source_artist_key == "md off").count() == 0
        db.close()
    finally:
        admin.put("/api/settings", json={**kept, "music_data_enabled": True})
