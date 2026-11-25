import logging
from apscheduler.schedulers.background import BackgroundScheduler

from app.db import SessionLocal
from app.models.app_setting import AppSetting
from app.services.job_locking import release_job_lock, try_acquire_job_lock
from app.services.maintenance import (
    CleanupRefused,
    LibraryUnavailable,
    cleanup_missing_tracks,
)
from app.services.recommendations.dismissals import prune_expired_dismissals

logger = logging.getLogger(__name__)

_scheduler = None


def _run_cleanup_job():
    db = SessionLocal()

    try:
        # Decided outside the try/finally that releases: a skipped run must
        # not release the lock the running cleanup holds.
        if not try_acquire_job_lock(db, "cleanup"):
            logger.warning("Cleanup skipped: already running")
            return

        try:
            logger.info("Running scheduled cleanup...")
            result = cleanup_missing_tracks(db)
            logger.info("Scheduled cleanup: %s", result)
            pruned = prune_expired_dismissals(db)
            if pruned:
                logger.info("Scheduled cleanup: %s expired recommendation holds removed", pruned)
        except LibraryUnavailable as error:
            db.rollback()
            logger.warning("Scheduled cleanup refused: %s", error)
        except CleanupRefused as error:
            logger.warning(
                "Scheduled cleanup refused: %s Run it from Settings to confirm.",
                error,
            )
        except Exception:
            db.rollback()
            logger.exception("Scheduled cleanup error")
        finally:
            try:
                release_job_lock(db, "cleanup")
            except Exception:
                pass
    finally:
        db.close()


def _run_scan_job():
    # One code path for every scan: the background runner owns the job lock,
    # the progress the clients poll, and the cache invalidation afterwards.
    # Running scan_directory inline here left the phone's scan panel saying
    # nothing was running while the nightly scan was an hour in.
    from app.services.scan_runner import start_scan_background

    result = start_scan_background(limit=100000)
    if result["started"]:
        logger.info("Scheduled scan started")
    else:
        logger.warning("Scheduled scan skipped: %s", result["reason"])


def _run_lyrics_job():
    from app.services.lyrics_runner import enqueue_nightly

    added = enqueue_nightly()
    logger.info("Nightly lyrics: %s tracks queued", added)


def _sync_scheduler_jobs():
    global _scheduler

    if _scheduler is None:
        return

    db = SessionLocal()

    try:
        settings = db.query(AppSetting).first()

        cleanup_job_id = "scheduled_cleanup"
        scan_job_id = "scheduled_scan"
        lastfm_enrichment_job_id = "scheduled_lastfm_enrichment"
        lyrics_job_id = "scheduled_lyrics"
        audio_job_id = "scheduled_audio_analysis"

        # Listening to the library for radio: on unless switched off, at the
        # set time or the default one (services/audio_analysis.py).
        from app.services.audio_analysis import DEFAULT_TIME as AUDIO_DEFAULT_TIME

        existing_audio = _scheduler.get_job(audio_job_id)
        audio_enabled = settings is None or getattr(settings, "audio_analysis_enabled", True) is not False
        if audio_enabled:
            audio_hour, audio_minute = ((settings and getattr(settings, "audio_analysis_time", None)) or AUDIO_DEFAULT_TIME).split(":")
            _scheduler.add_job(
                _run_audio_analysis_job,
                trigger="cron",
                hour=int(audio_hour),
                minute=int(audio_minute),
                id=audio_job_id,
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
        elif existing_audio:
            _scheduler.remove_job(audio_job_id)

        # Genres and neighbours from ListenBrainz and MusicBrainz: on unless
        # switched off, at the set time or the default (services/music_data.py).
        from app.services.music_data import DEFAULT_TIME as MUSIC_DATA_DEFAULT_TIME

        music_data_job_id = "scheduled_music_data"
        existing_music_data = _scheduler.get_job(music_data_job_id)
        music_data_enabled = settings is None or getattr(settings, "music_data_enabled", True) is not False
        if music_data_enabled:
            music_hour, music_minute = ((settings and getattr(settings, "music_data_time", None)) or MUSIC_DATA_DEFAULT_TIME).split(":")
            _scheduler.add_job(
                _run_music_data_job,
                trigger="cron",
                hour=int(music_hour),
                minute=int(music_minute),
                id=music_data_job_id,
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
        elif existing_music_data:
            _scheduler.remove_job(music_data_job_id)

        existing_lyrics = _scheduler.get_job(lyrics_job_id)
        if (
            settings
            and getattr(settings, "lyrics_generation_enabled", False)
            and getattr(settings, "lyrics_time", None)
        ):
            lyrics_hour, lyrics_minute = settings.lyrics_time.split(":")
            _scheduler.add_job(
                _run_lyrics_job,
                trigger="cron",
                hour=int(lyrics_hour),
                minute=int(lyrics_minute),
                id=lyrics_job_id,
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
        elif existing_lyrics:
            _scheduler.remove_job(lyrics_job_id)

        existing_cleanup = _scheduler.get_job(cleanup_job_id)
        existing_scan = _scheduler.get_job(scan_job_id)
        existing_lastfm_enrichment = _scheduler.get_job(lastfm_enrichment_job_id)

        if settings and settings.cleanup_enabled and settings.cleanup_time:
            cleanup_hour, cleanup_minute = settings.cleanup_time.split(":")
            if existing_cleanup:
                _scheduler.remove_job(cleanup_job_id)

            _scheduler.add_job(
                _run_cleanup_job,
                trigger="cron",
                hour=int(cleanup_hour),
                minute=int(cleanup_minute),
                id=cleanup_job_id,
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
        elif existing_cleanup:
            _scheduler.remove_job(cleanup_job_id)

        if settings and settings.scan_enabled and settings.scan_time:
            scan_hour, scan_minute = settings.scan_time.split(":")
            if existing_scan:
                _scheduler.remove_job(scan_job_id)

            _scheduler.add_job(
                _run_scan_job,
                trigger="cron",
                hour=int(scan_hour),
                minute=int(scan_minute),
                id=scan_job_id,
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
        elif existing_scan:
            _scheduler.remove_job(scan_job_id)

        # The Last.fm nightly job is retired: the music-data job above does
        # its work. A job left scheduled by an earlier version is removed.
        if existing_lastfm_enrichment:
            _scheduler.remove_job(lastfm_enrichment_job_id)

    except Exception as error:
        logger.warning(f"Scheduler sync error: {error}")
    finally:
        db.close()


def _run_music_data_job():
    from app.services.music_data import start_background

    try:
        start_background()
    except Exception as error:  # noqa: BLE001
        logger.warning(f"Scheduled music data error: {error}")


def _run_music_data_first_fill():
    """Once, a few minutes after boot: an install that has never fetched
    music data (a fresh upgrade) starts now instead of waiting for the night."""
    from app.services import music_data

    try:
        enabled, _at = music_data.music_data_settings()
        if not enabled:
            return
        db = SessionLocal()
        try:
            wanted = music_data.never_run(db)
        finally:
            db.close()
        if wanted:
            logger.info("Music data: first fill for this library")
            music_data.start_background()
    except Exception as error:  # noqa: BLE001
        logger.warning(f"Music data first fill error: {error}")


def _run_audio_analysis_job():
    from app.services.audio_analysis import enqueue_backlog

    try:
        enqueue_backlog()
    except Exception as error:  # noqa: BLE001
        logger.warning(f"Scheduled audio analysis error: {error}")


def _run_vector_map_rebuild_job():
    from app.services.recommendations.vector_map import rebuild_vector_map_standalone

    rebuild_vector_map_standalone()


def _run_cooccurrence_rebuild_job():
    from app.services.recommendations.cooccurrence_builder import (
        rebuild_track_cooccurrence_standalone,
    )

    try:
        rebuild_track_cooccurrence_standalone()
    except Exception as error:
        logger.warning(f"Scheduled co-occurrence rebuild error: {error}")


def _run_stream_cache_sweep_job():
    from app.services.stream_cache_maintenance import sweep_stream_caches

    try:
        sweep_stream_caches()
    except Exception as error:
        logger.warning(f"Scheduled stream cache sweep error: {error}")


def _run_database_backup_job():
    from app.services.db_backup import run_nightly_backup

    run_nightly_backup()


def start_scheduler():
    global _scheduler

    if _scheduler is not None:
        return

    _scheduler = BackgroundScheduler()
    _scheduler.start()

    # Not settings-gated: a consistent copy of the SQLite database, written
    # with the online backup API, kept for a week. Copying app.db by hand
    # while the server runs misses whatever is still in the WAL.
    _scheduler.add_job(
        _run_database_backup_job,
        trigger="cron",
        hour=2,
        minute=45,
        id="scheduled_database_backup",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Not settings-gated: co-occurrence is derived data that silently rots
    # when listening or playlists change, and the rebuild is cheap.
    _scheduler.add_job(
        _run_cooccurrence_rebuild_job,
        trigger="cron",
        hour=3,
        minute=45,
        id="scheduled_cooccurrence_rebuild",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Not settings-gated: the map is derived from tags, Last.fm similarity
    # and co-occurrence, so it is rebuilt after the co-occurrence rebuild.
    _scheduler.add_job(
        _run_vector_map_rebuild_job,
        trigger="cron",
        hour=4,
        minute=30,
        id="scheduled_vector_map_rebuild",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Transcode caches only ever grow without this; the sweep also removes
    # entries orphaned by purge/cleanup and superseded naming schemes.
    _scheduler.add_job(
        _run_stream_cache_sweep_job,
        trigger="cron",
        hour=4,
        minute=15,
        id="scheduled_stream_cache_sweep",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Once per boot, a few minutes in: the first fetch of music data for a
    # library that has never had one, so an upgrade does not wait for night.
    from datetime import datetime, timedelta

    _scheduler.add_job(
        _run_music_data_first_fill,
        trigger="date",
        run_date=datetime.now() + timedelta(minutes=5),
        id="music_data_first_fill",
        replace_existing=True,
    )

    _sync_scheduler_jobs()


def refresh_scheduler_jobs():
    _sync_scheduler_jobs()
