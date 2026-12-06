"""One-time sign-in codes: a device that is signed in lets another one in.

A watch has no keyboard worth the name, and a television has a worse one.
A device that is already signed in asks for a code, hands it across by
whatever private road it has (a phone to its own watch), and the other
device redeems it for a session of its own. The new session is separate from
the one that asked: either can be ended without the other.

A code is good for two minutes and for one use. Only its hash is kept, and
only in memory: the server is one process (the playback hub is in-process
for the same reason), and a code that does not survive a restart is no loss.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time

CODE_LIFETIME_SECONDS = 120
# A device asking again before the last code was used replaces the oldest;
# nobody needs more than a handful alive at once.
MAX_LIVE_CODES_PER_USER = 5

_lock = threading.Lock()
# sha256(code) -> (user id, expiry on the monotonic clock)
_codes: dict[str, tuple[int, float]] = {}


def _digest(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _sweep(now: float) -> None:
    for key in [key for key, (_user_id, expires_at) in _codes.items() if expires_at <= now]:
        del _codes[key]


def issue(user_id: int, now: float | None = None) -> str:
    """A fresh code for this user. The caller has already been authenticated."""
    now = time.monotonic() if now is None else now
    code = secrets.token_urlsafe(32)
    with _lock:
        _sweep(now)
        mine = sorted((expires_at, key) for key, (owner, expires_at) in _codes.items() if owner == user_id)
        while len(mine) >= MAX_LIVE_CODES_PER_USER:
            _expires_at, oldest = mine.pop(0)
            del _codes[oldest]
        _codes[_digest(code)] = (user_id, now + CODE_LIFETIME_SECONDS)
    return code


def redeem(code: str, now: float | None = None) -> int | None:
    """The user a live code belongs to, and the code is spent; None otherwise."""
    now = time.monotonic() if now is None else now
    with _lock:
        _sweep(now)
        entry = _codes.pop(_digest(code or ""), None)
    return entry[0] if entry else None


def forget_user(user_id: int) -> None:
    """Drop every code a user has outstanding (their sessions were just ended)."""
    with _lock:
        for key in [key for key, (owner, _expires_at) in _codes.items() if owner == user_id]:
            del _codes[key]


def clear() -> None:
    with _lock:
        _codes.clear()
