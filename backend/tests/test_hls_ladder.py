"""The HLS ladder on a thin link.

A player gives a four-second segment about four seconds to arrive and
throws away one that takes longer, so a link has to carry some rung faster
than it plays or nothing plays at all. These pin down what makes that
possible: a small rung at the bottom, a request that is offered its own
quality and the rungs below it (never one above), a client that can name
the rung to start on, and a way to ask whether a stream is still being
built.
"""

import re
import shutil
from pathlib import Path

import pytest

from app.routes import tracks as tracks_routes
from app.routes.tracks import (
    HLS_LADDER,
    HLS_QUALITY_VARIANTS,
    MOBILE_STREAM_PROFILES,
    get_requested_hls_start,
    hls_ladder_for,
)
from tests.test_pass_p import _admin, _make_track

FIXTURE = Path(__file__).parent / "fixtures" / "audio" / "tagged.mp3"
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


class _Request:
    def __init__(self, **params):
        self.query_params = params


def test_the_ladder_reaches_down_to_a_small_rung():
    assert HLS_LADDER == ["aac_320", "aac_128", "aac_64"]
    bandwidths = [variant["bandwidth"] for variant in HLS_QUALITY_VARIANTS]
    assert bandwidths == sorted(bandwidths, reverse=True), "best first: the order is the ladder"
    # Small enough for a link of about 100 kbit/s to carry faster than it plays.
    assert bandwidths[-1] <= 80_000
    assert "64k" in MOBILE_STREAM_PROFILES["aac_64"]["ffmpeg_args"]


def test_the_upper_rungs_are_declared_with_headroom():
    """What a rung declares is what a player must see the link carry before it
    climbs to it. Declared at exactly what the segments measure, a player on a
    link only just fast enough climbed, fetched the seconds it already had
    again at the higher quality, and ran dry: measured at 400 kbit/s, a stop
    eight seconds into every song. A third of headroom ended it."""
    measured = {"aac_320": 244_000, "aac_128": 142_000}
    for variant in HLS_QUALITY_VARIANTS:
        if variant["quality"] in measured:
            assert variant["bandwidth"] >= measured[variant["quality"]] * 1.25, variant["quality"]
    # The bottom rung has nothing below it to protect: no headroom, so the
    # thinnest link that can carry it is offered it.
    bottom = HLS_QUALITY_VARIANTS[-1]
    assert bottom["bandwidth"] <= 71_000 * 1.1


def test_a_request_is_offered_its_quality_and_the_rungs_below_never_one_above():
    assert hls_ladder_for("aac_320") == ["aac_320", "aac_128", "aac_64"]
    assert hls_ladder_for("aac_128") == ["aac_128", "aac_64"]
    assert hls_ladder_for("aac_64") == ["aac_64"]


def test_the_retired_top_rung_keeps_its_name_and_gains_the_rungs_below():
    assert hls_ladder_for("aac_256") == ["aac_256", "aac_128", "aac_64"]


def test_the_starting_rung_is_the_clients_choice_within_its_ladder():
    ladder = hls_ladder_for("aac_320")
    assert get_requested_hls_start(_Request(start="aac_64"), ladder) == "aac_64"
    assert get_requested_hls_start(_Request(start="aac_128"), ladder) == "aac_128"
    # None named, or nonsense: the top, which is what clients always got.
    assert get_requested_hls_start(_Request(), ladder) == "aac_320"
    assert get_requested_hls_start(_Request(start="flac_9000"), ladder) == "aac_320"


def test_a_start_above_the_ceiling_is_not_honoured():
    assert get_requested_hls_start(_Request(start="aac_320"), hls_ladder_for("aac_128")) == "aac_128"


def test_an_mp3_preference_as_a_start_lands_on_its_aac_rung():
    assert get_requested_hls_start(_Request(start="mp3_128"), hls_ladder_for("aac_320")) == "aac_128"


@pytest.fixture
def song(client, db_session_factory, tmp_path, monkeypatch):
    """A real, short track, with the HLS cache pointed at a scratch folder."""
    from app.models.track import Track

    monkeypatch.setattr(tracks_routes, "HLS_CACHE_ROOT", tmp_path / "hls")
    _admin(client)
    source = tmp_path / "ladder-song.mp3"
    shutil.copyfile(FIXTURE, source)
    track_id = _make_track(db_session_factory, str(source), title="Ladder Song")
    token = client.get(f"/api/tracks/{track_id}/mobile-stream-token").json()["token"]
    yield track_id, token
    db = db_session_factory()
    try:
        db.query(Track).filter(Track.id == track_id).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def _bandwidths(master_text: str) -> list[int]:
    return [int(value) for value in re.findall(r"BANDWIDTH=(\d+)", master_text)]


def _rungs(master_text: str) -> list[str]:
    return re.findall(r"/hls/([a-z0-9_]+)/index\.m3u8", master_text)


@needs_ffmpeg
def test_a_first_play_on_a_quick_host_is_offered_the_whole_ladder(client, song):
    track_id, token = song
    response = client.get(f"/api/tracks/{track_id}/hls/master.m3u8?token={token}&quality=aac_320")
    assert response.status_code == 200, response.text
    # Never played before, and all three rungs are there to step between.
    assert _rungs(response.text) == ["aac_320", "aac_128", "aac_64"]
    assert _bandwidths(response.text) == [variant["bandwidth"] for variant in HLS_QUALITY_VARIANTS]


@needs_ffmpeg
def test_the_rung_a_client_names_is_listed_first(client, song):
    track_id, token = song
    response = client.get(f"/api/tracks/{track_id}/hls/master.m3u8?token={token}&quality=aac_320&start=aac_64")
    assert response.status_code == 200, response.text
    rungs = _rungs(response.text)
    assert rungs[0] == "aac_64", "a player starts on the first variant listed"
    assert set(rungs) == {"aac_320", "aac_128", "aac_64"}


@needs_ffmpeg
def test_a_lower_quality_request_is_never_offered_the_rung_above(client, song):
    track_id, token = song
    # Build everything first, so the top rung exists and could be listed.
    client.get(f"/api/tracks/{track_id}/hls/master.m3u8?token={token}&quality=aac_320")
    response = client.get(f"/api/tracks/{track_id}/hls/master.m3u8?token={token}&quality=aac_128")
    assert _rungs(response.text) == ["aac_128", "aac_64"]
    response = client.get(f"/api/tracks/{track_id}/hls/master.m3u8?token={token}&quality=aac_64")
    assert _rungs(response.text) == ["aac_64"]


@needs_ffmpeg
def test_the_small_rungs_playlist_and_segments_are_served(client, song):
    track_id, token = song
    client.get(f"/api/tracks/{track_id}/hls/master.m3u8?token={token}&quality=aac_320&start=aac_64")
    playlist = client.get(f"/api/tracks/{track_id}/hls/aac_64/index.m3u8?token={token}")
    assert playlist.status_code == 200, playlist.text
    segment = re.search(r"^(/api/tracks/\d+/hls/aac_64/segment_\d{5}\.ts\S*)$", playlist.text, re.M)
    assert segment, playlist.text
    body = client.get(segment.group(1))
    assert body.status_code == 200
    assert len(body.content) > 0


@needs_ffmpeg
def test_the_status_route_says_what_is_built_and_starts_nothing(client, song):
    track_id, token = song
    before = client.get(f"/api/tracks/{track_id}/hls/status").json()
    assert before == {"building": False, "qualities": {"aac_320": "absent", "aac_128": "absent", "aac_64": "absent"}}
    # Asking did not start a build.
    assert client.get(f"/api/tracks/{track_id}/hls/status").json() == before

    client.get(f"/api/tracks/{track_id}/hls/master.m3u8?token={token}&quality=aac_320")
    after = client.get(f"/api/tracks/{track_id}/hls/status").json()
    assert after == {"building": False, "qualities": {"aac_320": "complete", "aac_128": "complete", "aac_64": "complete"}}


def test_the_status_route_needs_a_track_that_exists(client):
    _admin(client)
    assert client.get("/api/tracks/99999999/hls/status").status_code == 404
