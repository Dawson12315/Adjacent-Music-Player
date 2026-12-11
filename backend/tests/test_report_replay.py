"""A play report that arrives twice is one play.

A phone on a slow link gives a report fifteen seconds and then keeps it to
send again later. When the first try had in fact reached the server, the
second counted the play a second time. A report carries the moment it
happened, so the same listener, track, kind and moment is the same report.
"""

from datetime import datetime, timedelta, timezone

from tests.test_pass_p import _admin, _make_track


def _counts(db_session_factory, track_id):
    from app.models.listening_event import ListeningEvent
    from app.models.track_user_stats import TrackUserStats

    db = db_session_factory()
    try:
        events = db.query(ListeningEvent).filter_by(track_id=track_id).count()
        stats = db.query(TrackUserStats).filter_by(track_id=track_id).first()
        return events, stats.play_count, stats.skip_count, stats.completion_count
    finally:
        db.close()


def test_the_same_report_sent_again_is_counted_once(client, db_session_factory):
    _admin(client)
    track_id = _make_track(db_session_factory, "/lib/replay-once.mp3", title="Replay Once")
    when = (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()
    body = {"source_type": "library", "position_seconds": 0, "occurred_at": when}

    first = client.post(f"/api/tracks/{track_id}/play-start", json=body)
    again = client.post(f"/api/tracks/{track_id}/play-start", json=body)
    assert first.status_code == 200 and again.status_code == 200
    # The second answer is the first event, not a new one.
    assert again.json()["id"] == first.json()["id"]
    assert _counts(db_session_factory, track_id) == (1, 1, 0, 0)


def test_skips_and_completions_are_guarded_the_same_way(client, db_session_factory):
    _admin(client)
    track_id = _make_track(db_session_factory, "/lib/replay-kinds.mp3", title="Replay Kinds")
    when = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()

    for path in ("skip", "skip", "play-complete", "play-complete"):
        response = client.post(f"/api/tracks/{track_id}/{path}", json={"source_type": "library", "occurred_at": when})
        assert response.status_code == 200, response.text

    assert _counts(db_session_factory, track_id) == (2, 0, 1, 1)


def test_two_plays_at_different_moments_are_two_plays(client, db_session_factory):
    _admin(client)
    track_id = _make_track(db_session_factory, "/lib/replay-twice.mp3", title="Replay Twice")
    base = datetime.now(timezone.utc) - timedelta(minutes=10)

    for offset in (0, 240):
        response = client.post(
            f"/api/tracks/{track_id}/play-start",
            json={"source_type": "library", "occurred_at": (base + timedelta(seconds=offset)).isoformat()},
        )
        assert response.status_code == 200, response.text

    assert _counts(db_session_factory, track_id) == (2, 2, 0, 0)


def test_a_report_with_no_moment_is_always_a_new_one(client, db_session_factory):
    # The web client sends none; nothing about it changes.
    _admin(client)
    track_id = _make_track(db_session_factory, "/lib/replay-none.mp3", title="Replay None")

    for _ in range(2):
        assert client.post(f"/api/tracks/{track_id}/play-start", json={"source_type": "library"}).status_code == 200

    assert _counts(db_session_factory, track_id) == (2, 2, 0, 0)
