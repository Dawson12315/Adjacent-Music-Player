"""Music data: genres, similar artists and similar tracks for the library,
from MusicBrainz and ListenBrainz (services/listenbrainz.py).

One job, three phases, each picking up where the last run stopped:

  1. genres      every track with a MusicBrainz id is looked up, hundreds per
                 request: its genres (song and album first, the artist's only
                 when those are thin), its artists' identifiers, and how many
                 plays the catalogue has counted for it
  2. artists     each artist's nearest artists, one request per artist
  3. tracks      similar tracks, for the tracks the catalogue has plays for,
                 most-played first

A track whose genres someone set by hand is never given genres here (see
`Track.genres_set_by`); it still gets its identifiers and its neighbours.

Rows carried over from the enrichment this replaced (db_migrations) are
swapped out as the new data arrives, track by track and artist by artist, so
nothing goes dark in between, and whatever is left of them is deleted once a
run has covered the whole library's genres and artists.

The job runs nightly and can be started from Settings. It needs no key and
sends nothing about the people using the server.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from sqlalchemy import func, or_

from app.db import SessionLocal
from app.db_migrations import RETIRED_SOURCE
from app.models.app_setting import AppSetting
from app.models.music_similarity import SOURCE_LISTENBRAINZ, ArtistLookup, ArtistSimilarity, TrackSimilarity
from app.models.track import Track
from app.models.track_artist import TrackArtist
from app.models.track_genre import GENRES_SET_BY_ADMIN, TrackGenre
from app.services import listenbrainz
from app.services.job_locking import JobHeartbeat, release_job_lock, try_acquire_job_lock
from app.services.metadata_normalizer import normalize_genre_list
from app.services.recommendations.genre_utils import is_non_genre_tag, map_genre_to_family, normalize_genre_name
from app.utils.artist_normalization import normalize_artist_name

logger = logging.getLogger(__name__)

JOB_NAME = "music_data"
DEFAULT_TIME = "02:00"
# One run works for at most this long; the rest waits for the next night.
RUN_BUDGET_SECONDS = 75 * 60

SOURCE_GENRES = "musicbrainz"
# Rows carried over from the enrichment this job replaced keep that source's
# name (db_migrations knows it) until this job has done its work; then they
# are deleted (see `remove_retired_rows`).
FETCHED_SOURCES = (SOURCE_GENRES, RETIRED_SOURCE)
# How long an answer stands before it is asked for again.
GENRES_RECHECK = timedelta(days=120)
SIMILAR_ARTISTS_RECHECK = timedelta(days=45)
SIMILAR_TRACKS_RECHECK = timedelta(days=90)

# Genres kept per track, and how many song-or-album genres are enough that
# the artist's are not needed. A song's own genres say more about it than its
# artist's, which is the point of asking per track.
MAX_GENRES_PER_TRACK = 6
ENOUGH_SPECIFIC_GENRES = 3
LEVEL_SHARES = {"recording": 1.0, "release_group": 0.9, "artist": 0.6}

# The catalogue only has similar tracks for recordings people have played.
# Below this many counted plays it almost never does, so the request is saved.
SIMILAR_TRACKS_MIN_LISTENS = 250
SIMILAR_TRACKS_KEPT = 30
SIMILAR_ARTISTS_KEPT = 100
# A phase gives up for the night after this many failed requests in a row.
FAILURES_BEFORE_GIVING_UP = 4

_guard = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()
_progress = {
    "is_running": False,
    "phase": None,
    "done": 0,
    "total": 0,
    "started_at": None,
    "finished_at": None,
    "last_error": None,
    "last_summary": None,
}


def _set(**changes) -> None:
    with _guard:
        _progress.update(changes)


def get_progress() -> dict:
    with _guard:
        return dict(_progress)


def music_data_settings() -> tuple[bool, str]:
    """(enabled, nightly time) from the settings row; on unless switched off."""
    db = SessionLocal()
    try:
        row = db.query(AppSetting).first()
        enabled = True if row is None else getattr(row, "music_data_enabled", True) is not False
        at = (row and getattr(row, "music_data_time", None)) or DEFAULT_TIME
        return enabled, at
    finally:
        db.close()


# ---------------------------------------------------------------------- genres


def genres_from_tags(tags: dict) -> list[tuple[str, int]]:
    """(genre name as Adjacent stores it, weight 1–100), strongest first.

    Only tags MusicBrainz lists as genres are used, so "seen live" and
    decades never arrive. Within a level a tag's weight is its share of the
    most-voted tag's votes; a song's own tags outrank its album's, and the
    artist's are added only when those two give fewer than three genres.
    """
    scores: dict[str, tuple[str, float]] = {}

    def add(level: str) -> None:
        rows = [row for row in (tags.get(level) or []) if row.get("genre") and (row.get("count") or 0) > 0]
        if not rows:
            return
        top = max(row["count"] for row in rows)
        for row in rows:
            names = normalize_genre_list(row["tag"])
            if not names or is_non_genre_tag(names[0]):
                continue
            score = LEVEL_SHARES[level] * (row["count"] / top)
            key = names[0].casefold()
            if key not in scores or score > scores[key][1]:
                scores[key] = (names[0], score)

    add("recording")
    add("release_group")
    if len(scores) < ENOUGH_SPECIFIC_GENRES:
        add("artist")
    ranked = sorted(scores.values(), key=lambda item: (-item[1], item[0]))[:MAX_GENRES_PER_TRACK]
    return [(name, max(1, round(score * 100))) for name, score in ranked]


def _letters(value: str | None) -> str:
    return "".join(ch for ch in (value or "").casefold() if ch.isalnum())


def from_the_file(genre: str | None, raw_genre: str | None) -> bool:
    """Whether a stored genre is the file's own tag or a piece of it.

    Earlier versions read the tag differently ("Hip-Hop/Rap" became two
    genres, "Rock & Roll" became "Rock" and "Roll"), so a row is the file's
    when its letters appear in the tag's letters, not only when it equals
    today's reading of it.
    """
    piece = _letters(genre)
    return bool(piece) and piece in _letters(raw_genre)


def apply_genres(db, track: Track, genres: list[tuple[str, int]]) -> bool:
    """Put the catalogue's genres on a track, in place of earlier fetched
    ones. The file's own genres stay; hand-set genres are never touched.
    Returns whether anything was written."""
    if track.genres_set_by == GENRES_SET_BY_ADMIN or not genres:
        return False
    rows = db.query(TrackGenre).filter(TrackGenre.track_id == track.id).all()
    kept: set[str] = set()
    for row in rows:
        key = (row.genre or "").casefold()
        if row.source in FETCHED_SOURCES:
            db.delete(row)
        else:
            # The file's own genres stay. (Every row has a source: the ones
            # from before sources were recorded were sorted out at upgrade.)
            kept.add(key)
    db.flush()
    for name, weight in genres:
        if name.casefold() in kept:
            continue
        db.add(TrackGenre(track_id=track.id, genre=name, weight=weight, source=SOURCE_GENRES))
        kept.add(name.casefold())
    if not track.genre:
        track.genre = genres[0][0]
    return True


def _credited_keys(db, track_ids: list[int]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = defaultdict(list)
    for track_id, name in db.query(TrackArtist.track_id, TrackArtist.artist_name).filter(TrackArtist.track_id.in_(track_ids)):
        key = normalize_artist_name(name or "")
        if key and key not in out[track_id]:
            out[track_id].append(key)
    return out


def refresh_genres(db, *, heartbeat=None, stop=None, deadline: float | None = None) -> dict:
    """Phase 1. Ask about every track not asked recently, in batches."""
    cutoff = datetime.utcnow() - GENRES_RECHECK
    pending = (
        db.query(Track.id)
        .filter(
            Track.musicbrainz_recording_id.isnot(None),
            or_(Track.music_data_checked_at.is_(None), Track.music_data_checked_at < cutoff),
        )
        .order_by(Track.id.asc())
    )
    track_ids = [row[0] for row in pending]
    _set(phase="genres", done=0, total=len(track_ids))
    summary = {"tracks_asked": 0, "tracks_known": 0, "tracks_given_genres": 0, "stopped": None}
    votes: dict[str, Counter] = defaultdict(Counter)
    names: dict[str, str] = {}
    failures = 0

    for start in range(0, len(track_ids), listenbrainz.METADATA_BATCH):
        if stop is not None and stop():
            summary["stopped"] = "stopped"
            break
        if deadline is not None and time.monotonic() > deadline:
            summary["stopped"] = "budget"
            break
        if heartbeat is not None:
            heartbeat.tick()
        chunk = track_ids[start : start + listenbrainz.METADATA_BATCH]
        tracks = db.query(Track).filter(Track.id.in_(chunk)).all()
        mbids = [track.musicbrainz_recording_id for track in tracks]
        metadata = listenbrainz.recording_metadata(mbids)
        if not metadata.ok:
            failures += 1
            summary["last_error"] = metadata.error
            if metadata.rate_limited or failures >= FAILURES_BEFORE_GIVING_UP:
                summary["stopped"] = metadata.error
                break
            continue
        failures = 0
        popularity = listenbrainz.recording_popularity(mbids)
        plays = popularity.data if popularity.ok else None
        credited = _credited_keys(db, chunk)
        now = datetime.utcnow()
        for track in tracks:
            known = metadata.data.get(track.musicbrainz_recording_id)
            track.music_data_checked_at = now
            if plays is not None:
                track.listen_count = plays.get(track.musicbrainz_recording_id)
            summary["tracks_asked"] += 1
            if not known:
                continue
            summary["tracks_known"] += 1
            if apply_genres(db, track, genres_from_tags(known["tags"])):
                summary["tracks_given_genres"] += 1
            # Which catalogue artist is which library artist: a name that
            # matches is strong evidence; the only artist on both sides of a
            # one-artist track is weaker, and needs a second track to agree.
            keys = credited.get(track.id) or ([normalize_artist_name(track.artist)] if track.artist else [])
            keys = [key for key in keys if key]
            artists = known["artists"]
            for artist in artists:
                key = normalize_artist_name(artist["name"])
                if key and key in keys:
                    votes[key][artist["mbid"]] += 3
                    names.setdefault(key, artist["name"])
            if len(artists) == 1 and len(keys) == 1 and normalize_artist_name(artists[0]["name"]) != keys[0]:
                votes[keys[0]][artists[0]["mbid"]] += 1
                names.setdefault(keys[0], track.artist or artists[0]["name"])
        db.commit()
        _set(done=min(start + len(chunk), len(track_ids)))

    summary["artists_identified"] = _store_artist_ids(db, votes, names)
    return summary


def _store_artist_ids(db, votes: dict[str, Counter], names: dict[str, str]) -> int:
    stored = 0
    for key, counts in votes.items():
        mbid, weight = counts.most_common(1)[0]
        if weight < 2:
            continue
        row = db.get(ArtistLookup, key)
        if row is None:
            db.add(ArtistLookup(artist_key=key, artist_name=names.get(key, key), mbid=mbid))
            stored += 1
        elif row.mbid != mbid and (row.mbid is None or weight >= 3):
            row.mbid = mbid
            row.similar_checked_at = None
            stored += 1
    db.commit()
    return stored


# --------------------------------------------------------------------- artists


def _artist_track_counts(db) -> Counter:
    counts: Counter = Counter()
    for name, n in db.query(TrackArtist.artist_name, func.count(TrackArtist.id)).group_by(TrackArtist.artist_name):
        key = normalize_artist_name(name or "")
        if key:
            counts[key] += int(n or 0)
    return counts


def store_similar_artists(db, lookup: ArtistLookup, neighbours: list[dict]) -> int:
    """Replace one artist's list with the catalogue's. An empty answer leaves
    whatever was there."""
    rows: dict[str, dict] = {}
    for item in neighbours[:SIMILAR_ARTISTS_KEPT]:
        key = normalize_artist_name(item.get("name") or "")
        if not key or key == lookup.artist_key or key in rows:
            continue
        rows[key] = item
    if rows:
        db.query(ArtistSimilarity).filter(ArtistSimilarity.source_artist_key == lookup.artist_key).delete(synchronize_session=False)
        now = datetime.utcnow()
        db.add_all(
            ArtistSimilarity(
                source_artist_key=lookup.artist_key,
                source_artist_name=lookup.artist_name,
                similar_artist_key=key,
                similar_artist_name=item["name"],
                match_score=float(item.get("score") or 0.0),
                source_mbid=lookup.mbid,
                similar_mbid=item.get("mbid"),
                source=SOURCE_LISTENBRAINZ,
                updated_at=now,
            )
            for key, item in rows.items()
        )
    lookup.similar_checked_at = datetime.utcnow()
    lookup.similar_count = len(rows)
    return len(rows)


def refresh_similar_artists(db, *, heartbeat=None, stop=None, deadline: float | None = None) -> dict:
    """Phase 2. The artists with the most tracks first."""
    cutoff = datetime.utcnow() - SIMILAR_ARTISTS_RECHECK
    pending = (
        db.query(ArtistLookup)
        .filter(ArtistLookup.mbid.isnot(None), or_(ArtistLookup.similar_checked_at.is_(None), ArtistLookup.similar_checked_at < cutoff))
        .all()
    )
    counts = _artist_track_counts(db)
    pending.sort(key=lambda row: (-counts.get(row.artist_key, 0), row.artist_key))
    _set(phase="artists", done=0, total=len(pending))
    summary = {"artists_asked": 0, "artists_with_neighbours": 0, "stopped": None}
    failures = 0
    for index, lookup in enumerate(pending, start=1):
        if stop is not None and stop():
            summary["stopped"] = "stopped"
            break
        if deadline is not None and time.monotonic() > deadline:
            summary["stopped"] = "budget"
            break
        if heartbeat is not None:
            heartbeat.tick()
        result = listenbrainz.similar_artists(lookup.mbid)
        if not result.ok:
            failures += 1
            summary["last_error"] = result.error
            if result.rate_limited or failures >= FAILURES_BEFORE_GIVING_UP:
                summary["stopped"] = result.error
                break
            continue
        failures = 0
        summary["artists_asked"] += 1
        if store_similar_artists(db, lookup, result.data or []):
            summary["artists_with_neighbours"] += 1
        db.commit()
        _set(done=index)
    return summary


# ---------------------------------------------------------------------- tracks


def _track_key(artist: str | None, title: str | None) -> str:
    return f"{normalize_artist_name(artist or '')}::{normalize_artist_name(title or '')}"


def library_lookups(db) -> tuple[dict[str, list[int]], dict[str, int]]:
    """(recording id → track ids, "artist::title" → track id) for the library."""
    by_mbid: dict[str, list[int]] = defaultdict(list)
    by_name: dict[str, int] = {}
    for track_id, mbid, artist, title in db.query(Track.id, Track.musicbrainz_recording_id, Track.artist, Track.title):
        if mbid:
            by_mbid[mbid].append(track_id)
        if artist and title:
            by_name.setdefault(_track_key(artist, title), track_id)
    return by_mbid, by_name


def store_similar_tracks(db, track_id: int, neighbours: list[dict], by_mbid: dict, by_name: dict) -> int:
    """Replace one track's list with the catalogue's matches that are in the
    library. An answer with no match in the library leaves what was there."""
    best: dict[int, float] = {}
    for item in neighbours:
        matches = list(by_mbid.get(item.get("mbid") or "", []))
        named = by_name.get(_track_key(item.get("artist"), item.get("name")))
        if named is not None and named not in matches:
            matches.append(named)
        for other in matches:
            if other != track_id:
                best[other] = max(best.get(other, 0.0), float(item.get("score") or 0.0))
    ranked = sorted(best.items(), key=lambda pair: -pair[1])[:SIMILAR_TRACKS_KEPT]
    if ranked:
        db.query(TrackSimilarity).filter(TrackSimilarity.source_track_id == track_id).delete(synchronize_session=False)
        now = datetime.utcnow()
        db.add_all(
            TrackSimilarity(source_track_id=track_id, similar_track_id=other, match_score=score, source=SOURCE_LISTENBRAINZ, updated_at=now)
            for other, score in ranked
        )
    return len(ranked)


def mixed_batches(pending: list[tuple], size: int) -> list[list[tuple[int, str]]]:
    """Group (track id, recording id, genre, artist) rows into requests of up
    to `size`, no two from the same genre family or the same artist.

    The service answers a request for several recordings with one list, and a
    neighbour two of them share is given to only one. Recordings from
    different families rarely share any (94% of each one's nearest thirty
    survive, measured), where five from one family lose up to a third. So a
    request only ever mixes families; what cannot be mixed is asked alone,
    which is slower and exact. Order within a family is kept, so the
    most-played are still asked first.
    """
    from collections import deque

    queues: dict[str, deque] = {}
    for track_id, mbid, genre, artist in pending:
        artist_key = normalize_artist_name(artist or "")
        family = map_genre_to_family(normalize_genre_name(genre or "")) or f"none:{artist_key}"
        queues.setdefault(family, deque()).append((track_id, mbid, artist_key))
    batches: list[list[tuple[int, str]]] = []
    while queues:
        batch: list[tuple[int, str]] = []
        artists: set[str] = set()
        for family in list(queues):
            queue = queues[family]
            track_id, mbid, artist_key = queue[0]
            if artist_key and artist_key in artists:
                continue
            queue.popleft()
            if not queue:
                del queues[family]
            batch.append((track_id, mbid))
            artists.add(artist_key)
            if len(batch) >= size:
                break
        batches.append(batch)
    return batches


def refresh_similar_tracks(db, *, heartbeat=None, stop=None, deadline: float | None = None) -> dict:
    """Phase 3. The tracks the catalogue has counted the most plays for first."""
    cutoff = datetime.utcnow() - SIMILAR_TRACKS_RECHECK
    pending = (
        db.query(Track.id, Track.musicbrainz_recording_id, Track.genre, Track.artist)
        .filter(
            Track.musicbrainz_recording_id.isnot(None),
            Track.listen_count >= SIMILAR_TRACKS_MIN_LISTENS,
            or_(Track.similar_checked_at.is_(None), Track.similar_checked_at < cutoff),
        )
        .order_by(Track.listen_count.desc(), Track.id.asc())
        .all()
    )
    _set(phase="tracks", done=0, total=len(pending))
    summary = {"tracks_asked": 0, "tracks_with_neighbours": 0, "pairs": 0, "stopped": None}
    if not pending:
        return summary
    by_mbid, by_name = library_lookups(db)
    failures = 0
    done = 0
    for chunk in mixed_batches(pending, listenbrainz.SIMILAR_RECORDINGS_BATCH):
        if stop is not None and stop():
            summary["stopped"] = "stopped"
            break
        if deadline is not None and time.monotonic() > deadline:
            summary["stopped"] = "budget"
            break
        if heartbeat is not None:
            heartbeat.tick()
        result = listenbrainz.similar_recordings([mbid for _track_id, mbid in chunk])
        if not result.ok:
            failures += 1
            summary["last_error"] = result.error
            if result.rate_limited or failures >= FAILURES_BEFORE_GIVING_UP:
                summary["stopped"] = result.error
                break
            continue
        failures = 0
        now = datetime.utcnow()
        for track_id, mbid in chunk:
            kept = store_similar_tracks(db, track_id, (result.data or {}).get(mbid) or [], by_mbid, by_name)
            summary["tracks_asked"] += 1
            summary["pairs"] += kept
            if kept:
                summary["tracks_with_neighbours"] += 1
        db.query(Track).filter(Track.id.in_([track_id for track_id, _mbid in chunk])).update(
            {Track.similar_checked_at: now}, synchronize_session=False
        )
        db.commit()
        done += len(chunk)
        _set(done=done)
    return summary


def remove_retired_rows(db) -> dict:
    """Delete what was carried over from the enrichment this job replaced:
    genre rows, similar-artist rows and similar-track rows still under its
    name. Called once a run has fetched genres and neighbours for the whole
    library, so the replacement is in place before the old data goes. Safe to
    call again; it finds nothing."""
    removed = {
        "genre_rows": db.query(TrackGenre).filter(TrackGenre.source == RETIRED_SOURCE).delete(synchronize_session=False),
        "similar_artist_rows": db.query(ArtistSimilarity).filter(ArtistSimilarity.source == RETIRED_SOURCE).delete(synchronize_session=False),
        "similar_track_rows": db.query(TrackSimilarity).filter(TrackSimilarity.source == RETIRED_SOURCE).delete(synchronize_session=False),
    }
    db.commit()
    if any(removed.values()):
        logger.info("Carried-over rows removed: %s", removed)
    return {key: int(value or 0) for key, value in removed.items()}


# ---------------------------------------------------------------------- runner


def run_music_data(budget_seconds: float | None = RUN_BUDGET_SECONDS) -> dict:
    """All three phases, in order, within the budget. Returns the summary."""
    deadline = None if budget_seconds is None else time.monotonic() + budget_seconds
    heartbeat = JobHeartbeat(JOB_NAME)
    db = SessionLocal()
    summary: dict = {}
    try:
        for name, phase in (("genres", refresh_genres), ("artists", refresh_similar_artists), ("tracks", refresh_similar_tracks)):
            if _stop.is_set():
                break
            summary[name] = phase(db, heartbeat=heartbeat, stop=_stop.is_set, deadline=deadline)
            if name == "artists" and _finished(summary.get("genres")) and _finished(summary["artists"]):
                # Genres and neighbours are in for the whole library: what the
                # earlier enrichment left can go, and the map can use the new
                # data now rather than after the long similar-tracks phase.
                summary["retired"] = remove_retired_rows(db)
                _rebuild_map()
    finally:
        db.close()
    return summary


def _finished(part: dict | None) -> bool:
    return isinstance(part, dict) and part.get("stopped") is None


def _rebuild_map() -> None:
    try:
        from app.services.recommendations.rec_cache import invalidate_library_caches
        from app.services.recommendations.vector_map import start_vector_rebuild_background

        invalidate_library_caches()
        start_vector_rebuild_background()
    except Exception:  # noqa: BLE001
        logger.warning("Could not start the map rebuild after the music-data run", exc_info=True)


def _changed_anything(summary: dict) -> bool:
    return bool(
        (summary.get("genres") or {}).get("tracks_given_genres")
        or (summary.get("artists") or {}).get("artists_with_neighbours")
        or (summary.get("tracks") or {}).get("pairs")
    )


def _work(budget_seconds: float | None) -> None:
    db = SessionLocal()
    try:
        if not try_acquire_job_lock(db, JOB_NAME):
            logger.info("Music data skipped: another run holds the lock")
            _set(is_running=False)
            return
    finally:
        db.close()

    _set(is_running=True, phase=None, done=0, total=0, started_at=time.time(), finished_at=None, last_error=None)
    summary: dict = {}
    try:
        summary = run_music_data(budget_seconds)
        errors = [part.get("last_error") for part in summary.values() if isinstance(part, dict) and part.get("last_error")]
        _set(last_error=errors[-1] if errors else None)
        logger.info("Music data run: %s", summary)
    except Exception as error:  # noqa: BLE001
        logger.warning("Music data run failed", exc_info=True)
        _set(last_error=str(error))
    finally:
        _set(is_running=False, phase=None, finished_at=time.time(), last_summary=summary or None)
        db = SessionLocal()
        try:
            release_job_lock(db, JOB_NAME)
        finally:
            db.close()
        if _changed_anything(summary):
            # New genres and neighbours move things on the map.
            _rebuild_map()


def start_background(budget_seconds: float | None = RUN_BUDGET_SECONDS) -> bool:
    """Start a run unless one is going. Returns whether one was started."""
    global _thread
    with _guard:
        if _thread is not None and _thread.is_alive():
            return False
        _stop.clear()
        # Said before the thread has had its first turn, so the answer to
        # "start" already reads as running and the card does not flicker.
        _progress.update(is_running=True, phase=None, done=0, total=0, started_at=time.time(), finished_at=None, last_error=None)
        _thread = threading.Thread(target=_work, args=(budget_seconds,), name="music-data", daemon=True)
        _thread.start()
        return True


def stop_run() -> None:
    _stop.set()


def never_run(db) -> bool:
    """True when the library has tracks to ask about and none has been asked:
    a fresh upgrade, where the first fill should not wait for the night."""
    has_ids = db.query(Track.id).filter(Track.musicbrainz_recording_id.isnot(None)).first() is not None
    asked = db.query(Track.id).filter(Track.music_data_checked_at.isnot(None)).first() is not None
    return has_ids and not asked


def coverage(db) -> dict:
    """What the Settings card shows: how much of the library has been asked
    about and what came back."""
    tracks = db.query(func.count(Track.id)).scalar() or 0
    with_id = db.query(func.count(Track.id)).filter(Track.musicbrainz_recording_id.isnot(None)).scalar() or 0
    # Tracks the MusicBrainz matching has not tried yet (it runs after a scan).
    waiting = (
        db.query(func.count(Track.id))
        .filter(Track.musicbrainz_recording_id.is_(None), Track.musicbrainz_checked_at.is_(None))
        .scalar()
        or 0
    )
    asked = db.query(func.count(Track.id)).filter(Track.music_data_checked_at.isnot(None)).scalar() or 0
    with_genres = db.query(func.count(func.distinct(TrackGenre.track_id))).filter(TrackGenre.source == SOURCE_GENRES).scalar() or 0
    hand_set = db.query(func.count(Track.id)).filter(Track.genres_set_by == GENRES_SET_BY_ADMIN).scalar() or 0
    artists = db.query(func.count(ArtistLookup.artist_key)).filter(ArtistLookup.mbid.isnot(None)).scalar() or 0
    artists_asked = db.query(func.count(ArtistLookup.artist_key)).filter(ArtistLookup.similar_checked_at.isnot(None)).scalar() or 0
    artists_with = db.query(func.count(ArtistLookup.artist_key)).filter(ArtistLookup.similar_count > 0).scalar() or 0
    tracks_with = db.query(func.count(func.distinct(TrackSimilarity.source_track_id))).scalar() or 0
    return {
        "tracks": int(tracks),
        "tracks_with_id": int(with_id),
        "tracks_waiting_for_id": int(waiting),
        "tracks_asked": int(asked),
        "tracks_with_fetched_genres": int(with_genres),
        "tracks_with_hand_set_genres": int(hand_set),
        "artists_identified": int(artists),
        "artists_asked": int(artists_asked),
        "artists_with_neighbours": int(artists_with),
        "tracks_with_similar_tracks": int(tracks_with),
    }
