from typing import Optional

from pydantic import BaseModel


class AppSettingsResponse(BaseModel):
    """Secrets are write-only: the API reports whether they are configured,
    never their values. The api_key is not secret (Last.fm puts it in the
    user-facing auth URL) so it round-trips to prefill the settings form."""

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
    music_data_time: Optional[str] = None
    lastfm_enrichment_enabled: bool
    lastfm_enrichment_time: Optional[str] = None
    lastfm_api_key: Optional[str] = None
    lastfm_api_secret_set: bool = False
    lastfm_username: Optional[str] = None
    lastfm_session_key_set: bool = False


class AppSettingsUpdate(BaseModel):
    """lastfm_api_secret is keep-on-None: clients no longer receive the stored
    secret, so omitting it must not erase it. Send a new value to replace it or
    an empty string to clear it. The session key is only ever written by the
    server's own Last.fm session flow and cannot be set here."""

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
    music_data_time: Optional[str] = None
    lastfm_enrichment_enabled: bool = False
    lastfm_enrichment_time: Optional[str] = None
    lastfm_api_key: Optional[str] = None
    lastfm_api_secret: Optional[str] = None
    lastfm_username: Optional[str] = None