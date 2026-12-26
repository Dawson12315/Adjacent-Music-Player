"""Writing tags into test files.

Only the tests write tags: the server never opens an audio file to change
it. Each writer here puts tags where a tagger for that container puts
them, from the published layout of the format, so that the tests can make
the files the scanner will meet without a tagging library.

    ID3      id3_text / id3_picture / id3_lyrics / id3_timed_lyrics /
             id3_identifier, then write_id3 (an MP3, or the ID3 chunk of
             a WAV or an AIFF)
    APEv2    write_ape
    Vorbis   write_vorbis (FLAC, and Vorbis, Opus or FLAC in Ogg)
    MP4      mp4_text / mp4_pair / mp4_flag / mp4_cover, then write_mp4
    ASF      write_asf (a WMA)
"""

from __future__ import annotations

import base64
import struct
import uuid
from pathlib import Path

# ------------------------------------------------------------------------ ID3


def _synchsafe(number: int) -> bytes:
    return bytes([(number >> 21) & 0x7F, (number >> 14) & 0x7F, (number >> 7) & 0x7F, number & 0x7F])


def _unsynchsafe(data: bytes) -> int:
    value = 0
    for byte in data:
        value = (value << 7) | (byte & 0x7F)
    return value


def _encoded(text: str, encoding: int) -> bytes:
    if encoding == 1:
        return b"\xff\xfe" + text.encode("utf-16-le")
    if encoding == 2:
        return text.encode("utf-16-be")
    if encoding == 3:
        return text.encode("utf-8")
    return text.encode("latin-1")


def _end(encoding: int) -> bytes:
    return b"\x00\x00" if encoding in (1, 2) else b"\x00"


def id3_text(name: str, values, encoding: int = 3, version: int = 4) -> tuple[str, bytes]:
    """A text frame. ID3v2.4 keeps several values apart; ID3v2.3 has one
    value, and taggers write several into it with a slash between them."""
    values = list(values) if isinstance(values, (list, tuple)) else [values]
    if version == 3 and len(values) > 1:
        values = ["/".join(values)]
    return name, bytes([encoding]) + _end(encoding).join(_encoded(value, encoding) for value in values)


def id3_picture(mime: str, data: bytes, kind: int = 3) -> tuple[str, bytes]:
    return "APIC", b"\x00" + mime.encode("latin-1") + b"\x00" + bytes([kind]) + b"\x00" + data


def id3_lyrics(text: str, language: str = "eng") -> tuple[str, bytes]:
    return "USLT", b"\x03" + language.encode("ascii") + b"\x00" + text.encode("utf-8")


def id3_timed_lyrics(lines, language: str = "eng", time_format: int = 2) -> tuple[str, bytes]:
    """Lines as (text, time); format 2 counts the time in milliseconds."""
    body = b"\x03" + language.encode("ascii") + bytes([time_format, 1]) + b"\x00"
    for text, when in lines:
        body += text.encode("utf-8") + b"\x00" + struct.pack(">I", when)
    return "SYLT", body


def id3_identifier(owner: str, identifier: str) -> tuple[str, bytes]:
    return "UFID", owner.encode("latin-1") + b"\x00" + identifier.encode("ascii")


def id3_tag(frames, version: int = 4, padding: int = 0) -> bytes:
    body = b""
    for name, data in frames:
        size = _synchsafe(len(data)) if version == 4 else struct.pack(">I", len(data))
        body += name.encode("ascii") + size + b"\x00\x00" + data
    body += b"\x00" * padding
    return b"ID3" + bytes([version, 0, 0]) + _synchsafe(len(body)) + body


def _frames_of(tag: bytes) -> tuple[int, list[tuple[str, bytes]]]:
    """The frames of a plain tag (no options set), to add to them."""
    version = tag[3]
    assert version in (3, 4) and tag[5] == 0, "a tag this writer does not take apart"
    frames = []
    at, end = 10, 10 + _unsynchsafe(tag[6:10])
    while at + 10 <= end and tag[at] != 0:
        size = _unsynchsafe(tag[at + 4:at + 8]) if version == 4 else struct.unpack(">I", tag[at + 4:at + 8])[0]
        frames.append((tag[at:at + 4].decode("ascii"), tag[at + 10:at + 10 + size]))
        at += 10 + size
    return version, frames


def write_id3(path: Path, frames, version: int = 4, keep: bool = False) -> None:
    """Put an ID3v2 tag on a file: at the front of an MP3, in a chunk of
    its own at the end of a WAV or an AIFF. `keep` adds the frames to the
    tag the file has (in that tag's version)."""
    path = Path(path)
    data = path.read_bytes()
    suffix = path.suffix.lower()
    if suffix in (".wav", ".aif", ".aiff"):
        wave = suffix == ".wav"
        tag = id3_tag(frames, version)
        chunk = (b"id3 " if wave else b"ID3 ") + struct.pack("<I" if wave else ">I", len(tag)) + tag
        if len(tag) % 2:
            chunk += b"\x00"
        data += chunk
        data = data[:4] + struct.pack("<I" if wave else ">I", len(data) - 8) + data[8:]
        path.write_bytes(data)
        return

    existing: list[tuple[str, bytes]] = []
    if data[:3] == b"ID3":
        length = 10 + _unsynchsafe(data[6:10])
        if keep:
            version, existing = _frames_of(data[:length])
        data = data[length:]
    path.write_bytes(id3_tag(existing + list(frames), version, padding=64) + data)


# ---------------------------------------------------------------------- APEv2


def write_ape(path: Path, items) -> None:
    """An APEv2 tag at the end of the file. A value is text, a list of
    texts (kept apart by a zero byte) or bytes."""
    body = b""
    count = 0
    for name, value in items:
        if isinstance(value, bytes):
            data, flags = value, 2
        else:
            values = value if isinstance(value, (list, tuple)) else [value]
            data, flags = "\x00".join(values).encode("utf-8"), 0
        body += struct.pack("<II", len(data), flags) + name.encode("ascii") + b"\x00" + data
        count += 1
    size = len(body) + 32
    ends = [b"APETAGEX" + struct.pack("<IIII", 2000, size, count, flags) + b"\x00" * 8 for flags in (0xA0000000, 0x80000000)]
    with open(path, "ab") as handle:
        handle.write(ends[0] + body + ends[1])


# ------------------------------------------------------------- Vorbis comments


def _comments(vendor: bytes, comments) -> bytes:
    body = struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", len(comments))
    for name, value in comments:
        entry = name.encode("ascii") + b"=" + value.encode("utf-8")
        body += struct.pack("<I", len(entry)) + entry
    return body


def _comments_of(body: bytes) -> tuple[bytes, list[tuple[str, str]]]:
    length = struct.unpack("<I", body[:4])[0]
    vendor = body[4:4 + length]
    at = 4 + length
    count = struct.unpack("<I", body[at:at + 4])[0]
    at += 4
    found = []
    for _ in range(count):
        length = struct.unpack("<I", body[at:at + 4])[0]
        name, _sep, value = body[at + 4:at + 4 + length].partition(b"=")
        found.append((name.decode("ascii"), value.decode("utf-8")))
        at += 4 + length
    return vendor, found


def flac_picture(kind: int, mime: str, data: bytes) -> bytes:
    """A FLAC picture block's content (an Ogg file keeps the same thing,
    base64, in a METADATA_BLOCK_PICTURE comment)."""
    mime_bytes = mime.encode("ascii")
    return (
        struct.pack(">I", kind)
        + struct.pack(">I", len(mime_bytes)) + mime_bytes
        + struct.pack(">I", 0)
        + b"\x00" * 16
        + struct.pack(">I", len(data)) + data
    )


def _merged(existing, comments, keep: bool):
    replaced = {name.upper() for name, _value in comments}
    kept = [(name, value) for name, value in existing if name.upper() not in replaced] if keep else []
    return kept + list(comments)


def _write_flac(path: Path, comments, pictures, keep: bool) -> None:
    data = path.read_bytes()
    assert data[:4] == b"fLaC"
    blocks = []
    at = 4
    while True:
        kind, length = data[at] & 0x7F, int.from_bytes(data[at + 1:at + 4], "big")
        blocks.append((kind, data[at + 4:at + 4 + length]))
        last = data[at] & 0x80
        at += 4 + length
        if last:
            break
    vendor, existing = b"tests", []
    for kind, body in blocks:
        if kind == 4:
            vendor, existing = _comments_of(body)
    made = [(kind, body) for kind, body in blocks if kind == 0]
    made.append((4, _comments(vendor, _merged(existing, comments, keep))))
    made += [(kind, body) for kind, body in blocks if kind not in (0, 1, 4) and (keep or kind != 6)]
    made += [(6, flac_picture(*picture)) for picture in pictures]
    out = b"fLaC"
    for index, (kind, body) in enumerate(made):
        out += bytes([kind | (0x80 if index == len(made) - 1 else 0)]) + len(body).to_bytes(3, "big") + body
    path.write_bytes(out + data[at:])


_OGG_CRC = []
for _index in range(256):
    _register = _index << 24
    for _bit in range(8):
        _register = ((_register << 1) ^ 0x04C11DB7) if _register & 0x80000000 else (_register << 1)
    _OGG_CRC.append(_register & 0xFFFFFFFF)


def _ogg_crc(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _OGG_CRC[((crc >> 24) ^ byte) & 0xFF]
    return crc


def _ogg_page(serial: int, sequence: int, flags: int, granule: bytes, table: bytes, body: bytes) -> bytes:
    head = b"OggS\x00" + bytes([flags]) + granule + struct.pack("<II", serial, sequence) + b"\x00" * 4 + bytes([len(table)]) + table
    crc = _ogg_crc(head + body)
    return head[:22] + struct.pack("<I", crc) + head[26:] + body


def _write_ogg(path: Path, comments, pictures, keep: bool) -> None:
    data = path.read_bytes()
    pages = []
    at = 0
    while at + 27 <= len(data) and data[at:at + 4] == b"OggS":
        count = data[at + 26]
        table = data[at + 27:at + 27 + count]
        body_at = at + 27 + count
        pages.append({
            "flags": data[at + 5],
            "granule": data[at + 6:at + 14],
            "serial": struct.unpack("<I", data[at + 14:at + 18])[0],
            "table": table,
            "body": data[body_at:body_at + sum(table)],
        })
        at = body_at + sum(table)
    serial = pages[0]["serial"]
    assert all(page["serial"] == serial for page in pages), "one stream to a test file"

    # The header packets, and the page the audio starts on.
    first = pages[0]["body"]
    if first[:7] == b"\x01vorbis":
        kind, wanted = "vorbis", 3
    elif first[:8] == b"OpusHead":
        kind, wanted = "opus", 2
    elif first[:5] == b"\x7fFLAC":
        kind, wanted = "flac", None  # until the block marked as the last
    else:
        raise ValueError(f"No tag writer for the stream in {path}")
    packets: list[bytes] = []
    partial = b""
    audio_from = None
    for index, page in enumerate(pages):
        offset = 0
        for lace in page["table"]:
            partial += page["body"][offset:offset + lace]
            offset += lace
            if lace < 255:
                packets.append(partial)
                partial = b""
        done = len(packets) >= wanted if wanted else (len(packets) > 1 and packets[-1][0] & 0x80)
        if done and not partial:
            audio_from = index + 1
            break
    assert audio_from is not None, "the stream's headers never end"

    for picture in pictures:
        comments = list(comments) + [("METADATA_BLOCK_PICTURE", base64.b64encode(flac_picture(*picture)).decode("ascii"))]
    for index, packet in enumerate(packets):
        if kind == "vorbis" and packet[:7] == b"\x03vorbis":
            vendor, existing = _comments_of(packet[7:])
            packets[index] = b"\x03vorbis" + _comments(vendor, _merged(existing, comments, keep)) + b"\x01"
        elif kind == "opus" and packet[:8] == b"OpusTags":
            vendor, existing = _comments_of(packet[8:])
            packets[index] = b"OpusTags" + _comments(vendor, _merged(existing, comments, keep))
        elif kind == "flac" and index > 0 and packet[0] & 0x7F == 4:
            vendor, existing = _comments_of(packet[4:])
            body = _comments(vendor, _merged(existing, comments, keep))
            packets[index] = bytes([packet[0]]) + len(body).to_bytes(3, "big") + body

    out = _ogg_page(serial, 0, 0x02, b"\x00" * 8, bytes([len(packets[0])]), packets[0])
    sequence = 1
    laces: list[int] = []
    for packet in packets[1:]:
        laces += [255] * (len(packet) // 255) + [len(packet) % 255]
    body = b"".join(packets[1:])
    offset = 0
    continued = False
    for start in range(0, len(laces), 255):
        table = bytes(laces[start:start + 255])
        ends_a_packet = any(lace < 255 for lace in table)
        out += _ogg_page(serial, sequence, 0x01 if continued else 0x00, b"\x00" * 8 if ends_a_packet else b"\xff" * 8, table, body[offset:offset + sum(table)])
        offset += sum(table)
        continued = table[-1] == 255
        sequence += 1
    for page in pages[audio_from:]:
        out += _ogg_page(serial, sequence, page["flags"], page["granule"], page["table"], page["body"])
        sequence += 1
    path.write_bytes(out)


def write_vorbis(path: Path, comments, pictures=(), keep: bool = False) -> None:
    """Vorbis comments as (name, value), and pictures as (kind, mime,
    bytes): on a FLAC, or on Vorbis, Opus or FLAC in an Ogg file. `keep`
    leaves the comments the file has, but for the names given."""
    path = Path(path)
    if path.read_bytes()[:4] == b"fLaC":
        _write_flac(path, list(comments), list(pictures), keep)
    else:
        _write_ogg(path, list(comments), list(pictures), keep)


# ------------------------------------------------------------------------ MP4


def mp4_text(name: bytes, values) -> tuple[bytes, list[tuple[int, bytes]]]:
    values = values if isinstance(values, (list, tuple)) else [values]
    return name, [(1, value.encode("utf-8")) for value in values]


def mp4_pair(name: bytes, number: int, total: int = 0) -> tuple[bytes, list[tuple[int, bytes]]]:
    """A track or disc number and how many there are."""
    data = struct.pack(">HHH", 0, number, total) + (b"\x00\x00" if name == b"trkn" else b"")
    return name, [(0, data)]


def mp4_flag(name: bytes, on: bool = True) -> tuple[bytes, list[tuple[int, bytes]]]:
    return name, [(21, b"\x01" if on else b"\x00")]


def mp4_cover(data: bytes, png: bool = False) -> tuple[bytes, list[tuple[int, bytes]]]:
    return b"covr", [(14 if png else 13, data)]


def _atom(name: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body) + 8) + name + body


def _children(data: bytes) -> list[tuple[bytes, bytes]]:
    """(name, the whole atom) for each atom in a run of them."""
    found = []
    at = 0
    while at + 8 <= len(data):
        size = struct.unpack(">I", data[at:at + 4])[0]
        if size < 8:
            break
        found.append((data[at + 4:at + 8], data[at:at + size]))
        at += size
    return found


def _shift_offsets(atom: bytes, delta: int) -> bytes:
    """Move a movie's chunk offsets on by `delta` (its sound has moved)."""
    name, body = atom[4:8], atom[8:]
    if name in (b"moov", b"trak", b"mdia", b"minf", b"stbl"):
        return _atom(name, b"".join(_shift_offsets(child, delta) for _name, child in _children(body)))
    if name in (b"stco", b"co64"):
        width, code = (4, ">I") if name == b"stco" else (8, ">Q")
        count = struct.unpack(">I", body[4:8])[0]
        entries = b"".join(
            struct.pack(code, struct.unpack(code, body[8 + index * width:8 + (index + 1) * width])[0] + delta)
            for index in range(count)
        )
        return _atom(name, body[:8] + entries)
    return atom


def write_mp4(path: Path, items, keep: bool = False) -> None:
    """Put iTunes-style items into an MP4. `keep` leaves the items the
    file has, but for the names given."""
    path = Path(path)
    data = path.read_bytes()
    top = _children(data)
    offsets = {}
    at = 0
    for name, atom in top:
        offsets.setdefault(name, at)
        at += len(atom)
    movie = dict(top)[b"moov"]
    movie_children = _children(movie[8:])
    user = dict(movie_children).get(b"udta", _atom(b"udta", b""))
    user_children = _children(user[8:])
    meta = dict(user_children).get(b"meta")
    handler = _atom(b"hdlr", b"\x00" * 8 + b"mdir" + b"appl" + b"\x00" * 9)
    existing: list[tuple[bytes, bytes]] = []
    if meta is not None:
        for name, atom in _children(meta[12:]):
            if name == b"hdlr":
                handler = atom
            elif name == b"ilst":
                existing = _children(atom[8:])
    replaced = {name for name, _values in items}
    listed = b"".join(atom for name, atom in existing if keep and name not in replaced)
    for name, values in items:
        listed += _atom(name, b"".join(_atom(b"data", struct.pack(">II", kind, 0) + value) for kind, value in values))
    new_meta = _atom(b"meta", b"\x00" * 4 + handler + _atom(b"ilst", listed))
    new_user = _atom(b"udta", b"".join(atom for name, atom in user_children if name != b"meta") + new_meta)
    new_movie = _atom(b"moov", b"".join(atom for name, atom in movie_children if name != b"udta") + new_user)
    if offsets[b"moov"] < offsets.get(b"mdat", -1):
        new_movie = _shift_offsets(new_movie, len(new_movie) - len(movie))
    start = offsets[b"moov"]
    path.write_bytes(data[:start] + new_movie + data[start + len(movie):])


# ------------------------------------------------------------------------ ASF


def _guid(text: str) -> bytes:
    return uuid.UUID(text).bytes_le


_ASF_HEADER = _guid("75B22630-668E-11CF-A6D9-00AA0062CE6C")
_ASF_FILE_PROPERTIES = _guid("8CABDCA1-A947-11CF-8EE4-00C00C205365")
_ASF_HEADER_EXTENSION = _guid("5FBF03B5-A92E-11CF-8EE3-00C00C205365")
_ASF_EXTENSION_RESERVED = _guid("ABD3D211-A9BA-11CF-8EE6-00C00C205365")
_ASF_CONTENT_DESCRIPTION = _guid("75B22633-668E-11CF-A6D9-00AA0062CE6C")
_ASF_EXTENDED_CONTENT = _guid("D2D0A440-E307-11D2-97F0-00A0C95EA850")
_ASF_METADATA_LIBRARY = _guid("44231C94-9498-49D1-A141-1D134E457054")
_ASF_DESCRIBED = ("Title", "Author", "Copyright", "Description", "Rating")


def _asf_text(text: str) -> bytes:
    return text.encode("utf-16-le") + b"\x00\x00"


def _asf_value(value, flag_width: int) -> tuple[int, bytes]:
    if isinstance(value, bool):
        return 2, int(value).to_bytes(flag_width, "little")
    if isinstance(value, int):
        return 3, struct.pack("<I", value)
    if isinstance(value, (bytes, bytearray)):
        return 1, bytes(value)
    return 0, _asf_text(value)


def _asf_object(guid: bytes, body: bytes) -> bytes:
    return guid + struct.pack("<Q", len(body) + 24) + body


def _asf_objects(data: bytes) -> list[tuple[bytes, bytes]]:
    found = []
    at = 0
    while at + 24 <= len(data):
        size = struct.unpack("<Q", data[at + 16:at + 24])[0]
        found.append((data[at:at + 16], data[at + 24:at + size]))
        at += size
    return found


def write_asf(path: Path, attributes) -> None:
    """Attributes as (name, value) on a WMA, where Windows Media Player
    puts them: the five the format has always had in the content
    description, the first value of any other name in the extended one, and
    a name's further values (and anything too large for that) in the
    metadata library. A value is text, a flag, a number or bytes."""
    path = Path(path)
    data = path.read_bytes()
    assert data[:16] == _ASF_HEADER
    header_size = struct.unpack("<Q", data[16:24])[0]
    objects = [
        (guid, body)
        for guid, body in _asf_objects(data[30:header_size])
        if guid not in (_ASF_CONTENT_DESCRIPTION, _ASF_EXTENDED_CONTENT)
    ]

    described: dict[str, str] = {}
    extended: list[tuple[str, int, bytes]] = []
    library: list[tuple[str, int, bytes]] = []
    seen: set[str] = set()
    for name, value in attributes:
        first = name not in seen
        seen.add(name)
        if first and name in _ASF_DESCRIBED and isinstance(value, str):
            described[name] = value
            continue
        kind, encoded = _asf_value(value, 4)
        if first and len(encoded) <= 0xFFFF:
            extended.append((name, kind, encoded))
        else:
            library.append((name, *_asf_value(value, 2)))

    if described:
        texts = [_asf_text(described[name]) if name in described else b"" for name in _ASF_DESCRIBED]
        objects.append((_ASF_CONTENT_DESCRIPTION, b"".join(struct.pack("<H", len(text)) for text in texts) + b"".join(texts)))
    if extended:
        body = struct.pack("<H", len(extended))
        for name, kind, encoded in extended:
            label = _asf_text(name)
            body += struct.pack("<H", len(label)) + label + struct.pack("<HH", kind, len(encoded)) + encoded
        objects.append((_ASF_EXTENDED_CONTENT, body))

    extension = b""
    for guid, body in objects:
        if guid == _ASF_HEADER_EXTENSION:
            extension = b"".join(
                _asf_object(inner, inner_body)
                for inner, inner_body in _asf_objects(body[22:22 + struct.unpack("<I", body[18:22])[0]])
                if inner != _ASF_METADATA_LIBRARY
            )
    if library:
        body = struct.pack("<H", len(library))
        for name, kind, encoded in library:
            label = _asf_text(name)
            body += struct.pack("<HHHHI", 0, 0, len(label), kind, len(encoded)) + label + encoded
        extension += _asf_object(_ASF_METADATA_LIBRARY, body)
    objects = [(guid, body) for guid, body in objects if guid != _ASF_HEADER_EXTENSION]
    objects.append((_ASF_HEADER_EXTENSION, _ASF_EXTENSION_RESERVED + struct.pack("<HI", 6, len(extension)) + extension))

    made = b"".join(_asf_object(guid, body) for guid, body in objects)
    header = _ASF_HEADER + struct.pack("<QI", len(made) + 30, len(objects)) + b"\x01\x02" + made
    out = bytearray(header + data[header_size:])
    properties = out.find(_ASF_FILE_PROPERTIES)
    if properties >= 0:
        out[properties + 40:properties + 48] = struct.pack("<Q", len(out))
    path.write_bytes(bytes(out))
