from sqlalchemy import Column, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import relationship

from app.db import Base

# The source of genres someone set by hand, on the rows and on
# Track.genres_set_by. Enrichment never touches a track marked with it.
GENRES_SET_BY_ADMIN = "admin"


class TrackGenre(Base):
    __tablename__ = "track_genres"

    id = Column(Integer, primary_key=True, index=True)

    track_id = Column(Integer, ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False)
    genre = Column(String, nullable=False)
    # How strongly the tag applies (1–100, from the catalogue's votes), and
    # where the row came from: "file" for the scanner, "musicbrainz" for the
    # music-data job, "admin" for genres set by hand in the track edit. (Rows
    # carried over from a source that has since been retired keep its name
    # until the music-data job has replaced them; see db_migrations.) Both
    # nullable so older installs gain the columns at boot; a missing weight
    # reads as "full".
    weight = Column(Integer, nullable=True)
    source = Column(String(16), nullable=True)

    track = relationship("Track", back_populates="track_genres")

    __table_args__ = (
        UniqueConstraint("track_id", "genre", name="uq_track_genre_pair"),
        Index("ix_track_genres_genre", "genre"),
    )