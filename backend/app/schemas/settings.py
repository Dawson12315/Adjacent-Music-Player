from typing import Optional

from pydantic import BaseModel


class AppSettingsResponse(BaseModel):
    """The settings row as the Settings screen reads it."""

    cleanup_enabled: bool
    cleanup_time: Optional[str] = None
    scan_enabled: bool
    scan_time: Optional[str] = None
    watch_enabled: bool = False
    lyrics_generation_enabled: bool = False
    lyrics_model: Optional[str] = None
    lyrics_time: Optional[str] = None
    audio_analysis_enabled: bool = True
    audio_analysis_time: Optional[str] = None
    music_data_enabled: bool = True
    lookup_enabled: bool = False
    music_data_time: Optional[str] = None


class AppSettingsUpdate(BaseModel):
    """A full replace of the scheduled jobs' switches and times. The fields
    added later are keep-on-None, so a client built before one existed does
    not switch it off by leaving it out. Fields this server no longer has
    (an older client may still send them) are ignored."""

    cleanup_enabled: bool
    cleanup_time: Optional[str] = None
    scan_enabled: bool
    scan_time: Optional[str] = None
    # Keep-on-None as well: a client built before the folder watch existed
    # leaves it out, and must not switch it off by doing so.
    watch_enabled: Optional[bool] = None
    # Also keep-on-None, for the same reason.
    lyrics_generation_enabled: Optional[bool] = None
    lyrics_model: Optional[str] = None
    lyrics_time: Optional[str] = None
    # Keep-on-None too.
    audio_analysis_enabled: Optional[bool] = None
    audio_analysis_time: Optional[str] = None
    # Keep-on-None too.
    music_data_enabled: Optional[bool] = None
    lookup_enabled: Optional[bool] = None
    music_data_time: Optional[str] = None
