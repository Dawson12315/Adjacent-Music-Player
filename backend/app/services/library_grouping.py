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
from app.services.metadata_normalizer import normalize_artist, normalize_artist_name, title_guests
from app.services.older_readers import older_album, older_artists
from app.services.track_resolution import meaningful_artist, uncredited
from app.services.track_responses import record_artist
from app.utils.artist_parsing import (
    begins_a_band,
    guest_lists,
    joined_names,
    split_artist_names,
    split_guest_names,
    word_joined,
)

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
        db.add(TrackArtist(track_id=track_id, artist_name=name, position=position + added, billing=GUEST))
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
# "with", in the languages a library's titles are most often written in
# (English, Spanish and Italian, French, German, Portuguese), and the
# Portuguese "part." A fixed vocabulary, as the words of a language are:
# what decides whether a bracket is a credit is the library, below.
_WITH_WORDS = ("with", "con", "avec", "mit", "com")
_SUNG_WITH = re.compile(
    r"[\(\[]\s*((?:(?:a\s+|en\s+|im\s+)?(?:duet|dueto|duo|d\u00fao|duett)\s+)?(?:" + "|".join(_WITH_WORDS) + r")|part\.)"
    r"\s+([^()\[\]]+?)\s*[\)\]]",
    flags=re.IGNORECASE,
)


def credit_with_guests(db: Session) -> dict:
    """Credit the songs whose titles say who they are sung with.

    "Salt (with Ada Vale)" is how many libraries name a song's second
    artist, and "Salt (With You)" is a song's name. Nothing in the words
    tells the two apart. The library does: the bracket is a credit where
    it names someone this library credits on another song too (one name
    of several is enough: "with Ada Vale & Ori Penn"), or where it says
    "duet with". The title keeps its words either way, as the libraries
    that write it so show it. The same in the other languages titles are
    written in: "Sal (con Ada Vale)", "Sel (avec Ada Vale)", "Salz (mit
    Ada Vale)", "Sal (com Ada Vale)", "Sal (part. Ada Vale)".

    Decided from the rows and not as a file is read: a song may arrive
    before the artist it is sung with does, and then gains the credit on
    the scan that brings them. Each row's record says which names were
    seen to, so that a credit taken off by hand is not put back.
    """
    found: dict[int, list[tuple[bool, str]]] = {}
    seen_to: dict[int, set[str]] = {}
    rows = db.query(Track.id, Track.title, Track.scan_record).filter(
        or_(*(Track.title.ilike(f"%{word} %") for word in (*_WITH_WORDS, "part."))), Track.scan_record.isnot(None)
    ).all()
    for track_id, title, text in rows:
        # "duet with", in any of them, says it is a credit by itself.
        brackets = [(len(match.group(1).split()) > 1, match.group(2)) for match in _SUNG_WITH.finditer(title or "")]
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


# --- acts ---------------------------------------------------------------------


def _written_lists(field: Optional[str], titles: Iterable[Optional[str]]) -> list[tuple[str, bool]]:
    """Every list of names a row's tags write with an "&" in it, each with
    whether it is the artist field itself: that field without its guests,
    the guests it names, and the guests the title names."""
    lists: list[tuple[str, bool]] = []
    if field and "&" in field:
        lead = normalize_artist(field)
        if lead and "&" in lead:
            lists.append((lead, True))
        lists.extend((text, False) for text in guest_lists(field) if "&" in text)
    for title in dict.fromkeys(title for title in titles if title and "&" in title):
        lists.extend((text, False) for text in guest_lists(title) if "&" in text)
        lists.extend((match.group(2), False) for match in _SUNG_WITH.finditer(title) if "&" in match.group(2))
    return lists


def _noted_text(record: dict) -> Optional[str]:
    """The name a row's artist was read from, where that was not its artist
    tag (a file's name, a folder): see `track_resolution`."""
    text = _seen(record).get("artist_text")
    return text if isinstance(text, str) and text.strip() else None


_VERSION_NOTE = re.compile(r"\s*[\(\[][^()\[\]]*[\)\]]\s*$")


def _song_of(title: Optional[str]) -> str:
    """The song a title names, whichever version of it this is: the title
    without the notes that end it ("(Remix)", "[Live]", "- Radio Edit")."""
    text = (title or "").strip()
    while True:
        cut = _VERSION_NOTE.sub("", text)
        if cut == text or not cut.strip():
            break
        text = cut
    head = re.split(r"\s+[-\u2013\u2014]\s+", text, maxsplit=1)[0]
    return spelling_key(head.strip() or text)


def _spaced(text: Optional[str]) -> str:
    """A name as the words two spellings of it share, a space either side
    of each: what one written list is searched for another in."""
    return f" {' '.join(_artist_words(text))} "


def library_acts(db: Session) -> tuple[dict[str, str], dict[str, tuple[str, ...]], dict[int, list[tuple[str, bool]]]]:
    """The names this library shows to be one act's, though an "&" joins
    two names in them: key -> the name as most files write it; with the
    names each is read as, and the lists each row's tags write.

    "Hale & Wren" may be a duo or two artists on one song, and nothing in
    a file says which. The library does. Where Hale is credited on some
    song that does not say "Hale & Wren", or Wren is, they are two artists
    who made a song together. Where neither is named anywhere but in
    "Hale & Wren", and that is the artist of more than one song, it is the
    name of one act.

    More than one song, because two people nobody has anything else by
    who made one song together look the same as a duo with one song, and
    are the commoner case: a library of singles is full of them. The
    versions of one song ("Salt", "Salt (Remix)") are one song here. One
    song is enough where the second name is a band's behind its leader's
    ("Hale & The Wrens"): two people who made one song are not called
    that.

    And a file may say it of itself: one whose tags list who the song is
    by, one by one, and give "Hale & Wren" as one of them
    (`track_resolution`: the row's record notes it). What one file says
    of a name holds for the library's other songs by it.

    The end of a longer list ("Ada Vale, Hale & Wren") counts for nothing
    by itself: three artists on one song are not one artist and a duo,
    and two guests who play all through one record ("feat. Hale & Wren"
    on its every song) are two guests. It is read as the act once "Hale &
    Wren" is one from songs of its own, or once the library names the
    pair that way on songs of more than one record and never either of
    them without the other: two people who are not an act are found apart.
    And a longer name ("Hale, Wren & Finch", "Hale & Wren & Finch") is an
    act only where it is the whole artist of every song that writes it.

    Decided over the whole library and not as a file is read, so that it
    does not depend on which file is read first, and decided again after
    every scan: the day a song of Wren's own arrives, the two are parted.
    """
    written: dict[int, list[tuple[str, bool]]] = {}
    rows = db.query(
        Track.id, Track.raw_artist, Track.raw_title, Track.title, Track.scan_record, Track.album, Track.file_path
    ).filter(
        or_(
            Track.raw_artist.like("%&%"),
            Track.raw_title.like("%&%"),
            Track.title.like("%&%"),
            Track.scan_record.like('%"artist_text"%'),
        )
    )
    song_of: dict[int, str] = {}
    record_of: dict[int, tuple[str, str]] = {}
    listed: set[str] = set()
    for track_id, raw_artist, raw_title, title, text, album, file_path in rows:
        field = raw_artist
        if text and ('"artist_text"' in text or '"acts_listed"' in text):
            try:
                record = json.loads(text)
            except (TypeError, ValueError):
                record = {}
            if not isinstance(record, dict):
                record = {}
            field = _noted_text(record) or raw_artist
            listed |= {artist_key(name) for name in _seen(record).get("acts_listed") or [] if isinstance(name, str)}
        lists = _written_lists(field, (raw_title, title))
        if lists:
            written[track_id] = lists
            song_of[track_id] = _song_of(title or raw_title) or str(track_id)
            record_of[track_id] = (album_folder_of(file_path or ""), spelling_key(album))

    # What each list may be joining, worked out once per spelling of it.
    stretches: dict[tuple[str, bool], list[tuple[str, tuple[str, ...], str, bool, bool, bool]]] = {}
    for lists in written.values():
        for entry in lists:
            if entry in stretches:
                continue
            text, is_field = entry
            stretches[entry] = [
                (
                    artist_key(stretch),
                    tuple(artist_key(normalize_artist_name(name)) for name in names),
                    normalize_artist_name(stretch),
                    alone and is_field,
                    whole and is_field,
                    len(names) == 2 and begins_a_band(names[1].strip()),
                )
                for stretch, names, alone, whole in joined_names(text)
            ]

    names_of: dict[str, tuple[str, ...]] = {}
    searched: dict[str, str] = {}
    spellings: dict[str, Counter] = defaultdict(Counter)
    its_songs: dict[str, set[str]] = defaultdict(set)
    named_on: dict[str, tuple[set[str], set[tuple[str, str]]]] = defaultdict(lambda: (set(), set()))
    always_whole: dict[str, bool] = {}
    with_a_band: set[str] = set()
    for track_id, lists in written.items():
        here: dict[str, tuple[bool, bool]] = {}
        for entry in lists:
            for key, names, stretch, alone, whole, banded in stretches[entry]:
                if banded:
                    with_a_band.add(key)
                if not key or not all(names) or len(set(names)) != len(names) or key in names:
                    # A name twice over ("Ada Vale & Ada Vale") names one act twice.
                    continue
                names_of.setdefault(key, names)
                searched.setdefault(key, _spaced(stretch))
                spellings[key][stretch] += 1
                was_alone, was_whole = here.get(key, (False, False))
                here[key] = (was_alone or alone, was_whole or whole)
        for key, (alone, whole) in here.items():
            if alone:
                its_songs[key].add(song_of[track_id])
            songs, records = named_on[key]
            songs.add(song_of[track_id])
            records.add(record_of[track_id])
            always_whole[key] = always_whole.get(key, True) and whole

    candidates = {
        key
        for key, names in names_of.items()
        if (len(its_songs[key]) > 1 and (len(names) == 2 or always_whole[key]))
        or (its_songs[key] and key in with_a_band)
        # A pair inside longer lists: on more than one song, of more than
        # one record.
        or (len(names) == 2 and len(named_on[key][0]) > 1 and len(named_on[key][1]) > 1)
    }
    # What a file's own tags give as one act is one, whoever else the
    # library has.
    listed &= set(names_of)
    if not candidates and not listed:
        return {}, names_of, written

    # Who stands apart: a name credited on a song that does not write the
    # stretch. A song whose tags join no names writes none.
    joins: dict[str, list[str]] = defaultdict(list)
    for key in candidates:
        for name in names_of[key]:
            joins[name].append(key)
    texts: dict[int, list[str]] = {}
    keys: dict[str, str] = {}
    apart: set[str] = set()
    for track_id, name in db.query(TrackArtist.track_id, TrackArtist.artist_name):
        if not name:
            continue
        key = keys.get(name)
        if key is None:
            key = keys[name] = artist_key(name)
        # A credit this pass joined counts as the names it was joined from:
        # what is decided here must not rest on what was decided last time.
        for credited in (key, *names_of.get(key, ())):
            for candidate in joins.get(credited, ()):
                if candidate in apart or candidate == key:
                    # (The whole name as one credit is not its names
                    # standing apart, however the song's tag joins them:
                    # "Hale and Wren".)
                    continue
                if track_id not in texts:
                    texts[track_id] = [_spaced(text) for text, _ in written.get(track_id, ())]
                if not any(searched[candidate] in text for text in texts[track_id]):
                    apart.add(candidate)

    acts: dict[str, str] = {}
    for key in (candidates - apart) | listed:
        counted = spellings[key]
        acts[key] = max(counted, key=lambda spelling: (counted[spelling], _spelling_quality(spelling)))
    return acts, names_of, written


def _numbered(credits: list[TrackArtist]) -> None:
    for position, credit in enumerate(credits):
        if credit.position != position:
            credit.position = position


def keep_acts_whole(db: Session) -> dict:
    """Show under one name the acts this library shows to be one
    (`library_acts`), and part the ones it no longer does. Returns how many
    songs were joined and parted, and the rows changed.

    A file is read alone and "Hale & Wren" is read as two artists, the
    song Hale's with Wren credited. Here the two credits become one, the
    song's artist with them, and the artist the record is filed under
    where a song of the record is theirs. Left alone: a song whose artist
    someone typed, one kept from an older build, one MusicBrainz filled
    in. Each row's record notes what was joined, so that it can be parted
    again the day the library shows the two apart.
    """
    acts, names_of, written = library_acts(db)

    noted_ids = {
        track_id
        for (track_id,) in db.query(Track.id).filter(
            or_(Track.scan_record.like('%"acts"%'), Track.scan_record.like('%"act_album_artist"%'))
        )
    }
    # The acts each row's tags name: as its lists read with them known,
    # and wherever a list writes one behind a word that joins names ("Ada
    # Vale vs Hale & Wren" is cut at its "&" first, and at the word once
    # the library has Ada Vale apart: three credits, two of them the act).
    sought = {key: _spaced(name) for key, name in acts.items()}
    wanted: dict[int, list[str]] = {}
    for track_id, lists in written.items():
        found: list[str] = []
        for text, is_field in lists:
            read = split_artist_names(text, lambda name: artist_key(name) in acts)
            found.extend(key for key in (artist_key(name) for name in read) if key in acts and key not in found)
            spaced = _spaced(text)
            found.extend(key for key, name in sought.items() if key not in found and name in spaced)
        if found:
            wanted[track_id] = found

    joined = 0
    parted = 0
    changed: set[int] = set()
    theirs: dict[str, set[tuple[str, str]]] = defaultdict(set)
    ids = sorted(set(wanted) | noted_ids)
    for chunk in _chunks(ids):
        credits_of: dict[int, list[TrackArtist]] = defaultdict(list)
        for credit in (
            db.query(TrackArtist)
            .filter(TrackArtist.track_id.in_(chunk))
            .order_by(TrackArtist.position.asc(), TrackArtist.id.asc())
        ):
            credits_of[credit.track_id].append(credit)
        for track in db.query(Track).filter(Track.id.in_(chunk)).all():
            record = _record_of(track)
            source = _source(record, "artist")
            seen = dict(_seen(record))
            noted = [name for name in (seen.get("acts") or []) if isinstance(name, str)]
            credits = credits_of.get(track.id, [])
            touched = False

            # Parted first: what the row was joined into and the library
            # no longer shows to be one act.
            for name in list(noted):
                if artist_key(name) in acts:
                    continue
                noted.remove(name)
                index = next((i for i, credit in enumerate(credits) if artist_key(credit.artist_name) == artist_key(name)), None)
                parts = [part for part in (normalize_artist_name(part) for part in split_artist_names(name)) if part]
                if index is None or len(parts) < 2:
                    continue
                have = {credit.artist_name.casefold() for position, credit in enumerate(credits) if position != index}
                fresh = [part for part in parts if part.casefold() not in have]
                if not fresh:
                    db.delete(credits.pop(index))
                else:
                    credits[index].artist_name = fresh[0]
                    credits[index].billing = None
                    for offset, part in enumerate(fresh[1:], start=1):
                        credit = TrackArtist(track_id=track.id, artist_name=part, position=0)
                        db.add(credit)
                        credits.insert(index + offset, credit)
                _numbered(credits)
                if track.artist and artist_key(track.artist) == artist_key(name) and source not in ("edit", "renamed", "lookup"):
                    track.artist = seen.get("act_artist") or parts[0]
                    record["artist"] = [source, track.artist]
                parted += 1
                touched = True
            if not noted:
                seen.pop("act_artist", None)

            # Then joined, where the artist is the scanner's own reading.
            if source not in ("edit", "renamed", "lookup") and _is_the_scanners(record, "artist", track.artist):
                for key in wanted.get(track.id, ()):
                    name, names = acts[key], list(names_of[key])
                    read = [artist_key(credit.artist_name) for credit in credits]
                    if key in read:
                        # Whole already: a guest list is read with the acts
                        # the library has. Noted all the same, so that it
                        # is parted with the others if the act ever is.
                        if name not in noted:
                            noted.append(name)
                        continue
                    at = next((i for i in range(len(read) - len(names) + 1) if read[i : i + len(names)] == names), None)
                    if at is None:
                        continue
                    first = credits[at]
                    for credit in credits[at + 1 : at + len(names)]:
                        db.delete(credit)
                    del credits[at + 1 : at + len(names)]
                    if at == 0 and track.artist and artist_key(track.artist) == names[0]:
                        seen["act_artist"] = track.artist
                        track.artist = name
                        record["artist"] = [source, name]
                    first.artist_name = name
                    first.billing = None
                    _numbered(credits)
                    if name not in noted:
                        noted.append(name)
                    joined += 1
                    touched = True

            if track.artist and artist_key(track.artist) in acts and track.album:
                theirs[artist_key(track.artist)].add((album_folder_of(track.file_path or ""), spelling_key(track.album)))

            # The record's artist, where it was joined and is no longer one.
            before = seen.get("act_album_artist")
            if before and not (track.album_artist and artist_key(track.album_artist) in acts):
                if track.album_artist and _source(record, "album_artist") not in ("edit", "renamed", "lookup"):
                    entry = record.get("album_artist")
                    if len(split_artist_names(track.album_artist)) > 1:
                        track.album_artist = before
                        record["album_artist"] = [entry[0] if isinstance(entry, list) and entry else "tag", before]
                seen.pop("act_album_artist", None)
                touched = True

            if touched or (seen.get("acts") or []) != noted:
                if noted:
                    seen["acts"] = noted
                else:
                    seen.pop("acts", None)
                if seen:
                    record["_seen"] = seen
                else:
                    record.pop("_seen", None)
                track.scan_record = json.dumps(record, ensure_ascii=False)
                changed.add(track.id)
        db.flush()

    # The artist a record is filed under: read off an album-artist tag of
    # "Hale & Wren" it is "Hale", which nobody is. On a record with a song
    # of the act's, it is the act.
    if theirs:
        first_names = {names_of[key][0]: key for key in theirs}
        filed = [
            name
            for (name,) in db.query(Track.album_artist).filter(Track.album_artist.isnot(None)).distinct()
            if name and artist_key(name) in first_names
        ]
        for chunk in _chunks(sorted(filed)):
            for track in db.query(Track).filter(Track.album_artist.in_(chunk)).all():
                key = first_names[artist_key(track.album_artist)]
                if not track.album or (album_folder_of(track.file_path or ""), spelling_key(track.album)) not in theirs[key]:
                    continue
                record = _record_of(track)
                entry = record.get("album_artist")
                if isinstance(entry, list) and entry and entry[0] in ("edit", "renamed", "lookup"):
                    continue
                if not _is_the_scanners(record, "album_artist", track.album_artist):
                    continue
                seen = dict(_seen(record))
                seen["act_album_artist"] = track.album_artist
                track.album_artist = acts[key]
                record["album_artist"] = [entry[0] if isinstance(entry, list) and entry else "tag", acts[key]]
                record["_seen"] = seen
                track.scan_record = json.dumps(record, ensure_ascii=False)
                changed.add(track.id)
    db.commit()
    return {"joined": joined, "parted": parted, "ids": changed}


# --- names joined by a word -------------------------------------------------------


def part_joined_names(db: Session) -> dict:
    """Show as the artists they are the names a word joins where the
    library shows them to be two, and put back whole the ones it no longer
    does. Returns how many songs were parted and joined, and the rows
    changed.

    "Marlow Finch and Ada Vale", "Marlow Finch x Ada Vale", "Marlow Finch
    with Ada Vale" may be two artists on one song or one act's name
    ("Tides and I", "Walking with Herons"), and nothing in the words says
    which. A file is read alone and the name is kept whole. The library
    shows the rest: where it has Marlow Finch, or Ada Vale, as an artist
    of some other song, the name joins two artists, and the song is
    Marlow Finch's with Ada Vale billed beside them. Where it has neither
    anywhere else, the name stays as it is written.

    A band's name behind an "and" ("Ada Vale and The Low Tide") stays with
    its leader's, whatever else of the leader's the library has: it is
    parted only where the library credits that band by itself.

    A song that writes the whole name shows nobody apart, however it was
    read: "Salt (feat. Marlow Finch and Ada Vale)" is read alone as two
    guests, and those two credits are the name again, not Marlow Finch
    without Ada Vale. Where the library keeps the name whole, that song's
    two credits become the one (so a song read before the folder of the
    act it names comes out as one read after it: nothing here rests on
    the order a disk lists its folders in).

    Left alone: a song whose artist someone typed, one kept from an older
    build, one MusicBrainz filled in. Each row's record notes what was
    parted, so that it is put back the day the library stops showing the
    two apart (the other song is deleted), and so that what is decided
    here never rests on what was decided here before.
    """
    noted: dict[int, dict] = {}
    seen_to: set[int] = set()
    once_whole: set[str] = set()
    for track_id, text in db.query(Track.id, Track.scan_record).filter(Track.scan_record.like('%"parted%')):
        try:
            record = json.loads(text)
        except (TypeError, ValueError):
            continue
        seen = _seen(record) if isinstance(record, dict) else {}
        parted = seen.get("parted")
        if isinstance(parted, dict) and parted:
            noted[track_id] = parted
            seen_to.add(track_id)
            once_whole |= set(parted)
        filed_as = seen.get("parted_album_artist")
        if isinstance(filed_as, list) and len(filed_as) == 2:
            seen_to.add(track_id)
            once_whole.add(filed_as[0])

    credited: list[tuple[int, str]] = []
    first_credit: dict[int, str] = {}
    for track_id, name in db.query(TrackArtist.track_id, TrackArtist.artist_name).order_by(
        TrackArtist.track_id.asc(), TrackArtist.position.asc(), TrackArtist.id.asc()
    ):
        if name:
            credited.append((track_id, name))
            first_credit.setdefault(track_id, name)
    filed = {name for (name,) in db.query(Track.album_artist).filter(Track.album_artist.isnot(None)).distinct() if name}
    joined: dict[str, list] = {}
    for name in {name for _, name in credited} | filed | once_whole:
        parts = word_joined(name)
        if parts:
            joined[name] = parts
    if not joined and not seen_to:
        return {"parted": 0, "joined": 0, "ids": set()}

    # Who stands apart: a name credited on a song, other than by this
    # pass having cut it out of a longer one there.
    keys: dict[str, str] = {}

    def key_of(name: str) -> str:
        key = keys.get(name)
        if key is None:
            key = keys[name] = artist_key(normalize_artist_name(name) or name)
        return key

    wanted = {key_of(piece) for parts in joined.values() for piece, _, _ in parts}
    made_here = {
        track_id: {key_of(name) for names in parted.values() if isinstance(names, list) for name in names}
        for track_id, parted in noted.items()
    }
    holders: dict[str, list[int]] = defaultdict(list)
    for track_id, name in credited:
        key = key_of(name)
        if key in wanted and key not in made_here.get(track_id, ()):
            holders[key].append(track_id)

    # What each of those songs' own tags write, read when it is asked for.
    # A guest on a song that writes the whole name is not apart: a list of
    # guests is read name by name ("feat. Marlow Finch and Ada Vale"), and
    # says nothing of whether those two are one act. The song's own artist
    # is: where a file is read as Marlow Finch's with Ada Vale beside them,
    # its place in the library said whose it is.
    texts: dict[int, tuple[str, ...]] = {}

    def written_by(track_ids: list[int]) -> None:
        missing = [track_id for track_id in track_ids if track_id not in texts]
        for chunk in _chunks(missing):
            rows = db.query(Track.id, Track.raw_artist, Track.raw_title, Track.title, Track.scan_record).filter(
                Track.id.in_(chunk)
            )
            for track_id, raw_artist, raw_title, title, text in rows:
                fields = [raw_artist, raw_title, title]
                if text and '"artist_text"' in text:
                    try:
                        record = json.loads(text)
                    except (TypeError, ValueError):
                        record = {}
                    fields.append(_noted_text(record) if isinstance(record, dict) else None)
                texts[track_id] = tuple(_spaced(field) for field in dict.fromkeys(fields) if field)
            for track_id in chunk:
                texts.setdefault(track_id, ())

    def a_guest_of_the_name(track_id: int, sought: str, first: str) -> bool:
        """Whether a song credits this name's names only as its guests,
        in a list that writes the name whole."""
        if key_of(first_credit.get(track_id, "")) == first:
            return False
        return any(sought in text for text in texts[track_id])

    def apart_from(key: str, sought: str, first: str) -> bool:
        """Whether the name with this key is credited on a song other
        than as a guest the whole name is written for."""
        track_ids = holders.get(key, ())
        for start in range(0, len(track_ids), 100):
            some = track_ids[start : start + 100]
            written_by(some)
            if any(not a_guest_of_the_name(track_id, sought, first) for track_id in some):
                return True
        return False

    cuts: dict[str, list[str]] = {}
    kept: dict[str, list[str]] = {}
    for name, parts in joined.items():
        sought = _spaced(name)
        its_names = [key_of(piece) for piece, _, _ in parts]
        apart = {key for key in set(its_names) if apart_from(key, sought, its_names[0])}
        if not apart:
            kept[name] = its_names
            continue
        text = " ".join(name.split())
        spans: list[tuple[int, int]] = []
        for piece, banded, (start, end) in parts:
            if spans and banded and key_of(piece) not in apart:
                spans[-1] = (spans[-1][0], end)
            else:
                spans.append((start, end))
        names = [normalize_artist_name(text[start:end]) for start, end in spans]
        if len(names) > 1 and all(names):
            cuts[name] = names

    ids = set(seen_to)
    for chunk in _chunks(sorted(cuts)):
        ids |= {track_id for (track_id,) in db.query(TrackArtist.track_id).filter(TrackArtist.artist_name.in_(chunk))}
        ids |= {track_id for (track_id,) in db.query(Track.id).filter(Track.album_artist.in_(chunk))}

    # The songs that were read as the names of a name the library keeps
    # whole: every song one of those names is credited on writes it (or
    # the name would not be whole).
    in_library = {name for _, name in credited}
    read_apart: dict[int, list[str]] = defaultdict(list)
    for name, its_names in kept.items():
        if name not in in_library or len(set(its_names)) != len(its_names):
            continue
        for track_id in {track_id for key in its_names for track_id in holders.get(key, ())}:
            read_apart[track_id].append(name)
    ids |= set(read_apart)

    parted = 0
    rejoined = 0
    changed: set[int] = set()
    held = ("edit", "renamed", "lookup")
    for chunk in _chunks(sorted(ids)):
        credits_of: dict[int, list[TrackArtist]] = defaultdict(list)
        for credit in (
            db.query(TrackArtist)
            .filter(TrackArtist.track_id.in_(chunk))
            .order_by(TrackArtist.position.asc(), TrackArtist.id.asc())
        ):
            credits_of[credit.track_id].append(credit)
        for track in db.query(Track).filter(Track.id.in_(chunk)).all():
            record = _record_of(track)
            source = _source(record, "artist")
            seen = dict(_seen(record))
            notes = {name: list(names) for name, names in (seen.get("parted") or {}).items() if isinstance(names, list)}
            credits = credits_of.get(track.id, [])
            touched = False

            # Put back first: what was parted here and the library no
            # longer shows apart.
            for whole, added in list(notes.items()):
                if whole in cuts:
                    continue
                del notes[whole]
                touched = True
                theirs = [credit for credit in credits if any(key_of(credit.artist_name) == key_of(name) for name in added)]
                if not theirs:
                    continue
                first = theirs[0]
                if track.artist and key_of(track.artist) == key_of(first.artist_name) and seen.get("parted_artist") == whole:
                    if source not in held:
                        track.artist = whole
                        record["artist"] = [source, whole]
                first.artist_name = whole
                first.billing = None
                for credit in theirs[1:]:
                    credits.remove(credit)
                    db.delete(credit)
                _numbered(credits)
                rejoined += 1
            if seen.get("parted_artist") and seen["parted_artist"] not in notes:
                seen.pop("parted_artist", None)

            # Then parted, where the artist is the scanner's own reading.
            if source not in held and _is_the_scanners(record, "artist", track.artist):
                for credit in list(credits):
                    whole = credit.artist_name
                    names = cuts.get(whole)
                    if not names:
                        continue
                    at = credits.index(credit)
                    have = {key_of(other.artist_name) for other in credits if other is not credit}
                    fresh = [name for name in names if key_of(name) not in have]
                    if track.artist and key_of(track.artist) == key_of(whole):
                        seen["parted_artist"] = whole
                        track.artist = names[0]
                        record["artist"] = [source, names[0]]
                    if not fresh:
                        credits.remove(credit)
                        db.delete(credit)
                    else:
                        credit.artist_name = fresh[0]
                        credit.billing = None
                        for offset, name in enumerate(fresh[1:], start=1):
                            added = TrackArtist(track_id=track.id, artist_name=name, position=0)
                            db.add(added)
                            credits.insert(at + offset, added)
                    _numbered(credits)
                    notes[whole] = fresh
                    parted += 1
                    touched = True

                # And made one, where the song was read as the names of a
                # name the library keeps whole.
                for name in read_apart.get(track.id, ()):
                    its_names = kept[name]
                    read = [key_of(credit.artist_name) for credit in credits]
                    size = len(its_names)
                    at = next((i for i in range(1, len(read) - size + 1) if read[i : i + size] == its_names), None)
                    if not at:
                        # (Never the song's own artist: see above.)
                        continue
                    for credit in credits[at + 1 : at + size]:
                        db.delete(credit)
                    del credits[at + 1 : at + size]
                    credits[at].artist_name = name
                    credits[at].billing = None
                    _numbered(credits)
                    rejoined += 1
                    changed.add(track.id)

            # The artist a record is filed under, the same way.
            before = seen.get("parted_album_artist")
            entry = record.get("album_artist")
            own = not (isinstance(entry, list) and entry and entry[0] in held) and _is_the_scanners(
                record, "album_artist", track.album_artist
            )
            if track.album_artist in cuts and own:
                first = cuts[track.album_artist][0]
                seen["parted_album_artist"] = [track.album_artist, first]
                track.album_artist = first
                record["album_artist"] = [entry[0] if isinstance(entry, list) and entry else "tag", first]
                touched = True
            elif isinstance(before, list) and len(before) == 2 and before[0] not in cuts:
                if own and track.album_artist == before[1]:
                    track.album_artist = before[0]
                    record["album_artist"] = [entry[0] if isinstance(entry, list) and entry else "tag", before[0]]
                seen.pop("parted_album_artist", None)
                touched = True

            if touched:
                if notes:
                    seen["parted"] = notes
                else:
                    seen.pop("parted", None)
                if seen:
                    record["_seen"] = seen
                else:
                    record.pop("_seen", None)
                track.scan_record = json.dumps(record, ensure_ascii=False)
                changed.add(track.id)
        db.flush()
    db.commit()
    return {"parted": parted, "joined": rejoined, "ids": changed}


def settle_joined_names(db: Session) -> dict:
    """Decide, over the whole library, which joined names are one act's
    and which are two artists': the ones an "&" joins (`keep_acts_whole`)
    and the ones a word does (`part_joined_names`). Returns how many songs
    were joined and parted, and the rows changed.

    Each rests on who the library credits apart, and each changes that:
    "Hale and Wren" shown as two artists is Hale named without Wren,
    which says something of "Hale & Finch". So they are run in turn until
    neither finds anything more, which a library that has not changed
    takes one turn to say.
    """
    found = {"joined": 0, "parted": 0, "ids": set()}
    for _ in range(4):
        acts = keep_acts_whole(db)
        words = part_joined_names(db)
        found["joined"] += acts["joined"] + words["joined"]
        found["parted"] += acts["parted"] + words["parted"]
        found["ids"] |= acts["ids"] | words["ids"]
        if not acts["ids"] and not words["ids"]:
            break
    return found


def _billed_keys(field: Optional[str]) -> frozenset:
    """The keys of the acts an artist field itself names: each name it is
    read as, and each stretch of it that may be one act's name."""
    lead = normalize_artist(field) if field else None
    if not lead:
        return frozenset()
    keys = {artist_key(normalize_artist_name(name)) for name in split_artist_names(lead)}
    keys |= {artist_key(stretch) for stretch, *_ in joined_names(lead)}
    keys |= {artist_key(normalize_artist_name(piece)) for piece in re.split(r"\s*[;/]\s*", lead) if piece.strip()}
    # And each name a word joins ("Marlow Finch and Ada Vale"), where the
    # library shows those to be two artists (`part_joined_names`).
    for name in split_artist_names(lead):
        keys |= {artist_key(normalize_artist_name(piece)) for piece, _, _ in word_joined(name)}
    keys.discard("")
    return frozenset(keys)


GUEST, BILLED, THEIRS = 0, 1, 2


def settle_billing(db: Session, track_ids: Iterable[int] = ()) -> int:
    """Say of each credit how the song bills it: a guest ("feat. Ada
    Vale", in the artist field or in the title), an act the song's own
    artist field names beside its artist ("Marlow Finch & Ada Vale"), or
    one the song is theirs to: its artist, or billed beside them on most
    of the record the song is on. Returns how many credits were settled.

    The Artists list is the artists a library has songs and records by.
    A record two people made is by both, and only one of them can be the
    name it is filed under: the other is listed for being billed through
    it. Billed on one song of somebody else's record, they are a guest in
    all but the way it is written, and are listed no more than one is.

    A single has no "most of the record": it is the song, and is theirs
    whom its artist field bills, whoever of them its album-artist tag
    files it under (a tag that names one artist says where the single is
    shelved, and is written that way of singles two people made as
    often as not). One song of a longer record that the library has
    nothing else of is not a single: its own tags say so (song 7, or
    one of 12), and whoever is billed on it is billed on one song of
    somebody's record, unless that record's album-artist tag names them.

    And a title has the last word on a guest: the artist field of "Salt
    (feat. Ada Vale)" may read "Marlow Finch, Ada Vale", as the files of
    some shops do, and Ada Vale is a guest on it all the same.

    Settled for the songs in `track_ids` (the ones a scan read) and for
    every credit nothing has settled yet, from the artist field each row
    keeps: no file is opened. What a record shows is then counted across
    the library, so that a song added to a record counts for the others.
    """
    ids = {track_id for track_id in track_ids} | {
        track_id for (track_id,) in db.query(TrackArtist.track_id).filter(TrackArtist.billing.is_(None)).distinct()
    }
    settled = 0
    cache: dict[Optional[str], frozenset] = {}
    for chunk in _chunks(sorted(ids)):
        credits_of: dict[int, list[TrackArtist]] = defaultdict(list)
        for credit in (
            db.query(TrackArtist)
            .filter(TrackArtist.track_id.in_(chunk))
            .order_by(TrackArtist.position.asc(), TrackArtist.id.asc())
        ):
            credits_of[credit.track_id].append(credit)
        rows = db.query(
            Track.id, Track.artist, Track.raw_artist, Track.scan_record, Track.title, Track.raw_title
        ).filter(Track.id.in_(chunk))
        for track_id, artist, raw_artist, text, title, raw_title in rows:
            field = raw_artist
            if text and '"artist_text"' in text:
                try:
                    record = json.loads(text)
                except (TypeError, ValueError):
                    record = {}
                field = (_noted_text(record) if isinstance(record, dict) else None) or raw_artist
            if field not in cache:
                cache[field] = _billed_keys(field)
            named = cache[field]
            # Who the title itself calls a guest, as it writes them.
            featured = [_spaced(found) for found in dict.fromkeys(guest_lists(title) + guest_lists(raw_title))]
            own = artist_key(artist) if artist else ""
            for index, credit in enumerate(credits_of.get(track_id, ())):
                key = artist_key(credit.artist_name)
                if index == 0 or key == own:
                    billing = THEIRS
                elif key in named and not (featured and any(_spaced(credit.artist_name) in found for found in featured)):
                    # Whether the record is theirs too is counted below.
                    billing = credit.billing if credit.billing in (BILLED, THEIRS) else BILLED
                else:
                    billing = GUEST
                if credit.billing != billing:
                    credit.billing = billing
                    settled += 1
        db.flush()

    # A record is theirs too who is billed on most of its songs, where it
    # has more than one.
    beside = (
        db.query(
            TrackArtist.id, TrackArtist.artist_name, TrackArtist.billing,
            Track.artist, Track.album, Track.file_path, Track.album_artist, Track.scan_record, Track.track_number,
            Track.raw_album,
        )
        .join(Track, Track.id == TrackArtist.track_id)
        .filter(TrackArtist.billing.in_((BILLED, THEIRS)), TrackArtist.position > 0)
        .all()
    )
    on_record: dict[tuple, list[tuple[int, int, bool]]] = defaultdict(list)
    albums: set[str] = set()
    for credit_id, name, billing, artist, album, path, album_artist, text, number, own_album in beside:
        key = artist_key(name)
        if key == (artist_key(artist) if artist else ""):
            continue
        record_key = (album_folder_of(path or ""), spelling_key(album)) if album else None
        theirs = _record_names(key, album_artist, text) or not (own_album and _one_of_a_longer_record(number, text))
        on_record[(key, record_key)].append((credit_id, billing, theirs))
        if album:
            albums.add(album)
    sizes: Counter = Counter()
    for chunk in _chunks(sorted(albums)):
        for album, path in db.query(Track.album, Track.file_path).filter(Track.album.in_(chunk)):
            sizes[(album_folder_of(path or ""), spelling_key(album))] += 1
    changes: dict[int, list[int]] = {BILLED: [], THEIRS: []}
    for (_, record_key), credits in on_record.items():
        size = sizes.get(record_key, 0) if record_key else 0
        for credit_id, billing, named in credits:
            if size > 1:
                wanted = THEIRS if len(credits) * 2 > size else BILLED
            else:
                # A record of one song has no "most of it": it is theirs
                # too, unless it is one song of a longer record.
                wanted = THEIRS if named else BILLED
            if billing != wanted:
                changes[wanted].append(credit_id)
    for wanted, credit_ids in changes.items():
        for chunk in _chunks(credit_ids):
            db.query(TrackArtist).filter(TrackArtist.id.in_(chunk)).update({TrackArtist.billing: wanted}, synchronize_session=False)
            settled += len(chunk)
    db.commit()
    return settled


def _one_of_a_longer_record(number: Optional[int], text: Optional[str]) -> bool:
    """Whether a song that names its record is, by its own tags, one of a
    longer record's: not its first song, or one of more than one; and not
    where those tags call the release a single, which is its song and
    the versions of it. (A song whose tags name no album is on no record
    that it knows of: a number in front of it is its place in somebody's
    folder.)"""
    try:
        record = json.loads(text) if text else {}
    except (TypeError, ValueError):
        record = {}
    seen = _seen(record) if isinstance(record, dict) else {}
    release = seen.get("release")
    if isinstance(release, dict) and release.get("kind") == "single":
        return False
    total = seen.get("track_total")
    return bool((isinstance(total, int) and total > 1) or (number and number > 1))


def _record_names(key: str, album_artist: Optional[str], text: Optional[str]) -> bool:
    """Whether the record a song is on is, by its own tags, also the
    artist's whose key this is: its album-artist tag names them beside
    the one it is filed under ("Marlow Finch & Ada Vale")."""
    if not album_artist:
        return False
    if not text or ('"album_artist_text"' not in text and '"parted_album_artist"' not in text):
        return False
    try:
        record = json.loads(text)
    except (TypeError, ValueError):
        return False
    seen = _seen(record) if isinstance(record, dict) else {}
    written = seen.get("album_artist_text")
    if isinstance(written, str) and key in _billed_keys(written):
        return True
    filed_as = seen.get("parted_album_artist")
    return isinstance(filed_as, list) and bool(filed_as) and key in _billed_keys(str(filed_as[0]))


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


def _share_a_song(one: list[Track], other: list[Track]) -> bool:
    """Whether two sets of songs have one in common, in any version: an
    album and its single do (the single is a song of the album, and its
    remixes), and the two discs of one record do not."""
    songs = {_song_of(track.title) for track in one if track.title}
    return any(track.title and _song_of(track.title) in songs for track in other)


# What a file's tags say of the release it is from (`metadata._release`):
# its MusicBrainz id, its barcode or catalogue number, what kind of release
# it is, what it was ripped from, how many discs it has.
_RELEASE_MARKS = ("id", "code", "kind", "media", "discs")


def _mark(rows: list[Track], seen: dict[int, dict], name: str):
    """What most of these songs' tags say of their release, for one of
    `_RELEASE_MARKS`; None where most say nothing."""
    counted: Counter = Counter()
    for track in rows:
        release = seen.get(track.id, {}).get("release")
        counted[release.get(name) if isinstance(release, dict) else None] += 1
    return counted.most_common(1)[0][0] if counted else None


def _a_run_from_the_first(rows: list[Track]) -> bool:
    """Whether these songs are a record from its first song on, with no
    gap: every place from 1 to the last on each disc, and the discs from
    the first."""
    by_disc: dict[int, set[int]] = defaultdict(set)
    for track in rows:
        if not track.track_number:
            return False
        by_disc[track.disc_number or 1].add(track.track_number)
    if sorted(by_disc) != list(range(1, len(by_disc) + 1)):
        return False
    return all(numbers == set(range(1, len(numbers) + 1)) for numbers in by_disc.values())


def _the_same_files(part: list[Track], whole: list[Track]) -> bool:
    """Whether most of `part` are the very files `whole` has at the same
    places, over again: as many bytes. (Where a size was never noted,
    nothing says they are not.)"""
    at = {(track.disc_number or 1, track.track_number): track.file_size for track in whole if track.track_number}
    same = 0
    for track in part:
        other = at.get((track.disc_number or 1, track.track_number))
        if not track.file_size or not other or track.file_size == other:
            same += 1
    return same * 2 > len(part)


def _a_copy_of(part: list[Track], whole: list[Track], seen: dict[int, dict], apart: bool = False) -> bool:
    """Whether `part` is a second copy of some of `whole`'s files and no
    release of its own: every song of it is the same title at the same
    place there, and it is the whole of it over again, or its tags say
    nothing else of the release than the other's do: as many songs, and
    no other number of discs, barcode, kind, or thing it was ripped from.

    (A single whose song opens the album is the same title at the same
    place too, and its tags count one song where the album's count
    eleven. A record that is song for song the first disc of a longer
    edition says "one disc", or carries another barcode.)

    And where the tags say none of that, the files may, of songs that
    lie `apart` in a folder of their own. The shorter edition of a
    record is the record from its first song up to where that edition
    ends, in files of its own; a second copy of some of a record's files
    is those files again, byte for byte, or songs picked out of the
    middle of it, or one song. (In the record's own folder a second file
    for a song is a second file for it: the same song in another format
    lies there, and is no edition.)"""
    at = {(track.disc_number or 1, track.track_number): spelling_key(track.title or "") for track in whole if track.track_number}
    if not all(
        track.track_number and at.get((track.disc_number or 1, track.track_number)) == spelling_key(track.title or "")
        for track in part
    ):
        return False
    if len(_places(part)) >= len(at):
        return True
    known = [track for track in whole if track.id in seen]
    total = _most(seen[track.id].get("track_total") for track in part if track.id in seen)
    if total != _most(seen[track.id].get("track_total") for track in known):
        return False
    # (Tags that say nothing of the release say nothing against it: a
    # stray second copy of a song, from somewhere else, rarely has them.)
    for name in _RELEASE_MARKS:
        here, there = _mark(part, seen, name), _mark(known, seen, name)
        if here is not None and there is not None and here != there:
            return False
    if apart and len(part) > 1 and _a_run_from_the_first(part) and not _the_same_files(part, whole):
        # (Unless its own tags count more songs than it has: then it is
        # some of a record, and says so.)
        return not (total is None or total == len(_places(part)))
    return True


def _declared_size(rows: list[Track], seen: dict[int, dict]) -> int:
    """How many songs a release has: what its tags say, else what is here."""
    total = _most(seen[track.id].get("track_total") for track in rows)
    return total if isinstance(total, int) and total >= len(rows) else len(rows)


def _by_its_size(album: str, size: int, kind: Optional[str] = None) -> str:
    """A name for the smaller of two releases called the same, as shops
    write it: a single has up to three songs and an EP up to six. (Not
    where its own tags call it an album.)"""
    if size <= 3 and kind != "album":
        return f"{album} - Single"
    if size <= 6 and kind != "album":
        return f"{album} - EP"
    return f"{album} ({size} songs)"


def _names_for(
    album: str, rows: list[Track], seen: dict[int, dict], main_year, main_kind=None, by_size: bool = True
) -> list[str]:
    """What the smaller of two releases under one name may be called,
    the best first: by the kind of release its own tags say it is
    ("Single", "EP") where the larger's do not say the same of itself, by
    its year where the two are years apart, by its size where nothing
    says more."""
    names: list[str] = []
    kind = _mark(rows, seen, "kind")
    if kind == "single" and kind != main_kind:
        names.append(f"{album} - Single")
    elif kind == "ep" and kind != main_kind:
        names.append(f"{album} - EP")
    year = _most(track.year for track in rows)
    if year and main_year and year != main_year:
        names.append(f"{album} ({year})")
    if by_size:
        names.append(_by_its_size(album, _declared_size(rows, seen), kind))
    return names


def _rename_release(rows: list[Track], name: str) -> int:
    for track in rows:
        track.album = name
        _patch_record(track, album=("release", name))
    return len(rows)


def _has_its_places(rows: list[Track], seen: dict[int, dict]) -> bool:
    """Whether every song of these has a place of its own: by its tag, or
    by the number in its file's name (which `settle_places` then uses)."""
    numbered = [track for track in rows if track.track_number]
    if len(_places(rows)) == len(numbered):
        return True
    by_name = [(track.disc_number or 1, seen[track.id].get("name_track")) for track in rows]
    return all(isinstance(number, int) and number > 0 for _, number in by_name) and len(set(by_name)) == len(by_name)


def _part_kinds(kinds: list[list[Track]], records: dict[int, dict], seen: dict[int, dict], taken: set[str]) -> int:
    """Part the sets of songs one folder holds under one name, where they
    are two releases: see `_releases_in_one_folder`."""
    # The release with the most songs first; what does not clash with it
    # is part of it (the second disc, with a total of its own).
    ordered = sorted(kinds, key=lambda kind: (-_declared_size(kind, seen), -len(kind), kind[0].file_path))
    main = list(ordered[0])
    others: list[list[Track]] = []
    for kind in ordered[1:]:
        if _places(kind) & _places(main):
            others.append(kind)
        else:
            main.extend(kind)
    album = _most(track.album for track in main)
    main_year = _most(track.year for track in main)
    changed = 0
    for kind in others:
        if not _has_its_places(kind, seen):
            continue
        if not _share_a_song(main, kind):
            continue
        if not all(_is_the_scanners(records[track.id], "album", track.album) for track in kind):
            continue
        year = _most(track.year for track in kind)
        differs = bool(year and main_year and year != main_year)
        if not differs and _a_copy_of(kind, main, seen):
            continue
        names = _names_for(album, kind, seen, main_year, _mark(main, seen, "kind"))
        name = next((name for name in names if spelling_key(name) not in taken), None)
        if not name:
            continue
        taken.add(spelling_key(name))
        changed += _rename_release(kind, name)
    return changed


def _releases_in_one_folder(rows: list[Track], taken: set[str]) -> int:
    """Two releases in one folder under one name: an album and the single
    a music manager filed with it. Returns how many rows' album changed.

    Only where songs still claim the same places once the files' names
    and the folders have been heard (`settle_places`), and the tags
    themselves part them: the number of songs each says its release has
    ("1/11" beside "1/3"), or some lying in disc folders and some loose
    beside those; and where those say nothing, what else the tags say of
    the release: its id, its barcode or catalogue number, its kind, what
    it was ripped from, its number of discs (one at a time, the most
    telling first, and the first that parts them is used). And only where
    the two have a song in common, which two releases of one title do and
    the discs of one record do not. The larger keeps the name; the other
    is called what `_names_for` finds.
    """
    if len(_places(rows)) == len([track for track in rows if track.track_number]):
        return 0
    records = {track.id: _record_of(track) for track in rows}
    seen = {track.id: _seen(records[track.id]) for track in rows}
    folder = album_folder_of(rows[0].file_path)
    in_discs = {track.id: str(Path(track.file_path).parent) != folder for track in rows}
    mixed = len(set(in_discs.values())) > 1

    for mark in (None, *_RELEASE_MARKS):
        kinds: dict = defaultdict(list)
        for track in rows:
            if mark is None:
                key = (in_discs[track.id] if mixed else False, seen[track.id].get("track_total"))
            else:
                release = seen[track.id].get("release")
                key = release.get(mark) if isinstance(release, dict) else None
            kinds[key].append(track)
        if len(kinds) < 2:
            continue
        changed = _part_kinds(list(kinds.values()), records, seen, taken)
        if changed:
            return changed
    return 0


def separate_releases_in_folders(db: Session, folders: Iterable[str]) -> int:
    """Keep apart two releases that lie in one folder under one name (see
    `_releases_in_one_folder`). Returns how many rows' album changed.

    After `settle_places`: where the files' own numbers give every song a
    place, or the disc folders do, the songs are one record as its files
    say, and there is nothing to part.
    """
    wanted = {folder for folder in folders if folder}
    changed = 0
    for rows in _rows_by_album_folder(db, wanted).values():
        groups: dict[str, list[Track]] = defaultdict(list)
        for track in rows:
            if track.album:
                groups[spelling_key(track.album)].append(track)
        taken = set(groups)
        for group in list(groups.values()):
            changed += _releases_in_one_folder(group, taken)
    db.commit()
    return changed


def separate_releases(db: Session, folders: Iterable[str], within: Optional[str] = None) -> int:
    """Keep apart two releases that the tags call by one name. Returns how
    many rows changed.

    Where two album folders hold the same album of the same artist and
    both claim the same places (each has a track 1), they are two releases
    and not two halves of one. The folder with more songs keeps the name.
    Each other one takes the name its own folder gives it, when that is a
    different name (a single filed as "Night Drive" whose tag says the
    album it later appeared on), or the kind of release its own tags say
    it is ("Night Drive - Single", "Night Drive - EP"), or the title with
    its year, when the two are years apart, or a name by its size where
    it has a song in common with the larger, as an album's single has. A
    second copy of some of the record's files is none of these
    (`_a_copy_of`). With nothing to go on they stay together, as they
    always were.

    A folder that says it is a later disc of the record ("Night Drive
    Disc 2", beside "Night Drive") is that disc, whatever its tags count.

    Two releases in one folder are another pass's, once every song has
    its place: `separate_releases_in_folders`.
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
            seen = {track.id: _seen(records[track.id]) for track in rows}

            # A later disc, by its folder's own word.
            discs = {seen[track.id].get("folder_disc") for track in rows}
            disc = next(iter(discs)) if len(discs) == 1 else None
            if isinstance(disc, int) and disc > 1 and not any((track.disc_number or 1) == disc for track in by_folder[main]):
                if all(_is_the_scanners(records[track.id], "disc_number", track.disc_number) for track in rows):
                    for track in rows:
                        track.disc_number = disc
                        _patch_record(track, disc_number=("folder", disc))
                    changed += len(rows)
                continue

            if not all(_is_the_scanners(records[track.id], "album", track.album) for track in rows):
                # Someone named these by hand: theirs to keep.
                continue
            own = _most(seen[track.id].get("folder_album") for track in rows)
            if own and spelling_key(own) not in taken:
                names = [own]
            else:
                both = {**seen, **{track.id: _seen(_record_of(track)) for track in by_folder[main]}}
                # A second copy of the record's folder, or of part of it,
                # is no release, whatever it would be called.
                copy = _a_copy_of(rows, by_folder[main], both, apart=True)
                shared = not copy and _share_a_song(by_folder[main], rows)
                names = [] if copy and not (year and main_year and year != main_year) else _names_for(
                    album, rows, both, main_year, _mark(by_folder[main], both, "kind"), by_size=shared
                )
            owner = record_artist(rows[0])
            name = None
            for candidate in names:
                if spelling_key(candidate) in taken:
                    continue
                elsewhere = [
                    track
                    for track in db.query(Track).filter(Track.album == candidate).all()
                    if spelling_key(record_artist(track)) == spelling_key(owner)
                    and album_folder_of(track.file_path) != folder
                    and (not within or (track.file_path or "").startswith(within))
                ]
                if not elsewhere:
                    name = candidate
                    break
                # (That name is another record's already.)
            if not name:
                continue
            taken.add(spelling_key(name))
            changed += _rename_release(rows, name)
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
