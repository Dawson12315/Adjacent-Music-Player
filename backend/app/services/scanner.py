import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from stat import S_ISDIR, S_ISREG

from app.db import SessionLocal
from app.models.track import Track
from app.models.track_artist import TrackArtist
from app.models.track_genre import TrackGenre
from app.models.track_lyrics import TrackLyrics
from app.services.filename_metadata import (
    FolderContext,
    FolderTree,
    KnownNames,
    extract_track_number_from_filename,
    is_hidden_name,
)
from app.services.library_grouping import (
    add_guest_credits,
    adopt_spellings,
    artist_key,
    artist_spellings,
    credit_with_guests,
    album_folder_of,
    fill_album_covers,
    infer_album_artists,
    separate_releases,
    separate_releases_in_folders,
    settle_joined_names,
    settle_billing,
    settle_places,
    spelling_key,
)
from app.services.lyrics_files import is_sidecar_name, lyrics_from_file
from app.services.metadata import extract_track_metadata
from app.services.metadata_normalizer import (
    normalize_album,
    normalize_artist,
    normalize_artist_name,
    normalize_primary_artist,
    normalize_title,
)
from app.services.musicbrainz_backfill_runner import start_musicbrainz_backfill_background
from app.services.older_readers import older_album, older_artists, older_credit_reading, older_name_disc, older_title
from app.services.track_flags import note_lyrics_text
from app.services.track_resolution import (
    folder_consensus,
    is_placeholder_artist,
    is_placeholder_title,
    meaningful_album,
    meaningful_artist,
    resolve_track_fields,
)
from app.utils.files import is_supported_audio_file

logger = logging.getLogger(__name__)

# Commit in groups rather than per track: one commit per track meant one fsync
# per file, which dominated scan time on large libraries.
SCAN_COMMIT_BATCH_SIZE = 200

# Folders a library walk must not enter, relative to the library root: the
# NAS's own recycle bins and thumbnail caches hold audio files that are not
# part of the library (a deleted album came straight back from "#recycle").
EXCLUDED_FOLDER_NAMES = {
    "#recycle",
    "$recycle.bin",
    "@eadir",
    "@recycle",
    ".trash",
    ".trashes",
    ".trash-1000",
    ".recycle",
    "lost+found",
    "system volume information",
}

# Formats the old tag reader could not read at all; rows imported from them
# carry no tags and are re-read once.
_PREVIOUSLY_UNREAD_SUFFIXES = (".m4a", ".mp4", ".aac")

# The version of the reader. A row read by an older one is read once more as
# a scan passes its file, for what that reader did not take (see
# `_apply_reading`, mode "top-up"), and then carries this number.
#   1 (or none): before 25 Dec 2026.
#   2: the year, the disc a folder names, the compilation flag, the id a
#      tagger wrote, and the record of where each field came from.
#   3: what else the file says beside what was taken (the number in its
#      name, the side its tag names, the record its folder names), for the
#      passes that settle a record once its files are seen together.
SCAN_VERSION = 3

# The fields a row's scan record notes: what the scanner derived, and from
# where. A re-read replaces a field only while the row still holds the value
# noted here; one that differs was changed by a person.
RECORDED_FIELDS = ("title", "artist", "album", "album_artist", "track_number", "disc_number", "year")

# A copy the file manager made: "Song (1).mp3", "Song - Copy.mp3", "Copy of
# Song.mp3", "Song copy.mp3". Only a copy when the original sits beside it
# and the two are the same bytes.
_COPY_NAMES = (
    re.compile(r"^(?P<base>.+?) \(\d{1,2}\)$"),
    re.compile(r"^(?P<base>.+?) - Copy(?: \(\d{1,2}\))?$", flags=re.IGNORECASE),
    re.compile(r"^Copy of (?P<base>.+)$", flags=re.IGNORECASE),
    re.compile(r"^(?P<base>.+?) copy(?: \d{1,2})?$"),
)
# The same song kept twice, once in each: the lossless file is the one imported.
_LOSSLESS_SUFFIXES = {".flac", ".wav", ".aiff", ".aif"}
_LOSSY_SUFFIXES = {".mp3", ".m4a", ".mp4", ".aac", ".ogg", ".opus", ".wma"}


def is_excluded_path(relative_parts) -> bool:
    """Whether a path (as parts relative to the library root) is one the
    scan skips: a macOS resource fork ("._song.flac"), anything inside a
    hidden folder, or one of the NAS housekeeping folders above."""
    if not relative_parts:
        return False
    name = relative_parts[-1]
    if name.startswith("._") or name == ".DS_Store":
        return True
    for folder in relative_parts[:-1]:
        lowered = folder.lower()
        if lowered in EXCLUDED_FOLDER_NAMES or is_hidden_name(folder):
            return True
    return False


def _looks_misread(artist, raw_artist, file_path: str) -> bool:
    """A row the old reader got wrong: no artist, an artist that is just a
    position ("07", from a numbered soundtrack file), or an .m4a whose tags
    were never read."""
    if not artist:
        return True
    text = str(artist).strip()
    if text.isdigit() and len(text) <= 3:
        return True
    if is_placeholder_artist(text):
        # "Unknown Artist", "<unknown>": a ripper's placeholder taken as a name.
        return True
    if not raw_artist and file_path.lower().endswith(_PREVIOUSLY_UNREAD_SUFFIXES):
        return True
    return False


def _same(left, right) -> bool:
    """Whether two values of a field are the same value: nothing is nothing
    however it is written (None, "", 0)."""
    if not left and not right:
        return True
    if isinstance(left, str) or isinstance(right, str):
        return str(left or "").strip() == str(right or "").strip()
    return left == right


def _loose(value) -> str:
    return " ".join(str(value or "").casefold().split())


def _spaced(value) -> str:
    return " ".join(str(value or "").split())


def record_of(fields: dict) -> dict:
    """The scan record for freshly resolved fields."""
    sources = fields.get("sources") or {}
    record = {name: [sources.get(name, "none"), fields.get(name)] for name in RECORDED_FIELDS}
    # A row holds "no album artist" as an empty string; so does its record.
    record["album_artist"][1] = record["album_artist"][1] or ""
    if fields.get("seen"):
        record["_seen"] = fields["seen"]
    return record


def load_record(track) -> dict | None:
    if not track.scan_record:
        return None
    try:
        record = json.loads(track.scan_record)
    except (TypeError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def _held_by_lookup(record: dict, name: str, current, sources: dict, derived) -> bool:
    """Whether a field MusicBrainz filled in (services/metadata_lookup.py)
    stays through a re-read: it does while the file still does not say.
    The day a tag says, or the name or the folders give a real value, the
    file wins, as it always does."""
    entry = record.get(name)
    if not (isinstance(entry, list) and entry and entry[0] == "lookup" and _same(entry[1], current)):
        return False
    source = sources.get(name, "none")
    if source == "tag":
        return False
    if derived in (None, "", 0) or source in ("none", "filename order"):
        return True
    if name == "title":
        # A ripper's "Track 05" is still no title; and the title of a name
        # that was turned round is read the same way again, on the same
        # guess, for as long as nothing but the order says which is which.
        turned = record.get("artist")
        was_a_guess = (
            isinstance(turned, list) and len(turned) > 2 and turned[0] == "lookup"
            and isinstance(turned[2], dict) and (turned[2].get("was") or [None])[0] == "filename order"
        )
        return is_placeholder_title(derived) or (was_a_guess and sources.get("artist") == "filename order")
    return False


def _kept_from_older_build(record: dict, name: str, current) -> bool:
    """Whether a name is one an older build's list gave the row (see
    services/older_readers.py) and the row still shows. It stays through a
    re-read, as a person's correction does, until it is put back from the
    list in Settings; the day the file's own tag for it is edited, the file
    wins."""
    entry = record.get(name)
    return isinstance(entry, list) and len(entry) > 2 and entry[0] == "renamed" and _same(entry[1], current)


def _still_that_name(field: str, note: dict, derived) -> bool:
    """Whether what a file gives today is still the name a kept name was
    kept in place of, in this or another spelling. Where the reader has
    come to read the file as someone else (a name that joined two acts,
    now its first), the note stays as it was: what is noted there is what
    the library shows the kept name *for*, on every other song too, and
    one song read differently must not rename an artist's whole catalogue.
    """
    before = (note.get("was") or [None, None])[1]
    if not before or not derived:
        return True
    key = spelling_key if field == "album" else artist_key
    return key(str(before)) == key(str(derived))


def _kept_in_place_of(entry, read, shown) -> bool:
    """Whether `entry`, a row's record of its artist, keeps `shown` in place
    of `read`, the name the file gives."""
    if not (isinstance(entry, list) and len(entry) > 2 and entry[0] == "renamed" and isinstance(entry[2], dict)):
        return False
    was = (entry[2].get("was") or [None, None])[1]
    return bool(read and shown) and _same(was, read) and not _same(read, shown)


def is_untouched(record: dict, field: str, current) -> bool:
    """Whether the row still holds what the scanner put there."""
    entry = record.get(field)
    if not entry:
        return True
    if entry[0] == "edit":
        return False
    return _same(entry[1], current)


_CUT_EDGE = re.compile(r"(?<=[(\[{])\s+|\s+(?=[)\]}])")
_CUT_EMPTY = re.compile(r"\s*(?:\(\)|\[\]|\{\})")


def _left_by_a_cut(shown, read) -> bool:
    """Whether a title that is not what the files give differs from it only
    by what an older reader left behind when it took a guest out of a
    bracket: a space against the bracket's inner edge ("Song (Remix )"),
    or a bracket with nothing left in it ("Song ( )"). Nobody types
    those, so it is that reader's doing and no correction to keep."""
    if not (isinstance(shown, str) and isinstance(read, str)):
        return False
    tidied = _CUT_EMPTY.sub("", _CUT_EDGE.sub("", shown))
    return tidied != shown and _spaced(tidied) == _spaced(read)


_FIRST_CREDIT = re.compile(
    r"\s*[;/&,]\s*|\s+(?:feat\.?|ft\.?|featuring|with|x|vs\.?|and)\s+|\s+[\(\[](?:feat|ft)", flags=re.IGNORECASE
)


def legacy_record(track, fields: dict, file_path: str) -> dict:
    """A scan record for a row from before records were kept: for each name,
    whether it is what a reader made of the file or what a person typed.

    The reader's work when the value is what the file gives today, or what
    its tag says (whole, or the first of several credits), or, for a file
    with no such tag, something that can be read off its path. Anything
    else was typed, and is marked so a re-read keeps it. Erring towards
    "typed" only leaves a row as it is; erring the other way would undo
    someone's correction.

    The cost of that caution: a name an older reader got wrong in a way no
    rule here recognises ("Abba" for a file tagged "ABBA", from when names
    were retyped in title case) is taken for a correction and stays until
    someone fixes it by hand.

    What older builds are known to have done to a name is recognised
    (services/older_readers.py). A title with its "(Instrumental)" taken
    off and an artist given capitals are that reader's work, and follow
    the file on a re-read. A name its built-in list changed is neither the
    file's nor a person's: it is marked "renamed", kept as it is, and
    listed in Settings where it can be put back.
    """
    def folded(value) -> str:
        return _loose(re.sub(r"[\W_]+", " ", str(value or "")))

    path_text = folded(file_path)
    stem = Path(file_path).stem.strip()
    # The tag as the row's reader saw it. A row with none got its name from
    # the path, whatever the file's tags turn out to say today (an .m4a the
    # old reader could not open); so did a title whose tag only repeated the
    # file's name.
    raws = {
        "title": (track.raw_title, normalize_title),
        "artist": (track.raw_artist, normalize_primary_artist),
        "album": (track.raw_album, normalize_album),
    }
    sources = fields.get("sources") or {}
    record: dict = {}
    for name, (raw, normalise) in raws.items():
        current = getattr(track, name)
        from_path = not raw or (name == "title" and raw.strip() == stem)
        if not current:
            record[name] = ["none", None]
        elif _same(current, fields.get(name)):
            record[name] = [sources.get(name, "none"), current]
        elif from_path:
            record[name] = ["filename", current] if folded(current) in path_text else ["edit", None]
        else:
            # Letter for letter: "Jane Doe" on a file tagged "JANE DOE"
            # may be an old reader's doing or someone's correction,
            # and nothing tells the two apart, so it is kept.
            pieces = {_spaced(raw), _spaced(normalise(raw))}
            listed: set[str] = set()
            if name == "artist":
                first = _FIRST_CREDIT.split(raw)[0]
                pieces |= {_spaced(first), _spaced(normalize_artist_name(first))}
                for older, by_list in older_artists(pieces | {_spaced(normalize_artist(raw))}).items():
                    (listed if by_list else pieces).add(older)
            elif name == "title":
                pieces.add(_spaced(older_title(normalise(raw))))
                earlier = older_credit_reading(raw)
                pieces |= {_spaced(earlier), _spaced(older_title(earlier))}
            else:
                listed.add(_spaced(older_album(normalise(raw))))
            if _spaced(current) in pieces or (name == "title" and _left_by_a_cut(current, fields.get(name))):
                record[name] = ["tag", current]
            elif _spaced(current) in listed:
                note = {"was": [sources.get(name, "none"), fields.get(name)], "from": "older build"}
                if name == "artist":
                    note["was_artists"] = list(fields.get("artists") or [])
                record[name] = ["renamed", current, note]
            else:
                record[name] = ["edit", None]
    for name in ("album_artist", "track_number", "disc_number", "year"):
        record[name] = ["legacy", getattr(track, name, None)]
    # The artist a record is filed under went through the same list (a
    # record by one act, this song on it by another).
    shown, read = track.album_artist, fields.get("album_artist")
    if shown and read and not _same(shown, read):
        if any(by_list and older == _spaced(shown) for older, by_list in older_artists({read}).items()):
            record["album_artist"] = [
                "renamed", shown, {"was": [sources.get("album_artist", "none"), read], "from": "older build"}
            ]
    return record


def _apply_reading(db, track, stat, metadata: dict, fields: dict, mode: str, lyrics="unread", spellings=None) -> bool:
    """Bring a known row up to what its file says. Returns whether a name
    (title, artist or album) changed.

    `spellings` gives, when asked, how the library spells an artist (see
    `library_grouping.artist_spellings`): for a guest added to credits
    that are otherwise left as they are.

    `mode` is why the file was read again:

    * "changed": its size or date changed, so its tags were edited. A field
      follows the file where the row still holds what the scanner put
      there, or where that field's tag is what changed; a name someone
      corrected in Adjacent stays while the file's tag for it stays.
    * "heal": the row has no artist, or a placeholder for one. As "reread",
      and the artist is taken from the file whatever the row holds.
    * "reread": the library is being read again from scratch. Every field
      the scanner set follows the file; every field a person set stays.
    * "top-up": the row was read by an older reader. Only what that reader
      did not take is filled in; nothing already there changes.

    Genres are left alone in every mode: the music-data job adds to them,
    people set them by hand, and a re-read must not undo either.
    """
    record = load_record(track) or legacy_record(track, fields, track.file_path)
    noted = dict(record)
    sources = fields.get("sources") or {}
    renamed = False
    credits_written = False
    album_artist_before = track.album_artist

    tag_changed = {
        "title": fields.get("raw_title") != track.raw_title,
        "artist": fields.get("raw_artist") != track.raw_artist,
        "album": fields.get("raw_album") != track.raw_album,
    }
    for name in ("title", "artist", "album"):
        current = getattr(track, name)
        derived = fields.get(name)
        if _held_by_lookup(record, name, current, sources, derived):
            continue
        if _kept_from_older_build(record, name, current) and not (mode == "changed" and tag_changed[name]):
            # Kept, with what the file says today noted beside it: that is
            # what it is put back to.
            note = dict(record[name][2]) if isinstance(record[name][2], dict) else {}
            if _still_that_name(name, note, derived):
                note["was"] = [sources.get(name, "none"), derived]
                if name == "artist":
                    note["was_artists"] = list(fields.get("artists") or [])
            noted[name] = ["renamed", current, note]
            continue
        free = is_untouched(record, name, current)
        if name == "title" and not free and _left_by_a_cut(current, derived):
            # Held as a correction when the record was first made, and
            # what an older reader left: it follows the file.
            free = True
        if mode == "top-up":
            take = False
        elif mode == "changed":
            take = free or tag_changed[name]
        elif mode == "heal":
            take = free or name == "artist"
        else:
            take = free
        if name == "artist" and not current and mode != "top-up":
            # No artist at all is nobody's correction.
            take = True
        if not take or (name == "title" and not derived):
            if not free:
                noted[name] = ["edit", None]
            continue
        if not _same(current, derived):
            renamed = True
        setattr(track, name, derived)
        noted[name] = [sources.get(name, "none"), derived]
        if name == "artist":
            db.query(TrackArtist).filter(TrackArtist.track_id == track.id).delete(synchronize_session=False)
            for index, artist_name in enumerate(fields.get("artists") or []):
                db.add(TrackArtist(track_id=track.id, artist_name=artist_name, position=index))
            credits_written = True

    # Whoever the title credits is a credit of the song, also where the
    # artist is not taken from the file (a name someone typed, one kept
    # from an older build, a row only being topped up): the credits stay
    # as they are and gain the guests they lack.
    guests = (fields.get("seen") or {}).get("title_guests")
    if guests and not credits_written:
        db.flush()
        add_guest_credits(db, track.id, guests, spellings() if spellings else None)

    for name in ("track_number", "disc_number", "year", "album_artist"):
        current = getattr(track, name)
        derived = fields.get(name)
        if _held_by_lookup(record, name, current, sources, derived):
            continue
        kept = None
        if name == "album_artist":
            derived = derived or ""
            fill = not current
            if _kept_from_older_build(record, name, current):
                # Kept as the artist's name is, until the file's own tag
                # for it is edited.
                note = dict(record[name][2]) if isinstance(record[name][2], dict) else {}
                if not (mode == "changed" and not _same((note.get("was") or [None, None])[1], derived)):
                    note["was"] = [sources.get(name, "none"), derived]
                    noted[name] = ["renamed", current, note]
                    continue
            if _kept_in_place_of(noted.get("artist"), derived, track.artist):
                # The record is this artist's, and the artist is shown
                # under a name kept from an older build: so is the record,
                # or it would be filed under a second spelling of them.
                kept = track.artist
        else:
            fill = current is None
        if mode == "top-up":
            take = fill and (derived is not None)
        else:
            take = fill or is_untouched(record, name, current)
            # A position or a year the row has is not traded for nothing.
            if name != "album_artist" and current and not derived:
                take = False
                if (
                    name == "disc_number"
                    and (record.get(name) or [None])[0] == "legacy"
                    and older_name_disc(Path(track.file_path).stem) == current
                ):
                    # Except a disc number an older build read off the
                    # file's name and this one does not (a record called
                    # "12:12", "12-12" in its files' names, on disc 12):
                    # nobody typed it, and no file gives it.
                    take = True
            # Nor is the album artist the grouping pass worked out: that
            # pass decides it again once the walk is over, and a scan that
            # stops before then must not leave the album split.
            if name == "album_artist" and current and not derived and (record.get(name) or [None])[0] == "group":
                take = False
        if take and kept:
            setattr(track, name, kept)
            noted[name] = ["renamed", kept, {"was": [sources.get(name, "none"), derived], "from": "older build"}]
        elif take:
            setattr(track, name, derived)
            noted[name] = [sources.get(name, "none"), derived]

    track.raw_title = fields.get("raw_title")
    track.raw_artist = fields.get("raw_artist")
    track.raw_album = fields.get("raw_album")
    if fields.get("musicbrainz_recording_id") and not track.musicbrainz_recording_id:
        track.musicbrainz_recording_id = fields["musicbrainz_recording_id"]
    track.stream_ext = metadata.get("stream_ext")
    if mode != "top-up":
        track.duration_seconds = metadata.get("duration_seconds") or track.duration_seconds
        track.file_size = stat.st_size
        track.file_mtime_ns = stat.st_mtime_ns
    if lyrics != "unread":
        # Edited tags may include edited lyrics.
        _store_lyrics(db, track.id, lyrics)
        track.lyrics_checked_at = datetime.utcnow()

    seen = dict(fields.get("seen") or {})
    before = record.get("_seen") if isinstance(record.get("_seen"), dict) else {}
    sung_with = before.get("with_guests")
    if sung_with and not credits_written:
        # Who the title says the song is sung with was seen to after a
        # scan (`credit_with_guests`), and the credits stand as they were.
        seen["with_guests"] = sung_with
    if not credits_written:
        # And so do the names joined into one act's (`keep_acts_whole`).
        # and the names a word joins, shown as the artists they are
        # (`part_joined_names`).
        for note in ("acts", "act_artist", "parted", "parted_artist"):
            if before.get(note):
                seen[note] = before[note]
    for note in ("act_album_artist", "parted_album_artist"):
        if before.get(note) and track.album_artist == album_artist_before:
            seen[note] = before[note]
    if seen:
        noted["_seen"] = seen
    else:
        noted.pop("_seen", None)
    track.scan_record = json.dumps(noted, ensure_ascii=False)
    track.scan_version = SCAN_VERSION
    return renamed


def folder_context_for(file_path: Path) -> FolderContext:
    """The names beside a file, for reading it in its folder."""
    stems: list[str] = []
    subfolders: list[str] = []
    try:
        for entry in file_path.parent.iterdir():
            if is_hidden_name(entry.name):
                continue
            if entry.is_dir():
                subfolders.append(entry.name)
            elif is_supported_audio_file(entry):
                stems.append(entry.stem)
    except OSError:
        pass
    if file_path.stem not in stems:
        stems.append(file_path.stem)
    return FolderContext(
        stems=tuple(stems),
        subfolders=tuple(subfolders),
        tree=FolderTree(EXCLUDED_FOLDER_NAMES),
    )


def _tagged_names(tagged: list[dict]) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """The artists, albums and titles a folder's tags carry, for reading
    the names of the files beside them."""
    artists: dict[str, None] = {}
    albums: dict[str, None] = {}
    titles: dict[str, None] = {}
    for row in tagged:
        for value in (row.get("artist"), row.get("album_artist")):
            name = normalize_primary_artist(meaningful_artist(value) or "")
            if name:
                artists[name] = None
        album = meaningful_album(row.get("album"))
        if album:
            albums[album] = None
        title = (row.get("title") or "").strip()
        if title:
            titles[title] = None
    return tuple(artists), tuple(albums), tuple(titles)


def _refresh_track_metadata(db, track_id: int, file_path: Path, stat, base_path=None) -> bool:
    """Re-read one file whose tags changed since it was imported (see
    `_apply_reading`, mode "changed"). The scan does this folder by folder;
    this is the same for a single file."""
    try:
        metadata = extract_track_metadata(str(file_path))
    except Exception as error:  # noqa: BLE001
        logger.warning("Could not re-read tags for %s -> %s", file_path, error)
        return False

    fields = resolve_track_fields(metadata, str(file_path), base_path, folder_context_for(file_path))

    track = db.query(Track).filter(Track.id == track_id).first()
    if track is None:
        return False

    try:
        found = lyrics_from_file(str(file_path))
    except Exception:  # noqa: BLE001
        found = None
    _apply_reading(db, track, stat, metadata, fields, "changed", lyrics=found)
    db.commit()
    return True


def _store_lyrics(db, track_id: int, found: dict | None) -> None:
    """Keep what the file says about its lyrics, without touching a person's
    corrections: a `user` row outranks the file and stays as it is."""
    existing = db.query(TrackLyrics).filter(TrackLyrics.track_id == track_id).first()
    if existing is not None and existing.source == "user":
        return
    if found is None:
        # The file carries no lyrics (any more). A row that came from the
        # file goes with it; one the server produced from the audio stays.
        if existing is not None and existing.source in ("embedded", "sidecar"):
            db.delete(existing)
            note_lyrics_text(db, track_id, None, commit=False)
        return
    synced = json.dumps(found["synced"], ensure_ascii=False) if found.get("synced") else None
    if existing is None:
        db.add(
            TrackLyrics(
                track_id=track_id,
                source=found["source"],
                synced_source=found["source"] if synced else None,
                plain=found["plain"],
                synced=synced,
            )
        )
        note_lyrics_text(db, track_id, found["plain"], commit=False)
        return
    changed = existing.plain != found["plain"] or (existing.synced or None) != synced or existing.source != found["source"]
    if not changed:
        return
    existing.source = found["source"]
    existing.plain = found["plain"]
    note_lyrics_text(db, track_id, found["plain"], commit=False)
    # The file's own timing replaces timing the server made; the file's
    # words without timing keep a timing the server made for those same words.
    if synced:
        existing.synced = synced
        existing.synced_source = found["source"]
        existing.model = None
        existing.confidence = None
    elif existing.synced_source != "aligned":
        existing.synced = None
        existing.synced_source = None
    existing.updated_at = datetime.utcnow()


def _read_lyrics_for(db, track_id: int, file_path) -> None:
    """Read the file's tags and sidecar for lyrics and remember when."""
    try:
        found = lyrics_from_file(str(file_path))
    except Exception as error:  # noqa: BLE001
        logger.warning("Could not read lyrics for %s -> %s", file_path, error)
        found = None
    _store_lyrics(db, track_id, found)
    db.query(Track).filter(Track.id == track_id).update(
        {Track.lyrics_checked_at: datetime.utcnow()}, synchronize_session=False
    )


def _checked_ns(checked_at) -> int:
    if checked_at is None:
        return -1
    return int(checked_at.replace(tzinfo=timezone.utc).timestamp() * 1_000_000_000)


def resolve_track_number(metadata: dict, file_path: str) -> int:
    """The tag's number, else the filename's, else 0 for "read, none"."""
    tagged = metadata.get("track_number")
    if tagged:
        return int(tagged)
    return extract_track_number_from_filename(file_path) or 0


def _backfill_album_artist(db, track_id: int, file_path) -> None:
    """Read the album-artist tag of a row imported before it was stored.
    Written as "" when the file has none, so the row is read once."""
    value = ""
    try:
        metadata = extract_track_metadata(str(file_path))
        raw = metadata.get("album_artist")
        value = (normalize_primary_artist(raw) if raw else None) or ""
    except Exception:  # noqa: BLE001
        value = ""
    db.query(Track).filter(Track.id == track_id).update(
        {Track.album_artist: value}, synchronize_session=False
    )


def _backfill_track_number(db, track_id: int, file_path) -> None:
    """Number a row imported before numbers were read: the name first, and
    the tag only when the name says nothing; either way the row is marked
    read so a library is walked for numbers once, not on every scan."""
    number = extract_track_number_from_filename(str(file_path))
    disc = None
    if not number:
        try:
            metadata = extract_track_metadata(str(file_path))
            number = metadata.get("track_number")
            disc = metadata.get("disc_number")
        except Exception:  # noqa: BLE001
            number = None
    db.query(Track).filter(Track.id == track_id).update(
        {Track.track_number: int(number or 0), Track.disc_number: disc},
        synchronize_session=False,
    )


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def walk_roots(base: Path, within) -> list[Path]:
    """The folders a scan walks: the whole library, or only the ones named.

    `within` comes from the folder watcher, which knows which folders just
    changed. Anything outside the library or no longer a folder is dropped,
    and a folder inside another named folder is walked once, as part of its
    parent. An empty result means there is nothing left to walk — not the
    whole library.
    """
    if within is None:
        return [base]

    base_resolved = base.resolve()
    candidates: list[Path] = []
    for raw in within:
        folder = Path(raw)
        try:
            resolved = folder.resolve()
        except OSError:
            continue
        if not _is_within(resolved, base_resolved) or not folder.is_dir():
            continue
        candidates.append(folder)

    candidates.sort(key=lambda folder: len(folder.parts))
    kept: list[Path] = []
    for folder in candidates:
        if any(_is_within(folder, parent) for parent in kept):
            continue
        kept.append(folder)
    return kept


class _Folder:
    """One folder of the walk: its audio files, new and known, and the
    work the known ones need. Read together when the walk leaves it."""

    __slots__ = ("path", "stems", "subfolders", "sizes", "new", "known", "work")

    def __init__(self, path: Path):
        self.path = path
        self.stems: list[str] = []
        self.subfolders: list[str] = []
        # file name -> size, for telling a copy from its original.
        self.sizes: dict[str, int] = {}
        self.new: list[tuple[Path, object]] = []
        self.known: list[str] = []
        # (why, track id, path, stat) for known files to be read again.
        self.work: list[tuple[str, int, Path, object]] = []


def _copy_original(file_path: Path, stat, folder: _Folder) -> str | None:
    """The name of the file this one is a byte-for-byte copy of, if it is
    one: a copy's name, the original beside it, the same size and bytes."""
    stem = file_path.stem
    for pattern in _COPY_NAMES:
        match = pattern.match(stem)
        if not match:
            continue
        wanted = (match.group("base") + file_path.suffix).casefold()
        for name, size in folder.sizes.items():
            if name.casefold() != wanted or size != stat.st_size or name == file_path.name:
                continue
            if _same_bytes(file_path, file_path.with_name(name), stat.st_size):
                return name
    return None


# How much of each end of two files is compared. Two audio files of the same
# size whose first megabyte (the tags and the start of the audio) and last
# quarter-megabyte agree are the same file; reading both whole, on every
# scan, over a network mount, is minutes for a folder of copies.
_COMPARE_HEAD = 1024 * 1024
_COMPARE_TAIL = 256 * 1024


def _same_bytes(left: Path, right: Path, size: int) -> bool:
    try:
        with open(left, "rb") as a, open(right, "rb") as b:
            if a.read(_COMPARE_HEAD) != b.read(_COMPARE_HEAD):
                return False
            if size > _COMPARE_HEAD + _COMPARE_TAIL:
                a.seek(size - _COMPARE_TAIL)
                b.seek(size - _COMPARE_TAIL)
            return a.read() == b.read()
    except OSError:
        return False


def _established_names(rows) -> dict[str, dict[str, str]]:
    """What the rows already in a folder call the album and the artist a
    tag names: tag value -> the one name every such row uses. A new file
    with the same tag takes that name, so a record someone renamed in
    Adjacent does not split in two when a track is added to its folder."""
    seen: dict[str, dict[str, set]] = {"album": {}, "artist": {}}
    for row in rows:
        if row.raw_album and row.album:
            seen["album"].setdefault(row.raw_album, set()).add(row.album)
        if row.raw_artist and row.artist and not any(
            note in (row.scan_record or "") for note in ('"act_artist"', '"parted_artist"')
        ):
            # Not a name the scanner itself put together from the tag's
            # ("Hale & Wren", see `keep_acts_whole`) or cut out of it
            # ("Hale and Wren", see `part_joined_names`): that is decided
            # again after every scan, for the new file with the others.
            seen["artist"].setdefault(row.raw_artist, set()).add(row.artist)
    return {
        name: {raw: next(iter(values)) for raw, values in found.items() if len(values) == 1}
        for name, found in seen.items()
    }


def scan_directory(
    base_path: str,
    limit: int = 20,
    progress_callback=None,
    within=None,
    reread: bool = False,
) -> dict:
    """Import what is new under the library.

    `within`, when given, is a list of folders inside the library and the walk
    covers only those — how the folder watcher imports one album's worth of
    files without statting every file on the mount. Everything after the
    walk (matching, moves, refreshes, the batch writes) is the same.

    `reread` reads every known file again and re-derives its fields with
    today's reader, keeping whatever a person changed in Adjacent (see
    `_apply_reading`). It is how a library imported by an older reader gets
    what a newer one would have made of it.

    Files are read a folder at a time: what a name means can depend on its
    neighbours ("101" beside "201"), and a file with no tags is filled from
    the tagged files it sits among.
    """
    base = Path(base_path)

    if not base.exists():
        raise ValueError(
            f"Music library path does not exist: {base_path} — is the volume mounted?"
        )

    roots = walk_roots(base, within)

    db = SessionLocal()

    count = 0
    files_seen = 0
    pending_batch: list[dict] = []
    # Rows whose names this scan derived, and the album folders it touched:
    # what the passes after the walk look at.
    derived_ids: list[int] = []
    touched_folders: set[str] = set()

    def report_progress():
        if progress_callback:
            progress_callback(files_seen=files_seen, added=count)

    def write_batch():
        """Insert one gathered batch inside a short-lived transaction.

        Metadata extraction happens over what is usually a network mount and
        takes seconds per file. Interleaving it with the inserts held SQLite's
        single write lock for the entire batch — minutes at a time — during
        which every user action that writes (likes, playlist edits, listening
        events) sat blocked. Gather first, then write in one quick burst.

        Each row is its own savepoint: one unstorable row (a filename that
        is not valid UTF-8, a duplicate) used to discard the whole batch and
        end the scan — at the same file, every night.
        """
        nonlocal count

        written = 0

        for prepared in pending_batch:
            try:
                with db.begin_nested():
                    track = Track(**prepared["track"])
                    db.add(track)
                    db.flush()

                    for index, artist_name in enumerate(prepared["artists"]):
                        db.add(
                            TrackArtist(
                                track_id=track.id,
                                artist_name=artist_name,
                                position=index,
                            )
                        )

                    for genre_name in prepared["genres"]:
                        db.add(
                            TrackGenre(
                                track_id=track.id,
                                genre=genre_name,
                                source="file",
                            )
                        )

                    found = prepared.get("lyrics")
                    if found:
                        db.add(
                            TrackLyrics(
                                track_id=track.id,
                                source=found["source"],
                                synced_source=found["source"] if found.get("synced") else None,
                                plain=found["plain"],
                                synced=json.dumps(found["synced"], ensure_ascii=False) if found.get("synced") else None,
                            )
                        )
                        note_lyrics_text(db, track.id, found["plain"], commit=False)
                written += 1
                derived_ids.append(track.id)
                touched_folders.add(album_folder_of(prepared["track"]["file_path"]))
            except Exception as error:  # noqa: BLE001
                logger.warning(
                    "Skipping file (could not store): %s -> %s",
                    prepared["track"].get("file_path"),
                    error,
                )

        db.commit()
        count += written
        pending_batch.clear()

        logger.info("Scan progress: %s tracks added", count)
        report_progress()

    try:
        # One query instead of one per file; 36k existence SELECTs was most of
        # the incremental-scan cost. The size and mtime come along: they are
        # how a moved file is recognised and how an edited tag is noticed.
        known: dict[str, tuple[int, int | None, int | None]] = {}
        # Rows from before track numbers were read; numbered as the walk
        # passes them, in batches, so the first scan after the upgrade does
        # the work once.
        unnumbered: set[str] = set()
        # Rows the old reader misread (see _looks_misread); re-read in place
        # as the walk passes them, so a library heals on its next scan.
        misread: set[str] = set()
        # Rows read by an older reader; topped up once (see SCAN_VERSION).
        stale: set[str] = set()
        # Rows from before the album-artist tag was stored; read once.
        unread_album_artist: set[str] = set()
        # Rows never read for lyrics; read as the walk passes them.
        unread_lyrics: set[str] = set()
        # Track by the path without its suffix, for matching sidecar files.
        lyrics_checked_by_stem: dict[str, tuple[int, int]] = {}
        # The artists the library's tags name: what a name or a folder with
        # no tags of its own is compared against. Only names a tag gave;
        # one an earlier reader made out of a file's name proves nothing.
        known_artists = KnownNames()
        # The folders on disk, listed as they are asked about.
        folder_tree = FolderTree(EXCLUDED_FOLDER_NAMES)
        # How the library spells its artists, worked out the first time a
        # guest is added to a song whose credits are otherwise kept.
        spellings_asked: list = []

        def library_spellings():
            if not spellings_asked:
                spellings_asked.append(artist_spellings(db))
            return spellings_asked[0]

        for track_id, path, size, mtime_ns, number, artist, raw_artist, album_artist, lyrics_checked, version in db.query(
            Track.id,
            Track.file_path,
            Track.file_size,
            Track.file_mtime_ns,
            Track.track_number,
            Track.artist,
            Track.raw_artist,
            Track.album_artist,
            Track.lyrics_checked_at,
            Track.scan_version,
        ).all():
            known[path] = (track_id, size, mtime_ns)
            if artist and meaningful_artist(raw_artist):
                known_artists.add(artist)
            if (version or 0) < SCAN_VERSION:
                # A row this reader has read is never taken for a misread
                # one again: an untagged .m4a used to be re-read every scan.
                if _looks_misread(artist, raw_artist, path):
                    misread.add(path)
                else:
                    stale.add(path)
            if number is None:
                unnumbered.add(path)
            if album_artist is None:
                unread_album_artist.add(path)
            if lyrics_checked is None:
                unread_lyrics.add(path)
            lyrics_checked_by_stem[str(Path(path).with_suffix(""))] = (track_id, _checked_ns(lyrics_checked))

        backfilled = 0
        healed = 0
        known_file_paths = set(known)
        path_by_id = {track_id: path for path, (track_id, _s, _m) in known.items()}
        # (size, mtime) → track ids, for spotting a file that moved. A match
        # only counts when the old path is really gone.
        by_identity: dict[tuple[int, int], list[int]] = {}
        for path, (track_id, size, mtime_ns) in known.items():
            if size is not None and mtime_ns is not None:
                by_identity.setdefault((size, mtime_ns), []).append(track_id)

        moved = 0
        refreshed = 0
        reread_count = 0
        topped_up = 0
        copies_skipped = 0
        skipped_excluded = 0
        pending_updates = 0
        album_artists_read = 0
        lyrics_read = 0
        # Sidecar lyrics files met on the walk: stem → mtime, matched to
        # their tracks afterwards (the walk may meet the .lrc before the .mp3).
        sidecars_seen: dict[str, int] = {}

        stop_walk = False

        def read_folder(folder: _Folder) -> None:
            """Read a folder's new files, and its known files that need it,
            now that all of the folder has been seen."""
            nonlocal healed, refreshed, reread_count, topped_up, copies_skipped, stop_walk, pending_updates

            if not folder.new and not folder.work:
                return

            rows_by_path: dict[str, Track] = {}
            for start in range(0, len(folder.known), 500):
                chunk = folder.known[start : start + 500]
                for row in db.query(Track).filter(Track.file_path.in_(chunk)).all():
                    rows_by_path[row.file_path] = row

            # --- the files, before anything is written ----------------------
            new_read: list[tuple[Path, object, dict]] = []
            for file_path, stat in folder.new:
                original = _copy_original(file_path, stat, folder)
                if original:
                    copies_skipped += 1
                    logger.info("Skipping %s: a copy of %s", file_path, original)
                    continue
                try:
                    metadata = extract_track_metadata(str(file_path))
                except Exception as e:  # noqa: BLE001
                    logger.warning("Skipping file (metadata error): %s -> %s", file_path, e)
                    continue
                new_read.append((file_path, stat, metadata))

            # The same song in two formats: the lossless one is the song.
            durations: dict[str, float | None] = {
                Path(path).name.casefold(): row.duration_seconds for path, row in rows_by_path.items()
            }
            for file_path, _stat, metadata in new_read:
                durations[file_path.name.casefold()] = metadata.get("duration_seconds")
            kept: list[tuple[Path, object, dict]] = []
            for file_path, stat, metadata in new_read:
                twin = None
                if file_path.suffix.lower() in _LOSSY_SUFFIXES:
                    own = metadata.get("duration_seconds")
                    for suffix in _LOSSLESS_SUFFIXES:
                        other = durations.get((file_path.stem + suffix).casefold())
                        if own and other and abs(own - other) <= 2.0:
                            twin = file_path.stem + suffix
                            break
                if twin:
                    copies_skipped += 1
                    logger.info("Skipping %s: the same song as %s beside it", file_path, twin)
                    continue
                kept.append((file_path, stat, metadata))

            work_read: list[tuple[str, Track, Path, object, dict, object]] = []
            for why, track_id, file_path, stat in folder.work:
                track = rows_by_path.get(str(file_path))
                if track is None:
                    continue
                try:
                    metadata = extract_track_metadata(str(file_path))
                except Exception as error:  # noqa: BLE001
                    logger.warning("Could not re-read tags for %s -> %s", file_path, error)
                    continue
                found = "unread"
                if why != "top-up" or track.lyrics_checked_at is None:
                    try:
                        found = lyrics_from_file(str(file_path))
                    except Exception as error:  # noqa: BLE001
                        logger.warning("Could not read lyrics for %s -> %s", file_path, error)
                        found = None
                work_read.append((why, track, file_path, stat, metadata, found))

            # What the folder's tagged files agree on, for the ones that
            # are silent: the rows already here, and the tags just read.
            tagged = [metadata for _path, _stat, metadata in kept]
            reread_paths = {str(path) for _why, _track, path, _stat, _meta, _found in work_read}
            for path, row in rows_by_path.items():
                if reread and path in reread_paths:
                    continue  # its tags are in work_read, read again below
                tagged.append(
                    {"album": row.album, "artist": row.artist, "album_artist": row.album_artist, "year": row.year}
                )
            if reread:
                tagged.extend(metadata for _why, _track, _path, _stat, metadata, _found in work_read)
            consensus = folder_consensus(tagged, len(folder.stems))

            # What the folder's tags say, for reading the names beside them:
            # the tags just read, and for the rows already here the tags
            # their files had (not what a reader made of a name).
            carried = [metadata for _path, _stat, metadata in kept]
            carried.extend(metadata for _why, _track, _path, _stat, metadata, _found in work_read)
            for path, row in rows_by_path.items():
                if path not in reread_paths:
                    carried.append({"artist": row.raw_artist, "album": row.raw_album, "title": row.raw_title})
            tag_artists, tag_albums, tag_titles = _tagged_names(carried)
            known_artists.update(tag_artists)
            context = FolderContext(
                stems=tuple(folder.stems),
                subfolders=tuple(folder.subfolders),
                tag_artists=tag_artists,
                tag_albums=tag_albums,
                tag_titles=tag_titles,
                known=known_artists,
                tree=folder_tree,
            )
            established = {} if reread else _established_names(rows_by_path.values())

            # --- known files -------------------------------------------------
            for why, track, file_path, stat, metadata, found in work_read:
                fields = resolve_track_fields(metadata, str(file_path), base_path, context, consensus)
                renamed = _apply_reading(db, track, stat, metadata, fields, why, lyrics=found, spellings=library_spellings)
                if why == "changed":
                    refreshed += 1
                elif why == "heal":
                    healed += 1
                elif why == "reread":
                    reread_count += 1
                else:
                    topped_up += 1
                if renamed or why != "top-up":
                    derived_ids.append(track.id)
                touched_folders.add(album_folder_of(str(file_path)))
                unread_lyrics.discard(str(file_path))
                pending_updates += 1
            if work_read:
                db.commit()

            # --- new files -----------------------------------------------------
            for file_path, stat, metadata in kept:
                path_text = str(file_path)
                fields = resolve_track_fields(metadata, path_text, base_path, context, consensus)

                for name in ("album", "artist"):
                    raw = fields.get(f"raw_{name}")
                    settled = established.get(name, {}).get(raw) if raw else None
                    if settled and settled != fields[name]:
                        fields[name] = settled
                        fields["sources"][name] = "established"
                        if name == "artist":
                            others = [credit for credit in fields["artists"][1:] if credit.casefold() != settled.casefold()]
                            fields["artists"] = [settled] + others

                if fields["sources"]["artist"] != "tag":
                    logger.debug(
                        "No artist tag on %s: artist from %s, album from %s",
                        file_path,
                        fields["sources"]["artist"],
                        fields["sources"]["album"],
                    )

                pending_batch.append(
                    {
                        "track": {
                            "title": fields["title"],
                            "artist": fields["artist"],
                            "album": fields["album"],
                            "genre": fields["genre"],
                            "raw_title": fields["raw_title"],
                            "raw_artist": fields["raw_artist"],
                            "raw_album": fields["raw_album"],
                            "raw_genre": fields["raw_genre"],
                            "file_path": metadata.get("file_path") or path_text,
                            "duration_seconds": metadata.get("duration_seconds"),
                            "stream_ext": metadata.get("stream_ext"),
                            "file_size": stat.st_size,
                            "file_mtime_ns": stat.st_mtime_ns,
                            "track_number": fields["track_number"],
                            "disc_number": fields["disc_number"],
                            "album_artist": fields["album_artist"] or "",
                            "year": fields["year"],
                            "musicbrainz_recording_id": fields["musicbrainz_recording_id"],
                            "scan_record": json.dumps(record_of(fields), ensure_ascii=False),
                            "scan_version": SCAN_VERSION,
                            "lyrics_checked_at": datetime.utcnow(),
                        },
                        "artists": fields["artists"],
                        "genres": fields["genres"],
                        "lyrics": lyrics_from_file(path_text),
                    }
                )
                known_file_paths.add(path_text)

                if len(pending_batch) >= SCAN_COMMIT_BATCH_SIZE:
                    write_batch()

                if count + len(pending_batch) >= limit:
                    stop_walk = True
                    break

        for root in roots:
            if stop_walk:
                break
            folder: _Folder | None = None
            for file_path in root.rglob("*"):
                try:
                    stat = file_path.stat()
                except OSError:
                    continue

                # A folder's entries arrive together; when the walk moves
                # on, the folder it left is read whole.
                if folder is None or file_path.parent != folder.path:
                    if folder is not None:
                        read_folder(folder)
                        if stop_walk:
                            folder = None
                            break
                    folder = _Folder(file_path.parent)

                if S_ISDIR(stat.st_mode):
                    name = file_path.name
                    if not is_hidden_name(name) and name.lower() not in EXCLUDED_FOLDER_NAMES:
                        folder.subfolders.append(name)
                    continue

                if not S_ISREG(stat.st_mode):
                    continue

                if is_sidecar_name(file_path):
                    sidecars_seen[str(file_path.with_suffix(''))] = stat.st_mtime_ns
                    continue

                if not is_supported_audio_file(file_path):
                    continue

                try:
                    relative_parts = file_path.relative_to(base).parts
                except ValueError:
                    relative_parts = file_path.parts[-1:]
                if is_excluded_path(relative_parts):
                    skipped_excluded += 1
                    continue

                path_text = str(file_path)

                # A filename that is not valid UTF-8 cannot be stored as text;
                # say so once and move on rather than end the scan here nightly.
                try:
                    path_text.encode("utf-8")
                except UnicodeEncodeError:
                    logger.warning("Skipping file (name is not valid UTF-8): %r", file_path)
                    continue

                files_seen += 1
                if files_seen % 100 == 0:
                    report_progress()

                folder.stems.append(file_path.stem)
                folder.sizes[file_path.name] = stat.st_size

                identity = (stat.st_size, stat.st_mtime_ns)

                if path_text in known_file_paths:
                    folder.known.append(path_text)
                    if path_text not in known:
                        continue  # added or matched earlier on this walk
                    track_id, size, mtime_ns = known[path_text]

                    if size is None or mtime_ns is None:
                        # First scan since these were recorded: fill them in.
                        db.query(Track).filter(Track.id == track_id).update(
                            {Track.file_size: stat.st_size, Track.file_mtime_ns: stat.st_mtime_ns},
                            synchronize_session=False,
                        )
                        pending_updates += 1
                        if reread:
                            folder.work.append(("reread", track_id, file_path, stat))
                    elif (size, mtime_ns) != identity:
                        # The file changed under the same name: tags were edited.
                        folder.work.append(("changed", track_id, file_path, stat))
                    elif reread:
                        folder.work.append(("reread", track_id, file_path, stat))
                    elif path_text in misread:
                        folder.work.append(("heal", track_id, file_path, stat))
                    elif path_text in stale:
                        folder.work.append(("top-up", track_id, file_path, stat))
                    elif path_text in unnumbered:
                        _backfill_track_number(db, track_id, file_path)
                        backfilled += 1
                        pending_updates += 1
                    elif path_text in unread_album_artist:
                        _backfill_album_artist(db, track_id, file_path)
                        album_artists_read += 1
                        pending_updates += 1
                    elif path_text in unread_lyrics:
                        _read_lyrics_for(db, track_id, file_path)
                        unread_lyrics.discard(path_text)
                        lyrics_read += 1
                        pending_updates += 1
                    if pending_updates and pending_updates % 200 == 0:
                        db.commit()
                    continue

                # A new path with a known size and mtime whose old path is gone
                # is a move, not a new track: keep the row and its history.
                moved_track_id = None
                for candidate_id in by_identity.get(identity, []):
                    old_path = path_by_id.get(candidate_id)
                    if old_path and old_path not in known_file_paths:
                        continue  # already matched to another new path
                    if old_path and not Path(old_path).exists():
                        moved_track_id = candidate_id
                        break

                if moved_track_id is not None:
                    db.query(Track).filter(Track.id == moved_track_id).update(
                        {Track.file_path: path_text, Track.missing_since: None},
                        synchronize_session=False,
                    )
                    db.commit()
                    known_file_paths.discard(path_by_id.get(moved_track_id))
                    known_file_paths.add(path_text)
                    path_by_id[moved_track_id] = path_text
                    folder.known.append(path_text)
                    moved += 1
                    logger.info("Track %s moved to %s", moved_track_id, file_path)
                    continue

                folder.new.append((file_path, stat))

            if folder is not None and not stop_walk:
                read_folder(folder)

        if pending_batch:
            write_batch()

        # A lyrics file beside a known track, new or newer than the last
        # read: the track's lyrics are read again. Tracks added on this walk
        # read their sidecar at import, and the walk never stats the sidecar
        # twice — the mtime came with the walk.
        sidecars_read = 0
        for stem, sidecar_mtime_ns in sidecars_seen.items():
            hit = lyrics_checked_by_stem.get(stem)
            if hit is None:
                continue
            track_id, checked_ns = hit
            if path_by_id.get(track_id) in unread_lyrics or sidecar_mtime_ns <= checked_ns:
                continue
            _read_lyrics_for(db, track_id, Path(path_by_id.get(track_id) or stem))
            sidecars_read += 1
            pending_updates += 1
        if pending_updates:
            db.commit()

        # What can only be settled with the files seen together: one
        # spelling per name, the artist a record is filed under, two
        # releases under one name, a place for every song, the cover.
        respelled = {"artists": 0, "albums": 0}
        regrouped = 0
        separated = 0
        placed = 0
        covers = 0
        if derived_ids:
            settled_ids = set(derived_ids)
            try:
                # Before the spellings: a name joined here is spelled as
                # the library spells it like any other.
                # ("Hale & Wren" is one act where neither is named apart;
                # "Hale and Wren" is two artists where one of them is.)
                settled_ids |= settle_joined_names(db)["ids"]
            except Exception:  # noqa: BLE001
                db.rollback()
                logger.exception("Could not tell one act's name from two artists after the scan")
            try:
                respelled = adopt_spellings(db, settled_ids)
            except Exception:  # noqa: BLE001
                db.rollback()
                logger.exception("Could not settle spellings after the scan")
            try:
                credit_with_guests(db)
            except Exception:  # noqa: BLE001
                db.rollback()
                logger.exception("Could not credit who the titles say songs are sung with")
            try:
                settle_billing(db, settled_ids)
            except Exception:  # noqa: BLE001
                db.rollback()
                logger.exception("Could not settle who is billed on the songs after the scan")
        if touched_folders:
            try:
                regrouped = infer_album_artists(db, touched_folders)
            except Exception:  # noqa: BLE001
                db.rollback()
                logger.exception("Could not settle album artists after the scan")
            try:
                separated = separate_releases(db, touched_folders, within=str(base_path) if base_path else None)
            except Exception:  # noqa: BLE001
                db.rollback()
                logger.exception("Could not tell releases apart after the scan")
            try:
                placed = settle_places(db, touched_folders)
            except Exception:  # noqa: BLE001
                db.rollback()
                logger.exception("Could not settle track numbers after the scan")
            try:
                # Once every song has the place its files give it: what
                # still shares one is two releases under one name.
                parted_here = separate_releases_in_folders(db, touched_folders)
                separated += parted_here
                if parted_here:
                    # A release parted from the record it lay with has its
                    # own order to settle (a single tagged by its sides).
                    placed += settle_places(db, touched_folders)
            except Exception:  # noqa: BLE001
                db.rollback()
                logger.exception("Could not tell the releases in one folder apart after the scan")
            try:
                covers = fill_album_covers(db, touched_folders)
            except Exception:  # noqa: BLE001
                db.rollback()
                logger.exception("Could not read covers after the scan")

        if lyrics_read or sidecars_read:
            logger.info("Read lyrics for %s tracks, %s from new or changed sidecar files.", lyrics_read, sidecars_read)
        if backfilled:
            logger.info("Numbered %s tracks imported before track numbers were read.", backfilled)
        if healed:
            logger.info("Re-read %s tracks the old tag reader had misread.", healed)
        if topped_up:
            logger.info("Read %s tracks again for what an older reader did not take.", topped_up)
        if reread_count:
            logger.info("Re-read %s tracks from their files.", reread_count)
        if album_artists_read:
            logger.info("Read the album artist of %s tracks imported before it was stored.", album_artists_read)
        if skipped_excluded:
            logger.info("Skipped %s files in recycle, cache or hidden folders.", skipped_excluded)
        if copies_skipped:
            logger.info("Skipped %s files that are copies of a song beside them.", copies_skipped)
        if regrouped or covers or respelled["artists"] or respelled["albums"]:
            logger.info(
                "After the scan: %s tracks filed under their record's artist, %s covers found, "
                "%s artist and %s album spellings settled.",
                regrouped,
                covers,
                respelled["artists"],
                respelled["albums"],
            )
        if separated or placed:
            logger.info(
                "After the scan: %s tracks of a second release under one name told apart, "
                "%s tracks given a place of their own on their record.",
                separated,
                placed,
            )

        report_progress()
        logger.info(
            "Scan complete. Added %s tracks, recognised %s moves, refreshed %s.",
            count,
            moved,
            refreshed,
        )

        if count > 0:
            # Backfill runs for hours on a big import; hand it to the shared
            # background runner instead of blocking the scan caller.
            started = start_musicbrainz_backfill_background()
            logger.info(
                "MusicBrainz backfill %s",
                "started in background" if started else "already running",
            )

        return {
            "added": count,
            "moved": moved,
            "refreshed": refreshed,
            "files_seen": files_seen,
            "healed": healed,
            "topped_up": topped_up,
            "reread": reread_count,
            "copies_skipped": copies_skipped,
            "regrouped": regrouped,
            "separated": separated,
            "placed": placed,
            "covers": covers,
            "respelled": respelled,
        }

    finally:
        db.close()
