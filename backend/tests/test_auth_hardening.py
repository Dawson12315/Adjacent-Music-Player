"""The findings of the December 2026 security review, each held by a test.

1. The first admin cannot be made without the operator's setup token.
2. Signing out ends the session on the server, not only in the browser.
3. An address is limited in how often it may ask to sign in, before any
   password is checked.
4. A playback socket does not outlive the session it was opened under.
"""

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from tests.conftest import SETUP_TOKEN, session_id_of
from tests.test_pass_p import _admin

ADMIN_PASSWORD = "test-password-1"


def _cookie_name() -> str:
    from app.config import settings

    return settings.auth_cookie_name


def _client() -> TestClient:
    """Another device: its own cookies, the same server."""
    from app.main import app

    return TestClient(app)


def _sign_in(username: str = "admin", password: str = ADMIN_PASSWORD) -> TestClient:
    device = _client()
    response = device.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return device


def _holding(token: str) -> TestClient:
    """A client that has nothing but a copy of somebody's cookie."""
    device = _client()
    device.cookies.set(_cookie_name(), token)
    return device


def _account(db_session_factory, username: str, password: str = "user-password-1") -> int:
    from app.models.user import User
    from app.services.auth import hash_password

    db = db_session_factory()
    try:
        user = db.query(User).filter_by(username=username).one_or_none()
        if user is None:
            user = User(username=username, role="user")
            db.add(user)
        user.password_hash = hash_password(password)
        user.is_active = True
        user.must_change_password = False
        db.commit()
        return user.id
    finally:
        db.close()


def _session_row(db_session_factory, session_id: str):
    from app.models.auth_session import AuthSession

    db = db_session_factory()
    try:
        row = db.query(AuthSession).filter_by(id=session_id).one_or_none()
        if row is not None:
            db.expunge(row)
        return row
    finally:
        db.close()


def _user_count(db_session_factory) -> int:
    from app.models.user import User

    db = db_session_factory()
    try:
        return db.query(User).count()
    finally:
        db.close()


# ------------------------------------------------------------ 1. the setup token


@pytest.fixture()
def no_admin_yet(client, monkeypatch):
    """The server as it is before its first admin: the check that one exists says no.

    (The suite's database has had its admin since the first test; what is
    under test here is what comes after that check.)
    """
    import app.routes.auth as auth_routes

    _admin(client)
    monkeypatch.setattr(auth_routes, "admin_exists", lambda db: False)


@pytest.mark.parametrize("unset", [None, "", "   "])
def test_the_first_admin_cannot_be_made_until_the_operator_sets_a_token(no_admin_yet, db_session_factory, monkeypatch, unset):
    from app.config import settings

    monkeypatch.setattr(settings, "setup_token", unset)
    before = _user_count(db_session_factory)

    stranger = _client()
    for attempt in (
        {"username": "first-come", "password": "first-password-1"},
        {"username": "first-come", "password": "first-password-1", "setup_token": ""},
        {"username": "first-come", "password": "first-password-1", "setup_token": "a-guess"},
    ):
        response = stranger.post("/api/auth/setup-admin", json=attempt)
        assert response.status_code == 503, response.text
        assert "SETUP_TOKEN" in response.json()["detail"]
        assert stranger.cookies.get(_cookie_name()) is None

    assert _user_count(db_session_factory) == before, "no account may be made"
    status = stranger.get("/api/auth/setup-status").json()
    assert status["setup_token_required"] is True
    assert status["setup_token_configured"] is False


@pytest.mark.parametrize("wrong", [None, "", "wrong", SETUP_TOKEN + "-and-more", SETUP_TOKEN[:-1], "tökén-ñ-密码"])
def test_a_wrong_setup_token_is_refused_and_makes_no_account(no_admin_yet, db_session_factory, wrong):
    before = _user_count(db_session_factory)
    payload = {"username": "first-come", "password": "first-password-1"}
    if wrong is not None:
        payload["setup_token"] = wrong

    stranger = _client()
    response = stranger.post("/api/auth/setup-admin", json=payload)
    # Refused, and not by falling over: text that is not ASCII used to be a crash in the comparison.
    assert response.status_code == 403, response.text
    assert stranger.cookies.get(_cookie_name()) is None
    assert _user_count(db_session_factory) == before


def test_the_right_setup_token_gets_past_the_check(no_admin_yet):
    # Past the token, the next refusal is the ordinary one: the name is taken
    # (the suite's admin has it). Reaching it is the proof the token was accepted.
    response = _client().post("/api/auth/setup-admin", json={"username": "admin", "password": ADMIN_PASSWORD, "setup_token": SETUP_TOKEN})
    assert response.status_code == 400
    assert "already exists" in response.json()["detail"]


# ------------------------------------------------------------ 2. sessions the server can end


def test_signing_out_ends_that_session_on_the_server_and_no_other(client):
    """The review's own test: two sessions for one account, one signs out."""
    _admin(client)
    phone, laptop = _sign_in(), _sign_in()
    assert session_id_of(phone) != session_id_of(laptop)
    copied = phone.cookies.get(_cookie_name())  # taken before signing out, as a thief would

    assert phone.get("/api/auth/me").status_code == 200
    assert laptop.get("/api/auth/me").status_code == 200

    assert phone.post("/api/auth/logout").status_code == 200

    # The browser's own copy is cleared, as before...
    assert phone.cookies.get(_cookie_name()) is None
    # ...and the copy that was taken no longer works anywhere.
    assert _holding(copied).get("/api/auth/me").status_code == 401
    # The other session is not signed out with it.
    assert laptop.get("/api/auth/me").status_code == 200


def test_signing_out_is_never_refused(client, db_session_factory):
    _admin(client)
    # No cookie at all, a cookie that is not a token, and a session already ended.
    assert _client().post("/api/auth/logout").status_code == 200
    assert _holding("not-a-token").post("/api/auth/logout").status_code == 200

    device = _sign_in()
    copied = device.cookies.get(_cookie_name())
    assert device.post("/api/auth/logout").status_code == 200
    again = _holding(copied).post("/api/auth/logout")
    assert again.status_code == 200
    # And the browser is still told to drop its copy.
    assert again.headers["set-cookie"].startswith(f'{_cookie_name()}="";')


def test_a_cookie_past_its_date_still_ends_its_session_when_signing_out(client, db_session_factory):
    from app.config import settings
    from app.models.user import User
    from app.services.sessions import start_session

    _admin(client)
    db = db_session_factory()
    try:
        admin = db.query(User).filter_by(username="admin").one()
        session_id = start_session(db, admin).id
        stale = jwt.encode(
            {"sub": str(admin.id), "sid": session_id, "exp": datetime.now(timezone.utc) - timedelta(minutes=5)},
            settings.auth_secret_key,
            algorithm=settings.auth_algorithm,
        )
    finally:
        db.close()

    assert _holding(stale).post("/api/auth/logout").status_code == 200
    assert _session_row(db_session_factory, session_id).revoked_at is not None


def test_a_session_that_has_run_out_on_the_server_is_refused(client, db_session_factory):
    from app.models.auth_session import AuthSession

    _admin(client)
    device = _sign_in()
    assert device.get("/api/auth/me").status_code == 200

    db = db_session_factory()
    try:
        db.query(AuthSession).filter_by(id=session_id_of(device)).update({"expires_at": datetime.utcnow() - timedelta(seconds=1)})
        db.commit()
    finally:
        db.close()

    # The token's own date is a month away; the session's is what counts.
    assert device.get("/api/auth/me").status_code == 401


def test_renewing_a_cookie_keeps_its_session_and_moves_the_sessions_end_on(client, db_session_factory):
    from app.middleware.session_refresh import account_still_good
    from app.models.auth_session import AuthSession
    from app.services.auth import decode_access_token, reissue_access_token

    _admin(client)
    device = _sign_in()
    payload = decode_access_token(device.cookies.get(_cookie_name()))
    session_id = payload["sid"]

    db = db_session_factory()
    try:
        soon = datetime.utcnow() + timedelta(hours=1)
        db.query(AuthSession).filter_by(id=session_id).update({"expires_at": soon})
        db.commit()
    finally:
        db.close()

    assert account_still_good(payload) is True
    assert _session_row(db_session_factory, session_id).expires_at > soon + timedelta(days=1)
    # The renewed token is the same session: signing out ends both.
    renewed = reissue_access_token(payload)
    assert decode_access_token(renewed)["sid"] == session_id

    assert device.post("/api/auth/logout").status_code == 200
    assert account_still_good(payload) is False, "a session that was signed out is never renewed"
    assert _holding(renewed).get("/api/auth/me").status_code == 401


def test_changing_a_password_keeps_this_session_and_ends_the_others(client, db_session_factory):
    _admin(client)
    _account(db_session_factory, "two-devices", "old-password-1")
    here, elsewhere = _sign_in("two-devices", "old-password-1"), _sign_in("two-devices", "old-password-1")
    kept, ended = session_id_of(here), session_id_of(elsewhere)

    changed = here.patch(
        "/api/auth/me",
        json={"current_password": "old-password-1", "new_password": "new-password-1", "confirm_password": "new-password-1"},
    )
    assert changed.status_code == 200, changed.text

    assert here.get("/api/auth/me").status_code == 200
    assert session_id_of(here) == kept, "the same session, under a new token"
    assert elsewhere.get("/api/auth/me").status_code == 401
    assert _session_row(db_session_factory, ended).revoked_at is not None
    assert _session_row(db_session_factory, kept).revoked_at is None


def test_recovering_a_password_ends_every_session_of_the_account(client, db_session_factory):
    from app.models.user import User
    from app.routes.auth import generate_recovery_codes, hash_recovery_codes

    _admin(client)
    user_id = _account(db_session_factory, "recovers", "old-password-1")
    codes = generate_recovery_codes()
    db = db_session_factory()
    try:
        db.query(User).filter_by(id=user_id).update({"recovery_codes_hashes": hash_recovery_codes(codes)})
        db.commit()
    finally:
        db.close()

    device = _sign_in("recovers", "old-password-1")
    session_id = session_id_of(device)
    done = _client().post(
        "/api/auth/recover-password",
        json={"username": "recovers", "recovery_code": codes[0], "new_password": "new-password-1", "confirm_password": "new-password-1"},
    )
    assert done.status_code == 200, done.text
    assert device.get("/api/auth/me").status_code == 401
    assert _session_row(db_session_factory, session_id).revoked_at is not None


def test_an_account_switched_off_or_reset_by_an_admin_is_signed_out_everywhere(client, db_session_factory):
    from app.db import engine

    if engine.dialect.name != "postgresql":
        pytest.skip("user management requires the Postgres leg")

    _admin(client)
    user_id = _account(db_session_factory, "managed", "managed-password-1")

    device = _sign_in("managed", "managed-password-1")
    first = session_id_of(device)
    assert client.post(f"/api/users/{user_id}/reset-password").status_code == 200
    assert _session_row(db_session_factory, first).revoked_at is not None
    assert device.get("/api/auth/me").status_code == 401

    _account(db_session_factory, "managed", "managed-password-1")
    device = _sign_in("managed", "managed-password-1")
    second = session_id_of(device)
    assert client.patch(f"/api/users/{user_id}", json={"is_active": False}).status_code == 200
    assert _session_row(db_session_factory, second).revoked_at is not None

    _account(db_session_factory, "managed", "managed-password-1")
    device = _sign_in("managed", "managed-password-1")
    third = session_id_of(device)
    assert client.delete(f"/api/users/{user_id}").status_code == 200
    assert _session_row(db_session_factory, third) is None, "an account's sessions go with it"


def test_a_stream_token_stops_with_the_session_it_was_minted_under(client, db_session_factory):
    from app.models.track import Track
    from app.routes.tracks import verify_stream_token

    _admin(client)
    db = db_session_factory()
    try:
        track = Track(title="Ends With Its Session", file_path="/nonexistent/hardening-stream.mp3")
        db.add(track)
        db.commit()
        track_id = track.id
    finally:
        db.close()

    device = _sign_in()
    token = device.get(f"/api/tracks/{track_id}/mobile-stream-token").json()["token"]

    db = db_session_factory()
    try:
        assert verify_stream_token(token, track_id=track_id, db=db) is True
    finally:
        db.close()

    assert device.post("/api/auth/logout").status_code == 200

    db = db_session_factory()
    try:
        assert verify_stream_token(token, track_id=track_id, db=db) is False
    finally:
        # The track has no file: left behind, the library's own housekeeping tests would count it.
        db.query(Track).filter_by(id=track_id).delete()
        db.commit()
        db.close()


def test_sessions_that_ended_long_ago_are_cleared_away_and_no_others(client, db_session_factory):
    from app.models.auth_session import AuthSession
    from app.models.user import User
    from app.services.sessions import clear_ended_sessions, end_session, start_session

    _admin(client)
    db = db_session_factory()
    try:
        admin = db.query(User).filter_by(username="admin").one()
        now = datetime.utcnow()
        live = start_session(db, admin).id
        just_ended = start_session(db, admin).id
        end_session(db, just_ended)
        long_ended = start_session(db, admin).id
        end_session(db, long_ended, now=now - timedelta(days=30))
        long_expired = start_session(db, admin, now=now - timedelta(days=400)).id

        clear_ended_sessions(db, now=now)
        left = {row.id for row in db.query(AuthSession.id).filter(AuthSession.id.in_([live, just_ended, long_ended, long_expired]))}
        assert left == {live, just_ended}
    finally:
        db.close()


# ------------------------------------------------------------ 3. the address's request limit


@pytest.fixture()
def three_a_minute(client, monkeypatch):
    """The limit under test, small: three sign-in requests a minute from one address.

    Put in place after the suite's admin has signed in: every test client
    is the same address, and that sign-in would be one of the three.
    """
    import app.routes.auth as auth_routes
    from app.services.rate_limit import FailureRateLimiter

    _admin(client)
    limiter = FailureRateLimiter(max_failures=3, window_seconds=60)
    monkeypatch.setattr(auth_routes, "login_request_limiter", limiter)
    return limiter


def test_an_address_over_its_limit_is_refused_before_any_password_is_checked(client, three_a_minute, monkeypatch):
    import app.routes.auth as auth_routes

    checked = []
    real = auth_routes.verify_password
    monkeypatch.setattr(auth_routes, "verify_password", lambda password, stored: checked.append(password) or real(password, stored))

    device = _client()
    for name in ("nobody-1", "nobody-2", "nobody-3"):
        assert device.post("/api/auth/login", json={"username": name, "password": "wrong-password-1"}).status_code == 401
    assert len(checked) == 3

    # The fourth, under a name not tried before: refused, and nothing was hashed for it.
    refused = device.post("/api/auth/login", json={"username": "nobody-4", "password": "wrong-password-1"})
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) >= 1
    assert len(checked) == 3

    # The right password for a real account does not get through either, and is not looked at.
    refused = device.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
    assert refused.status_code == 429
    assert len(checked) == 3
    assert device.cookies.get(_cookie_name()) is None


def test_signing_in_successfully_does_not_buy_an_address_more_requests(client, three_a_minute):
    device = _client()
    for _ in range(3):
        assert device.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    assert device.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 429


def test_the_limit_is_counted_and_refused_in_one_step():
    from app.services.rate_limit import FailureRateLimiter

    limiter = FailureRateLimiter(max_failures=2, window_seconds=60)
    assert limiter.consume_attempt("1.2.3.4") == 0
    assert limiter.consume_attempt("1.2.3.4") == 0
    wait = limiter.consume_attempt("1.2.3.4")
    assert 1 <= wait <= 61
    # A refusal is not itself counted: the wait does not grow by asking again.
    assert limiter.consume_attempt("1.2.3.4") <= wait
    # Another address has its own count.
    assert limiter.consume_attempt("5.6.7.8") == 0


def test_password_recovery_has_the_same_guard(client, monkeypatch):
    import app.routes.auth as auth_routes
    from app.services.rate_limit import FailureRateLimiter

    _admin(client)
    monkeypatch.setattr(auth_routes, "recovery_request_limiter", FailureRateLimiter(max_failures=2, window_seconds=60))
    checked = []
    real = auth_routes.verify_password
    monkeypatch.setattr(auth_routes, "verify_password", lambda password, stored: checked.append(password) or real(password, stored))

    attempt = {"recovery_code": "ABCDEF0123", "new_password": "new-password-1", "confirm_password": "new-password-1"}
    device = _client()
    for name in ("nobody-5", "nobody-6"):
        assert device.post("/api/auth/recover-password", json={"username": name, **attempt}).status_code == 401
    hashed = len(checked)
    refused = device.post("/api/auth/recover-password", json={"username": "nobody-7", **attempt})
    assert refused.status_code == 429
    assert len(checked) == hashed


# ------------------------------------------------------------ 4. playback sockets


HELLO = {"type": "hello", "device_id": "hardening-device", "name": "Hardening", "kind": "phone"}


def _closed_with(socket) -> int | None:
    """Read until the server closes the socket; the code it closed with."""
    from starlette.websockets import WebSocketDisconnect

    try:
        for _ in range(8):
            socket.receive_json()
    except WebSocketDisconnect as closed:
        return closed.code
    return None


def test_signing_out_closes_the_playback_socket_opened_under_that_session(client):
    _admin(client)
    device = _sign_in()
    with device.websocket_connect("/api/playback/ws") as socket:
        socket.send_json(HELLO)
        assert socket.receive_json()["type"] == "devices"

        # Signed out from another client holding the same cookie: the socket is told, at once.
        assert _holding(device.cookies.get(_cookie_name())).post("/api/auth/logout").status_code == 200
        assert _closed_with(socket) == 4401


def test_a_socket_is_not_opened_for_a_session_that_has_ended(client):
    from starlette.websockets import WebSocketDisconnect

    _admin(client)
    device = _sign_in()
    copied = device.cookies.get(_cookie_name())
    assert device.post("/api/auth/logout").status_code == 200

    with pytest.raises(WebSocketDisconnect) as refused:
        with _holding(copied).websocket_connect("/api/playback/ws"):
            pass
    assert refused.value.code == 4401


@pytest.mark.parametrize("what", ["the account is switched off", "the session runs out", "a password must be chosen"])
def test_an_open_socket_is_looked_at_again_and_closed(client, db_session_factory, monkeypatch, what):
    """Nothing announces these three; the socket finds out the next time it is looked at."""
    import app.routes.handoff as handoff_routes
    from app.models.auth_session import AuthSession
    from app.models.user import User

    _admin(client)
    user_id = _account(db_session_factory, "socket-owner", "socket-password-1")
    device = _sign_in("socket-owner", "socket-password-1")
    monkeypatch.setattr(handoff_routes, "RECHECK_AFTER_S", 0)

    with device.websocket_connect("/api/playback/ws") as socket:
        socket.send_json({**HELLO, "device_id": f"hardening-{len(what)}"})
        assert socket.receive_json()["type"] == "devices"

        # Still good: a frame is taken as usual.
        socket.send_json({"type": "pong"})

        db = db_session_factory()
        try:
            if what == "the account is switched off":
                db.query(User).filter_by(id=user_id).update({"is_active": False})
            elif what == "the session runs out":
                db.query(AuthSession).filter_by(id=session_id_of(device)).update({"expires_at": datetime.utcnow() - timedelta(seconds=1)})
            else:
                db.query(User).filter_by(id=user_id).update({"must_change_password": True})
            db.commit()
        finally:
            db.close()

        socket.send_json({"type": "pong"})
        assert _closed_with(socket) == 4401


def test_the_hub_forgets_a_socket_when_it_closes(client):
    from app.services.handoff_hub import hub

    _admin(client)
    device = _sign_in()
    session_id = session_id_of(device)
    with device.websocket_connect("/api/playback/ws") as socket:
        socket.send_json({**HELLO, "device_id": "hardening-forgotten"})
        assert socket.receive_json()["type"] == "devices"
        assert session_id in hub._by_session
        socket.send_json({"type": "bye"})
        _closed_with(socket)
    assert session_id not in hub._by_session
