"""What an outside catalogue says is near what: similar artists, similar
tracks, and the catalogue's identifier for each artist in the library.

These tables are named for what they hold, not for who filled them. Each row
carries its `source` ("listenbrainz" today), so a catalogue can be replaced
without the map, the recommender or radio noticing: they read the pairs and
the scores and nothing else.
"""

from datetime import datetime

from sqlalchemy import Column, DateTime, Float, ForeignKey, Index, Integer, String, UniqueConstraint

from app.db import Base

SOURCE_LISTENBRAINZ = "listenbrainz"


class ArtistSimilarity(Base):
    """One artist is near another. Keys are normalised artist names, so a
    neighbour that is not in the library yet matches the day it arrives."""

    __tablename__ = "artist_similarity"

    id = Column(Integer, primary_key=True)
    source_artist_key = Column(String, nullable=False)
    source_artist_name = Column(String, nullable=False)
    similar_artist_key = Column(String, nullable=False)
    similar_artist_name = Column(String, nullable=False)
    # 0–1 within the source artist's own list: 1.0 is its nearest neighbour.
    match_score = Column(Float, nullable=True)
    source_mbid = Column(String, nullable=True)
    similar_mbid = Column(String, nullable=True)
    source = Column(String(16), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("source_artist_key", "similar_artist_key", name="uq_artist_similarity_keys"),
        Index("ix_artist_similarity_source_artist", "source_artist_key"),
        Index("ix_artist_similarity_similar_artist", "similar_artist_key"),
    )


class TrackSimilarity(Base):
    """One track in the library is near another track in the library. Pairs
    whose other end is not here are not kept: there is nothing to play."""

    __tablename__ = "track_similarity"

    id = Column(Integer, primary_key=True)
    source_track_id = Column(Integer, ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False)
    similar_track_id = Column(Integer, ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False)
    match_score = Column(Float, nullable=True)
    source = Column(String(16), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("source_track_id", "similar_track_id", name="uq_track_similarity_tracks"),
        Index("ix_track_similarity_source_track", "source_track_id"),
        Index("ix_track_similarity_similar_track", "similar_track_id"),
    )


class ArtistLookup(Base):
    """An artist in the library as the catalogue knows it: its MusicBrainz
    id (learnt from its tracks), and when its neighbours were last asked for,
    so an artist the catalogue has nothing for is not asked again nightly."""

    __tablename__ = "artist_lookups"

    artist_key = Column(String, primary_key=True)
    artist_name = Column(String, nullable=False)
    mbid = Column(String, nullable=True)
    similar_checked_at = Column(DateTime, nullable=True)
    similar_count = Column(Integer, nullable=False, default=0, server_default="0")
