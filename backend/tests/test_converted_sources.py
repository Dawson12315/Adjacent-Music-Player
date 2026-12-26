"""AIFF and WMA: in the library like any other file, and played as a copy.

An AIFF plays in Safari and nowhere else, a WMA plays nowhere, so neither
used to be imported at all. They are now. Where a client asks for the file
itself (the web player, Original quality on a phone) the server hands over
a copy it makes the first time: a FLAC of the same samples for an AIFF, an
M4A for a WMA, a FLAC for a lossless WMA. A client is told the kind of file
it will be handed, so one written before any of this plays them as it plays
every FLAC and M4A.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from scanner_corpus import T, cover_bytes
from tag_writer import write_asf
from tests.test_hls_lossless import _fetch_stream, _master, _rungs, library, needs_ffmpeg  # noqa: F401
from tests.test_scanner_sweep import _put, _scan, admin, covers_dir  # noqa: F401

from app.routes import tracks as tracks_routes
from app.services import metadata as metadata_module
from app.services.lyrics_files import extract_lyrics_from_tags
from app.services.metadata import extract_embedded_cover, extract_track_metadata
from app.utils.files import converted_extension, is_supported_audio_file, served_extension

AUDIO = Path(__file__).parent / "fixtures" / "audio"


@pytest.fixture(autouse=True)
def _leave_no_tracks(tmp_path, db_session_factory):
    """Take this test's tracks out of the database again. A row whose file
    is still there is what the clean-up tests look for to decide the
    library is mounted, and these files outlive their test."""
    yield
    from app.models.track import Track
    from app.models.track_artist import TrackArtist
    from app.models.track_genre import TrackGenre
    from app.models.track_lyrics import TrackLyrics

    db = db_session_factory()
    try:
        ids = [track_id for (track_id,) in db.query(Track.id).filter(Track.file_path.like(f"{tmp_path}%"))]
        if ids:
            for model in (TrackLyrics, TrackArtist, TrackGenre):
                db.query(model).filter(model.track_id.in_(ids)).delete(synchronize_session=False)
            db.query(Track).filter(Track.id.in_(ids)).delete(synchronize_session=False)
            db.commit()
    finally:
        db.close()


# --- What is a library file, and what it is handed over as ---------------------


@pytest.mark.parametrize("name", ["song.aiff", "song.aif", "song.wma", "SONG.AIFF", "Song.Wma"])
def test_aiff_and_wma_are_library_files(name):
    assert is_supported_audio_file(name)


@pytest.mark.parametrize(
    "name, noted, served",
    [
        ("a/song.mp3", None, "mp3"),
        ("a/song.FLAC", None, "flac"),
        ("a/song.m4a", None, "m4a"),
        ("a/song.aiff", None, "flac"),
        ("a/song.AIF", None, "flac"),
        ("a/song.wma", None, "m4a"),
        # The scanner noted that this one is Windows Media Audio Lossless.
        ("a/song.wma", "flac", "flac"),
        ("a/song.wma", "m4a", "m4a"),
        # A note on a file that is handed over as it is means nothing.
        ("a/song.mp3", "flac", "mp3"),
        ("a/song.wma", "exe", "m4a"),
        ("a/no extension", None, None),
        (None, None, None),
    ],
)
def test_what_a_file_is_handed_over_as(name, noted, served):
    assert served_extension(name, noted) == served
    assert (converted_extension(name, noted) is not None) == (
        name is not None and Path(name).suffix.lower() in (".aif", ".aiff", ".wma")
    )


# --- Reading a WMA ------------------------------------------------------------


def _wma(path: Path, **attributes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(AUDIO / "untagged.wma", path)
    pairs = []
    for name, value in attributes.items():
        for item in value if isinstance(value, list) else [value]:
            pairs.append((name.replace("__", "/"), item))
    write_asf(path, pairs)
    return path


def test_a_wmas_tags_are_read_under_windows_medias_names(tmp_path):
    path = _wma(
        tmp_path / "song.wma",
        Title="Windows Song",
        Author=["First Singer", "Second Singer"],
        WM__AlbumTitle="Windows Album",
        WM__AlbumArtist="First Singer",
        WM__Genre="Pop",
        WM__TrackNumber="7",
        WM__PartOfSet="2/3",
        WM__Year="2004",
        WM__IsCompilation=True,
        **{"MusicBrainz__Track Id": "0A1B2C3D-0000-4000-8000-00000000ABCD"},
    )
    metadata = extract_track_metadata(str(path))
    assert metadata["title"] == "Windows Song"
    assert metadata["artist"] == "First Singer; Second Singer"
    assert metadata["artists"] == ["First Singer", "Second Singer"]
    assert metadata["album"] == "Windows Album"
    assert metadata["album_artist"] == "First Singer"
    assert metadata["genre"] == "Pop"
    assert (metadata["track_number"], metadata["disc_number"], metadata["year"]) == (7, 2, 2004)
    assert metadata["compilation"] is True
    assert metadata["musicbrainz_recording_id"] == "0a1b2c3d-0000-4000-8000-00000000abcd"
    assert metadata["duration_seconds"] == pytest.approx(1.0, abs=0.2)


def test_a_wma_with_no_tags_says_nothing(tmp_path):
    metadata = extract_track_metadata(str(AUDIO / "untagged.wma"))
    for name in ("title", "artist", "album", "album_artist", "genre", "track_number", "disc_number", "year"):
        assert metadata[name] is None, name
    assert metadata["compilation"] is False


def test_the_older_track_field_counts_from_nought(tmp_path):
    """Windows Media Player wrote WM/Track from 0 before it wrote
    WM/TrackNumber from 1. The newer one wins when a file has both."""
    only_old = _wma(tmp_path / "old.wma", WM__Track=4)
    assert extract_track_metadata(str(only_old))["track_number"] == 5
    both = _wma(tmp_path / "both.wma", WM__Track=4, WM__TrackNumber=5)
    assert extract_track_metadata(str(both))["track_number"] == 5
    as_number = _wma(tmp_path / "number.wma", WM__TrackNumber=9)
    assert extract_track_metadata(str(as_number))["track_number"] == 9


def test_a_wmas_picture_and_words_are_read(tmp_path):
    path = _put(tmp_path / "song.wma", T("Song", "Someone", "Album", cover="blue"))
    assert extract_embedded_cover(str(path)) == cover_bytes("blue")
    worded = _wma(tmp_path / "worded.wma", Title="Song", WM__Lyrics="First line\nSecond line")
    assert extract_lyrics_from_tags(str(worded))["plain"] == "First line\nSecond line"


def test_a_picture_value_that_is_not_one_is_no_cover():
    assert metadata_module._asf_picture(b"") is None
    assert metadata_module._asf_picture(b"\x03\x05\x00\x00\x00") is None
    assert metadata_module._asf_picture("not bytes") is None


def test_the_reader_says_what_each_file_is_handed_over_as(tmp_path):
    for extension, expected in (("aiff", "flac"), ("wma", "m4a"), ("flac", None), ("mp3", None), ("wav", None), ("m4a", None)):
        assert extract_track_metadata(str(AUDIO / f"untagged.{extension}"))["stream_ext"] == expected, extension


def test_a_lossless_wma_is_known_by_what_its_header_calls_the_codec(tmp_path):
    from app.services.tag_reader import AudioFile, read_audio

    path = tmp_path / "song.wma"
    assert metadata_module._stream_ext(path, AudioFile("asf", lossless=True)) == "flac"
    assert metadata_module._stream_ext(path, AudioFile("asf")) == "m4a"
    # Only a WMA is asked: a FLAC is lossless and is handed over as it is.
    assert metadata_module._stream_ext(tmp_path / "song.flac", AudioFile("flac", lossless=True)) is None

    # The fixture is ordinary Windows Media Audio...
    plain = read_audio(AUDIO / "untagged.wma")
    assert (plain.container, plain.codec, plain.lossless) == ("asf", "wma", False)
    # ...and the same file with the number of the lossless codec written
    # where a stream says what it holds is read as lossless.
    data = bytearray((AUDIO / "untagged.wma").read_bytes())
    stream = data.index(bytes.fromhex("9107dcb7b7a9cf118ee600c00c205365"))
    data[stream + 24 + 54:stream + 24 + 56] = (0x0163).to_bytes(2, "little")
    path.write_bytes(data)
    lossless = read_audio(path)
    assert (lossless.codec, lossless.lossless) == ("wma-lossless", True)
    assert extract_track_metadata(str(path))["stream_ext"] == "flac"


# --- In the library -----------------------------------------------------------


def _track_ids(db_session_factory, library_dir) -> dict:
    from app.models.track import Track

    db = db_session_factory()
    try:
        return {
            Path(track.file_path).name: (track.id, track.stream_ext)
            for track in db.query(Track).filter(Track.file_path.like(f"{library_dir}%")).all()
        }
    finally:
        db.close()


def test_they_are_imported_and_a_client_is_told_what_it_will_be_handed(admin, db_session_factory, tmp_path, monkeypatch, covers_dir):
    music = tmp_path / "converted"
    album = music / "Converted Band" / "Converted Album"
    _put(album / "01 First.aiff", T("First", "Converted Band", "Converted Album", "Converted Band", track="1", date="1999", cover="red"))
    _put(album / "02 Second.wma", T("Second", "Converted Band", "Converted Album", "Converted Band", track="2", date="1999", cover="red"))
    _put(album / "03 Third.mp3", T("Third", "Converted Band", "Converted Album", "Converted Band", track="3", date="1999"))
    result = _scan(music, monkeypatch)
    assert result["added"] == 3

    ids = _track_ids(db_session_factory, music)
    assert {name: noted for name, (_id, noted) in ids.items()} == {
        "01 First.aiff": "flac",
        "02 Second.wma": "m4a",
        "03 Third.mp3": None,
    }

    # One record, in order, with the cover that was inside the files.
    full = {name: admin.get(f"/api/tracks/{track_id}").json() for name, (track_id, _noted) in ids.items()}
    assert [full[name]["track_number"] for name in sorted(full)] == [1, 2, 3]
    assert {row["album"] for row in full.values()} == {"Converted Album"}
    assert all(row["album_artwork_path"] for row in full.values())
    assert list(covers_dir.iterdir())[0].read_bytes() == cover_bytes("red")

    # The whole row, and the short one a list is made of, both say it.
    assert {name: row["file_ext"] for name, row in full.items()} == {
        "01 First.aiff": "flac",
        "02 Second.wma": "m4a",
        "03 Third.mp3": "mp3",
    }
    # The path is still the file's own.
    assert full["01 First.aiff"]["file_path"].endswith("01 First.aiff")
    wanted = {track_id for track_id, _noted in ids.values()}
    listed = admin.get("/api/tracks?fields=list").json()
    assert {row["title"]: row["file_ext"] for row in listed if row["id"] in wanted} == {
        "First": "flac",
        "Second": "m4a",
        "Third": "mp3",
    }

    # A second look changes nothing.
    again = _scan(music, monkeypatch)
    assert again["added"] == 0
    assert _track_ids(db_session_factory, music) == ids


def test_a_wma_beside_the_same_song_in_flac_is_the_copy(db_session_factory, tmp_path, monkeypatch, covers_dir):
    music = tmp_path / "twins"
    folder = music / "Twin Band" / "Twin Album"
    _put(folder / "01 Twin.flac", T("Twin", "Twin Band", "Twin Album", track="1"))
    shutil.copyfile(AUDIO / "untagged.wma", folder / "01 Twin.wma")
    # The two fixtures are not the same length; say they are, as a rip and
    # its lossy copy would be.
    real = extract_track_metadata

    def same_length(path):
        read = real(path)
        read["duration_seconds"] = 200.0
        return read

    from app.services import scanner

    monkeypatch.setattr(scanner, "extract_track_metadata", same_length)
    result = _scan(music, monkeypatch)
    assert (result["added"], result["copies_skipped"]) == (1, 1)
    assert list(_track_ids(db_session_factory, music)) == ["01 Twin.flac"]


# --- Played -------------------------------------------------------------------


def _ffmpeg(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error", *args],
        check=True,
        capture_output=True,
        timeout=120,
    )


def _samples_md5(source: Path) -> str:
    """The md5 of what the file decodes to, as 32-bit samples: wide enough
    that a 24-bit file and its copy are compared whole."""
    result = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(source), "-map", "0:a:0", "-c:a", "pcm_s32le", "-f", "md5", "-"],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return result.stdout.strip()


def _aiff(path: Path, bits: int = 16, seconds: int = 8) -> Path:
    codec = {16: "pcm_s16be", 24: "pcm_s24be"}[bits]
    _ffmpeg("-f", "lavfi", "-i", f"anoisesrc=d={seconds}:c=pink:r=44100:a=0.3:seed=11", "-ac", "2", "-c:a", codec, str(path))
    return path


def _noise_wma(path: Path, seconds: int = 6) -> Path:
    _ffmpeg("-f", "lavfi", "-i", f"anoisesrc=d={seconds}:c=pink:r=44100:a=0.3:seed=5", "-ac", "2", "-c:a", "wmav2", "-b:a", "128k", str(path))
    return path


@pytest.fixture
def caches(tmp_path, monkeypatch):
    """The conversions land in a scratch folder, not the server's own."""
    home = tmp_path / "server"
    home.mkdir()
    monkeypatch.chdir(home)
    return home / "data" / "mobile_cache"


def _probe(path: Path) -> dict:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name,bits_per_raw_sample,sample_rate,channels", "-of", "default=nw=1", str(path)],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return dict(line.split("=", 1) for line in result.stdout.split())


@needs_ffmpeg
@pytest.mark.parametrize("bits", [16, 24])
def test_an_aiff_goes_to_a_browser_as_a_flac_of_the_same_samples(client, library, caches, tmp_path, bits):
    source = _aiff(tmp_path / "SongOne.aiff", bits)
    track_id, _token = library(source)

    response = client.get(f"/api/tracks/{track_id}/stream")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "audio/flac"
    assert 'filename="SongOne.flac"' in response.headers["content-disposition"]
    assert response.content[:4] == b"fLaC"

    received = tmp_path / "received.flac"
    received.write_bytes(response.content)
    assert _samples_md5(received) == _samples_md5(source)
    probed = _probe(received)
    assert (probed["codec_name"], probed["sample_rate"], probed["channels"]) == ("flac", "44100", "2")
    assert probed["bits_per_raw_sample"] == str(bits)

    # Made once: the second play is the same file, and no other.
    made = sorted(caches.iterdir())
    assert [path.suffix for path in made] == [".flac"]
    stamp = made[0].stat().st_mtime_ns, made[0].stat().st_size
    again = client.get(f"/api/tracks/{track_id}/stream")
    assert again.content == response.content
    assert sorted(caches.iterdir()) == made
    assert made[0].stat().st_size == stamp[1]

    # And it is asked for in parts, as a player asks.
    part = client.get(f"/api/tracks/{track_id}/stream", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206
    assert part.content == response.content[:100]


@needs_ffmpeg
def test_original_quality_on_a_phone_is_that_same_flac(client, library, caches, tmp_path):
    source = _aiff(tmp_path / "song.aiff")
    track_id, token = library(source)

    # The warm-up a phone sends ahead of a song makes the copy.
    warmed = client.post(f"/api/tracks/{track_id}/mobile-stream-cache/prepare?quality=original")
    assert warmed.json() == {"prepared": True, "passthrough": True}
    made = sorted(caches.iterdir())
    assert len(made) == 1 and made[0].name.endswith("_source_flac_v1.flac")

    whole = client.get(f"/api/tracks/{track_id}/mobile-stream?quality=original&token={token}")
    assert whole.status_code == 200
    assert whole.headers["content-type"] == "audio/flac"
    assert whole.content == made[0].read_bytes()
    assert f"track-{track_id}.flac" in whole.headers.get("content-disposition", f"track-{track_id}.flac")

    part = client.get(
        f"/api/tracks/{track_id}/mobile-stream?quality=original&token={token}",
        headers={"Range": "bytes=10-59"},
    )
    assert part.status_code == 206
    assert part.content == whole.content[10:60]
    assert sorted(caches.iterdir()) == made

    # The web player's address hands over the very same copy.
    assert client.get(f"/api/tracks/{track_id}/stream").content == whole.content


@needs_ffmpeg
def test_an_aiff_streams_lossless_in_pieces_like_a_flac(client, library, caches, tmp_path):
    """What an iPhone asks for at Original: the FLAC cut into pieces. For an
    AIFF the pieces are cut from the FLAC it is handed over as."""
    source = _aiff(tmp_path / "song.aiff", 24)
    track_id, token = library(source)

    response = _master(client, track_id, token, quality="lossless")
    assert response.status_code == 200, response.text
    assert _rungs(response.text)[0] == "lossless"

    stream = _fetch_stream(client, f"/api/tracks/{track_id}/hls/lossless/index.m3u8?token={token}", tmp_path / "fetched")
    assert _samples_md5(stream) == _samples_md5(source)

    # The warm-up for it says yes too.
    assert client.post(f"/api/tracks/{track_id}/hls/prepare?quality=lossless").status_code == 200
    # One copy was made for it, and it is the one the other addresses use.
    made = [path for path in caches.iterdir() if path.suffix == ".flac"]
    assert len(made) == 1
    assert client.get(f"/api/tracks/{track_id}/stream").content == made[0].read_bytes()


@needs_ffmpeg
def test_the_lower_qualities_are_made_from_the_aiff_itself(client, library, caches, tmp_path):
    source = _aiff(tmp_path / "song.aiff")
    track_id, token = library(source)

    smaller = client.get(f"/api/tracks/{track_id}/mobile-stream?quality=aac_320&token={token}")
    assert smaller.status_code == 200
    assert smaller.headers["content-type"] == "audio/mp4"
    # No FLAC was made on the way to it.
    assert [path.suffix for path in caches.iterdir()] == [".m4a"]

    ordinary = _master(client, track_id, token, quality="aac_320")
    assert ordinary.status_code == 200
    assert "lossless" not in _rungs(ordinary.text)


@needs_ffmpeg
def test_a_wma_goes_out_as_the_best_aac_the_server_makes(client, library, caches, tmp_path):
    source = _noise_wma(tmp_path / "OldRip.wma")
    track_id, token = library(source)

    response = client.get(f"/api/tracks/{track_id}/stream")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "audio/mp4"
    assert 'filename="OldRip.m4a"' in response.headers["content-disposition"]
    assert response.content[4:8] == b"ftyp"
    received = tmp_path / "received.m4a"
    received.write_bytes(response.content)
    assert _probe(received)["codec_name"] == "aac"

    # Original on a phone is that file, and so is the quality it is named
    # after: one conversion, kept once.
    original = client.get(f"/api/tracks/{track_id}/mobile-stream?quality=original&token={token}")
    assert original.headers["content-type"] == "audio/mp4"
    assert original.content == response.content
    named = client.get(f"/api/tracks/{track_id}/mobile-stream?quality=aac_320&token={token}")
    assert named.content == response.content
    assert len(list(caches.iterdir())) == 1

    # It is not a FLAC, and is not offered as a lossless stream.
    refused = _master(client, track_id, token, quality="lossless")
    assert refused.status_code == 400
    assert _master(client, track_id, token, quality="aac_320").status_code == 200


@needs_ffmpeg
def test_a_lossless_wma_goes_out_as_a_flac(client, db_session_factory, library, caches, tmp_path):
    """The scanner notes a lossless WMA on its row. (ffmpeg cannot write
    one, so the file here is an ordinary WMA with that note, and what is
    checked is where it goes, not that the samples are the same: a real one
    decodes to whole numbers, which a FLAC keeps exactly, as the AIFF tests
    show; this one decodes to fractions.)"""
    from app.models.track import Track

    source = _noise_wma(tmp_path / "song.wma")
    track_id, token = library(source)
    db = db_session_factory()
    try:
        db.query(Track).filter(Track.id == track_id).update({"stream_ext": "flac"})
        db.commit()
    finally:
        db.close()

    assert client.get(f"/api/tracks/{track_id}").json()["file_ext"] == "flac"
    response = client.get(f"/api/tracks/{track_id}/stream")
    assert response.headers["content-type"] == "audio/flac"
    assert response.content[:4] == b"fLaC"
    received = tmp_path / "received.flac"
    received.write_bytes(response.content)
    assert _probe(received)["codec_name"] == "flac"
    assert _master(client, track_id, token, quality="lossless").status_code == 200


@needs_ffmpeg
def test_every_other_file_is_handed_over_as_it_is(client, library, caches, tmp_path):
    for name in ("tagged.mp3", "untagged.flac", "untagged.m4a", "untagged.wav"):
        source = tmp_path / name
        shutil.copyfile(AUDIO / name, source)
        track_id, token = library(source)
        assert client.get(f"/api/tracks/{track_id}/stream").content == source.read_bytes(), name
        original = client.get(f"/api/tracks/{track_id}/mobile-stream?quality=original&token={token}")
        assert original.content == source.read_bytes(), name
        assert client.post(f"/api/tracks/{track_id}/mobile-stream-cache/prepare?quality=original").json() == {
            "prepared": True,
            "passthrough": True,
        }
    assert not caches.exists() or not list(caches.iterdir())


@needs_ffmpeg
def test_the_copy_is_kept_by_the_sweep_while_its_file_is_and_goes_with_it(client, library, caches, tmp_path, monkeypatch):
    from app.services import stream_cache_maintenance as sweeper

    monkeypatch.setattr(sweeper, "MOBILE_CACHE_DIR", caches)
    monkeypatch.setattr(sweeper, "HLS_CACHE_ROOT", tmp_path / "hls")
    source = _aiff(tmp_path / "song.aiff")
    track_id, _token = library(source)
    client.get(f"/api/tracks/{track_id}/stream")
    made = list(caches.iterdir())
    assert len(made) == 1

    assert sweeper.sweep_stream_caches()["swept"] is True
    assert list(caches.iterdir()) == made

    # The file is replaced by another: the old copy is nobody's.
    _aiff(source, seconds=4)
    sweeper.sweep_stream_caches()
    assert list(caches.iterdir()) == []
    client.get(f"/api/tracks/{track_id}/stream")
    assert len(list(caches.iterdir())) == 1


def test_a_file_that_cannot_be_converted_is_an_error_not_a_broken_song(client, library, caches, tmp_path):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    source = tmp_path / "broken.aiff"
    source.write_bytes(b"this is not an AIFF")
    track_id, token = library(source)
    assert client.get(f"/api/tracks/{track_id}/stream").status_code == 500
    assert client.get(f"/api/tracks/{track_id}/mobile-stream?quality=original&token={token}").status_code == 500
    assert not caches.exists() or not list(caches.iterdir())
