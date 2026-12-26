"""The server's own tag reader, container by container.

`tag_reader` reads every file the scanner imports and depends on nothing.
The scanner tests show it through whole libraries; these go to the parts a
tidy library never reaches: the three versions of ID3 and the options a
tag can be written with, a tag larger than one Ogg page, an MP4 written by
QuickTime, a length that has to be worked out, and files that are damaged
or are not audio at all.
"""

import os
import shutil
import struct
import zlib
from pathlib import Path

import pytest

from tag_writer import (
    flac_picture,
    id3_identifier,
    id3_lyrics,
    id3_picture,
    id3_tag,
    id3_text,
    id3_timed_lyrics,
    mp4_cover,
    mp4_flag,
    mp4_pair,
    mp4_text,
    write_ape,
    write_asf,
    write_id3,
    write_mp4,
    write_vorbis,
)

from app.services.metadata import extract_embedded_cover, extract_track_metadata
from app.services.tag_reader import GENRES, UnreadableAudio, genre_names, read_ape_items, read_audio

AUDIO = Path(__file__).parent / "fixtures" / "audio"
COVERS = Path(__file__).parent / "fixtures" / "covers"
PICTURE = (COVERS / "cover-blue.jpg").read_bytes()


def _copy(tmp_path: Path, fixture: str, name: str | None = None) -> Path:
    target = tmp_path / (name or fixture)
    shutil.copyfile(AUDIO / fixture, target)
    return target


def _mp3_with(tmp_path: Path, tag: bytes, name: str = "song.mp3", tail: bytes = b"") -> Path:
    target = tmp_path / name
    target.write_bytes(tag + (AUDIO / "untagged.mp3").read_bytes() + tail)
    return target


def _synchsafe(number: int) -> bytes:
    return bytes([(number >> 21) & 0x7F, (number >> 14) & 0x7F, (number >> 7) & 0x7F, number & 0x7F])


# --- One set of names, whatever the container ---------------------------------


def _tag_it(path: Path) -> None:
    """The same tags on a file, in the way its container keeps them."""
    suffix = path.suffix.lower()
    if suffix in (".mp3", ".wav", ".aiff"):
        write_id3(path, [
            id3_text("TIT2", "Harbour Lights"),
            id3_text("TPE1", ["Mara Venn", "The Quiet Hours"]),
            id3_text("TPE2", "Mara Venn"),
            id3_text("TALB", "Low Tide"),
            id3_text("TCON", "Folk"),
            id3_text("TRCK", "3/11"),
            id3_text("TPOS", "1/2"),
            id3_text("TDRC", "2009-04-17"),
            id3_text("TCMP", "1"),
            id3_identifier("http://musicbrainz.org", "0a1b2c3d-0000-4000-8000-00000000abcd"),
            id3_picture("image/jpeg", PICTURE),
        ])
    elif suffix in (".flac", ".ogg", ".opus"):
        write_vorbis(path, [
            ("TITLE", "Harbour Lights"), ("ARTIST", "Mara Venn"), ("ARTIST", "The Quiet Hours"),
            ("ALBUMARTIST", "Mara Venn"), ("ALBUM", "Low Tide"), ("GENRE", "Folk"),
            ("TRACKNUMBER", "3/11"), ("DISCNUMBER", "1/2"), ("DATE", "2009-04-17"), ("COMPILATION", "1"),
            ("MUSICBRAINZ_TRACKID", "0a1b2c3d-0000-4000-8000-00000000abcd"),
        ], [(3, "image/jpeg", PICTURE)])
    elif suffix == ".m4a":
        write_mp4(path, [
            mp4_text(b"\xa9nam", "Harbour Lights"), mp4_text(b"\xa9ART", ["Mara Venn", "The Quiet Hours"]),
            mp4_text(b"aART", "Mara Venn"), mp4_text(b"\xa9alb", "Low Tide"), mp4_text(b"\xa9gen", "Folk"),
            mp4_pair(b"trkn", 3, 11), mp4_pair(b"disk", 1, 2), mp4_text(b"\xa9day", "2009-04-17"), mp4_flag(b"cpil"),
            (b"----", [(1, b"0a1b2c3d-0000-4000-8000-00000000abcd")]),
            mp4_cover(PICTURE),
        ])
    elif suffix == ".wma":
        write_asf(path, [
            ("Title", "Harbour Lights"), ("Author", "Mara Venn"), ("Author", "The Quiet Hours"),
            ("WM/AlbumArtist", "Mara Venn"), ("WM/AlbumTitle", "Low Tide"), ("WM/Genre", "Folk"),
            ("WM/TrackNumber", "3"), ("WM/PartOfSet", "1/2"), ("WM/Year", "2009"), ("WM/IsCompilation", True),
            ("MusicBrainz/Track Id", "0a1b2c3d-0000-4000-8000-00000000abcd"),
            ("WM/Picture", struct.pack("<BI", 3, len(PICTURE)) + "image/jpeg".encode("utf-16-le") + b"\x00\x00\x00\x00" + PICTURE),
        ])


@pytest.mark.parametrize("fixture", ["mp3", "flac", "ogg", "opus", "m4a", "wav", "aiff", "wma"])
def test_every_container_is_read_under_the_same_names(tmp_path, fixture):
    path = _copy(tmp_path, f"untagged.{fixture}")
    before = extract_track_metadata(str(path))
    if fixture == "m4a":
        # A freeform item is told apart by the name inside it.
        data = path.read_bytes()
    _tag_it(path)
    if fixture == "m4a":
        named = b"----" + struct.pack(">I", 28) + b"mean" + b"\x00" * 4 + b"com.apple.iTunes" + struct.pack(">I", 32) + b"name" + b"\x00" * 4 + b"MusicBrainz Track Id"
        data = path.read_bytes()
        at = data.index(b"----")
        size = struct.unpack(">I", data[at - 4:at])[0]
        item = struct.pack(">I", size + len(named) - 4) + named + data[at + 4:at - 4 + size]
        path.write_bytes(data[:at - 4] + item + data[at - 4 + size:])
        _grow_parents(path, at - 4, len(named) - 4)

    read = extract_track_metadata(str(path))
    assert read["title"] == "Harbour Lights"
    assert read["artist"] == "Mara Venn; The Quiet Hours"
    assert read["album_artist"] == "Mara Venn"
    assert read["album"] == "Low Tide"
    assert read["genre"] == "Folk"
    assert (read["track_number"], read["disc_number"], read["year"]) == (3, 1, 2009)
    assert read["compilation"] is True
    assert read["musicbrainz_recording_id"] == "0a1b2c3d-0000-4000-8000-00000000abcd"
    # Tags are beside the sound, not part of it: the length is what it was.
    assert read["duration_seconds"] == pytest.approx(before["duration_seconds"], abs=0.001)
    assert extract_embedded_cover(str(path)) == PICTURE
    # And a picture is not read at all unless it is asked for.
    assert read_audio(path).pictures == []
    assert [picture.kind for picture in read_audio(path, pictures=True).pictures] in ([3], [])


def _grow_parents(path: Path, inside: int, by: int) -> None:
    """After bytes were put into an MP4 at `inside`, make every atom that
    holds that place as much larger."""
    data = bytearray(path.read_bytes())

    def walk(start: int, end: int, skip: int = 0) -> None:
        at = start + skip
        while at + 8 <= end:
            size = struct.unpack(">I", data[at:at + 4])[0]
            if size < 8:
                return
            if at <= inside < at + size + by:
                name = bytes(data[at + 4:at + 8])
                if name in (b"moov", b"udta", b"meta", b"ilst"):
                    data[at:at + 4] = struct.pack(">I", size + by)
                    walk(at + 8, at + size + by, 4 if name == b"meta" else 0)
                return
            at += size

    walk(0, len(data))
    path.write_bytes(bytes(data))


@pytest.mark.parametrize("fixture", ["mp3", "flac", "ogg", "opus", "m4a", "wav", "aiff", "wma"])
def test_every_fixture_is_as_long_as_its_sound(fixture):
    expected = {"m4a": 0.328, "wma": 1.0}.get(fixture, 0.2)
    assert read_audio(AUDIO / f"untagged.{fixture}").length == pytest.approx(expected, abs=0.001)


# --- ID3 ----------------------------------------------------------------------


def test_the_oldest_id3_with_its_three_letter_frames(tmp_path):
    def frame(name: bytes, body: bytes) -> bytes:
        return name + len(body).to_bytes(3, "big") + body

    body = (
        frame(b"TT2", b"\x00Old Song")
        + frame(b"TP1", b"\x00Old Singer")
        + frame(b"TAL", b"\x00Old Record")
        + frame(b"TRK", b"\x004/9")
        + frame(b"TYE", b"\x001998")
        + frame(b"TCO", b"\x00(17)")
        + frame(b"PIC", b"\x00JPG\x03\x00" + PICTURE)
    )
    path = _mp3_with(tmp_path, b"ID3\x02\x00\x00" + _synchsafe(len(body)) + body)
    read = extract_track_metadata(str(path))
    assert (read["title"], read["artist"], read["album"]) == ("Old Song", "Old Singer", "Old Record")
    assert (read["track_number"], read["year"], read["genre"]) == (4, 1998, "Rock")
    assert extract_embedded_cover(str(path)) == PICTURE


def test_old_three_letter_names_in_a_newer_tag(tmp_path):
    # An old iTunes brought a tag up to ID3v2.3 and left the frames their
    # ID3v2.2 names, a zero filling the fourth place.
    def frame(name: bytes, body: bytes) -> bytes:
        return name + b"\x00" + struct.pack(">I", len(body)) + b"\x00\x00" + body

    body = (
        frame(b"TT2", b"\x00Carried Over")
        + frame(b"TP1", b"\x00The Singer")
        + frame(b"TAL", b"\x00The Record")
        + frame(b"TRK", b"\x009/12")
        + frame(b"TYE", b"\x002003")
        # ...and its picture's description ended with one zero too many.
        + frame(b"PIC", b"\x00JPG\x03\x00\x00" + PICTURE)
    )
    path = _mp3_with(tmp_path, b"ID3\x03\x00\x00" + _synchsafe(len(body) + 300) + body + b"\x00" * 300)
    read = extract_track_metadata(str(path))
    assert (read["title"], read["artist"], read["album"]) == ("Carried Over", "The Singer", "The Record")
    assert (read["track_number"], read["year"]) == (9, 2003)
    assert extract_embedded_cover(str(path)) == PICTURE


def test_a_tag_written_with_zeros_after_its_ff_bytes(tmp_path):
    # UTF-16 text starts with FF FE: the option that keeps a tag from
    # looking like sound puts a zero after every FF.
    frames = [id3_text("TIT2", "Señal", 1, 3), id3_text("TPE1", "Aurélie", 1, 3), id3_picture("image/jpeg", b"\xff\xd8\xff\xe0" + PICTURE)]
    plain = id3_tag(frames, 3)[10:]
    body = plain.replace(b"\xff", b"\xff\x00")
    path = _mp3_with(tmp_path, b"ID3\x03\x00\x80" + _synchsafe(len(body)) + body)
    read = extract_track_metadata(str(path))
    assert (read["title"], read["artist"]) == ("Señal", "Aurélie")
    assert extract_embedded_cover(str(path)) == b"\xff\xd8\xff\xe0" + PICTURE


@pytest.mark.parametrize("version", [3, 4])
def test_an_extended_header_is_stepped_over(tmp_path, version):
    frames = id3_tag([id3_text("TIT2", "After The Header", 0, version)], version)[10:]
    extended = struct.pack(">IHI", 6, 0, 0) if version == 3 else _synchsafe(6) + b"\x01\x00"
    body = extended + frames
    path = _mp3_with(tmp_path, b"ID3" + bytes([version, 0, 0x40]) + _synchsafe(len(body)) + body)
    assert extract_track_metadata(str(path))["title"] == "After The Header"


def test_a_compressed_frame_is_opened(tmp_path):
    content = b"\x03" + "A Long Title That Was Squeezed".encode("utf-8")
    squeezed = zlib.compress(content)
    old = b"TIT2" + struct.pack(">I", len(squeezed) + 4) + b"\x00\x80" + struct.pack(">I", len(content)) + squeezed
    path = _mp3_with(tmp_path, b"ID3\x03\x00\x00" + _synchsafe(len(old)) + old, "old.mp3")
    assert extract_track_metadata(str(path))["title"] == "A Long Title That Was Squeezed"

    new = b"TIT2" + _synchsafe(len(squeezed) + 4) + b"\x00\x09" + _synchsafe(len(content)) + squeezed
    path = _mp3_with(tmp_path, b"ID3\x04\x00\x00" + _synchsafe(len(new)) + new, "new.mp3")
    assert extract_track_metadata(str(path))["title"] == "A Long Title That Was Squeezed"

    # One that will not open costs itself, and not the frames after it.
    broken = b"TIT2" + struct.pack(">I", 12) + b"\x00\x80" + struct.pack(">I", 99) + b"not zlib"
    broken += id3_tag([id3_text("TPE1", "Still Read", 0, 3)], 3)[10:]
    path = _mp3_with(tmp_path, b"ID3\x03\x00\x00" + _synchsafe(len(broken)) + broken, "broken.mp3")
    read = extract_track_metadata(str(path))
    assert (read["title"], read["artist"]) == (None, "Still Read")


def test_a_frame_size_itunes_wrote_plain(tmp_path):
    # ID3v2.4 writes a size seven bits to a byte; iTunes wrote it whole.
    # From 128 bytes up the two differ, and the frame after tells which.
    words = "x" * 300
    first = b"TIT2" + struct.pack(">I", len(words) + 1) + b"\x00\x00\x00" + words.encode()
    second = id3_tag([id3_text("TPE1", "The Singer")], 4)[10:]
    body = first + second
    path = _mp3_with(tmp_path, b"ID3\x04\x00\x00" + _synchsafe(len(body)) + body)
    read = extract_track_metadata(str(path))
    assert (read["title"], read["artist"]) == (words, "The Singer")

    proper = id3_tag([id3_text("TIT2", words), id3_text("TPE1", "The Singer")], 4)
    read = extract_track_metadata(str(_mp3_with(tmp_path, proper, "proper.mp3")))
    assert (read["title"], read["artist"]) == (words, "The Singer")


def test_text_in_each_of_id3s_encodings(tmp_path):
    body = (
        b"TIT2" + _synchsafe(13) + b"\x00\x00" + b"\x02" + "Sigur".encode("utf-16-be") + b"\x00\x00"
        + b"TPE1" + _synchsafe(11) + b"\x00\x00" + b"\x01" + "Björk".encode("utf-16-le")
        + b"TALB" + _synchsafe(7) + b"\x00\x00" + b"\x00" + "Días\x00".encode("latin-1") + b"\x00"
    )
    path = _mp3_with(tmp_path, b"ID3\x04\x00\x00" + _synchsafe(len(body)) + body)
    audio = read_audio(path)
    assert audio.tags["title"] == ["Sigur"]
    assert audio.tags["artist"] == ["Björk"], "UTF-16 with no mark of its byte order is little-endian"
    assert audio.tags["album"] == ["Días"]
    assert audio.latin1, "the album is declared Latin-1: the only text an old code page hides in"


def test_text_declared_utf8_that_is_not(tmp_path):
    # A tagger that marks its own code page as UTF-8: the frame is read as
    # it was written, and offered for the same repair as a Latin-1 one.
    body = b"TIT2" + _synchsafe(6) + b"\x00\x00" + b"\x03" + "Señal".encode("latin-1")
    body += id3_tag([id3_text("TPE1", "Plain")], 4)[10:]
    audio = read_audio(_mp3_with(tmp_path, b"ID3\x04\x00\x00" + _synchsafe(len(body)) + body))
    assert audio.tags["title"] == ["Señal"]
    assert audio.latin1
    assert audio.tags["artist"] == ["Plain"]


def test_the_same_frame_twice_and_frames_it_does_not_know(tmp_path):
    frames = [
        id3_text("TIT2", "First Said"),
        ("XXXX", b"\x00not a frame anyone reads"),
        ("TXXX", b"\x03" + b"Catalogue Number\x00" + b"ABC-123"),
        id3_text("TIT2", "Last Said"),
        id3_identifier("http://www.cddb.com/id3/taginfo1.html", "someone else's id"),
        id3_lyrics("Words\nMore words"),
        id3_timed_lyrics([("Words", 1000), ("More words", 2500)]),
    ]
    audio = read_audio(_mp3_with(tmp_path, id3_tag(frames, 4, padding=200)))
    assert audio.tags["title"] == ["Last Said"]
    assert audio.tags["txxx:catalogue number"] == ["ABC-123"]
    assert "musicbrainz_trackid" not in audio.tags
    assert audio.lyrics == ["Words\nMore words"]
    assert audio.timed_lyrics == [(2, [("Words", 1000), ("More words", 2500)])]


def test_several_values_and_the_year_frames(tmp_path):
    new = read_audio(_mp3_with(tmp_path, id3_tag([id3_text("TPE1", ["One", "Two"]), id3_text("TDRC", "2004-06-01"), id3_text("TDOR", "1999")]), "new.mp3"))
    assert new.tags["artist"] == ["One", "Two"]
    assert new.tags["date"] == ["2004-06-01"] and new.tags["originaldate"] == ["1999"]
    old = read_audio(_mp3_with(tmp_path, id3_tag([id3_text("TYER", "2004", 0, 3), id3_text("TORY", "1999", 0, 3)], 3), "old.mp3"))
    assert old.tags["date"] == ["2004"] and old.tags["originaldate"] == ["1999"]
    assert "year" not in old.tags
    # Only the original year: it is the year there is.
    assert extract_track_metadata(str(_mp3_with(tmp_path, id3_tag([id3_text("TORY", "1987", 0, 3)], 3), "orig.mp3")))["year"] == 1987


def test_a_genre_by_its_number():
    assert genre_names(["17"]) == ["Rock"]
    assert genre_names(["(17)"]) == ["Rock"]
    assert genre_names(["(4)Eurodisco"]) == ["Disco", "Eurodisco"]
    assert genre_names(["(17)Rock"]) == ["Rock"]
    assert genre_names(["(51)(39)"]) == ["Techno-Industrial", "Noise"]
    assert genre_names(["((Live) Bootleg"]) == ["(Live) Bootleg"]
    assert genre_names(["RX"]) == ["Remix"] and genre_names(["(CR)"]) == ["Cover"]
    assert genre_names(["Rock", "Pop"]) == ["Rock", "Pop"]
    assert genre_names(["Shoegaze (Live)"]) == ["Shoegaze (Live)"]
    assert genre_names(["(999)"]) == ["Unknown"] and genre_names([""]) == []
    assert (GENRES[0], GENRES[79], GENRES[147], GENRES[191], len(GENRES)) == ("Blues", "Hard Rock", "Synthpop", "Psybient", 192)


def _id3v1(title="", artist="", album="", year="", track=0, genre=255) -> bytes:
    def cell(text: str, size: int) -> bytes:
        return text.encode("latin-1")[:size].ljust(size, b"\x00")

    return b"TAG" + cell(title, 30) + cell(artist, 30) + cell(album, 30) + cell(year, 4) + b"\x00" * 28 + b"\x00" + bytes([track, genre])


def test_the_old_tag_at_the_end_says_what_the_new_one_does_not(tmp_path):
    only = read_audio(_mp3_with(tmp_path, b"", "only.mp3", _id3v1("End Title", "End Singer", "End Record", "1994", 7, 17)))
    assert only.tags == {"title": ["End Title"], "artist": ["End Singer"], "album": ["End Record"], "date": ["1994"], "tracknumber": ["7"], "genre": ["Rock"]}
    assert only.latin1, "an ID3v1 tag declares no encoding"

    both = read_audio(_mp3_with(tmp_path, id3_tag([id3_text("TIT2", "Front Title")]), "both.mp3", _id3v1("End Title", "End Singer", track=101)))
    assert both.tags["title"] == ["Front Title"]
    assert both.tags["artist"] == ["End Singer"]
    assert both.tags["tracknumber"] == ["101"]

    # The older layout had no track: its last two bytes were comment.
    comment = bytearray(_id3v1("T", "A"))
    comment[97:127] = b"a thirty character comment....".ljust(30, b"!")
    assert "tracknumber" not in read_audio(_mp3_with(tmp_path, b"", "comment.mp3", bytes(comment))).tags


def test_ape_items_at_the_end_of_an_mp3(tmp_path):
    path = _mp3_with(tmp_path, b"")
    write_ape(path, [("Title", "Ape Title"), ("Artist", ["One", "Two"]), ("Cover Art (Front)", b"cover.jpg\x00" + PICTURE)])
    assert read_ape_items(path) == [("Title", "Ape Title"), ("Artist", "One\x00Two"), ("Cover Art (Front)", b"cover.jpg\x00" + PICTURE)]
    read = extract_track_metadata(str(path))
    assert (read["title"], read["artist"]) == ("Ape Title", "One; Two")
    assert extract_embedded_cover(str(path)) == PICTURE
    # Behind an ID3v1 tag too.
    with open(path, "ab") as handle:
        handle.write(_id3v1("", "", "Only The Record"))
    assert [name for name, _value in read_ape_items(path)] == ["Title", "Artist", "Cover Art (Front)"]
    assert read_ape_items(AUDIO / "untagged.mp3") == [] and read_ape_items(tmp_path / "missing.mp3") == []


# --- How long an MP3 is ---------------------------------------------------------


def _frames() -> tuple[bytes, list[bytes]]:
    """The fixture's first frame (which only says how many follow) and its
    frames of sound."""
    data = (AUDIO / "untagged.mp3").read_bytes()
    start = data.index(b"\xff\xe3")
    frames = [data[at:at + 216] for at in range(start, len(data), 216)]
    assert b"Info" in frames[0] and all(frame[:2] == b"\xff\xe3" for frame in frames)
    return frames[0], frames[1:]


def test_a_length_from_the_frame_count_the_file_gives(tmp_path):
    counted, sound = _frames()
    path = tmp_path / "counted.mp3"
    path.write_bytes(counted + b"".join(sound))
    # Five frames of 576 samples at 8 kHz, less what the encoder says it
    # added before and after the sound: what a player plays.
    assert read_audio(path).length == pytest.approx(0.2, abs=0.0005)

    # The count with no word of what was added: all five frames.
    bare = bytearray(counted)
    at = bare.index(b"Info") + 120
    bare[at:at + 36] = b"\x00" * 36
    path.write_bytes(bytes(bare) + b"".join(sound))
    assert read_audio(path).length == pytest.approx(5 * 576 / 8000, abs=0.0005)

    # The other header a variable-rate file can carry.
    other = bytearray(counted[:4] + b"\x00" * 212)
    other[36:40] = b"VBRI"
    other[50:54] = struct.pack(">I", 40)
    path.write_bytes(bytes(other) + b"".join(sound))
    assert read_audio(path).length == pytest.approx(40 * 576 / 8000, abs=0.0005)


def test_a_length_worked_out_when_the_file_does_not_say(tmp_path):
    _counted, sound = _frames()
    path = tmp_path / "plain.mp3"
    path.write_bytes(b"".join(sound) * 20)
    assert read_audio(path).length == pytest.approx(100 * 576 / 8000, abs=0.001)


def test_sound_is_found_behind_whatever_stands_before_it(tmp_path):
    _counted, sound = _frames()
    # Bytes that look like the start of a frame and are followed by nothing
    # of the kind, then a long gap, then the sound.
    junk = (b"\xff\xfb\x90\x00" + b"lyrics3 or a broken tag " * 40) * 30 + b"\x00" * 70_000
    path = tmp_path / "behind.mp3"
    path.write_bytes(junk + b"".join(sound) * 20)
    audio = read_audio(path)
    assert (audio.container, audio.sample_rate, audio.channels) == ("mp3", 8000, 1)
    assert audio.length == pytest.approx(100 * 576 / 8000, abs=0.001)


def test_a_raw_aac_stream(tmp_path):
    def frame(length: int = 200) -> bytes:
        # MPEG-4, no checksum, low complexity, 44.1 kHz, stereo.
        head = bytes([0xFF, 0xF1, 0x50, 0x80 | (length >> 11), (length >> 3) & 0xFF, ((length & 7) << 5) | 0x1F, 0xFC])
        return head + b"\x00" * (length - 7)

    path = tmp_path / "stream.aac"
    path.write_bytes(id3_tag([id3_text("TIT2", "Raw Stream"), id3_text("TPE1", "Someone")]) + frame() * 100)
    audio = read_audio(path)
    assert (audio.container, audio.tags["title"]) == ("aac", ["Raw Stream"])
    assert audio.length == pytest.approx(100 * 1024 / 44100, abs=0.001)
    # Longer than the frames that are counted one by one: the rest by size.
    path.write_bytes(frame() * 1000)
    assert read_audio(path).length == pytest.approx(1000 * 1024 / 44100, abs=0.01)
    # And under a name that does not say what it is.
    shutil.copyfile(path, tmp_path / "stream.m4a")
    assert read_audio(tmp_path / "stream.m4a").container == "aac"


# --- FLAC and Ogg ---------------------------------------------------------------


def test_a_flac_behind_an_id3_tag_is_read_by_its_own_comments(tmp_path):
    path = _copy(tmp_path, "untagged.flac")
    write_vorbis(path, [("TITLE", "From The Comments"), ("Artist", "Mixed Case Name")])
    path.write_bytes(id3_tag([id3_text("TIT2", "From The ID3")]) + path.read_bytes())
    audio = read_audio(path)
    assert audio.container == "flac" and audio.lossless
    assert audio.tags["title"] == ["From The Comments"] and audio.tags["artist"] == ["Mixed Case Name"]
    assert audio.length == pytest.approx(0.2, abs=0.001)


def test_a_flac_keeps_several_pictures_and_says_which_is_the_front(tmp_path):
    path = _copy(tmp_path, "untagged.flac")
    back = (COVERS / "cover-red.jpg").read_bytes()
    write_vorbis(path, [("TITLE", "Two Pictures")], [(4, "image/jpeg", back), (3, "image/jpeg", PICTURE)])
    assert [(picture.kind, picture.data) for picture in read_audio(path, pictures=True).pictures] == [(4, back), (3, PICTURE)]
    assert extract_embedded_cover(str(path)) == PICTURE
    assert read_audio(path).pictures == []


@pytest.mark.parametrize("fixture", ["untagged.ogg", "untagged.opus"])
def test_comments_larger_than_one_ogg_page(tmp_path, fixture):
    path = _copy(tmp_path, fixture)
    before = read_audio(path)
    large = bytes(range(256)) * 600  # 150 KB: three pages of comment
    write_vorbis(path, [("TITLE", "Wide Load"), ("ARTIST", "Someone")], [(3, "image/png", large)])
    audio = read_audio(path, pictures=True)
    assert audio.tags["title"] == ["Wide Load"] and audio.tags["artist"] == ["Someone"]
    assert [(picture.kind, picture.data) for picture in audio.pictures] == [(3, large)]
    assert audio.length == pytest.approx(before.length, abs=0.0001)
    assert (audio.container, audio.sample_rate) == (before.container, before.sample_rate)
    plain = read_audio(path)
    assert plain.pictures == [] and "metadata_block_picture" not in plain.tags


def test_a_vorbis_stream(tmp_path):
    # The fixtures' .ogg files hold FLAC; this is the Vorbis layout: an
    # identification packet, then comments, then (here) nothing to decode.
    def page(sequence: int, flags: int, granule: int, packet: bytes) -> bytes:
        from tag_writer import _ogg_page

        laces = bytes([255] * (len(packet) // 255) + [len(packet) % 255])
        return _ogg_page(77, sequence, flags, struct.pack("<q", granule), laces, packet)

    identification = b"\x01vorbis" + struct.pack("<IBIiiiB", 0, 2, 44100, 0, 128000, 0, 0xB8) + b"\x01"
    entries = [b"TITLE=Vorbis Song", b"ARTIST=Vorbis Singer", b"not a comment"]
    comments = b"\x03vorbis" + struct.pack("<I", 4) + b"test" + struct.pack("<I", len(entries))
    comments += b"".join(struct.pack("<I", len(entry)) + entry for entry in entries) + b"\x01"
    path = tmp_path / "song.ogg"
    path.write_bytes(page(0, 2, 0, identification) + page(1, 0, 0, comments) + page(2, 4, 441000, b"\x00" * 40))
    audio = read_audio(path)
    assert (audio.container, audio.codec, audio.channels, audio.sample_rate) == ("ogg", "vorbis", 2, 44100)
    assert audio.tags == {"title": ["Vorbis Song"], "artist": ["Vorbis Singer"]}
    assert audio.length == pytest.approx(10.0)


# --- MP4 ------------------------------------------------------------------------


def test_an_mp4s_other_items(tmp_path):
    path = _copy(tmp_path, "untagged.m4a")
    write_mp4(path, [
        mp4_text(b"\xa9nam", "Numbered Genre"),
        (b"gnre", [(0, struct.pack(">H", 18))]),  # one more than ID3's number
        mp4_pair(b"trkn", 5),
        mp4_flag(b"cpil", False),
        mp4_text(b"\xa9lyr", "Words"),
        mp4_cover((COVERS / "cover-yellow.png").read_bytes(), png=True),
    ])
    audio = read_audio(path, pictures=True)
    assert audio.tags["genre"] == ["Rock"]
    assert audio.tags["tracknumber"] == ["5"] and audio.tags["compilation"] == ["0"]
    assert audio.tags["\xa9lyr"] == ["Words"]
    assert audio.pictures[0].kind == 3
    read = extract_track_metadata(str(path))
    assert (read["genre"], read["track_number"], read["compilation"]) == ("Rock", 5, False)
    # A genre in words is the one that is kept.
    write_mp4(path, [mp4_text(b"\xa9gen", "Shoegaze")], keep=True)
    assert read_audio(path).tags["genre"] == ["Shoegaze"]


def test_an_mp4_laid_out_other_ways(tmp_path):
    path = _copy(tmp_path, "untagged.m4a")
    write_mp4(path, [mp4_text(b"\xa9nam", "Laid Out"), mp4_text(b"\xa9ART", "Someone")])
    data = path.read_bytes()
    expected = read_audio(path).length

    # The sound in an atom with a 64-bit size, as a large file has.
    at = data.index(b"mdat") - 4
    size = struct.unpack(">I", data[at:at + 4])[0]
    wide = data[:at] + struct.pack(">I", 1) + b"mdat" + struct.pack(">Q", size + 8) + data[at + 8:]
    (tmp_path / "wide.m4a").write_bytes(wide)
    audio = read_audio(tmp_path / "wide.m4a")
    assert (audio.tags["title"], audio.length) == (["Laid Out"], expected)

    # QuickTime's own writers leave out four bytes the standard has.
    at = data.index(b"meta") - 4
    quick = bytearray(data[:at + 8] + data[at + 12:])
    (tmp_path / "quick.m4a").write_bytes(bytes(quick))
    _grow_parents(tmp_path / "quick.m4a", at, -4)
    assert read_audio(tmp_path / "quick.m4a").tags["title"] == ["Laid Out"]

    # No sound track, or no movie header: not a file to import.
    (tmp_path / "silent.m4a").write_bytes(data.replace(b"soun", b"vide"))
    (tmp_path / "cut.m4a").write_bytes(data[:data.index(b"moov") - 4])
    for name in ("silent.m4a", "cut.m4a"):
        with pytest.raises(UnreadableAudio):
            read_audio(tmp_path / name)


# --- WAV, AIFF, WMA -------------------------------------------------------------


def test_wave_and_aiff_lengths_come_from_their_own_chunks(tmp_path):
    wav = read_audio(AUDIO / "untagged.wav")
    assert (wav.container, wav.length) == ("wav", pytest.approx(0.2, abs=0.001))
    aiff = read_audio(AUDIO / "untagged.aiff")
    assert (aiff.container, aiff.length) == ("aiff", pytest.approx(0.2, abs=0.001))
    assert wav.sample_rate == aiff.sample_rate and wav.channels == aiff.channels

    cut = tmp_path / "cut.wav"
    cut.write_bytes((AUDIO / "untagged.wav").read_bytes()[:12])
    with pytest.raises(UnreadableAudio):
        read_audio(cut)


def test_a_wmas_attributes_in_the_order_they_are_meant_to_be_read(tmp_path):
    path = _copy(tmp_path, "untagged.wma")
    write_asf(path, [
        ("WM/AlbumTitle", "The Record"),
        ("Author", "First"), ("Author", "Second"),
        ("WM/TrackNumber", 4),
        ("WM/IsCompilation", False),
        ("Title", "The Song"),
    ])
    audio = read_audio(path)
    assert audio.container == "asf" and not audio.protected
    names = [name for name, _value in audio.attributes]
    assert names.index("Title") < names.index("WM/AlbumTitle") < names.index("WM/TrackNumber")
    assert [value for name, value in audio.attributes if name == "Author"] == ["First", "Second"]
    read = extract_track_metadata(str(path))
    assert (read["title"], read["artist"], read["album"], read["track_number"], read["compilation"]) == ("The Song", "First; Second", "The Record", 4, False)
    assert read["duration_seconds"] == pytest.approx(1.0, abs=0.001)


# --- Files that are not what they say -------------------------------------------


@pytest.mark.parametrize("name", ["empty.mp3", "empty.flac", "empty.m4a", "empty.ogg", "empty.wav", "empty.wma"])
def test_an_empty_file_is_refused(tmp_path, name):
    (tmp_path / name).write_bytes(b"")
    with pytest.raises(UnreadableAudio):
        read_audio(tmp_path / name)
    with pytest.raises(ValueError):
        extract_track_metadata(str(tmp_path / name))
    assert extract_embedded_cover(str(tmp_path / name)) is None


def test_a_file_that_is_not_audio_is_refused(tmp_path):
    for name, content in (
        ("notes.mp3", b"These are words, not sound.\n" * 200),
        ("page.flac", b"<html><body>Not found</body></html>"),
        ("tagged-only.mp3", id3_tag([id3_text("TIT2", "A Tag And Nothing Else")])),
        ("zeros.m4a", b"\x00" * 4096),
        ("noise.wma", bytes(range(256)) * 16),
    ):
        (tmp_path / name).write_bytes(content)
        with pytest.raises(UnreadableAudio):
            read_audio(tmp_path / name)


def test_a_file_is_read_by_what_it_is_not_by_its_name(tmp_path):
    for fixture, container in (("untagged.flac", "flac"), ("untagged.m4a", "mp4"), ("untagged.wav", "wav"), ("untagged.opus", "opus")):
        path = _copy(tmp_path, fixture, f"{container}-named.mp3")
        assert read_audio(path).container == container


@pytest.mark.parametrize("fixture", ["tagged.mp3", "tagged.flac", "tagged.m4a", "tagged.ogg", "tagged.opus", "tagged.wav", "untagged.wma", "untagged.aiff"])
def test_a_file_cut_short_anywhere_is_read_or_refused_and_nothing_else(tmp_path, fixture):
    data = (AUDIO / fixture).read_bytes()
    path = tmp_path / f"cut{Path(fixture).suffix}"
    for length in sorted(set(list(range(0, min(len(data), 400), 7)) + list(range(0, len(data), max(len(data) // 60, 1))))):
        path.write_bytes(data[:length])
        try:
            read_audio(path, pictures=True)
        except UnreadableAudio:
            pass


@pytest.mark.parametrize("fixture", ["tagged.mp3", "tagged.flac", "tagged.m4a", "tagged.ogg", "tagged.opus", "tagged.wav", "untagged.wma", "untagged.aiff"])
def test_a_file_with_damage_in_it_is_read_or_refused_and_nothing_else(tmp_path, fixture):
    data = bytearray((AUDIO / fixture).read_bytes())
    path = tmp_path / f"hurt{Path(fixture).suffix}"
    step = max(len(data) // 150, 1)
    for at in range(0, len(data), step):
        hurt = bytearray(data)
        for offset in range(at, min(at + 4, len(hurt))):
            hurt[offset] = 0xFF
        path.write_bytes(bytes(hurt))
        try:
            read_audio(path, pictures=True)
        except UnreadableAudio:
            pass


def test_the_reader_never_opens_a_file_to_write(tmp_path, monkeypatch):
    path = _copy(tmp_path, "tagged.flac")
    os.chmod(path, 0o444)
    stamp = path.stat().st_mtime_ns
    read_audio(path, pictures=True)
    extract_track_metadata(str(path))
    assert path.stat().st_mtime_ns == stamp

    source = (Path(__file__).parent.parent / "app" / "services" / "tag_reader.py").read_text()
    assert source.count("open(") == 2 and source.count('open(path, "rb")') == 2
    assert "import mutagen" not in source and "from mutagen" not in source
