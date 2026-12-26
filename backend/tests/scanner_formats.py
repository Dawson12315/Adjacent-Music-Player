"""File-name formats the scanner was not written for, made at random.

`scanner_corpus.py` is a set of libraries designed by hand: each case in it
is there because someone thought of it, so a scanner can be fitted to it
case by case. This module is the check against that. It builds libraries
from pieces chosen at random (the order of the fields in a name, what
separates them, how tracks are numbered, what is bracketed on the end, how
spaces and capitals are written, how deep and in what shape the folders
are, which tags are present) and knows what each file is.

There are two parts, from different seeds:

* **seen**: for working on the scanner. Its misses may be read, and the
  scanner improved on them.
* **unseen**: every library in it uses at least one piece the seen part
  never uses. Nobody working on the scanner reads its misses, only its
  score. A change that lifts the seen score and not the unseen one is a
  rule written for a case, not a better reading of names.

Every name in here is invented.
"""

from __future__ import annotations

import random
import re
import shutil
import unicodedata
from typing import Optional
from dataclasses import dataclass, field
from pathlib import Path

from scanner_corpus import BLANKS, write_tags

SEEDS = {"seen": 20261225, "unseen": 4410977}

FIELDS = ("title", "artist", "album", "album_artist", "track", "disc", "year")

VARIOUS = "Various Artists"

# --- Names --------------------------------------------------------------------

ARTISTS = [
    "Marlow Finch", "The Paper Lanterns", "Hale & Wren", "Odessa Vale", "Unit 4",
    "7 Lanterns", "Dr. Vane", "Élan Vert", "Mary-Lou Carter", "K.O. Rivers",
    "Northern Static", "DJ Calloway", "Sister Juniper", "Stone, Frost & Vale",
    "1984 Club", "Lumen", "St. Averill", "O'Dell Brothers", "Tiny Atlas", "Måne",
    "The 45s", "Vanta", "Juno and the Tide", "Half-Light Society", "Колокол",
    "夜明けバンド", "Bo", "Ines Carvalho", "The Quiet Year", "Red Ochre",
]

TITLES = [
    "Glass Harbor", "Stay (With Me)", "3 Days Gone", "1999", "Don't Look Down",
    "99 Ways", "Río Abajo", "Slow Motion Riot", "Paper Moon, Paper Sun", "Intro",
    "Untitled", "Mr. Blue", "Half-Light", "Go!", "7", "Über", "夜明け", "Колокол",
    "A.M.", "No. 5", "Lanterns", "The Long Way Round", "Salt", "Outro",
    "Everything You Left", "Mercy, Mercy", "22", "Low Tide", "Kerosene Summer",
    "I", "Second Wind", "Hollow Crown", "Skylines & Sirens", "Wait for It",
    "Northbound", "Cold Open", "Interlude", "Small Hours", "Tell Me Twice",
    "Ghost Lights", "Runaway Weather", "10,000 Miles", "Ember", "Out of Reach",
]

ALBUMS = [
    "Low Tide Season", "Maps for the Drowned", "Volume One", "Greatest Hits",
    "1989 Was Loud", "Songs from the Third Floor", "II", "Blue",
    "Live at the Orpheum", "The Long Way Round", "Hôtel Minuit", "45 RPM",
    "Signals", "No Fixed Address", "Paper Cities", "After Hours, Before Dawn",
    "Demos & Daydreams", "Северный ветер", "Year Zero Club", "Tin Roof Hymns",
]

GENRES = ["Rock", "Jazz", "Electronic", "Folk", "Hip-Hop", "Classical"]


# --- Pieces: (what the seen part may use, what only the unseen part uses) ------


@dataclass(frozen=True)
class Pool:
    seen: tuple
    unseen: tuple


# What separates the fields of a name.
SEPARATORS = Pool(
    seen=(" - ", " - ", " - ", " – ", "_-_"),
    unseen=(" — ", " -- ", " ~ ", "  -  ", " _ ", " · "),
)

# A track number at the front of a name, with what follows it.
NUMBERS = Pool(
    seen=("{n:02d} ", "{n:02d} - ", "{n:02d}. ", "{n}. ", "{n:02d}_"),
    unseen=("{n:03d} ", "({n:02d}) ", "[{n:02d}] ", "{n:02d}) ", "#{n:02d} ", "{n} - ", "{n:02d}-", "{n:02d}.", "{n} ", "Track {n:02d} - "),
)

# Disc and track in one number.
DISC_NUMBERS = Pool(
    seen=("{d}-{n:02d} ", "{d}{n:02d} "),
    unseen=("{d}.{n:02d} ", "{d}-{n:02d} - ", "d{d}t{n:02d} ", "{d}x{n:02d} ", "CD{d}-{n:02d} ", "{d}{n:02d} - "),
)

# The folder a disc of a set sits in.
DISC_FOLDERS = Pool(
    seen=("CD{d}", "Disc {d}"),
    unseen=("Disc{d}", "CD {d:02d}", "disc_{d}", "Disk {d}", "Disc {d} of 2", "CD{d} - Side Stories"),
)

# Bracketed leftovers that are not part of the title.
DROPPED = Pool(
    seen=(" (Official Video)", " [Official Audio]", " (Lyrics)", " [HD]"),
    unseen=(" (Official Music Video)", " (Official Lyric Video)", " (Audio)", " [HQ]", " (Visualizer)", " [Lyrics]", " (HD)", " [Official Video]", " (320 kbps)", " [FLAC]", " (Video)"),
)

# Bracketed words that are part of the title: they say which recording it is.
KEPT = Pool(
    seen=(" (Live)", " (Acoustic)", " (Remastered 2011)", " (Radio Edit)"),
    unseen=(" [Demo]", " (Instrumental)", " (Live at the Orpheum)", " [Extended Mix]", " (2009 Remaster)", " (Reprise)", " (Part II)"),
)

# How the name is typed.
SPELLINGS = Pool(
    seen=("plain", "plain", "plain", "underscores", "lower"),
    unseen=("dots", "upper", "double-spaces", "decomposed", "padded"),
)

# Which tags the files carry.
TAGS = Pool(
    seen=("none", "none", "none", "title", "placeholders"),
    unseen=("artist+album", "half", "album"),
)

# The order of the fields in a name. "n" is a track number.
ALBUM_NAMES = Pool(
    seen=(("n", "title"), ("n", "artist", "title"), ("artist", "album", "n", "title"), ("artist", "n", "title"), ("title",)),
    unseen=(("n", "title", "artist"), ("album", "n", "title"), ("n", "artist", "album", "title"), ("artist", "year", "album", "n", "title"), ("artist", "title")),
)
LOOSE_NAMES = Pool(
    seen=(("artist", "title"), ("artist", "title"), ("title",)),
    unseen=(("title", "artist"), ("artist", "album", "title"), ("n", "artist", "title")),
)
COMPILATION_NAMES = Pool(
    seen=(("n", "artist", "title"), ("artist", "title")),
    unseen=(("n", "title", "artist"), ("artist", "n", "title")),
)

# Folders above the files; what they carry is in the braces.
ALBUM_FOLDERS = Pool(
    seen=("{artist}/{album}", "{artist}/{album} ({year})", "{artist} - {album}", "{album}"),
    unseen=(
        "{artist}/{year} - {album}", "{artist}/[{year}] {album}", "{artist}/{album} [{year}]",
        "{artist} - {album} ({year})", "{artist} - {year} - {album}", "{letter}/{artist}/{album}",
        "{genre}/{artist}/{album}", "{artist}/{artist} - {album}", "{artist}/Albums/{album}",
        "{year}/{artist} - {album}", "Music/{artist}/{album}", "{artist}/{album} ({year}) [FLAC]",
        "{album} ({year})", "{artist}/({year}) {album}", "{artist}/{year} {album}",
    ),
)
ARTIST_FOLDERS = Pool(
    seen=("{artist}",),
    unseen=("{letter}/{artist}", "{artist}/Singles", "{genre}/{artist}"),
)
COMPILATION_FOLDERS = Pool(
    seen=("Various Artists/{album}", "{album}"),
    unseen=("VA - {album} ({year})", "Compilations/{album}", "Various/{album} ({year})", "{genre}/Various Artists/{album}", "Various Artists - {album}"),
)
LOOSE_FOLDERS = Pool(
    seen=("", "Downloads"),
    unseen=("New Folder", "misc", "Road Trip Mix", "_unsorted", "2019 Playlist", "Singles"),
)

KINDS = ("album", "album", "album", "discs", "compilation", "loose", "loose", "artist")


# --- A generated library ----------------------------------------------------------


@dataclass
class Song:
    path: str
    tags: dict | None
    want: dict
    # Nothing on disk says what this file is: read either way, it is a guess.
    unsettled: bool = False
    # What the song is, whatever its file says: the tags of its twin in
    # the fully tagged copy of the library (see `build_library`).
    truth: dict = field(default_factory=dict)


@dataclass
class Library:
    name: str
    kind: str
    # The pieces it was made from, for reading a score by piece.
    pieces: dict
    songs: list[Song] = field(default_factory=list)


class _Draw:
    """Draws pieces for one library and notes whether any was unseen-only."""

    def __init__(self, rng: random.Random, part: str):
        self.rng = rng
        self.part = part
        self.unseen_used = 0

    def pick(self, pool: Pool):
        if self.part == "unseen" and self.rng.random() < 0.55:
            self.unseen_used += 1
            return self.rng.choice(pool.unseen)
        return self.rng.choice(pool.seen)


def _spell(text: str, spelling: str) -> str:
    if spelling == "underscores":
        return text.replace(" ", "_")
    if spelling == "dots":
        return text.replace(" ", ".")
    if spelling == "lower":
        return text.lower()
    if spelling == "upper":
        return text.upper()
    if spelling == "double-spaces":
        return text.replace(" ", "  ")
    if spelling == "decomposed":
        return unicodedata.normalize("NFD", text)
    if spelling == "padded":
        return f" {text} "
    return text


def _tags_for(state: str, index: int, identity: dict) -> dict | None:
    def tags(**given):
        base = {key: None for key in ("title", "artist", "album", "albumartist", "track", "disc", "date", "genre", "cover")}
        base.update(compilation=False, raw={})
        base.update(given)
        return base

    if state == "none":
        return None
    if state == "title":
        return tags(title=identity["title"])
    if state == "placeholders":
        return tags(title=f"Track {identity['track'] or index:02d}", artist="Unknown Artist", album="Unknown Album")
    if state == "artist+album":
        return tags(artist=identity["artist"], album=identity["album"])
    if state == "album":
        return tags(album=identity["album"])
    if state == "half":
        if index % 2:
            return None
        return tags(
            title=identity["title"], artist=identity["artist"], album=identity["album"],
            track=str(identity["track"]) if identity["track"] else None,
        )
    raise ValueError(state)


def _library(rng: random.Random, part: str, index: int) -> Library:
    draw = _Draw(rng, part)
    kind = rng.choice(KINDS)
    artist = rng.choice(ARTISTS)
    letter = next((char.upper() for char in artist if char.isalpha()), "A")
    genre = rng.choice(GENRES)

    spelling = draw.pick(SPELLINGS)
    separator = draw.pick(SEPARATORS)
    number = draw.pick(NUMBERS)
    tag_state = draw.pick(TAGS)
    extension = rng.choice(["mp3", "mp3", "flac", "m4a", "ogg"])

    disc_folder = None
    disc_number = None
    discs = 1
    # An artist's folder usually holds more than one record, and what the
    # records beside it are called is part of what a folder's name means.
    records = 1
    if kind in ("album", "discs"):
        folder = draw.pick(ALBUM_FOLDERS)
        names = draw.pick(ALBUM_NAMES)
        records = rng.choice([1, 2, 2, 3])
        if kind == "discs":
            discs = 2
            if rng.random() < 0.6:
                disc_folder = draw.pick(DISC_FOLDERS)
            else:
                disc_number = draw.pick(DISC_NUMBERS)
                if "n" not in names:
                    names = ("n", "title")
    elif kind == "compilation":
        folder = draw.pick(COMPILATION_FOLDERS)
        names = draw.pick(COMPILATION_NAMES)
    elif kind == "loose":
        folder = draw.pick(LOOSE_FOLDERS)
        names = draw.pick(LOOSE_NAMES)
    else:  # one artist's songs, straight in the artist's folder
        folder = draw.pick(ARTIST_FOLDERS)
        names = draw.pick(LOOSE_NAMES)

    # A name with no number in it keeps none.
    if kind in ("loose", "artist") and "n" in names and rng.random() < 0.5:
        names = tuple(part_ for part_ in names if part_ != "n") or ("title",)

    if part == "unseen" and draw.unseen_used == 0:
        # Every unseen library has at least one piece of its own.
        separator = rng.choice(SEPARATORS.unseen)
        draw.unseen_used += 1

    folder_has = {key for key in ("artist", "album", "year") if "{" + key + "}" in folder}
    name_has = set(names)
    various = kind == "compilation"
    one_artist = kind in ("album", "discs", "artist")

    library = Library(
        name=f"{part}-{index:03d}",
        kind=kind,
        pieces={
            "kind": kind, "folder": folder, "names": " ".join(names), "separator": separator, "number": number,
            "spelling": spelling, "tags": tag_state, "disc_folder": disc_folder, "disc_number": disc_number,
            "records": records,
        },
    )

    entries: list[dict] = []
    albums = rng.sample(ALBUMS, records)
    years = rng.sample(range(1968, 2025), records)
    for album, year in zip(albums, years):
        count = rng.randint(5, 8)
        titles = rng.sample(TITLES, count)
        artists = [artist] * count if one_artist else rng.sample(ARTISTS, count)
        # Loose files that carry an album in their names each carry their own.
        own_albums = rng.sample(ALBUMS, count) if kind == "loose" else [album] * count
        folder_text = folder.format(artist=artist, album=album, year=year, letter=letter, genre=genre)
        per_disc = (count + 1) // 2 if discs == 2 else count

        for position, title in enumerate(titles):
            disc = position // per_disc + 1 if discs == 2 else None
            track = position % per_disc + 1 if discs == 2 else position + 1
            song_artist = artists[position]
            song_album = own_albums[position]

            kept = draw.pick(KEPT) if rng.random() < 0.15 else ""
            dropped = draw.pick(DROPPED) if rng.random() < (0.5 if kind == "loose" else 0.1) else ""
            full_title = title + kept
            said = {"title": full_title, "artist": song_artist, "album": song_album, "year": str(year)}

            if "n" in names and names[0] == "n":
                style = disc_number if disc_number else number
                stem = style.format(n=track, d=disc or 1) + separator.join(said[part_] for part_ in names if part_ != "n")
            else:
                # A number between two fields is a field like the others.
                stem = separator.join(f"{track:02d}" if part_ == "n" else said[part_] for part_ in names)
            stem = _spell(stem + dropped, spelling)

            parts = [piece for piece in folder_text.split("/") if piece]
            if disc_folder:
                parts.append(disc_folder.format(d=disc))
            path = "/".join(parts + [f"{stem}.{extension}"])

            has_number = "n" in names
            identity = {
                "title": full_title,
                "artist": song_artist,
                "album": album if kind in ("album", "discs", "compilation") else None,
                "track": track if has_number else None,
            }
            entries.append(
                {
                    "path": path, "tags": _tags_for(tag_state, position + 1, identity), "title": full_title,
                    "artist": song_artist, "album": album, "song_album": song_album, "year": year,
                    "track": track, "disc": disc, "folder_text": folder_text, "records": records,
                }
            )

    # How much of each folder is tagged: at least two files and half the
    # folder, tagged alike, say what the untagged rest are.
    tagged_in: dict[str, list[int]] = {}
    for entry in entries:
        tally = tagged_in.setdefault(entry["path"].rpartition("/")[0], [0, 0])
        tally[1] += 1
        tally[0] += bool((entry["tags"] or {}).get("album") or (entry["tags"] or {}).get("artist"))

    has_number = "n" in names
    for entry in entries:
        tagged = entry["tags"] or {}
        tag_artist = tagged.get("artist") if tagged.get("artist") != "Unknown Artist" else None
        tag_album = tagged.get("album") if tagged.get("album") != "Unknown Album" else None
        some, total = tagged_in[entry["path"].rpartition("/")[0]]
        beside = tag_state == "half" and some >= 2 and some * 2 >= total
        beside_artist = beside and one_artist
        beside_album = beside and kind in ("album", "discs", "compilation")

        knows_artist = bool("artist" in name_has or "artist" in folder_has or tag_artist or beside_artist)
        knows_album = bool(kind != "loose" and ("album" in name_has or "album" in folder_has or tag_album or beside_album))
        want_artist = entry["artist"] if knows_artist else None
        want_album = entry["album"] if knows_album and kind != "artist" else None
        want = {
            "title": entry["title"],
            "artist": want_artist,
            "album": want_album,
            "album_artist": VARIOUS if various and want_album else want_artist,
            "track": entry["track"] if has_number or tagged.get("track") else None,
            # A disc written into the number only shows where the number
            # leads the name; in the middle of one it is a plain "01".
            "disc": entry["disc"] if (disc_folder or (disc_number and names[0] == "n")) else None,
            "year": entry["year"] if "year" in folder_has or "year" in name_has else None,
        }
        if tag_state == "placeholders" and not has_number:
            # "Track 03" in the title tag: a ripper's name for the third
            # song. Taking the number is right; so is taking none.
            match = re.match(r"Track (\d+)$", tagged.get("title") or "")
            want["track"] = (None, int(match.group(1))) if match else None
        if kind == "loose":
            # A folder of other people's songs: calling the folder their
            # album is not a misreading, nor is taking the album a name
            # carries.
            want["album"] = (None, entry["folder_text"] or None, entry["song_album"] if "album" in name_has else None)
            if entry["folder_text"]:
                # And a folder taken for a record of many people's songs is
                # filed as one.
                want["album_artist"] = (want["album_artist"], VARIOUS)

        if (
            kind == "compilation"
            and "n" not in name_has
            and not (tag_album or beside_album)
            and not re.search(r"[^\W\d_]", re.sub(r"\{\w+\}", "", folder))
        ):
            # The same folder seen from the other side: a record of many
            # people's songs whose names carry no numbers, in a folder that
            # says nothing but what it is called, is on disk a pile of
            # loose songs. Leaving it without an album is not a misreading
            # either.
            want["album"] = (want["album"], None)
            want["album_artist"] = (want["album_artist"], want_artist)

        # --- What nothing on disk settles. The truth is still wanted;
        # these are counted apart. ---
        unsettled = False
        says_artist = bool(tag_artist or beside_artist or "artist" in folder_has)
        if "artist" in name_has and "title" in name_has and not says_artist:
            # "Title - Artist" where every file is somebody else's:
            # nothing says which side the artist is on.
            if names.index("title") < names.index("artist") and not one_artist:
                unsettled = True
            # Three bare names in a row, each file's different: the one
            # in the middle may be an album or half a title.
            if kind == "loose" and "album" in name_has and "n" not in name_has:
                unsettled = True
        if kind == "artist" and "artist" not in name_has and not (tag_artist or beside_artist):
            # A folder of songs under the library, or under a folder
            # named for a genre: an artist's, or an album's.
            if folder in ("{artist}", "{genre}/{artist}"):
                unsettled = True
        if folder == "{artist}/{year} {album}" and records == 1 and not (tag_album or beside_album):
            # "2004 Low Tide Season", with no record beside it to show
            # that the year in front is a year.
            unsettled = True
        truth = {
            "title": entry["title"],
            "artist": entry["artist"],
            "album": entry["album"] if kind in ("album", "discs", "compilation") else None,
            "albumartist": VARIOUS if various else None,
            "track": str(entry["track"]),
            "disc": str(entry["disc"]) if entry["disc"] else None,
            "date": str(entry["year"]),
            "genre": None, "cover": None, "compilation": False, "raw": {},
        }
        library.songs.append(Song(path=entry["path"], tags=entry["tags"], want=want, unsettled=unsettled, truth=truth))

    # Two files of one library never share a path.
    seen_paths = set()
    library.songs = [song for song in library.songs if not (song.path in seen_paths or seen_paths.add(song.path))]
    return library


def libraries(part: str, count: int = 150) -> list[Library]:
    rng = random.Random(SEEDS[part])
    return [_library(rng, part, index) for index in range(count)]


# --- Building -----------------------------------------------------------------


def build_library(library: Library, root: Path, tagged: bool = False) -> Path:
    """The library on disk. `tagged` makes its twin: the same files under
    the same names, every one of them fully tagged. What the server shows
    for the twin is what it would show if it had read the names and the
    folders perfectly, spelling and all (see `score`)."""
    base = root / library.name
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
    for song in library.songs:
        target = base / song.path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BLANKS / f"untagged{target.suffix.lower()}", target)
        write_tags(target, song.truth if tagged else song.tags)
    return base


def build(root: Path, part: str, count: int = 150, tagged: bool = False) -> list[Library]:
    root.mkdir(parents=True, exist_ok=True)
    made = libraries(part, count)
    for library in made:
        build_library(library, root, tagged)
    return made


# --- Scoring ------------------------------------------------------------------


def squash(value) -> str:
    """A name with its spelling taken out: no capitals, accents written
    one way, nothing but letters and digits. The formats differ in how a
    name is typed; the score is about which field it was read as."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    return "".join(char for char in text if char.isalnum())


def _as_tagged(name: Optional[str]) -> Optional[str]:
    """The artist the server shows for a file whose tag carries this name.
    It credits "A & B" as two acts unless it knows the pair; a name read
    off a file is held to the same, not to more."""
    if not name:
        return name
    # Imported here: building the libraries needs nothing of the server,
    # scoring them does. A score taken without it would be a different
    # score, so this fails loudly if the server cannot be loaded.
    from app.services.metadata_normalizer import normalize_primary_artist

    return normalize_primary_artist(name) or name


def field_right(name: str, want, got) -> bool:
    if isinstance(want, tuple):
        return any(field_right(name, option, got) for option in want)
    if name in ("artist", "album_artist") and want and squash(_as_tagged(want)) == squash(got):
        return True
    if name == "disc":
        return (want or 1) == (got or 1)
    if name in ("track", "year"):
        return (want or None) == (got or None)
    return squash(want) == squash(got)


def _knowable(want) -> bool:
    return any(option is not None for option in want) if isinstance(want, tuple) else want is not None


def score(made: list[Library], rows_by_library: dict[str, dict], twin: dict[str, dict] | None = None) -> dict:
    """Totals over a part: per field, songs wholly right, and the two ways
    an artist can be wrong. `rows_by_library` is library name -> {relative
    path -> what the API reports}.

    `twin` is the same for the fully tagged copy of the part. Where a name
    can be known from the files, what the server shows for the tagged twin
    is right too: a name read off a file is held to what a tag would have
    given (the same spelling rules, the same crediting), not to more."""
    fields = {name: [0, 0] for name in FIELDS}
    whole = [0, 0]
    settled = [0, 0]
    wrong_artist = 0
    missing_artist = 0
    unsettled = 0
    misses = []
    by_piece: dict[tuple[str, str], list[int]] = {}

    for library in made:
        rows = {unicodedata.normalize("NFC", path): row for path, row in rows_by_library.get(library.name, {}).items()}
        tagged_rows = {
            unicodedata.normalize("NFC", path): row for path, row in ((twin or {}).get(library.name) or {}).items()
        }
        for song in library.songs:
            got = rows.get(unicodedata.normalize("NFC", song.path))
            tagged = tagged_rows.get(unicodedata.normalize("NFC", song.path))
            right = True
            for name in FIELDS:
                fields[name][1] += 1
                want = song.want[name]
                value = None if got is None else got.get(name)
                as_tagged = (
                    got is not None
                    and tagged is not None
                    and name in ("title", "artist", "album", "album_artist")
                    and _knowable(want)
                    and squash(tagged.get(name)) == squash(value)
                )
                if got is not None and (field_right(name, want, value) or as_tagged):
                    fields[name][0] += 1
                else:
                    right = False
                    misses.append({"library": library.name, "path": song.path, "field": name, "want": want, "got": value, "pieces": library.pieces})
            whole[1] += 1
            whole[0] += right
            if song.unsettled:
                unsettled += 1
            else:
                settled[1] += 1
                settled[0] += right
            got_artist = None if got is None else got.get("artist")
            artist_as_tagged = (
                tagged is not None and _knowable(song.want["artist"]) and squash(tagged.get("artist")) == squash(got_artist)
            )
            if got_artist and not (field_right("artist", song.want["artist"], got_artist) or artist_as_tagged):
                wrong_artist += 1
            elif song.want["artist"] and not got_artist:
                missing_artist += 1
            for piece, value in library.pieces.items():
                if value is None:
                    continue
                tally = by_piece.setdefault((piece, str(value)), [0, 0])
                tally[1] += 1
                tally[0] += right

    return {
        "fields": {name: {"right": right, "total": total} for name, (right, total) in fields.items()},
        "songs": {"right": whole[0], "total": whole[1]},
        "settled": {"right": settled[0], "total": settled[1]},
        "unsettled": unsettled,
        "wrong_artist": wrong_artist,
        "missing_artist": missing_artist,
        "by_piece": {f"{piece}={value}": {"right": right, "total": total} for (piece, value), (right, total) in sorted(by_piece.items())},
        "misses": misses,
    }
