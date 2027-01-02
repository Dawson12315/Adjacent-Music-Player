"""From a file's tags, name and folders to the fields a track row holds.

One function, used by the scanner for new files, for re-reads of edited
files, and by the repair scripts, so every path through the system agrees on
what a track is called.

The order of trust is the same for every field: the tag, then the file's
name, then what the tagged files beside it agree on, then its folders. A tag
that is present wins outright; the rest only ever fill what the tag left
out. A tag that is only a placeholder ("Unknown Artist", "Track 5") is a tag
that is not there.

The name and the folders are not read apart from the rest: each is read
with what the others say (see `filename_metadata`), so a name's fields are
told apart by the folder's artist, the tags of the file and of the files
beside it, and the artists the library has. Where a name's artist rests on
nothing but the order its fields stand in, the source says so ("filename
order"), so the rows that were a best guess can be counted and found.
"""

import re
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable, Optional

from app.services.filename_metadata import (
    VARIOUS_ARTISTS,
    FolderContext,
    FolderParts,
    is_various_name,
    parse_filename,
    parse_folders,
    partners_of,
    placeholder_kind,
    split_disc_suffix,
    strip_name_junk,
)
from app.services.genre_normalizer import normalize_genre
from app.services.metadata_normalizer import (
    normalize_album,
    normalize_artist,
    normalize_artist_list,
    normalize_artist_name,
    normalize_genre_list,
    normalize_primary_artist,
    normalize_title,
    title_guests,
)
from app.utils.artist_parsing import extract_featured_artists, split_artist_names, split_guest_names

# What a ripper, a phone or a tagger writes when it does not know.
_PLACEHOLDER_ARTISTS = {
    "unknown artist", "unknown artists", "unknown", "<unknown>", "[unknown]",
    "(unknown)", "unknown interpret", "unbekannter interpret", "artista desconocido",
    "artiste inconnu", "no artist", "n/a", "none", "null", "artist", "untitled artist",
}
_PLACEHOLDER_ALBUMS = {
    "unknown album", "unknown", "<unknown>", "[unknown]", "(unknown)",
    "unbekanntes album", "álbum desconocido", "album inconnu", "no album",
    "n/a", "none", "null", "album", "untitled album",
}
_PLACEHOLDER_TITLES = {"unknown", "<unknown>", "[unknown]", "unknown title", "unknown track", "n/a"}
# "Track 5", "Audio Track 05", "Track05": the ripper's name for a song it
# could not look up. The number is the position.
_PLACEHOLDER_TITLE_NUMBER = re.compile(r"^(?:audio\s*)?(?:track|titel|piste|pista)\s*#?\s*(\d{1,3})$", flags=re.IGNORECASE)

# The names a video site gives an artist's channel, which a converter then
# writes into the artist tag: "Tones And I - Topic", "TheWeekndVEVO".
_TOPIC_CHANNEL = re.compile(r"^(?P<name>.+?)\s+-\s+Topic$", flags=re.IGNORECASE)
_VEVO_CHANNEL = re.compile(r"^(?P<name>.*[a-z0-9])\s*VEVO$")

# Album-artist spellings that are safe to read as "Various Artists" on a
# track's own artist tag too; the rest ("Diverse", "Divers") are also names.
_VARIOUS_TRACK_ARTISTS = {"various artists", "various artist", "various", "va", "v.a.", "v/a", "<various>"}


@dataclass(frozen=True)
class FolderConsensus:
    """What the tagged files in one folder agree on, for the file among
    them whose own tags are silent."""

    album: Optional[str] = None
    artist: Optional[str] = None
    album_artist: Optional[str] = None
    year: Optional[int] = None


def _text(value) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _lowered(text: str) -> str:
    return " ".join(text.casefold().split())


def _key(text: Optional[str]) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", (text or "").casefold()).split())


def _squash(text: Optional[str]) -> str:
    return re.sub(r"[^\w]+", "", (text or "").casefold())


def meaningful_artist(value: Optional[str]) -> Optional[str]:
    """An artist tag, unless it is a placeholder."""
    text = _text(value)
    if text is None or _lowered(text) in _PLACEHOLDER_ARTISTS or placeholder_kind(text) in ("artist", "any"):
        return None
    return text


def meaningful_album(value: Optional[str]) -> Optional[str]:
    """An album tag, unless it is a placeholder."""
    text = _text(value)
    if text is None or _lowered(text) in _PLACEHOLDER_ALBUMS or placeholder_kind(text) in ("album", "any"):
        return None
    return text


_NUMBER_FOR_A_TITLE = re.compile(
    r"^(?:audio\s*)?(?:track|titel|title|piste|pista|faixa|spur|song|untitled|unknown)?[\s._#-]*\d{0,3}$",
    flags=re.IGNORECASE,
)


def is_placeholder_title(value: Optional[str]) -> bool:
    """Whether a title is no title: nothing, a number, or a ripper's
    "Track 05" for a song it could not name."""
    text = _text(value)
    return text is None or _lowered(text) in _PLACEHOLDER_TITLES or bool(_NUMBER_FOR_A_TITLE.match(text))


def is_placeholder_artist(value: Optional[str]) -> bool:
    text = _text(value)
    return text is not None and (_lowered(text) in _PLACEHOLDER_ARTISTS or placeholder_kind(text) in ("artist", "any"))


def _channel_name(artist: str) -> Optional[str]:
    match = _TOPIC_CHANNEL.match(artist) or _VEVO_CHANNEL.match(artist)
    return match.group("name").strip() if match else None


def _same_record(album: Optional[str], folder_album: Optional[str]) -> bool:
    """Whether an album name and a folder's name are the same record: equal,
    or one a longer way of writing the other ("Pulp Fiction" in a folder
    called "Pulp Fiction - Music from the Motion Picture")."""
    left, right = _key(album), _key(folder_album)
    if not left or not right:
        return False
    if left == right:
        return True
    shorter, longer = sorted((left, right), key=len)
    return len(shorter) >= 4 and longer.startswith(shorter + " ")


def folder_consensus(tagged: Iterable[dict], files_in_folder: int) -> FolderConsensus:
    """What a folder's tagged files agree on.

    `tagged` is one dict per file that has tags, with `album`, `artist`,
    `album_artist` and `year` as the tags gave them. A value counts when at
    least two files carry it, nobody carries a different one, and those
    files are at least half the folder: an album with a few untagged tracks,
    not a folder of unrelated downloads.
    """
    rows = list(tagged)

    def agreed(values: list) -> Optional[object]:
        if len(values) < 2 or len(values) * 2 < files_in_folder:
            return None
        keys = {_key(str(value)) for value in values}
        if len(keys) != 1:
            return None
        return Counter(values).most_common(1)[0][0]

    albums = [value for row in rows if (value := meaningful_album(row.get("album")))]
    album = agreed(albums)
    artists = [
        value
        for row in rows
        if (value := normalize_primary_artist(meaningful_artist(row.get("artist")) or ""))
    ]
    album_artists = [value for row in rows if (value := meaningful_artist(row.get("album_artist")))]
    years = [int(row["year"]) for row in rows if row.get("year")]
    return FolderConsensus(
        album=album,
        artist=agreed(artists),
        album_artist=agreed(album_artists),
        # A year belongs to a record: without an agreed album it says nothing.
        year=agreed(years) if album else None,
    )


def _credits_from_values(values: list[str], known=None) -> list[str]:
    """The credited acts of a tag with several values. Each value is one
    act, however it is punctuated ("Above & Beyond" next to "Zoë Johnston"),
    so nothing is cut at an ampersand or a comma; a guest written inside a
    value is still a guest."""
    names: list[str] = []
    seen: set[str] = set()
    for value in values:
        primary = normalize_artist_name(normalize_artist(value))
        for name in [primary] + [normalize_artist_name(guest) for guest in extract_featured_artists(value, known)]:
            if not name:
                continue
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            names.append(name)
    return names


def _credits_with_list(value: str, artists: list[str], listed: list[str], known=None) -> list[str]:
    """The credits of an artist field, read beside the file's own list of
    who the song is by (`artist_list`: several values, each one act).

    The field is the line a player shows and the list says how it is cut:
    a value of the list is one act, whatever is in it ("Hale & Wren"), and
    where every value of the list is written in the field, the list is the
    field's names ("Marlow Finchfeat.Ada Vale" is two). Whoever the list
    names and the field does not is a guest, as a title's "feat." is, but
    only where every name of the field is one of the list's: a list
    spelled another way ("Ада Вейл" beside "Ada Vale") adds nobody twice.
    The song's artist is the field's first name either way.
    """
    keys = {_key(name): name for name in listed}

    def named(name: str) -> bool:
        return _key(normalize_artist_name(name)) in keys or bool(known and known(name))

    read: list[str] = []
    for name in split_artist_names(normalize_artist(value) or "", named) + extract_featured_artists(value, named):
        name = normalize_artist_name(name)
        if name and _key(name) not in {_key(have) for have in read}:
            read.append(name)
    read = read or list(artists)
    have = {_key(name) for name in read}
    if have <= set(keys):
        return read + [name for key, name in keys.items() if key not in have]
    field = _key(value)
    places = {key: field.find(key) for key in keys}
    if all(key and place >= 0 for key, place in places.items()):
        return [keys[key] for key in sorted(keys, key=lambda key: places[key])]
    return read


# The words that join an act to another in an artist's name and are not
# cut at when the name is read ("&" and "," are; see `split_artist_names`).
_JOINED_TO_A_GUEST = re.compile(r"\s+(?:duet\s+with|with|and|x|vs\.?|versus|\+)\s+", flags=re.IGNORECASE)
# The same, without "and": a list of guests is cut at that word with more
# care than at the others (see `split_guest_names`).
_JOINED_TO_A_GUEST_BY_NAME = re.compile(r"\s+(?:duet\s+with|with|x|vs\.?|versus|\+)\s+", flags=re.IGNORECASE)


def uncredited(credits: Iterable[str], guests: Iterable[str]) -> list[str]:
    """The guests not yet among a song's credits. One is there already
    under another spelling of the name, or as one of the acts a credit
    joins ("Marlow Finch & Ada Vale" credits Ada Vale)."""
    have: set[str] = set()
    for name in credits:
        have.add(_key(name))
        have |= partners_of(name)
    missing: list[str] = []
    for guest in guests:
        key = _key(guest)
        if not key or key in have:
            continue
        have.add(key)
        missing.append(guest)
    return missing


def _library_has(context: Optional[FolderContext]):
    """Whether the library has an artist of a name, as a question to ask;
    None when there is no library to ask."""
    known = context.known if context else None
    if known is None:
        return None
    return known.has_act


def _one_act(value: str, known=None) -> list[str]:
    """The credits of a name known to be one act's (it has a folder of its
    own). Read as any artist's name is ("Beatles, The" is The Beatles), but
    where that reading would make several acts of it ("Hale & Wren"), the
    name is kept as it is written."""
    listed = normalize_artist_list(value, known)
    guests = extract_featured_artists(value, known)
    if len(listed) - len(guests) <= 1:
        return listed
    return _credits_from_values([value], known)


# What a converter leaves where it could not read a character.
_LOST_CHARACTER = "\ufffd"
_QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'})


def _mended(tagged: Optional[str], *spellings: Optional[str]) -> Optional[str]:
    """A tag value with lost characters, as one of `spellings` has it whole:
    the first that agrees with it in every other character. The tag itself
    when none does."""
    if not tagged or _LOST_CHARACTER not in tagged:
        return tagged
    lost = tagged.count(_LOST_CHARACTER)
    if sum(char.isalnum() for char in tagged) <= lost * 2:
        # Mostly lost: too little is left to say the two are the same name.
        return tagged
    shape = re.compile(
        "".join(".{1,2}" if char == _LOST_CHARACTER else re.escape(char) for char in tagged.translate(_QUOTES)),
        flags=re.IGNORECASE,
    )
    for spelling in spellings:
        if spelling and _LOST_CHARACTER not in spelling and shape.fullmatch(spelling.translate(_QUOTES)):
            return spelling
    return tagged


def resolve_track_fields(
    metadata: dict,
    file_path: str,
    base_path: Optional[str] = None,
    context: Optional[FolderContext] = None,
    siblings: Optional[FolderConsensus] = None,
) -> dict:
    """The row's fields for a file, given what its tags said.

    `metadata` is what `extract_track_metadata` returned (or a subset of
    it). `context` is the folder the file sits in and `siblings` what the
    tagged files there agree on; the scanner has both, and without them the
    file is read alone.

    Returns title, artist, album, genre, the credited `artists`, the
    `genres` list, the raw tag values, the positions, the year, and
    `sources`: where each field came from (tag / filename / siblings /
    folder / none), for the log and for the row.
    """
    stem = Path(file_path).stem
    siblings = siblings or FolderConsensus()

    raw_title = _text(metadata.get("title"))
    raw_artist = _text(metadata.get("artist"))
    raw_album_artist = _text(metadata.get("album_artist"))
    raw_album = _text(metadata.get("album"))
    raw_genre = _text(metadata.get("raw_genre")) or _text(metadata.get("genre"))

    tag_artist = meaningful_artist(raw_artist)
    tag_album_artist = meaningful_artist(raw_album_artist)
    tag_album = meaningful_album(raw_album)

    context = context or FolderContext(stems=(stem,))
    tagged_as = normalize_primary_artist(tag_artist or "") or None
    if not tagged_as and tag_album_artist and not is_various_name(tag_album_artist):
        tagged_as = normalize_primary_artist(tag_album_artist) or None
    folders = parse_folders(file_path, base_path, context, known_artist=tagged_as or siblings.artist)
    # A folder that may be the artist's own is not yet the album: the name
    # is read first, and may say which it is.
    name = parse_filename(
        file_path,
        replace(
            context,
            folder_artist=folders.artist or siblings.artist,
            folder_album=None if folders.possible_artist else (folders.album or siblings.album),
            possible_artist=folders.possible_artist,
            various=folders.various,
            folder_name=Path(file_path).parent.name,
        ),
        tags={"artist": tagged_as, "album_artist": tag_album_artist, "album": tag_album, "title": raw_title},
    )
    # A file a machine named ("ZOOM0007", "2019-08-30_07h41m26s") and
    # nobody tagged was not filed by anybody either: the folder it was
    # written into is not its artist or its record.
    unfiled = name.unnamed and not (tag_artist or tag_album_artist or tag_album or siblings.artist or siblings.album)
    if unfiled:
        folders = FolderParts(artist=None, album=None, disc_number=folders.disc_number)

    # A tag with a character lost to a bad conversion ("M\ufffdne Vintern") is
    # mended from the name or the folders, where they spell the same thing
    # whole. Nothing is guessed: every other character has to agree.
    tag_artist = _mended(tag_artist, name.artist, folders.artist, siblings.artist)
    tag_album_artist = _mended(tag_album_artist, name.artist, folders.artist, siblings.artist)
    tag_album = _mended(tag_album, name.album, folders.album, siblings.album)

    sources: dict[str, str] = {}

    # --- title ---------------------------------------------------------
    # A title tag that merely repeats the filename ("07 - Southern Messiah")
    # is no title at all; the name parser knows what to do with it.
    tagged_title = raw_title if raw_title and raw_title != stem.strip() else None
    tagged_title = _mended(tagged_title, name.title)
    placeholder_number = None
    if tagged_title:
        numbered = _PLACEHOLDER_TITLE_NUMBER.match(tagged_title)
        if numbered or _lowered(tagged_title) in _PLACEHOLDER_TITLES:
            placeholder_number = int(numbered.group(1)) if numbered else None
            # The file's name is used when it says more than the tag does:
            # anything but the same number over again ("05" beside "Track
            # 05"). A song can be called "7" or "1999".
            named = (name.title or "").strip()
            same_number = named.isdigit() and (placeholder_number is None or int(named) == placeholder_number)
            if named and not same_number and not _PLACEHOLDER_TITLE_NUMBER.match(named):
                tagged_title = None

    # A channel's name in the artist tag: the performer is in the channel's
    # name, or written out properly at the front of the title.
    channel = _channel_name(tag_artist) if tag_artist else None
    pasted_artist = None
    if tagged_title and " - " in tagged_title:
        head, _, tail = tagged_title.partition(" - ")
        head, tail = head.strip(), tail.strip()
        if head and tail:
            if channel:
                if _squash(head) == _squash(channel):
                    pasted_artist, tagged_title = head, tail
            elif tag_artist or tag_album_artist:
                # "Artist - Title" (or "Artist & Guest - Title") in the title
                # tag is a filename pasted by the tagger: the part after the
                # dash is the title.
                for prefix in (tag_artist, tag_album_artist):
                    if prefix and tagged_title.lower().startswith(prefix.lower()):
                        tagged_title = tail
                        break
            else:
                # No artist anywhere in the tags: "Ed Sheeran - Perfect" is
                # the artist and the title, unless the folders name another
                # artist (then it is a title with a dash in it).
                if name.artist:
                    is_artist = _key(head) == _key(name.artist)
                elif folders.artist:
                    is_artist = _key(head) == _key(folders.artist)
                else:
                    is_artist = True
                if is_artist:
                    pasted_artist, tagged_title = head, tail

    if tagged_title:
        title_source, title_value = "tag", strip_name_junk(tagged_title, tagged=True)
    else:
        title_source, title_value = "filename", (name.title or stem)
    title = normalize_title(title_value) or normalize_title(name.title or "") or stem
    sources["title"] = title_source

    # --- artist --------------------------------------------------------
    multi_valued = None
    if channel:
        if pasted_artist:
            artist_source, artist_value = "tag", pasted_artist
        elif name.artist and _squash(name.artist) == _squash(channel):
            artist_source, artist_value = "tag", name.artist
        else:
            artist_source, artist_value = "tag", channel
    elif tag_artist:
        artist_source, artist_value = "tag", tag_artist
        if isinstance(metadata.get("artists"), (list, tuple)) and len(metadata["artists"]) > 1:
            multi_valued = [str(value) for value in metadata["artists"] if _text(value)]
    elif tag_album_artist and not is_various_name(tag_album_artist):
        artist_source, artist_value = "album artist tag", tag_album_artist
    elif pasted_artist:
        artist_source, artist_value = "title tag", pasted_artist
    elif name.artist:
        artist_source, artist_value = ("filename" if name.settled else "filename order"), name.artist
    elif siblings.artist:
        artist_source, artist_value = "siblings", siblings.artist
    elif folders.artist:
        artist_source, artist_value = "folder", folders.artist
    elif folders.series and not re.search(r"\s[-–—]\s", name.title or ""):
        # Volumes of a series whose songs name nobody: the series is the
        # name of whoever made them, and each volume a record of theirs.
        # (A name with a dash in it may be naming who plays, and then
        # nobody is a better answer than the series.)
        artist_source, artist_value = "folder", folders.series
        folders = parse_folders(file_path, base_path, context, known_artist=folders.series)
    else:
        artist_source, artist_value = "none", None
    sources["artist"] = artist_source

    # A folder of its own names one act, however the name is punctuated
    # ("Hale & Wren"): the folder's name, or a name's artist that is it.
    one_act = (
        artist_value is not None
        and artist_source in ("folder", "filename", "filename order", "siblings")
        and folders.own_folder
        and _key(artist_value) == _key(folders.artist)
    )
    library_has = _library_has(context)
    if multi_valued:
        artists = _credits_from_values(multi_valued, library_has)
    elif one_act:
        artists = _one_act(artist_value, library_has)
    else:
        artists = normalize_artist_list(artist_value, library_has)
    listed = [
        name
        for name in (normalize_artist_name(str(value)) for value in (metadata.get("artist_list") or []) if _text(value))
        if name
    ]
    by_list = len(listed) > 1 and bool(artists) and artist_source == "tag" and not multi_valued and not channel
    if by_list:
        artists = _credits_with_list(artist_value, artists, listed, library_has)
    if artists and _lowered(artists[0]) in _VARIOUS_TRACK_ARTISTS:
        artists = [VARIOUS_ARTISTS] + artists[1:]
    artist = artists[0] if artists else None

    # Now that the artist is known, the folders are read once more: a folder
    # that carries nothing but the artist's name holds their loose songs.
    if artist and artist_source != "folder" and not unfiled:
        folders = parse_folders(file_path, base_path, context, known_artist=(artist, artist_value))
        if (
            not one_act
            and not multi_valued
            and folders.own_folder
            and artist_source in ("filename", "filename order", "siblings")
            and _key(artist_value) == _key(folders.artist)
        ):
            # The name's artist turned out to be the folder the file is in.
            artists = _one_act(artist_value, library_has) or artists
            artist = artists[0] if artists else artist

    # --- a record's artist and their guest ------------------------------
    # "Marlow Finch with Ada Vale" may be one act's name or two acts. On a
    # record whose own tag says it is Marlow Finch's, it is two: the song
    # is theirs, and whoever the name joins to them is a guest on it.
    # ("Marlow Finch duet with Ada Vale" says as much of itself, whoever
    # the record is filed under.)
    if artists and artist_source == "tag" and not multi_valued and not one_act and not by_list:
        first = _JOINED_TO_A_GUEST.search(artists[0])
        own = artists[0][: first.start()].strip() if first else ""
        theirs = bool(tag_album_artist) and _key(own) == _key(normalize_primary_artist(tag_album_artist))
        if own and (theirs or first.group(0).strip().casefold().startswith("duet")):
            # Whoever follows is read as a list of guests is: cut at the
            # words that join them, and not inside a name the library has.
            others = [
                normalize_artist_name(name)
                for part in _JOINED_TO_A_GUEST_BY_NAME.split(artists[0][first.end() :])
                for name in split_guest_names(part, _library_has(context))
            ]
            own = normalize_artist_name(own)
            artists = [own] + uncredited([own], [name for name in others if name] + artists[1:])
            artist = own

    # --- guests --------------------------------------------------------
    # Whoever the title credits ("Salt (feat. Ada Vale)") is a credit of the
    # song: the title loses the words and the song keeps the name. Only
    # beside an artist, so that a guest never stands as the song's artist.
    guests = title_guests(title_value, _library_has(context)) if artist else []
    artists = artists + uncredited(artists, guests)

    # --- album ---------------------------------------------------------
    suffix_disc = None
    if tag_album:
        # "Live Killers (Disc 2)": older taggers wrote the disc into the
        # album's name, which made every disc a record of its own.
        album_value, suffix_disc = split_disc_suffix(tag_album)
        album_source = "tag"
    elif name.album:
        album_source, album_value = "filename", name.album
    elif siblings.album:
        album_source, album_value = "siblings", siblings.album
    elif folders.album and not (
        name.loose
        and (artist_source in ("filename", "filename order") or not artist)
        and not folders.year
        and not folders.disc_number
        and not folders.various
        and (not folders.artist or _key(folders.artist) not in (_key(artist), _key(artist_value)))
    ):
        album_source, album_value = "folder", folders.album
    else:
        # (A folder of unnumbered "Someone - Something" names that nothing
        # above calls a record of theirs is a pile of loose songs, whatever
        # the folder is called.)
        album_source, album_value = "none", None
    sources["album"] = album_source
    album = normalize_album(album_value)

    # What the folders say counts for this file when they are about the
    # same record as its album.
    folder_is_this_record = album_source == "folder" or _same_record(album, folders.album)
    siblings_are_this_record = album_source == "siblings" or (
        siblings.album is not None and _key(album) == _key(normalize_album(siblings.album))
    )

    # --- album artist --------------------------------------------------
    # The record's artist, only when something says so. None here means the
    # album groups on the track artist, which is right for a normal album
    # and for a soundtrack filed under its composer's folder.
    album_artist = None
    if tag_album_artist:
        if is_various_name(tag_album_artist):
            album_artist = VARIOUS_ARTISTS
        else:
            album_artist = normalize_primary_artist(tag_album_artist)
        sources["album_artist"] = "tag"
    elif metadata.get("compilation") and album:
        album_artist = VARIOUS_ARTISTS
        sources["album_artist"] = "compilation flag"
    elif folders.various and album and folder_is_this_record:
        album_artist = VARIOUS_ARTISTS
        sources["album_artist"] = "folder"
    elif (
        folders.artist
        and album
        and folder_is_this_record
        and artist
        and artist_source in ("filename", "filename order")
        and _key(artist) != _key(folders.artist)
        and _key(artist) in partners_of(folders.artist)
    ):
        # A record two acts share, each with songs of its own: the pair,
        # as the folder writes them.
        album_artist = " ".join(folders.artist.split())
        sources["album_artist"] = "folder"
    elif siblings.album_artist and album and siblings_are_this_record:
        if is_various_name(siblings.album_artist):
            album_artist = VARIOUS_ARTISTS
        else:
            album_artist = normalize_primary_artist(siblings.album_artist)
        sources["album_artist"] = "siblings"
    else:
        sources["album_artist"] = "none"

    genres = normalize_genre_list(metadata.get("genre"))
    genre = genres[0] if genres else normalize_genre(metadata.get("genre"))

    # --- positions -----------------------------------------------------
    track_number = metadata.get("track_number")
    # "B1": the first song of a record's second side (see `parse_side`).
    side = _text(metadata.get("track_side"))
    if track_number:
        track_number, sources["track_number"] = int(track_number), "tag"
    elif name.track_number and not (folders.playlist and not album) and not (name.counted and title_source == "tag"):
        # (A number on a file in a playlist's folder is its place in the
        # list, not on a record.)
        track_number, sources["track_number"] = name.track_number, "filename"
    elif side:
        # Its place on its side, until the record's files are seen
        # together and counted through (`library_grouping.settle_places`).
        # A single's "A" and "B" are its first and second song.
        digits = "".join(char for char in side if char.isdigit())
        track_number = int(digits) if digits else ord(side[-1]) - ord("A") + 1
        sources["track_number"] = "side"
    elif placeholder_number:
        track_number, sources["track_number"] = placeholder_number, "tag"
    else:
        track_number, sources["track_number"] = 0, "none"

    if metadata.get("disc_number"):
        disc_number, sources["disc_number"] = metadata.get("disc_number"), "tag"
    elif name.disc_number:
        disc_number, sources["disc_number"] = name.disc_number, "filename"
    elif folders.disc_number:
        disc_number, sources["disc_number"] = folders.disc_number, "folder"
    elif suffix_disc:
        disc_number, sources["disc_number"] = suffix_disc, "album tag"
    else:
        disc_number, sources["disc_number"] = None, "none"

    # --- year ----------------------------------------------------------
    if metadata.get("year"):
        year, sources["year"] = int(metadata["year"]), "tag"
    elif folders.year and album and folder_is_this_record:
        # Before the name's: a year on a file's name may be the recording's
        # ("Salt (2011)"), the folder's is the record's.
        year, sources["year"] = folders.year, "folder"
    elif name.year and (album or name.loose):
        # (On a loose song, the year its own name gives it.)
        year, sources["year"] = name.year, "filename"
    elif folders.year and name.loose and not album and not folders.album and not folders.artist:
        # "1962/Marlow Finch - Salt": the year's shelf it was filed on.
        year, sources["year"] = folders.year, "folder"
    elif siblings.year and album and siblings_are_this_record:
        year, sources["year"] = siblings.year, "siblings"
    else:
        year, sources["year"] = None, "none"

    # What else the file said, kept for the passes that settle a record
    # once its files are seen together: the number in its name where the
    # tag's was used, the side its tag names, the record its folder names
    # where the tag names another, and the disc its folder is where the
    # tag says another.
    seen: dict = {}
    if name.track_number and not (folders.playlist and not album):
        seen["name_track"] = name.track_number
    if side:
        seen["side"] = side
    if album_source == "tag" and folders.album and not _same_record(album, folders.album):
        seen["folder_album"] = normalize_album(folders.album)
        if folders.year:
            seen["folder_year"] = folders.year
    if folders.disc_number and sources["disc_number"] == "tag" and folders.disc_number != disc_number:
        seen["folder_disc"] = folders.disc_number
    if guests:
        seen["title_guests"] = guests
    total = metadata.get("track_total")
    if isinstance(total, int) and total > 0 and album:
        # How many songs the tags say the release has: what tells an
        # album from its single where both lie in one folder under one
        # name (`library_grouping.separate_releases`).
        seen["track_total"] = total
    release = metadata.get("release")
    if isinstance(release, dict) and release and album:
        # What the tags say of the release the file is from, beyond its
        # name: what tells two releases apart that lie under one name,
        # and a second copy of a record from another edition of it.
        seen["release"] = release
    if (
        sources.get("album_artist") == "tag"
        and tag_album_artist
        and album_artist
        and album_artist != VARIOUS_ARTISTS
        and _key(tag_album_artist) != _key(album_artist)
    ):
        # The record's artist tag, where it names more than the one the
        # record is filed under ("Marlow Finch & Ada Vale"): the record
        # is theirs too (`library_grouping.settle_billing`).
        seen["album_artist_text"] = tag_album_artist
    if by_list:
        # The names with an "&" in them that the file's own list gives as
        # one act: the library's other songs by them are read the same
        # (`library_grouping.library_acts`).
        whole = {_key(name) for name in listed}
        acts_listed = [name for name in artists if "&" in name and _key(name) in whole]
        if acts_listed:
            seen["acts_listed"] = acts_listed
    if artist_value and "&" in artist_value and artist_value != raw_artist:
        # The name the artist was read from, where the row's artist tag
        # is not it (a file's name, a folder, the album-artist tag):
        # whether an "&" in it joins two artists or is part of one act's
        # name is settled once the library is seen whole
        # (`library_grouping.keep_acts_whole`).
        seen["artist_text"] = artist_value

    return {
        "seen": seen,
        "title": title,
        "artist": artist,
        "album": album,
        "genre": genre,
        "artists": artists,
        "genres": genres,
        "raw_title": raw_title,
        "raw_artist": raw_artist,
        "raw_album": raw_album,
        "raw_genre": raw_genre,
        "album_artist": album_artist,
        "raw_album_artist": raw_album_artist,
        "track_number": track_number,
        "disc_number": disc_number,
        "year": year,
        "compilation": bool(metadata.get("compilation")),
        "musicbrainz_recording_id": _text(metadata.get("musicbrainz_recording_id")),
        "sources": sources,
    }
