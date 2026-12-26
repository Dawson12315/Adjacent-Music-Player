"""What a scan settles once the files are read: which record a track
belongs to, how its artist is spelled, and what its cover is.

A file is read alone, but a record is only visible when its files are seen
together. Three passes run after a scan, over the folders it touched:

* **Spelling.** "the beatles", "THE BEATLES" and "Beatles, The" are one
  artist; "abbey road" and "Abbey Road" one album. A newly read track takes
  the spelling the library already uses (or, on a first import, the one most
  of its files use). Rows that were already there are never renamed.

* **The record's artist.** A compilation whose files carry no album-artist
  tag used to be one album per performer. Where a folder holds one album
  and its tracks are by three or more artists, the record is filed under
  "Various Artists"; where one artist has most of the tracks (a score with
  one guest), under that artist. Only ever written where the file gave no
  album artist of its own.

* **Covers.** See `library_covers`.
"""

import json
import logging
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.models.track import Track
from app.models.track_artist import TrackArtist
from app.services.filename_metadata import VARIOUS_ARTISTS, is_disc_folder
from app.services.library_covers import album_has_cover, cover_for_files, store_album_cover
from app.services.track_responses import record_artist

logger = logging.getLogger(__name__)

# Stays under SQLite's bound-parameter ceiling.
_IN_CHUNK_SIZE = 500
# Above this many folders one query for the whole table is cheaper than a
# prefix search per folder.
_WHOLE_TABLE_ABOVE = 20


def spelling_key(name: Optional[str]) -> str:
    """What two spellings of one name share: no capitals, accents,
    apostrophes or punctuation, "&" read as "and". A name that is nothing
    but symbols or digits ("+", "1989", "!!!") is only ever itself."""
    if not name:
        return ""
    text = unicodedata.normalize("NFKD", name)
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.casefold().replace("&", " and ")
    text = re.sub(r"[’'`´]", "", text)
    folded = " ".join(re.sub(r"[^\w]+", " ", text).split())
    if len(folded) < 2 or not any(char.isalpha() for char in folded):
        return " ".join(name.casefold().split())
    return folded


def album_folder_of(file_path: str) -> str:
    """The folder a file's record lives in: its own, or the one above when
    it sits in a disc folder."""
    folder = Path(file_path).parent
    for _ in range(2):
        if folder.name and is_disc_folder(folder.name):
            folder = folder.parent
        else:
            break
    return str(folder)


def _spelling_quality(name: str) -> tuple:
    """Between spellings equally common: mixed case over all capitals or
    none, then the one with its accents, then the longer (the one with its
    punctuation)."""
    letters = [char for char in name if char.isalpha()]
    mixed = any(char.isupper() for char in letters) and any(char.islower() for char in letters)
    accented = any(ord(char) > 127 for char in name)
    return (mixed, accented, len(name), name)


def _patch_record(track: Track, **entries) -> None:
    """Note in the row's scan record what a pass set, so a later re-read
    knows the value is the scanner's and not a person's."""
    try:
        record = json.loads(track.scan_record) if track.scan_record else {}
    except (TypeError, ValueError):
        record = {}
    if not isinstance(record, dict):
        record = {}
    for field, (source, value) in entries.items():
        was = record.get(field)
        if source == "spelling" and isinstance(was, list) and len(was) > 2 and was[0] == "lookup":
            # A name MusicBrainz filled in, respelled the library's way:
            # still the lookup's, and still listed and put back as one.
            record[field] = ["lookup", value, was[2]]
        else:
            record[field] = [source, value]
    track.scan_record = json.dumps(record, ensure_ascii=False)


def _chunks(values: list, size: int = _IN_CHUNK_SIZE) -> Iterable[list]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


# --- spelling -----------------------------------------------------------------


def adopt_spellings(db: Session, track_ids: Iterable[int]) -> dict:
    """Give the tracks read on this scan the spellings the library uses.

    `track_ids` are the rows whose names this scan derived (new files, and
    rows it re-read). Among several spellings of one name, the one the
    library's other rows use most wins; when there are no other rows, the
    one most of these use. Only rows in `track_ids` are ever changed.
    """
    ids = sorted(set(track_ids))
    if not ids:
        return {"artists": 0, "albums": 0}
    fresh = set(ids)

    # Every spelling of every credited name, with how many tracks outside
    # this scan use it and how many in all.
    established: dict[str, Counter] = defaultdict(Counter)
    total: dict[str, Counter] = defaultdict(Counter)
    for track_id, name in db.query(TrackArtist.track_id, TrackArtist.artist_name).all():
        if not name:
            continue
        key = spelling_key(name)
        total[key][name] += 1
        if track_id not in fresh:
            established[key][name] += 1

    def canonical(key: str) -> Optional[str]:
        spellings = total.get(key)
        if not spellings or len(spellings) < 2:
            return None
        known = established.get(key) or Counter()
        return max(spellings, key=lambda name: (known[name], spellings[name], _spelling_quality(name)))

    renamed_artists = 0
    renamed_albums = 0

    tracks: dict[int, Track] = {}
    for chunk in _chunks(ids):
        for track in db.query(Track).filter(Track.id.in_(chunk)).all():
            tracks[track.id] = track

    credits_by_track: dict[int, list[TrackArtist]] = defaultdict(list)
    for chunk in _chunks(ids):
        for credit in db.query(TrackArtist).filter(TrackArtist.track_id.in_(chunk)).all():
            credits_by_track[credit.track_id].append(credit)

    for track_id, track in tracks.items():
        credits = credits_by_track.get(track_id, [])
        present = {credit.artist_name for credit in credits}
        for credit in credits:
            better = canonical(spelling_key(credit.artist_name))
            if not better or better == credit.artist_name or better in present:
                continue
            present.discard(credit.artist_name)
            present.add(better)
            credit.artist_name = better
            renamed_artists += 1
        if track.artist:
            better = canonical(spelling_key(track.artist))
            if better and better != track.artist:
                track.artist = better
                _patch_record(track, artist=("spelling", better))
        if track.album_artist:
            better = canonical(spelling_key(track.album_artist))
            if better and better != track.album_artist:
                track.album_artist = better
                _patch_record(track, album_artist=("spelling", better))
    db.flush()

    # Albums, per record artist: "abbey road" joins "Abbey Road" only under
    # the same artist.
    album_established: dict[tuple[str, str], Counter] = defaultdict(Counter)
    album_total: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for track_id, album, artist, album_artist in db.query(
        Track.id, Track.album, Track.artist, Track.album_artist
    ).filter(Track.album.isnot(None)).all():
        if not album:
            continue
        key = (spelling_key(album_artist or artist), spelling_key(album))
        album_total[key][album] += 1
        if track_id not in fresh:
            album_established[key][album] += 1

    for track in tracks.values():
        if not track.album:
            continue
        key = (spelling_key(record_artist(track)), spelling_key(track.album))
        spellings = album_total.get(key)
        if not spellings or len(spellings) < 2:
            continue
        known = album_established.get(key) or Counter()
        better = max(spellings, key=lambda name: (known[name], spellings[name], _spelling_quality(name)))
        if better != track.album:
            track.album = better
            _patch_record(track, album=("spelling", better))
            renamed_albums += 1

    db.commit()
    return {"artists": renamed_artists, "albums": renamed_albums}


# --- the record's artist ------------------------------------------------------


def _rows_by_album_folder(db: Session, folders: set[str]) -> dict[str, list[Track]]:
    """Every track row of each named album folder (its disc folders too)."""
    by_folder: dict[str, list[Track]] = defaultdict(list)
    if not folders:
        return by_folder
    if len(folders) > _WHOLE_TABLE_ABOVE:
        candidates = db.query(Track).all()
    else:
        candidates = []
        seen: set[int] = set()
        for folder in folders:
            prefix = folder.rstrip("/\\")
            for separator in ("/", "\\"):
                for track in db.query(Track).filter(
                    Track.file_path.startswith(prefix + separator, autoescape=True)
                ).all():
                    if track.id not in seen:
                        seen.add(track.id)
                        candidates.append(track)
    for track in candidates:
        folder = album_folder_of(track.file_path)
        if folder in folders:
            by_folder[folder].append(track)
    return by_folder


def _set_by_grouping(track: Track) -> bool:
    """Whether the row's album artist is one this pass gave it earlier."""
    if not track.album_artist or not track.scan_record:
        return False
    try:
        entry = json.loads(track.scan_record).get("album_artist")
    except (TypeError, ValueError, AttributeError):
        return False
    return isinstance(entry, list) and bool(entry) and entry[0] == "group"


def infer_album_artists(db: Session, folders: Iterable[str]) -> int:
    """File the records in these folders under one artist where their files
    did not say which. Returns how many rows' album artist changed.

    What an earlier run of this pass decided is decided again from the
    folder as it stands, so a record that has since gained a file with an
    album-artist tag, or a folder that has since filled with other things,
    comes out as it would on a first import; and a run that changes nothing
    counts nothing.
    """
    wanted = {folder for folder in folders if folder}
    changed = 0
    for folder, rows in _rows_by_album_folder(db, wanted).items():
        groups: dict[str, list[Track]] = defaultdict(list)
        for track in rows:
            if track.album:
                groups[spelling_key(track.album)].append(track)

        for group in groups.values():
            inferred = {track.id for track in group if _set_by_grouping(track)}
            undecided = [track for track in group if not track.album_artist or track.id in inferred]
            if not undecided:
                continue

            decided = _album_artists_for(group, len(rows), inferred)
            for track in undecided:
                value = decided.get(track.id, "")
                if (track.album_artist or "") == value:
                    continue
                track.album_artist = value
                _patch_record(track, album_artist=("group", value) if value else ("none", ""))
                changed += 1
    db.commit()
    return changed


def _album_artists_for(group: list[Track], files_in_folder: int, inferred: set[int]) -> dict[int, str]:
    """track id -> the album artist one record's rows should be filed
    under, for the rows that need one. Empty when nothing can be said."""
    # Decide only where the folder is this record's own, and its files are
    # one record.
    if len(group) < 2 or len(group) * 2 < files_in_folder:
        return {}
    by_artist: dict[str, Counter] = defaultdict(Counter)
    numbers: dict[tuple[int, int], set[str]] = defaultdict(set)
    for track in group:
        key = spelling_key(track.artist)
        if key:
            by_artist[key][track.artist] += 1
        if track.track_number:
            numbers[(track.disc_number or 1, track.track_number)].add(key)
    if any(len(claimed) > 1 for claimed in numbers.values()):
        # Two artists both have a track 1: two records of one title thrown
        # into one folder, not a compilation.
        return {}

    stated = Counter(
        track.album_artist for track in group if track.album_artist and track.id not in inferred
    )
    if stated:
        # Some of the record's files name its artist: the rest of the same
        # record are filed with them.
        if len({spelling_key(name) for name in stated}) != 1:
            return {}
        value = stated.most_common(1)[0][0]
        return {
            track.id: value
            for track in group
            # A row by that artist already files there by its own name.
            if spelling_key(track.artist) != spelling_key(value)
        }

    # Nothing says whose record this is.
    if len(by_artist) < 2:
        return {}
    counts = {key: sum(spellings.values()) for key, spellings in by_artist.items()}
    top_key = max(counts, key=lambda key: counts[key])
    if counts[top_key] * 2 > len(group):
        # One artist has most of it: a score or an album with a guest-led
        # track. The others are filed with it.
        value = by_artist[top_key].most_common(1)[0][0]
        return {track.id: value for track in group if spelling_key(track.artist) != top_key}
    if len(by_artist) >= 3 and len(group) >= 3:
        return {track.id: VARIOUS_ARTISTS for track in group}
    return {}


# --- covers ---------------------------------------------------------------------


def fill_album_covers(db: Session, folders: Iterable[str], limit: int = 5000) -> int:
    """Give the records in these folders the cover their files or folder
    carry, where they have none. Returns how many covers were kept."""
    wanted = {folder for folder in folders if folder}
    kept = 0
    done: set[tuple[str, str]] = set()
    for folder, rows in _rows_by_album_folder(db, wanted).items():
        groups: dict[tuple[str, str], list[Track]] = defaultdict(list)
        for track in rows:
            if track.album:
                groups[(track.album, record_artist(track) or "")].append(track)

        for (album, artist), group in groups.items():
            identity = (" ".join(album.casefold().split()), " ".join(artist.casefold().split()))
            if identity in done:
                continue
            done.add(identity)
            if album_has_cover(db, album, artist or None):
                continue
            ordered = sorted(group, key=lambda track: (track.disc_number or 1, track.track_number or 0, track.id))
            # A folder's picture is this record's only when the folder is
            # (mostly) this record: not cover.jpg in a folder of downloads.
            folder_paths: list[Path] = []
            if len(group) * 2 >= len(rows):
                for track in ordered:
                    own = Path(track.file_path).parent
                    for candidate in (own, Path(folder)):
                        if candidate not in folder_paths:
                            folder_paths.append(candidate)
            data = cover_for_files([track.file_path for track in ordered[:2]], folder_paths[:4])
            if data and store_album_cover(db, album, artist or None, data):
                kept += 1
                if kept >= limit:
                    db.commit()
                    return kept
    db.commit()
    return kept
