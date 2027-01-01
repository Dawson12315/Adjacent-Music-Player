"""What a scan settles once the files are read: which record a track
belongs to, how its artist is spelled, and what its cover is.

A file is read alone, but a record is only visible when its files are seen
together. Three passes run after a scan, over the folders it touched:

* **Spelling.** "the beatles", "THE BEATLES" and "Beatles, The" are one
  artist; "abbey road" and "Abbey Road" one album. A newly read track takes
  the spelling the library already uses (or, on a first import, the one most
  of its files use). Rows that were already there are never renamed. For
  an artist the comparison is looser than for an album (`artist_key`), and
  a leading "The" joins two spellings only where the library shows they
  are one artist (`artist_keys`).

* **The record's artist.** A compilation whose files carry no album-artist
  tag used to be one album per performer. Where a folder holds one album
  and its tracks are by three or more artists, the record is filed under
  "Various Artists"; where one artist has most of the tracks (a score with
  one guest), under that artist. Only ever written where the file gave no
  album artist of its own, with one exception: a record whose songs are
  all by one artist is that artist's, whatever a "Various Artists" tag or
  a compilation flag on its files says.

* **Releases.** An album is known by its title and its artist, so two
  releases that share both (a single filed beside the album it was taken
  from and tagged with the album's name, a 1998 record and its 2011
  re-recording) came out as one album with two songs in every place.
  Where two album folders claim the same places of one album, the smaller
  takes the name its own folder gives it, or the title with its year.

* **Places.** Two songs of one album in the same place play in no order.
  Where the tags of an album's files clash, the numbers their names carry
  are used when those give every song a place of its own; and a record
  tagged by its sides ("A1", "B1") is counted through in the order of its
  sides.

* **Covers.** See `library_covers`.

And two that read no file: **guests.** A song's title may credit someone
("Salt (feat. Ada Vale)"). A file read today gives that name to the song's
credits as it is read; `credit_title_guests` does the same, from the title
tag each row keeps, for the songs read before that was so. And **sung
with**: "Salt (with Ada Vale)" is a credit only where the library has that
artist, which no single file can say, so `credit_with_guests` decides it
from the rows after every scan.

Every pass decides from the folder as it stands, changes only what the
scanner itself set, and writes what it did into the row's scan record, so
a later re-read knows the value is the scanner's and not a person's.
"""

import json
import logging
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.track import Track
from app.models.track_artist import TrackArtist
from app.services.filename_metadata import VARIOUS_ARTISTS, KnownNames, is_disc_folder, is_various_name
from app.services.library_covers import album_has_cover, cover_for_files, store_album_cover
from app.services.metadata_normalizer import normalize_artist_name, title_guests
from app.services.older_readers import older_album, older_artists
from app.services.track_resolution import meaningful_artist, uncredited
from app.services.track_responses import record_artist
from app.utils.artist_parsing import split_guest_names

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


def _artist_words(name: Optional[str]) -> list[str]:
    text = re.sub(r"(?<=\S)\s+\+\s+(?=\S)", " and ", name or "")
    text = re.sub(r"(?<=[^\W\d_])!(?=[^\W\d_])", "i", text)
    if any(char.isalpha() for char in text):
        text = text.replace("$", "s")
    return spelling_key(text).split()


def artist_key(name: Optional[str]) -> str:
    """What two spellings of one artist share. As `spelling_key`, and what
    is true of an artist's name and not of an album's: the spaces and the
    dots come and go ("Cee-Lo" and "CeeLo", "J.I.V" and "JIV"), "+" is
    "and", and a "$" or a "!" inside a word stands for the letter it looks
    like ("Va$e", "V!le").

    Not a leading "The": "Prodigy" and "The Prodigy" are two artists, and
    only a library can say where such a pair is one (see `artist_keys`).
    """
    if not name:
        return ""
    return "".join(_artist_words(name)) or spelling_key(name)


def _without_the(name: Optional[str]) -> Optional[str]:
    """The key of a name without the "The" it starts with; None for a
    name that starts with none."""
    words = _artist_words(name)
    if len(words) > 1 and words[0] == "the":
        return "".join(words[1:])
    return None


def artist_keys(db: Session, names: Iterable[str]):
    """How this library tells that two spellings are one artist's: a
    function from a name to the key its spellings share.

    That is `artist_key`; and for a name with a leading "The", the key of
    the name without it, where the library itself shows the two are one
    artist: songs of one record carry both, or records under both stand in
    a folder named for that artist. With nothing of the kind to go on,
    "The Low Tide" and "Low Tide" stay two artists, as their tags say.
    """
    keys = {name: artist_key(name) for name in set(names) if name}
    present = set(keys.values())
    pairs: dict[str, str] = {}
    for name, key in keys.items():
        less = _without_the(name)
        if less and less in present:
            pairs[key] = less
    same: dict[str, str] = {}
    if pairs:
        involved = sorted(name for name, key in keys.items() if key in pairs or key in pairs.values())
        seen_at: dict[tuple, set[str]] = defaultdict(set)
        for chunk in _chunks(involved):
            rows = db.query(Track.artist, Track.album_artist, Track.album, Track.file_path).filter(
                or_(Track.artist.in_(chunk), Track.album_artist.in_(chunk))
            ).all()
            for artist, album_artist, album, file_path in rows:
                folder = album_folder_of(file_path or "")
                if not folder:
                    continue
                above = Path(folder).parent
                named_for = _without_the(above.name) or artist_key(above.name)
                for name in (artist, album_artist):
                    key = keys.get(name or "")
                    if not key:
                        continue
                    if album:
                        seen_at[("record", folder, spelling_key(album))].add(key)
                    seen_at[("artist", str(above), named_for)].add(key)
        for place, found in seen_at.items():
            for with_the, less in pairs.items():
                if with_the in found and less in found and (place[0] == "record" or place[2] == less):
                    same[with_the] = less

    def key_of(name: Optional[str]) -> str:
        key = keys.get(name or "")
        if key is None:
            key = artist_key(name)
        return same.get(key, key)

    return key_of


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
        if source == "spelling" and isinstance(was, list) and len(was) > 2 and was[0] in ("lookup", "renamed"):
            # A name MusicBrainz filled in (or one kept from an older
            # build), respelled the library's way: still what it was, and
            # still listed and put back as one.
            record[field] = [was[0], value, was[2]]
        else:
            record[field] = [source, value]
    track.scan_record = json.dumps(record, ensure_ascii=False)


def _keep_name(track: Track, field: str, kept: str, read: str, credits: Optional[list[str]] = None) -> None:
    """Note that a row shows a name this library keeps from an older build
    in place of the one its file gives (`read`). It is then held through
    re-reads, and listed and put back, with the rows that build left
    (services/kept_names.py)."""
    record = _record_of(track)
    note: dict = {"was": [_source(record, field), read], "from": "older build"}
    if credits is not None:
        note["was_artists"] = credits
    record[field] = ["renamed", kept, note]
    track.scan_record = json.dumps(record, ensure_ascii=False)


def _record_of(track: Track) -> dict:
    try:
        record = json.loads(track.scan_record) if track.scan_record else {}
    except (TypeError, ValueError):
        record = {}
    return record if isinstance(record, dict) else {}


def _source(record: dict, field: str) -> str:
    entry = record.get(field)
    return entry[0] if isinstance(entry, list) and entry else "none"


def _is_the_scanners(record: dict, field: str, current) -> bool:
    """Whether a row's value is one the scanner put there: its record says
    so and still holds the same value. (A row with no record for the field
    was written before records were kept, by a scanner.)"""
    entry = record.get(field)
    if not (isinstance(entry, list) and entry):
        return True
    if entry[0] == "edit":
        return False
    noted = entry[1] if len(entry) > 1 else None
    if not noted and not current:
        return True
    return str(noted if noted is not None else "").strip() == str(current if current is not None else "").strip()


def _seen(record: dict) -> dict:
    """What else the file said when it was read (see the scanner's
    `record_of`): the number in its name, the side its tag names, the
    record its folder names."""
    seen = record.get("_seen")
    return seen if isinstance(seen, dict) else {}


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
    credited = db.query(TrackArtist.track_id, TrackArtist.artist_name).all()
    key_of = artist_keys(db, (name for _, name in credited))
    for track_id, name in credited:
        if not name:
            continue
        key = key_of(name)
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

    # A name this library keeps from an older build ("renamed" in a row's
    # record: shown one way, read off the file another) holds for the files
    # of the same name that arrive later, or the artist would be listed
    # twice from the day one more album is added.
    kept_artists, kept_albums = _kept_names(db)

    credits_by_track: dict[int, list[TrackArtist]] = defaultdict(list)
    for chunk in _chunks(ids):
        for credit in db.query(TrackArtist).filter(TrackArtist.track_id.in_(chunk)).all():
            credits_by_track[credit.track_id].append(credit)

    for track_id, track in tracks.items():
        credits = credits_by_track.get(track_id, [])
        present = {credit.artist_name for credit in credits}
        as_read = [credit.artist_name for credit in sorted(credits, key=lambda credit: credit.position or 0)]
        kept = kept_artists.get(track.artist or "")
        if kept and kept != track.artist and _source(_record_of(track), "artist") not in ("edit", "renamed"):
            for credit in credits:
                if credit.artist_name == track.artist and kept not in present:
                    present.discard(credit.artist_name)
                    present.add(kept)
                    credit.artist_name = kept
            read = track.artist
            track.artist = kept
            _keep_name(track, "artist", kept, read, as_read)
            renamed_artists += 1
        # A name someone typed is theirs, and a name this library keeps is
        # kept, however most of the library spells it.
        held = _source(_record_of(track), "artist") in ("edit", "renamed")
        for credit in credits:
            name = credit.artist_name
            better = None
            if name != track.artist:
                # A guest, too, is shown under the name the library keeps
                # for them (as their file spells them, or as most files
                # do), or they would be listed twice.
                better = kept_artists.get(name or "")
            if not better and not (name == track.artist and held):
                better = canonical(key_of(name))
                if better and name != track.artist:
                    better = kept_artists.get(better, better)
            if not better or better == name:
                continue
            present.discard(name)
            renamed_artists += 1
            if better in present:
                # Credited twice, under two spellings: once is enough.
                db.delete(credit)
                continue
            present.add(better)
            credit.artist_name = better
        if track.artist and not held:
            better = canonical(key_of(track.artist))
            if better and better != track.artist:
                track.artist = better
                _patch_record(track, artist=("spelling", better))
        if track.album_artist and _source(_record_of(track), "album_artist") not in ("edit", "renamed"):
            better = canonical(key_of(track.album_artist))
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
        kept = kept_albums.get((spelling_key(record_artist(track)), track.album))
        if kept and kept != track.album and _source(_record_of(track), "album") not in ("edit", "renamed"):
            read = track.album
            track.album = kept
            _keep_name(track, "album", kept, read)
            renamed_albums += 1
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


# --- guests -------------------------------------------------------------------


def artist_spellings(db: Session, arriving: Iterable[str] = ()):
    """How this library spells an artist, as a question to ask of a name:
    the name it keeps from an older build in that name's place, or the
    spelling most of its songs credit, or the name as it was given.

    `arriving` are names about to be credited that the library may not
    have yet: among several spellings of one of those, the most common
    wins, so that they do not arrive as two artists.
    """
    credited = [name for (name,) in db.query(TrackArtist.artist_name).all() if name]
    arriving = [name for name in arriving if name]
    key_of = artist_keys(db, credited + arriving)
    spellings: dict[str, Counter] = defaultdict(Counter)
    for name in credited:
        spellings[key_of(name)][name] += 1
    fresh: dict[str, Counter] = defaultdict(Counter)
    for name in arriving:
        fresh[key_of(name)][name] += 1
    kept_artists, _ = _kept_names(db)

    def spelled(name: str) -> str:
        if name in kept_artists:
            return kept_artists[name]
        key = key_of(name)
        known = spellings.get(key) or fresh.get(key)
        if not known:
            return name
        best = max(known, key=lambda spelling: (known[spelling], _spelling_quality(spelling)))
        return kept_artists.get(best, best)

    return spelled


def add_guest_credits(db: Session, track_id: int, guests: Iterable[str], spelled=None) -> int:
    """Credit a song with the guests its title names, after the credits it
    has, and return how many were added. A guest the song credits already
    is not added again, and a song with no artist gains none: a guest is
    never a song's only name."""
    credits = (
        db.query(TrackArtist)
        .filter(TrackArtist.track_id == track_id)
        .order_by(TrackArtist.position.asc(), TrackArtist.id.asc())
        .all()
    )
    names = [credit.artist_name for credit in credits if credit.artist_name]
    if not names:
        return 0
    wanted = [spelled(guest) if spelled else guest for guest in guests]
    position = max((credit.position or 0) for credit in credits) + 1
    added = 0
    for name in uncredited(names, wanted):
        db.add(TrackArtist(track_id=track_id, artist_name=name, position=position + added))
        added += 1
    return added


def credit_title_guests(db: Session) -> dict:
    """Give the songs already in the library the guests their titles name.

    A file read today credits whoever its title does (`track_resolution`).
    A song read before 31 Dec 2026 had the words taken off its title and
    the name kept nowhere. Its title tag is still on the row, whole, so
    the name is put back from there: no file is opened.

    Left alone: a song with no artist, and one already seen to (its record
    says which guests its title names, so that a credit taken off by hand
    later is not put back). A title someone typed changes nothing here:
    who plays on a song is what its file says, whatever the song is called.
    """
    # The artists the library's tags name, for a guest whose name holds a
    # separator (see `split_guest_names`): as a scan knows them.
    library = KnownNames()
    for artist, raw_artist in db.query(Track.artist, Track.raw_artist).filter(Track.artist.isnot(None)).distinct():
        if artist and meaningful_artist(raw_artist):
            library.add(artist)

    known = library.has_act

    candidates = (
        db.query(Track.id)
        .filter(
            Track.raw_title.isnot(None),
            Track.scan_record.isnot(None),
            Track.scan_record.notlike('%"title_guests"%'),
        )
        .filter(
            Track.raw_title.ilike("%feat%") | Track.raw_title.ilike("%ft%")
        )
        .all()
    )
    ids = [track_id for (track_id,) in candidates]

    # Who each title names, before anything is written: how a guest is
    # spelled is settled over all of them at once.
    named: dict[int, list[str]] = {}
    for chunk in _chunks(ids):
        for track_id, raw_title, text in db.query(Track.id, Track.raw_title, Track.scan_record).filter(Track.id.in_(chunk)):
            guests = title_guests(raw_title, known)
            if guests:
                named[track_id] = guests
    if not named:
        return {"songs": 0, "credits": 0}
    spelled = artist_spellings(db, (guest for guests in named.values() for guest in guests))

    songs = 0
    added = 0
    for chunk in _chunks(sorted(named)):
        for track in db.query(Track).filter(Track.id.in_(chunk)).all():
            record = _record_of(track)
            if not record:
                continue
            guests = named[track.id]
            gained = add_guest_credits(db, track.id, guests, spelled)
            seen = dict(_seen(record))
            seen["title_guests"] = guests
            record["_seen"] = seen
            track.scan_record = json.dumps(record, ensure_ascii=False)
            if gained:
                songs += 1
                added += gained
        db.flush()
    db.commit()
    return {"songs": songs, "credits": added}


# "Salt (with Ada Vale)", "Salt [duet with Ada Vale]".
_SUNG_WITH = re.compile(r"[\(\[]\s*(duet\s+with|with)\s+([^()\[\]]+?)\s*[\)\]]", flags=re.IGNORECASE)


def credit_with_guests(db: Session) -> dict:
    """Credit the songs whose titles say who they are sung with.

    "Salt (with Ada Vale)" is how many libraries name a song's second
    artist, and "Salt (With You)" is a song's name. Nothing in the words
    tells the two apart. The library does: the bracket is a credit where
    it names someone this library credits on another song too (one name
    of several is enough: "with Ada Vale & Ori Penn"), or where it says
    "duet with". The title keeps its words either way, as the libraries
    that write it so show it.

    Decided from the rows and not as a file is read: a song may arrive
    before the artist it is sung with does, and then gains the credit on
    the scan that brings them. Each row's record says which names were
    seen to, so that a credit taken off by hand is not put back.
    """
    found: dict[int, list[tuple[bool, str]]] = {}
    seen_to: dict[int, set[str]] = {}
    rows = db.query(Track.id, Track.title, Track.scan_record).filter(
        Track.title.ilike("%with %"), Track.scan_record.isnot(None)
    ).all()
    for track_id, title, text in rows:
        brackets = [
            (match.group(1).casefold().startswith("duet"), match.group(2)) for match in _SUNG_WITH.finditer(title or "")
        ]
        if not brackets:
            continue
        try:
            record = json.loads(text)
        except (TypeError, ValueError):
            continue
        if not isinstance(record, dict):
            continue
        found[track_id] = brackets
        seen_to[track_id] = {artist_key(name) for name in _seen(record).get("with_guests") or []}
    if not found:
        return {"songs": 0, "credits": 0}

    credited = {artist_key(name) for (name,) in db.query(TrackArtist.artist_name).distinct() if name}

    def known(name: str) -> bool:
        return artist_key(name) in credited

    # A name one title proves an artist is an artist in the next title
    # too, whichever of the two is looked at first.
    named: dict[int, list[str]] = defaultdict(list)
    grew = True
    while grew:
        grew = False
        for track_id, brackets in found.items():
            for duet, text in brackets:
                listed = [normalize_artist_name(name) for name in split_guest_names(text, known)]
                listed = [name for name in listed if name and any(char.isalnum() for char in name)]
                if not listed or not (duet or any(known(name) for name in listed)):
                    continue
                for name in listed:
                    key = artist_key(name)
                    if key in seen_to[track_id]:
                        continue
                    seen_to[track_id].add(key)
                    named[track_id].append(name)
                    if key not in credited:
                        credited.add(key)
                        grew = True
    if not named:
        return {"songs": 0, "credits": 0}

    spelled = artist_spellings(db, (name for names in named.values() for name in names))
    songs = 0
    added = 0
    for chunk in _chunks(sorted(named)):
        for track in db.query(Track).filter(Track.id.in_(chunk)).all():
            record = _record_of(track)
            if not record:
                continue
            gained = add_guest_credits(db, track.id, named[track.id], spelled)
            seen = dict(_seen(record))
            seen["with_guests"] = list(seen.get("with_guests") or []) + named[track.id]
            record["_seen"] = seen
            track.scan_record = json.dumps(record, ensure_ascii=False)
            if gained:
                songs += 1
                added += gained
        db.flush()
    db.commit()
    return {"songs": songs, "credits": added}


def _one_name(field: str, read: str, shown: str) -> bool:
    """Whether a name a row keeps (`shown`) and the one its file gives
    (`read`) are one name: two spellings of it, or a pair the older
    build's list made. What a library keeps is applied to every song read
    as `read`, so a note that pairs two different names is not followed."""
    if field == "album":
        return spelling_key(read) == spelling_key(shown) or older_album(read) == shown
    if artist_key(read) == artist_key(shown):
        return True
    return any(by_list and older == shown for older, by_list in older_artists({read}).items())


def _kept_names(db: Session) -> tuple[dict[str, str], dict[tuple[str, str], str]]:
    """What this library shows in place of a name read off a file, from
    the rows that keep a name an older build gave them: artist as read ->
    artist as shown, and (record artist, album as read) -> album as shown."""
    artists: dict[str, Counter] = defaultdict(Counter)
    albums: dict[tuple[str, str], Counter] = defaultdict(Counter)
    rows = db.query(Track.artist, Track.album, Track.album_artist, Track.scan_record).filter(
        Track.scan_record.isnot(None), Track.scan_record.like('%"renamed"%')
    ).all()
    for artist, album, album_artist, text in rows:
        try:
            record = json.loads(text)
        except (TypeError, ValueError):
            continue
        if not isinstance(record, dict):
            continue
        for field, shown in (("artist", artist), ("album_artist", album_artist), ("album", album)):
            entry = record.get(field)
            if not (isinstance(entry, list) and len(entry) > 2 and entry[0] == "renamed" and isinstance(entry[2], dict)):
                continue
            read = (entry[2].get("was") or [None, None])[1]
            if not read or not shown or read == shown:
                continue
            if not _one_name(field, read, shown):
                continue
            if field != "album":
                artists[read][shown] += 1
            else:
                albums[(spelling_key(album_artist or artist), read)][shown] += 1
    return (
        {read: shown.most_common(1)[0][0] for read, shown in artists.items()},
        {key: shown.most_common(1)[0][0] for key, shown in albums.items()},
    )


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
    # An artist this library shows under a name kept from an older build
    # is the same artist where a record is filed under them, whoever sings
    # the song.
    kept_artists, _ = _kept_names(db)
    for folder, rows in _rows_by_album_folder(db, wanted).items():
        groups: dict[str, list[Track]] = defaultdict(list)
        for track in rows:
            kept = kept_artists.get(track.album_artist or "")
            if kept and kept != track.album_artist and _source(_record_of(track), "album_artist") not in (
                "edit", "renamed", "lookup"
            ):
                read = track.album_artist
                track.album_artist = kept
                _keep_name(track, "album_artist", kept, read)
                changed += 1
            if track.album:
                groups[spelling_key(track.album)].append(track)

        for group in groups.values():
            records = {track.id: _record_of(track) for track in group}
            if _one_artist_record(group):
                # Every song here is by one artist: the record is theirs,
                # whatever calls it a compilation.
                for track in group:
                    if is_various_name(track.album_artist) and _is_the_scanners(
                        records[track.id], "album_artist", track.album_artist
                    ):
                        track.album_artist = ""
                        _patch_record(track, album_artist=("one artist", ""))
                        changed += 1

            inferred = {track.id for track in group if _set_by_grouping(track)}
            # A compilation flag on a few files of a record that is mostly
            # one artist's says less than the record does.
            flagged = {
                track.id
                for track in group
                if track.album_artist and _source(records[track.id], "album_artist") == "compilation flag"
            }
            if flagged and len(flagged) * 2 < len(group) and _has_a_main_artist(group):
                inferred |= flagged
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


def _one_artist_record(group: list[Track]) -> bool:
    """Whether these rows are a record by one artist: two songs or more,
    all by the same artist, and not a few songs picked out of a longer
    record (tracks 7 and 23 of a compilation say nothing about the rest of
    it)."""
    if len(group) < 2:
        return False
    artists = {spelling_key(track.artist) for track in group}
    if len(artists) != 1 or "" in artists:
        return False
    highest: dict[int, int] = defaultdict(int)
    numbered = 0
    for track in group:
        if track.track_number:
            numbered += 1
            disc = track.disc_number or 1
            highest[disc] = max(highest[disc], track.track_number)
    if numbered:
        return numbered * 2 >= sum(highest.values())
    return len(group) >= 3


def _has_a_main_artist(group: list[Track]) -> bool:
    counts = Counter(spelling_key(track.artist) for track in group if track.artist)
    return bool(counts) and counts.most_common(1)[0][1] * 2 > len(group)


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


# --- releases -----------------------------------------------------------------


def _places(rows: list[Track]) -> set[tuple[int, int]]:
    return {(track.disc_number or 1, track.track_number) for track in rows if track.track_number}


def _most(values) -> Optional[object]:
    counted = Counter(value for value in values if value)
    return counted.most_common(1)[0][0] if counted else None


def _rows_of_the_same_albums(
    db: Session, wanted: set[str], within: Optional[str] = None
) -> dict[tuple[str, str], dict[str, list[Track]]]:
    """(record artist, album) -> album folder -> rows, for every album that
    has rows in one of the wanted folders: those rows and the rows of the
    same album in any other folder (of the library at `within`, when one
    is named: rows left from another library are not this one's records)."""
    root = within.rstrip("/\\") if within else None
    here = _rows_by_album_folder(db, wanted)
    titles = {track.album for rows in here.values() for track in rows if track.album}
    if not titles:
        return {}
    if len(wanted) > _WHOLE_TABLE_ABOVE:
        candidates = db.query(Track).filter(Track.album.isnot(None)).all()
    else:
        candidates = []
        for chunk in _chunks(sorted(titles)):
            candidates.extend(db.query(Track).filter(Track.album.in_(chunk)).all())
    keys = {
        (spelling_key(record_artist(track)), spelling_key(track.album))
        for rows in here.values()
        for track in rows
        if track.album
    }
    found: dict[tuple[str, str], dict[str, list[Track]]] = defaultdict(lambda: defaultdict(list))
    for track in candidates:
        if not track.album:
            continue
        if root and not (track.file_path or "").startswith((root + "/", root + "\\")):
            continue
        key = (spelling_key(record_artist(track)), spelling_key(track.album))
        if key in keys:
            found[key][album_folder_of(track.file_path)].append(track)
    return found


def _parts_of_one_record(db: Session, first: str, second: str, album: str, years: tuple) -> bool:
    """Two folders inside a folder that carries the album's name, with no
    year apart: the parts of one record ("Part One", "Bonus"), which are
    not two releases. (An artist's folder carries the name of the album
    called after them, and is no record's folder: other records stand in
    it.)"""
    one, other = Path(first), Path(second)
    if one.parent != other.parent:
        return False
    if years[0] and years[1] and years[0] != years[1]:
        return False
    key = spelling_key(album)
    if key not in spelling_key(one.parent.name):
        return False
    prefix = str(one.parent).rstrip("/\\")
    for separator in ("/", "\\"):
        titles = db.query(Track.album).filter(
            Track.file_path.startswith(prefix + separator, autoescape=True), Track.album.isnot(None)
        ).distinct().all()
        if any(spelling_key(title) != key for (title,) in titles):
            return False
    return True


def separate_releases(db: Session, folders: Iterable[str], within: Optional[str] = None) -> int:
    """Keep apart two releases that the tags call by one name. Returns how
    many rows' album changed.

    Where two album folders hold the same album of the same artist and
    both claim the same places (each has a track 1), they are two releases
    and not two halves of one. The folder with more songs keeps the name.
    Each other one takes the name its own folder gives it, when that is a
    different name (a single filed as "Night Drive" whose tag says the
    album it later appeared on), or the title with its year, when the two
    are years apart. With neither to go on they stay together, as they
    always were.
    """
    wanted = {folder for folder in folders if folder}
    changed = 0
    for by_folder in _rows_of_the_same_albums(db, wanted, within).values():
        if len(by_folder) < 2:
            continue
        ordered = sorted(by_folder, key=lambda folder: (-len(by_folder[folder]), folder))
        main = ordered[0]
        main_places = _places(by_folder[main])
        main_year = _most(track.year for track in by_folder[main])
        album = _most(track.album for track in by_folder[main])
        taken = {spelling_key(album)}
        for folder in ordered[1:]:
            rows = by_folder[folder]
            if not (_places(rows) & main_places):
                continue
            year = _most(track.year for track in rows)
            if _parts_of_one_record(db, main, folder, album, (main_year, year)):
                continue
            records = {track.id: _record_of(track) for track in rows}
            if not all(_is_the_scanners(records[track.id], "album", track.album) for track in rows):
                # Someone named these by hand: theirs to keep.
                continue
            own = _most(_seen(records[track.id]).get("folder_album") for track in rows)
            if own and spelling_key(own) not in taken:
                name = own
            elif year and main_year and year != main_year:
                name = f"{album} ({year})"
            else:
                continue
            if spelling_key(name) in taken:
                continue
            owner = record_artist(rows[0])
            elsewhere = [
                track
                for track in db.query(Track).filter(Track.album == name).all()
                if spelling_key(record_artist(track)) == spelling_key(owner)
                and album_folder_of(track.file_path) != folder
                and (not within or (track.file_path or "").startswith(within))
            ]
            if elsewhere:
                # That name is another record's already.
                continue
            taken.add(spelling_key(name))
            for track in rows:
                track.album = name
                _patch_record(track, album=("release", name))
                changed += 1
    db.commit()
    return changed


# --- places -------------------------------------------------------------------


_SIDE = re.compile(r"^([A-Z]+)(\d*)$")


def _side_order(side: str) -> tuple:
    match = _SIDE.match(side or "")
    if not match:
        return ("", 0)
    return (match.group(1), int(match.group(2) or 0))


def settle_places(db: Session, folders: Iterable[str]) -> int:
    """Give every song of a record a place of its own where its tags put
    two in one. Returns how many rows' track number changed.

    Only a record whose places clash is touched, and only when the files
    themselves say what the order is: the numbers their names carry, when
    those give every song its own place; else the sides their tags name
    ("A1", "A2", "B1": counted through, side by side). A place someone set
    by hand is never moved, and a record with one is left as it is.
    """
    wanted = {folder for folder in folders if folder}
    changed = 0
    for rows in _rows_by_album_folder(db, wanted).values():
        groups: dict[str, list[Track]] = defaultdict(list)
        for track in rows:
            if track.album:
                groups[spelling_key(track.album)].append(track)
        for group in groups.values():
            numbered = [(track.disc_number or 1, track.track_number) for track in group if track.track_number]
            if len(numbered) == len(set(numbered)):
                continue
            records = {track.id: _record_of(track) for track in group}
            seen = {track.id: _seen(records[track.id]) for track in group}

            wanted_places: dict[int, int] = {}
            source = ""
            by_name = {track.id: seen[track.id].get("name_track") for track in group}
            if all(isinstance(number, int) and number > 0 for number in by_name.values()):
                claimed = [(track.disc_number or 1, by_name[track.id]) for track in group]
                if len(claimed) == len(set(claimed)):
                    wanted_places, source = dict(by_name), "filename"
            if not wanted_places and all(seen[track.id].get("side") for track in group):
                by_disc: dict[int, list[Track]] = defaultdict(list)
                for track in group:
                    by_disc[track.disc_number or 1].append(track)
                sides = [(track.disc_number or 1, seen[track.id]["side"]) for track in group]
                if len(sides) == len(set(sides)):
                    for disc_rows in by_disc.values():
                        disc_rows.sort(key=lambda track: (_side_order(seen[track.id]["side"]), track.file_path))
                        for place, track in enumerate(disc_rows, start=1):
                            wanted_places[track.id] = place
                    source = "side"
            if not wanted_places:
                changed += _discs_from_folders(group, records, seen)
                continue
            moving = [track for track in group if track.track_number != wanted_places[track.id]]
            if not all(_is_the_scanners(records[track.id], "track_number", track.track_number) for track in moving):
                continue
            for track in moving:
                track.track_number = wanted_places[track.id]
                _patch_record(track, track_number=(source, track.track_number))
                changed += 1
    db.commit()
    return changed


def _discs_from_folders(group: list[Track], records: dict[int, dict], seen: dict[int, dict]) -> int:
    """Where a record's discs lie in folders of their own ("CD 01", "CD
    02") and every file's tag says the same disc, so that each disc's
    track 1 is in one place: the folder says which disc a file is on,
    when that leaves fewer songs sharing a place than the tags do.
    Returns how many rows changed."""
    wanted = {track.id: seen[track.id].get("folder_disc") or track.disc_number or 1 for track in group}
    if not any(seen[track.id].get("folder_disc") for track in group):
        return 0

    def sharing(disc_of) -> int:
        places = Counter((disc_of(track), track.track_number) for track in group if track.track_number)
        return sum(count for count in places.values() if count > 1)

    if sharing(lambda track: wanted[track.id]) >= sharing(lambda track: track.disc_number or 1):
        return 0
    moving = [track for track in group if (track.disc_number or 1) != wanted[track.id]]
    if not all(_is_the_scanners(records[track.id], "disc_number", track.disc_number) for track in moving):
        return 0
    for track in moving:
        track.disc_number = wanted[track.id]
        _patch_record(track, disc_number=("folder", track.disc_number))
    return len(moving)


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
