"""One-time sign-in codes (API 24): a signed-in device lets another one in.

The code is asked for with a live session, handed across out of band, and
redeemed for a session of the other device's own. Also here: "watch" as a
kind of playback device, which arrived in the same version.
"""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import session_id_of
from tests.test_pass_p import _admin


@pytest.fixture(autouse=True)
def _no_leftover_codes():
    from app.services import handover
    from app.services.rate_limit import login_request_limiter

    handover.clear()
    yield
    handover.clear()
    # These tests sign in and redeem from one address many times over.
    login_request_limiter._failures.clear()


def _second_device():
    """Another client of the same server, with a cookie jar of its own."""
    from app.main import app

    return TestClient(app)


def test_asking_for_a_code_needs_a_session(client):
    stranger = _second_device()
    assert stranger.post("/api/auth/handover").status_code == 401


def test_a_code_signs_another_device_in_with_its_own_session(client):
    _admin(client)
    issued = client.post("/api/auth/handover")
    assert issued.status_code == 200, issued.text
    body = issued.json()
    assert body["expires_in"] == 120 and len(body["code"]) >= 32

    watch = _second_device()
    assert watch.get("/api/auth/me").status_code == 401

    redeemed = watch.post("/api/auth/handover/redeem", json={"code": body["code"]})
    assert redeemed.status_code == 200, redeemed.text
    assert redeemed.json()["user"]["username"] == "admin"
    assert watch.get("/api/auth/me").json()["username"] == "admin"

    # A session of its own: not the one that asked.
    assert session_id_of(watch) != session_id_of(client)


def test_a_code_works_once(client):
    _admin(client)
    code = client.post("/api/auth/handover").json()["code"]

    first, second = _second_device(), _second_device()
    assert first.post("/api/auth/handover/redeem", json={"code": code}).status_code == 200
    again = second.post("/api/auth/handover/redeem", json={"code": code})
    assert again.status_code == 401
    assert second.get("/api/auth/me").status_code == 401


def test_a_wrong_code_is_refused(client):
    _admin(client)
    client.post("/api/auth/handover")
    stranger = _second_device()
    answer = stranger.post("/api/auth/handover/redeem", json={"code": "x" * 43})
    assert answer.status_code == 401
    # Too short to be a code at all: refused by the shape, not looked up.
    assert stranger.post("/api/auth/handover/redeem", json={"code": "short"}).status_code == 422


def test_a_code_expires():
    from app.services import handover

    code = handover.issue(7, now=1000.0)
    assert handover.redeem(code, now=1000.0 + handover.CODE_LIFETIME_SECONDS + 1) is None

    fresh = handover.issue(7, now=2000.0)
    assert handover.redeem(fresh, now=2000.0 + handover.CODE_LIFETIME_SECONDS - 1) == 7


def test_only_a_handful_of_codes_live_at_once():
    from app.services import handover

    codes = [handover.issue(7, now=10.0 + index) for index in range(handover.MAX_LIVE_CODES_PER_USER + 2)]
    # The two oldest were pushed out; someone else's is untouched.
    other = handover.issue(8, now=30.0)
    assert handover.redeem(codes[0], now=40.0) is None
    assert handover.redeem(codes[1], now=40.0) is None
    assert handover.redeem(codes[-1], now=40.0) == 7
    assert handover.redeem(other, now=40.0) == 8


def test_signing_the_first_device_out_leaves_the_second_signed_in(client):
    phone = _admin(_second_device())
    code = phone.post("/api/auth/handover").json()["code"]
    watch = _second_device()
    assert watch.post("/api/auth/handover/redeem", json={"code": code}).status_code == 200

    assert phone.post("/api/auth/logout").status_code == 200
    assert phone.get("/api/auth/me").status_code == 401
    assert watch.get("/api/auth/me").status_code == 200


def test_ending_every_session_drops_outstanding_codes(client, db_session_factory):
    from app.models.user import User
    from app.services import handover
    from app.services.sessions import end_user_sessions

    _admin(client)
    code = client.post("/api/auth/handover").json()["code"]

    db = db_session_factory()
    try:
        user = db.query(User).filter(User.username == "admin").one()
        end_user_sessions(db, user.id)
    finally:
        db.close()

    assert handover.redeem(code) is None
    # Leave the shared client signed in for whatever runs next.
    _admin(client)


def test_a_watch_is_a_kind_of_device(client):
    _admin(client)
    hello = client.post(
        "/api/playback/devices/hello",
        json={"device_id": "watch-test-1", "name": "Apple Watch", "kind": "watch", "platform": "watchos"},
    )
    assert hello.status_code == 200, hello.text
    mine = [device for device in hello.json()["devices"] if device["device_id"] == "watch-test-1"]
    assert mine and mine[0]["kind"] == "watch"

    from app.models.playback_device import PlaybackDevice
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        db.query(PlaybackDevice).filter(PlaybackDevice.device_id == "watch-test-1").delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def test_health_says_so(client):
    health = client.get("/api/health").json()
    assert health["api_version"] >= 24
    assert "sign-in-handover" in health["capabilities"]
    assert "watch-device" in health["capabilities"]
