"""Background runner for library scans.

A full import walks tens of thousands of files over what is often a network
mount. Running that inside the HTTP request meant the scan button blocked for
up to an hour with no feedback, died with the connection, and left the job
lock stuck. The scan now runs in a daemon thread and reports its progress,
which the clients poll.
"""

import logging
import threading
import time

from app.config import settings
from app.db import SessionLocal
from app.services.job_locking import (
    JobHeartbeat,
    release_job_lock,
    try_acquire_job_lock,
)
from app.services.recommendations.rec_cache import invalidate_library_caches
from app.services.scanner import scan_directory

logger = logging.getLogger(__name__)

_runner_guard = threading.Lock()
_scan_thread: threading.Thread | None = None

_progress_guard = threading.Lock()
_progress = {
    "is_running": False,
    "files_seen": 0,
    "added": 0,
    "last_result": None,   # "completed" | "error" | None
    "error": None,
    "started_at": None,
    "finished_at": None,
    # Who asked: "manual" (the button), "scheduled", "watch" (the folder
    # watcher importing the folders that changed) or "watch-catch-up".
    "source": None,
    # How many folders a scoped scan walked; None for the whole library.
    "folders": None,
    # Whether this scan reads every known file again (POST /scan?reread=1).
    "reread": False,
    # What the last finished scan did beyond adding tracks: rows re-read,
    # copies skipped, records regrouped, covers found. None until one ends.
    "summary": None,
}


def _update_progress(**changes):
    with _progress_guard:
        _progress.update(changes)


def get_scan_progress() -> dict:
    with _progress_guard:
        return dict(_progress)


def is_scan_running() -> bool:
    with _runner_guard:
        return _scan_thread is not None and _scan_thread.is_alive()


def start_scan_background(
    limit: int, within=None, source: str = "manual", on_done=None, reread: bool = False
) -> dict:
    """Returns {"started": bool, "reason": str}.

    `within` scopes the walk to those folders (see scanner.walk_roots);
    `on_done` is called once with the outcome when the scan has finished and
    released its lock, however it ended. `reread` reads every known file
    again (see scanner.scan_directory).
    """
    global _scan_thread

    with _runner_guard:
        if _scan_thread is not None and _scan_thread.is_alive():
            return {"started": False, "reason": "already_running"}

        db = SessionLocal()
        try:
            if not try_acquire_job_lock(db, "scan"):
                return {"started": False, "reason": "already_running"}
        finally:
            db.close()

        _update_progress(
            is_running=True,
            files_seen=0,
            added=0,
            last_result=None,
            error=None,
            started_at=time.time(),
            finished_at=None,
            source=source,
            folders=len(within) if within is not None else None,
            reread=bool(reread),
        )

        _scan_thread = threading.Thread(
            target=_run_scan,
            args=(limit, within, source, on_done, reread),
            name="library-scan",
            daemon=True,
        )
        _scan_thread.start()

    return {"started": True, "reason": "started"}


def _run_scan(limit: int, within=None, source: str = "manual", on_done=None, reread: bool = False):
    heartbeat = JobHeartbeat("scan")
    outcome = {"ok": False, "added": 0, "error": None, "source": source}

    def on_progress(files_seen: int, added: int):
        _update_progress(files_seen=files_seen, added=added)
        # Reported every hundred files and every batch — often enough that a
        # scan making any progress at all is never taken for a hung one.
        heartbeat.tick()

    try:
        result = scan_directory(
            settings.music_library_path,
            limit=limit,
            progress_callback=on_progress,
            within=within,
            reread=reread,
        )
        summary = {
            key: result.get(key, 0)
            for key in ("moved", "refreshed", "healed", "topped_up", "reread", "copies_skipped", "regrouped", "covers")
        }
        _update_progress(added=result["added"], last_result="completed", summary=summary)
        outcome.update(ok=True, added=result["added"])
        logger.info("Background scan finished: %s tracks added", result["added"])
    except ValueError as error:
        # Unmounted or misconfigured library path.
        _update_progress(last_result="error", error=str(error))
        outcome["error"] = str(error)
        logger.warning("Background scan refused: %s", error)
    except Exception:
        _update_progress(last_result="error", error="Scan failed — see the server log.")
        outcome["error"] = "Scan failed — see the server log."
        logger.exception("Background scan failed")
    finally:
        _update_progress(is_running=False, finished_at=time.time())
        invalidate_library_caches()
        try:
            from app.services.recommendations.vector_map import start_vector_rebuild_background

            start_vector_rebuild_background()
        except Exception:  # noqa: BLE001
            logger.warning("Could not start the vector map rebuild after the scan", exc_info=True)
        # New files, newest first, measured in the background slot for at
        # most an hour; the nightly run takes the rest.
        try:
            from app.services.audio_analysis import AFTER_SCAN_BATCH, AFTER_SCAN_BUDGET_SECONDS, enqueue_backlog

            enqueue_backlog(limit=AFTER_SCAN_BATCH, budget_seconds=AFTER_SCAN_BUDGET_SECONDS, newest_first=True)
        except Exception:  # noqa: BLE001
            logger.warning("Could not start audio analysis after the scan", exc_info=True)

        db = SessionLocal()
        try:
            release_job_lock(db, "scan")
        finally:
            db.close()

        # What the files do not say, asked of MusicBrainz: only where an
        # admin has switched that on.
        try:
            from app.services.metadata_lookup import start_after_scan

            start_after_scan()
        except Exception:  # noqa: BLE001
            logger.warning("Could not start the MusicBrainz lookups after the scan", exc_info=True)

        if on_done is not None:
            try:
                on_done(outcome)
            except Exception:  # noqa: BLE001
                logger.warning("Scan on_done callback failed", exc_info=True)
