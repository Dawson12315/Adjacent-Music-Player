"""Reading tags from an audio file.

One reader for every container: `tag_reader` (Adjacent's own, with no
dependency) hands ID3 frames, MP4 atoms and Vorbis comments over under the
same names, so an .m4a is read exactly like a .flac. (It was not: the reader
asked for TIT2/title only, which MP4 files do not have, so every .m4a was
imported untagged and lived on its filename alone.)

A tag that is missing is reported as None, never as the filename: the scanner
owns the fallbacks and needs to know which fields the file actually carries.

Beyond the ordinary tags the reader knows the places older libraries keep
theirs: APE tags on an MP3 (Winamp, foobar2000), the RIFF INFO list of a WAV
(recorders, old rippers), Vorbis comments under their other names ("ALBUM
ARTIST", "YEAR"), and ID3 text declared Latin-1 that is really UTF-8, Windows
Cyrillic or Windows Latin (see `repair_legacy_text`).
"""

import os
import re
import struct
import unicodedata
from pathlib import Path

from app.services.tag_reader import FRONT_COVER, AudioFile, UnreadableAudio, read_ape_items, read_audio
from app.utils.files import converted_extension

# Names tried in order: the one every container shares, then the others a
# Vorbis comment is written under.
_TITLE_KEYS = ("title",)
_ARTIST_KEYS = ("artist",)
_ALBUM_ARTIST_KEYS = ("albumartist", "album artist", "album_artist", "ensemble")
_ALBUM_KEYS = ("album",)
_GENRE_KEYS = ("genre",)
_TRACK_KEYS = ("tracknumber", "track")
_DISC_KEYS = ("discnumber", "disc")
# The release date first; the original date only when that is all there is.
_DATE_KEYS = ("date", "year", "originaldate", "originalyear")
_COMPILATION_KEYS = ("compilation",)
# The recording's MusicBrainz id, which Picard and its kin write under the
# name "track id". A file that carries it needs no search to be identified.
_RECORDING_ID_KEYS = ("musicbrainz_trackid",)

# Who a song is by, one by one, where a tagger wrote that beside the one
# line a player shows (Picard's ARTISTS next to ARTIST).
_ARTIST_LIST_KEYS = ("artists", "txxx:artists")
# What says which release a file is from. Two files of one release carry
# the same; an album and the single filed beside it do not.
_RELEASE_ID_KEYS = ("musicbrainz_albumid", "txxx:musicbrainz album id")
_RELEASE_CODE_KEYS = (
    "barcode", "upc", "txxx:barcode", "txxx:upc",
    "catalognumber", "catalog", "catalog #", "txxx:catalognumber", "txxx:catalog", "txxx:catalog #",
)
_RELEASE_TYPE_KEYS = (
    "releasetype", "musicbrainz_albumtype", "release type", "mediatype",
    "txxx:musicbrainz album type", "txxx:releasetype", "txxx:release type", "txxx:mediatype",
)
_MEDIA_KEYS = ("media", "txxx:media", "sourcemedia", "txxx:sourcemedia")
_DISC_TOTAL_KEYS = ("disctotal", "totaldiscs")

# What separates the values of a multi-valued tag when they are joined into
# one string. The artist splitter treats ";" as a hard separator.
MULTI_VALUE_JOINER = "; "

# An install whose old tags are in a code page that cannot be told from
# Latin-1 by looking (Chinese GBK, Japanese Shift-JIS, Korean, Greek...) names
# it here, e.g. LEGACY_TAG_ENCODING=gbk. Only text that an ID3 frame declares
# as Latin-1 and that is not plain Latin-1 or UTF-8 is read with it.
LEGACY_TAG_ENCODING_ENV = "LEGACY_TAG_ENCODING"

_YEAR = re.compile(r"(?<!\d)(1[5-9]\d{2}|20\d{2})(?!\d)")
_MBID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", flags=re.IGNORECASE)

# Windows-1251 letters as Latin-1 reads them: U+00C0–U+00FF, plus Ё and ё.
_CP1251_LETTERS = set(range(0xC0, 0x100)) | {0xA8, 0xB8}


def _looks_latin1_decoded(text: str) -> bool:
    """Text whose every character fits one byte and at least one is past
    ASCII: the only kind a wrong Latin-1 reading can produce."""
    high = False
    for char in text:
        code = ord(char)
        if code > 0xFF:
            return False
        if code >= 0x80:
            high = True
    return high


def _looks_cp1251(text: str) -> bool:
    """Whether Latin-1 text is really Windows Cyrillic.

    Western text has accented letters one at a time among plain ones
    ("Mötley Crüe", "Édith Piaf"). Cyrillic read as Latin-1 is whole words of
    letters from the top quarter of the table ("Êèíî"). So: every word that
    has a high letter is made of high letters only, and at least one such
    word is three letters or longer.
    """
    words = re.findall(r"[^\W\d_]+", text)
    longest = 0
    found = False
    for word in words:
        codes = [ord(char) for char in word]
        high = [code for code in codes if code >= 0x80]
        if not high:
            continue
        found = True
        if len(high) != len(codes) or any(code not in _CP1251_LETTERS for code in codes):
            return False
        longest = max(longest, len(word))
    return found and longest >= 3


def _looks_western(text: str) -> bool:
    """Latin-1 text as Western languages write it: accented letters one at a
    time, never two side by side, and no control codes. A named legacy code
    page is not applied to this, so "Mötley Crüe" stays itself on a server
    whose other tags are in Chinese."""
    previous_high = False
    for char in text:
        code = ord(char)
        high = code >= 0x80
        if high and (code < 0xC0 or previous_high):
            return False
        previous_high = high
    return True


def _reads_as_words(text: str) -> bool:
    """Whether every word is written the way words are: all capitals, all
    small letters, or a capital and then small letters. Chinese or Japanese
    bytes read as Cyrillic come out as letters in random case ("ЖЯАпПг"),
    which is how they are told from Russian."""
    for word in re.findall(r"[^\W\d_]+", text):
        if not (word.isupper() or word.islower() or (word[:1].isupper() and word[1:].islower())):
            return False
    return True


def repair_legacy_text(text: str) -> str:
    """Undo a wrong Latin-1 reading of an ID3 text frame.

    ID3v1 has no encoding at all and ID3v2 taggers on Windows wrote their
    system code page into frames marked Latin-1, so a library tagged years
    ago shows "BeyoncÃ©" and "Êèíî". Three cases are certain enough to mend:

    - the bytes are valid UTF-8 with at least one multi-byte character;
    - the text is Windows Cyrillic by its shape (see `_looks_cp1251`);
    - it holds the C1 control codes Windows-1252 uses for curly quotes and
      dashes ("Don\\x92t"), which no real text contains.

    An install that names its old code page in LEGACY_TAG_ENCODING has text
    that is not UTF-8 read with that, ahead of the guesses, when the bytes
    fit. Text that is already right comes back unchanged.
    """
    if not text or not _looks_latin1_decoded(text):
        return text

    raw = text.encode("latin-1")

    try:
        as_utf8 = raw.decode("utf-8")
    except UnicodeDecodeError:
        as_utf8 = None
    if as_utf8 is not None and as_utf8 != text:
        return as_utf8

    legacy = (os.environ.get(LEGACY_TAG_ENCODING_ENV) or "").strip()
    if legacy and not _looks_western(text):
        # The install has said what its old tags are in: that outranks a guess.
        try:
            decoded = raw.decode(legacy)
        except (UnicodeDecodeError, LookupError):
            decoded = None
        if decoded and not any(ord(char) < 0x20 for char in decoded):
            return decoded

    if _looks_cp1251(text):
        try:
            decoded = raw.decode("cp1251")
        except UnicodeDecodeError:
            decoded = None
        if decoded and _reads_as_words(decoded):
            return decoded

    if any(0x80 <= ord(char) <= 0x9F for char in text):
        try:
            return raw.decode("cp1252")
        except UnicodeDecodeError:
            pass

    return text


def _clean_text(value, repair: bool = False) -> str:
    """One tag value as text: NULs and surrounding whitespace gone, composed
    (a name typed on a Mac may arrive with its accents as separate marks)."""
    text = str(value).replace("\x00", " ")
    text = " ".join(text.split())
    if repair:
        text = repair_legacy_text(text)
    return unicodedata.normalize("NFC", text)


def _raw_value(tags, key):
    try:
        return tags.get(key)
    except (KeyError, ValueError, TypeError):
        return None


def _values(tags, keys, repair: bool = False) -> list[str]:
    """Every value of the first key the tags carry, as clean text."""
    for key in keys:
        raw = _raw_value(tags, key)
        if raw is None:
            continue
        items = list(raw) if isinstance(raw, (list, tuple)) else [raw]
        cleaned = [text for text in (_clean_text(item, repair) for item in items) if text]
        if cleaned:
            return cleaned
    return []


def _first(tags, keys, repair: bool = False) -> str | None:
    values = _values(tags, keys, repair)
    return values[0] if values else None


def _unique(values: list[str]) -> list[str]:
    unique: list[str] = []
    seen: set[str] = set()
    for value in values:
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(value)
    return unique


def _joined(tags, keys, repair: bool = False) -> str | None:
    """Multi-valued credits ("Kodak Black", "1900Rugrat") as one field the
    normaliser can split again; a single value comes back untouched."""
    values = _unique(_values(tags, keys, repair))
    if not values:
        return None
    return MULTI_VALUE_JOINER.join(values)


def _first_value(value):
    if isinstance(value, list):
        return value[0] if value else None
    return value


def parse_position(value) -> int | None:
    """"7", "7/12" and "07" to 7; anything else to None."""
    value = _first_value(value)
    text = str(value or "").strip()
    if not text:
        return None
    head = text.split("/")[0].strip()
    digits = "".join(ch for ch in head if ch.isdigit())
    if not digits:
        return None
    number = int(digits)
    return number if 0 < number < 10000 else None


def _position(tags, keys) -> int | None:
    for key in keys:
        raw = _raw_value(tags, key)
        if raw is None:
            continue
        number = parse_position(raw)
        if number:
            return number
    return None


# How many songs a release has, where a tag of its own says so.
_TRACK_TOTAL_KEYS = ("tracktotal", "totaltracks")


def _track_total(tags) -> int | None:
    """How many songs the tags say the file's release has: the second
    half of "7/12", or a tag of its own. It tells two releases apart that
    share a name and a folder (an album's eleven, its single's three)."""
    for key in _TRACK_KEYS:
        text = str(_first_value(_raw_value(tags, key)) or "")
        if "/" in text:
            total = parse_position(text.split("/", 1)[1])
            if total:
                return total
    return _position(tags, _TRACK_TOTAL_KEYS)


def _disc_total(tags) -> int | None:
    """How many discs the tags say the file's release has: the second half
    of "1/2", or a tag of its own."""
    for key in _DISC_KEYS:
        text = str(_first_value(_raw_value(tags, key)) or "")
        if "/" in text:
            total = parse_position(text.split("/", 1)[1])
            if total:
                return total
    return _position(tags, _DISC_TOTAL_KEYS)


# The words a release-type tag says a release's kind with, as taggers write
# them: MusicBrainz's "single", "ep", "album"; a shop's "Maxi-Single"; the
# "CDS" and "CDM" (a CD single, a CD maxi) of a ripper's media tag.
_KIND_WORDS = (
    ("single", {"single", "singles", "maxi", "maxisingle", "cds", "cdm"}),
    ("ep", {"ep", "epmini", "mini", "minialbum", "minilp"}),
    ("album", {"album", "lp"}),
)


def release_kind(values) -> str | None:
    """"single", "ep" or "album" where a tag's values say which of them a
    release is ("Single", "Maxi-Single", "EP", "album; compilation"); None
    for a value that says something else ("Retail", "Deluxe Edition")."""
    values = [str(value) for value in values if str(value).strip()]
    if len(values) > 1 and all(len(value.strip()) == 1 for value in values):
        # "E", "P": a value a tagger cut into its letters.
        values = ["".join(value.strip() for value in values)]
    words: set[str] = set()
    for value in values:
        words |= set(re.findall(r"[a-z0-9]+", value.casefold()))
        # ("Maxi-Single" and "Mini Album" are one word each.)
        words.add("".join(char for char in value.casefold() if char.isalnum()))
    for kind, known in _KIND_WORDS:
        if words & known:
            return kind
    return None


def _marked(text: str | None) -> str | None:
    """A tag value as two copies of it compare: its letters and digits,
    whatever the capitals, the spacing and the dashes."""
    folded = "".join(char for char in (text or "").casefold() if char.isalnum())
    return folded or None


def _release(tags, repair: bool = False) -> dict:
    """What the tags say of the release a file is from, beyond its name:
    its id or its code (a MusicBrainz release, a barcode, a catalogue
    number), what it was ripped from, how many discs it has, and what
    kind of release it is. Only what the file carries."""
    found: dict = {}
    release_id = _first(tags, _RELEASE_ID_KEYS)
    if release_id and _MBID.match(release_id):
        found["id"] = release_id.lower()
    code = _marked(_first(tags, _RELEASE_CODE_KEYS, repair))
    if code:
        found["code"] = code[:48]
    media = _marked(_first(tags, _MEDIA_KEYS, repair))
    if media:
        found["media"] = media[:48]
    discs = _disc_total(tags)
    if discs:
        found["discs"] = discs
    kind = release_kind(_values(tags, _RELEASE_TYPE_KEYS, repair)) or release_kind(_values(tags, _MEDIA_KEYS, repair))
    if kind:
        found["kind"] = kind
    return found


# A place on one side of a record, the way vinyl and tape are tagged:
# "A1", "b02", "C-3", and a single's "A" and "B" (or "AA").
_SIDE_PLACE = re.compile(r"^([A-Za-z])\1?[\s._-]?(\d{1,2})?$")


def parse_side(value) -> str | None:
    """"B2", "b02" and "B-2" to "B2"; "AA" to "AA"; "7", "7/12" and
    anything else to None.

    A side's "B1" is the first song of side B, not the record's track 1:
    taken for a number, every side of a record starts again at 1."""
    value = _first_value(value)
    if value is None or isinstance(value, (int, float, tuple, list)):
        return None
    text = str(value).strip().split("/")[0].strip()
    match = _SIDE_PLACE.match(text)
    if not match:
        return None
    letters = text[: match.end(1) + (1 if len(text) > 1 and text[1:2].casefold() == text[0].casefold() else 0)]
    number = int(match.group(2)) if match.group(2) else 0
    return letters.upper() + (str(number) if number else "")


def _side(tags, keys) -> str | None:
    for key in keys:
        raw = _raw_value(tags, key)
        if raw is None:
            continue
        side = parse_side(raw)
        if side:
            return side
    return None


def parse_year(value) -> int | None:
    """The year in a date tag: "1979", "1979-11-30", "2001-03-12T08:00:00Z",
    "30/11/1979". None when there is none."""
    if value is None:
        return None
    match = _YEAR.search(str(value))
    return int(match.group(1)) if match else None


def _year(tags) -> int | None:
    for key in _DATE_KEYS:
        raw = _raw_value(tags, key)
        if raw is None:
            continue
        for item in raw if isinstance(raw, (list, tuple)) else [raw]:
            year = parse_year(item)
            if year:
                return year
    return None


def _flag(tags, keys) -> bool:
    for key in keys:
        raw = _raw_value(tags, key)
        if raw is None:
            continue
        value = _first_value(raw)
        if isinstance(value, bool):
            return value
        if str(value).strip().lower() in ("1", "true", "yes"):
            return True
    return False


def _ape_tags(path: Path) -> dict:
    """APE tags on a file whose ID3 says nothing, under the shared names."""
    names = {
        "title": "title",
        "artist": "artist",
        "album": "album",
        "album artist": "albumartist",
        "albumartist": "albumartist",
        "track": "tracknumber",
        "disc": "discnumber",
        "year": "date",
        "genre": "genre",
    }
    found: dict[str, list[str]] = {}
    for key, value in read_ape_items(path):
        easy = names.get(str(key).lower())
        if easy is None or easy in found or not isinstance(value, str):
            continue
        values = [part for part in value.split("\x00") if part.strip()]
        if values:
            found[easy] = values
    return found


_RIFF_INFO_NAMES = {
    b"INAM": "title",
    b"IART": "artist",
    b"IPRD": "album",
    b"IGNR": "genre",
    b"ICRD": "date",
    b"ITRK": "tracknumber",
    b"IPRT": "tracknumber",
}


def _riff_info_tags(path: Path) -> dict:
    """The LIST/INFO chunk of a WAV, under the easy names. Only the chunk
    headers are read: the audio is skipped over, never loaded."""
    found: dict[str, list[str]] = {}
    try:
        with open(path, "rb") as handle:
            header = handle.read(12)
            if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
                return {}
            while True:
                chunk = handle.read(8)
                if len(chunk) < 8:
                    break
                name, size = chunk[:4], struct.unpack("<I", chunk[4:])[0]
                if name != b"LIST":
                    handle.seek(size + (size & 1), os.SEEK_CUR)
                    continue
                body = handle.read(min(size, 1 << 20))
                if size & 1:
                    handle.seek(1, os.SEEK_CUR)
                if body[:4] != b"INFO":
                    continue
                offset = 4
                while offset + 8 <= len(body):
                    key = body[offset:offset + 4]
                    length = struct.unpack("<I", body[offset + 4:offset + 8])[0]
                    data = body[offset + 8:offset + 8 + length]
                    offset += 8 + length + (length & 1)
                    easy = _RIFF_INFO_NAMES.get(key)
                    if easy is None or easy in found:
                        continue
                    data = data.split(b"\x00")[0]
                    try:
                        text = data.decode("utf-8")
                    except UnicodeDecodeError:
                        text = repair_legacy_text(data.decode("latin-1"))
                    if text.strip():
                        found[easy] = [text]
    except (OSError, struct.error):
        return {}
    return found


# Windows Media names, lower-cased, to the easy ones.
_ASF_NAMES = {
    "title": "title",
    "author": "artist",
    "wm/albumtitle": "album",
    "wm/albumartist": "albumartist",
    "wm/genre": "genre",
    "wm/tracknumber": "tracknumber",
    "wm/partofset": "discnumber",
    "wm/year": "date",
    "wm/originalreleaseyear": "originaldate",
    "wm/iscompilation": "compilation",
    "musicbrainz/track id": "musicbrainz_trackid",
    "musicbrainz/album id": "musicbrainz_albumid",
    "musicbrainz/album type": "releasetype",
    "wm/artists": "artists",
    "wm/barcode": "barcode",
    "wm/catalogno": "catalognumber",
    "wm/media": "media",
}


def _asf_text(value) -> str | None:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (bytes, bytearray)):
        return None
    text = str(value).replace("\x00", "").strip()
    return text or None


def _asf_tags(attributes) -> dict:
    """The tags of a WMA under the shared names.

    Windows Media has names of its own ("Author", "WM/AlbumTitle"), and a
    name appears as many times as it has values.
    """
    found: dict[str, list[str]] = {}
    zero_based_track = None

    for key, value in attributes:
        name = str(key).lower()
        text = _asf_text(value)
        if text is None:
            continue
        if name == "wm/track":
            # The older field, which counts from nought.
            if zero_based_track is None and text.isdigit():
                zero_based_track = int(text) + 1
            continue
        easy = _ASF_NAMES.get(name)
        if easy is not None:
            found.setdefault(easy, []).append(text)

    if "tracknumber" not in found and zero_based_track:
        found["tracknumber"] = [str(zero_based_track)]
    return found


def _stream_ext(path: Path, audio: AudioFile) -> str | None:
    """What this file is handed over as, when no player takes it as it is
    (see utils/files.CONVERTED_AUDIO_EXTENSIONS); None for any other. A WMA
    that holds Windows Media Audio Lossless is the one kind whose copy must
    be lossless too."""
    converted = converted_extension(path)
    if converted and audio.container == "asf" and audio.lossless:
        return "flac"
    return converted


def _fallback_tags(path: Path) -> dict:
    """Tags kept where the container's own are not."""
    suffix = path.suffix.lower()
    if suffix in (".mp3", ".aac"):
        return _ape_tags(path)
    if suffix in (".wav", ".wave"):
        return _riff_info_tags(path)
    return {}


def extract_track_metadata(file_path: str) -> dict:
    """The file's tags, with None for anything it does not carry.

    `title`, `artist`, `album`, `genre` and `album_artist` are the tag values
    (multi-valued artist and genre tags joined with "; "). The `raw_*` keys
    repeat them for callers that store what the file said. `title` is None
    when the file has no title tag — it used to be the filename, which hid
    the difference between a tagged title and no title at all.

    `artists` is the artist tag's values one by one when the file carries
    several (so a value with an ampersand in it is known to be one act),
    `artist_list` the same from a tag that exists to say it (ARTISTS, beside
    an ARTIST written as one line), `release` what the tags say of the
    release the file is from (see `_release`),
    `year` the release year, `compilation` the flag iTunes and others set on
    a various-artists record, and `musicbrainz_recording_id` the id a tagger
    such as Picard wrote into the file.
    """
    path = Path(file_path)

    try:
        audio = read_audio(path)
    except UnreadableAudio as error:
        raise ValueError(f"Unsupported or unreadable audio file: {file_path} ({error})") from error

    tags = _asf_tags(audio.attributes) if audio.container == "asf" else audio.tags
    repair = audio.latin1

    title = _first(tags, _TITLE_KEYS, repair)
    artist_values = _unique(_values(tags, _ARTIST_KEYS, repair))
    album = _first(tags, _ALBUM_KEYS, repair)

    if not title and not artist_values and not album:
        # Nothing where the container keeps its tags: look where older
        # software kept them.
        other = _fallback_tags(path)
        if other:
            tags = other
            repair = False
            title = _first(tags, _TITLE_KEYS)
            artist_values = _unique(_values(tags, _ARTIST_KEYS))
            album = _first(tags, _ALBUM_KEYS)

    artist = MULTI_VALUE_JOINER.join(artist_values) if artist_values else None
    album_artist = _joined(tags, _ALBUM_ARTIST_KEYS, repair)
    genre = _joined(tags, _GENRE_KEYS, repair)
    track_side = _side(tags, _TRACK_KEYS)
    track_number = None if track_side else _position(tags, _TRACK_KEYS)
    disc_number = _position(tags, _DISC_KEYS)

    compilation = _flag(tags, _COMPILATION_KEYS)
    # Several values, each one act. (One value says nothing the artist
    # tag does not: it is as often a line of names as one name.)
    artist_list = _unique(_values(tags, _ARTIST_LIST_KEYS, repair))

    recording_id = _first(tags, _RECORDING_ID_KEYS)
    if recording_id and not _MBID.match(recording_id):
        recording_id = None

    return {
        "title": title,
        "artist": artist,
        "artists": artist_values if len(artist_values) > 1 else None,
        "artist_list": artist_list if len(artist_list) > 1 else None,
        "release": _release(tags, repair),
        "album_artist": album_artist,
        "album": album,
        "genre": genre,
        "raw_title": title,
        "raw_artist": artist,
        "raw_album": album,
        "raw_genre": genre,
        "track_number": track_number,
        "track_side": track_side,
        "track_total": _track_total(tags),
        "disc_number": disc_number,
        "year": _year(tags),
        "compilation": compilation,
        "musicbrainz_recording_id": recording_id.lower() if recording_id else None,
        "file_path": str(path),
        "duration_seconds": audio.length,
        "stream_ext": _stream_ext(path, audio),
    }


# A cover is a cover, not a photo archive: the same ceiling the upload has.
MAX_EMBEDDED_COVER_BYTES = 8 * 1024 * 1024


def _asf_picture(value) -> tuple[int | None, bytes] | None:
    """A WM/Picture value taken apart: the kind of picture and its bytes.

    One byte for the kind (the ID3 numbers: 3 is the front cover), four for
    the picture's length, then the MIME type and a description, each UTF-16
    and ended by a zero pair, then the picture.
    """
    if not isinstance(value, (bytes, bytearray)) or len(value) < 9:
        return None
    kind = value[0]
    size = struct.unpack("<I", bytes(value[1:5]))[0]
    offset = 5
    for _ in range(2):
        while offset + 1 < len(value) and value[offset:offset + 2] != b"\x00\x00":
            offset += 2
        offset += 2
    data = bytes(value[offset:offset + size])
    return (kind, data) if data else None


def extract_embedded_cover(file_path: str, max_bytes: int = MAX_EMBEDDED_COVER_BYTES) -> bytes | None:
    """The picture stored inside the file: the front cover when the file
    says which one that is, else the first picture it carries. None when
    there is none, or it cannot be read."""
    try:
        audio = read_audio(Path(file_path), pictures=True)
    except Exception:  # noqa: BLE001
        return None

    # (0 for a front cover, 1 for anything else, the bytes)
    found: list[tuple[int, bytes]] = []

    def add(kind, data) -> None:
        if data:
            found.append((0 if kind == FRONT_COVER else 1, bytes(data)))

    # FLAC picture blocks (in the file, or base64 in an Ogg comment), ID3
    # picture frames (MP3, and the ID3 chunk of a WAV or an AIFF), and the
    # MP4 cover atom, whose first picture is the cover.
    for picture in audio.pictures:
        add(picture.kind, picture.data)

    # Windows Media: a picture and what it is, in one binary value.
    for name, value in audio.attributes:
        if str(name).lower() == "wm/picture":
            picture = _asf_picture(value)
            if picture:
                add(*picture)

    if not found and audio.container in ("mp3", "aac"):
        # APEv2 on an MP3: "Cover Art (Front)" is a file name, a zero
        # byte, then the picture.
        for name, value in read_ape_items(file_path):
            if str(name).lower() == "cover art (front)" and isinstance(value, bytes) and b"\x00" in value:
                add(FRONT_COVER, value.split(b"\x00", 1)[1])

    for _rank, data in sorted(found, key=lambda item: item[0]):
        if len(data) <= max_bytes:
            return data
    return None
