"""A FLAC as an HLS stream that is still the FLAC.

An iPhone cannot play a FLAC as it arrives, so "Original" meant fetching the
whole file before the first note. Cut into fragmented-MP4 segments without
re-encoding, the same file starts at once and decodes to the same samples.
These pin down the lossless ladder (`quality=lossless`): that it is offered
for FLAC and nothing else, that what is served is bit for bit the source,
that its lighter rungs are AAC in the same container, and that the ordinary
ladder, which every other client is on, has not moved.
"""

import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from app.routes import tracks as tracks_routes
from app.routes.tracks import (
    HLS_ACCEPTED_QUALITIES,
    HLS_LADDER,
    HLS_LOSSLESS_LADDER,
    HLS_LOSSLESS_VARIANTS,
    HLS_QUALITY_VARIANTS,
    MOBILE_STREAM_PROFILES,
    get_requested_hls_start,
    hls_ladder_for,
    lossless_variants_for,
    measure_hls_playlist,
    render_variant_playlist,
    source_is_flac,
)
from tests.test_pass_p import _admin, _make_track

AUDIO = Path(__file__).parent / "fixtures" / "audio"
FLAC_FIXTURE = AUDIO / "untagged.flac"
MP3_FIXTURE = AUDIO / "tagged.mp3"
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


class _Request:
    def __init__(self, **params):
        self.query_params = params


# --- the ladder, on paper ------------------------------------------------------


def test_the_lossless_ladder_is_lossless_first_then_aac_in_the_same_container():
    assert HLS_LOSSLESS_LADDER == ["lossless", "aac_320_mp4", "aac_128_mp4", "aac_64_mp4"]
    assert hls_ladder_for("lossless") == HLS_LOSSLESS_LADDER
    assert HLS_LOSSLESS_VARIANTS[0]["codecs"] == "fLaC"
    # The AAC rungs are the ordinary ones again: same settings, only the
    # container differs.
    for ordinary, twin in zip(HLS_QUALITY_VARIANTS, HLS_LOSSLESS_VARIANTS[1:]):
        assert twin["bandwidth"] >= ordinary["bandwidth"]
        assert twin["codecs"] == ordinary["codecs"]
        profile = tracks_routes.hls_profile_for(twin["quality"])
        assert profile["ffmpeg_args"] == MOBILE_STREAM_PROFILES[ordinary["quality"]]["ffmpeg_args"]
        assert tracks_routes.hls_is_fmp4(twin["quality"])


def test_the_top_aac_rung_declares_more_in_fragmented_mp4_than_in_mpeg_ts():
    """A player starts a fragmented-MP4 stream sooner than an MPEG-TS one and
    has less in hand when it first climbs. Declared at the MPEG-TS rung's
    320000, a song started on the middle rung stopped about four seconds in
    on every play at 350, 400 and 450 kbit/s (measured with AVPlayer through
    a throttled link); at 450000, twice what the rung measures, it did not."""
    declared = {variant["quality"]: variant["bandwidth"] for variant in HLS_LOSSLESS_VARIANTS[1:]}
    assert declared == {"aac_320_mp4": 450_000, "aac_128_mp4": 190_000, "aac_64_mp4": 76_000}
    assert declared["aac_320_mp4"] >= 223_000 * 2
    # The MPEG-TS rung, which every other client is on, declares what it did.
    assert HLS_QUALITY_VARIANTS[0] == {"quality": "aac_320", "bandwidth": 320000, "name": "AAC High", "codecs": "mp4a.40.2"}


def test_the_lossless_rung_is_a_copy_not_an_encode():
    args = tracks_routes.HLS_FMP4_PROFILES["lossless"]["ffmpeg_args"]
    assert args[args.index("-codec:a") + 1] == "copy"
    # A FLAC's cover art is a video stream; it must not ride along.
    assert "-vn" in args
    # ffmpeg before 6.0 refuses FLAC in MP4 without this.
    assert args[args.index("-strict") + 1] == "experimental"


def test_the_ordinary_ladder_knows_nothing_of_the_lossless_one():
    assert HLS_LADDER == ["aac_320", "aac_128", "aac_64"]
    for quality in ("aac_320", "aac_128", "aac_64", "aac_256"):
        assert not set(hls_ladder_for(quality)) & set(HLS_LOSSLESS_LADDER), quality
    # Nor can the new rungs be asked for as files, or as an ordinary ladder.
    assert not set(HLS_LOSSLESS_LADDER) & set(MOBILE_STREAM_PROFILES)
    assert not set(HLS_LOSSLESS_LADDER) & HLS_ACCEPTED_QUALITIES
    # And the ordinary rungs stay MPEG-TS, in the directories they had.
    for quality in HLS_LADDER:
        assert not tracks_routes.hls_is_fmp4(quality)
        paths = tracks_routes.get_hls_cache_paths(7, quality, "0123456789ab")
        assert paths["segment_pattern"].name == "segment_%05d.ts"
        assert paths["track_dir"].name == quality
    assert tracks_routes.get_hls_cache_paths(7, "lossless", "0123456789ab")["segment_pattern"].name == "segment_%05d.m4s"


def test_a_start_on_the_lossless_ladder_may_use_the_names_a_client_already_knows():
    ladder = hls_ladder_for("lossless")
    # None named, or nonsense: the lossless rung.
    assert get_requested_hls_start(_Request(), ladder) == "lossless"
    assert get_requested_hls_start(_Request(start="flac_9000"), ladder) == "lossless"
    assert get_requested_hls_start(_Request(start="lossless"), ladder) == "lossless"
    # The ordinary names land on their fragmented-MP4 twins.
    assert get_requested_hls_start(_Request(start="aac_320"), ladder) == "aac_320_mp4"
    assert get_requested_hls_start(_Request(start="aac_128"), ladder) == "aac_128_mp4"
    assert get_requested_hls_start(_Request(start="aac_64"), ladder) == "aac_64_mp4"
    assert get_requested_hls_start(_Request(start="aac_64_mp4"), ladder) == "aac_64_mp4"
    # So do an MP3 preference and the retired name.
    assert get_requested_hls_start(_Request(start="mp3_128"), ladder) == "aac_128_mp4"
    assert get_requested_hls_start(_Request(start="aac_256"), ladder) == "aac_320_mp4"


def test_a_start_on_the_ordinary_ladder_cannot_name_a_lossless_rung():
    ladder = hls_ladder_for("aac_320")
    assert get_requested_hls_start(_Request(start="lossless"), ladder) == "aac_320"
    assert get_requested_hls_start(_Request(start="aac_64_mp4"), ladder) == "aac_320"


def test_an_aac_rung_that_costs_no_less_than_the_lossless_one_is_left_off():
    """A player picks by declared bandwidth. A quiet FLAC can run below what
    the top AAC rung declares, and offered both the player would climb off
    the lossless stream on to the lossy one."""
    def rungs(peak):
        return [variant["quality"] for variant in lossless_variants_for(peak, peak)]

    assert rungs(900_000) == ["lossless", "aac_320_mp4", "aac_128_mp4", "aac_64_mp4"]
    assert rungs(400_000) == ["lossless", "aac_128_mp4", "aac_64_mp4"]
    assert rungs(250_000) == ["lossless", "aac_128_mp4", "aac_64_mp4"]
    assert rungs(100_000) == ["lossless", "aac_64_mp4"]
    assert rungs(40_000) == ["lossless"]
    # Whatever is left is still best first.
    for peak in (900_000, 250_000, 100_000):
        bandwidths = [variant["bandwidth"] for variant in lossless_variants_for(peak, peak)]
        assert bandwidths == sorted(bandwidths, reverse=True) and len(set(bandwidths)) == len(bandwidths)


def test_the_lossless_rung_declares_its_measured_peak_with_a_little_over():
    lossless = lossless_variants_for(1_000_000, 800_000)[0]
    assert lossless["bandwidth"] == 1_100_000
    assert lossless["average_bandwidth"] == 800_000


# --- telling a FLAC from a file that is only called one -----------------------


def test_a_flac_is_known_by_its_name_and_by_how_it_begins(tmp_path):
    assert source_is_flac(FLAC_FIXTURE)

    # Something else under the name: not FLAC.
    impostor = tmp_path / "really-an-mp3.flac"
    shutil.copyfile(MP3_FIXTURE, impostor)
    assert not source_is_flac(impostor)

    # Not the name: not offered, whatever is inside.
    misnamed = tmp_path / "really-a-flac.mp3"
    shutil.copyfile(FLAC_FIXTURE, misnamed)
    assert not source_is_flac(misnamed)

    assert not source_is_flac(tmp_path / "gone.flac")
    empty = tmp_path / "empty.flac"
    empty.write_bytes(b"")
    assert not source_is_flac(empty)

    upper = tmp_path / "SHOUTED.FLAC"
    shutil.copyfile(FLAC_FIXTURE, upper)
    assert source_is_flac(upper)


def test_an_id3_tag_in_front_of_a_flac_is_stepped_over(tmp_path):
    tagged = tmp_path / "id3-first.flac"
    padding = b"\x00" * 300
    # Size is four bytes of seven bits each: 300 = 0x02 0x2C.
    tagged.write_bytes(b"ID3\x03\x00\x00\x00\x00\x02\x2c" + padding + FLAC_FIXTURE.read_bytes())
    assert source_is_flac(tagged)

    # A tag with nothing FLAC after it is still not a FLAC.
    only_tag = tmp_path / "id3-only.flac"
    only_tag.write_bytes(b"ID3\x03\x00\x00\x00\x00\x02\x2c" + padding + MP3_FIXTURE.read_bytes())
    assert not source_is_flac(only_tag)


# --- measuring what a rung costs -----------------------------------------------


def _write_stream(directory: Path, segments: list[tuple[float, int]], end: bool = True) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    lines = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-TARGETDURATION:4", '#EXT-X-MAP:URI="init.mp4"']
    (directory / "init.mp4").write_bytes(b"\x00" * 700)
    for index, (seconds, size) in enumerate(segments):
        name = f"segment_{index:05d}.m4s"
        (directory / name).write_bytes(b"\x00" * size)
        lines += [f"#EXTINF:{seconds:.6f},", name]
    if end:
        lines.append("#EXT-X-ENDLIST")
    playlist = directory / "index.m3u8"
    playlist.write_text("\n".join(lines) + "\n")
    return playlist


def test_bandwidth_is_measured_off_the_segments(tmp_path):
    # Three four-second segments: 400, 500 and 300 kilobytes.
    playlist = _write_stream(tmp_path / "a", [(4.0, 400_000), (4.0, 500_000), (4.0, 300_000)])
    peak, average = measure_hls_playlist(playlist)
    assert peak == 1_000_000  # the 500 kB one
    assert average == 800_000


def test_a_sliver_of_a_last_segment_does_not_set_the_peak(tmp_path):
    """Two thousand bytes over a hundredth of a second is 1.6 Mbit/s on paper
    and nothing in the listening. It is counted with the segment before it."""
    playlist = _write_stream(tmp_path / "a", [(4.0, 400_000), (4.0, 400_000), (0.01, 2_000)])
    peak, average = measure_hls_playlist(playlist)
    assert 800_000 <= peak <= 805_000
    assert 800_000 <= average <= 805_000


def test_a_song_shorter_than_a_segment_is_still_measured(tmp_path):
    playlist = _write_stream(tmp_path / "a", [(0.2, 1_000)])
    assert measure_hls_playlist(playlist) == (40_000, 40_000)


def test_nothing_to_measure_is_said_so(tmp_path):
    assert measure_hls_playlist(tmp_path / "nowhere" / "index.m3u8") is None
    assert measure_hls_playlist(_write_stream(tmp_path / "empty", [])) is None
    # A segment the playlist names and the disk does not have.
    playlist = _write_stream(tmp_path / "holed", [(4.0, 1000), (4.0, 1000)])
    (playlist.parent / "segment_00001.m4s").unlink()
    assert measure_hls_playlist(playlist) is None


# --- the playlist a player is handed -------------------------------------------


FMP4_PLAYLIST = (
    "#EXTM3U\n#EXT-X-VERSION:7\n#EXT-X-TARGETDURATION:4\n#EXT-X-MEDIA-SEQUENCE:0\n"
    '#EXT-X-PLAYLIST-TYPE:EVENT\n#EXT-X-MAP:URI="init.mp4"\n'
    "#EXTINF:4.0,\nsegment_00000.m4s\n#EXTINF:4.0,\n/abs/dir/segment_00001.m4s\n"
)


def test_the_init_file_is_addressed_like_a_segment_token_and_all():
    url = lambda name: f"/s/{name}?token=t"  # noqa: E731
    done = render_variant_playlist(FMP4_PLAYLIST + "#EXT-X-ENDLIST\n", complete=True, segment_url=url)
    assert '#EXT-X-MAP:URI="/s/init.mp4?token=t"' in done
    assert "/s/segment_00000.m4s?token=t" in done and "/s/segment_00001.m4s?token=t" in done
    assert "#EXT-X-VERSION:7" in done and done[-1] == "#EXT-X-ENDLIST"
    assert not any("init.mp4" in line and "token" not in line for line in done)


def test_a_growing_fragmented_playlist_keeps_its_version_and_starts_at_zero():
    url = lambda name: f"/s/{name}?token=t"  # noqa: E731
    growing = render_variant_playlist(FMP4_PLAYLIST, complete=False, segment_url=url)
    # Version 6 is the least a start offset needs; this playlist was at 7 and
    # must not be taken down a step.
    assert "#EXT-X-VERSION:7" in growing and "#EXT-X-VERSION:6" not in growing
    assert "#EXT-X-START:TIME-OFFSET=0,PRECISE=YES" in growing
    assert '#EXT-X-MAP:URI="/s/init.mp4?token=t"' in growing


# --- real files, real ffmpeg ----------------------------------------------------


def _ffmpeg(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error", *args],
        check=True,
        capture_output=True,
        timeout=120,
    )


def _noise_flac(path: Path, seconds: int = 12) -> Path:
    """Noise, which FLAC cannot shrink: about 700 kbit/s, the size of music."""
    _ffmpeg("-f", "lavfi", "-i", f"anoisesrc=d={seconds}:c=white:r=44100:a=0.4:seed=7", "-c:a", "flac", str(path))
    return path


def _cover_art_flac(path: Path) -> Path:
    """A FLAC with a picture inside it, which ffmpeg reads as a video stream."""
    plain = _noise_flac(path.with_name("plain-" + path.name), seconds=10)
    cover = path.with_name("cover.png")
    _ffmpeg("-f", "lavfi", "-i", "color=c=red:s=64x64:d=1", "-frames:v", "1", str(cover))
    _ffmpeg(
        "-i", str(plain), "-i", str(cover),
        "-map", "0:a", "-map", "1:v",
        "-c:a", "copy", "-c:v", "png",
        "-disposition:v", "attached_pic",
        str(path),
    )
    return path


def _hires_flac(path: Path) -> Path:
    """24 bits at 96 kHz."""
    _ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=96000:duration=20",
        "-af", "volume=0.5",
        "-sample_fmt", "s32", "-bits_per_raw_sample", "24",
        "-c:a", "flac",
        str(path),
    )
    return path


def _pcm_md5(source: Path) -> str:
    """The md5 of the decoded samples, in the format the file decodes to."""
    result = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(source), "-map", "0:a:0", "-f", "md5", "-"],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return result.stdout.strip()


def _settle_builds() -> None:
    """Wait for every HLS build this test set going. A build that outlived
    its test would find the cache folder pointed back at the real one."""
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        running = [
            thread
            for thread in threading.enumerate()
            if thread.name.startswith("hls-build-") or "prepare_hls_variants_in_background" in thread.name
        ]
        if not running:
            return
        for thread in running:
            thread.join(timeout=max(0.1, deadline - time.monotonic()))


@pytest.fixture
def library(client, db_session_factory, tmp_path, monkeypatch):
    """Adds real files as tracks, with the HLS cache pointed at a scratch folder."""
    from app.models.track import Track

    monkeypatch.setattr(tracks_routes, "HLS_CACHE_ROOT", tmp_path / "hls")
    _admin(client)
    made: list[int] = []

    def add(source: Path, title: str = "Lossless Song") -> tuple[int, str]:
        track_id = _make_track(db_session_factory, str(source), title=title)
        made.append(track_id)
        token = client.get(f"/api/tracks/{track_id}/mobile-stream-token").json()["token"]
        return track_id, token

    yield add

    _settle_builds()
    db = db_session_factory()
    try:
        db.query(Track).filter(Track.id.in_(made)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


@pytest.fixture
def flac_song(library, tmp_path):
    return library(_noise_flac(tmp_path / "noise.flac"))


def _master(client, track_id, token, **params):
    query = "".join(f"&{key}={value}" for key, value in params.items())
    return client.get(f"/api/tracks/{track_id}/hls/master.m3u8?token={token}{query}")


def _rungs(master_text: str) -> list[str]:
    return re.findall(r"/hls/([a-z0-9_]+)/index\.m3u8", master_text)


def _stream_infs(master_text: str) -> list[str]:
    return [line for line in master_text.splitlines() if line.startswith("#EXT-X-STREAM-INF:")]


def _wait_for_the_ladder(client, track_id, timeout: float = 60.0) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        status = client.get(f"/api/tracks/{track_id}/hls/status?quality=lossless").json()
        if not status["building"] and all(state == "complete" for state in status["qualities"].values()):
            return status
        assert time.monotonic() < deadline, status
        time.sleep(0.1)


def _fetch_stream(client, playlist_url: str, into: Path) -> Path:
    """Everything a player would fetch for one rung, saved as a local stream."""
    into.mkdir(parents=True, exist_ok=True)
    playlist = client.get(playlist_url)
    assert playlist.status_code == 200, playlist.text
    local: list[str] = []
    for line in playlist.text.splitlines():
        address = None
        if line.startswith("#EXT-X-MAP:"):
            address = re.search(r'URI="([^"]+)"', line).group(1)
        elif line and not line.startswith("#"):
            address = line
        if address is None:
            local.append(line)
            continue
        name = address.split("?")[0].rsplit("/", 1)[1]
        body = client.get(address)
        assert body.status_code == 200, address
        (into / name).write_bytes(body.content)
        local.append(f'#EXT-X-MAP:URI="{name}"' if line.startswith("#EXT-X-MAP:") else name)
    (into / "index.m3u8").write_text("\n".join(local) + "\n")
    return into / "index.m3u8"


@needs_ffmpeg
def test_a_flac_is_offered_the_lossless_rung_first(client, flac_song, tmp_path):
    track_id, token = flac_song
    response = _master(client, track_id, token, quality="lossless")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    assert response.headers["cache-control"] == "private, max-age=60"
    assert response.headers["vary"] == "X-Stream-Token"

    lines = response.text.splitlines()
    assert lines[:3] == ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-INDEPENDENT-SEGMENTS"]
    first = _stream_infs(response.text)[0]
    assert 'CODECS="fLaC"' in first and 'NAME="Lossless"' in first
    assert _rungs(response.text)[0] == "lossless"
    assert lines[lines.index(first) + 1] == f"/api/tracks/{track_id}/hls/lossless/index.m3u8?token={token}"

    # What it declares is this file's own rate: above the average of the
    # whole file, and not far above (noise is as even as audio gets).
    source = tmp_path / "noise.flac"
    file_rate = source.stat().st_size * 8 / 12
    bandwidth = int(re.search(r"BANDWIDTH=(\d+)", first).group(1))
    average = int(re.search(r"AVERAGE-BANDWIDTH=(\d+)", first).group(1))
    assert file_rate * 0.95 <= average <= file_rate * 1.05
    assert average < bandwidth <= average * 1.25


@needs_ffmpeg
def test_only_a_flac_is_offered_it(client, library, tmp_path):
    source = tmp_path / "song.mp3"
    shutil.copyfile(MP3_FIXTURE, source)
    track_id, token = library(source)
    response = _master(client, track_id, token, quality="lossless")
    assert response.status_code == 400
    assert "FLAC" in response.json()["detail"]
    # The rung's own playlist and the warm-up say the same, and nothing was made.
    assert client.get(f"/api/tracks/{track_id}/hls/lossless/index.m3u8?token={token}").status_code == 400
    assert client.post(f"/api/tracks/{track_id}/hls/prepare?quality=lossless").status_code == 400
    assert not (tmp_path / "hls").exists()


@needs_ffmpeg
def test_a_file_only_called_flac_is_refused_not_streamed_as_one(client, library, tmp_path):
    """Copied as it is, an MP3 named .flac would go out announced as FLAC,
    and the player would fail on it instead of the server saying no."""
    source = tmp_path / "impostor.flac"
    shutil.copyfile(MP3_FIXTURE, source)
    track_id, token = library(source)
    assert _master(client, track_id, token, quality="lossless").status_code == 400
    assert not (tmp_path / "hls").exists()
    # It still plays the ordinary way.
    assert _master(client, track_id, token, quality="aac_320").status_code == 200


@needs_ffmpeg
def test_the_lossless_playlist_is_whole_and_its_files_are_served(client, flac_song):
    track_id, token = flac_song
    _master(client, track_id, token, quality="lossless")
    playlist = client.get(f"/api/tracks/{track_id}/hls/lossless/index.m3u8?token={token}")
    assert playlist.status_code == 200, playlist.text
    assert playlist.headers["cache-control"] == "private, max-age=60"
    lines = playlist.text.splitlines()
    # Whole from the first fetch: an end tag, every segment, no start offset.
    assert lines[-1] == "#EXT-X-ENDLIST"
    assert not any(line.startswith("#EXT-X-START") for line in lines)
    assert "#EXT-X-VERSION:7" in lines

    base = f"/api/tracks/{track_id}/hls/lossless"
    assert f'#EXT-X-MAP:URI="{base}/init.mp4?token={token}"' in lines
    segments = [line for line in lines if line and not line.startswith("#")]
    assert len(segments) == 3  # twelve seconds, four at a time
    assert segments == [f"{base}/segment_{index:05d}.m4s?token={token}" for index in range(3)]

    init = client.get(f"{base}/init.mp4?token={token}")
    assert init.status_code == 200
    assert init.headers["content-type"] == "video/mp4"
    assert init.headers["cache-control"] == "private, max-age=86400"
    assert init.headers["vary"] == "X-Stream-Token"
    # FLAC in MP4: the sample entry and the box that carries the stream info.
    assert b"fLaC" in init.content and b"dfLa" in init.content

    segment = client.get(segments[0])
    assert segment.status_code == 200
    assert segment.headers["content-type"] == "video/mp4"
    assert len(segment.content) > 100_000


@needs_ffmpeg
def test_only_the_names_of_a_rungs_own_container_are_served(client, flac_song):
    track_id, token = flac_song
    _master(client, track_id, token, quality="lossless")
    _master(client, track_id, token, quality="aac_320")
    lossless = f"/api/tracks/{track_id}/hls/lossless"
    ordinary = f"/api/tracks/{track_id}/hls/aac_320"

    assert client.get(f"{lossless}/segment_00000.m4s?token={token}").status_code == 200
    assert client.get(f"{ordinary}/segment_00000.ts?token={token}").status_code == 200
    ts = client.get(f"{ordinary}/segment_00000.ts?token={token}")
    assert ts.headers["content-type"] == "video/mp2t"

    for wrong in (
        f"{lossless}/segment_00000.ts",
        f"{lossless}/segment_0.m4s",
        f"{lossless}/segment_000000.m4s",
        f"{lossless}/init.mp4.bak",
        f"{lossless}/index.m3u8.tmp",
        f"{lossless}/..%2Faac_320%2Fsegment_00000.ts",
        f"{ordinary}/segment_00000.m4s",
        f"{ordinary}/init.mp4",
    ):
        assert client.get(f"{wrong}?token={token}").status_code == 404, wrong

    # A segment that does not exist, a quality that does not, and no token.
    assert client.get(f"{lossless}/segment_00099.m4s?token={token}").status_code == 404
    assert client.get(f"/api/tracks/{track_id}/hls/flac_9000/init.mp4?token={token}").status_code == 400
    assert client.get(f"{lossless}/init.mp4").status_code == 401
    assert client.get(f"{lossless}/index.m3u8").status_code == 401
    assert client.get(f"/api/tracks/{track_id}/hls/master.m3u8?quality=lossless").status_code == 401


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["cover-art", "24-bit-96k", "repo-fixture", "id3-in-front"])
def test_what_is_served_decodes_to_the_samples_of_the_source(client, library, tmp_path, kind):
    if kind == "cover-art":
        source = _cover_art_flac(tmp_path / "with-cover.flac")
    elif kind == "24-bit-96k":
        source = _hires_flac(tmp_path / "hires.flac")
    elif kind == "id3-in-front":
        source = tmp_path / "id3-first.flac"
        plain = _noise_flac(tmp_path / "plain.flac", seconds=6)
        source.write_bytes(b"ID3\x03\x00\x00\x00\x00\x02\x2c" + b"\x00" * 300 + plain.read_bytes())
    else:
        source = tmp_path / "fixture.flac"
        shutil.copyfile(FLAC_FIXTURE, source)

    track_id, token = library(source)
    master = _master(client, track_id, token, quality="lossless")
    assert master.status_code == 200, master.text
    assert _rungs(master.text)[0] == "lossless"

    served = _fetch_stream(client, f"/api/tracks/{track_id}/hls/lossless/index.m3u8?token={token}", tmp_path / "served")
    assert _pcm_md5(served) == _pcm_md5(source)

    # The stream is the audio and nothing else: no picture came along.
    init = (tmp_path / "served" / "init.mp4").read_bytes()
    assert b"fLaC" in init and b"vide" not in init


@needs_ffmpeg
def test_the_first_play_is_not_kept_waiting_for_the_aac_rungs(client, flac_song):
    """The lossless rung is whole at once on any host. Holding its master for
    the AAC rungs would spend a second of every first play for nothing."""
    track_id, token = flac_song
    started = time.monotonic()
    response = _master(client, track_id, token, quality="lossless")
    elapsed = time.monotonic() - started
    assert response.status_code == 200
    assert _rungs(response.text)[0] == "lossless"
    assert elapsed < tracks_routes.HLS_LADDER_HOLD_SECONDS, f"{elapsed:.2f}s"


@needs_ffmpeg
def test_the_whole_ladder_is_listed_once_it_is_built(client, flac_song):
    track_id, token = flac_song
    _master(client, track_id, token, quality="lossless")
    _wait_for_the_ladder(client, track_id)

    response = _master(client, track_id, token, quality="lossless")
    assert _rungs(response.text) == ["lossless", "aac_320_mp4", "aac_128_mp4", "aac_64_mp4"]
    infs = _stream_infs(response.text)
    assert [re.search(r'CODECS="([^"]+)"', inf).group(1) for inf in infs] == ["fLaC", "mp4a.40.2", "mp4a.40.2", "mp4a.40.2"]
    bandwidths = [int(re.search(r"BANDWIDTH=(\d+)", inf).group(1)) for inf in infs]
    assert bandwidths[1:] == [450_000, 190_000, 76_000]
    assert bandwidths == sorted(bandwidths, reverse=True)
    # Only the measured rung says an average.
    assert ["AVERAGE-BANDWIDTH" in inf for inf in infs] == [True, False, False, False]


@needs_ffmpeg
def test_an_aac_rung_of_the_lossless_ladder_is_fragmented_mp4(client, flac_song, tmp_path):
    track_id, token = flac_song
    _master(client, track_id, token, quality="lossless")
    _wait_for_the_ladder(client, track_id)

    base = f"/api/tracks/{track_id}/hls/aac_128_mp4"
    playlist = client.get(f"{base}/index.m3u8?token={token}")
    assert playlist.status_code == 200, playlist.text
    assert f'#EXT-X-MAP:URI="{base}/init.mp4?token={token}"' in playlist.text
    assert re.search(rf"^{base}/segment_00000\.m4s\?token=", playlist.text, re.M)
    assert ".ts" not in playlist.text

    init = client.get(f"{base}/init.mp4?token={token}")
    assert init.headers["content-type"] == "video/mp4"
    assert b"mp4a" in init.content and b"fLaC" not in init.content

    # It is the song: the same length as the lossless rung, to a frame or two.
    served = _fetch_stream(client, f"{base}/index.m3u8?token={token}", tmp_path / "aac")
    durations = [float(value) for value in re.findall(r"#EXTINF:([\d.]+)", served.read_text())]
    assert abs(sum(durations) - 12.0) < 0.1


@needs_ffmpeg
def test_a_named_start_on_the_lossless_ladder_is_listed_first(client, flac_song):
    track_id, token = flac_song
    _master(client, track_id, token, quality="lossless")
    _wait_for_the_ladder(client, track_id)
    # A client that knows the rung as aac_128 says so; the rung is the twin.
    response = _master(client, track_id, token, quality="lossless", start="aac_128")
    assert response.status_code == 200, response.text
    rungs = _rungs(response.text)
    assert rungs[0] == "aac_128_mp4", "a player starts on the first variant listed"
    # The lossless rung is there to climb to, and the rest of the ladder.
    assert rungs == ["aac_128_mp4", "lossless", "aac_320_mp4", "aac_64_mp4"]
    assert not any(rung in HLS_LADDER for rung in rungs), "never an MPEG-TS rung on this ladder"

    by_its_own_name = _master(client, track_id, token, quality="lossless", start="aac_64_mp4")
    assert _rungs(by_its_own_name.text)[0] == "aac_64_mp4"
    nonsense = _master(client, track_id, token, quality="lossless", start="flac_9000")
    assert _rungs(nonsense.text)[0] == "lossless"


def test_a_rung_is_served_whole_once_built_and_once_no_client_is_being_shown_it_in_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(tracks_routes, "HLS_CACHE_ROOT", tmp_path)
    whole = tracks_routes.hls_rung_served_whole
    quality, fingerprint = "aac_128_mp4", "0123456789ab"
    assert not whole(7, quality, fingerprint), "nothing built"

    directory = tracks_routes.get_hls_cache_paths(7, quality, fingerprint)["track_dir"]
    _write_stream(directory, [(4.0, 1000)] * 30, end=False)
    assert not whole(7, quality, fingerprint), "still being built"
    _write_stream(directory, [(4.0, 1000)] * 30)
    assert whole(7, quality, fingerprint)

    # A client was handed the first of it while it grew, a moment ago: later
    # requests are shown it two segments a second, so it is not whole yet.
    key = tracks_routes.hls_cache_key(7, fingerprint, quality, tracks_routes.hls_profile_for(quality))
    monkeypatch.setitem(tracks_routes._HLS_FIRST_PARTIAL_SERVE, key, time.monotonic())
    assert not whole(7, quality, fingerprint)
    # Long enough ago, all thirty segments have been shown.
    monkeypatch.setitem(tracks_routes._HLS_FIRST_PARTIAL_SERVE, key, time.monotonic() - 60)
    assert whole(7, quality, fingerprint)


@needs_ffmpeg
def test_a_start_rung_still_growing_is_listed_with_nothing_above_it(client, flac_song, tmp_path, monkeypatch):
    """A player started on a growing playlist with a finished one above it
    takes a seek past what the growing one has shown as a seek to the end
    of the song (measured with AVPlayer: the song was over and the next one
    began). So the lossless rung, built though it is, is left out of that
    one master, and the same seek is refused as it is on the ordinary
    ladder."""
    track_id, token = flac_song
    # The middle rung made slowly, at four times the speed of listening, so
    # this master is written while it is still two segments long.
    args = list(tracks_routes.HLS_FMP4_PROFILES["aac_128_mp4"]["ffmpeg_args"])
    args[args.index("-af") + 1] = "arealtime=speed=4," + args[args.index("-af") + 1]
    monkeypatch.setitem(tracks_routes.HLS_FMP4_PROFILES["aac_128_mp4"], "ffmpeg_args", args)
    monkeypatch.setattr(tracks_routes, "HLS_HOLD_FOR_COMPLETE_SECONDS", 0)

    response = _master(client, track_id, token, quality="lossless", start="aac_128", prefetch=1)
    assert response.status_code == 200, response.text
    assert _rungs(response.text) == ["aac_128_mp4"]
    # The lossless rung was built all the same, for the next request.
    status = client.get(f"/api/tracks/{track_id}/hls/status?quality=lossless").json()
    assert status["qualities"]["lossless"] == "complete"
    assert status["qualities"]["aac_128_mp4"] == "building" and status["building"] is True

    # The growing rung's own playlist: no end tag, a start at zero, the init
    # file and the segments addressed with the token.
    base = f"/api/tracks/{track_id}/hls/aac_128_mp4"
    growing = client.get(f"{base}/index.m3u8?token={token}&prefetch=1")
    assert growing.status_code == 200, growing.text
    assert growing.headers["cache-control"] == "no-store"
    lines = growing.text.splitlines()
    assert "#EXT-X-ENDLIST" not in lines
    assert "#EXT-X-VERSION:7" in lines and "#EXT-X-START:TIME-OFFSET=0,PRECISE=YES" in lines
    assert f'#EXT-X-MAP:URI="{base}/init.mp4?token={token}&prefetch=1"' in lines
    assert f"{base}/segment_00000.m4s?token={token}&prefetch=1" in lines

    # Built, and shown to the end: the lossless rung is back above it.
    _settle_builds()
    fingerprint = tracks_routes.source_fingerprint(tmp_path / "noise.flac")
    deadline = time.monotonic() + 10
    while not tracks_routes.hls_rung_served_whole(track_id, "aac_128_mp4", fingerprint):
        assert time.monotonic() < deadline
        time.sleep(0.1)
    later = _master(client, track_id, token, quality="lossless", start="aac_128", prefetch=1)
    assert _rungs(later.text) == ["aac_128_mp4", "lossless"]

    # The answer that shows that player the last of the playlist still says
    # where to start: it took the song for a live one at its first read, and
    # ExoPlayer, left to itself, then began ten seconds from the end.
    last = client.get(f"{base}/index.m3u8?token={token}&prefetch=1")
    assert last.headers["cache-control"] == "private, max-age=60"
    assert "#EXT-X-ENDLIST" in last.text.splitlines()
    assert "#EXT-X-START:TIME-OFFSET=0,PRECISE=YES" in last.text.splitlines()
    # A player that comes to it new is handed the whole playlist, plain.
    fresh = client.get(f"{base}/index.m3u8?token={token}&prefetch=1").text.splitlines()
    assert "#EXT-X-ENDLIST" in fresh
    assert not any(line.startswith("#EXT-X-START") for line in fresh)


@needs_ffmpeg
def test_a_rung_below_a_growing_start_is_still_listed_and_one_above_is_not(client, flac_song, tmp_path, monkeypatch):
    track_id, token = flac_song
    _master(client, track_id, token, quality="lossless")
    _wait_for_the_ladder(client, track_id)
    whole_ladder = _master(client, track_id, token, quality="lossless", start="aac_128")
    assert _rungs(whole_ladder.text) == ["aac_128_mp4", "lossless", "aac_320_mp4", "aac_64_mp4"]

    # A client is being shown the middle rung a few segments at a time.
    fingerprint = tracks_routes.source_fingerprint(tmp_path / "noise.flac")
    key = tracks_routes.hls_cache_key(
        track_id, fingerprint, "aac_128_mp4", tracks_routes.hls_profile_for("aac_128_mp4")
    )
    monkeypatch.setitem(tracks_routes._HLS_FIRST_PARTIAL_SERVE, key, time.monotonic() + 3600)
    growing = _master(client, track_id, token, quality="lossless", start="aac_128")
    # It may step down from there; it is not offered a step up.
    assert _rungs(growing.text) == ["aac_128_mp4", "aac_64_mp4"]
    # A start on the lossless rung is not growing and is not affected.
    assert _rungs(_master(client, track_id, token, quality="lossless").text) == HLS_LOSSLESS_LADDER
    # Nor is the ordinary ladder, whatever is growing.
    monkeypatch.setitem(
        tracks_routes._HLS_FIRST_PARTIAL_SERVE,
        tracks_routes.hls_cache_key(track_id, fingerprint, "aac_64", MOBILE_STREAM_PROFILES["aac_64"]),
        time.monotonic() + 3600,
    )
    _master(client, track_id, token, quality="aac_320", start="aac_64")
    _settle_builds()
    ordinary = _master(client, track_id, token, quality="aac_320", start="aac_64")
    assert _rungs(ordinary.text) == ["aac_64", "aac_320", "aac_128"]


@needs_ffmpeg
def test_a_quiet_flac_is_not_offered_aac_rungs_that_cost_more(client, library, tmp_path):
    """The repo's fixture runs at about 40 kbit/s as a stream, under every
    AAC rung. Its ladder is the lossless rung alone, and a start named on a
    rung it does not have is a start on the lossless one."""
    source = tmp_path / "quiet.flac"
    shutil.copyfile(FLAC_FIXTURE, source)
    track_id, token = library(source)
    response = _master(client, track_id, token, quality="lossless")
    assert _rungs(response.text) == ["lossless"]
    named = _master(client, track_id, token, quality="lossless", start="aac_128")
    assert _rungs(named.text) == ["lossless"]
    _settle_builds()
    # And nothing else was built for it.
    built = sorted(path.name for path in (tmp_path / "hls").glob("track_*/*"))
    assert built == ["lossless"]


@needs_ffmpeg
def test_a_warm_up_does_not_start_the_aac_rungs(client, flac_song, tmp_path):
    """`prefetch=1` is a song queued behind the playing one. It gets its
    lossless rung, which costs nothing, and no conversions."""
    track_id, token = flac_song
    response = _master(client, track_id, token, quality="lossless", prefetch=1)
    assert response.status_code == 200
    assert _rungs(response.text) == ["lossless"]
    assert response.text.splitlines()[-1].endswith("&prefetch=1")
    _settle_builds()
    built = sorted(path.name for path in (tmp_path / "hls").glob("track_*/*"))
    assert built == ["lossless"]


# --- status and prepare --------------------------------------------------------


@needs_ffmpeg
def test_status_reports_the_lossless_ladder_when_asked_for_it(client, flac_song):
    track_id, token = flac_song
    absent = {"lossless": "absent", "aac_320_mp4": "absent", "aac_128_mp4": "absent", "aac_64_mp4": "absent"}
    before = client.get(f"/api/tracks/{track_id}/hls/status?quality=lossless").json()
    assert before == {"building": False, "qualities": absent}
    # Asking started nothing.
    assert client.get(f"/api/tracks/{track_id}/hls/status?quality=lossless").json() == before

    _master(client, track_id, token, quality="lossless")
    during = client.get(f"/api/tracks/{track_id}/hls/status?quality=lossless").json()
    assert during["qualities"]["lossless"] == "complete"
    after = _wait_for_the_ladder(client, track_id)
    assert after == {"building": False, "qualities": dict.fromkeys(absent, "complete")}


@needs_ffmpeg
def test_status_without_the_question_is_what_it_always_was(client, flac_song):
    track_id, token = flac_song
    ordinary_absent = {"building": False, "qualities": {"aac_320": "absent", "aac_128": "absent", "aac_64": "absent"}}
    assert client.get(f"/api/tracks/{track_id}/hls/status").json() == ordinary_absent

    # A lossless play changes nothing in the ordinary answer.
    _master(client, track_id, token, quality="lossless")
    _wait_for_the_ladder(client, track_id)
    assert client.get(f"/api/tracks/{track_id}/hls/status").json() == ordinary_absent
    # Nor does any other value of the parameter.
    assert client.get(f"/api/tracks/{track_id}/hls/status?quality=aac_128").json() == ordinary_absent


@needs_ffmpeg
def test_preparing_the_lossless_stream_builds_the_rung_and_starts_the_rest(client, flac_song):
    track_id, token = flac_song
    response = client.post(f"/api/tracks/{track_id}/hls/prepare?quality=lossless")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["prepared"] is True and body["track_id"] == track_id
    assert [entry["quality"] for entry in body["qualities"]] == ["lossless"]
    assert body["qualities"][0]["playlist"].endswith("lossless/index.m3u8")

    _wait_for_the_ladder(client, track_id)
    # So the song's first play is offered every rung.
    assert _rungs(_master(client, track_id, token, quality="lossless").text) == HLS_LOSSLESS_LADDER
    # The ordinary rungs were not asked for and were not made.
    status = client.get(f"/api/tracks/{track_id}/hls/status").json()
    assert set(status["qualities"].values()) == {"absent"}


@needs_ffmpeg
def test_preparing_everything_still_means_the_ordinary_ladder(client, flac_song, tmp_path):
    track_id, token = flac_song
    response = client.post(f"/api/tracks/{track_id}/hls/prepare?quality=all")
    assert response.status_code == 200, response.text
    assert [entry["quality"] for entry in response.json()["qualities"]] == ["aac_320", "aac_128", "aac_64"]
    _settle_builds()
    built = sorted(path.name for path in (tmp_path / "hls").glob("track_*/*"))
    assert built == ["aac_128", "aac_320", "aac_64"]
    # The rungs' own names are not qualities to prepare.
    assert client.post(f"/api/tracks/{track_id}/hls/prepare?quality=aac_128_mp4").status_code == 400


# --- the ordinary ladder has not moved -----------------------------------------


@needs_ffmpeg
def test_the_ordinary_master_is_what_it_was_to_the_byte(client, flac_song, tmp_path):
    """Asked the way every client in the field asks, a FLAC's master is the
    three MPEG-TS rungs and nothing of the lossless ladder, played before or
    not."""
    track_id, token = flac_song
    base = f"/api/tracks/{track_id}/hls"
    expected = "\n".join(
        [
            "#EXTM3U",
            "#EXT-X-VERSION:3",
            '#EXT-X-STREAM-INF:BANDWIDTH=320000,NAME="AAC High",CODECS="mp4a.40.2"',
            f"{base}/aac_320/index.m3u8?token={token}",
            '#EXT-X-STREAM-INF:BANDWIDTH=190000,NAME="AAC 128",CODECS="mp4a.40.2"',
            f"{base}/aac_128/index.m3u8?token={token}",
            '#EXT-X-STREAM-INF:BANDWIDTH=76000,NAME="AAC Low",CODECS="mp4a.40.2"',
            f"{base}/aac_64/index.m3u8?token={token}",
        ]
    ) + "\n"

    first = _master(client, track_id, token, quality="aac_320")
    assert first.status_code == 200
    _settle_builds()
    assert _master(client, track_id, token, quality="aac_320").text == expected
    assert _master(client, track_id, token).text == expected, "no quality named is the top of the ordinary ladder"
    # Nothing lossless was built by any of that.
    built = sorted(path.name for path in (tmp_path / "hls").glob("track_*/*"))
    assert built == ["aac_128", "aac_320", "aac_64"]

    # After a lossless play, with every lossless rung on disk, still the same.
    _master(client, track_id, token, quality="lossless")
    _wait_for_the_ladder(client, track_id)
    assert _master(client, track_id, token, quality="aac_320").text == expected
    assert _rungs(_master(client, track_id, token, quality="aac_128").text) == ["aac_128", "aac_64"]
    retired = _master(client, track_id, token, quality="aac_256")
    assert _rungs(retired.text) == ["aac_256", "aac_128", "aac_64"]
    assert "#EXT-X-VERSION:3" in retired.text

    # The MPEG-TS playlist: no init file, .ts segments, served as MPEG-TS.
    playlist = client.get(f"{base}/aac_320/index.m3u8?token={token}").text
    assert "#EXT-X-MAP" not in playlist and ".m4s" not in playlist
    assert re.search(rf"^{base}/aac_320/segment_00000\.ts\?token=", playlist, re.M)


def test_a_lossless_rung_cannot_be_asked_for_as_an_ordinary_quality(client):
    _admin(client)
    for quality in ("aac_320_mp4", "aac_128_mp4", "aac_64_mp4"):
        response = client.get(f"/api/tracks/1/hls/master.m3u8?quality={quality}")
        assert response.status_code == 400, quality
    # Nor as a file.
    response = client.get("/api/tracks/1/mobile-stream?quality=lossless&token=x")
    assert response.status_code in (400, 401)
    assert "lossless" not in MOBILE_STREAM_PROFILES


def test_the_server_says_it_can(client):
    health = client.get("/api/health").json()
    assert "hls-lossless" in health["capabilities"]
    assert health["api_version"] >= 26
    # What came before is still said.
    assert {"hls", "hls-ladder-start", "hls-status"} <= set(health["capabilities"])


# --- when it goes wrong --------------------------------------------------------


@needs_ffmpeg
def test_a_build_that_fails_is_an_error_and_leaves_nothing_behind(client, library, tmp_path):
    """A file that begins like a FLAC and is not one. ffmpeg gives up on it;
    the master must say so at once, and the next request must not find a
    half-made stream and take it for a whole one."""
    source = tmp_path / "broken.flac"
    source.write_bytes(b"fLaC" + bytes(range(256)) * 64)
    track_id, token = library(source)

    for _ in range(2):
        started = time.monotonic()
        response = _master(client, track_id, token, quality="lossless")
        assert response.status_code == 500
        assert response.json()["detail"] == "Failed to create HLS stream"
        assert time.monotonic() - started < 20
        assert not list((tmp_path / "hls").glob("track_*/lossless/*"))

    assert client.get(f"/api/tracks/{track_id}/hls/lossless/index.m3u8?token={token}").status_code == 500
    assert client.post(f"/api/tracks/{track_id}/hls/prepare?quality=lossless").status_code == 500
    status = client.get(f"/api/tracks/{track_id}/hls/status?quality=lossless").json()
    assert status == {"building": False, "qualities": dict.fromkeys(HLS_LOSSLESS_LADDER, "absent")}


@needs_ffmpeg
def test_a_stream_left_half_made_is_made_again(client, flac_song, tmp_path):
    """What a restart in the middle of a build leaves: segments and a playlist
    with no end tag. It is not served; it is replaced."""
    track_id, token = flac_song
    _master(client, track_id, token, quality="lossless")
    playlist_path = next((tmp_path / "hls").glob("track_*/lossless/index.m3u8"))
    whole = playlist_path.read_text()
    playlist_path.write_text(whole.replace("#EXT-X-ENDLIST\n", ""))
    (playlist_path.parent / "segment_00002.m4s").unlink()

    response = client.get(f"/api/tracks/{track_id}/hls/lossless/index.m3u8?token={token}")
    assert response.status_code == 200
    assert response.text.splitlines()[-1] == "#EXT-X-ENDLIST"
    assert playlist_path.read_text() == whole
    assert (playlist_path.parent / "segment_00002.m4s").exists()


def _count_lossless_builds(monkeypatch) -> list[list[str]]:
    """Every ffmpeg run that copies a FLAC into segments, as it happens."""
    runs: list[list[str]] = []
    real_run = subprocess.run

    def counting_run(command, *args, **kwargs):
        if "-hls_segment_type" in command and "copy" in command:
            runs.append(list(command))
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(tracks_routes.subprocess, "run", counting_run)
    return runs


@needs_ffmpeg
def test_many_first_requests_at_once_build_it_once(client, flac_song, monkeypatch):
    track_id, token = flac_song
    runs = _count_lossless_builds(monkeypatch)
    gate = threading.Barrier(8)
    answers: list = []

    def ask():
        gate.wait(timeout=10)
        answers.append(_master(client, track_id, token, quality="lossless", prefetch=1))

    threads = [threading.Thread(target=ask) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert len(answers) == 8
    assert {answer.status_code for answer in answers} == {200}
    # One build, and every answer measured the same finished stream.
    assert len(runs) == 1
    assert len({answer.text for answer in answers}) == 1
    assert "BANDWIDTH=" in answers[0].text


@needs_ffmpeg
def test_a_build_that_finishes_between_two_looks_is_not_thrown_away(client, flac_song, monkeypatch, tmp_path):
    """A request looks for a finished stream, finds none, and then looks for
    a running build. A build that ends between the two looks left a whole
    stream and no build: taken for the leavings of an interrupted run, it
    was deleted and made again, under whoever was already playing it."""
    track_id, token = flac_song
    _master(client, track_id, token, quality="lossless", prefetch=1)
    stream = next((tmp_path / "hls").glob("track_*/lossless"))
    made_at = {path.name: path.stat().st_mtime_ns for path in stream.iterdir()}

    runs = _count_lossless_builds(monkeypatch)
    real_complete = tracks_routes._hls_playlist_complete
    looks = {"count": 0}

    def complete_on_the_third_look(playlist_path):
        looks["count"] += 1
        return False if looks["count"] <= 2 else real_complete(playlist_path)

    monkeypatch.setattr(tracks_routes, "_hls_playlist_complete", complete_on_the_third_look)
    response = client.get(f"/api/tracks/{track_id}/hls/lossless/index.m3u8?token={token}&prefetch=1")
    assert response.status_code == 200
    assert runs == []
    assert {path.name: path.stat().st_mtime_ns for path in stream.iterdir()} == made_at


# --- the cache -----------------------------------------------------------------


@needs_ffmpeg
def test_the_cache_counts_evicts_and_sweeps_the_lossless_rungs(client, flac_song, tmp_path, monkeypatch):
    from app.services import stream_cache_maintenance as scm

    track_id, token = flac_song
    monkeypatch.setattr(scm, "HLS_CACHE_ROOT", tmp_path / "hls")
    monkeypatch.setattr(scm, "MOBILE_CACHE_DIR", tmp_path / "mobile")
    _master(client, track_id, token, quality="lossless")
    _wait_for_the_ladder(client, track_id)
    _settle_builds()

    track_dir = next((tmp_path / "hls").glob("track_*"))
    files = [path for path in track_dir.rglob("*") if path.is_file()]
    names = {path.name for path in files}
    assert "init.mp4" in names and "segment_00000.m4s" in names
    assert {path.parent.name for path in files} == set(HLS_LOSSLESS_LADDER)

    # Every byte is counted: the segments, the init files and the playlists.
    entries = scm._cache_entries()
    assert [(path, is_dir) for _, _, path, is_dir in entries] == [(track_dir, True)]
    assert entries[0][1] == sum(path.stat().st_size for path in files)
    # The lossless rung costs about what the file does.
    source_size = (tmp_path / "noise.flac").stat().st_size
    lossless_size = sum(path.stat().st_size for path in (track_dir / "lossless").iterdir())
    assert source_size * 0.98 <= lossless_size <= source_size * 1.05

    # A sweep keeps an entry whose track and file are still there...
    fingerprint = tracks_routes.source_fingerprint(tmp_path / "noise.flac")
    monkeypatch.setattr(scm, "_valid_identities", lambda: {(track_id, fingerprint)})
    assert scm.sweep_stream_caches()["removed_hls_dirs"] == 0
    assert track_dir.exists()
    # ...and removes it, lossless rungs and all, when they are not.
    monkeypatch.setattr(scm, "_valid_identities", lambda: set())
    swept = scm.sweep_stream_caches()
    assert swept["removed_hls_dirs"] == 1
    assert not track_dir.exists()

    # Past the budget it is evicted like any other entry, and made again on
    # the next play.
    _master(client, track_id, token, quality="lossless", prefetch=1)
    assert track_dir.exists()
    monkeypatch.setattr(scm, "CACHE_BUDGET_BYTES", 0)
    evicted = scm._enforce_cache_budget()
    assert evicted["dirs"] == 1 and evicted["bytes"] >= lossless_size
    assert not track_dir.exists()
    monkeypatch.setattr(scm, "CACHE_BUDGET_BYTES", 10 * 1024**3)
    again = _master(client, track_id, token, quality="lossless", prefetch=1)
    assert again.status_code == 200 and _rungs(again.text) == ["lossless"]

