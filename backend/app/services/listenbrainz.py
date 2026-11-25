"""ListenBrainz, read-only: what MusicBrainz and ListenBrainz know about the
recordings and artists in the library.

No key and no account: every call here is a public read. Nothing about the
people using this server is sent, only MusicBrainz identifiers of music in
the library. ListenBrainz asks two things of clients, and both are kept:
a User-Agent that says who is calling (the one MusicBrainz lookups already
send) and no more than about one request a second.

Four questions, each answered for many identifiers at once where the service
allows it:

  * recording_metadata   genres (MusicBrainz tags, with votes) at recording,
                         album and artist level, and the artists' identifiers
  * recording_popularity how many plays ListenBrainz has counted
  * similar_artists      artists played in the same sittings
  * similar_recordings   recordings played in the same sittings

Every function returns a `Result`: `ok` with the data, or not ok with a
reason, `rate_limited` when the service asked us to slow down. Nothing here
raises on a network failure.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

import requests

from app.services.musicbrainz import USER_AGENT

logger = logging.getLogger(__name__)

API_BASE_URL = "https://api.listenbrainz.org/1"
LABS_BASE_URL = "https://labs.api.listenbrainz.org"
# The similarity datasets are published per "algorithm": how far back the
# listening sessions go and how they are counted. This is the long-window
# one, which has the widest coverage.
SIMILARITY_ALGORITHM = "session_based_days_9000_session_300_contribution_5_threshold_15_limit_50_skip_30"

# Recordings per metadata or popularity request (the service takes 1,000;
# smaller requests answer faster and lose less to one failure).
METADATA_BATCH = 500
# Seed recordings per similar-recordings request, at most. Results come back
# tagged with their seed, but a neighbour two seeds share is given to only
# one of them, so the caller only puts recordings that are unlikely to share
# any into one request (music_data.mixed_batches).
SIMILAR_RECORDINGS_BATCH = 5

MIN_REQUEST_INTERVAL_SECONDS = 1.05
REQUEST_TIMEOUT_SECONDS = 60
RATE_LIMIT_RETRIES = 3
RATE_LIMIT_WAIT_CAP_SECONDS = 30

_session = requests.Session()
_session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
_rate_lock = threading.Lock()
_next_allowed_at = 0.0


@dataclass
class Result:
    ok: bool
    data: Any = None
    error: str | None = None
    rate_limited: bool = False


def _wait_for_turn() -> None:
    global _next_allowed_at
    with _rate_lock:
        now = time.monotonic()
        if now < _next_allowed_at:
            time.sleep(_next_allowed_at - now)
        _next_allowed_at = time.monotonic() + MIN_REQUEST_INTERVAL_SECONDS


def _hold_off(seconds: float) -> None:
    """The service said how long until it will listen again."""
    global _next_allowed_at
    with _rate_lock:
        _next_allowed_at = max(_next_allowed_at, time.monotonic() + max(0.0, seconds))


def _reset_in(response) -> float:
    try:
        return float(response.headers.get("X-RateLimit-Reset-In") or 0)
    except (TypeError, ValueError):
        return 0.0


def _request(method: str, url: str, *, json_body: Any = None, params: dict | None = None) -> Result:
    for attempt in range(RATE_LIMIT_RETRIES + 1):
        _wait_for_turn()
        try:
            response = _session.request(method, url, json=json_body, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
        except requests.RequestException as error:
            return Result(False, error=f"network: {error.__class__.__name__}")

        if response.status_code == 429:
            wait = min(_reset_in(response) or 5.0 * (attempt + 1), RATE_LIMIT_WAIT_CAP_SECONDS)
            _hold_off(wait)
            if attempt == RATE_LIMIT_RETRIES:
                return Result(False, error="rate_limited", rate_limited=True)
            continue

        # Spent the window's allowance: the next call waits it out instead of
        # earning a 429.
        if response.headers.get("X-RateLimit-Remaining") == "0":
            _hold_off(min(_reset_in(response), RATE_LIMIT_WAIT_CAP_SECONDS))

        if response.status_code >= 500:
            return Result(False, error=f"server: {response.status_code}")
        if response.status_code >= 400:
            return Result(False, error=f"refused: {response.status_code}")
        try:
            return Result(True, data=response.json())
        except ValueError:
            return Result(False, error="not_json")
    return Result(False, error="rate_limited", rate_limited=True)


def _clean_ids(ids) -> list[str]:
    seen: list[str] = []
    for value in ids or []:
        value = (value or "").strip()
        if value and value not in seen:
            seen.append(value)
    return seen


def recording_metadata(recording_mbids: list[str]) -> Result:
    """{mbid: {"artists": [{"mbid", "name"}], "tags": {"recording": [...],
    "release_group": [...], "artist": [...]}}} for the recordings known.

    Each tag is {"tag", "count", "genre": bool, "artist_mbid"?}; `genre` is
    true when MusicBrainz lists the tag as a genre.
    """
    ids = _clean_ids(recording_mbids)
    if not ids:
        return Result(True, data={})
    result = _request("POST", f"{API_BASE_URL}/metadata/recording/", json_body={"recording_mbids": ids, "inc": "artist tag release"})
    if not result.ok:
        return result
    out: dict[str, dict] = {}
    for mbid, item in (result.data or {}).items():
        if not isinstance(item, dict):
            continue
        artists = [
            {"mbid": artist.get("artist_mbid"), "name": artist.get("name")}
            for artist in ((item.get("artist") or {}).get("artists") or [])
            if artist.get("artist_mbid") and artist.get("name")
        ]
        tags: dict[str, list[dict]] = {}
        for level in ("recording", "release_group", "artist"):
            rows = []
            for tag in ((item.get("tag") or {}).get(level) or []):
                name = (tag.get("tag") or "").strip()
                if not name:
                    continue
                row = {"tag": name, "count": int(tag.get("count") or 0), "genre": bool(tag.get("genre_mbid"))}
                if tag.get("artist_mbid"):
                    row["artist_mbid"] = tag["artist_mbid"]
                rows.append(row)
            tags[level] = rows
        out[mbid] = {"artists": artists, "tags": tags}
    return Result(True, data=out)


def recording_popularity(recording_mbids: list[str]) -> Result:
    """{mbid: plays counted} for the recordings ListenBrainz has plays for."""
    ids = _clean_ids(recording_mbids)
    if not ids:
        return Result(True, data={})
    result = _request("POST", f"{API_BASE_URL}/popularity/recording", json_body={"recording_mbids": ids})
    if not result.ok:
        return result
    out: dict[str, int] = {}
    for item in result.data or []:
        if isinstance(item, dict) and item.get("recording_mbid") and item.get("total_listen_count"):
            out[item["recording_mbid"]] = int(item["total_listen_count"])
    return Result(True, data=out)


def _scored(rows: list[tuple[str, str, float]]) -> list[dict]:
    """Raw play-together counts to 0–1 within one seed's list.

    The counts fall away steeply (the nearest neighbour is often fifty times
    the fiftieth), so the square root of the share is kept: 1.0 for the
    nearest, about 0.14 for one a fiftieth as strong.
    """
    top = max((score for _mbid, _name, score in rows), default=0.0)
    if top <= 0:
        return [{"mbid": mbid, "name": name, "score": 0.5} for mbid, name, _score in rows]
    return [{"mbid": mbid, "name": name, "score": round((score / top) ** 0.5, 4)} for mbid, name, score in rows]


def similar_artists(artist_mbid: str) -> Result:
    """[{"mbid", "name", "score"}] nearest first, for one artist."""
    artist_mbid = (artist_mbid or "").strip()
    if not artist_mbid:
        return Result(True, data=[])
    result = _request(
        "GET",
        f"{LABS_BASE_URL}/similar-artists/json",
        params={"artist_mbids": artist_mbid, "algorithm": SIMILARITY_ALGORITHM},
    )
    if result.ok and isinstance(result.data, list):
        rows = [
            (row.get("artist_mbid"), row.get("name"), float(row.get("score") or 0))
            for row in result.data
            if isinstance(row, dict) and row.get("artist_mbid") and row.get("name") and row.get("artist_mbid") != artist_mbid
        ]
        rows.sort(key=lambda row: -row[2])
        return Result(True, data=_scored(rows))
    if result.rate_limited:
        return result
    # The datasets behind that address are republished from time to time. The
    # documented radio endpoint answers the same question without scores.
    fallback = _request(
        "GET",
        f"{API_BASE_URL}/lb-radio/artist/{artist_mbid}",
        params={"mode": "easy", "max_similar_artists": 25, "max_recordings_per_artist": 1, "pop_begin": 0, "pop_end": 100},
    )
    if not fallback.ok:
        return fallback
    names: list[dict] = []
    for mbid, recordings in (fallback.data or {}).items():
        if mbid == artist_mbid or not recordings:
            continue
        name = (recordings[0] or {}).get("similar_artist_name")
        if name:
            names.append({"mbid": mbid, "name": name, "score": 0.6})
    return Result(True, data=names)


def similar_recordings(recording_mbids: list[str]) -> Result:
    """{seed mbid: [{"mbid", "name", "artist", "score"}]} nearest first."""
    ids = _clean_ids(recording_mbids)
    if not ids:
        return Result(True, data={})
    result = _request(
        "POST",
        f"{LABS_BASE_URL}/similar-recordings/json",
        json_body=[{"recording_mbids": ids, "algorithm": SIMILARITY_ALGORITHM}],
    )
    if not result.ok:
        return result
    grouped: dict[str, list[tuple[str, str, float, str]]] = {}
    for row in result.data or []:
        if not isinstance(row, dict):
            continue
        seed, mbid = row.get("reference_mbid"), row.get("recording_mbid")
        if not seed or not mbid or seed == mbid:
            continue
        grouped.setdefault(seed, []).append((mbid, row.get("recording_name") or "", float(row.get("score") or 0), row.get("artist_credit_name") or ""))
    out: dict[str, list[dict]] = {}
    for seed, rows in grouped.items():
        rows.sort(key=lambda row: -row[2])
        scored = _scored([(mbid, name, score) for mbid, name, score, _artist in rows])
        for item, (_mbid, _name, _score, artist) in zip(scored, rows):
            item["artist"] = artist
        out[seed] = scored
    return Result(True, data=out)
