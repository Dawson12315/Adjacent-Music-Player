"""Sign-in sessions the server can end.

See models/auth_session.py for why they exist. Everything that decides
whether a session cookie is still good asks here: the HTTP dependency, the
middleware that renews a cookie, the playback socket, and the stream tokens
minted under a session.
"""

import logging
import secrets
from datetime import datetime, timedelta
from typing import Callable

from sqlalchemy.orm import Session

from app.config import settings
from app.models.auth_session import AuthSession
from app.models.user import User

logger = logging.getLogger(__name__)

# How long an ended session's row is kept before it is cleared away. Nothing
# reads an ended row; it is kept a while so that what happened can be seen.
ENDED_SESSION_KEEP_DAYS = 7

# Whoever needs to act the moment sessions end (the playback sockets, which
# stay open on their own) is told here. Called with the ids that ended, from
# whichever thread ended them.
_listeners: list[Callable[[list[str]], None]] = []


def on_sessions_ended(listener: Callable[[list[str]], None]) -> None:
    if listener not in _listeners:
        _listeners.append(listener)


def announce_sessions_ended(session_ids: list[str]) -> None:
    """Tell whoever is listening that these sessions are over. For a caller that ended them itself, inside a transaction of its own."""
    if not session_ids:
        return
    for listener in list(_listeners):
        try:
            listener(session_ids)
        except Exception:  # noqa: BLE001 — ending a session must not fail on who is listening
            logger.exception("A listener for ended sessions failed")


def _lifetime() -> timedelta:
    return timedelta(minutes=settings.access_token_expire_minutes)


def start_session(db: Session, user: User, now: datetime | None = None) -> AuthSession:
    """A new session for a sign-in. Committed: the token that names it is about to leave."""
    now = now or datetime.utcnow()
    session = AuthSession(
        id=secrets.token_urlsafe(32),
        user_id=user.id,
        created_at=now,
        expires_at=now + _lifetime(),
    )
    db.add(session)
    db.commit()
    return session


def live_session(db: Session, session_id: str | None, user_id: int, now: datetime | None = None) -> AuthSession | None:
    """The session, if it is this account's and has neither been ended nor run out."""
    if not session_id or not isinstance(session_id, str):
        return None
    now = now or datetime.utcnow()
    session = db.query(AuthSession).filter(AuthSession.id == session_id).first()
    if session is None or session.user_id != user_id:
        return None
    if session.revoked_at is not None or session.expires_at <= now:
        return None
    return session


def token_session_is_live(db: Session, payload: dict | None, now: datetime | None = None) -> bool:
    """Whether the session a decoded token names is still good.

    A token with no "sid" names no session and is never good: that is every
    cookie issued before sessions existed, which have to sign in once, and
    anything forged to look like one.
    """
    if not payload:
        return False
    try:
        user_id = int(payload.get("sub"))
    except (TypeError, ValueError):
        return False
    return live_session(db, payload.get("sid"), user_id, now) is not None


def extend_session(db: Session, session_id: str, now: datetime | None = None) -> bool:
    """Move a live session's end on by a full lifetime, as its cookie is renewed."""
    now = now or datetime.utcnow()
    session = db.query(AuthSession).filter(AuthSession.id == session_id).first()
    if session is None or session.revoked_at is not None or session.expires_at <= now:
        return False
    session.expires_at = now + _lifetime()
    db.commit()
    return True


def end_session(db: Session, session_id: str | None, now: datetime | None = None) -> bool:
    """End one session (signing out). Committed before returning. True if it was live."""
    if not session_id or not isinstance(session_id, str):
        return False
    now = now or datetime.utcnow()
    session = db.query(AuthSession).filter(AuthSession.id == session_id).first()
    if session is None:
        return False
    was_live = session.revoked_at is None and session.expires_at > now
    if session.revoked_at is None:
        session.revoked_at = now
        db.commit()
    announce_sessions_ended([session.id])
    return was_live


def end_user_sessions(db: Session, user_id: int, *, keep: str | None = None, now: datetime | None = None) -> int:
    """End every session of an account, but for `keep` (the one doing the asking).

    For a changed or reset password, and an account switched off or removed.
    Committed before returning. Answers how many were ended.
    """
    now = now or datetime.utcnow()
    query = db.query(AuthSession).filter(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
    if keep:
        query = query.filter(AuthSession.id != keep)
    ended = [row.id for row in query.all()]
    if ended:
        db.query(AuthSession).filter(AuthSession.id.in_(ended)).update({AuthSession.revoked_at: now}, synchronize_session=False)
    db.commit()
    announce_sessions_ended(ended)
    # A one-time sign-in code asked for before the password changed must not
    # outlive the sessions that could ask for it.
    from app.services import handover

    handover.forget_user(user_id)
    return len(ended)


def clear_ended_sessions(db: Session, now: datetime | None = None) -> int:
    """Remove the rows of sessions that ended more than a week ago."""
    cutoff = (now or datetime.utcnow()) - timedelta(days=ENDED_SESSION_KEEP_DAYS)
    removed = (
        db.query(AuthSession)
        .filter((AuthSession.expires_at < cutoff) | ((AuthSession.revoked_at.isnot(None)) & (AuthSession.revoked_at < cutoff)))
        .delete(synchronize_session=False)
    )
    db.commit()
    return removed
