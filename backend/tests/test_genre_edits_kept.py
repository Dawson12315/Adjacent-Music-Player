"""Genres set by hand stay set: the track edit marks them, and the nightly
Last.fm job (its walk and its weight backfill) leaves such tracks alone."""

import pytest

from tests.test_pass_p import _make_track

PREFIX = "/genre-edits/"


@pytest.fixture()
def admin(client):
    client.post("/api/auth/setup-admin", json={"username": "admin", "password": "test-password-1"})
    assert client.post("/api/auth/login", json={"username": "admin", "password": "test-password-1"}).status_code == 200
    return client


@pytest.fixture(autouse=True)
def _tidy(client, db_session_factory):
    # `client` first: the app's startup creates the tables this module writes to.
    yield
    from app.models.track import Track
    from app.models.track_genre import TrackGenre

    db = db_session_factory()
    try:
        ids = [row.id for row in db.query(Track.id).filter(Track.file_path.like(f"{PREFIX}%"))]
        if ids:
            db.query(TrackGenre).filter(TrackGenre.track_id.in_(ids)).delete(synchronize_session=False)
            db.query(Track).filter(Track.id.in_(ids)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def _api_key(db_session_factory):
    from app.models.app_setting import AppSetting

    db = db_session_factory()
    try:
        row = db.query(AppSetting).first()
        if row is None:
            row = AppSetting()
            db.add(row)
        row.lastfm_api_key = "k"
        db.commit()
    finally:
        db.close()


def _genres(db_session_factory, track_id):
    from app.models.track_genre import TrackGenre

    db = db_session_factory()
    try:
        return {row.genre: row.source for row in db.query(TrackGenre).filter(TrackGenre.track_id == track_id)}
    finally:
        db.close()


def test_an_edit_marks_the_genres_as_set_by_hand(admin, db_session_factory):
    from app.models.track import Track
    from app.models.track_genre import TrackGenre

    track_id = _make_track(db_session_factory, f"{PREFIX}edit.mp3", title="Edit", artist="Hand", album="Kept")
    db = db_session_factory()
    db.add(TrackGenre(track_id=track_id, genre="Pop", source="lastfm", weight=80))
    db.commit()
    db.close()

    response = admin.patch(f"/api/tracks/{track_id}", json={"title": "Edit", "artist": "Hand", "album": "Kept", "genres": ["Rock", "Hard Rock"]})
    assert response.status_code == 200, response.text

    assert _genres(db_session_factory, track_id) == {"Rock": "admin", "Hard Rock": "admin"}
    db = db_session_factory()
    try:
        track = db.get(Track, track_id)
        assert track.genres_set_by == "admin"
        assert track.genre == "Rock"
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


def test_lastfm_is_not_asked_about_genres_set_by_hand(client, db_session_factory, monkeypatch):
    import app.services.lastfm_enrichment as enrichment
    from app.models.track import Track
    from app.models.track_genre import TrackGenre

    _api_key(db_session_factory)
    track_id = _make_track(
        db_session_factory, f"{PREFIX}kept.mp3", artist="Hand", musicbrainz_recording_id="mb-ge-1", genres_set_by="admin"
    )
    db = db_session_factory()
    db.add_all([
        TrackGenre(track_id=track_id, genre="Country", source="admin"),
        TrackGenre(track_id=track_id, genre="Outlaw Country", source="admin"),
    ])
    db.commit()
    db.close()

    def never(*args, **kwargs):
        raise AssertionError("Last.fm was asked about a track whose genres were set by hand")

    for name in ("get_track_top_tags", "get_album_top_tags", "get_artist_top_tags"):
        monkeypatch.setattr(enrichment, name, never)

    db = db_session_factory()
    try:
        result = enrichment.enrich_track_lastfm_tags(db, track_id)
    finally:
        db.close()
    assert result["reason"] == "genres_set_by_hand"
    assert result["added_genres"] == []
    assert _genres(db_session_factory, track_id) == {"Country": "admin", "Outlaw Country": "admin"}

    db = db_session_factory()
    try:
        track = db.get(Track, track_id)
        # Done, so neither the walk nor a retry asks again.
        assert track.lastfm_tags_enriched is True
        assert track.lastfm_checked_at is not None
    finally:
        db.close()


def test_a_track_nobody_edited_is_still_enriched(client, db_session_factory, monkeypatch):
    import app.services.lastfm_enrichment as enrichment

    _api_key(db_session_factory)
    track_id = _make_track(db_session_factory, f"{PREFIX}machine.mp3", artist="Machine", musicbrainz_recording_id="mb-ge-2")
    monkeypatch.setattr(
        enrichment, "get_track_top_tags", lambda *a, **k: {"success": True, "tags": ["metal"], "tag_counts": {"metal": 90}}
    )
    db = db_session_factory()
    try:
        result = enrichment.enrich_track_lastfm_tags(db, track_id)
    finally:
        db.close()
    assert result["success"], result
    assert _genres(db_session_factory, track_id) == {"Metal": "lastfm"}


def test_the_weight_backfill_skips_genres_set_by_hand(client, db_session_factory):
    import app.services.lastfm_enrichment_batch as batch
    from app.models.track_genre import TrackGenre

    # Unlabelled rows on both: edits made before edits were labelled look like
    # this until they are saved again. Only the unmarked track is picked.
    kept_id = _make_track(
        db_session_factory, f"{PREFIX}bf-kept.mp3", artist="Hand", musicbrainz_recording_id="mb-ge-3",
        lastfm_tags_enriched=True, genres_set_by="admin",
    )
    open_id = _make_track(
        db_session_factory, f"{PREFIX}bf-open.mp3", artist="Machine", musicbrainz_recording_id="mb-ge-4",
        lastfm_tags_enriched=True,
    )
    db = db_session_factory()
    try:
        db.add_all([TrackGenre(track_id=kept_id, genre="Folk"), TrackGenre(track_id=open_id, genre="Folk")])
        db.commit()
        picked = {t.id for t in batch.tracks_needing_tag_weights(db, limit=100000)}
    finally:
        db.close()
    assert open_id in picked
    assert kept_id not in picked

