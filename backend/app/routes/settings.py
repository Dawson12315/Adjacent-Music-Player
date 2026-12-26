from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db import get_db
from app.dependencies.auth import require_admin
from app.models.app_setting import AppSetting
from app.models.track import Track
from app.models.user import User
from app.schemas.database import DatabaseConnectionRequest
from app.schemas.settings import AppSettingsResponse, AppSettingsUpdate
from app.services.musicbrainz_backfill_runner import (
    is_musicbrainz_backfill_running,
    start_musicbrainz_backfill_background,
)
from app.services.folder_watch import sync_folder_watch
from app.services.scheduler import refresh_scheduler_jobs
from app.services.audio_analysis import DEFAULT_TIME as AUDIO_DEFAULT_TIME
from app.services.music_data import DEFAULT_TIME as MUSIC_DATA_DEFAULT_TIME

router = APIRouter()


def settings_response(settings: AppSetting) -> dict:
    return {
        "cleanup_enabled": settings.cleanup_enabled,
        "cleanup_time": settings.cleanup_time,
        "scan_enabled": settings.scan_enabled,
        "scan_time": settings.scan_time,
        "watch_enabled": bool(settings.watch_enabled),
        "lyrics_generation_enabled": bool(settings.lyrics_generation_enabled),
        "lyrics_model": settings.lyrics_model or "base",
        "lyrics_time": settings.lyrics_time,
        "audio_analysis_enabled": settings.audio_analysis_enabled is not False,
        "audio_analysis_time": settings.audio_analysis_time or AUDIO_DEFAULT_TIME,
        "music_data_enabled": settings.music_data_enabled is not False,
        "music_data_time": settings.music_data_time or MUSIC_DATA_DEFAULT_TIME,
        "lookup_enabled": bool(settings.lookup_enabled),
    }


def get_or_create_settings(db: Session) -> AppSetting:
    settings = db.query(AppSetting).first()

    if settings:
        return settings

    settings = AppSetting(
        cleanup_enabled=False,
        cleanup_time=None,
        scan_enabled=False,
        scan_time=None,
        watch_enabled=False,
        lyrics_generation_enabled=False,
        lyrics_model=None,
        lyrics_time=None,
        audio_analysis_enabled=True,
        audio_analysis_time=None,
        music_data_enabled=True,
        music_data_time=None,
        lookup_enabled=False,
    )

    db.add(settings)
    db.commit()
    db.refresh(settings)

    return settings


@router.get("/settings", response_model=AppSettingsResponse, tags=["settings"])
def get_settings(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    settings = get_or_create_settings(db)
    return settings_response(settings)


@router.put("/settings", response_model=AppSettingsResponse, tags=["settings"])
def update_settings(
    payload: AppSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    settings = get_or_create_settings(db)

    settings.cleanup_enabled = payload.cleanup_enabled
    settings.cleanup_time = payload.cleanup_time
    settings.scan_enabled = payload.scan_enabled
    settings.scan_time = payload.scan_time
    if payload.watch_enabled is not None:
        settings.watch_enabled = payload.watch_enabled
    if payload.lyrics_generation_enabled is not None:
        settings.lyrics_generation_enabled = payload.lyrics_generation_enabled
    if payload.lyrics_model is not None:
        from app.services.lyrics_engine import DEFAULT_LYRICS_MODEL, LYRICS_MODELS

        settings.lyrics_model = payload.lyrics_model if payload.lyrics_model in LYRICS_MODELS else DEFAULT_LYRICS_MODEL
    if payload.lyrics_time is not None:
        settings.lyrics_time = payload.lyrics_time or None
    if payload.audio_analysis_enabled is not None:
        settings.audio_analysis_enabled = payload.audio_analysis_enabled
    if payload.audio_analysis_time is not None:
        settings.audio_analysis_time = payload.audio_analysis_time or None
    if payload.music_data_enabled is not None:
        settings.music_data_enabled = payload.music_data_enabled
    if payload.music_data_time is not None:
        settings.music_data_time = payload.music_data_time or None
    if payload.lookup_enabled is not None:
        settings.lookup_enabled = payload.lookup_enabled

    db.commit()
    db.refresh(settings)
    refresh_scheduler_jobs()
    # Starts or stops the watcher thread to match; a no-op when unchanged.
    sync_folder_watch(enabled=bool(settings.watch_enabled))

    return settings_response(settings)


@router.post("/settings/musicbrainz/resume", tags=["settings"])
def resume_musicbrainz_backfill(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    tracks_missing_mbid = (
        db.query(func.count(Track.id))
        .filter(Track.musicbrainz_recording_id.is_(None))
        .scalar()
        or 0
    )

    if tracks_missing_mbid == 0:
        return {
            "started": False,
            "reason": "nothing_to_resume",
        }

    if is_musicbrainz_backfill_running():
        return {
            "started": False,
            "reason": "already_running",
        }

    started = start_musicbrainz_backfill_background()

    return {
        "started": started,
        "reason": "started" if started else "already_running",
    }

# ---------------------------------------------------------------------------
# Database — multi-user status, Postgres connection testing, and the
# SQLite → Postgres migration. All admin-only.
# ---------------------------------------------------------------------------


@router.get("/settings/database", tags=["settings"])
def database_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from pathlib import Path

    from app.config import RUNTIME_DATABASE_CONFIG_PATH, settings as app_config
    from app.db import Base, engine
    from app.services.pg_migration import get_migration_progress, mask_database_url

    dialect = engine.dialect.name
    size_bytes = None
    migrated_at = None

    if dialect == "sqlite":
        raw_path = app_config.database_url.replace("sqlite:///", "", 1)
        db_file = Path(raw_path)
        if db_file.exists():
            size_bytes = db_file.stat().st_size

    if RUNTIME_DATABASE_CONFIG_PATH.exists():
        try:
            import json as json_module

            migrated_at = json_module.loads(
                RUNTIME_DATABASE_CONFIG_PATH.read_text(encoding="utf-8")
            ).get("migrated_at")
        except (OSError, ValueError):
            migrated_at = None

    from sqlalchemy import select as sa_select

    row_count = 0
    for table in Base.metadata.sorted_tables:
        row_count += (
            db.execute(sa_select(func.count()).select_from(table)).scalar() or 0
        )

    return {
        "engine": "postgresql" if dialect == "postgresql" else "sqlite",
        "multi_user": dialect == "postgresql",
        "url_masked": mask_database_url(app_config.database_url),
        "size_bytes": size_bytes,
        "row_count": row_count,
        "table_count": len(Base.metadata.sorted_tables),
        "migrated_at": migrated_at,
        "migration": get_migration_progress(),
    }


@router.post("/settings/database/test", tags=["settings"])
def test_database_connection(
    payload: DatabaseConnectionRequest,
    current_user: User = Depends(require_admin),
):
    from app.services.pg_migration import test_connection

    result = test_connection(payload)

    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])

    return result


@router.post("/settings/database/migrate", status_code=202, tags=["settings"])
def start_database_migration(
    payload: DatabaseConnectionRequest,
    current_user: User = Depends(require_admin),
):
    from app.services.pg_migration import (
        describe_existing_rows,
        start_migration_background,
        test_connection,
    )

    # The UI gates on a successful test, but the API must not trust that.
    preflight = test_connection(payload)
    if not preflight["ok"]:
        raise HTTPException(status_code=400, detail=preflight["error"])

    if preflight["target_state"] == "occupied_adjacent" and not payload.wipe_existing:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Database “{payload.database}” already holds Adjacent data "
                f"({describe_existing_rows(preflight['existing_rows'])}). "
                "Confirm that it should be replaced, or point at a different database."
            ),
        )

    result = start_migration_background(payload)

    if not result["started"]:
        if result["reason"] == "already_postgres":
            raise HTTPException(
                status_code=409, detail="This install already runs on PostgreSQL."
            )
        if result["reason"].startswith("job_running:"):
            job = result["reason"].split(":", 1)[1]
            raise HTTPException(
                status_code=409,
                detail=f"A background job is running ({job}). Wait for it to finish.",
            )
        raise HTTPException(status_code=409, detail="A migration is already running.")

    return {"started": True}


@router.get("/settings/database/migration", tags=["settings"])
def database_migration_progress(
    current_user: User = Depends(require_admin),
):
    from app.services.pg_migration import get_migration_progress

    return get_migration_progress()
