from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class TrackResponse(BaseModel):
    id: int
    title: str
    artist: Optional[str] = None
    album: Optional[str] = None
    genre: Optional[str] = None
    genres: List[str] = Field(default_factory=list)
    artists: List[str] = Field(default_factory=list)
    # The record's artist: the album-artist tag when the file has one, else
    # the track artist. What the album the track belongs to is filed under.
    album_artist: Optional[str] = None
    file_path: str
    # The kind of file a client is handed at Original quality, without its
    # dot. The file's own extension, except for a file no player takes as it
    # is: an AIFF says "flac" and a WMA "m4a" (or "flac" when it is a
    # lossless one), because that is what the server converts it to.
    file_ext: Optional[str] = None
    artwork_path: Optional[str] = None
    album_artwork_path: Optional[str] = None
    artist_artwork_path: Optional[str] = None
    raw_title: Optional[str] = None
    raw_artist: Optional[str] = None
    raw_album: Optional[str] = None
    raw_genre: Optional[str] = None
    musicbrainz_recording_id: Optional[str] = None
    duration_seconds: Optional[float] = None
    track_number: Optional[int] = None
    disc_number: Optional[int] = None
    # The year the record came out, where the file or its folder says.
    year: Optional[int] = None
    # What the audio says (services/track_flags.py): vocal | instrumental,
    # the vocals' language, explicit | clean. Null is "not known".
    vocal_state: Optional[str] = None
    language: Optional[str] = None
    explicit_state: Optional[str] = None

    class Config:
        from_attributes = True


class TrackWithStatsResponse(TrackResponse):
    play_count: int = 0
    skip_count: int = 0
    completion_count: int = 0
    like_count: int = 0
    last_played_at: Optional[datetime] = None
