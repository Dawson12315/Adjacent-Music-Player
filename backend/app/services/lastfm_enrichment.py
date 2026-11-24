from datetime import datetime
from typing import Dict, List

from app.models.app_setting import AppSetting
from app.models.track import Track
from app.models.track_artist import TrackArtist
from app.models.track_genre import GENRES_SET_BY_ADMIN, TrackGenre
from app.services.lastfm import (
    get_album_top_tags,
    get_artist_top_tags,
    get_track_top_tags,
)
from app.services.lastfm_genre_filter import clean_lastfm_genre_tags
from app.utils.artist_parsing import extract_featured_artists


def enrich_track_lastfm_tags(db, track_id: int) -> Dict:
    settings = db.query(AppSetting).first()
    api_key = settings.lastfm_api_key if settings else None

    if not api_key:
        return {
            "success": False,
            "reason": "missing_api_key",
            "track_id": track_id,
            "added_genres": [],
        }

    track = db.query(Track).filter(Track.id == track_id).first()

    if not track:
        return {
            "success": False,
            "reason": "track_not_found",
            "track_id": track_id,
            "added_genres": [],
        }

    if track.genres_set_by == GENRES_SET_BY_ADMIN:
        # Someone chose these genres by hand: Last.fm is not asked and adds
        # nothing beside them. The track counts as done so no run asks again;
        # the similar-track and similar-artist lookups do not depend on this.
        track.lastfm_tags_enriched = True
        track.lastfm_checked_at = datetime.utcnow()
        db.commit()
        return {
            "success": False,
            "reason": "genres_set_by_hand",
            "track_id": track_id,
            "added_genres": [],
        }

    if not track.musicbrainz_recording_id:
        return {
            "success": False,
            "reason": "missing_musicbrainz_recording_id",
            "track_id": track_id,
            "added_genres": [],
        }

    artist_names: List[str] = []

    if track.artist:
        artist_names.append(track.artist)

    if track.raw_artist:
        artist_names.append(track.raw_artist)

    artist_names.extend(
        row.artist_name
        for row in db.query(TrackArtist).filter(TrackArtist.track_id == track.id).all()
    )

    artist_names.extend(extract_featured_artists(track.raw_title or ""))
    artist_names.extend(extract_featured_artists(track.raw_album or ""))

    artist_names = [name.strip() for name in artist_names if name]

    lastfm_result = get_track_top_tags(
        track.musicbrainz_recording_id,
        api_key,
        track_name=track.title,
        artist_name=track.artist,
    )
    lastfm_source = "track"

    if not lastfm_result["success"]:
        if lastfm_result.get("rate_limited"):
            return {
                "success": False,
                "reason": "rate_limited",
                "track_id": track.id,
                "added_genres": [],
            }

        # Tried, and not from a throttle: remembered, so the nightly run
        # moves on to the next track instead of the same fifty for ever.
        track.lastfm_checked_at = datetime.utcnow()
        db.commit()

        return {
            "success": False,
            "reason": "lastfm_lookup_failed",
            "track_id": track.id,
            "added_genres": [],
        }

    raw_tags = lastfm_result["tags"]
    tag_counts = dict(lastfm_result.get("tag_counts") or {})

    if not raw_tags:
        album_result = get_album_top_tags(
            track.album,
            track.artist,
            api_key,
        )

        if not album_result["success"]:
            return {
                "success": False,
                "reason": "lastfm_lookup_failed",
                "track_id": track.id,
                "added_genres": [],
            }

        if album_result["tags"]:
            raw_tags = album_result["tags"]
            tag_counts = dict(album_result.get("tag_counts") or {})
            lastfm_source = "album"

    if not raw_tags:
        artist_result = get_artist_top_tags(
            track.artist,
            api_key,
        )

        if not artist_result["success"]:
            return {
                "success": False,
                "reason": "lastfm_lookup_failed",
                "track_id": track.id,
                "added_genres": [],
            }

        raw_tags = artist_result["tags"]
        if raw_tags:
            tag_counts = dict(artist_result.get("tag_counts") or {})
            lastfm_source = "artist"

    cleaned_tags = clean_lastfm_genre_tags(
        raw_tags,
        artist_names=artist_names,
        track_title=track.title,
        album_title=track.album,
    )

    # Each cleaned tag's weight is the Last.fm count of the raw tag(s) it
    # came from; cleaning can fold two raw tags into one name, so take the
    # larger. A tag the filter rejects never reaches the table.
    weights: Dict[str, int] = {}
    for raw_tag in raw_tags:
        for name in clean_lastfm_genre_tags(
            [raw_tag], artist_names=artist_names, track_title=track.title, album_title=track.album
        ):
            key = name.casefold()
            weights[key] = max(weights.get(key, 0), int(tag_counts.get(raw_tag, 0) or 0))

    existing_rows = db.query(TrackGenre).filter(TrackGenre.track_id == track.id).all()
    existing_keys = {row.genre.casefold() for row in existing_rows if row.genre}

    # Rows written before weights were recorded learn theirs now, which is
    # also how the nightly backfill works: asking again for a track fills
    # in what its tags weigh.
    for row in existing_rows:
        key = (row.genre or "").casefold()
        if key in weights and (row.weight is None or row.source is None):
            row.weight = weights[key]
            row.source = "lastfm"

    added_genres: List[str] = []

    for genre_name in cleaned_tags:
        if genre_name.casefold() in existing_keys:
            continue

        db.add(
            TrackGenre(
                track_id=track.id,
                genre=genre_name,
                weight=weights.get(genre_name.casefold()),
                source="lastfm",
            )
        )
        existing_keys.add(genre_name.casefold())
        added_genres.append(genre_name)

    track.lastfm_tags_enriched = True

    db.commit()

    return {
        "success": True,
        "reason": "ok",
        "track_id": track.id,
        "raw_tags": raw_tags,
        "cleaned_tags": cleaned_tags,
        "added_genres": added_genres,
        "tag_weights": weights,
        "lastfm_source": lastfm_source
    }