"""The names a library keeps from an older build, and putting them back.

Builds before 27 Dec 2026 carried a list of artists and albums to show
under another name than their files give (services/older_readers.py). This
build reads a name as the file gives it. On a library that was imported
by such a build, the names its list had already changed are not undone
behind anyone's back: a row that shows one keeps it, marked "renamed" in
its scan record with what the file says noted beside it
(`scanner.legacy_record`), and files of the same name that arrive later
join it (`library_grouping.adopt_spellings`). An artist's name is kept
where the song is theirs and where the record is: one artist, one name.

This module is how an admin sees those names and puts any of them back.
Put back, a name is the file's again, and nothing renames it a second time.
"""

import json
from collections import defaultdict
from typing import Optional

from sqlalchemy.orm import Session

from app.models.track import Track
from app.models.track_artist import TrackArtist
from app.services.artist_identity import artist_has_tracks, carry_artist_over

FIELDS = ("artist", "album")
# Where each kind of name is held on a row.
_COLUMNS = {"artist": ("artist", "album_artist"), "album": ("album",)}


def _record(track: Track) -> dict:
    try:
        record = json.loads(track.scan_record) if track.scan_record else {}
    except (TypeError, ValueError):
        record = {}
    return record if isinstance(record, dict) else {}


def _same(left, right) -> bool:
    return str(left or "").strip() == str(right or "").strip()


def _kept(track: Track, record: dict) -> list[tuple[str, str, str, str, dict]]:
    """(field, column, shown, as the file gives it, the note) for each name
    the row keeps and still shows."""
    found = []
    for field in FIELDS:
        for column in _COLUMNS[field]:
            entry = record.get(column)
            if not (isinstance(entry, list) and len(entry) > 2 and entry[0] == "renamed" and isinstance(entry[2], dict)):
                continue
            shown = getattr(track, column)
            read = (entry[2].get("was") or [None, None])[1]
            if shown and read and _same(entry[1], shown) and not _same(read, shown):
                found.append((field, column, shown, read, entry[2]))
    return found


def _rows(db: Session):
    return db.query(Track).filter(Track.scan_record.isnot(None), Track.scan_record.like('%"renamed"%'))


def list_kept(db: Session) -> dict:
    """Every name kept, with how many songs show it: artists first, then
    albums, each by name."""
    songs: dict[tuple[str, str, str], set[int]] = defaultdict(set)
    for track in _rows(db).all():
        for field, _, shown, read, _ in _kept(track, _record(track)):
            songs[(field, shown, read)].add(track.id)
    names = [
        {"field": field, "shown": shown, "in_files": read, "tracks": len(ids)}
        for (field, shown, read), ids in sorted(
            songs.items(), key=lambda item: (FIELDS.index(item[0][0]), item[0][1].casefold(), item[0][2].casefold())
        )
    ]
    return {"total": len(names), "tracks": len(set().union(*songs.values())), "names": names}


def put_back(db: Session, names: Optional[list[dict]] = None) -> int:
    """Show these names as their files give them again: the ones listed
    (each `{field, shown, in_files}`), or every one when none is listed.
    Returns how many songs changed."""
    wanted = None
    if names is not None:
        wanted = {(str(name.get("field")), str(name.get("shown")), str(name.get("in_files"))) for name in names}
        if not wanted:
            return 0
    changed = 0
    moved_artists: set[tuple[str, str]] = set()
    for track in _rows(db).all():
        record = _record(track)
        touched = False
        for field, column, shown, read, note in _kept(track, record):
            if wanted is not None and (field, shown, read) not in wanted:
                continue
            source = (note.get("was") or ["tag", None])[0] or "tag"
            setattr(track, column, read)
            record[column] = [source, read]
            if column == "artist":
                credits = [name for name in (note.get("was_artists") or []) if name] or [read]
                db.query(TrackArtist).filter(TrackArtist.track_id == track.id).delete(synchronize_session=False)
                for position, name in enumerate(dict.fromkeys(credits)):
                    db.add(TrackArtist(track_id=track.id, artist_name=name, position=position))
                moved_artists.add((shown, read))
            touched = True
        if touched:
            track.scan_record = json.dumps(record, ensure_ascii=False)
            changed += 1
    db.flush()
    # An artist whose last song went back to its own name hands its picture
    # to that name.
    for shown, read in sorted(moved_artists):
        if not artist_has_tracks(db, shown):
            carry_artist_over(db, shown, read)
    db.commit()
    return changed
