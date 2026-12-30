"""Is the server actually able to serve?

A bare `{"status":"ok"}` reported healthy with the music share unmounted, the
database locked and no ffmpeg on the path — and Docker, the frontend's
`depends_on` and the phone all believed it. The checks below are the three
things that make playback possible; each is cheap enough to answer a poll
every fifteen seconds.

The body also says what this server can do, so a phone can tell "old server"
from "deleted thing" instead of mapping every 404 to "not there any more".
"""

import os
import shutil

from fastapi import APIRouter, Response
from sqlalchemy import text

from app.config import settings
from app.db import SessionLocal

router = APIRouter()


def session_days() -> int:
    """The session life in whole days, rounded up; never less than one."""
    minutes = int(settings.access_token_expire_minutes)
    return max(1, -(-minutes // (60 * 24)))

# Bumped whenever a client-facing route or field is added. Clients compare it
# with the version they were built against.
API_VERSION = 29

# The oldest mobile build this API still serves whole.
MIN_CLIENT_VERSION = "1.0.31"

CAPABILITIES = [
    "paged-lists",
    "home-rails",
    "insights",
    "stream-token-header",
    "hls",
    "scan-progress",
    "offline-manifest",
    "health-status",
    # Pass R: `fields=list` on the list routes, SQL-paged indexes, weak
    # ETags on the index routes, `/stats/top-genres`, liked track ids.
    "list-projection",
    "etag",
    "top-genres",
    "liked-track-ids",
    # Album artwork belongs to one artist's record of a title, not to every
    # record that shares the title: the artwork routes take `artist`.
    "album-artwork-by-artist",
    # The body carries `session_days`, and a forced password change answers
    # with `code: password_change_required` in its 403 body.
    "session-days",
    # Days and hours in Insights are counted in the account's own zone
    # (`users.timezone`, PATCH /auth/me/preferences, `tz` on the stats
    # routes), and the top-artist and top-album rows carry artwork.
    "user-timezone",
    # One device plays at a time; a symbol on the mini player moves the music
    # between phone, web and car. The socket is /playback/ws, with HTTP twins
    # for clients that cannot hold one. A client that does not see this never
    # shows the symbol.
    "device-handoff",
    # The server refuses a stream to a device that does not hold the lease
    # while another device is playing, read from the X-Adjacent-Device header
    # or a ?device= query twin. A client that sends the device on its stream
    # requests gets hard one-device enforcement, not just the courtesy pause.
    "stream-lease",
    # Stations seeded from a track, an album or an artist under /radio, with
    # a lineup that resumes, "more like this" / "not this one" / "less of
    # this artist" feedback, and batches that say how far they reached.
    "radio",
    # The account carries a theme (`theme`, `theme_seasonal`, `theme_southern`
    # on PATCH /auth/me/preferences and in /auth/me), one of the ids in
    # services/themes.py, so every device wears the same look.
    "themes",
    "vector-map",
    "radio-taste",
    # `watch_enabled` on /settings; the folder watcher's state under `watch`
    # in /scan/progress.
    "folder-watch",
    # GET/PUT/DELETE /tracks/{id}/lyrics, POST /tracks/{id}/lyrics/generate;
    # lyrics read from the files, corrected in Adjacent, or produced on the
    # server when the admin turns that on.
    "lyrics",
    # 18: sound profiles + vocal/language/explicit flags, read by radio;
    # GET /audio/status, PUT /tracks/{id}/flags, ?vocal_state= on /tracks.
    "audio-analysis",
    "track-flags",
    # 19: genres, similar artists and similar tracks from ListenBrainz and
    # MusicBrainz, no key needed; GET /music-data/status, POST /music-data/run
    # and /stop; music_data_enabled / music_data_time in settings.
    "music-data",
    # API 24: a signed-in device can let another one in with a one-time
    # code (POST /auth/handover, POST /auth/handover/redeem), and "watch"
    # is a kind of playback device.
    "sign-in-handover",
    "watch-device",
    # API 25, for thin links: a third, small HLS rung (aac_64); a master
    # playlist offers the requested quality and the rungs below it, never
    # one above, and `start=` names the rung listed first; the rest of the
    # ladder is built at once, so a quick host lists it from a song's first
    # play. GET /tracks/{id}/hls/status says whether a stream is still
    # being built.
    "hls-ladder-start",
    "hls-status",
    # API 26: a FLAC as an HLS stream that is still the FLAC. `quality=lossless`
    # on the master playlist, the prepare route and the status route, for a
    # track whose file is FLAC (400 for any other): the frames copied into
    # fragmented-MP4 segments, not re-encoded, so a player that cannot play
    # a FLAC as it arrives starts it at once. The rungs under it are AAC in
    # the same container (aac_320_mp4, aac_128_mp4, aac_64_mp4), which
    # `start=` may name, by those names or the ordinary ones. The lossless
    # rung is in every such master but one: a master that starts on an AAC
    # rung still growing (being built, or being shown to a client a few
    # segments at a time) lists nothing above that rung.
    "hls-lossless",
    # API 27: the scanner reads more of what a library carries. `year` on a
    # track; album covers found inside the files or beside them; POST
    # /scan?reread=1 reads every known file again (what was changed by hand
    # is kept), and /scan/progress says so (`reread`) and what the last scan
    # did beyond adding tracks (`summary`).
    "track-year",
    "scan-reread",
    # API 28: what the files do not say can be asked of MusicBrainz, where
    # an admin switches it on (`lookup_enabled` in /settings). GET
    # /scan/lookups lists every field it filled; POST /scan/lookups/run,
    # /stop and /undo start it, stop it and put fields back.
    "scan-lookups",
    # API 29: the scanner no longer shows any artist or album under another
    # name than its files give. The names an older build's list had already
    # changed in a library are kept, listed by GET /scan/kept-names and put
    # back by POST /scan/kept-names/put-back. A scan's result also counts
    # `separated` (songs of a second release under one name told apart) and
    # `placed` (songs given a place of their own on their record).
    "scan-kept-names",
]

_FFMPEG_AVAILABLE = shutil.which("ffmpeg") is not None


def _library_mounted() -> bool:
    path = settings.music_library_path
    try:
        if not os.path.isdir(path):
            return False
        with os.scandir(path) as entries:
            return next(entries, None) is not None
    except OSError:
        return False


def _database_answers() -> bool:
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001
        return False
    finally:
        db.close()


@router.get("/health/live", tags=["health"])
def liveness():
    """The process is up. For the container's healthcheck, which must not
    depend on the music folder: an empty or late-mounted library kept the web
    container from ever starting, since it waited on the backend being
    "healthy" and the only screen that could say why never came up. The
    full picture — library, database, ffmpeg — stays on /health for the apps."""
    return {"status": "ok"}


@router.get("/health", tags=["health"])
def health_check(response: Response):
    checks = {
        "library": _library_mounted(),
        "database": _database_answers(),
        "ffmpeg": _FFMPEG_AVAILABLE,
    }
    healthy = all(checks.values())

    if not healthy:
        response.status_code = 503

    return {
        "status": "ok" if healthy else "degraded",
        "checks": checks,
        "api_version": API_VERSION,
        # The commit the running image was built from ("dev" outside one):
        # the way to tell that an update actually took.
        "build": os.environ.get("ADJACENT_BUILD", "dev"),
        "min_client": MIN_CLIENT_VERSION,
        "capabilities": CAPABILITIES,
        # So the sign-in screen can say how long "stay signed in" is.
        "session_days": session_days(),
    }
