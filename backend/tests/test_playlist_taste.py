"""A playlist with a taste of its own is suggested more of that taste.

A playlist of one artist was being offered the listener's other favourites:
thirteen country songs in twenty under a playlist of dark pop. Two things
did it together, and each is held here:

- every liked song had been written down as keeping company with other
  liked songs, because the liked-songs playlist was read as a curation;
- the final pick gave each genre three or five seats whatever the playlist
  held, and gave what shared no genre with it every seat left over.
"""

from collections import Counter

import pytest

from app.models.track import Track
from app.models.track_genre import TrackGenre
from app.services.recommendations.diversification import (
    OFF_PROFILE_SHARE,
    OFF_PROFILE_SHARE_MIXED,
    diversify_tracks,
)
from app.services.recommendations.genre_utils import get_track_families, get_track_genres
from app.services.recommendations.playlist_recommender import build_playlist_profile
from app.services.recommendations.ranking import rank_candidates
from app.services.recommendations.types import RetrievedCandidate
from tests.test_pass_p import _admin, _make_track

DARK_POP = ("Pop", "Dark Pop", "Alternative Pop", "Electropop")
COUNTRY = ("Country", "Contemporary Country", "Country Rock", "Honky Tonk")


def _track(index: int, *genres: str, artist: str = "A") -> Track:
    track = Track(id=index, title=f"T{index}", artist=artist, album=f"Album {index}", file_path=f"/t/{index}.flac")
    track.track_genres = [TrackGenre(genre=genre) for genre in genres]
    return track


# --- what a playlist is ----------------------------------------------------------


def test_one_kind_of_song_under_four_labels_is_one_thing():
    # Pop, Dark Pop, Alternative Pop, Electropop: three families by label
    # (pop, rock_alt, dance_electronic), one kind of song.
    playlist = [_track(i, *DARK_POP, artist="Artemas") for i in range(40)]
    assert len({family for track in playlist for family in get_track_families(track)}) == 3

    read_from_labels = build_playlist_profile(playlist, allow_genre_relaxation=True)
    assert read_from_labels["focused_playlist"] is False
    assert read_from_labels["is_multi_cluster"] is True

    read_from_songs = build_playlist_profile(playlist, allow_genre_relaxation=True, shape_from_songs=True)
    assert read_from_songs["focused_playlist"] is True
    assert read_from_songs["is_multi_cluster"] is False
    assert read_from_songs["dominant_family_share"] == 1.0
    assert read_from_songs["tracks_per_family"] == Counter({"pop": 40})
    # What its songs mention is still there for matching.
    assert set(read_from_songs["family_counts"]) == {"pop", "rock_alt", "dance_electronic"}


def test_a_real_mix_is_still_a_mix_and_a_guest_does_not_make_one():
    mix = (
        [_track(i, "Rock", "Hard Rock") for i in range(19)]
        + [_track(100 + i, "Hip-Hop", "Trap") for i in range(15)]
        + [_track(200 + i, "Pop", "Dance-Pop") for i in range(11)]
    )
    profile = build_playlist_profile(mix, shape_from_songs=True)
    assert profile["focused_playlist"] is False
    assert profile["is_multi_cluster"] is True
    assert profile["dominant_family_share"] == pytest.approx(19 / 45)

    # Forty pop songs and two that someone added from somewhere else.
    with_guests = [_track(i, *DARK_POP) for i in range(40)] + [_track(900, "Jazz"), _track(901, "Metal")]
    guests = build_playlist_profile(with_guests, shape_from_songs=True)
    assert guests["focused_playlist"] is True
    assert guests["is_multi_cluster"] is False


def test_the_first_genre_is_the_main_one():
    # Rows as a track edit writes them: main genre, then its sub-genres.
    track = _track(1, "Pop", "Alternative Pop", "Dark Pop")
    assert get_track_genres(track)[0] == "Pop"
    assert get_track_families(track)[0] == "pop"
    # And the relationship says so to the database, rather than leaving the
    # order to it (SQLite answered alphabetically).
    assert str(Track.track_genres.property.order_by[0]) == "track_genres.id"


# --- the final pick ----------------------------------------------------------------


def _pick(profile, scored, limit=20, refresh=0):
    picks = diversify_tracks(
        scored_candidates=scored,
        playlist_profile=profile,
        get_track_families=get_track_families,
        max_results=limit,
        refresh=refresh,
        playlist_id=7,
    )
    return [get_track_genres(track)[0] for track in picks]


def _candidates(count, score, *genres, start):
    return [(score - index * 0.01, _track(start + index, *genres, artist=f"Artist {start + index}")) for index in range(count)]


def test_strong_matches_are_not_passed_over_for_what_is_left():
    playlist = [_track(i, *DARK_POP, artist="Artemas") for i in range(40)]
    like_it = _candidates(60, 280.0, *DARK_POP, start=1000)
    favourites_from_elsewhere = _candidates(60, 4.0, *COUNTRY, start=2000)

    # As it was: read from its labels, six like it and the rest country.
    before = _pick(build_playlist_profile(playlist, allow_genre_relaxation=True), like_it + favourites_from_elsewhere)
    assert Counter(before)["Country"] >= 10

    # A real playlist, read from its songs: a settled one keeps a few seats
    # for a neighbour, and no more.
    settled = build_playlist_profile(playlist, allow_genre_relaxation=True, shape_from_songs=True)
    assert settled["genre_restriction_relaxed"] is True
    after = Counter(_pick(settled, like_it + favourites_from_elsewhere))
    assert after["Pop"] == 17
    assert after["Country"] == 3 == -(-20 * OFF_PROFILE_SHARE // 1)

    # With no neighbour to be had, the seats go to its own kind.
    assert Counter(_pick(settled, like_it)) == Counter({"Pop": 20})


def test_a_playlist_still_finding_itself_holds_no_seats_back():
    playlist = [_track(i, *DARK_POP, artist="Artemas") for i in range(12)]
    profile = build_playlist_profile(playlist, allow_genre_relaxation=True, shape_from_songs=True)
    assert profile["genre_restriction_relaxed"] is False
    picks = Counter(_pick(profile, _candidates(60, 50.0, *DARK_POP, start=1000) + _candidates(60, 4.0, *COUNTRY, start=2000)))
    assert picks == Counter({"Pop": 20})


def test_a_mix_is_suggested_in_its_own_proportions():
    mix = (
        [_track(i, "Rock", "Hard Rock") for i in range(19)]
        + [_track(100 + i, "Hip-Hop", "Trap") for i in range(15)]
        + [_track(200 + i, "Pop", "Dance-Pop") for i in range(11)]
    )
    profile = build_playlist_profile(mix, shape_from_songs=True)
    # Pop songs that also carry a rock label score highest, as they did.
    scored = (
        _candidates(60, 90.0, "Pop", "Pop Rock", "Dance-Pop", start=1000)
        + _candidates(60, 70.0, "Rock", "Hard Rock", start=2000)
        + _candidates(60, 60.0, "Hip-Hop", "Trap", start=3000)
        + _candidates(60, 3.0, *COUNTRY, start=4000)
    )
    picks = Counter(_pick(profile, scored))
    # 19 / 15 / 11 of 45 songs: about nine, seven and five of twenty. A pop
    # song with a rock label sits in a pop seat, so rock keeps its own.
    assert picks["Rock"] >= 8
    assert picks["Hip-Hop"] >= 5
    assert 4 <= picks["Pop"] <= 6
    assert picks["Country"] == 0
    assert OFF_PROFILE_SHARE_MIXED > OFF_PROFILE_SHARE


def test_other_callers_keep_the_old_seats():
    # For you and a "similar tracks" seed do not ask for the playlist's
    # shape, and are picked as before.
    playlist = [_track(i, "Jazz") for i in range(10)]
    profile = build_playlist_profile(playlist)
    assert profile["shape_from_songs"] is False
    picks = _pick(profile, _candidates(30, 50.0, "Jazz", start=1000) + _candidates(30, 4.0, "Rock", start=2000))
    assert Counter(picks)["Rock"] > 3


# --- the ranking gate ----------------------------------------------------------------


def _rank_off_genre(relaxed: bool, sources: dict):
    country = _track(500, *COUNTRY)
    retrieved = {500: RetrievedCandidate(track_id=500, source_scores=dict(sources))}
    scored, debug = rank_candidates(
        candidate_tracks=[country],
        family_counts=Counter({"pop": 40}),
        cooccurrence_scores={500: sources.get("cooccurrence", 0.0)},
        playlist_artist_counts=Counter(),
        playlist_album_counts=Counter(),
        retrieved_candidates=retrieved,
        playlist_profile={"focused_playlist": True, "metadata_sparse": False, "is_multi_cluster": False, "genre_restriction_relaxed": relaxed},
        user_taste={"confidence": 1.0, "family_affinity": {"country_folk": 1.0}, "artist_affinity": {}, "skip_ratio_by_track": {}},
    )
    return [track.id for _score, track in scored]


def test_a_settled_playlist_takes_a_neighbour_something_vouches_for():
    assert _rank_off_genre(True, {"cooccurrence": 4.0}) == [500]
    assert _rank_off_genre(True, {"similar_artist": 2.0}) == [500]


def test_but_not_a_favourite_nothing_vouches_for():
    # Played a great deal, liked, and nothing to do with the playlist.
    assert _rank_off_genre(True, {"behavior": 60.0}) == []
    assert _rank_off_genre(True, {"behavior": 60.0, "vector": 0.08}) == []
    assert _rank_off_genre(False, {"behavior": 60.0}) == []


# --- what keeps company with what ---------------------------------------------------


@pytest.fixture()
def liked_and_curated(client, db_session_factory):
    """Three dark-pop songs and three country songs, all six liked; the pop
    ones are also together in a playlist someone made."""
    from app.models.playlist import Playlist
    from app.models.playlist_track import PlaylistTrack

    _admin(client)
    pop = [_make_track(db_session_factory, f"/lib/taste-pop-{i}.flac", title=f"Pop {i}", artist="Artemas") for i in range(3)]
    country = [_make_track(db_session_factory, f"/lib/taste-country-{i}.flac", title=f"Country {i}", artist="Hank") for i in range(3)]

    db = db_session_factory()
    try:
        user_id = db.execute(__import__("sqlalchemy").text("SELECT id FROM users ORDER BY id LIMIT 1")).scalar()
        liked = Playlist(name="Ducking Good", user_id=user_id, is_system=True, system_key=f"liked_songs:test-{pop[0]}")
        made = Playlist(name="Only Artemas", user_id=user_id)
        db.add_all([liked, made])
        db.flush()
        for position, track_id in enumerate(pop + country):
            db.add(PlaylistTrack(playlist_id=liked.id, track_id=track_id, position=position))
        for position, track_id in enumerate(pop):
            db.add(PlaylistTrack(playlist_id=made.id, track_id=track_id, position=position))
        db.commit()
        ids = {"liked": liked.id, "made": made.id}
    finally:
        db.close()

    yield {"pop": pop, "country": country, **ids}

    db = db_session_factory()
    try:
        db.query(PlaylistTrack).filter(PlaylistTrack.playlist_id.in_(list(ids.values()))).delete(synchronize_session=False)
        db.query(Playlist).filter(Playlist.id.in_(list(ids.values()))).delete(synchronize_session=False)
        db.query(Track).filter(Track.id.in_(pop + country)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def test_liked_songs_do_not_keep_company_for_having_been_liked(db_session_factory, liked_and_curated):
    from app.services.recommendations.cooccurrence_builder import _collect_playlist_pairs

    db = db_session_factory()
    try:
        pairs, _scanned = _collect_playlist_pairs(db)
    finally:
        db.close()

    ours = set(liked_and_curated["pop"] + liked_and_curated["country"])
    between_ours = {pair for pair in pairs if pair[0] in ours and pair[1] in ours}
    pop = set(liked_and_curated["pop"])
    # The playlist someone made pairs its three songs, and that is all:
    # nothing joins a pop song to a country one, or the country ones to
    # each other, for sharing the liked list.
    assert len(between_ours) == 3
    assert all(a in pop and b in pop for a, b in between_ours)


# --- once, when a server is updated ---------------------------------------------------


def _marker(db_session_factory, value=...):
    from app.models.app_setting import AppSetting

    db = db_session_factory()
    try:
        settings = db.query(AppSetting).order_by(AppSetting.id.asc()).first()
        if value is ...:
            return None if settings is None else settings.company_without_liked
        if settings is None:
            settings = AppSetting()
            db.add(settings)
        settings.company_without_liked = value
        db.commit()
        return value
    finally:
        db.close()


def test_an_updated_server_rebuilds_once_and_remembers(client, db_session_factory, liked_and_curated, monkeypatch):
    import threading

    import app.main as main
    from app.services.recommendations import cooccurrence_builder, vector_map

    calls = []
    monkeypatch.setattr(cooccurrence_builder, "rebuild_track_cooccurrence_standalone", lambda: calls.append("company") or {"pairs_written": 3})
    monkeypatch.setattr(vector_map, "rebuild_vector_map_standalone", lambda: calls.append("map") or {"tracks": 6})

    class Inline:
        def __init__(self, target=None, **_kwargs):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(threading, "Thread", Inline)
    before = _marker(db_session_factory)
    try:
        _marker(db_session_factory, None)
        assert main._rebuild_company_without_liked() is True
        # The pairs first, then the map that is built from them.
        assert calls == ["company", "map"]
        assert _marker(db_session_factory) is True

        # The next boot does nothing.
        assert main._rebuild_company_without_liked() is False
        assert calls == ["company", "map"]
    finally:
        _marker(db_session_factory, before)


def test_a_rebuild_that_could_not_run_is_tried_again(client, db_session_factory, liked_and_curated, monkeypatch):
    import threading

    import app.main as main
    from app.services.recommendations import cooccurrence_builder, vector_map

    monkeypatch.setattr(cooccurrence_builder, "rebuild_track_cooccurrence_standalone", lambda: {"skipped": "migration_in_progress"})
    monkeypatch.setattr(vector_map, "rebuild_vector_map_standalone", lambda: pytest.fail("the map waits for the pairs"))

    class Inline:
        def __init__(self, target=None, **_kwargs):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(threading, "Thread", Inline)
    before = _marker(db_session_factory)
    try:
        _marker(db_session_factory, None)
        assert main._rebuild_company_without_liked() is True
        assert _marker(db_session_factory) is None
    finally:
        _marker(db_session_factory, before)
