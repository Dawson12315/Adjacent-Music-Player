"""Filling what a file does not say, from MusicBrainz.

Off unless an admin switches it on (Settings, "Fill gaps from MusicBrainz").
Everything else about a track comes from the file: its tags, its name, the
folders above it, the files beside it. This fills only what none of them
gives, and only where MusicBrainz leaves no doubt.

What it may do:

* A folder that is one record (three files or more) and whose album and
  artist are known is looked up by those names. A release is the record
  only if it has as many tracks and every track is as long as the file,
  to within three seconds; where the files have titles, they have to be
  the release's titles too.
* A folder that is a disc as it was ripped and says no more (six files or
  more: "Track 01" to "Track 12") is looked up by its track lengths
  alone, the way a CD player's database finds a disc. Every release that
  fits has to be the same record, or nothing is taken.
* A loose file named "A - B", where nothing says which of the two is the
  artist, is settled if MusicBrainz knows a recording one way round and
  none the other way.
* A file that carries a MusicBrainz recording id and no title or artist
  gets them from that recording.

What it may not do:

* Change anything a tag says, anything a person typed, or anything the
  name or the folders gave: only a field that is empty (no artist, no
  album, no year, no track number), a title that is only a placeholder
  ("Track 01"), or an order that rested on a guess.
* Take a near miss. Names are compared whole; a track that is four
  seconds out, or one a release does not list a length for, ends the
  match.
* Leave no trace. Every field it sets is marked in the row's scan record
  with what was there before and the MusicBrainz page it came from, is
  listed by GET /api/scan/lookups, and can be put back; a field put back
  is never filled again.

What it sends: the album and artist names of the folders it looks up (or,
for a folder with no names, its track lengths), and the two names of a
loose file it is settling. Never a file, a path, or anything about the
people who use the server.

A re-read of the library keeps a filled field for as long as the file
still does not say; the day a tag appears, the tag wins.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import or_

from app.db import SessionLocal
from app.models.track import Track
from app.models.track_artist import TrackArtist
from app.services import maintenance_mode, musicbrainz
from app.services.filename_metadata import VARIOUS_ARTISTS
from app.services.library_grouping import spelling_key
from app.services.track_resolution import is_placeholder_title, meaningful_album, meaningful_artist

logger = logging.getLogger(__name__)

# The fields a lookup may fill, and so the ones listed and put back.
FIELDS = ("title", "artist", "album", "album_artist", "track_number", "disc_number", "year")

# A record looked up by name needs this many files; one looked up by its
# lengths alone, with no name to check against, needs more.
MIN_TRACKS_BY_NAME = 3
MIN_TRACKS_BY_LENGTH = 6
# How far a file's length may be from the release's, in seconds.
TOLERANCE_BY_NAME = 3.0
TOLERANCE_BY_LENGTH = 2.0
# Releases fetched for one folder, at most.
MAX_RELEASES_FETCHED = 3
# A folder that found nothing is asked about again after this long.
RETRY_AFTER = timedelta(days=30)

_VARIOUS_ARTISTS_ID = "89ad4ac3-39f7-470e-963a-56509c546377"
_SOURCES_NEVER_CHANGED = ("tag", "edit", "renamed")


# ------------------------------------------------------------------ comparing


def loose(text) -> str:
    """A name with its case, accents and punctuation set aside."""
    text = unicodedata.normalize("NFKD", str(text or "")).casefold()
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.replace("&", " and ")
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


_BRACKETED = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")


def _core(title) -> str:
    """A title without what stands in brackets after it."""
    return loose(_BRACKETED.sub("", str(title or ""))) or loose(title)


def _same_title(left, right) -> bool:
    if loose(left) == loose(right):
        return True
    a, b = _core(left), _core(right)
    return bool(a) and a == b


def _natural(text: str) -> list:
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", text)]


# --------------------------------------------------------------------- shapes


@dataclass
class Row:
    """A track row, as far as a lookup needs it."""

    id: int
    path: str
    title: Optional[str]
    artist: Optional[str]
    album: Optional[str]
    album_artist: Optional[str]
    track_number: Optional[int]
    disc_number: Optional[int]
    year: Optional[int]
    length: Optional[float]
    record: dict
    recording_id: Optional[str] = None

    def source(self, name: str) -> str:
        entry = self.record.get(name)
        return entry[0] if isinstance(entry, list) and entry else "none"

    def declined(self, name: str) -> bool:
        notes = self.record.get("_lookup")
        return isinstance(notes, dict) and name in (notes.get("declined") or [])


@dataclass
class ListedTrack:
    disc: int
    position: int
    title: str
    artists: list[str]
    length: Optional[float]


@dataclass
class Listing:
    """A release as MusicBrainz lists it."""

    release_id: str
    title: str
    artist: str
    various: bool
    year: Optional[int]
    official: bool
    date: str
    discs: dict[int, list[ListedTrack]] = field(default_factory=dict)


def _credit_names(credits) -> list[str]:
    return [str(credit.get("name") or "").strip() for credit in credits or [] if isinstance(credit, dict) and credit.get("name")]


def _credit_text(credits) -> str:
    return "".join(
        str(credit.get("name") or "") + str(credit.get("joinphrase") or "")
        for credit in credits or []
        if isinstance(credit, dict)
    ).strip()


def _is_various(credits) -> bool:
    for credit in credits or []:
        if not isinstance(credit, dict):
            continue
        if (credit.get("artist") or {}).get("id") == _VARIOUS_ARTISTS_ID or loose(credit.get("name")) == "various artists":
            return True
    return False


def _year(text) -> Optional[int]:
    match = re.match(r"(\d{4})", str(text or ""))
    if not match:
        return None
    year = int(match.group(1))
    return year if 1860 <= year <= datetime.utcnow().year + 1 else None


def listing_of(release: dict) -> Optional[Listing]:
    """A release from MusicBrainz as a Listing; None when it has no tracks."""
    if not isinstance(release, dict) or not release.get("id"):
        return None
    credits = release.get("artist-credit") or []
    group = release.get("release-group") or {}
    listing = Listing(
        release_id=str(release["id"]),
        title=str(release.get("title") or "").strip(),
        artist=_credit_text(credits),
        various=_is_various(credits),
        year=_year(group.get("first-release-date")) or _year(release.get("date")),
        official=str(release.get("status") or "").casefold() == "official",
        date=str(release.get("date") or ""),
    )
    for index, medium in enumerate(release.get("media") or [], start=1):
        if not isinstance(medium, dict):
            continue
        disc = int(medium.get("position") or index)
        tracks = []
        for place, track in enumerate(medium.get("tracks") or [], start=1):
            if not isinstance(track, dict):
                continue
            recording = track.get("recording") or {}
            length = track.get("length") or recording.get("length")
            tracks.append(ListedTrack(
                disc=disc,
                position=int(track.get("position") or place),
                title=str(track.get("title") or recording.get("title") or "").strip(),
                artists=_credit_names(track.get("artist-credit") or recording.get("artist-credit") or credits),
                length=float(length) / 1000.0 if length else None,
            ))
        if tracks:
            listing.discs[disc] = tracks
    return listing if listing.discs and listing.title else None


# ----------------------------------------------------------------- what is open


def gaps(row: Row) -> set[str]:
    """The fields of a row a lookup may fill: empty, or a placeholder, and
    not a tag's, not a person's, not put back once already."""
    def free(name: str) -> bool:
        return row.source(name) not in _SOURCES_NEVER_CHANGED and not row.declined(name)

    found = set()
    if free("title") and is_placeholder_title(row.title):
        found.add("title")
    if free("artist") and not meaningful_artist(row.artist):
        found.add("artist")
    if free("album") and not meaningful_album(row.album):
        found.add("album")
    if free("album_artist") and not row.album_artist:
        found.add("album_artist")
    if free("track_number") and not row.track_number:
        found.add("track_number")
    if free("disc_number") and not row.disc_number:
        found.add("disc_number")
    if free("year") and not row.year:
        found.add("year")
    return found


# Gaps that are worth asking MusicBrainz about. (No album artist and no
# disc number are filled along the way, but most records have neither and
# lack nothing.)
_WORTH_ASKING = {"title", "artist", "album", "track_number", "year"}


def wants_lookup(row: Row) -> bool:
    return bool(gaps(row) & _WORTH_ASKING) or unsettled_order(row)


def unsettled_order(row: Row) -> bool:
    """A name read as "artist - title" on the order of its halves alone."""
    return (
        row.source("artist") == "filename order"
        and row.source("title") not in _SOURCES_NEVER_CHANGED
        and bool(row.title and row.artist)
        and not row.declined("artist")
    )


def _agreed(values: list) -> Optional[str]:
    """The one value all of them share (compared loosely), or None."""
    found = {loose(value) for value in values}
    if len(found) != 1 or "" in found or not values:
        return None
    return Counter(values).most_common(1)[0][0]


# ---------------------------------------------------------------------- fitting


def _pair_by_order(rows: list[Row], tracks: list[ListedTrack]) -> Optional[list[tuple[Row, ListedTrack]]]:
    numbered = [(row.disc_number or 1, row.track_number) for row in rows]
    if all(number for _disc, number in numbered) and len(set(numbered)) == len(rows):
        ordered = [row for _key, row in sorted(zip(numbered, rows), key=lambda pair: pair[0])]
    else:
        ordered = sorted(rows, key=lambda row: _natural(os.path.basename(row.path)))
    return list(zip(ordered, tracks))


def _pair_by_title(rows: list[Row], tracks: list[ListedTrack]) -> Optional[list[tuple[Row, ListedTrack]]]:
    by_title: dict[str, list[ListedTrack]] = defaultdict(list)
    for track in tracks:
        by_title[loose(track.title)].append(track)
    pairs = []
    for row in rows:
        found = by_title.get(loose(row.title)) if row.title else None
        if not found or len(found) != 1:
            return None
        pairs.append((row, found[0]))
    if len({id(track) for _row, track in pairs}) != len(pairs):
        return None
    return pairs


def _fits(pairs: list[tuple[Row, ListedTrack]], tolerance: float) -> bool:
    """Every file as long as its track, and every title a file has the
    title the release gives that track."""
    titled = agreeing = 0
    for row, track in pairs:
        if not row.length or track.length is None or abs(row.length - track.length) > tolerance:
            return False
        if not is_placeholder_title(row.title):
            titled += 1
            agreeing += _same_title(row.title, track.title)
    return agreeing == titled if titled < 5 else agreeing >= titled * 0.8


def fit(rows: list[Row], listing: Listing, tolerance: float) -> Optional[list[tuple[Row, ListedTrack]]]:
    """The folder's files paired with the release's tracks, if the folder
    is this release (one of its discs, or all of them); None if it is not."""
    count = len(rows)
    candidates = [tracks for _disc, tracks in sorted(listing.discs.items()) if len(tracks) == count]
    whole = [track for _disc, tracks in sorted(listing.discs.items()) for track in tracks]
    if len(listing.discs) > 1 and len(whole) == count:
        candidates.append(whole)
    for tracks in candidates:
        for pairing in (_pair_by_order, _pair_by_title):
            pairs = pairing(rows, tracks)
            if pairs and _fits(pairs, tolerance):
                return pairs
    return None


def _looks_like_a_disc(rows: list[Row]) -> bool:
    """Files that are one disc as it was ripped: none of them named, or
    numbered one to the last with none missing."""
    if all(is_placeholder_title(row.title) for row in rows):
        return True
    numbers = sorted(row.track_number or 0 for row in rows)
    return numbers == list(range(1, len(rows) + 1)) and not _agreed([meaningful_album(row.album) or "" for row in rows])


def _values(row: Row, track: ListedTrack, listing: Listing) -> dict:
    """What the release says of one file, field by field."""
    values: dict = {
        "title": track.title or None,
        "album": listing.title or None,
        "album_artist": VARIOUS_ARTISTS if listing.various else (listing.artist or None),
        "track_number": track.position or None,
        "year": listing.year,
    }
    if track.artists:
        values["artist"] = track.artists[0]
        values["artists"] = list(track.artists)
    if len(listing.discs) > 1:
        values["disc_number"] = track.disc
    return values


def _order(listing: Listing) -> tuple:
    return (not listing.official, listing.date or "9999", listing.release_id)


# ---------------------------------------------------------------------- deciding


def propose_for_folder(rows: list[Row]) -> tuple[dict[int, dict], Optional[str]]:
    """What a release would fill in for a folder's files, and where it came
    from: ({track id: {field: value}}, "release/<id>"), or ({}, None)."""
    wanted = {row.id: gaps(row) for row in rows}
    if not any(wanted[row.id] & _WORTH_ASKING for row in rows):
        return {}, None
    count = len(rows)
    album = _agreed([meaningful_album(row.album) or "" for row in rows])
    artists = [meaningful_artist(row.album_artist) or meaningful_artist(row.artist) or "" for row in rows]
    artist = _agreed(artists)
    if artist and loose(artist) == loose(VARIOUS_ARTISTS):
        artist = None
    known_artists = {loose(name) for name in artists if name}

    fits: list[tuple[Listing, list[tuple[Row, ListedTrack]]]] = []
    if album and count >= MIN_TRACKS_BY_NAME:
        found = []
        for release in musicbrainz.search_releases(album, artist, count):
            if loose(release.get("title")) != loose(album):
                continue
            credits = release.get("artist-credit") or []
            if artist and not _is_various(credits) and loose(artist) not in ({loose(name) for name in _credit_names(credits)} | {loose(_credit_text(credits))}):
                continue
            counts = {int(medium.get("track-count") or 0) for medium in release.get("media") or [] if isinstance(medium, dict)}
            if count not in counts | {int(release.get("track-count") or 0)}:
                continue
            found.append(release)
        if not artist and len(found) > MAX_RELEASES_FETCHED:
            # Too many records of that name to tell apart with no artist.
            found = []
        found.sort(key=lambda release: (str(release.get("status") or "").casefold() != "official", str(release.get("date") or "9999")))
        for release in found[:MAX_RELEASES_FETCHED]:
            listing = listing_of(musicbrainz.release_with_tracks(str(release.get("id"))) or {})
            pairs = fit(rows, listing, TOLERANCE_BY_NAME) if listing else None
            if pairs:
                fits.append((listing, pairs))
                break
    if not fits and _looks_like_a_disc(rows) and count >= MIN_TRACKS_BY_LENGTH and all(row.length for row in rows):
        # Nothing by name (or no name to ask by): a disc is also known by
        # how long its tracks are.
        ordered = [row for row, _track in _pair_by_order(rows, [None] * count)]
        for release in musicbrainz.releases_by_lengths([row.length for row in ordered]):
            listing = listing_of(release)
            pairs = fit(rows, listing, TOLERANCE_BY_LENGTH) if listing else None
            if not pairs:
                continue
            # With no name to go by, an artist the files do have must be
            # the release's.
            credited = {loose(name) for _row, track in pairs for name in track.artists} | {loose(listing.artist)}
            if known_artists and not listing.various and not known_artists & credited:
                continue
            fits.append((listing, pairs))
        # A record these files are the whole of comes before a set that
        # has it as one of its discs (a box of five albums is not what
        # this folder is).
        whole = [found for found in fits if len(found[0].discs) == 1]
        if whole:
            fits = whole
        # What fits has to be one artist's. (A field the releases that are
        # left do not agree on, the record's name included, is left alone
        # further down.)
        if len({loose(listing.artist) for listing, _pairs in fits}) > 1:
            return {}, None
    if not fits:
        return {}, None

    fits.sort(key=lambda found: _order(found[0]))
    best, pairs = fits[0]
    others = [{row.id: _values(row, track, listing) for row, track in other} for listing, other in fits[1:]]
    proposals: dict[int, dict] = {}
    for row, track in pairs:
        values = _values(row, track, best)
        chosen = {}
        for name in wanted[row.id]:
            value = values.get(name)
            if value in (None, ""):
                continue
            if any(loose(other.get(row.id, {}).get(name)) != loose(value) for other in others):
                continue  # the releases that fit do not agree on this one
            chosen[name] = value
        if "artist" in chosen:
            chosen["artists"] = values.get("artists") or [chosen["artist"]]
        # An album artist who is the song's own artist says nothing new.
        if loose(chosen.get("album_artist")) == loose(chosen.get("artist") or row.artist):
            chosen.pop("album_artist", None)
        if chosen:
            proposals[row.id] = chosen
    return proposals, f"release/{best.release_id}"


def _exact(recording: dict, title: str, artist: str) -> bool:
    credits = recording.get("artist-credit") or []
    names = {loose(name) for name in _credit_names(credits)} | {loose(_credit_text(credits))}
    return loose(recording.get("title")) == loose(title) and loose(artist) in names


def settle_order(row: Row) -> tuple[Optional[dict], Optional[str], bool]:
    """For a name whose halves could be either way round: (what to change,
    where it came from, whether the present reading was confirmed)."""
    as_read = [found for found in musicbrainz.search_recordings(row.title, row.artist) if _exact(found, row.title, row.artist)]
    turned = [found for found in musicbrainz.search_recordings(row.artist, row.title) if _exact(found, row.artist, row.title)]
    if turned and not as_read:
        recording = turned[0]
        names = _credit_names(recording.get("artist-credit")) or [row.title]
        return {"title": str(recording.get("title") or row.artist), "artist": names[0], "artists": names}, f"recording/{recording.get('id')}", False
    return None, None, bool(as_read and not turned)


def from_recording_id(row: Row) -> tuple[Optional[dict], Optional[str]]:
    """Title and artist for a file that carries a recording id and lacks them."""
    wanted = gaps(row) & {"title", "artist"}
    if not wanted or not row.recording_id:
        return None, None
    recording = musicbrainz.recording_by_id(row.recording_id)
    if not recording:
        return None, None
    names = _credit_names(recording.get("artist-credit"))
    chosen: dict = {}
    if "title" in wanted and recording.get("title"):
        chosen["title"] = str(recording["title"])
    if "artist" in wanted and names:
        chosen["artist"], chosen["artists"] = names[0], names
    return (chosen or None), f"recording/{row.recording_id}"


# ---------------------------------------------------------------------- the rows


def _record(track: Track) -> dict:
    try:
        record = json.loads(track.scan_record) if track.scan_record else {}
    except (TypeError, ValueError):
        record = {}
    return record if isinstance(record, dict) else {}


def row_of(track: Track) -> Row:
    return Row(
        id=track.id,
        path=track.file_path,
        title=track.title,
        artist=track.artist,
        album=track.album,
        album_artist=track.album_artist,
        track_number=track.track_number,
        disc_number=track.disc_number,
        year=track.year,
        length=track.duration_seconds,
        record=_record(track),
        recording_id=track.musicbrainz_recording_id,
    )


def _same(left, right) -> bool:
    return (left if left not in ("", None) else None) == (right if right not in ("", None) else None)


def _credited(db, track_id: int) -> list[str]:
    return [
        name
        for (name,) in db.query(TrackArtist.artist_name)
        .filter(TrackArtist.track_id == track_id)
        .order_by(TrackArtist.position.asc(), TrackArtist.id.asc())
        .all()
    ]


def _set_credits(db, track_id: int, names: list[str]) -> None:
    db.query(TrackArtist).filter(TrackArtist.track_id == track_id).delete(synchronize_session=False)
    seen = set()
    for name in names:
        if name and name not in seen:
            db.add(TrackArtist(track_id=track_id, artist_name=name, position=len(seen)))
            seen.add(name)


class Spellings:
    """The spellings the library already uses, so that a name MusicBrainz
    writes a little differently joins the artist that is there."""

    def __init__(self, db):
        self._artists: dict[str, Counter] = defaultdict(Counter)
        self._albums: dict[str, Counter] = defaultdict(Counter)
        for (name,) in db.query(TrackArtist.artist_name).all():
            if name:
                self._artists[spelling_key(name)][name] += 1
        for name, album in db.query(Track.album_artist, Track.album).filter(Track.missing_since.is_(None)).all():
            if name:
                self._artists[spelling_key(name)][name] += 1
            if album:
                self._albums[spelling_key(album)][album] += 1

    def artist(self, name: str) -> str:
        known = self._artists.get(spelling_key(name))
        return known.most_common(1)[0][0] if known else name

    def album(self, name: str) -> str:
        known = self._albums.get(spelling_key(name))
        return known.most_common(1)[0][0] if known else name

    def learn(self, values: dict) -> None:
        for name in values.get("artists") or []:
            self._artists[spelling_key(name)][name] += 1
        if values.get("album"):
            self._albums[spelling_key(values["album"])][values["album"]] += 1


def apply_values(db, track: Track, values: dict, came_from: str, spellings: Optional[Spellings] = None) -> list[str]:
    """Set what a lookup found on a row, noting each field in its scan
    record. Returns the fields that were set. A field is left alone if a
    tag or a person set it, or if it no longer holds what the scanner put
    there."""
    record = _record(track)
    values = dict(values)
    if spellings is not None:
        if values.get("artist"):
            values["artist"] = spellings.artist(values["artist"])
        if values.get("artists"):
            values["artists"] = [spellings.artist(name) for name in values["artists"]]
        if values.get("album_artist") and values["album_artist"] != VARIOUS_ARTISTS:
            values["album_artist"] = spellings.artist(values["album_artist"])
        if values.get("album"):
            values["album"] = spellings.album(values["album"])
    done = []
    stamp = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
    for name in FIELDS:
        if name not in values or values[name] in (None, ""):
            continue
        entry = record.get(name) if isinstance(record.get(name), list) and record.get(name) else ["none", None]
        current = getattr(track, name)
        if entry[0] in _SOURCES_NEVER_CHANGED or not _same(entry[1], current) or _same(current, values[name]):
            continue
        note = {"was": [entry[0], current], "from": came_from, "at": stamp}
        if name == "artist":
            note["was_artists"] = _credited(db, track.id)
            _set_credits(db, track.id, values.get("artists") or [values[name]])
        setattr(track, name, values[name])
        record[name] = ["lookup", values[name], note]
        done.append(name)
    if done:
        track.scan_record = json.dumps(record, ensure_ascii=False)
        if spellings is not None:
            spellings.learn(values)
    return done


def _filled(record: dict) -> list[tuple[str, object, dict]]:
    found = []
    for name in FIELDS:
        entry = record.get(name)
        if isinstance(entry, list) and len(entry) >= 3 and entry[0] == "lookup" and isinstance(entry[2], dict):
            found.append((name, entry[1], entry[2]))
    return found


def _filled_tracks(db):
    return db.query(Track).filter(Track.scan_record.isnot(None), Track.scan_record.like('%"lookup"%'))


def list_changes(db, limit: int = 100, offset: int = 0) -> dict:
    """The files a lookup filled something in for, and what."""
    items = []
    for track in _filled_tracks(db).order_by(Track.album.asc(), Track.disc_number.asc(), Track.track_number.asc(), Track.id.asc()).all():
        changes = [
            {"field": name, "was": (note.get("was") or [None, None])[1], "now": value, "from": note.get("from"), "at": note.get("at")}
            for name, value, note in _filled(_record(track))
            if _same(getattr(track, name), value)
        ]
        if changes:
            items.append({
                "track_id": track.id,
                # The folder and the name: a ripped disc's files are all
                # called "Track 01".
                "file": "/".join(os.path.normpath(track.file_path).split(os.sep)[-2:]),
                "title": track.title,
                "artist": track.artist,
                "album": track.album,
                "changes": changes,
            })
    return {"total": len(items), "changes": items[offset:offset + max(limit, 0)]}


def undo(db, track_ids: Optional[list[int]] = None) -> int:
    """Put back what lookups filled in: for these tracks, or for all of
    them. A field put back is not filled again. Returns the tracks changed."""
    query = _filled_tracks(db)
    if track_ids is not None:
        if not track_ids:
            return 0
        query = query.filter(Track.id.in_(list(track_ids)))
    undone = 0
    for track in query.all():
        record = _record(track)
        filled = _filled(record)
        if not filled:
            continue
        notes = record.get("_lookup") if isinstance(record.get("_lookup"), dict) else {}
        declined = list(notes.get("declined") or [])
        for name, value, note in filled:
            was_source, was_value = (note.get("was") or ["none", None])[:2]
            if _same(getattr(track, name), value):
                setattr(track, name, was_value if name != "title" else (was_value or track.title))
                record[name] = [was_source, was_value]
                if name == "artist":
                    _set_credits(db, track.id, list(note.get("was_artists") or ([was_value] if was_value else [])))
            else:
                # Changed by hand since: it stays, as that person's.
                record[name] = ["edit", None]
            if name not in declined:
                declined.append(name)
        record["_lookup"] = {**notes, "declined": declined}
        track.scan_record = json.dumps(record, ensure_ascii=False)
        undone += 1
    db.commit()
    return undone


# ----------------------------------------------------------------------- the job


_state_lock = threading.Lock()
_state: dict = {
    "running": False,
    "started_at": None,
    "finished_at": None,
    "folders": 0,
    "folders_done": 0,
    "tracks_filled": 0,
    "fields_filled": 0,
    "last_result": None,
}
_stop = threading.Event()
_thread: Optional[threading.Thread] = None


def status() -> dict:
    with _state_lock:
        return dict(_state)


def _update(**changes) -> None:
    with _state_lock:
        _state.update(changes)


def is_running() -> bool:
    return _thread is not None and _thread.is_alive()


def stop() -> bool:
    _stop.set()
    return is_running()


def _folders_to_ask(db) -> list[str]:
    """Folders with a file that lacks something and has not been asked
    about lately."""
    before = datetime.utcnow() - RETRY_AFTER
    wanted: dict[str, None] = {}
    query = (
        db.query(Track)
        .filter(
            Track.missing_since.is_(None),
            Track.scan_record.isnot(None),
            or_(Track.lookup_checked_at.is_(None), Track.lookup_checked_at < before),
        )
        .order_by(Track.file_path.asc())
    )
    for track in query.yield_per(500):
        if wants_lookup(row_of(track)):
            wanted[os.path.dirname(track.file_path)] = None
    return list(wanted)


def _tracks_in(db, folder: str) -> list[Track]:
    prefix = folder.rstrip("/\\") + os.sep
    found = (
        db.query(Track)
        .filter(Track.missing_since.is_(None), Track.file_path.startswith(prefix, autoescape=True))
        .order_by(Track.file_path.asc())
        .all()
    )
    return [track for track in found if os.path.dirname(track.file_path) == folder]


def look_up_folder(db, folder: str, spellings: Optional[Spellings] = None) -> dict:
    """Ask about one folder and fill in what comes back."""
    tracks = _tracks_in(db, folder)
    by_id = {track.id: track for track in tracks}
    rows = [row_of(track) for track in tracks if track.scan_record]
    filled_tracks = filled_fields = 0

    proposals, came_from = propose_for_folder(rows) if len(rows) == len(tracks) else ({}, None)
    for track_id, values in proposals.items():
        done = apply_values(db, by_id[track_id], values, came_from, spellings)
        filled_tracks += bool(done)
        filled_fields += len(done)

    for row in rows:
        if row.id in proposals:
            continue
        values = came_from = None
        if unsettled_order(row):
            values, came_from, confirmed = settle_order(row)
            if confirmed:
                # Known this way round: the reading stands, as a settled one.
                track = by_id[row.id]
                record = _record(track)
                record["artist"] = ["filename", track.artist]
                track.scan_record = json.dumps(record, ensure_ascii=False)
        if not values:
            values, came_from = from_recording_id(row)
        if values:
            done = apply_values(db, by_id[row.id], values, came_from, spellings)
            filled_tracks += bool(done)
            filled_fields += len(done)

    now = datetime.utcnow()
    for track in tracks:
        track.lookup_checked_at = now
    db.commit()
    return {"tracks_filled": filled_tracks, "fields_filled": filled_fields}


def run(max_folders: Optional[int] = None) -> dict:
    """Go over every folder that lacks something. Stops when asked to, when
    a scan starts (the scan starts it again when it ends), while the
    database is being moved, or when MusicBrainz stops answering (a folder
    it gave no answer for is asked about again next time)."""
    from app.services.scan_runner import is_scan_running

    _stop.clear()
    db = SessionLocal()
    totals = {"folders": 0, "tracks_filled": 0, "fields_filled": 0}
    result = "completed"
    unanswered = 0
    try:
        folders = _folders_to_ask(db)
        if max_folders is not None:
            folders = folders[:max_folders]
        _update(folders=len(folders), folders_done=0, tracks_filled=0, fields_filled=0)
        spellings = Spellings(db) if folders else None
        for folder in folders:
            if _stop.is_set():
                result = "stopped"
                break
            if maintenance_mode.writes_paused() or is_scan_running():
                result = "paused"
                break
            try:
                found = look_up_folder(db, folder, spellings)
                unanswered = 0
            except musicbrainz.Unavailable as error:
                # Not an answer: the folder is left as not yet asked about,
                # and after three in a row the job gives up until next time.
                db.rollback()
                unanswered += 1
                logger.info("MusicBrainz did not answer (%s)", error)
                if unanswered >= 3:
                    result = "unavailable"
                    break
                continue
            except Exception:  # noqa: BLE001 - one folder's trouble is not the library's
                db.rollback()
                logger.warning("Lookup failed for a folder; moving on", exc_info=True)
                found = {"tracks_filled": 0, "fields_filled": 0}
            totals["folders"] += 1
            totals["tracks_filled"] += found["tracks_filled"]
            totals["fields_filled"] += found["fields_filled"]
            _update(folders_done=totals["folders"], tracks_filled=totals["tracks_filled"], fields_filled=totals["fields_filled"])
    finally:
        db.close()
    if totals["tracks_filled"]:
        try:
            from app.services.recommendations.rec_cache import invalidate_library_caches

            invalidate_library_caches()
        except Exception:  # noqa: BLE001
            logger.debug("Could not clear the library caches after lookups", exc_info=True)
    logger.info("MusicBrainz lookups %s: %s folders, %s tracks filled", result, totals["folders"], totals["tracks_filled"])
    return {**totals, "result": result}


def _run_in_thread() -> None:
    try:
        outcome = run()
        _update(last_result=outcome["result"])
    except Exception:  # noqa: BLE001
        logger.exception("MusicBrainz lookups failed")
        _update(last_result="error")
    finally:
        _update(running=False, finished_at=time.time())


def start_background() -> dict:
    """Start the job if it is not running. Says whether it started."""
    global _thread

    with _state_lock:
        if _thread is not None and _thread.is_alive():
            return {"started": False, "reason": "already_running"}
        _state.update(running=True, started_at=time.time(), finished_at=None, last_result=None)
        _thread = threading.Thread(target=_run_in_thread, name="metadata-lookups", daemon=True)
        _thread.start()
    return {"started": True, "reason": "started"}


def start_after_scan() -> bool:
    """Called when a scan ends: run the lookups if the admin switched them on."""
    from app.models.app_setting import AppSetting

    db = SessionLocal()
    try:
        settings = db.query(AppSetting).first()
        enabled = bool(settings and settings.lookup_enabled)
    finally:
        db.close()
    return bool(enabled and start_background()["started"])
