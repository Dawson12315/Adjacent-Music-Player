"""One place that turns Track rows into TrackResponse payloads.

Three near-identical builders had grown in the tracks, artists, and albums
routes — and two of them looked artwork up per track, so a 432-track artist
page cost 864 queries. This module batches artwork resolution into two IN
queries per request and gives every route the same response shape.
"""


from sqlalchemy import func, literal
from sqlalchemy.orm import Session, selectinload

from app.models.album_artwork import AlbumArtwork
from app.models.artist_artwork import ArtistArtwork
from app.models.track import Track
from app.schemas.track import TrackResponse
from app.utils.artist_normalization import normalize_artist_name
from app.utils.files import served_extension

# Stays under SQLite's bound-parameter ceiling.
_IN_CHUNK_SIZE = 500


def normalize_album_key(album_name: str | None) -> str:
    return " ".join((album_name or "").strip().casefold().split())


# Between the title and the artist in a record's artwork key. Artwork used to
# be keyed by the title alone, so two artists' "Greatest Hits" shared one
# picture: setting it for either changed both.
ARTWORK_KEY_SEPARATOR = "\u001f"


def record_artist(track) -> str | None:
    """The artist a track's record is filed under: the album-artist tag when
    the file has one, else the track artist. Artwork and album grouping key
    on this, so every track of a compilation shares one album and one
    picture whatever each track's own artist is."""
    album_artist = getattr(track, "album_artist", None)
    if album_artist:
        return album_artist
    return getattr(track, "artist", None)


def record_artist_expr():
    """The SQL form of `record_artist`, for grouping and filtering. An empty
    string stands in for "no artist at all" so it can be grouped and compared."""
    return func.coalesce(func.nullif(Track.album_artist, ""), Track.artist, literal(""))


def album_artwork_key(album_name: str | None, artist: str | None) -> str:
    """The key one artist's record of a title is stored under.

    A record without an artist keeps the bare title key.
    """
    album_key = normalize_album_key(album_name)
    artist_key = normalize_album_key(artist)
    if not album_key or not artist_key:
        return album_key
    return f"{album_key}{ARTWORK_KEY_SEPARATOR}{artist_key}"


def album_artwork_keys(album_name: str | None, artist: str | None) -> list[str]:
    """The keys a record's artwork may sit under, most specific first.

    The bare title key is where artwork set before records were told apart
    still lives; it answers until that record gets its own.
    """
    keyed = album_artwork_key(album_name, artist)
    plain = normalize_album_key(album_name)
    if not plain:
        return []
    return [keyed, plain] if keyed != plain else [plain]


def resolve_album_artwork(
    album_map: dict[str, str], album_name: str | None, artist: str | None
) -> str | None:
    for key in album_artwork_keys(album_name, artist):
        path = album_map.get(key)
        if path:
            return path
    return None


def get_artwork_maps(
    db: Session, tracks: list[Track]
) -> tuple[dict[str, str], dict[str, str]]:
    """(album_key -> path, artist_key -> path) for exactly the keys needed.

    The album map holds whichever of a record's keys have artwork; read it
    through `resolve_album_artwork`, which tries them in order.
    """
    album_keys = {
        key
        for track in tracks
        for key in album_artwork_keys(track.album, record_artist(track))
    }
    artist_keys = {
        key
        for key in (normalize_artist_name(track.artist) for track in tracks)
        if key
    }

    album_map: dict[str, str] = {}
    artist_map: dict[str, str] = {}

    album_key_list = list(album_keys)
    for start in range(0, len(album_key_list), _IN_CHUNK_SIZE):
        chunk = album_key_list[start : start + _IN_CHUNK_SIZE]
        for row in (
            db.query(AlbumArtwork.album_key, AlbumArtwork.artwork_path)
            .filter(AlbumArtwork.album_key.in_(chunk))
            .all()
        ):
            if row.artwork_path:
                album_map[row.album_key] = row.artwork_path

    artist_key_list = list(artist_keys)
    for start in range(0, len(artist_key_list), _IN_CHUNK_SIZE):
        chunk = artist_key_list[start : start + _IN_CHUNK_SIZE]
        for row in (
            db.query(ArtistArtwork.artist_key, ArtistArtwork.artwork_path)
            .filter(ArtistArtwork.artist_key.in_(chunk))
            .all()
        ):
            if row.artwork_path:
                artist_map[row.artist_key] = row.artwork_path

    return album_map, artist_map


def build_track_response_from_maps(
    track: Track,
    album_map: dict[str, str],
    artist_map: dict[str, str],
) -> TrackResponse:
    album_artwork_path = resolve_album_artwork(album_map, track.album, record_artist(track))
    artist_artwork_path = artist_map.get(normalize_artist_name(track.artist))

    return TrackResponse(
        id=track.id,
        title=track.title,
        artist=track.artist,
        album=track.album,
        genre=track.genre,
        genres=[item.genre for item in track.track_genres if item.genre],
        artists=[item.artist_name for item in track.track_artists if item.artist_name],
        album_artist=record_artist(track),
        file_path=track.file_path,
        file_ext=file_extension_of(track.file_path, getattr(track, "stream_ext", None)),
        artwork_path=album_artwork_path,
        album_artwork_path=album_artwork_path,
        artist_artwork_path=artist_artwork_path,
        raw_title=track.raw_title,
        raw_artist=track.raw_artist,
        raw_album=track.raw_album,
        raw_genre=track.raw_genre,
        musicbrainz_recording_id=track.musicbrainz_recording_id,
        duration_seconds=track.duration_seconds,
        track_number=track.track_number or None,
        disc_number=track.disc_number,
        year=getattr(track, "year", None),
        vocal_state=track.vocal_state,
        language=track.language,
        explicit_state=track.explicit_state,
    )


def build_track_responses(db: Session, tracks: list[Track]) -> list[TrackResponse]:
    if not tracks:
        return []

    album_map, artist_map = get_artwork_maps(db, tracks)
    return [
        build_track_response_from_maps(track, album_map, artist_map)
        for track in tracks
    ]


def build_single_track_response(db: Session, track: Track) -> TrackResponse:
    return build_track_responses(db, [track])[0]


# --- The list projection --------------------------------------------------
#
# A full TrackResponse is ~570 bytes on the wire; a row in a list on the
# phone reads about a third of it. `fields=list` on the list routes returns
# only what a row draws, plays and edits from: identity, the three names, the
# genres (the edit sheet preloads them), the artwork paths, the duration
# (the lock-screen scrubber needs it) and the file extension (the cache
# names its files by it). The full shape stays the default, and stays on
# `/tracks/{id}`.

LIST_FIELDS = (
    "id",
    "title",
    "artist",
    "album",
    "genres",
    "artwork_path",
    "album_artwork_path",
    "artist_artwork_path",
    "duration_seconds",
    "file_ext",
    "track_number",
)


def file_extension_of(file_path: str | None, stream_ext: str | None = None) -> str | None:
    """The kind of file a client is handed at Original quality: the file's
    own extension, or what a file no player takes is converted to (an AIFF
    is handed over as a FLAC). A client names its cache by this and decides
    how to play the song from it, so it has to be what actually arrives."""
    return served_extension(file_path, stream_ext)


def track_load_options(fields: str | None = None) -> list:
    """The relationships a payload needs loaded, and no more."""
    if fields == "list":
        return [selectinload(Track.track_genres)]
    return [selectinload(Track.track_artists), selectinload(Track.track_genres)]


def build_track_list_items(db: Session, tracks: list[Track]) -> list[dict]:
    if not tracks:
        return []

    album_map, artist_map = get_artwork_maps(db, tracks)
    items = []

    for track in tracks:
        album_artwork_path = resolve_album_artwork(album_map, track.album, record_artist(track))
        items.append(
            {
                "id": track.id,
                "title": track.title,
                "artist": track.artist,
                "album": track.album,
                "genres": [item.genre for item in track.track_genres if item.genre],
                "artwork_path": album_artwork_path,
                "album_artwork_path": album_artwork_path,
                "artist_artwork_path": artist_map.get(normalize_artist_name(track.artist)),
                "duration_seconds": track.duration_seconds,
                "file_ext": file_extension_of(track.file_path, getattr(track, "stream_ext", None)),
                "track_number": track.track_number or None,
            }
        )

    return items


def build_track_payloads(db: Session, tracks: list[Track], fields: str | None = None) -> list:
    """Full responses by default; the list projection on request."""
    if fields == "list":
        return build_track_list_items(db, tracks)
    return build_track_responses(db, tracks)


def payload_dict(payload) -> dict:
    """A payload as a plain dict, whichever shape it is."""
    return payload if isinstance(payload, dict) else payload.model_dump()
