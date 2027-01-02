from sqlalchemy import Column, ForeignKey, Integer, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import relationship

from app.db import Base


class TrackArtist(Base):
    __tablename__ = "track_artists"

    id = Column(Integer, primary_key=True, index=True)
    track_id = Column(Integer, ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False, index=True)
    artist_name = Column(String, nullable=False, index=True)
    position = Column(Integer, nullable=False, default=0)
    # How the song bills this act (see `library_grouping.settle_billing`):
    # 0 a guest ("feat. Ada Vale", in the artist field or in the title);
    # 1 named in the song's own artist field beside its artist ("Marlow
    #   Finch & Ada Vale");
    # 2 the song's artist, or billed beside them on most of the record the
    #   song is on, which makes the record theirs too.
    # The Artists list shows whoever has a 2. None on a row nothing has
    # settled yet (written before 1 Jan 2027, or since the last scan).
    billing = Column(SmallInteger, nullable=True)

    track = relationship("Track", back_populates="track_artists")

    __table_args__ = (
        UniqueConstraint("track_id", "artist_name", name="uq_track_artist_pair"),
    )