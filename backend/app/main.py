import logging
import logging
import os

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.types import Receive, Scope, Send

from app import models
from app.dependencies.auth import PASSWORD_CHANGE_REQUIRED_CODE, PasswordChangeRequired
from app.config import settings
from app.db import Base, engine
from app.db_migrations import (
    credit_guests_once,
    settle_credits_once,
    dedupe_playlist_tracks,
    run_simple_migrations,
    sync_model_columns,
    sync_model_indexes,
    turn_playlists_newest_first,
    retire_previous_enrichment,
)
from app.middleware.body_limit import BodySizeLimitMiddleware
from app.routes.albums import router as albums_router
from app.routes.artist_edit import router as artist_edit_router
from app.routes.artists import router as artists_router
from app.routes.artist_genres import router as artist_genres_router
from app.routes.auth import router as auth_router
from app.routes.genres import router as genres_router
from app.routes.handoff import router as handoff_router
from app.routes.health import router as health_router
from app.routes.home import router as home_router
from app.routes.listening import router as listening_router
from app.routes.maintenance import router as maintenance_router
from app.routes.playback import router as playback_router
from app.routes.playlists import router as playlists_router
from app.routes.scan import router as scan_router
from app.routes.lyrics import router as lyrics_router
from app.routes.audio import router as audio_router
from app.routes.music_data import router as music_data_router
from app.routes.settings import router as settings_router
from app.routes.similar_tracks import router as similar_tracks_router
from app.routes.radio import router as radio_router
from app.routes.stats import router as stats_router
from app.routes.tracks import router as tracks_router
from app.routes.users import router as users_router
from app.services.job_locking import release_all_job_locks
from app.services.scheduler import start_scheduler

from app.routes import recommendation_evaluation


# Application loggers (uvicorn configures only its own); INFO keeps job and
# transcode progress visible without the per-request noise the old print()
# calls produced.
logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

UPLOADS_DIR = "data/uploads"
LEGACY_UPLOADS_DIR = "app/uploads"

# GZipMiddleware has no path exclusions and will compress 206 Partial Content
# bodies, which leaves the Content-Range byte offsets describing the
# uncompressed file and breaks seeking in the audio players. Audio payloads are
# already compressed, so nothing is lost by passing them through untouched.
# Audio streaming must bypass gzip: compressing a 206 response leaves Content-Range
# describing uncompressed offsets, which breaks seeking. Uploaded artwork is already
# JPEG/PNG/WebP, so re-compressing it costs CPU and can grow the payload.
GZIP_EXCLUDED_PATH_MARKERS = (
    "/stream",
    "/mobile-stream",
    "/hls/",
    "/uploads",
    "/legacy-uploads",
)


class StreamSafeGZipMiddleware(GZipMiddleware):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and any(
            marker in scope.get("path", "")
            for marker in GZIP_EXCLUDED_PATH_MARKERS
        ):
            await self.app(scope, receive, send)
            return

        await super().__call__(scope, receive, send)


app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
)

@app.middleware("http")
async def _log_refusals(request, call_next):
    """The container runs without the access log — stream URLs carry tokens,
    and an access log would print them. But a refusal is the one line a
    report needs: a 409 from the lease, a 503 from the transcode queue, a
    504 from a slow build. Those are logged here, path only, never the query."""
    response = await call_next(request)
    if response.status_code >= 400 and request.url.path.startswith("/api/"):
        logging.getLogger("app.requests").info(
            "%s %s -> %s device=%s",
            request.method,
            request.url.path,
            response.status_code,
            (request.headers.get("x-adjacent-device") or request.query_params.get("device") or "-")[:8],
        )
    return response


def ensure_upload_dirs():
    os.makedirs(f"{UPLOADS_DIR}/artists", exist_ok=True)
    os.makedirs(f"{UPLOADS_DIR}/albums", exist_ok=True)
    os.makedirs(f"{UPLOADS_DIR}/playlist_artwork", exist_ok=True)


ensure_upload_dirs()

app.mount("/uploads", StaticFiles(directory=UPLOADS_DIR), name="uploads")

if os.path.exists(LEGACY_UPLOADS_DIR):
    app.mount(
        "/legacy-uploads",
        StaticFiles(directory=LEGACY_UPLOADS_DIR),
        name="legacy-uploads",
    )


# The Vite dev server origin is a development convenience only; a production
# API should trust exactly the origin it was configured with.
cors_origins = list(settings.frontend_origins)

if not settings.is_production and "http://localhost:5173" not in cors_origins:
    cors_origins.append("http://localhost:5173")

# Added first, so it ends up *inside* CORS: middleware added later wraps
# middleware added earlier. Nothing outside it reads the request body (CORS
# and gzip only touch headers and responses), so an oversized body is still
# refused before routing and authentication — but the 413 now carries CORS
# headers, which is what lets a browser on a different origin (the LAN
# deployment, where the UI and API are separate ports) read the error instead
# of seeing an opaque network failure.
app.add_middleware(BodySizeLimitMiddleware)

# Inside gzip: it hashes the JSON before compression, and a 304 has no body
# for gzip to touch.
from app.middleware.etag import ETagMiddleware  # noqa: E402

app.add_middleware(ETagMiddleware)

# Outside the ETag middleware, so a 304 carries the refreshed cookie too: the
# phone's index requests are mostly 304s, and they are proof of life like any
# other request.
from app.middleware.session_refresh import SessionRefreshMiddleware  # noqa: E402

app.add_middleware(SessionRefreshMiddleware)

from app.middleware.security_headers import SecurityHeadersMiddleware  # noqa: E402

app.add_middleware(SecurityHeadersMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(
    StreamSafeGZipMiddleware,
    minimum_size=1000,
)


@app.exception_handler(PasswordChangeRequired)
async def password_change_required_handler(request, exc: PasswordChangeRequired):
    """The forced-change 403, with its code in the body as well as the header.

    Clients read `code` off the body (the migration 503 set that pattern);
    the header stays for anything that only looks there.
    """
    from fastapi.responses import JSONResponse as CodeJSONResponse

    return CodeJSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "code": PASSWORD_CHANGE_REQUIRED_CODE},
        headers=exc.headers or {},
    )


@app.middleware("http")
async def maintenance_guard(request, call_next):
    """503 for anything the Postgres migration must protect.

    During the copy, writes to SQLite would silently miss the move; during the
    cutover-to-restart window, any database touch could recreate the retired
    file. The progress poll is answered here directly in that window, because
    its normal auth dependency would itself hit the database.
    """
    from fastapi.responses import JSONResponse as MaintenanceJSONResponse

    from app.services import maintenance_mode

    if maintenance_mode.blocks(request.method, request.url.path):
        return MaintenanceJSONResponse(
            status_code=503,
            content={
                "detail": "Adjacent is read-only while the database migrates. "
                "Edits resume in about a minute.",
                "code": "migration_in_progress",
            },
        )

    if (
        maintenance_mode.current() == maintenance_mode.MODE_RESTARTING
        and request.url.path.startswith("/api/settings/database/migration")
    ):
        from app.services.pg_migration import get_migration_progress

        return MaintenanceJSONResponse(content=get_migration_progress())

    return await call_next(request)


def _wait_for_database():
    """Postgres may still be starting when we are (compose brings both up).

    Retry briefly; if it never answers, refuse to boot with instructions
    rather than silently creating an empty SQLite and looking like data loss.
    """
    if engine.dialect.name != "postgresql":
        return

    from sqlalchemy import text as sa_text

    last_error = None
    for _ in range(15):
        try:
            with engine.connect() as connection:
                connection.execute(sa_text("SELECT 1"))
            return
        except Exception as error:  # noqa: BLE001
            last_error = error
            import time

            time.sleep(2)

    logging.getLogger(__name__).critical(
        "PostgreSQL is unreachable (%s). Fix the database or delete "
        "data/database.json to fall back to the SQLite backup: rename "
        "data/app.db.pre-postgres back to data/app.db, together with its "
        "-wal and -shm files if they exist.",
        last_error,
    )
    raise RuntimeError("Database unreachable at startup") from last_error



def _clear_ended_sessions() -> None:
    """Sign-in sessions that ended more than a week ago are of no use to anyone."""
    from app.db import SessionLocal
    from app.services.sessions import clear_ended_sessions

    db = SessionLocal()
    try:
        removed = clear_ended_sessions(db)
        if removed:
            logger.info("Cleared %d sign-in session(s) that ended more than a week ago", removed)
    except Exception:  # noqa: BLE001 — housekeeping must not stop the server starting
        logger.exception("Could not clear ended sign-in sessions")
    finally:
        db.close()


@app.on_event("startup")
def on_startup():
    ensure_upload_dirs()

    # The login limiter, the migration's read-only guard and the in-process
    # scheduler are all per process: a second worker would run the nightly
    # jobs twice and let writes through during a migration.
    workers = os.environ.get("WEB_CONCURRENCY") or os.environ.get("UVICORN_WORKERS")
    if workers and workers.strip().isdigit() and int(workers) > 1:
        logging.getLogger(__name__).error(
            "Adjacent must run as a single process (WEB_CONCURRENCY=%s). Remove "
            "--workers: rate limiting, the migration guard and the scheduled jobs "
            "are per process.",
            workers,
        )

    logging.getLogger(__name__).info(
        "Allowed browser origins: %s", ", ".join(settings.frontend_origins) or "(none)"
    )

    _wait_for_database()

    # First boot after a migration: move the old SQLite files out of the way.
    from app.services.pg_migration import retire_legacy_sqlite_file

    retire_legacy_sqlite_file()

    Base.metadata.create_all(bind=engine)
    run_simple_migrations()

    # Engine-neutral catch-all: adds any column the models gained since this
    # database was created. Required on PostgreSQL, where the SQLite-only
    # migrations above do not run at all.
    sync_model_columns()
    dedupe_playlist_tracks()
    sync_model_indexes()
    turn_playlists_newest_first()
    credit_guests_once()
    settle_credits_once()
    retire_previous_enrichment()
    _clear_ended_sessions()

    # Jobs die with the process; their locks must not survive it.
    release_all_job_locks()

    if not os.path.isdir(settings.music_library_path) or not os.listdir(
        settings.music_library_path
    ):
        logging.getLogger(__name__).warning(
            "Music library path %s is missing or empty — is the volume mounted? "
            "/api/health reports degraded until it is.",
            settings.music_library_path,
        )

    start_scheduler()

    # The folder watcher, when Settings has it on. It catches up with a scan
    # a minute after boot, so a restart is not slowed by the walk.
    from app.services.folder_watch import sync_folder_watch

    sync_folder_watch(at_boot=True)

    if not _rebuild_company_without_liked():
        _rebuild_cooccurrence_if_empty()
    _rebuild_vector_map_if_empty()

    # Reclaims stale transcode cache entries (old naming schemes, purged
    # tracks) in the background; skips itself if the library is unmounted.
    from app.services.stream_cache_maintenance import start_stream_cache_sweep_background

    start_stream_cache_sweep_background()


@app.on_event("shutdown")
def on_shutdown():
    from app.services.folder_watch import stop_folder_watch

    stop_folder_watch()


def _rebuild_vector_map_if_empty():
    """Self-heal: the map is derived data; empty beside a library means the
    build never ran (a server updated to this version, for one)."""
    try:
        from app.services.recommendations.vector_map import rebuild_vector_map_if_empty

        rebuild_vector_map_if_empty()
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning("Could not start the vector map build", exc_info=True)


def _rebuild_company_without_liked() -> bool:
    """Once per install: rebuild "keeps company" without the liked songs.

    The table used to pair every liked song with other liked songs, and the
    map was built from it, so a server updated to this version would go on
    suggesting the listener's other favourites until the night's rebuilds.
    This does both now, in the background, and remembers that it has
    (app_settings.company_without_liked). An install with nothing liked had
    nothing written and is only marked. Returns whether a rebuild started.
    """
    import threading

    from app.db import SessionLocal
    from app.models.app_setting import AppSetting
    from app.models.playlist import Playlist
    from app.models.playlist_track import PlaylistTrack

    log = logging.getLogger(__name__)

    def mark_done():
        db = SessionLocal()
        try:
            settings = db.query(AppSetting).order_by(AppSetting.id.asc()).first()
            if settings is None:
                settings = AppSetting()
                db.add(settings)
            settings.company_without_liked = True
            db.commit()
        finally:
            db.close()

    try:
        db = SessionLocal()
        try:
            settings = db.query(AppSetting).order_by(AppSetting.id.asc()).first()
            if settings is not None and settings.company_without_liked:
                return False
            liked_rows = (
                db.query(PlaylistTrack.id)
                .join(Playlist, Playlist.id == PlaylistTrack.playlist_id)
                .filter((Playlist.is_system.is_(True)) | (Playlist.system_key.isnot(None)))
                .limit(2)
                .count()
            )
        finally:
            db.close()

        if liked_rows < 2:
            mark_done()
            return False
    except Exception:  # noqa: BLE001
        log.warning("Could not check the liked-songs pairs; will try at the next boot", exc_info=True)
        return False

    def run():
        import time

        from app.services.recommendations.cooccurrence_builder import rebuild_track_cooccurrence_standalone
        from app.services.recommendations.vector_map import rebuild_vector_map_standalone

        try:
            if rebuild_track_cooccurrence_standalone().get("skipped"):
                return  # a migration or another rebuild is running; the next boot tries again
            # The map may be mid-build from the old pairs (an empty map is
            # built at boot too); wait for that to finish, then build ours.
            for _attempt in range(30):
                outcome = rebuild_vector_map_standalone()
                if not outcome.get("skipped"):
                    break
                time.sleep(20)
            else:
                return
            if outcome.get("error"):
                return
            mark_done()
            log.info("Rebuilt track co-occurrence and the map without the liked-songs playlist")
        except Exception:  # noqa: BLE001
            log.warning("Could not rebuild without the liked-songs pairs; will try at the next boot", exc_info=True)

    threading.Thread(target=run, name="company-rebuild", daemon=True).start()
    return True


def _rebuild_cooccurrence_if_empty():
    """Self-heal: the table is derived data, so an empty table alongside
    existing listening/playlist history just means the rebuild never ran."""
    import threading

    from sqlalchemy import func as sa_func

    from app.db import SessionLocal
    from app.models.listening_event import ListeningEvent
    from app.models.playlist_track import PlaylistTrack
    from app.models.track_cooccurrence import TrackCooccurrence
    from app.services.recommendations.cooccurrence_builder import (
        rebuild_track_cooccurrence_standalone,
    )

    db = SessionLocal()
    try:
        has_pairs = db.query(TrackCooccurrence.id).first() is not None
        if has_pairs:
            return

        has_source_data = (
            db.query(sa_func.count(ListeningEvent.id)).scalar() or 0
        ) > 0 or (db.query(sa_func.count(PlaylistTrack.id)).scalar() or 0) > 1

        if not has_source_data:
            return
    finally:
        db.close()

    threading.Thread(
        target=rebuild_track_cooccurrence_standalone,
        name="cooccurrence-rebuild",
        daemon=True,
    ).start()


app.include_router(health_router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(users_router, prefix="/api")

app.include_router(tracks_router, prefix="/api")
app.include_router(scan_router, prefix="/api")
app.include_router(lyrics_router, prefix="/api")
app.include_router(audio_router, prefix="/api")
app.include_router(music_data_router, prefix="/api")
app.include_router(artists_router, prefix="/api")
app.include_router(artist_genres_router, prefix="/api")
app.include_router(albums_router, prefix="/api")
app.include_router(playlists_router, prefix="/api")
app.include_router(playback_router, prefix="/api")
app.include_router(handoff_router, prefix="/api")
app.include_router(settings_router, prefix="/api")
app.include_router(maintenance_router, prefix="/api")
app.include_router(artist_edit_router, prefix="/api")
app.include_router(genres_router, prefix="/api")
app.include_router(similar_tracks_router, prefix="/api")
app.include_router(radio_router, prefix="/api")
app.include_router(listening_router, prefix="/api")
app.include_router(stats_router, prefix="/api")
app.include_router(home_router, prefix="/api")
app.include_router(recommendation_evaluation.router, prefix="/api")