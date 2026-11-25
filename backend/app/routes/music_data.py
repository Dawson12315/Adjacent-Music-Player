"""Music data: the nightly fetch of genres and neighbours from ListenBrainz
and MusicBrainz (services/music_data.py), for the Settings card.

* GET  /music-data/status   coverage and the running job
* POST /music-data/run      start a run now rather than tonight
* POST /music-data/stop     stop the run that is going
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.dependencies.auth import require_admin
from app.models.user import User
from app.services import music_data
from app.services.musicbrainz_backfill_runner import is_musicbrainz_backfill_running

router = APIRouter()


@router.get("/music-data/status", tags=["music-data"])
def music_data_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    enabled, at = music_data.music_data_settings()
    response = JSONResponse(
        content={
            **music_data.coverage(db),
            "matching_running": is_musicbrainz_backfill_running(),
            "job": {"enabled": enabled, "time": at, **music_data.get_progress()},
        }
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/music-data/run", tags=["music-data"], status_code=202)
def run_now(
    current_user: User = Depends(require_admin),
):
    """Start a run now. 409 when the job is switched off."""
    enabled, _at = music_data.music_data_settings()
    if not enabled:
        raise HTTPException(status_code=409, detail={"code": "music_data_off", "message": "Music data is turned off in Settings."})
    started = music_data.start_background()
    return {"started": started, **music_data.get_progress()}


@router.post("/music-data/stop", tags=["music-data"])
def stop_now(
    current_user: User = Depends(require_admin),
):
    music_data.stop_run()
    return music_data.get_progress()
