import logging
import os
import threading
import time
from pathlib import Path
from typing import Optional

import requests
from dotenv import load_dotenv



logger = logging.getLogger(__name__)

ROOT_ENV_PATH = Path(__file__).resolve().parents[3] / ".env"
load_dotenv(ROOT_ENV_PATH)

# Adjacent's own contact address, for services that ask who is calling.
PROJECT_CONTACT = "adjacentmusic@yahoo.com"


def operator_contact() -> str:
    """The install's own MusicBrainz contact, if it gave a real one.

    The deploy guides' `you@example.com` placeholder counts as none."""
    value = (os.getenv("MUSICBRAINZ_EMAIL") or "").strip()
    return "" if not value or "example.com" in value else value


# MusicBrainz asks for a real contact in the User-Agent and throttles or
# blocks the placeholder ones. An install can name its own with
# MUSICBRAINZ_EMAIL; otherwise the project's address is sent, so lookups work
# out of the box.
EMAIL = operator_contact() or PROJECT_CONTACT

MUSICBRAINZ_BASE_URL = "https://musicbrainz.org/ws/2"
USER_AGENT = f"Adjacent/1.0 ( {EMAIL} )"

session = requests.Session()
session.headers.update({
    "User-Agent": USER_AGENT,
})

# One request per second, shared by the backfill thread and the manual
# lookup: the three searches a track can take used to go out back to back.
MIN_REQUEST_INTERVAL_SECONDS = 1.1
_rate_limit_lock = threading.Lock()
_last_request_at = 0.0


def contact_configured() -> bool:
    return bool(EMAIL) and "example.com" not in EMAIL  # always true while PROJECT_CONTACT is set


def _respect_rate_limit() -> None:
    global _last_request_at

    with _rate_limit_lock:
        elapsed = time.monotonic() - _last_request_at
        if elapsed < MIN_REQUEST_INTERVAL_SECONDS:
            time.sleep(MIN_REQUEST_INTERVAL_SECONDS - elapsed)
        _last_request_at = time.monotonic()


def _normalize(value: Optional[str]) -> str:
    if not value:
        return ""
    return " ".join(value.lower().split()).strip()


def _title_flags(title: str) -> set[str]:
    flags = set()
    lowered = _normalize(title)

    for keyword in ["instrumental", "remix", "live", "acoustic", "edit"]:
        if keyword in lowered:
            flags.add(keyword)

    return flags


def _score_recording(recording: dict, title: str, artist: str) -> int:
    score = 0

    wanted_title = _normalize(title)
    wanted_artist = _normalize(artist)

    recording_title = _normalize(recording.get("title"))
    artist_credit = " ".join(
        credit.get("name", "")
        for credit in recording.get("artist-credit", [])
        if isinstance(credit, dict)
    )
    recording_artist = _normalize(artist_credit)

    if recording_title == wanted_title:
        score += 100
    elif wanted_title and wanted_title in recording_title:
        score += 50

    if recording_artist == wanted_artist:
        score += 100
    elif wanted_artist and wanted_artist in recording_artist:
        score += 50

    wanted_flags = _title_flags(title)
    recording_flags = _title_flags(recording.get("title", ""))

    for flag in wanted_flags:
        if flag in recording_flags:
            score += 25

    if wanted_flags != recording_flags:
        score -= 10 * len(wanted_flags.symmetric_difference(recording_flags))

    return score


class Unavailable(RuntimeError):
    """MusicBrainz did not answer: busy, or out of reach. Not the same as
    an answer of "nothing found", and not to be remembered as one."""


def _get_json(path: str, params: dict) -> Optional[dict]:
    """One call to MusicBrainz at the pace it asks for. None when it knows
    nothing by that name or id. Raises Unavailable when it is still busy
    after five patient tries (it sheds load with a 503, often, and says
    how long to wait) or cannot be reached."""
    attempts = 5
    problem = "no answer"
    for attempt in range(1, attempts + 1):
        try:
            _respect_rate_limit()
            response = session.get(f"{MUSICBRAINZ_BASE_URL}/{path}", params={**params, "fmt": "json"}, timeout=20)
            if response.status_code in (400, 404):
                return None
            if response.status_code in (429, 502, 503, 504):
                problem = f"HTTP {response.status_code}"
                try:
                    wait = float(response.headers.get("Retry-After") or 0)
                except ValueError:
                    wait = 0.0
                if attempt < attempts:
                    time.sleep(min(max(wait, 2.0 * attempt), 15.0))
                continue
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else None
        except (requests.RequestException, ValueError) as error:
            problem = type(error).__name__
            logger.info("MusicBrainz call failed (attempt %s/%s): %s", attempt, attempts, problem)
            if attempt < attempts:
                time.sleep(1.5 * attempt)
    raise Unavailable(problem)


def _phrase(text: str) -> str:
    """Text for the inside of a quoted search phrase."""
    return str(text).replace("\\", "\\\\").replace('"', '\\"')


def search_releases(album: str, artist: Optional[str] = None, track_count: Optional[int] = None, limit: int = 10) -> list[dict]:
    """Releases called `album`, by `artist` when one is known, with that
    many tracks on them or on one of their discs."""
    query = f'release:"{_phrase(album)}"'
    if artist:
        query += f' AND artist:"{_phrase(artist)}"'
    if track_count:
        query += f" AND (tracks:{int(track_count)} OR tracksmedium:{int(track_count)})"
    data = _get_json("release", {"query": query, "limit": limit})
    return [release for release in (data or {}).get("releases", []) if isinstance(release, dict)]


def release_with_tracks(release_id: str) -> Optional[dict]:
    """A release with its discs, their tracks and lengths, and its group
    (which knows the year the record first came out)."""
    return _get_json(f"release/{release_id}", {"inc": "recordings+artist-credits+release-groups+media"})


def releases_by_lengths(lengths: list[float]) -> list[dict]:
    """Releases with a disc whose tracks run these lengths, in this order.

    MusicBrainz matches a compact disc by its table of contents: where each
    track starts, in seventy-fifths of a second. One is made here from the
    lengths, and nothing else is sent: no name, no file.
    """
    starts = [150]
    for seconds in lengths:
        starts.append(starts[-1] + max(int(round(float(seconds) * 75)), 1))
    table = " ".join(str(number) for number in [1, len(lengths), starts[-1]] + starts[:-1])
    data = _get_json(
        "discid/-",
        {"toc": table, "cdstubs": "no", "media-format": "all", "inc": "recordings+artist-credits+release-groups"},
    )
    return [release for release in (data or {}).get("releases", []) if isinstance(release, dict)]


def search_recordings(title: str, artist: str, limit: int = 5) -> list[dict]:
    """Recordings called `title` credited to `artist`."""
    data = _get_json("recording", {"query": f'recording:"{_phrase(title)}" AND artist:"{_phrase(artist)}"', "limit": limit})
    return [recording for recording in (data or {}).get("recordings", []) if isinstance(recording, dict)]


def recording_by_id(recording_id: str) -> Optional[dict]:
    return _get_json(f"recording/{recording_id}", {"inc": "artist-credits"})


def _search_recordings(query: str) -> list[dict]:
    attempts = 2

    for attempt in range(1, attempts + 1):
        try:
            _respect_rate_limit()
            response = session.get(
                f"{MUSICBRAINZ_BASE_URL}/recording",
                params={
                    "query": query,
                    "fmt": "json",
                    "limit": 5,
                },
                timeout=15,
            )
            response.raise_for_status()

            data = response.json()
            return data.get("recordings", [])

        except requests.RequestException as error:
            logger.warning(f"MusicBrainz lookup failed (attempt {attempt}/{attempts}): {error}")

            if attempt < attempts:
                time.sleep(1.5 * attempt)

    return []


def find_recording_mbid(
    title: Optional[str],
    artist: Optional[str],
    raw_title: Optional[str] = None,
    raw_artist: Optional[str] = None,
) -> Optional[str]:
    normalized_title = title or ""
    normalized_artist = artist or ""
    raw_title_value = raw_title or normalized_title
    raw_artist_value = raw_artist or normalized_artist

    if not normalized_title or not normalized_artist:
        return None

    raw_query = f'recording:"{raw_title_value}" AND artist:"{raw_artist_value}"'
    normalized_query = f'recording:"{normalized_title}" AND artist:"{normalized_artist}"'
    loose_query = f"{normalized_title} {normalized_artist}"

    search_attempts = []

    search_attempts.append(
        {
            "query": raw_query,
            "score_title": raw_title_value,
            "score_artist": raw_artist_value,
        }
    )

    if _normalize(raw_query) != _normalize(normalized_query):
        search_attempts.append(
            {
                "query": normalized_query,
                "score_title": normalized_title,
                "score_artist": normalized_artist,
            }
        )

    if _normalize(loose_query) not in {
        _normalize(raw_query),
        _normalize(normalized_query),
    }:
        search_attempts.append(
            {
                "query": loose_query,
                "score_title": normalized_title,
                "score_artist": normalized_artist,
            }
        )

    for attempt in search_attempts:
        recordings = _search_recordings(attempt["query"])

        if not recordings:
            continue

        best_recording = max(
            recordings,
            key=lambda recording: _score_recording(
                recording,
                attempt["score_title"],
                attempt["score_artist"],
            ),
        )

        return best_recording.get("id")

    return None