"""Reading an audio file: its tags, pictures, lyrics and length.

Adjacent's own reader. It is written from the published layouts of the
formats (ID3v1 and ID3v2.2 to 2.4, APEv2, Vorbis comments in FLAC and Ogg,
MP4 atoms, RIFF and AIFF chunks, ASF header objects, MPEG and ADTS frame
headers), has no dependency, and only ever reads: nothing here opens a file
for writing.

`read_audio(path)` returns an `AudioFile`, or raises `UnreadableAudio` when
the file is none of these containers or holds no audio. Damage inside a tag
costs the damaged piece and nothing else.

Whatever the container, the ordinary tags come back under one set of names,
each a list of values in the order the file has them:

    title  artist  albumartist  album  genre  tracknumber  discnumber
    date  originaldate  compilation  musicbrainz_trackid  media

A Vorbis comment keeps every name it has (lower-cased), an MP4 its other
atoms under their own names, and a Windows Media file hands its attributes
over as written (`attributes`), because its names are its own.

Pictures are only read when asked for, and are stepped over on disk when
not: a scan of a network share does not pull every cover across it.
"""

from __future__ import annotations

import base64
import io
import os
import re
import struct
import uuid
import zlib
from dataclasses import dataclass, field
from pathlib import Path


class UnreadableAudio(ValueError):
    """The file is not a container this reader knows, or has no audio."""


FRONT_COVER = 3

# The most of one tag, comment packet or picture that is read into memory.
_MAX_BLOCK = 64 * 1024 * 1024


@dataclass
class Picture:
    # What the picture is, in ID3's numbering (3 is the front cover); None
    # when the file does not say.
    kind: int | None
    data: bytes


@dataclass
class AudioFile:
    container: str
    length: float | None = None
    tags: dict[str, list[str]] = field(default_factory=dict)
    # ID3 text declared Latin-1 (or ID3v1, which declares nothing): the only
    # text an old code page hides in.
    latin1: bool = False
    pictures: list[Picture] = field(default_factory=list)
    # Plain lyrics (ID3 USLT), in the file's order.
    lyrics: list[str] = field(default_factory=list)
    # Timed lyrics (ID3 SYLT): (time format, [(text, time)]); format 2 is
    # milliseconds.
    timed_lyrics: list[tuple[int, list[tuple[str, int]]]] = field(default_factory=list)
    # Windows Media: (name as written, value) for every attribute.
    attributes: list[tuple[str, object]] = field(default_factory=list)
    codec: str | None = None
    lossless: bool = False
    protected: bool = False
    sample_rate: int | None = None
    channels: int | None = None


# ----------------------------------------------------------------- small parts


def _be(data: bytes) -> int:
    return int.from_bytes(data, "big")


def _le(data: bytes) -> int:
    return int.from_bytes(data, "little")


def _synchsafe(data: bytes) -> int:
    value = 0
    for byte in data:
        value = (value << 7) | (byte & 0x7F)
    return value


def _add(tags: dict[str, list[str]], name: str, value: str) -> None:
    tags.setdefault(name, []).append(value)


# The genres ID3v1 numbers, with Winamp's additions.
GENRES = (
    "Blues", "Classic Rock", "Country", "Dance", "Disco", "Funk", "Grunge", "Hip-Hop", "Jazz", "Metal",
    "New Age", "Oldies", "Other", "Pop", "R&B", "Rap", "Reggae", "Rock", "Techno", "Industrial",
    "Alternative", "Ska", "Death Metal", "Pranks", "Soundtrack", "Euro-Techno", "Ambient", "Trip-Hop",
    "Vocal", "Jazz+Funk", "Fusion", "Trance", "Classical", "Instrumental", "Acid", "House", "Game",
    "Sound Clip", "Gospel", "Noise", "Alt. Rock", "Bass", "Soul", "Punk", "Space", "Meditative",
    "Instrumental Pop", "Instrumental Rock", "Ethnic", "Gothic", "Darkwave", "Techno-Industrial",
    "Electronic", "Pop-Folk", "Eurodance", "Dream", "Southern Rock", "Comedy", "Cult", "Gangsta Rap",
    "Top 40", "Christian Rap", "Pop/Funk", "Jungle", "Native American", "Cabaret", "New Wave",
    "Psychedelic", "Rave", "Showtunes", "Trailer", "Lo-Fi", "Tribal", "Acid Punk", "Acid Jazz", "Polka",
    "Retro", "Musical", "Rock & Roll", "Hard Rock", "Folk", "Folk-Rock", "National Folk", "Swing",
    "Fast-Fusion", "Bebop", "Latin", "Revival", "Celtic", "Bluegrass", "Avantgarde", "Gothic Rock",
    "Progressive Rock", "Psychedelic Rock", "Symphonic Rock", "Slow Rock", "Big Band", "Chorus",
    "Easy Listening", "Acoustic", "Humour", "Speech", "Chanson", "Opera", "Chamber Music", "Sonata",
    "Symphony", "Booty Bass", "Primus", "Porn Groove", "Satire", "Slow Jam", "Club", "Tango", "Samba",
    "Folklore", "Ballad", "Power Ballad", "Rhythmic Soul", "Freestyle", "Duet", "Punk Rock", "Drum Solo",
    "A Cappella", "Euro-House", "Dance Hall", "Goa", "Drum & Bass", "Club-House", "Hardcore", "Terror",
    "Indie", "BritPop", "Afro-Punk", "Polsk Punk", "Beat", "Christian Gangsta Rap", "Heavy Metal",
    "Black Metal", "Crossover", "Contemporary Christian", "Christian Rock", "Merengue", "Salsa",
    "Thrash Metal", "Anime", "JPop", "Synthpop", "Abstract", "Art Rock", "Baroque", "Bhangra", "Big Beat",
    "Breakbeat", "Chillout", "Downtempo", "Dub", "EBM", "Eclectic", "Electro", "Electroclash", "Emo",
    "Experimental", "Garage", "Global", "IDM", "Illbient", "Industro-Goth", "Jam Band", "Krautrock",
    "Leftfield", "Lounge", "Math Rock", "New Romantic", "Nu-Breakz", "Post-Punk", "Post-Rock", "Psytrance",
    "Shoegaze", "Space Rock", "Trop Rock", "World Music", "Neoclassical", "Audiobook", "Audio Theatre",
    "Neue Deutsche Welle", "Podcast", "Indie Rock", "G-Funk", "Dubstep", "Garage Rock", "Psybient",
)

_GENRE_REFERENCE = re.compile(r"\((\d+|RX|CR)\)")


def _numbered_genre(reference: str) -> str:
    if reference == "RX":
        return "Remix"
    if reference == "CR":
        return "Cover"
    number = int(reference)
    return GENRES[number] if number < len(GENRES) else "Unknown"


def genre_names(values: list[str]) -> list[str]:
    """An ID3 genre frame's values as names.

    A value may be a number ("17"), references in brackets before a name
    ("(17)", "(4)Eurodisco"), "RX" or "CR" for a remix or a cover, or a
    name; a name that begins with a bracket is written with two ("((Live)").
    """
    names: list[str] = []
    for value in values:
        if not value:
            continue
        if value.isdigit() and int(value) < 256:
            names.append(_numbered_genre(value))
            continue
        if value in ("RX", "CR"):
            names.append(_numbered_genre(value))
            continue
        found: list[str] = []
        rest = value
        while True:
            match = _GENRE_REFERENCE.match(rest)
            if not match:
                break
            found.append(_numbered_genre(match.group(1)))
            rest = rest[match.end():]
        if rest:
            if rest.startswith("(("):
                rest = rest[1:]
            if rest not in found:
                found.append(rest)
        names.extend(found)
    return names


# ------------------------------------------------------------------------ ID3

# Frames that are ordinary tags, under the names every container shares.
# (The three-letter ones are ID3v2.2's.)
_ID3_NAMES = {
    "TIT2": "title", "TT2": "title",
    "TPE1": "artist", "TP1": "artist",
    "TPE2": "albumartist", "TP2": "albumartist",
    "TALB": "album", "TAL": "album",
    "TCON": "genre", "TCO": "genre",
    "TRCK": "tracknumber", "TRK": "tracknumber",
    "TPOS": "discnumber", "TPA": "discnumber",
    "TDRC": "date", "TYER": "year", "TYE": "year",
    "TDOR": "originaldate", "TORY": "originalyear", "TOR": "originalyear",
    "TCMP": "compilation", "TCP": "compilation",
    "TMED": "media", "TMT": "media",
}
_ID3_OTHER = {"UFID", "UFI", "TXXX", "TXX", "USLT", "ULT", "SYLT", "SLT"}
_ID3_PICTURES = {"APIC", "PIC"}
_LATIN1_FRAMES = ("title", "artist", "album", "albumartist")
_MUSICBRAINZ_OWNER = "http://musicbrainz.org"


@dataclass
class _Id3:
    values: dict[str, list[str]] = field(default_factory=dict)
    # 0 for a frame declared Latin-1.
    encodings: dict[str, int] = field(default_factory=dict)
    lyrics: list[str] = field(default_factory=list)
    timed_lyrics: list[tuple[int, list[tuple[str, int]]]] = field(default_factory=list)
    pictures: list[Picture] = field(default_factory=list)

    def empty(self) -> bool:
        return not (self.values or self.lyrics or self.timed_lyrics or self.pictures)


def _decode(data: bytes, encoding: int) -> tuple[str, bool]:
    """Text in one of ID3's four encodings, and whether it had to be read
    as Latin-1 (declared so, or declared UTF-8 and not UTF-8)."""
    if encoding == 1:
        if len(data) % 2:
            data = data[:-1]
        if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return data.decode("utf-16", "replace"), False
        return data.decode("utf-16-le", "replace"), False
    if encoding == 2:
        if len(data) % 2:
            data = data[:-1]
        return data.decode("utf-16-be", "replace"), False
    if encoding == 3:
        try:
            return data.decode("utf-8"), False
        except UnicodeDecodeError:
            # Declared UTF-8, written in the tagger's own code page.
            return data.decode("latin-1"), True
    return data.decode("latin-1"), True


def _terminated(data: bytes, encoding: int) -> tuple[bytes, bytes]:
    """(the first string, what follows its terminator)."""
    if encoding in (1, 2):
        for at in range(0, len(data) - 1, 2):
            if data[at:at + 2] == b"\x00\x00":
                return data[:at], data[at + 2:]
        return data, b""
    head, _sep, tail = data.partition(b"\x00")
    return head, tail


def _text_values(data: bytes) -> tuple[list[str], bool]:
    """A text frame's values (ID3v2.4 keeps several, a zero between them)."""
    if not data:
        return [], False
    encoding, body = data[0], data[1:]
    values: list[str] = []
    latin1 = False
    while body:
        piece, body = _terminated(body, encoding)
        text, as_latin1 = _decode(piece, encoding)
        latin1 = latin1 or as_latin1
        text = text.replace("\ufeff", "")
        if text:
            values.append(text)
    return values, latin1


def _unsynchronised(data: bytes) -> bytes:
    return data.replace(b"\xff\x00", b"\xff")


def _frame_body(data: bytes, major: int, flags: int) -> bytes | None:
    """A frame's content with its options undone; None when it cannot be."""
    if not flags:
        return data
    low = flags & 0xFF
    try:
        if major == 3:
            compressed, encrypted, grouped = low & 0x80, low & 0x40, low & 0x20
            if compressed:
                data = data[4:]
            if encrypted:
                return None
            if grouped:
                data = data[1:]
            return zlib.decompress(data) if compressed else data
        grouped, compressed, encrypted = low & 0x40, low & 0x08, low & 0x04
        unsynchronised, sized = low & 0x02, low & 0x01
        if grouped:
            data = data[1:]
        if encrypted:
            return None
        if sized:
            data = data[4:]
        if unsynchronised:
            data = _unsynchronised(data)
        return zlib.decompress(data) if compressed else data
    except zlib.error:
        return None


def _frame_id_like(data: bytes) -> bool:
    if len(data) == 4 and data[3] == 0:
        # A three-letter name from ID3v2.2 in a four-letter place: what
        # an old iTunes left when it brought a tag up to date.
        data = data[:3]
    return len(data) >= 3 and all(65 <= byte <= 90 or 48 <= byte <= 57 for byte in data)


def _v24_size(source, at: int, raw: bytes, limit: int) -> int:
    """An ID3v2.4 frame's size. The standard writes it seven bits to a byte;
    iTunes for years wrote it plain. Where the two differ, the one that
    lands on another frame (or the end) is the one that was meant."""
    plain = _be(raw)
    if any(byte & 0x80 for byte in raw):
        return plain
    safe = _synchsafe(raw)
    if safe == plain:
        return safe

    def lands(size: int) -> bool:
        after = at + 10 + size
        if after == limit:
            return True
        if after > limit:
            return False
        source.seek(after)
        following = source.read(4)
        return following == b"\x00" * len(following) or _frame_id_like(following)

    if lands(safe):
        return safe
    if lands(plain):
        return plain
    return safe


_SHORT_PICTURE_FORMATS = (b"JPG", b"PNG", b"GIF", b"BMP", b"-->")
_PICTURE_STARTS = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"BM", b"RIFF")


def _picture_frame(data: bytes, short: bool) -> Picture | None:
    if len(data) < 6:
        return None
    encoding = data[0]
    if short and data[1:4].upper() in _SHORT_PICTURE_FORMATS:
        # ID3v2.2: a three-letter format in place of the MIME type.
        rest = data[4:]
    else:
        _mime, rest = _terminated(data[1:], 0)
    if not rest:
        return None
    kind, rest = rest[0], rest[1:]
    _description, picture = _terminated(rest, encoding)
    # A description ended with one zero too many leaves the picture
    # starting a byte or two late.
    for skipped in range(1, 4):
        if picture[:skipped].strip(b"\x00") or len(picture) <= skipped:
            break
        if picture[skipped:].startswith(_PICTURE_STARTS):
            picture = picture[skipped:]
            break
    return Picture(kind, picture) if picture else None


def _take_frame(found: _Id3, name: str, data: bytes) -> None:
    easy = _ID3_NAMES.get(name)
    if easy is not None:
        values, latin1 = _text_values(data)
        if easy == "genre":
            values = genre_names(values)
        if values:
            # The same frame twice: the later one stands.
            found.values[easy] = values
            found.encodings[easy] = 0 if latin1 else 1
        return
    if name in ("UFID", "UFI"):
        owner, identifier = _terminated(data, 0)
        if owner.decode("latin-1") == _MUSICBRAINZ_OWNER and identifier:
            found.values["musicbrainz_trackid"] = [identifier.decode("ascii", "replace")]
        return
    if name in ("TXXX", "TXX"):
        if not data:
            return
        encoding = data[0]
        description, rest = _terminated(data[1:], encoding)
        key = "txxx:" + _decode(description, encoding)[0].replace("\ufeff", "").strip().lower()
        values, _latin1 = _text_values(bytes([encoding]) + rest)
        if values:
            found.values[key] = values
        return
    if name in ("USLT", "ULT"):
        if len(data) < 5:
            return
        encoding = data[0]
        _description, rest = _terminated(data[4:], encoding)
        text = _decode(rest, encoding)[0].replace("\ufeff", "")
        if text:
            found.lyrics.append(text)
        return
    if name in ("SYLT", "SLT"):
        if len(data) < 7:
            return
        encoding, time_format = data[0], data[4]
        _description, rest = _terminated(data[6:], encoding)
        lines: list[tuple[str, int]] = []
        while rest:
            piece, rest = _terminated(rest, encoding)
            if len(rest) < 4:
                break
            lines.append((_decode(piece, encoding)[0].replace("\ufeff", ""), _be(rest[:4])))
            rest = rest[4:]
        found.timed_lyrics.append((time_format, lines))
        return
    if name in _ID3_PICTURES:
        picture = _picture_frame(data, short=(name == "PIC"))
        if picture:
            found.pictures.append(picture)


def _read_id3v2(handle, offset: int, size: int, want_pictures: bool) -> tuple[_Id3 | None, int]:
    """The ID3v2 tag at `offset`: (what it holds, where it ends). (None,
    `offset`) when there is no tag there."""
    handle.seek(offset)
    head = handle.read(10)
    if len(head) < 10 or head[:3] != b"ID3" or head[3] == 0xFF or head[4] == 0xFF:
        return None, offset
    if any(byte & 0x80 for byte in head[6:10]):
        return None, offset
    major, flags = head[3], head[5]
    end = min(offset + 10 + _synchsafe(head[6:10]), size)
    after = end + 10 if (major == 4 and flags & 0x10) else end
    found = _Id3()
    if major not in (2, 3, 4) or (major == 2 and flags & 0x40):
        return found, after

    source, at, limit = handle, offset + 10, end
    if flags & 0x80 and major in (2, 3):
        # The whole tag was written with zeros after its 0xFF bytes: sizes
        # count what it holds once they are taken out.
        if end - at > _MAX_BLOCK:
            return found, after
        handle.seek(at)
        body = _unsynchronised(handle.read(end - at))
        source, at, limit = io.BytesIO(body), 0, len(body)

    if flags & 0x40:
        source.seek(at)
        extended = source.read(4)
        if len(extended) == 4:
            at += _synchsafe(extended) if major == 4 else 4 + _be(extended)

    header = 6 if major == 2 else 10
    wanted = set(_ID3_NAMES) | _ID3_OTHER | (_ID3_PICTURES if want_pictures else set())
    while at + header <= limit:
        source.seek(at)
        head = source.read(header)
        if len(head) < header:
            break
        if major == 2:
            frame_id, length, frame_flags = head[:3], _be(head[3:6]), 0
        else:
            frame_id, frame_flags = head[:4], _be(head[8:10])
            length = _v24_size(source, at, head[4:8], limit) if major == 4 else _be(head[4:8])
        if not _frame_id_like(frame_id):
            break  # padding, or something that is not a frame
        body_at = at + header
        at = body_at + length
        if at > limit:
            break
        name = frame_id.rstrip(b"\x00").decode("ascii")
        if not length or name not in wanted or length > _MAX_BLOCK:
            continue
        source.seek(body_at)
        data = _frame_body(source.read(length), major, frame_flags)
        if data is None:
            continue
        try:
            _take_frame(found, name, data)
        except (IndexError, ValueError, struct.error):
            continue

    if "date" not in found.values and "year" in found.values:
        found.values["date"] = found.values["year"]
        found.encodings["date"] = found.encodings.get("year", 1)
    if "originaldate" not in found.values and "originalyear" in found.values:
        found.values["originaldate"] = found.values["originalyear"]
    found.values.pop("year", None)
    found.values.pop("originalyear", None)
    return found, after


def _read_id3v1(handle, size: int) -> dict[str, list[str]]:
    """The 128 bytes an older tagger left at the end of the file."""
    if size < 128:
        return {}
    handle.seek(size - 128)
    block = handle.read(128)
    if len(block) < 128 or block[:3] != b"TAG":
        return {}

    def text(data: bytes) -> str:
        return data.split(b"\x00")[0].decode("latin-1").strip()

    found: dict[str, list[str]] = {}
    for name, value in (
        ("title", text(block[3:33])),
        ("artist", text(block[33:63])),
        ("album", text(block[63:93])),
        ("date", text(block[93:97])),
    ):
        if value:
            found[name] = [value]
    if block[125] == 0 and block[126]:
        found["tracknumber"] = [str(block[126])]
    if block[127] < len(GENRES):
        found["genre"] = [GENRES[block[127]]]
    return found


def _apply_id3(audio: AudioFile, found: _Id3 | None, older: dict[str, list[str]] | None = None) -> None:
    """Put a file's ID3 tags on it: version 2 first, and version 1 for
    whatever version 2 does not say."""
    encodings: dict[str, int] = {}
    if found is not None:
        audio.tags.update(found.values)
        encodings.update(found.encodings)
        audio.lyrics.extend(found.lyrics)
        audio.timed_lyrics.extend(found.timed_lyrics)
        audio.pictures.extend(found.pictures)
    for name, values in (older or {}).items():
        if name not in audio.tags:
            audio.tags[name] = values
            encodings[name] = 0
    audio.latin1 = any(encodings.get(name) == 0 for name in _LATIN1_FRAMES)


# ---------------------------------------------------------------------- APEv2


def read_ape_items(path) -> list[tuple[str, object]]:
    """The items of an APEv2 tag at the end of a file (Winamp and foobar2000
    put them on MP3s): (name, text) for a text item, (name, bytes) for a
    binary one. Empty when the file has none."""
    try:
        with open(path, "rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            return _read_ape(handle, size)
    except (OSError, struct.error, ValueError):
        return []


def _read_ape(handle, size: int) -> list[tuple[str, object]]:
    end = size
    if size >= 128:
        handle.seek(size - 128)
        if handle.read(3) == b"TAG":
            end = size - 128
    if end < 32:
        return []
    handle.seek(end - 32)
    footer = handle.read(32)
    if footer[:8] != b"APETAGEX":
        return []
    length, count = _le(footer[12:16]), _le(footer[16:20])
    if length < 32 or length > end or length > _MAX_BLOCK:
        return []
    handle.seek(end - length)
    body = handle.read(length - 32)
    items: list[tuple[str, object]] = []
    at = 0
    for _ in range(count):
        if at + 8 > len(body):
            break
        value_length, flags = _le(body[at:at + 4]), _le(body[at + 4:at + 8])
        stop = body.find(b"\x00", at + 8)
        if stop < 0:
            break
        name = body[at + 8:stop].decode("ascii", "replace")
        value = body[stop + 1:stop + 1 + value_length]
        at = stop + 1 + value_length
        if (flags >> 1) & 3 == 1:
            items.append((name, bytes(value)))
        else:
            items.append((name, value.decode("utf-8", "replace")))
    return items


# ----------------------------------------------------------------- MPEG audio

_MPEG_BITRATES = {
    # (version 1?, layer): kbps by index
    (True, 1): (0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448),
    (True, 2): (0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
    (True, 3): (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    (False, 1): (0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256),
    (False, 2): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
    (False, 3): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}
_MPEG_RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}


@dataclass
class _MpegFrame:
    version: int  # 3 is MPEG 1, 2 is MPEG 2, 0 is MPEG 2.5
    layer: int
    bitrate: int
    sample_rate: int
    mono: bool
    protected: bool
    length: int
    samples: int


def _mpeg_frame(word: bytes) -> _MpegFrame | None:
    if len(word) < 4 or word[0] != 0xFF or word[1] & 0xE0 != 0xE0:
        return None
    version, layer_bits = (word[1] >> 3) & 3, (word[1] >> 1) & 3
    if version == 1 or layer_bits == 0:
        return None
    layer = 4 - layer_bits
    bitrate_index, rate_index = word[2] >> 4, (word[2] >> 2) & 3
    if bitrate_index in (0, 15) or rate_index == 3:
        return None
    bitrate = _MPEG_BITRATES[(version == 3, layer)][bitrate_index] * 1000
    sample_rate = _MPEG_RATES[version][rate_index]
    padding = (word[2] >> 1) & 1
    if layer == 1:
        length, samples = (12 * bitrate // sample_rate + padding) * 4, 384
    elif layer == 2 or version == 3:
        length, samples = 144 * bitrate // sample_rate + padding, 1152
    else:
        length, samples = 72 * bitrate // sample_rate + padding, 576
    if length < 24:
        return None
    return _MpegFrame(version, layer, bitrate, sample_rate, (word[3] >> 6) == 3, not (word[1] & 1), length, samples)


_MPEG_SEARCH = 1024 * 1024
_MPEG_CHUNK = 128 * 1024


def _counted_frames(first: bytes, frame: _MpegFrame) -> tuple[int | None, int] | None:
    """What a file's first frame says of the frames after it, when it is
    the header a variable-rate file starts with: (how many frames, or None
    when it does not say; where in the frame the encoder's own notes
    start). None for a frame of sound."""
    side = (17 if frame.mono else 32) if frame.version == 3 else (9 if frame.mono else 17)
    for offset in (4 + side, 6 + side):
        if first[offset:offset + 4] in (b"Xing", b"Info"):
            flags = _be(first[offset + 4:offset + 8])
            cursor = offset + 8
            frames = None
            if flags & 1:
                frames = _be(first[cursor:cursor + 4])
                cursor += 4
            if flags & 2:
                cursor += 4
            if flags & 4:
                cursor += 100
            if flags & 8:
                cursor += 4
            return frames or None, cursor
    if first[36:40] == b"VBRI":
        return _be(first[50:54]) or None, len(first)
    return None


def _find_mpeg(handle, start: int, size: int, search: int = _MPEG_SEARCH) -> tuple[int, _MpegFrame, bytes] | None:
    """The first frame of the audio: (where, its header, its first bytes).
    A frame is believed when two more follow it where it says they will,
    or when it is the header a variable-rate file starts with (some
    writers leave a gap after that one)."""
    base = start
    step = min(_MPEG_CHUNK, search)
    while base < min(size, start + search):
        handle.seek(base)
        chunk = handle.read(step + 4096)
        if len(chunk) < 4:
            return None
        at = 0
        while True:
            at = chunk.find(b"\xff", at)
            if at < 0 or at >= step or at + 4 > len(chunk):
                break
            frame = _mpeg_frame(chunk[at:at + 4])
            if frame is not None and (
                _mpeg_follows(handle, base + at, frame, size) or _counted_frames(chunk[at:at + 512], frame) is not None
            ):
                handle.seek(base + at)
                return base + at, frame, handle.read(max(frame.length, 512))
            at += 1
        base += step
    return None


def _mpeg_follows(handle, at: int, frame: _MpegFrame, size: int) -> bool:
    following = at + frame.length
    for _ in range(2):
        if following + 4 > size:
            # The file ends here: one frame, or two, is all there is.
            return True
        handle.seek(following)
        after = _mpeg_frame(handle.read(4))
        if after is None or after.version != frame.version or after.layer != frame.layer:
            return False
        if after.sample_rate != frame.sample_rate:
            return False
        following += after.length
    return True


def _audio_end(handle, size: int) -> int:
    """Where the sound stops: before an ID3v1 tag and an APE tag, when the
    file ends in them."""
    end = size
    if end >= 128:
        handle.seek(end - 128)
        if handle.read(3) == b"TAG":
            end -= 128
    if end >= 32:
        handle.seek(end - 32)
        footer = handle.read(32)
        if footer[:8] == b"APETAGEX":
            length = _le(footer[12:16]) + (32 if _le(footer[20:24]) & 0x80000000 else 0)
            if length <= end:
                end -= length
    return end


def _one_rate(handle, at: int, end: int, frame: _MpegFrame) -> bool:
    """Whether the file is at one bit rate throughout, as far as three
    looks further into it can tell."""
    for part in (1, 2, 3):
        found = _find_mpeg(handle, at + (end - at) * part // 4, end, search=16 * 1024)
        if found is not None and found[1].bitrate != frame.bitrate:
            return False
    return True


def _walked_length(handle, at: int, end: int, frame: _MpegFrame) -> float:
    """The length of a file by going over every frame of it: the only way
    for a variable-rate file that does not say how many it has."""
    samples = 0
    base, buffer = at, b""
    position = at
    while position + 4 <= end:
        if position + 4 > base + len(buffer):
            kept = buffer[position - base:] if position < base + len(buffer) else b""
            base = position
            handle.seek(base + len(kept))
            buffer = kept + handle.read(min(1024 * 1024, end - base - len(kept)))
            if len(buffer) < 4:
                break
        found = _mpeg_frame(buffer[position - base:position - base + 4])
        if found is None or (found.version, found.layer, found.sample_rate) != (frame.version, frame.layer, frame.sample_rate):
            following = buffer.find(b"\xff", position - base + 1)
            position = base + following if following >= 0 else base + len(buffer)
            continue
        samples += found.samples
        position += found.length
    return samples / frame.sample_rate


def _mpeg_length(handle, start: int, size: int) -> tuple[float, _MpegFrame]:
    found = _find_mpeg(handle, start, size)
    if found is None:
        raise UnreadableAudio("no MPEG audio found")
    at, frame, first = found

    # A variable-rate file says how many frames it has in its first one.
    counted = _counted_frames(first, frame)
    if counted is not None and counted[0]:
        frames, cursor = counted
        samples = frames * frame.samples
        # LAME and its kin add what the encoder padded the sound with, so
        # that it can be taken off again.
        gaps = first[cursor + 21:cursor + 24]
        if len(gaps) == 3 and first[cursor:cursor + 4].strip(b"\x00"):
            delay = (gaps[0] << 4) | (gaps[1] >> 4)
            padding = ((gaps[1] & 0x0F) << 8) | gaps[2]
            if delay + padding < samples:
                samples -= delay + padding
        return samples / frame.sample_rate, frame

    # It does not say. At one bit rate the length is the size over the
    # rate; at several, the frames have to be gone over.
    end = max(_audio_end(handle, size), at)
    if counted is not None:
        at += frame.length
    if _one_rate(handle, at, end, frame):
        return (end - at) * 8 / frame.bitrate, frame
    return _walked_length(handle, at, end, frame), frame


# ----------------------------------------------------------------------- ADTS

_ADTS_RATES = (96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350)


def _adts_frame(head: bytes) -> tuple[int, int] | None:
    """(the frame's length, its sample rate) for an ADTS header."""
    if len(head) < 7 or head[0] != 0xFF or head[1] & 0xF6 != 0xF0:
        return None
    rate_index = (head[2] >> 2) & 0x0F
    if rate_index >= len(_ADTS_RATES):
        return None
    length = ((head[3] & 0x03) << 11) | (head[4] << 3) | (head[5] >> 5)
    if length < 7:
        return None
    return length, _ADTS_RATES[rate_index]


def _adts_start(handle, start: int, size: int) -> int | None:
    handle.seek(start)
    chunk = handle.read(_MPEG_CHUNK)
    at = 0
    while True:
        at = chunk.find(b"\xff", at)
        if at < 0 or at + 7 > len(chunk):
            return None
        frame = _adts_frame(chunk[at:at + 7])
        if frame is not None:
            following = chunk[at + frame[0]:at + frame[0] + 7]
            if len(following) < 7 or _adts_frame(following) is not None:
                return start + at
        at += 1


def _adts_length(handle, at: int, size: int) -> float | None:
    """A raw AAC stream has no header that says how long it is: the first
    frames give the average frame, and the file's size the rest."""
    rate = None
    counted = total = 0
    position = at
    while counted < 400 and position + 7 <= size:
        handle.seek(position)
        frame = _adts_frame(handle.read(7))
        if frame is None:
            break
        rate = frame[1]
        counted += 1
        total += frame[0]
        position += frame[0]
    if not counted or not rate:
        return None
    frames = counted if position + 7 > size else (size - at) * counted / total
    return frames * 1024 / rate


# --------------------------------------------------------- Vorbis comments, FLAC


def _flac_picture(data: bytes) -> Picture | None:
    try:
        kind = _be(data[0:4])
        at = 4
        for _ in range(2):  # the MIME type, then a description
            at += 4 + _be(data[at:at + 4])
        at += 16  # width, height, depth, colours
        length = _be(data[at:at + 4])
        picture = data[at + 4:at + 4 + length]
    except (IndexError, ValueError):
        return None
    return Picture(kind, picture) if picture else None


def _vorbis_comments(data: bytes, audio: AudioFile, want_pictures: bool) -> None:
    at = 4 + _le(data[0:4])
    count = _le(data[at:at + 4])
    at += 4
    for _ in range(count):
        if at + 4 > len(data):
            break
        length = _le(data[at:at + 4])
        entry = data[at + 4:at + 4 + length]
        at += 4 + length
        key, separator, value = entry.partition(b"=")
        if not separator:
            continue
        name = key.decode("ascii", "replace").lower()
        if name in ("metadata_block_picture", "coverart"):
            if want_pictures:
                try:
                    decoded = base64.b64decode(value)
                except (ValueError, TypeError):
                    continue
                picture = _flac_picture(decoded) if name == "metadata_block_picture" else Picture(None, decoded)
                if picture:
                    audio.pictures.append(picture)
            continue
        _add(audio.tags, name, value.decode("utf-8", "replace"))


def _stream_info(data: bytes) -> tuple[int, int, int]:
    """(sample rate, channels, samples in all) of a FLAC STREAMINFO block."""
    rate = (data[10] << 12) | (data[11] << 4) | (data[12] >> 4)
    channels = ((data[12] >> 1) & 7) + 1
    samples = ((data[13] & 0x0F) << 32) | _be(data[14:18])
    return rate, channels, samples


def _read_flac(handle, start: int, size: int, want_pictures: bool) -> AudioFile:
    audio = AudioFile("flac", lossless=True)
    at = start + 4
    described = False
    commented = False
    while at + 4 <= size:
        handle.seek(at)
        head = handle.read(4)
        if len(head) < 4:
            break
        kind, length = head[0] & 0x7F, _be(head[1:4])
        body_at = at + 4
        at = body_at + length
        if kind == 0 and length >= 18:
            rate, channels, samples = _stream_info(handle.read(length))
            audio.sample_rate, audio.channels = rate, channels
            audio.length = samples / rate if rate else 0.0
            described = True
        elif kind == 4 and not commented:
            _vorbis_comments(handle.read(length), audio, want_pictures)
            commented = True
        elif kind == 6 and want_pictures and length <= _MAX_BLOCK:
            picture = _flac_picture(handle.read(length))
            if picture:
                audio.pictures.append(picture)
        if head[0] & 0x80:
            break
    if not described:
        raise UnreadableAudio("a FLAC with no stream information")
    return audio


# ------------------------------------------------------------------------ Ogg


def _ogg_packets(handle, size: int, wanted: int) -> tuple[int | None, list[bytes]]:
    """The first packets of the file's first stream: its headers."""
    at = 0
    serial = None
    packets: list[bytes] = []
    partial = bytearray()
    while at + 27 <= size and len(packets) < wanted:
        handle.seek(at)
        head = handle.read(27)
        if len(head) < 27 or head[:4] != b"OggS":
            break
        table = handle.read(head[26])
        body_at = at + 27 + len(table)
        at = body_at + sum(table)
        page_serial = _le(head[14:18])
        if serial is None:
            serial = page_serial
        if page_serial != serial:
            continue
        body = handle.read(sum(table))
        offset = 0
        for lace in table:
            partial += body[offset:offset + lace]
            offset += lace
            if len(partial) > _MAX_BLOCK:
                return serial, packets
            if lace < 255:
                packets.append(bytes(partial))
                partial = bytearray()
                if len(packets) >= wanted:
                    break
    return serial, packets


def _ogg_last_position(handle, size: int, serial: int) -> int | None:
    """The position the stream's last page ends at, in samples."""
    for span in (64 * 1024, 1024 * 1024, 16 * 1024 * 1024):
        start = max(0, size - span)
        handle.seek(start)
        tail = handle.read(size - start)
        at = len(tail)
        while True:
            at = tail.rfind(b"OggS", 0, at)
            if at < 0:
                break
            head = tail[at:at + 27]
            if len(head) == 27 and head[4] == 0 and _le(head[14:18]) == serial:
                position = struct.unpack("<q", head[6:14])[0]
                if position >= 0:
                    return position
        if start == 0:
            break
    return None


def _read_ogg(handle, size: int, want_pictures: bool) -> AudioFile:
    serial, packets = _ogg_packets(handle, size, 2)
    if serial is None or not packets:
        raise UnreadableAudio("an Ogg file with no stream")
    first = packets[0]
    second = packets[1] if len(packets) > 1 else b""
    last = _ogg_last_position(handle, size, serial)

    if first[:7] == b"\x01vorbis" and len(first) >= 16:
        audio = AudioFile("ogg", codec="vorbis")
        audio.channels, audio.sample_rate = first[11], _le(first[12:16])
        if second[:7] == b"\x03vorbis":
            _vorbis_comments(second[7:], audio, want_pictures)
        if last is not None and audio.sample_rate:
            audio.length = last / audio.sample_rate
        return audio
    if first[:8] == b"OpusHead" and len(first) >= 12:
        audio = AudioFile("opus", codec="opus")
        audio.channels, audio.sample_rate = first[9], 48000
        skipped = _le(first[10:12])
        if second[:8] == b"OpusTags":
            _vorbis_comments(second[8:], audio, want_pictures)
        if last is not None:
            audio.length = max(last - skipped, 0) / 48000
        return audio
    if first[:5] == b"\x7fFLAC" and len(first) >= 51:
        # FLAC in an Ogg stream: its blocks arrive one to a packet.
        audio = AudioFile("oggflac", codec="flac", lossless=True)
        rate, channels, _samples = _stream_info(first[17:51])
        audio.sample_rate, audio.channels = rate, channels
        _serial, packets = _ogg_packets(handle, size, 2 + _be(first[7:9]))
        for packet in packets[1:]:
            if packet and packet[0] & 0x7F == 4:
                _vorbis_comments(packet[4:], audio, want_pictures)
                break
        if last is not None and rate:
            audio.length = last / rate
        return audio
    raise UnreadableAudio("an Ogg stream that is not Vorbis, Opus or FLAC")


# ------------------------------------------------------------------------ MP4

_MP4_TEXT = {
    b"\xa9nam": "title",
    b"\xa9ART": "artist",
    b"aART": "albumartist",
    b"\xa9alb": "album",
    b"\xa9gen": "genre",
    b"\xa9day": "date",
    b"\xa9lyr": "\xa9lyr",
}
_MP4_FREEFORM = {
    "musicbrainz track id": "musicbrainz_trackid",
    "musicbrainz album id": "musicbrainz_albumid",
    "musicbrainz release group id": "musicbrainz_releasegroupid",
    # What says which release a file is from, and who it is by one by one.
    "musicbrainz album type": "releasetype",
    "releasetype": "releasetype",
    "artists": "artists",
    "media": "media",
    "barcode": "barcode",
    "catalognumber": "catalognumber",
}
_MP4_LOSSLESS = (b"alac", b"fLaC")


def _atoms(handle, start: int, end: int):
    """The atoms between two offsets: (name, where its content starts, where
    it ends)."""
    at = start
    while at + 8 <= end:
        handle.seek(at)
        head = handle.read(8)
        if len(head) < 8:
            return
        length, name = _be(head[:4]), head[4:8]
        header = 8
        if length == 1:
            wide = handle.read(8)
            if len(wide) < 8:
                return
            length, header = _be(wide), 16
        elif length == 0:
            length = end - at
        if length < header:
            return
        yield name, at + header, min(at + length, end)
        at += length


def _atom(handle, start: int, end: int, *names: bytes) -> tuple[int, int] | None:
    """The first atom on a path of names, as (content start, content end)."""
    for name in names:
        for found, body_at, body_end in _atoms(handle, start, end):
            if found == name:
                start, end = body_at, body_end
                break
        else:
            return None
    return start, end


def _mp4_values(handle, start: int, end: int, limit: int = _MAX_BLOCK) -> list[tuple[int, bytes]]:
    """An item's values: (what kind of data, the data)."""
    values = []
    for name, body_at, body_end in _atoms(handle, start, end):
        if name != b"data" or body_end - body_at < 8 or body_end - body_at > limit:
            continue
        handle.seek(body_at)
        body = handle.read(body_end - body_at)
        values.append((_be(body[1:4]), body[8:]))
    return values


def _mp4_text(kind: int, data: bytes) -> str:
    if kind in (2, 5):
        return data.decode("utf-16-be", "replace")
    return data.decode("utf-8", "replace")


def _mp4_item(handle, name: bytes, start: int, end: int, audio: AudioFile, want_pictures: bool) -> None:
    if name == b"covr":
        if want_pictures:
            for index, (_kind, data) in enumerate(_mp4_values(handle, start, end)):
                if data:
                    # The first picture is the cover; the atom has no way
                    # to say what the others are.
                    audio.pictures.append(Picture(FRONT_COVER if index == 0 else None, data))
        return
    values = _mp4_values(handle, start, end, limit=1024 * 1024)
    if name in _MP4_TEXT:
        for kind, data in values:
            text = _mp4_text(kind, data)
            if text:
                _add(audio.tags, _MP4_TEXT[name], text)
    elif name in (b"trkn", b"disk"):
        for _kind, data in values:
            if len(data) >= 4:
                number, total = _be(data[2:4]), _be(data[4:6]) if len(data) >= 6 else 0
                _add(audio.tags, "tracknumber" if name == b"trkn" else "discnumber", f"{number}/{total}" if total else str(number))
    elif name == b"cpil":
        for _kind, data in values:
            _add(audio.tags, "compilation", "1" if data[:1] not in (b"", b"\x00") else "0")
    elif name == b"gnre":
        for _kind, data in values:
            if len(data) >= 2 and 1 <= _be(data[:2]) <= len(GENRES):
                _add(audio.tags, "genre_number", GENRES[_be(data[:2]) - 1])
    elif name == b"----":
        label = None
        for part, body_at, body_end in _atoms(handle, start, end):
            if part == b"name" and body_end - body_at > 4:
                handle.seek(body_at + 4)
                label = handle.read(min(body_end - body_at - 4, 256)).decode("utf-8", "replace")
        key = _MP4_FREEFORM.get((label or "").strip().lower())
        if key:
            for kind, data in values:
                text = _mp4_text(kind, data)
                if text:
                    _add(audio.tags, key, text)


def _mp4_track(handle, start: int, end: int) -> tuple[float | None, bytes | None] | None:
    """(length, the sample format) of a track, if it is a sound track."""
    media = _atom(handle, start, end, b"mdia")
    if media is None:
        return None
    handler = _atom(handle, *media, b"hdlr")
    if handler is None:
        return None
    handle.seek(handler[0] + 8)
    if handle.read(4) != b"soun":
        return None
    length = None
    header = _atom(handle, *media, b"mdhd")
    if header is not None:
        handle.seek(header[0])
        body = handle.read(36)
        if body[:1] == b"\x01" and len(body) >= 32:
            scale, duration = _be(body[20:24]), _be(body[24:32])
        else:
            scale, duration = _be(body[12:16]), _be(body[16:20])
        length = duration / scale if scale else 0.0
    sample_format = None
    described = _atom(handle, *media, b"minf", b"stbl", b"stsd")
    if described is not None:
        handle.seek(described[0] + 8)
        entry = handle.read(8)
        if len(entry) == 8:
            sample_format = entry[4:8]
    return length, sample_format


def _read_mp4(handle, size: int, want_pictures: bool) -> AudioFile:
    movie = _atom(handle, 0, size, b"moov")
    if movie is None:
        raise UnreadableAudio("an MP4 with no movie header")
    audio = AudioFile("mp4")
    sound = None
    for name, body_at, body_end in _atoms(handle, *movie):
        if name == b"trak":
            sound = _mp4_track(handle, body_at, body_end)
            if sound is not None:
                break
    if sound is None:
        raise UnreadableAudio("an MP4 with no sound track")
    audio.length, sample_format = sound
    if sample_format:
        audio.codec = sample_format.decode("latin-1").strip().lower()
        audio.lossless = sample_format in _MP4_LOSSLESS

    meta = _atom(handle, *movie, b"udta", b"meta")
    if meta is not None:
        # Normally four bytes of version stand before the atoms inside;
        # some QuickTime writers leave them out.
        items = _atom(handle, meta[0] + 4, meta[1], b"ilst") or _atom(handle, meta[0], meta[1], b"ilst")
        if items is not None:
            for name, body_at, body_end in _atoms(handle, *items):
                try:
                    _mp4_item(handle, name, body_at, body_end, audio, want_pictures)
                except (IndexError, ValueError, struct.error):
                    continue
    numbered = audio.tags.pop("genre_number", None)
    if numbered and "genre" not in audio.tags:
        audio.tags["genre"] = numbered
    return audio


# ---------------------------------------------------------------- RIFF and AIFF


def _extended(data: bytes) -> float:
    """The 80-bit number an AIFF keeps its sample rate in."""
    exponent = _be(data[0:2]) & 0x7FFF
    mantissa = _be(data[2:10])
    if not exponent and not mantissa:
        return 0.0
    return mantissa * 2.0 ** (exponent - 16383 - 63)


def _read_chunks(handle, size: int, want_pictures: bool, aiff: bool) -> AudioFile:
    audio = AudioFile("aiff" if aiff else "wav", lossless=True)
    number = _be if aiff else _le
    at = 12
    byte_rate = rate = data_bytes = None
    frames = None
    described = False
    tagged: _Id3 | None = None
    while at + 8 <= size:
        handle.seek(at)
        head = handle.read(8)
        if len(head) < 8:
            break
        name, length = head[:4], number(head[4:8])
        body_at = at + 8
        at = body_at + length + (length & 1)
        if aiff and name == b"COMM" and length >= 18:
            body = handle.read(18)
            audio.channels, frames = _be(body[0:2]), _be(body[2:6])
            rate = _extended(body[8:18])
            audio.sample_rate = int(rate)
            described = True
        elif not aiff and name == b"fmt " and length >= 16:
            body = handle.read(16)
            audio.channels, rate, block_align = _le(body[2:4]), _le(body[4:8]), _le(body[12:14])
            # Bytes to the second: right for sound that is not plain
            # samples too (an MP3 in a WAV's clothes).
            byte_rate = _le(body[8:12]) or rate * block_align
            audio.sample_rate = rate
            audio.lossless = _le(body[0:2]) in (1, 3, 0xFFFE)
            described = True
        elif not aiff and name == b"data":
            data_bytes = min(length, max(size - body_at, 0))
        elif name.lower() == b"id3 " and tagged is None:
            found, _end = _read_id3v2(handle, body_at, min(body_at + length, size), want_pictures)
            if found is not None:
                tagged = found
    if not described:
        raise UnreadableAudio("no format chunk")
    if aiff:
        audio.length = frames / rate if rate and frames is not None else 0.0
    elif byte_rate and data_bytes is not None:
        audio.length = data_bytes / byte_rate
    else:
        audio.length = 0.0
    _apply_id3(audio, tagged)
    return audio


# ------------------------------------------------------------------------ ASF


def _guid(text: str) -> bytes:
    return uuid.UUID(text).bytes_le


_ASF_HEADER = _guid("75B22630-668E-11CF-A6D9-00AA0062CE6C")
_ASF_FILE_PROPERTIES = _guid("8CABDCA1-A947-11CF-8EE4-00C00C205365")
_ASF_STREAM_PROPERTIES = _guid("B7DC0791-A9B7-11CF-8EE6-00C00C205365")
_ASF_HEADER_EXTENSION = _guid("5FBF03B5-A92E-11CF-8EE3-00C00C205365")
_ASF_CODEC_LIST = _guid("86D15240-311D-11D0-A3A4-00A0C90348F6")
_ASF_CONTENT_DESCRIPTION = _guid("75B22633-668E-11CF-A6D9-00AA0062CE6C")
_ASF_EXTENDED_CONTENT = _guid("D2D0A440-E307-11D2-97F0-00A0C95EA850")
_ASF_METADATA = _guid("C5F8CBEA-5BAF-4877-8467-AA8C44FA4CCA")
_ASF_METADATA_LIBRARY = _guid("44231C94-9498-49D1-A141-1D134E457054")
_ASF_ENCRYPTION = (
    _guid("2211B3FB-BD23-11D2-B4B7-00A0C955FC6E"),
    _guid("298AE614-2622-4C17-B935-DAE07EE9289C"),
    _guid("43058533-6981-49E6-9B74-AD12CB86D58C"),
)
_ASF_AUDIO_STREAM = _guid("F8699E40-5B4D-11CF-A8FD-00805F5C442B")
_ASF_CODECS = {0x0160: "wma1", 0x0161: "wma", 0x0162: "wma-pro", 0x0163: "wma-lossless", 0x000A: "wma-voice"}
_ASF_DESCRIPTION_NAMES = ("Title", "Author", "Copyright", "Description", "Rating")


def _utf16(data: bytes) -> str:
    if len(data) % 2:
        data = data[:-1]
    return data.decode("utf-16-le", "replace").split("\x00")[0]


def _asf_value(kind: int, data: bytes, wide_flag: bool):
    """One attribute's value: text, a number, a flag, or bytes."""
    if kind == 0:
        return _utf16(data)
    if kind == 1:
        return bytes(data)
    if kind == 2:
        return bool(_le(data[:4 if wide_flag else 2]))
    if kind in (3, 4, 5):
        return _le(data)
    return bytes(data)


def _asf_extended(body: bytes, found: list) -> None:
    at = 2
    for _ in range(_le(body[0:2])):
        if at + 2 > len(body):
            break
        name_length = _le(body[at:at + 2])
        name = _utf16(body[at + 2:at + 2 + name_length])
        at += 2 + name_length
        kind, length = _le(body[at:at + 2]), _le(body[at + 2:at + 4])
        found.append((name, _asf_value(kind, body[at + 4:at + 4 + length], True)))
        at += 4 + length


def _asf_metadata(body: bytes, found: list) -> None:
    at = 2
    for _ in range(_le(body[0:2])):
        if at + 12 > len(body):
            break
        name_length, kind, length = _le(body[at + 4:at + 6]), _le(body[at + 6:at + 8]), _le(body[at + 8:at + 12])
        name = _utf16(body[at + 12:at + 12 + name_length])
        at += 12 + name_length
        found.append((name, _asf_value(kind, body[at:at + length], False)))
        at += length


def _asf_object(guid: bytes, body: bytes, audio: AudioFile, found: dict) -> None:
    """One header object. Attributes go into `found` by the object they
    came from: a name's values are read in the order description, extended
    description, metadata, metadata library, wherever the objects sit."""
    if guid == _ASF_FILE_PROPERTIES and len(body) >= 64:
        played, preroll = _le(body[40:48]), _le(body[56:64])
        audio.length = max(played / 10_000_000 - preroll / 1000, 0.0)
    elif guid == _ASF_STREAM_PROPERTIES and len(body) >= 62 and body[:16] == _ASF_AUDIO_STREAM:
        codec = _le(body[54:56])
        audio.codec = audio.codec or _ASF_CODECS.get(codec, f"0x{codec:04x}")
        audio.channels, audio.sample_rate = _le(body[56:58]), _le(body[58:62])
        if codec == 0x0163:
            audio.lossless = True
    elif guid == _ASF_CONTENT_DESCRIPTION and len(body) >= 10:
        lengths = [_le(body[index:index + 2]) for index in range(0, 10, 2)]
        at = 10
        for name, length in zip(_ASF_DESCRIPTION_NAMES, lengths):
            text = _utf16(body[at:at + length])
            at += length
            if text:
                found.setdefault(0, []).append((name, text))
    elif guid == _ASF_EXTENDED_CONTENT:
        _asf_extended(body, found.setdefault(1, []))
    elif guid == _ASF_METADATA:
        _asf_metadata(body, found.setdefault(2, []))
    elif guid == _ASF_METADATA_LIBRARY:
        _asf_metadata(body, found.setdefault(3, []))
    elif guid == _ASF_CODEC_LIST and len(body) >= 20:
        at = 20
        for _ in range(_le(body[16:20])):
            if at + 4 > len(body):
                break
            kind, name_length = _le(body[at:at + 2]), _le(body[at + 2:at + 4]) * 2
            name = _utf16(body[at + 4:at + 4 + name_length])
            at += 4 + name_length
            described = _le(body[at:at + 2]) * 2
            description = _utf16(body[at + 2:at + 2 + described])
            at += 2 + described
            noted = _le(body[at:at + 2])
            number = _le(body[at + 2:at + 4]) if noted >= 2 else None
            at += 2 + noted
            if kind == 2 and (number == 0x0163 or "lossless" in f"{name} {description}".lower()):
                audio.lossless = True
    elif guid in _ASF_ENCRYPTION:
        audio.protected = True
    elif guid == _ASF_HEADER_EXTENSION and len(body) >= 22:
        _asf_objects(body[22:22 + _le(body[18:22])], audio, found)


def _asf_objects(data: bytes, audio: AudioFile, found: dict) -> None:
    at = 0
    while at + 24 <= len(data):
        guid, length = data[at:at + 16], _le(data[at + 16:at + 24])
        if length < 24:
            break
        try:
            _asf_object(guid, data[at + 24:at + length], audio, found)
        except (IndexError, ValueError, struct.error):
            pass
        at += length


def _read_asf(handle, size: int) -> AudioFile:
    handle.seek(0)
    head = handle.read(30)
    if len(head) < 30:
        raise UnreadableAudio("a Windows Media file with no header")
    length = min(_le(head[16:24]), size)
    if length - 30 > _MAX_BLOCK:
        raise UnreadableAudio("a Windows Media header too large to read")
    audio = AudioFile("asf")
    found: dict[int, list] = {}
    _asf_objects(handle.read(max(length - 30, 0)), audio, found)
    for rank in sorted(found):
        audio.attributes.extend(found[rank])
    if audio.length is None:
        raise UnreadableAudio("a Windows Media file with no properties")
    return audio


# --------------------------------------------------------------------- reading

_MP4_FIRST_ATOMS = (b"ftyp", b"moov", b"free", b"wide", b"mdat", b"skip", b"pnot")
_MP4_SUFFIXES = (".m4a", ".mp4", ".m4b", ".m4p", ".m4r", ".alac")
_AAC_SUFFIXES = (".aac", ".adts")


def read_audio(path, pictures: bool = False) -> AudioFile:
    """What an audio file says about itself. `pictures` asks for the
    pictures inside it too; without it they are not read at all."""
    path = Path(path)
    suffix = path.suffix.lower()
    try:
        with open(path, "rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            head = handle.read(16)
            if head[:4] == b"fLaC":
                return _read_flac(handle, 0, size, pictures)
            if head[:4] == b"OggS":
                return _read_ogg(handle, size, pictures)
            if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
                return _read_chunks(handle, size, pictures, aiff=False)
            if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
                return _read_chunks(handle, size, pictures, aiff=True)
            if head == _ASF_HEADER:
                return _read_asf(handle, size)
            if head[4:8] == b"ftyp" or (suffix in _MP4_SUFFIXES and head[4:8] in _MP4_FIRST_ATOMS):
                return _read_mp4(handle, size, pictures)

            # An ID3 tag first, then MPEG audio (an MP3) or an AAC stream.
            tagged, audio_at = _read_id3v2(handle, 0, size, pictures)
            handle.seek(audio_at)
            if handle.read(4) == b"fLaC":
                # A FLAC someone put an ID3 tag in front of: its own
                # comments are its tags.
                return _read_flac(handle, audio_at, size, pictures)

            raw_at = _adts_start(handle, audio_at, size) if suffix in _AAC_SUFFIXES else None
            if raw_at is None and suffix not in (".mp3", ".mp2") and _find_mpeg(handle, audio_at, size) is None:
                raw_at = _adts_start(handle, audio_at, size)
            if raw_at is not None:
                audio = AudioFile("aac", codec="aac")
                audio.length = _adts_length(handle, raw_at, size)
            elif tagged is None and suffix not in (".mp3", ".mp2", ".mpga") and not _mpeg_frame(head[:4]):
                raise UnreadableAudio("not a container this reader knows")
            else:
                audio = AudioFile("mp3", codec="mp3")
                audio.length, frame = _mpeg_length(handle, audio_at, size)
                audio.sample_rate, audio.channels = frame.sample_rate, 1 if frame.mono else 2
            _apply_id3(audio, tagged, _read_id3v1(handle, size))
            return audio
    except (struct.error, IndexError) as error:
        raise UnreadableAudio(f"damaged audio file: {error}") from error
