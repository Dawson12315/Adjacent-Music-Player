from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String

from app.db import Base


class AuthSession(Base):
    """One sign-in, as the server remembers it.

    The session cookie is a signed token, and a signed token is good until
    it expires whoever is holding it: signing out used to clear the browser's
    copy and nothing else, so a copy taken beforehand went on working. Each
    sign-in now has a row here, the token carries the row's id ("sid"), and a
    token is only as good as its row: signing out marks the row revoked, and
    every copy of that session's token stops with it.

    The id is random and is the only thing that names the session. A renewed
    token (see middleware/session_refresh.py) keeps the id and moves
    `expires_at` on, so revoking the session revokes every token ever issued
    for it, older ones included.
    """

    __tablename__ = "auth_sessions"

    id = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    # When the session ends if it is not renewed, in UTC like every other time here.
    expires_at = Column(DateTime, nullable=False)
    # Set when the session is ended on purpose: signed out, or the account's
    # password changed, or the account was switched off. Never cleared.
    revoked_at = Column(DateTime, nullable=True)

    __table_args__ = (Index("ix_auth_sessions_expires", "expires_at"),)
