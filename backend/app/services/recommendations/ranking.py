import random
from datetime import datetime

from app.services.recommendations.genre_utils import get_track_families
from app.services.recommendations.reasoning import summarize_recommendation_reason
from app.services.recommendations.scoring import score_candidate
from app.services.recommendations.user_taste import taste_adjustment_for_candidate


# The single place channel influence is decided. Every channel's raw score is
# rank-normalized to 0–1 across the candidate set first, so these weights mean
# the same thing regardless of playlist size or how a channel scales
# internally. (Raw scales previously varied by 10x between channels, which is
# why the old constants were unexplainable.)
CHANNEL_WEIGHTS = {
    "genre": 1.0,
    "cooccurrence": 2.0,
    "behavior": 1.0,
    "similar_artist": 1.5,
    "similar_track": 2.5,
    "recent": 0.5,
    "vector": 2.0,
    # The map's extra blocks (vector_map.BLOCK_KINDS): what a track sounds
    # like, and what its words are about. Tie-breakers beside the map, not
    # reasons on their own, so they start low.
    "sound": 1.0,
    "lyrics": 0.75,
}

# On the normalized 0–1 scale: a candidate in the top 40% of similar-artist
# matches counts as strongly aligned.
STRONG_SIMILAR_ARTIST_NORM_THRESHOLD = 0.60

# The map's raw cosine to the seeds. Near enough to count as aligned with
# them; near enough to stand in for a shared family at the focused gate;
# far enough that a favourite of the listener's is damped like any other
# unaligned candidate even when it shares a family label.
VECTOR_ALIGNED_COSINE = 0.45
VECTOR_STRONG_COSINE = 0.60
VECTOR_FAR_COSINE = 0.25
# With a map present the family label is a coarse version of the same
# information, so it speaks more quietly.
GENRE_WEIGHT_WITH_MAP = 0.6


def rank_normalize(values_by_track: dict[int, float]) -> dict[int, float]:
    """Percentile-of-distinct-values normalization: robust to heavy tails,
    ties stay tied, output is 0–1 with the best value at 1."""
    if not values_by_track:
        return {}

    distinct_values = sorted(set(values_by_track.values()))

    if len(distinct_values) == 1:
        return {track_id: 1.0 for track_id in values_by_track}

    position = {value: index for index, value in enumerate(distinct_values)}
    top = len(distinct_values) - 1

    return {
        track_id: position[value] / top
        for track_id, value in values_by_track.items()
    }


def normalize_channels(retrieved_candidates: dict) -> dict[str, dict[int, float]]:
    raw_by_channel: dict[str, dict[int, float]] = {}

    for track_id, candidate in retrieved_candidates.items():
        for source_name, score in candidate.source_scores.items():
            raw_by_channel.setdefault(source_name, {})[track_id] = score

    return {
        source_name: rank_normalize(values)
        for source_name, values in raw_by_channel.items()
    }


def rank_candidates(
    candidate_tracks,
    family_counts,
    cooccurrence_scores,
    playlist_artist_counts,
    playlist_album_counts,
    retrieved_candidates=None,
    playlist_profile=None,
    refresh: int = 0,
    playlist_id: int | None = None,
    user_taste: dict | None = None,
    map_strength: float = 0.5,
    known_artist_map_share: float = 1.0,
):
    scored_candidates = []
    debug_by_track_id = {}

    retrieved_candidates = retrieved_candidates or {}
    playlist_profile = playlist_profile or {}
    metadata_sparse = bool(playlist_profile.get("metadata_sparse"))
    unique_family_count = len(family_counts)
    focused_playlist = bool(
        playlist_profile.get("focused_playlist", unique_family_count <= 2)
    )
    is_multi_cluster = bool(playlist_profile.get("is_multi_cluster"))
    # A settled one-genre playlist (see build_playlist_profile): the hard
    # gate stands down and the off-genre penalties soften, so a track the
    # other channels vouch for can land.
    relaxed = bool(playlist_profile.get("genre_restriction_relaxed"))

    normalized_channels = normalize_channels(retrieved_candidates)
    has_map = "vector" in normalized_channels
    genre_weight = CHANNEL_WEIGHTS["genre"] * (GENRE_WEIGHT_WITH_MAP if has_map else 1.0)

    # The day is part of the seed: the client's counter restarts at 1 on every
    # page load, and with a fixed seed the first reshuffle after a reload was
    # the same list as the first reshuffle before it.
    rng = random.Random(f"rank:{playlist_id}:{refresh}:{datetime.utcnow():%Y-%m-%d}")

    for track in candidate_tracks:
        candidate_families = get_track_families(track)

        retrieved = retrieved_candidates.get(track.id)
        retrieval_sources = dict(retrieved.source_scores) if retrieved else {}

        base_score, candidate_debug = score_candidate(
            track=track,
            candidate_families=candidate_families,
            family_counts=family_counts,
            cooccurrence_scores=cooccurrence_scores,
            playlist_artist_counts=playlist_artist_counts,
            playlist_album_counts=playlist_album_counts,
            retrieved_source_scores=retrieval_sources,
            map_strength=map_strength,
            known_artist_map_share=known_artist_map_share,
        )

        normalized = {
            source_name: normalized_channels.get(source_name, {}).get(track.id, 0.0)
            for source_name in CHANNEL_WEIGHTS
        }

        strong_similar_artist_alignment = (
            normalized["similar_artist"] >= STRONG_SIMILAR_ARTIST_NORM_THRESHOLD
            and retrieval_sources.get("similar_artist", 0.0) > 0
        )
        vector_fit = retrieval_sources.get("vector")
        on_map = vector_fit is not None
        vector_aligned = on_map and vector_fit >= VECTOR_ALIGNED_COSINE
        vector_strong = on_map and vector_fit >= VECTOR_STRONG_COSINE
        vector_far = on_map and vector_fit < VECTOR_FAR_COSINE

        content_fit_score = (
            normalized["genre"] * genre_weight
            + normalized["cooccurrence"] * CHANNEL_WEIGHTS["cooccurrence"]
            + normalized["similar_artist"] * CHANNEL_WEIGHTS["similar_artist"]
            + normalized["similar_track"] * CHANNEL_WEIGHTS["similar_track"]
            + normalized["recent"] * CHANNEL_WEIGHTS["recent"]
            + (normalized["vector"] * CHANNEL_WEIGHTS["vector"] if vector_aligned else 0.0)
        )

        user_affinity_score = normalized["behavior"] * CHANNEL_WEIGHTS["behavior"]

        # Bounded, confidence-scaled personal taste (see user_taste.py).
        taste_bonus, skip_penalty = taste_adjustment_for_candidate(
            user_taste, track, candidate_families
        )
        user_affinity_score += taste_bonus

        shared_families = candidate_debug.get("shared_families", [])
        has_shared_family = len(shared_families) > 0
        has_cooccurrence = retrieval_sources.get("cooccurrence", 0.0) > 0
        has_genre_signal = retrieval_sources.get("genre", 0.0) > 0
        has_similar_artist_signal = retrieval_sources.get("similar_artist", 0.0) > 0
        has_similar_track_signal = retrieval_sources.get("similar_track", 0.0) > 0

        has_alignment = (
            has_shared_family
            or has_cooccurrence
            or has_genre_signal
            or has_similar_artist_signal
            or has_similar_track_signal
            or vector_aligned
        )

        candidate_debug["base_score"] = base_score
        candidate_debug["retrieval_sources"] = retrieval_sources
        candidate_debug["normalized_sources"] = normalized
        candidate_debug["shared_families"] = shared_families
        candidate_debug["has_alignment"] = has_alignment
        candidate_debug["metadata_sparse"] = metadata_sparse
        candidate_debug["focused_playlist"] = focused_playlist
        candidate_debug["unique_family_count"] = unique_family_count
        candidate_debug["is_multi_cluster"] = is_multi_cluster
        candidate_debug["strong_similar_artist_alignment"] = strong_similar_artist_alignment
        candidate_debug["vector_fit"] = vector_fit
        candidate_debug["vector_aligned"] = vector_aligned
        candidate_debug["taste_bonus"] = taste_bonus
        candidate_debug["skip_penalty"] = skip_penalty

        # A settled playlist may hear a neighbour, but a neighbour is a track
        # something vouches for: it keeps company with the playlist's songs,
        # or a similar artist, a similar track or the map says so. One that
        # nothing vouches for is only a favourite of the listener's from
        # somewhere else, and is gated like any other.
        unvouched_in_relaxed = relaxed and not has_alignment

        if focused_playlist and not metadata_sparse and not has_shared_family and (not relaxed or unvouched_in_relaxed):
            if not unvouched_in_relaxed and (strong_similar_artist_alignment or has_similar_track_signal or vector_strong):
                candidate_debug.setdefault("reasons", []).append(
                    "focused_playlist_map_alignment_override" if vector_strong else "focused_playlist_similar_alignment_override"
                )
                content_fit_score *= 0.65
            else:
                candidate_debug.setdefault("reasons", []).append(
                    "focused_playlist_family_hard_gate"
                )
                candidate_debug["content_fit_score"] = 0.0
                candidate_debug["user_affinity_score"] = 0.0
                candidate_debug["retrieval_weighted_score"] = 0.0
                candidate_debug["refresh_exploration_bonus"] = 0.0
                candidate_debug["tie_break_jitter"] = 0.0
                candidate_debug["final_score"] = float("-inf")
                candidate_debug["reason_summary"] = summarize_recommendation_reason(candidate_debug)
                continue

        if not has_shared_family:
            if focused_playlist and relaxed:
                if user_affinity_score > 0:
                    user_affinity_score *= 0.5
                if content_fit_score > 0:
                    content_fit_score *= 0.6
                candidate_debug.setdefault("reasons", []).append(
                    "relaxed_genre_dominant_playlist"
                )
            elif focused_playlist:
                if user_affinity_score > 0:
                    user_affinity_score *= 0.05

                if strong_similar_artist_alignment or has_similar_track_signal or vector_strong:
                    candidate_debug.setdefault("reasons", []).append(
                        "focused_playlist_similar_soft_penalty"
                    )
                else:
                    if content_fit_score > 0:
                        content_fit_score *= 0.10
                    candidate_debug.setdefault("reasons", []).append(
                        "focused_playlist_genre_strict_penalty"
                    )
            else:
                if not has_alignment and user_affinity_score > 0:
                    if is_multi_cluster:
                        user_affinity_score *= 0.75
                        candidate_debug.setdefault("reasons", []).append(
                            "multi_cluster_behavior_tolerance"
                        )
                    else:
                        user_affinity_score *= 0.25
                        candidate_debug.setdefault("reasons", []).append(
                            "behavior_without_alignment_penalty"
                        )

        # The map's one hard word on favourites: a track the listener plays
        # a lot but which sits nowhere near the seeds is damped whatever
        # family label it carries. This is how R&B stopped arriving on a
        # house station for a listener who plays R&B.
        if vector_far and user_affinity_score > 0:
            user_affinity_score *= 0.25
            candidate_debug.setdefault("reasons", []).append("far_from_seeds_in_map")

        if metadata_sparse and has_cooccurrence:
            content_fit_score += 1.0
            candidate_debug.setdefault("reasons", []).append(
                "metadata_sparse_cooccurrence_bonus:+1.00"
            )

        cluster_survival_bonus = 0.0
        if is_multi_cluster and not focused_playlist:
            if user_affinity_score > 0 or has_shared_family or has_cooccurrence or has_similar_track_signal:
                cluster_survival_bonus = 0.50
                candidate_debug.setdefault("reasons", []).append(
                    "multi_cluster_survival_bonus:+0.50"
                )

        refresh_exploration_bonus = 0.0
        if refresh > 0:
            if focused_playlist:
                refresh_exploration_bonus = rng.random() * 0.08
            elif is_multi_cluster:
                refresh_exploration_bonus = rng.random() * 0.90
            else:
                refresh_exploration_bonus = rng.random() * 0.45

            if refresh_exploration_bonus > 0:
                candidate_debug.setdefault("reasons", []).append(
                    f"refresh_exploration_bonus:+{refresh_exploration_bonus:.2f}"
                )

        retrieval_weighted_score = (
            content_fit_score
            + user_affinity_score
            + cluster_survival_bonus
            + refresh_exploration_bonus
            - skip_penalty
        )

        if taste_bonus > 0:
            candidate_debug.setdefault("reasons", []).append(
                f"user_taste_bonus:+{taste_bonus:.2f}"
            )
        if skip_penalty > 0:
            candidate_debug.setdefault("reasons", []).append(
                f"user_skip_penalty:-{skip_penalty:.2f}"
            )

        tie_break_jitter = rng.random() * (0.03 if focused_playlist else 0.10)
        final_score = base_score + retrieval_weighted_score + tie_break_jitter

        candidate_debug["content_fit_score"] = content_fit_score
        candidate_debug["user_affinity_score"] = user_affinity_score
        candidate_debug["cluster_survival_bonus"] = cluster_survival_bonus
        candidate_debug["refresh_exploration_bonus"] = refresh_exploration_bonus
        candidate_debug["retrieval_weighted_score"] = retrieval_weighted_score
        candidate_debug["tie_break_jitter"] = tie_break_jitter
        candidate_debug["final_score"] = final_score

        if retrieval_weighted_score > 0:
            candidate_debug.setdefault("reasons", []).append(
                f"retrieval_weighted:+{retrieval_weighted_score:.2f}"
            )

        candidate_debug["reason_summary"] = summarize_recommendation_reason(candidate_debug)

        if final_score <= 0:
            continue

        scored_candidates.append((final_score, track))
        debug_by_track_id[track.id] = candidate_debug

    scored_candidates.sort(key=lambda item: item[0], reverse=True)
    return scored_candidates, debug_by_track_id
