"""Removing what Last.fm gave the library.

Last.fm's API terms ask that its data be deleted when the API is no longer
used, and Adjacent no longer uses it (services/music_data.py does that work
from MusicBrainz and ListenBrainz). This takes out every row that came from
Last.fm and keeps everything that did not:

  * similar-artist and similar-track rows marked as Last.fm's go;
  * genre rows marked as Last.fm's go;
  * genre rows from before sources were recorded are sorted out one track at
    a time: a row that is the file's own tag (or a piece of it) is the
    file's and stays; on a track Last.fm enrichment wrote to, the rest is
    taken to be Last.fm's and goes; on a track it never wrote to, the rest
    can only be a person's edit, which is marked as one and stays.

Genres someone set by hand are never touched.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.models.music_similarity import ArtistSimilarity, TrackSimilarity
from app.models.track import Track
from app.models.track_genre import GENRES_SET_BY_ADMIN, TrackGenre
from app.services.music_data import from_the_file

logger = logging.getLogger(__name__)

SOURCE_LASTFM = "lastfm"
CHUNK = 2000


def remove_lastfm_data(db: Session) -> dict:
    """Delete every row Last.fm supplied. Safe to run more than once."""
    artist_rows = db.query(ArtistSimilarity).filter(ArtistSimilarity.source == SOURCE_LASTFM).delete(synchronize_session=False)
    track_rows = db.query(TrackSimilarity).filter(TrackSimilarity.source == SOURCE_LASTFM).delete(synchronize_session=False)
    genre_rows = db.query(TrackGenre).filter(TrackGenre.source == SOURCE_LASTFM).delete(synchronize_session=False)
    db.commit()

    # Rows from before sources were recorded.
    unlabelled_ids = [
        row[0]
        for row in db.query(TrackGenre.track_id).filter(TrackGenre.source.is_(None) | (TrackGenre.source == "legacy")).distinct()
    ]
    kept_as_file = removed = edits_recognised = 0
    for start in range(0, len(unlabelled_ids), CHUNK):
        chunk = unlabelled_ids[start : start + CHUNK]
        tracks = {track.id: track for track in db.query(Track).filter(Track.id.in_(chunk))}
        by_track: dict[int, list[TrackGenre]] = {}
        for row in db.query(TrackGenre).filter(TrackGenre.track_id.in_(chunk), TrackGenre.source.is_(None) | (TrackGenre.source == "legacy")):
            by_track.setdefault(row.track_id, []).append(row)
        for track_id, rows in by_track.items():
            track = tracks.get(track_id)
            if track is None:
                continue
            if track.genres_set_by == GENRES_SET_BY_ADMIN:
                for row in rows:
                    row.source = GENRES_SET_BY_ADMIN
                continue
            unexplained = [row for row in rows if not from_the_file(row.genre, track.raw_genre)]
            if unexplained and not track.lastfm_tags_enriched:
                # Enrichment never wrote to this track: an edit from before
                # edits were marked. Mark it, and keep it as it was set.
                for row in rows:
                    row.source = GENRES_SET_BY_ADMIN
                track.genres_set_by = GENRES_SET_BY_ADMIN
                edits_recognised += 1
                continue
            for row in rows:
                if from_the_file(row.genre, track.raw_genre):
                    row.source = "file"
                    kept_as_file += 1
                else:
                    db.delete(row)
                    removed += 1
        db.commit()

    summary = {
        "similar_artist_rows": int(artist_rows or 0),
        "similar_track_rows": int(track_rows or 0),
        "genre_rows": int(genre_rows or 0) + removed,
        "file_genre_rows_labelled": kept_as_file,
        "edits_recognised": edits_recognised,
    }
    logger.info("Last.fm data removed: %s", summary)
    return summary
