from collections import Counter
import math
import random

from app.models.track import Track

# For a real playlist (`shape_from_songs`): how much of its suggestions may
# come from outside its own genres. A share of the list, at least one seat.
# A mix is given a little more than a playlist that is one thing.
OFF_PROFILE_SHARE = 0.15
OFF_PROFILE_SHARE_MIXED = 0.25


def diversify_tracks(
    scored_candidates,
    playlist_profile,
    get_track_families,
    max_results=20,
    refresh: int = 0,
    playlist_id: int | None = None,
    diversify_families: bool = True,
    artist_cap: int | None = None,
):
    """`artist_cap` overrides how many of one artist's tracks may be picked
    (a station asks for its own neighbour cap, since its neighbourhood may
    be three artists deep). `diversify_families` is the playlist's family mix: a cap per genre
    family and a penalty for repeating one. A radio station turns it off —
    a station is one neighbourhood on purpose, and the cap was what let a
    listener's favourites from another family into a house station once
    five house tracks had been picked.

    The same thing happened to playlists. The cap was three or five of a
    family whatever the playlist held, and a track that shared no family
    with it was never capped at all, so once the caps were met the rest of
    the list was whatever was left: a playlist of one artist got six
    suggestions like it and fourteen of the listener's favourites from
    elsewhere, each scoring a hundredth of the tracks passed over. For a
    real playlist (`shape_from_songs` in its profile) the room is now the
    playlist's own:

    - a family may fill as much of the list as it fills of the playlist
      (never less than the old cap), so a playlist that is all one thing
      may be suggested all one thing, and a mix is suggested in its own
      proportions;
    - tracks that share no family with the playlist have a small allowance
      (OFF_PROFILE_SHARE of the list), not the remainder;
    - a settled playlist (`genre_restriction_relaxed`) keeps that many
      seats back for them, so the neighbour it was promised can land. If
      nothing qualifies, the seats go to the playlist's own kind.
    """
    family_counts = playlist_profile.get("family_counts", Counter())
    is_multi_cluster = bool(playlist_profile.get("is_multi_cluster", False))
    song_shape = bool(playlist_profile.get("shape_from_songs", False)) and diversify_families
    tracks_per_family = playlist_profile.get("tracks_per_family") or Counter()

    artist_counts = Counter()
    album_counts = Counter()
    selected_ids = set()
    selected_family_counts = Counter()
    selected_cluster_counts = Counter()
    results = []

    total_family_weight = max(sum(family_counts.values()), 1)
    unique_family_count = max(len(family_counts), 1)
    track_count = max(int(playlist_profile.get("track_count", 0)), 1)

    focused_playlist = unique_family_count <= 2 or track_count <= 8
    if song_shape:
        # The profile has already said what the playlist is, from its songs.
        focused_playlist = bool(playlist_profile.get("focused_playlist", False)) or track_count <= 8
    # Relaxed (a long one-genre playlist): the family cap of an ordinary
    # playlist, so the off-genre picks the ranking let through have room.
    relaxed = bool(playlist_profile.get("genre_restriction_relaxed", False))
    base_max_artist_repeat = artist_cap if artist_cap is not None else (2 if focused_playlist else 1)
    base_max_album_repeat = 1
    base_max_family_repeat = 5 if focused_playlist and not relaxed else 3
    if not diversify_families:
        base_max_family_repeat = None

    off_profile_seats = None
    on_profile_seats = None
    if song_shape:
        share = OFF_PROFILE_SHARE_MIXED if is_multi_cluster else OFF_PROFILE_SHARE
        off_profile_seats = max(1, math.ceil(max_results * share))
        if relaxed:
            on_profile_seats = max(max_results - off_profile_seats, 0)
    selected_profile_counts = Counter()

    def family_room(family, base):
        """How many picks of a family the list has room for."""
        if base is None or not song_shape or not family:
            return base
        songs = sum(tracks_per_family.values())
        if not songs:
            return base
        return max(base, math.ceil(max_results * tracks_per_family.get(family, 0) / songs))

    rng = random.Random(f"diversify:{playlist_id}:{refresh}")

    def unpack_candidate(entry):
        if len(entry) == 3:
            score, track, meta = entry
            return score, track, meta or {}
        score, track = entry
        return score, track, {}

    # A candidate's family is asked for on every pass over the pool, and the
    # pool is walked once per pick: a thousand candidates and twenty picks
    # meant a quarter of a million genre lookups, each re-normalising every
    # tag. The answer never changes within one call, so it is kept.
    families_by_track_id: dict = {}
    family_by_track_id: dict = {}

    def families_of(track: Track):
        cached = families_by_track_id.get(track.id)
        if cached is None:
            cached = get_track_families(track)
            families_by_track_id[track.id] = cached
        return cached

    def best_family(track: Track):
        cached = family_by_track_id.get(track.id, family_by_track_id)
        if cached is not family_by_track_id:
            return cached

        valid = [f for f in families_of(track) if f in family_counts]
        if song_shape:
            # What the candidate itself is: its own first family that some
            # of the playlist's songs are, before one the playlist only
            # mentions. A pop song with a rock sub-genre takes a pop seat,
            # not a rock one, or a mixed playlist's rock seats go to pop.
            answer = next((f for f in valid if f in tracks_per_family), valid[0] if valid else None)
        else:
            answer = max(valid, key=lambda f: family_counts[f]) if valid else None
        family_by_track_id[track.id] = answer
        return answer

    def candidate_cluster_family(meta: dict):
        cluster_families = meta.get("cluster_families", [])
        if cluster_families:
            return cluster_families[0]
        return None

    def can_add(
        track: Track,
        max_artist_repeat: int | None,
        max_album_repeat: int | None,
        max_family_repeat: int | None,
    ):
        artist_key = (track.artist or "").strip().casefold()
        album_key = f"{artist_key}::{(track.album or '').strip().casefold()}"

        if track.id in selected_ids:
            return False

        if (
            max_artist_repeat is not None
            and artist_key
            and artist_counts[artist_key] >= max_artist_repeat
        ):
            return False

        if (
            max_album_repeat is not None
            and track.album
            and album_counts[album_key] >= max_album_repeat
        ):
            return False

        primary_family = best_family(track)
        if (
            max_family_repeat is not None
            and primary_family
            and selected_family_counts[primary_family] >= family_room(primary_family, max_family_repeat)
        ):
            return False

        # A real playlist: what shares nothing with it has an allowance, and
        # a settled one holds that many seats back from its own kind. Both
        # stand only while the family caps do; the last pass fills the list
        # with the best of whatever is left.
        if song_shape and max_family_repeat is not None:
            if primary_family is None and selected_profile_counts["off"] >= off_profile_seats:
                return False
            if (
                primary_family is not None
                and on_profile_seats is not None
                and selected_profile_counts["on"] >= on_profile_seats
            ):
                return False

        return True

    def add(track: Track, meta: dict):
        artist_key = (track.artist or "").strip().casefold()
        album_key = f"{artist_key}::{(track.album or '').strip().casefold()}"
        fam = best_family(track)
        cluster_family = candidate_cluster_family(meta)

        results.append(track)
        selected_ids.add(track.id)

        if artist_key:
            artist_counts[artist_key] += 1

        if track.album:
            album_counts[album_key] += 1

        if fam:
            selected_family_counts[fam] += 1
        selected_profile_counts["on" if fam else "off"] += 1

        if cluster_family:
            selected_cluster_counts[cluster_family] += 1

    def current_top_pool_size():
        if focused_playlist:
            return 2 if refresh > 0 else 1
        if is_multi_cluster:
            return 8 if refresh > 0 else 4
        return 5 if refresh > 0 else 3

    relaxation_passes = [
        {
            "name": "strict",
            "max_artist_repeat": base_max_artist_repeat,
            "max_album_repeat": base_max_album_repeat,
            "max_family_repeat": base_max_family_repeat,
        },
        {
            "name": "relax_album",
            "max_artist_repeat": base_max_artist_repeat,
            "max_album_repeat": None,
            "max_family_repeat": base_max_family_repeat,
        },
        {
            "name": "relax_artist_album",
            "max_artist_repeat": None,
            "max_album_repeat": None,
            "max_family_repeat": base_max_family_repeat,
        },
        {
            "name": "relax_all",
            "max_artist_repeat": None,
            "max_album_repeat": None,
            "max_family_repeat": None,
        },
    ]

    while len(results) < max_results:
        selected_entry = None

        for pass_config in relaxation_passes:
            candidate_pool = []

            shuffled_candidates = list(scored_candidates)
            rng.shuffle(shuffled_candidates)

            for entry in shuffled_candidates:
                score, track, meta = unpack_candidate(entry)

                if not can_add(
                    track=track,
                    max_artist_repeat=pass_config["max_artist_repeat"],
                    max_album_repeat=pass_config["max_album_repeat"],
                    max_family_repeat=pass_config["max_family_repeat"],
                ):
                    continue

                families = families_of(track)
                cluster_family = candidate_cluster_family(meta)

                diversity_penalty = 0.0
                diversity_bonus = 0.0

                for family in families:
                    family_repeat_penalty = selected_family_counts[family] * (
                        1.0 if focused_playlist else 1.5
                    )
                    if diversify_families:
                        diversity_penalty += family_repeat_penalty

                    desired_ratio = (
                        family_counts[family] / total_family_weight
                        if family in family_counts
                        else 0.0
                    )
                    current_ratio = selected_family_counts[family] / max(len(results), 1)

                    if desired_ratio > 0 and current_ratio < desired_ratio:
                        diversity_bonus += 0.9

                if is_multi_cluster and cluster_family:
                    if selected_cluster_counts[cluster_family] == 0:
                        diversity_bonus += 1.25
                    else:
                        diversity_bonus += max(
                            0.8 - (selected_cluster_counts[cluster_family] * 0.25),
                            0.0,
                        )

                refresh_exploration_bonus = 0.0
                if refresh > 0:
                    if is_multi_cluster:
                        refresh_exploration_bonus = rng.random() * 1.25
                    elif not focused_playlist:
                        refresh_exploration_bonus = rng.random() * 0.75
                    else:
                        refresh_exploration_bonus = rng.random() * 0.10

                relaxation_bonus = 0.0
                if pass_config["name"] == "relax_album":
                    relaxation_bonus = 0.10
                elif pass_config["name"] == "relax_artist_album":
                    relaxation_bonus = 0.20
                elif pass_config["name"] == "relax_all":
                    relaxation_bonus = 0.30

                adjusted_score = (
                    score
                    - diversity_penalty
                    + diversity_bonus
                    + refresh_exploration_bonus
                    + relaxation_bonus
                )

                candidate_pool.append((adjusted_score, track, meta))

            if not candidate_pool:
                continue

            candidate_pool.sort(key=lambda item: item[0], reverse=True)

            top_pool_size = current_top_pool_size()
            if pass_config["name"] == "relax_artist_album":
                top_pool_size = max(top_pool_size, 4 if focused_playlist else 6)
            elif pass_config["name"] == "relax_all":
                top_pool_size = max(top_pool_size, 5 if focused_playlist else 8)

            top_pool = candidate_pool[:top_pool_size]
            selected_entry = rng.choice(top_pool)
            break

        if selected_entry is None:
            break

        if selected_entry is None:
            break

        _selected_score, best_candidate, best_candidate_meta = selected_entry

        if best_candidate_meta is None:
            best_candidate_meta = {}

        best_candidate_meta.setdefault("retrieval_sources", {})
        best_candidate_meta.setdefault("reason_summary", "Recommended for this playlist")
        best_candidate_meta.setdefault("candidate_origin", "diversification")

        add(best_candidate, best_candidate_meta)

    return results