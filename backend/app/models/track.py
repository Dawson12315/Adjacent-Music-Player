from sqlalchemy import BigInteger, Column, DateTime, Float, Index, Integer, String, Text, func
from sqlalchemy.orm import relationship

from app.db import Base


class Track(Base):
    __tablename__ = "tracks"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, nullable=False)
    artist = Column(String, nullable=True)
    album = Column(String, nullable=True)
    genre = Column(String, nullable=True)
    file_path = Column(String, nullable=False, unique=True)
    raw_title = Column(String, nullable=True)
    raw_artist = Column(String, nullable=True)
    raw_album = Column(String, nullable=True)
    raw_genre = Column(String, nullable=True)
    musicbrainz_recording_id = Column(String, nullable=True, index=True)
    duration_seconds = Column(Float, nullable=True)

    # Set by cleanup the first time the file cannot be found, cleared the
    # moment it is found again. A track is only deleted once it has stayed
    # missing for the whole grace period, so a NAS that drops for a night
    # costs nothing.
    missing_since = Column(DateTime, nullable=True)

    # When the MusicBrainz lookup last ran for this track, matched or not.
    # Without it an unmatchable track was retried on every pass — the
    # backfill hammered the same fifty tracks for the life of the process.
    musicbrainz_checked_at = Column(DateTime, nullable=True)
    # The nightly music-data job (services/music_data.py): when the track's
    # genres were last asked for, when its similar tracks were, and how many
    # plays the catalogue has counted for its recording (null: not asked, or
    # not known there). The count decides which tracks are worth asking
    # similar tracks for, since the catalogue only has them for played ones.
    music_data_checked_at = Column(DateTime, nullable=True)
    similar_checked_at = Column(DateTime, nullable=True)
    listen_count = Column(Integer, nullable=True)

    # The file's identity beyond its path: a moved file keeps its size and
    # modification time, which is how the scanner recognises it instead of
    # importing it again and losing its history to cleanup.
    # Big integers: a nanosecond timestamp is 1.7e18 and a lossless album
    # side can pass two gigabytes; Postgres's plain integer is 32-bit.
    file_size = Column(BigInteger, nullable=True)
    file_mtime_ns = Column(BigInteger, nullable=True)

    # Position on the record, from the tag or from a numbered filename. An
    # album page sorted by title until these existed: "01 Blessing" through
    # "21 Handling the Death" came back alphabetically. 0 means the file was
    # read and carries no number, so the scanner does not read it again.
    track_number = Column(Integer, nullable=True)
    disc_number = Column(Integer, nullable=True)

    # The record's artist, from the album-artist tag: "Various Artists" on a
    # compilation, the composer on a soundtrack. Albums group on this when it
    # is set and on the track artist otherwise, so a properly tagged
    # compilation is one album instead of one per performer. NULL means the
    # tag has not been read yet (rows from before the column existed; the
    # scanner reads them once); "" means read, and the file carries none.
    album_artist = Column(String, nullable=True)
    # The year the record came out: the date tag, else the year written on
    # the album's folder.
    year = Column(Integer, nullable=True)
    # What the scanner last derived for this row and where from, as JSON:
    # {"title": ["tag", "In the Flesh?"], "album": ["folder", "The Wall"]}.
    # A field whose value in the row differs from the one noted here was
    # changed by a person (or their script) since, and a re-read of the
    # library leaves it alone.
    scan_record = Column(Text, nullable=True)
    # Which version of the reader last read the file (scanner.SCAN_VERSION).
    # Rows below the current one are read once more as a scan passes them,
    # for what older readers did not take: the year, the disc a folder
    # names, the compilation flag. Null on rows from before the column.
    scan_version = Column(Integer, nullable=True)
    # What the file is handed over as where a client asks for the file
    # itself, for a file no player takes as it is: "flac" for an AIFF or a
    # lossless WMA, "m4a" for any other WMA (see
    # utils/files.CONVERTED_AUDIO_EXTENSIONS). Null for every file that is
    # handed over as it is, which is nearly all of them.
    stream_ext = Column(String, nullable=True)
    # When MusicBrainz was last asked about what this file does not say
    # (services/metadata_lookup.py). Null until the first time; only ever
    # set while an admin has the lookups switched on.
    lookup_checked_at = Column(DateTime, nullable=True)
    # When the file was last read for lyrics (its tags and any sidecar).
    # Null until the first read, which the scanner does as its walk passes.
    lyrics_checked_at = Column(DateTime, nullable=True)
    # What the audio itself says (services/track_flags.py): whether there are
    # sung words, in which language, and whether those words are explicit.
    # "detected" by the server, or set by an admin — which the server then
    # leaves alone. Null is "not known", a third state the radio respects.
    vocal_state = Column(String, nullable=True)  # vocal | instrumental
    language = Column(String, nullable=True)  # ISO 639-1 of the vocals
    language_confidence = Column(Float, nullable=True)
    explicit_state = Column(String, nullable=True)  # explicit | clean
    flags_set_by = Column(String, nullable=True)  # detected | admin
    # "admin" once someone has set this track's genres by hand (the track edit,
    # whether a person or their own script made it). The music-data job then
    # leaves the genres alone for good. Null: the genres are the file's and
    # the catalogue's to keep up to date.
    genres_set_by = Column(String(16), nullable=True)
    # When the server last listened for the flags, so the backlog is finite.
    flags_checked_at = Column(DateTime, nullable=True)

    # The track list sorts on lower(column) and the section jump counts on
    # it; declared here, not only in the SQLite migration runner, so Postgres
    # gets them too and the two schemas stop drifting.
    __table_args__ = (
        Index("ix_tracks_genre", "genre"),
        Index("ix_tracks_lower_artist", func.lower(artist)),
        Index("ix_tracks_lower_album", func.lower(album)),
        Index("ix_tracks_lower_title", func.lower(title)),
    )

    playlist_tracks = relationship("PlaylistTrack", back_populates="track")
    # In the order they are credited, the song's own artist first and its
    # guests after. Without an order the database chose one (SQLite:
    # alphabetical; PostgreSQL: wherever the row last landed), and a song
    # could be shown as "Guest, Artist".
    track_artists = relationship(
        "TrackArtist",
        back_populates="track",
        cascade="all, delete-orphan",
        order_by="(TrackArtist.position, TrackArtist.id)",
    )
    # In the order they were written, which is main genre first: a track
    # edit writes the main genre then its sub-genres, the scanner writes the
    # file's own tag, and the catalogue's follow strongest first. Without an
    # order the database chose one (SQLite: alphabetical), and "the first
    # genre" was whichever sorted first.
    track_genres = relationship(
        "TrackGenre",
        back_populates="track",
        cascade="all, delete-orphan",
        order_by="TrackGenre.id",
    )