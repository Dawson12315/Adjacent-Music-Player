from collections import Counter

from fastapi import HTTPException
from sqlalchemy.orm import Session, selectinload

from app.models.playlist import Playlist
from app.models.playlist_track import PlaylistTrack
from app.models.track import Track
from app.services.recommendations.dismissals import dismissed_track_ids
from app.services.recommendations.diversification import diversify_tracks
from app.services.recommendations.genre_utils import (
    get_track_families,
    get_track_genres,
    is_canonical_family,
    map_genre_to_family,
)
from app.services.recommendations.ranking import rank_candidates
from app.services.recommendations.retrieval import retrieve_candidates
from app.services.recommendations.rec_cache import get_or_build
from app.services.recommendations.user_taste import build_user_taste_profile
from app.services.track_responses import build_track_responses


def _normalize_artist_key(value: str | None) -> str:
    return (value or "").strip().casefold()


def _normalize_album_key(track: Track) -> str:
    artist_key = _normalize_artist_key(track.artist)
    album_key = (track.album or "").strip().casefold()
    return f"{artist_key}::{album_key}"


def _serialize_playlist_profile(
    playlist_profile: dict,
    seed_track_ids: list[int],
    exclude_track_ids: list[int],
) -> dict:
    return {
        "playlist_track_ids": seed_track_ids,
        "track_count": playlist_profile["track_count"],
        "family_counts": dict(playlist_profile["family_counts"]),
        "genre_counts": dict(playlist_profile["genre_counts"]),
        "primary_families": playlist_profile["primary_families"],
        "metadata_sparse": playlist_profile["metadata_sparse"],
        "focused_playlist": playlist_profile["focused_playlist"],
        "dominant_family_share": playlist_profile["dominant_family_share"],
        "dominant_track_share": playlist_profile.get("dominant_track_share", 0.0),
        "genre_restriction_relaxed": playlist_profile.get("genre_restriction_relaxed", False),
        "is_multi_cluster": playlist_profile["is_multi_cluster"],
        "shape_from_songs": playlist_profile.get("shape_from_songs", False),
        "tracks_per_family": dict(playlist_profile.get("tracks_per_family", {})),
        "excluded_track_ids": exclude_track_ids,
        "tracks": playlist_profile["tracks"],
    }


# A playlist this long, this much of one genre, may hear a neighbour: see
# `genre_restriction_relaxed` below.
# What share of the map's nearness bonus a track keeps when its artist is
# already in the playlist being suggested for. Playlist suggestions only:
# For You and radio are not "what is missing from this list".
KNOWN_ARTIST_MAP_SHARE = 0.25
USER_TASTE_TTL_SECONDS = 180
RELAX_GENRE_MIN_TRACKS = 20
RELAX_GENRE_DOMINANT_SHARE = 0.80
# Read from its songs, a genre is part of a playlist's shape when at least
# this share of the songs are that genre first; fewer is a guest.
SHAPE_FAMILY_MIN_SHARE = 0.15


def build_playlist_profile(
    playlist_tracks: list[Track],
    allow_genre_relaxation: bool = False,
    shape_from_songs: bool = False,
) -> dict:
    """What a list of tracks is, for the recommender.

    `shape_from_songs` is for a real playlist. Whether a playlist is one
    thing, two, or a mix decides how far its suggestions may wander, and
    that used to be read from every genre label its songs carry. A song has
    a main genre and several finer ones; "Pop, Dark Pop, Alternative Pop,
    Electropop" is one kind of song under four labels, and the labels fall
    into three families. A playlist of one artist therefore read as a
    three-way mix, and a mix is given room for the listener's other
    favourites. With this on, each song counts once, as its main genre.
    """
    genre_counts = Counter()
    family_counts = Counter()
    artist_counts = Counter()
    album_counts = Counter()
    # Each track once, under the first curated family it belongs to — the
    # share of *songs* in a genre, which `family_counts` (family mentions,
    # several per multi-genre track) does not give.
    tracks_per_family = Counter()
    playlist_debug_tracks = []

    for track in playlist_tracks:
        track_genres = get_track_genres(track)
        normalized_unique_genres: list[str] = []
        seen_genres = set()

        for genre in track_genres:
            normalized = genre.strip()
            normalized_key = normalized.casefold()
            if not normalized or normalized_key in seen_genres:
                continue

            seen_genres.add(normalized_key)
            normalized_unique_genres.append(normalized)

        unique_families: list[str] = []
        seen_families = set()

        for genre in normalized_unique_genres:
            family = map_genre_to_family(genre)
            genre_counts[genre] += 1

            if family in seen_families:
                continue

            seen_families.add(family)
            unique_families.append(family)
            family_counts[family] += 1

        track_family = next(
            (family for family in unique_families if is_canonical_family(family)),
            unique_families[0] if unique_families else None,
        )
        if track_family is not None:
            tracks_per_family[track_family] += 1

        artist_key = _normalize_artist_key(track.artist)
        if artist_key:
            artist_counts[artist_key] += 1

        album_key = _normalize_album_key(track)
        if track.album and album_key:
            album_counts[album_key] += 1

        playlist_debug_tracks.append(
            {
                "track_id": track.id,
                "title": track.title,
                "artist": track.artist,
                "album": track.album,
                "genres": get_track_genres(track),
                "families": get_track_families(track),
            }
        )

    primary_families = [family for family, _count in family_counts.most_common(5)]
    track_count = len(playlist_tracks)
    metadata_sparse = len(family_counts) == 0

    # Playlist-shape classification only trusts the curated family buckets.
    # Long-tail self-mapped genres still participate in *matching* via
    # family_counts, but letting each of them count as its own family made
    # every tag-enriched playlist look eclectic and misfired the focused
    # and multi-cluster gates downstream.
    canonical_counts = Counter(
        {
            family: count
            for family, count in family_counts.items()
            if is_canonical_family(family)
        }
    )
    shape_counts = canonical_counts if canonical_counts else family_counts

    focused_playlist = len(shape_counts) <= 2 if shape_counts else False

    family_count_values = [count for _family, count in shape_counts.most_common(5)]
    dominant_family_share = 0.0
    if family_count_values:
        dominant_family_share = max(family_count_values) / max(sum(family_count_values), 1)

    if shape_from_songs and tracks_per_family and track_count:
        # Each song once, as its main genre. A family is part of the shape
        # when enough of the songs are it; the rest are guests.
        placed = sum(tracks_per_family.values())
        shape_families = [
            family
            for family, count in tracks_per_family.most_common()
            if count / placed >= SHAPE_FAMILY_MIN_SHARE
        ]
        family_count_values = [tracks_per_family[family] for family in shape_families]
        focused_playlist = len(shape_families) <= 2
        dominant_family_share = max(tracks_per_family.values()) / placed

    is_multi_cluster = (
        not metadata_sparse
        and not focused_playlist
        and len(family_count_values) >= 3
        and dominant_family_share < 0.50
    )

    # A playlist that has found its genre may hear a neighbour. Twenty songs
    # with one genre on four in five of them is a settled taste, not an
    # accident, and the strict gates downstream — built to stop a two-genre
    # playlist drifting — only ever offered it more of the same. The share
    # is of songs, per the request, not of family mentions. Only when the
    # caller allows it: a one-track "similar" seed or a for-you list is not
    # a playlist that has settled on anything.
    dominant_track_share = (
        max(tracks_per_family.values()) / track_count
        if tracks_per_family and track_count
        else 0.0
    )
    genre_restriction_relaxed = bool(
        allow_genre_relaxation
        and track_count >= RELAX_GENRE_MIN_TRACKS
        and dominant_track_share >= RELAX_GENRE_DOMINANT_SHARE
    )

    return {
        "track_ids": [track.id for track in playlist_tracks],
        "track_count": track_count,
        "genre_counts": genre_counts,
        "family_counts": family_counts,
        "tracks_per_family": tracks_per_family,
        "artist_counts": artist_counts,
        "album_counts": album_counts,
        "primary_families": primary_families,
        "metadata_sparse": metadata_sparse,
        "focused_playlist": focused_playlist,
        "dominant_family_share": dominant_family_share,
        "dominant_track_share": dominant_track_share,
        "genre_restriction_relaxed": genre_restriction_relaxed,
        "is_multi_cluster": is_multi_cluster,
        "shape_from_songs": bool(shape_from_songs),
        "tracks": playlist_debug_tracks,
    }


def _retrieve_and_rank_candidates(
    db: Session,
    seed_track_ids: list[int],
    playlist_profile: dict,
    refresh: int,
    playlist_id: int | None,
    retrieval_limit: int,
    user_id: int | None = None,
    user_taste: dict | None = None,
    include_recent_additions: bool = False,
    excluded_track_ids: list[int] | None = None,
    exclude_liked_behavior: bool = False,
    map_strength: float = 0.5,
    vector_query=None,
    known_artist_map_share: float = 1.0,
):
    retrieved_candidates = retrieve_candidates(
        db=db,
        playlist_track_ids=seed_track_ids,
        playlist_profile=playlist_profile,
        limit=retrieval_limit,
        refresh=refresh,
        playlist_id=playlist_id,
        user_id=user_id,
        include_recent_additions=include_recent_additions,
        excluded_track_ids=excluded_track_ids,
        exclude_liked_behavior=exclude_liked_behavior,
        vector_query=vector_query,
    )

    candidate_track_ids = list(retrieved_candidates.keys())
    if not candidate_track_ids:
        return [], {}, {}

    candidate_tracks = (
        db.query(Track)
        .options(
            selectinload(Track.track_genres),
            selectinload(Track.track_artists),
        )
        .filter(Track.id.in_(candidate_track_ids))
        .all()
    )

    cooccurrence_scores = {
        track_id: candidate.source_scores.get("cooccurrence", 0.0)
        for track_id, candidate in retrieved_candidates.items()
    }

    scored_candidates, debug_by_track_id = rank_candidates(
        candidate_tracks=candidate_tracks,
        family_counts=playlist_profile["family_counts"],
        cooccurrence_scores=cooccurrence_scores,
        playlist_artist_counts=playlist_profile["artist_counts"],
        playlist_album_counts=playlist_profile["album_counts"],
        retrieved_candidates=retrieved_candidates,
        playlist_profile=playlist_profile,
        refresh=refresh,
        playlist_id=playlist_id,
        user_taste=user_taste,
        map_strength=map_strength,
        known_artist_map_share=known_artist_map_share,
    )

    return scored_candidates, debug_by_track_id, retrieved_candidates


def _build_family_clusters(
    playlist_tracks: list[Track],
    playlist_profile: dict,
) -> list[dict]:
    if not playlist_profile.get("is_multi_cluster", False):
        return []

    family_counts = playlist_profile["family_counts"]
    cluster_families = [
        family
        for family, count in family_counts.most_common(4)
        if count >= 2
    ]

    clusters = []
    for family in cluster_families:
        cluster_tracks = [
            track
            for track in playlist_tracks
            if family in get_track_families(track)
        ]

        if len(cluster_tracks) < 2:
            continue

        cluster_profile = build_playlist_profile(cluster_tracks)
        cluster_profile["cluster_family"] = family
        cluster_profile["is_multi_cluster"] = False
        cluster_profile["focused_playlist"] = len(cluster_profile["family_counts"]) <= 2

        clusters.append(
            {
                "family": family,
                "tracks": cluster_tracks,
                "track_ids": [track.id for track in cluster_tracks],
                "profile": cluster_profile,
            }
        )

    return clusters


def _merge_clustered_candidates(
    global_scored_candidates,
    cluster_candidate_groups,
):
    merged: dict[int, dict] = {}

    def _upsert(score, track, meta):
        existing = merged.get(track.id)

        if not existing:
            merged[track.id] = {
                "score": score,
                "track": track,
                "meta": {
                    "cluster_families": set(meta.get("cluster_families", [])),
                    "candidate_origin": meta.get("candidate_origin", "global"),
                },
            }
            return

        if score > existing["score"]:
            existing["score"] = score
            existing["track"] = track

        existing["meta"]["cluster_families"].update(meta.get("cluster_families", []))

        if meta.get("candidate_origin") == "cluster":
            existing["meta"]["candidate_origin"] = "cluster"

    for score, track in global_scored_candidates:
        _upsert(
            score,
            track,
            {
                "cluster_families": [],
                "candidate_origin": "global",
            },
        )

    for cluster_group in cluster_candidate_groups:
        family = cluster_group["family"]
        scored_candidates = cluster_group["scored_candidates"]

        for rank_index, (score, track) in enumerate(scored_candidates[:40]):
            cluster_bonus = 1.0 - (rank_index * 0.02)
            cluster_bonus = max(cluster_bonus, 0.15)

            _upsert(
                score + cluster_bonus,
                track,
                {
                    "cluster_families": [family],
                    "candidate_origin": "cluster",
                },
            )

    merged_rows = []
    for item in merged.values():
        cluster_count_bonus = 0.6 * max(len(item["meta"]["cluster_families"]) - 1, 0)
        final_score = item["score"] + cluster_count_bonus

        merged_rows.append(
            (
                final_score,
                item["track"],
                {
                    "cluster_families": sorted(item["meta"]["cluster_families"]),
                    "candidate_origin": item["meta"]["candidate_origin"],
                },
            )
        )

    merged_rows.sort(key=lambda entry: entry[0], reverse=True)
    return merged_rows


def _fallback_debug_for_track(track: Track, meta: dict | None = None) -> dict:
    meta = meta or {}

    return {
        "track_id": track.id,
        "title": track.title,
        "artist": track.artist,
        "candidate_families": get_track_families(track),
        "shared_families": [],
        "retrieval_sources": {},
        "has_alignment": False,
        "metadata_sparse": False,
        "focused_playlist": False,
        "unique_family_count": 0,
        "is_multi_cluster": False,
        "strong_similar_artist_alignment": False,
        "content_fit_score": 0.0,
        "user_affinity_score": 0.0,
        "cluster_survival_bonus": 0.0,
        "refresh_exploration_bonus": 0.0,
        "retrieval_weighted_score": 0.0,
        "tie_break_jitter": 0.0,
        "final_score": 0.0,
        "reason_summary": "Recommended for this playlist",
        "cluster_families": meta.get("cluster_families", []),
        "candidate_origin": meta.get("candidate_origin", "unknown"),
    }


def get_playlist_recommendations_from_track_ids(
    db: Session,
    seed_track_ids: list[int],
    debug: bool = False,
    refresh: int = 0,
    playlist_id: int | None = None,
    limit: int = 20,
    exclude_track_ids: list[int] | None = None,
    user_id: int | None = None,
    include_recent_additions: bool = False,
    allow_genre_relaxation: bool = False,
    exclude_from_retrieval: bool = False,
    exclude_liked_behavior: bool = False,
    diversify_families: bool = True,
    map_strength: float = 0.5,
    artist_cap: int | None = None,
    vector_query=None,
    known_artist_map_share: float = 1.0,
    shape_from_songs: bool = False,
):
    """Suggestions for a list of seed tracks.

    `shape_from_songs` is for a real playlist (see build_playlist_profile):
    its shape is read from its songs, and its suggestions keep to that shape.

    `exclude_track_ids` are kept out of the answer. By default that happens
    after ranking, which is right for a handful of held-out rows; the For
    you rail passes hundreds (everything liked, everything shown lately)
    and sets `exclude_from_retrieval` so the retrievers never fetch them,
    or the pool would be spent on rows that are then thrown away.
    """
    if not seed_track_ids:
        return []

    exclude_track_ids = list(dict.fromkeys(exclude_track_ids or []))

    playlist_tracks = (
        db.query(Track)
        .options(
            selectinload(Track.track_genres),
            selectinload(Track.track_artists),
        )
        .filter(Track.id.in_(seed_track_ids))
        .all()
    )

    if not playlist_tracks:
        return []

    playlist_profile = build_playlist_profile(
        playlist_tracks,
        allow_genre_relaxation=allow_genre_relaxation,
        shape_from_songs=shape_from_songs,
    )

    # Built once per request; bounded personalization applied during ranking.
    # The profile walks every track the listener has played; a listener with
    # thousands pays for that once per few minutes, not once per batch. Each
    # play drops the entry (see listening_service).
    user_taste = (
        get_or_build(f"user_taste:{user_id}", lambda: build_user_taste_profile(db, user_id), ttl_seconds=USER_TASTE_TTL_SECONDS)
        if user_id is not None
        else None
    )

    global_scored_candidates, global_debug_by_track_id, global_retrieved_candidates = (
        _retrieve_and_rank_candidates(
            db=db,
            seed_track_ids=seed_track_ids,
            playlist_profile=playlist_profile,
            refresh=refresh,
            playlist_id=playlist_id,
            retrieval_limit=max(limit * 20, 200),
            user_id=user_id,
            user_taste=user_taste,
            include_recent_additions=include_recent_additions,
            excluded_track_ids=exclude_track_ids if exclude_from_retrieval else None,
            exclude_liked_behavior=exclude_liked_behavior,
            map_strength=map_strength,
            known_artist_map_share=known_artist_map_share,
            vector_query=vector_query,
        )
    )

    all_debug_by_track_id = dict(global_debug_by_track_id)

    cluster_debug = []
    cluster_candidate_groups = []

    if playlist_profile.get("is_multi_cluster", False):
        clusters = _build_family_clusters(
            playlist_tracks=playlist_tracks,
            playlist_profile=playlist_profile,
        )

        for cluster in clusters:
            cluster_scored_candidates, cluster_debug_by_track_id, cluster_retrieved_candidates = (
                _retrieve_and_rank_candidates(
                    db=db,
                    seed_track_ids=cluster["track_ids"],
                    playlist_profile=cluster["profile"],
                    refresh=refresh,
                    playlist_id=playlist_id,
                    retrieval_limit=max(limit * 10, 100),
                    user_id=user_id,
                    user_taste=user_taste,
                    excluded_track_ids=exclude_track_ids if exclude_from_retrieval else None,
                    exclude_liked_behavior=exclude_liked_behavior,
                    map_strength=map_strength,
            known_artist_map_share=known_artist_map_share,
                )
            )

            for track_id, track_debug in cluster_debug_by_track_id.items():
                if track_id not in all_debug_by_track_id:
                    all_debug_by_track_id[track_id] = track_debug

            if not cluster_scored_candidates:
                cluster_debug.append(
                    {
                        "family": cluster["family"],
                        "seed_track_ids": cluster["track_ids"],
                        "retrieved_candidates": {},
                        "recommendations": [],
                    }
                )
                continue

            cluster_candidate_groups.append(
                {
                    "family": cluster["family"],
                    "scored_candidates": cluster_scored_candidates,
                }
            )

            if debug:
                cluster_debug.append(
                    {
                        "family": cluster["family"],
                        "seed_track_ids": cluster["track_ids"],
                        "retrieved_candidates": {
                            track_id: candidate.source_scores
                            for track_id, candidate in cluster_retrieved_candidates.items()
                        },
                        "recommendations": [
                            {
                                "track_id": track.id,
                                "title": track.title,
                                "score": score,
                                "debug": cluster_debug_by_track_id.get(track.id, {}),
                            }
                            for score, track in cluster_scored_candidates[:10]
                        ],
                    }
                )

    if playlist_profile.get("is_multi_cluster", False) and cluster_candidate_groups:
        merged_scored_candidates = _merge_clustered_candidates(
            global_scored_candidates=global_scored_candidates,
            cluster_candidate_groups=cluster_candidate_groups,
        )
    else:
        merged_scored_candidates = [
            (score, track, {"cluster_families": [], "candidate_origin": "global"})
            for score, track in global_scored_candidates
        ]

    filtered_scored_candidates = []
    seen_candidate_ids = set()

    for score, track, meta in merged_scored_candidates:
        if track.id in exclude_track_ids:
            continue
        if track.id in seed_track_ids:
            continue
        if track.id in seen_candidate_ids:
            continue

        seen_candidate_ids.add(track.id)
        filtered_scored_candidates.append((score, track, meta))

    if not filtered_scored_candidates:
        if debug:
            return {
                "playlist_profile": _serialize_playlist_profile(
                    playlist_profile=playlist_profile,
                    seed_track_ids=seed_track_ids,
                    exclude_track_ids=exclude_track_ids,
                ),
                "retrieved_candidates": {
                    track_id: candidate.source_scores
                    for track_id, candidate in global_retrieved_candidates.items()
                },
                "clusters": cluster_debug,
                "recommendations": [],
            }
        return []

    meta_by_track_id = {
        track.id: meta or {}
        for _score, track, meta in filtered_scored_candidates
    }

    top_tracks = diversify_tracks(
        scored_candidates=filtered_scored_candidates,
        playlist_profile=playlist_profile,
        get_track_families=get_track_families,
        max_results=limit,
        refresh=refresh,
        playlist_id=playlist_id,
        diversify_families=diversify_families,
        artist_cap=artist_cap,
    )

    if (
        top_tracks
        and refresh > 0
        and not playlist_profile.get("focused_playlist", False)
        and not playlist_profile.get("is_multi_cluster", False)
    ):
        shift = refresh % len(top_tracks)
        top_tracks = top_tracks[shift:] + top_tracks[:shift]

    # The same answer a track gets everywhere else, artwork included: a client
    # that draws these rows from the answer alone (the phone) has nowhere
    # else to find the cover.
    responses = build_track_responses(db, top_tracks)

    if debug:
        recommendation_payload = []

        for track, response in zip(top_tracks, responses):
            merged_meta = meta_by_track_id.get(track.id, {})
            track_debug = dict(all_debug_by_track_id.get(track.id, {}))

            if not track_debug:
                track_debug = _fallback_debug_for_track(track, merged_meta)

            track_debug.setdefault("track_id", track.id)
            track_debug.setdefault("title", track.title)
            track_debug.setdefault("artist", track.artist)
            track_debug.setdefault("candidate_families", get_track_families(track))
            track_debug.setdefault("shared_families", [])
            track_debug.setdefault("retrieval_sources", {})
            track_debug.setdefault("reason_summary", "Recommended for this playlist")

            track_debug["cluster_families"] = merged_meta.get("cluster_families", [])
            track_debug["candidate_origin"] = merged_meta.get("candidate_origin", "global")

            recommendation_payload.append(
                {
                    "track": response.model_dump(),
                    "debug": track_debug,
                }
            )

        return {
            "playlist_profile": _serialize_playlist_profile(
                playlist_profile=playlist_profile,
                seed_track_ids=seed_track_ids,
                exclude_track_ids=exclude_track_ids,
            ),
            "retrieved_candidates": {
                track_id: candidate.source_scores
                for track_id, candidate in global_retrieved_candidates.items()
            },
            "clusters": cluster_debug,
            "recommendations": recommendation_payload,
        }

    return responses


def get_playlist_recommendations_for_playlist(
    db: Session,
    playlist_id: int,
    debug: bool = False,
    refresh: int = 0,
    limit: int = 20,
    exclude_track_ids: list[int] | None = None,
    user_id: int | None = None,
):
    playlist = db.query(Playlist).filter(Playlist.id == playlist_id).first()
    if not playlist:
        raise HTTPException(status_code=404, detail="Playlist not found")

    playlist_track_rows = (
        db.query(PlaylistTrack)
        .filter(PlaylistTrack.playlist_id == playlist_id)
        .order_by(PlaylistTrack.position.asc())
        .all()
    )

    playlist_track_ids = [row.track_id for row in playlist_track_rows]

    # What the listener recycled out of this playlist recently stays out,
    # on top of whatever the caller asked to exclude.
    held_out = list(exclude_track_ids or [])
    if user_id is not None:
        held_out.extend(dismissed_track_ids(db, user_id, playlist_id))

    return get_playlist_recommendations_from_track_ids(
        db=db,
        seed_track_ids=playlist_track_ids,
        debug=debug,
        refresh=refresh,
        playlist_id=playlist_id,
        limit=limit,
        exclude_track_ids=held_out,
        user_id=user_id,
        # Only a real playlist earns the relaxation: it is the one list
        # someone has curated to twenty songs of one genre on purpose.
        allow_genre_relaxation=True,
        shape_from_songs=True,
        # And only a real playlist asks for new artists first: its
        # suggestions are for finding what is not in it yet.
        known_artist_map_share=KNOWN_ARTIST_MAP_SHARE,
    )