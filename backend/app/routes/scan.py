import logging

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.dependencies.auth import get_current_user, require_admin
from app.models.app_setting import AppSetting
from app.models.user import User
from app.schemas.scan import ScanStartResponse
from app.services import kept_names, metadata_lookup
from app.services.recommendations.rec_cache import invalidate_library_caches
from app.services.folder_watch import get_watch_status
from app.services.scan_runner import get_scan_progress, start_scan_background

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/scan", response_model=ScanStartResponse, tags=["scan"])
def run_scan(
    limit: int = 100000,
    # Read every known file again and re-derive its fields with the current
    # reader, keeping what was changed by hand (scanner.scan_directory).
    reread: bool = False,
    current_user: User = Depends(require_admin),
):
    """Kick off a background library scan.

    The scan used to run inside this request; on a large library over a
    network mount that blocked for up to an hour, died with the connection,
    and orphaned the job lock. Poll /scan/progress for status.
    """
    result = start_scan_background(limit, reread=reread)

    logger.info(
        "Scan requested by %s: %s", current_user.username, result["reason"]
    )

    return result


@router.get("/scan/progress", tags=["scan"])
def scan_progress(
    current_user: User = Depends(get_current_user),
):
    # The folder watcher's state rides along under "watch"; clients from
    # before it existed ignore the extra key.
    response = JSONResponse(content={**get_scan_progress(), "watch": get_watch_status()})
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


# --- What the files do not say, asked of MusicBrainz ---------------------------


class LookupUndo(BaseModel):
    # The tracks to put back as they were; `all` for every one.
    track_ids: Optional[list[int]] = None
    all: bool = False


def _lookups_enabled(db: Session) -> bool:
    settings = db.query(AppSetting).first()
    return bool(settings and settings.lookup_enabled)


@router.get("/scan/lookups", tags=["scan"])
def lookups(
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Whether lookups are on, what the job is doing, and every file a
    lookup filled something in for: the field, what was there, what is
    there now and the MusicBrainz page it came from."""
    listed = metadata_lookup.list_changes(db, limit=min(max(limit, 0), 500), offset=max(offset, 0))
    response = JSONResponse(content={"enabled": _lookups_enabled(db), "status": metadata_lookup.status(), **listed})
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/scan/lookups/run", tags=["scan"], status_code=202)
def run_lookups(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Start the lookups now. Refused while they are switched off: asking
    MusicBrainz sends it album and artist names, which is the admin's call."""
    if not _lookups_enabled(db):
        raise HTTPException(status_code=409, detail="Lookups are switched off in Settings.")
    return metadata_lookup.start_background()


@router.post("/scan/lookups/stop", tags=["scan"])
def stop_lookups(current_user: User = Depends(require_admin)):
    return {"stopping": metadata_lookup.stop()}


class KeptName(BaseModel):
    field: str
    shown: str
    in_files: str


class KeptNamesPutBack(BaseModel):
    # The names to show as their files give them again; `all` for every one.
    names: Optional[list[KeptName]] = None
    all: bool = False


@router.get("/scan/kept-names", tags=["scan"])
def kept_names_list(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """The artist and album names this library keeps from an older build,
    which showed them differently from their files: each with the name in
    the files and how many songs show it. Empty on a library that was
    never imported by such a build."""
    response = JSONResponse(content=kept_names.list_kept(db))
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/scan/kept-names/put-back", tags=["scan"])
def kept_names_put_back(
    payload: KeptNamesPutBack,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Show the names listed, or all of them, as their files give them.
    A name put back is the file's from then on."""
    if not payload.all and not payload.names:
        raise HTTPException(status_code=400, detail="Name the names, or ask for all.")
    changed = kept_names.put_back(db, None if payload.all else [name.model_dump() for name in payload.names])
    if changed:
        invalidate_library_caches()
    return {"changed": changed}


@router.post("/scan/lookups/undo", tags=["scan"])
def undo_lookups(
    payload: LookupUndo,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Put back what lookups filled in, for the tracks named or for all.
    A field put back is never filled again."""
    if not payload.all and not payload.track_ids:
        raise HTTPException(status_code=400, detail="Name the tracks, or ask for all.")
    undone = metadata_lookup.undo(db, None if payload.all else payload.track_ids)
    if undone:
        invalidate_library_caches()
    return {"undone": undone}
