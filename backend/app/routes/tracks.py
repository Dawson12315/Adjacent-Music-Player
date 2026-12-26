from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timedelta, timezone
import hashlib
import logging
import mimetypes
import os
from email.utils import formatdate
import re
import subprocess
import threading
import time
import shutil

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload
import jwt
from uuid import uuid4

from app.config import settings
from app.db import get_db
from app.dependencies.auth import get_current_user, require_admin
from app.models.album_artwork import AlbumArtwork
from app.models.artist_artwork import ArtistArtwork
from app.models.listening_event import ListeningEvent
from app.models.playback_queue_item import PlaybackQueueItem
from app.models.playback_session import PlaybackSession
from app.models.playlist_track import PlaylistTrack
from app.models.track import Track
from app.models.track_artist import TrackArtist
from app.models.track_cooccurrence import TrackCooccurrence
from app.models.track_genre import GENRES_SET_BY_ADMIN, TrackGenre
from app.models.track_lyrics import TrackLyrics
from app.models.music_similarity import TrackSimilarity
from app.models.track_user_stats import TrackUserStats
from app.models.user import User
from app.schemas.track import TrackResponse
from app.schemas.track_edit import TrackUpdate
from app.services.auth import get_user_by_id
from app.services.sessions import live_session
from app.services.stream_cache_maintenance import clear_stream_caches
from app.services.track_responses import (
    album_artwork_keys,
    build_single_track_response,
    build_track_payloads,
    build_track_response_from_maps,
    build_track_responses,
    resolve_album_artwork,
    track_load_options,
)
from app.services.metadata_normalizer import normalize_genre_list
from app.services.recommendations.rec_cache import invalidate_library_caches
from app.services.musicbrainz import find_recording_mbid
from app.utils.artist_normalization import normalize_artist_name
from app.utils.files import converted_extension

logger = logging.getLogger(__name__)

router = APIRouter()

# One hour covers any single listening session for a track; tokens ride in URLs
# (an HLS constraint), so a leaked URL should go stale quickly.
STREAM_TOKEN_EXPIRE_SECONDS = 60 * 60

MAX_TRACKS_BY_IDS = 500

# Ceiling for the legacy no-limit flat listing. Far above any realistic library,
# it exists to bound the worst-case response, not to paginate: clients that can
# paginate should pass `limit`.
# The unpaged list is legacy: the web and the phone both page. A client that
# still asks for everything gets this many rows, not a 16 MB answer.
MAX_UNPAGED_TRACKS = 5_000

MOBILE_STREAM_PROFILES = {
    "mp3_128": {
        "label": "MP3 128",
        "extension": ".mp3",
        "media_type": "audio/mpeg",
        "cache_version": "v2",
        "ffmpeg_args": [
            "-map", "0:a:0",
            "-vn",
            "-sn",
            "-dn",
            "-map_metadata", "-1",
            "-ar", "44100",
            "-ac", "2",
            "-codec:a", "libmp3lame",
            "-b:a", "128k",
            "-compression_level", "0",
            "-id3v2_version", "3",
            "-write_xing", "1",
            "-f", "mp3",
        ],
    },
    "aac_128": {
        "label": "AAC 128",
        "extension": ".m4a",
        "media_type": "audio/mp4",
        "cache_version": "v1",
        "ffmpeg_args": [
            "-map", "0:a:0",
            "-vn",
            "-sn",
            "-dn",
            "-map_metadata", "-1",
            "-af", "aresample=async=1000:min_hard_comp=0.100:first_pts=0",
            "-ar", "44100",
            "-ac", "2",
            "-codec:a", "aac",
            "-b:a", "128k",
            "-movflags", "+faststart",
            "-f", "mp4",
        ],
    },
    # The smallest rung of the HLS ladder, for a link that cannot carry the
    # others. Not a listening preference anybody is offered: it exists so a
    # song still plays on one bar of signal, where the alternative is silence.
    "aac_64": {
        "label": "AAC 64",
        "extension": ".m4a",
        "media_type": "audio/mp4",
        "cache_version": "v1",
        "ffmpeg_args": [
            "-map", "0:a:0",
            "-vn",
            "-sn",
            "-dn",
            "-map_metadata", "-1",
            "-af", "aresample=async=1000:min_hard_comp=0.100:first_pts=0",
            "-ar", "44100",
            "-ac", "2",
            "-codec:a", "aac",
            "-b:a", "64k",
            "-movflags", "+faststart",
            "-f", "mp4",
        ],
    },
    "mp3_320": {
        "label": "MP3 320",
        "extension": ".mp3",
        "media_type": "audio/mpeg",
        "cache_version": "v7",
        "ffmpeg_args": [
            "-map", "0:a:0",
            "-vn",
            "-sn",
            "-dn",
            "-map_metadata", "-1",
            "-ar", "44100",
            "-ac", "2",
            "-codec:a", "libmp3lame",
            "-b:a", "320k",
            "-compression_level", "0",
            "-id3v2_version", "3",
            "-write_xing", "0",
            "-fflags", "+bitexact",
            "-f", "mp3",
        ],
    },
    "aac_256": {
        "label": "AAC 256",
        "extension": ".m4a",
        "media_type": "audio/mp4",
        "cache_version": "v2",
        "ffmpeg_args": [
            "-map", "0:a:0",
            "-vn",
            "-sn",
            "-dn",
            "-af", "aresample=async=1:first_pts=0",
            "-ar", "44100",
            "-ac", "2",
            "-codec:a", "aac",
            "-b:a", "256k",
            "-movflags", "+faststart",
        ],
    },
    "aac_320": {
        "label": "AAC 320",
        "extension": ".m4a",
        "media_type": "audio/mp4",
        "cache_version": "v2",
        "ffmpeg_args": [
            "-map", "0:a:0",
            "-vn",
            "-sn",
            "-dn",
            "-map_metadata", "-1",
            "-af", "aresample=async=1000:min_hard_comp=0.100:first_pts=0",
            "-ar", "44100",
            "-ac", "2",
            "-codec:a", "aac",
            "-b:a", "320k",
            "-movflags", "+faststart",
            "-f", "mp4",
        ],
    },
    "original": {
        "label": "Original",
        "passthrough": True,
    },
}


# Mobile stream cache locking
# Content types the players actually accept. `mimetypes.guess_type` answers
# `audio/mp4a-latm` for .m4a and `audio/x-flac` for .flac, and AVFoundation —
# iOS and Safari — refuses both outright; the stream URLs carry no extension,
# so the header is all a player has to go on.
MEDIA_TYPES_BY_EXTENSION = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
    ".wave": "audio/wav",
    ".aif": "audio/aiff",
    ".aiff": "audio/aiff",
    ".wma": "audio/x-ms-wma",
}


# Converted sources
# What "the file itself" is for a file no player takes (see
# utils/files.CONVERTED_AUDIO_EXTENSIONS). An AIFF, or a lossless WMA, is
# handed over as a FLAC of the same samples; any other WMA as the best AAC
# the server makes, which is the very file a phone asking for that quality
# gets, so the two share one cache entry.
#
# The FLAC profile is kept out of MOBILE_STREAM_PROFILES on purpose: it is
# not a quality a client can ask for. It is made once, the first time the
# song is played at Original or in the web player, and kept in the mobile
# cache under the source's identity like every other conversion.
SOURCE_FLAC_QUALITY = "source_flac"
SOURCE_FLAC_PROFILE = {
    "label": "Original (as FLAC)",
    "extension": ".flac",
    "media_type": "audio/flac",
    "cache_version": "v1",
    "ffmpeg_args": [
        "-map", "0:a:0",
        "-vn",
        "-sn",
        "-dn",
        "-map_metadata", "-1",
        "-codec:a", "flac",
    ],
}
SOURCE_LOSSY_QUALITY = "aac_320"


def source_conversion_for(file_path: Path, stream_ext: str | None = None) -> tuple[str, dict] | None:
    """The conversion a file no player takes is handed over as: the name it
    is cached under and its profile. None for a file handed over as it is."""
    converted = converted_extension(file_path, stream_ext)
    if converted == "flac":
        return SOURCE_FLAC_QUALITY, SOURCE_FLAC_PROFILE
    if converted == "m4a":
        return SOURCE_LOSSY_QUALITY, MOBILE_STREAM_PROFILES[SOURCE_LOSSY_QUALITY]
    return None


def media_type_for(file_path: Path) -> str:
    known = MEDIA_TYPES_BY_EXTENSION.get(file_path.suffix.lower())
    if known:
        return known

    guessed, _ = mimetypes.guess_type(str(file_path))
    return guessed or "application/octet-stream"


MOBILE_CACHE_LOCKS: dict[str, threading.Lock] = {}
MOBILE_CACHE_LOCKS_GUARD = threading.Lock()
MOBILE_CACHE_LOCKS_MAX = 512

# ffmpeg is CPU-bound; without a global cap one client asking for many tracks
# spawns one transcode per request and starves the host. Threads queue here.
TRANSCODE_CONCURRENCY = 2
TRANSCODE_SEMAPHORE = threading.BoundedSemaphore(TRANSCODE_CONCURRENCY)
# One more slot, reserved for the track a device is playing *right now*. The
# shared pool used to be first come first served: a phone that started a
# track asked, two seconds later, for the next track's cache warm-up, and the
# playing track's build then shared the CPU with it — and the variant switch
# the starving player tried found no slot at all and was refused. Foreground
# work takes this slot first and may still use the pool; warm-ups and
# background variants never touch it.
FOREGROUND_SEMAPHORE = threading.BoundedSemaphore(1)
# A wait longer than this is logged, so a slow host shows up in the log
# before it shows up as silence.
TRANSCODE_WAIT_LOG_SECONDS = 2.0

# Every streaming handler is a sync `def`, so it occupies one of the ~40 AnyIO
# worker threads for its whole lifetime. Blocking indefinitely on the
# semaphore therefore converts a CPU queue into a thread-pool outage that
# takes down *every* endpoint, login included. Waiting requests give up after
# this long and return 503 + Retry-After, which players retry natively.
TRANSCODE_WAIT_TIMEOUT_SECONDS = 10

# A single song should transcode in seconds; a hung ffmpeg otherwise holds a
# semaphore slot forever, permanently halving transcode capacity. The flat
# figure is the floor: a slow host building a long track at around realtime
# needs longer, and killing it mid-play deleted the cache under the listener.
FFMPEG_TIMEOUT_SECONDS = 180


# Builds for a track a device is playing right now, in flight. A warm-up that
# runs beside one keeps to a single thread; a warm-up alone on the box may use
# every core, so the next track is ready sooner and nothing is being starved.
_FOREGROUND_BUILDS = 0
_FOREGROUND_BUILDS_GUARD = threading.Lock()


def foreground_build_active() -> bool:
    with _FOREGROUND_BUILDS_GUARD:
        return _FOREGROUND_BUILDS > 0


def ffmpeg_thread_args(foreground: bool) -> list[str]:
    """How many threads a build may use: all of them for the playing track,
    and for background work when no playing track's build is in flight."""
    if foreground or not foreground_build_active():
        return []
    return ["-threads", "1"]


def ffmpeg_command_prefix(foreground: bool) -> list[str]:
    """Background work yields the CPU to the track being played.

    A slot keeps the queue honest, but two ffmpeg processes still share the
    cores: a cache warm-up beside a playing track's build halved the build's
    speed on a small host, which is how a track ran out of segments at 28
    seconds. Background jobs run niced and on one thread; the foreground build
    keeps the rest.
    """
    if foreground:
        return []
    return ["nice", "-n", "15"] if shutil.which("nice") else []


def ffmpeg_timeout_for(duration_seconds: float | None) -> int:
    """Twice the track's length plus a minute, never below the floor."""
    try:
        duration = float(duration_seconds or 0)
    except (TypeError, ValueError):
        duration = 0.0
    return max(FFMPEG_TIMEOUT_SECONDS, int(duration * 2) + 60)

# Background pre-build threads are fire-and-forget, so repeated requests for
# the same not-yet-cached variant used to stack one thread per request, all
# queuing on the same semaphore. Membership here means "already being built".
_INFLIGHT_BUILDS: set[str] = set()
_INFLIGHT_GUARD = threading.Lock()


@contextmanager
def transcode_slot(context: str, *, foreground: bool = False):
    """Hold one transcode slot, or give up rather than pin a worker thread.

    `foreground` is work for the track a device is playing now: it takes the
    reserved slot when that is free, and otherwise queues for the shared pool
    like everything else. Background work (a cache warm-up for the next
    track, the other HLS quality) uses the pool only, so it can never be the
    reason the playing track has no CPU.
    """
    from app.services.stream_cache_maintenance import has_room_for_transcode

    # The caches share a volume with the database; filling it takes the whole
    # app down, so stop transcoding before that happens. Playback of already
    # cached or passthrough audio is unaffected.
    if not has_room_for_transcode():
        logger.error("Refusing %s: data volume is nearly full", context)
        raise HTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail="The server is out of disk space for audio conversion.",
        )

    started = time.monotonic()
    held = None
    if foreground and FOREGROUND_SEMAPHORE.acquire(blocking=False):
        held = FOREGROUND_SEMAPHORE
    elif TRANSCODE_SEMAPHORE.acquire(timeout=TRANSCODE_WAIT_TIMEOUT_SECONDS):
        held = TRANSCODE_SEMAPHORE
    elif foreground and FOREGROUND_SEMAPHORE.acquire(timeout=TRANSCODE_WAIT_TIMEOUT_SECONDS):
        # The pool stayed full for the whole wait; the reserved slot may have
        # come free in the meantime.
        held = FOREGROUND_SEMAPHORE

    if held is None:
        logger.warning("Transcode queue full; refusing %s", context)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The server is busy preparing audio. Try again in a moment.",
            headers={"Retry-After": "5"},
        )

    waited = time.monotonic() - started
    if waited >= TRANSCODE_WAIT_LOG_SECONDS:
        logger.info("Transcode slot for %s took %.1fs to come free", context, waited)

    global _FOREGROUND_BUILDS
    if foreground:
        with _FOREGROUND_BUILDS_GUARD:
            _FOREGROUND_BUILDS += 1
    try:
        yield
    finally:
        if foreground:
            with _FOREGROUND_BUILDS_GUARD:
                _FOREGROUND_BUILDS -= 1
        held.release()


@contextmanager
def inflight_build(key: str):
    """Yield True when this caller owns the build, False if one is running."""
    with _INFLIGHT_GUARD:
        if key in _INFLIGHT_BUILDS:
            yield False
            return

        _INFLIGHT_BUILDS.add(key)

    try:
        yield True
    finally:
        with _INFLIGHT_GUARD:
            _INFLIGHT_BUILDS.discard(key)

# HLS streaming constants
HLS_SEGMENT_DURATION_SECONDS = 4
# ffmpeg appends this when an event-style playlist is finished.
HLS_END_TAG = "#EXT-X-ENDLIST"
# Segments that must exist before a growing playlist is handed to a player.
# Two, and served at once. A longer lead was tried for slow hosts and made
# things worse: the first playlist request then blocked for the better part of
# twenty seconds, which a cold AVPlayer answers by abandoning the start offset
# and sitting at the live edge. The lead is the player's to build, from zero.
HLS_MIN_SEGMENTS_TO_START = 2
# How long a playlist request may wait for the whole build, counted from the
# moment the build started, once the lead exists. A fast host finishes a song in a second or two; handing that
# player a complete playlist from its first fetch is the one shape AVPlayer
# never gets wrong (see HLS_REVEAL_SEGMENTS_PER_SECOND). A slow host runs
# past this and gets the growing playlist as before.
HLS_HOLD_FOR_COMPLETE_SECONDS = 1.5
# How fast a growing playlist is allowed to grow, in segments per second,
# counted from the first time a client was handed a partial one.
#
# AVPlayer keeps a live-stream window for a playlist with no end tag, and a
# reload that reveals a large batch of new segments at once breaks that
# window: the seekable range collapses to the end and every later seek
# lands there or ends the item. Measured on this machine: twelve new
# segments per reload were fine, twenty broke it, with or without the end
# tag. A fast host writes a whole song between two reloads, so what it has
# built is revealed at this pace instead — eight segments (32 s of audio)
# per four-second reload, twice what the player can consume.
HLS_REVEAL_SEGMENTS_PER_SECOND = 2.0
# How long the first request waits for those segments before giving up.
HLS_START_WAIT_SECONDS = 30

# Builds in progress, keyed like the cache lock: the request that started a
# build and the requests that arrive during it all wait on the same event.
_HLS_BUILDS: dict[str, "threading.Event"] = {}
_HLS_BUILDS_GUARD = threading.Lock()
# When each build started, for the lead rule above.
_HLS_BUILD_STARTED: dict[str, float] = {}
HLS_CACHE_ROOT = Path("data/hls_cache")
# Matches ffmpeg's -hls_segment_filename output plus the playlist itself.
HLS_SEGMENT_NAME_PATTERN = re.compile(r"segment_\d{5}\.ts|index\.m3u8")
# The same for a fragmented-MP4 rung (see the lossless ladder below): its
# segments, and the one init file that describes them all.
HLS_FMP4_INIT_NAME = "init.mp4"
HLS_FMP4_SEGMENT_NAME_PATTERN = re.compile(r"segment_\d{5}\.m4s|" + re.escape(HLS_FMP4_INIT_NAME))
HLS_STARTUP_QUALITY = "aac_320"
HLS_DEFAULT_QUALITY = "aac_320"

# The advertised ABR ladder.
#
# ffmpeg's native `aac` encoder saturates around 224 kbps for 44.1 kHz stereo —
# measured on deliberately incompressible input, `-b:a 256k` and `-b:a 320k`
# both land at ~221 kbps — and the runtime image has no libfdk_aac to do
# better. So `aac_256` and `aac_320` were two rungs carrying the same bytes:
# the player could "adapt" between identical streams, and every track paid for
# two transcodes and two cache entries to make that possible. Only aac_320 is
# advertised now.
#
# BANDWIDTH is what a player budgets against, so these are measured off real
# segments rather than copied from the bitrate we ask ffmpeg for. Both numbers
# sit above the audio bitrate because MPEG-TS packetisation adds roughly 10%:
# aac_320 audio lands at ~223 kbps and its segments at ~244, aac_128 at ~130
# and ~142, aac_64 at ~65 and ~71. The old list declared 320000 for the top
# rung, which made players on a ~250 kbps link step down to a variant that
# was not actually smaller.
#
# The two upper rungs then carry about a third of headroom on top of what
# they measure (244 and 142). A player climbs to a rung when it sees the
# link carry what the rung declares, and declared at the bare measurement it
# climbed on links only just fast enough: at 400 kbit/s it started on the
# middle rung, went straight to the top, fetched the seconds it already had
# again at the higher quality, and ran dry eight seconds into the song. With
# the headroom it climbs when there is room to, and every song change and
# every song at 400 and at 250 kbit/s played through in the same test. The
# bottom rung has nothing below it to protect and is declared as measured.
#
# Best first. The order is the ladder: a request for a quality is offered
# that rung and the ones below it, never one above (see hls_ladder_for).
#
# The bottom rung is there for one reason. AVPlayer gives a four-second
# segment about four seconds to arrive, and one that takes longer is thrown
# away and asked for again from its first byte, for ever: measured through a
# throttled link, a song with only the top rung never started at 250 kbit/s,
# and one with the top two never started at 150. A link has to carry some
# rung faster than it plays or nothing plays at all, so the ladder has to
# reach down to where thin links are.
HLS_QUALITY_VARIANTS = [
    {"quality": "aac_320", "bandwidth": 320000, "name": "AAC High", "codecs": "mp4a.40.2"},
    {"quality": "aac_128", "bandwidth": 190000, "name": "AAC 128", "codecs": "mp4a.40.2"},
    {"quality": "aac_64", "bandwidth": 76000, "name": "AAC Low", "codecs": "mp4a.40.2"},
]
HLS_LADDER = [variant["quality"] for variant in HLS_QUALITY_VARIANTS]
# How long a master playlist may wait, past the moment its own rung is
# ready, for the rest of the ladder to finish building. Only spent when the
# host is quick enough to have finished the first rung already: a host that
# converts a whole song in a second does the other two in the next, and a
# player handed all three from the first play can step down by itself. A
# slow host is not made to wait; it lists the rest from the second play on.
HLS_LADDER_HOLD_SECONDS = 1.0

# What an HLS request is allowed to *name*, which is broader than what we
# advertise: app builds already in the field ask for `aac_256` by name, and
# rejecting them would turn a cosmetic ladder change into silence on someone
# else's phone. It still resolves to a real profile — the same one aac_320
# uses in all but name.
HLS_ACCEPTED_QUALITIES = {variant["quality"] for variant in HLS_QUALITY_VARIANTS} | {
    "aac_256",
}

# Preferences an HLS ladder cannot express, mapped to the rung that comes
# closest. MP3 320 is a container choice rather than a quality one — it exists
# for car stereos that will not read AAC — so it maps to the top rung, not to
# Data Saver.
HLS_QUALITY_SUBSTITUTIONS = {
    "mp3_128": "aac_128",
    "mp3_320": "aac_320",
}

# The lossless ladder.
#
# An iPhone cannot play a FLAC as it arrives: asked for the original, it
# fetched the whole file (thirty megabytes, more for a high-resolution one)
# before the first note. The same FLAC cut into HLS segments starts at once,
# and nothing is re-encoded: the frames are copied into fragmented MP4, the
# one container Apple's players take FLAC in, and what comes out the far end
# decodes to the samples that went in.
#
# It is a ladder of its own, asked for by name (`quality=lossless`) and only
# for a track whose file is FLAC. The rungs under the lossless one are the
# AAC rungs again, in fragmented MP4 this time. A player moves between rungs
# of one container cleanly; from fragmented MP4 to the MPEG-TS rungs above
# it does not, because the two start their clocks in different places (a TS
# rung's first sample sits at 1.4 s) and a song began a second and a half
# in. So the existing rungs are left exactly as they are, for the clients
# that have them, and this ladder brings its own.
#
# The lossless rung is built before a master playlist is written and is
# listed in it, with one exception: a master whose starting rung is an AAC
# one that is still being built lists nothing above that rung, the lossless
# one included (see hls_rung_served_whole). The next request lists it.
HLS_LOSSLESS_QUALITY = "lossless"
# The fragmented-MP4 twin of each MPEG-TS rung: the same encoder settings,
# under a name of its own because it is a different set of files in the
# cache.
HLS_FMP4_TWINS = {
    "aac_320": "aac_320_mp4",
    "aac_128": "aac_128_mp4",
    "aac_64": "aac_64_mp4",
    # The retired name, where a client uses it for a start: the top AAC rung.
    "aac_256": "aac_320_mp4",
}
# Renditions that exist only as HLS, in fragmented MP4. Kept apart from
# MOBILE_STREAM_PROFILES on purpose: nothing here is a file a client can ask
# /mobile-stream for.
HLS_FMP4_PROFILES = {
    HLS_LOSSLESS_QUALITY: {
        "label": "Lossless",
        "cache_version": "v1",
        "ffmpeg_args": [
            "-map", "0:a:0",
            # A FLAC's cover art is a video stream to ffmpeg.
            "-vn",
            "-sn",
            "-dn",
            "-map_metadata", "-1",
            "-codec:a", "copy",
            # ffmpeg before 6.0 called FLAC in MP4 experimental and refused
            # it without this. The image's ffmpeg (Debian trixie, 7.1) does
            # not need it and is not changed by it; a server run from source
            # on an older system does.
            "-strict", "experimental",
        ],
    },
    **{
        twin: {
            "label": f'{MOBILE_STREAM_PROFILES[quality]["label"]} (fMP4)',
            "cache_version": "v1",
            "ffmpeg_args": MOBILE_STREAM_PROFILES[quality]["ffmpeg_args"],
        }
        for quality, twin in HLS_FMP4_TWINS.items()
        if quality != "aac_256"
    },
}
# What a fragmented-MP4 rung declares, where that is not what its MPEG-TS
# twin does.
#
# The top AAC rung needs more headroom here than the third it has above. A
# player starts a fragmented-MP4 stream about two seconds in, where it waits
# about four for MPEG-TS, so it has half as much in hand when it first
# climbs, and a climb fetches the opening seconds again at the higher rung.
# Declared at 320000, a song started on the middle rung stopped once, about
# four seconds in, on every play at 350, 400 and 450 kbit/s; the MPEG-TS
# ladder played through at the same rates. Declared at 450000 (twice what
# the rung measures, 223 kbit/s) it played through at every rate tried from
# 350 to 1000, as it did at 420000. The middle and bottom rungs needed
# nothing: a start on the bottom rung played through at 200 and at 250.
HLS_FMP4_BANDWIDTHS = {
    "aac_320_mp4": 450000,
}
# Best first, like the ladder above. The lossless rung declares no bandwidth
# here: a FLAC's bit rate is the music's own (a quiet piano at 400 kbit/s, a
# dense 24-bit master at 4,000), so it is measured off each track's segments
# when its master playlist is written.
HLS_LOSSLESS_VARIANTS = [
    {"quality": HLS_LOSSLESS_QUALITY, "name": "Lossless", "codecs": "fLaC"},
    *(
        {
            **variant,
            "quality": HLS_FMP4_TWINS[variant["quality"]],
            "bandwidth": HLS_FMP4_BANDWIDTHS.get(HLS_FMP4_TWINS[variant["quality"]], variant["bandwidth"]),
        }
        for variant in HLS_QUALITY_VARIANTS
    ),
]
HLS_LOSSLESS_LADDER = [variant["quality"] for variant in HLS_LOSSLESS_VARIANTS]
# What the lossless rung declares over its measured peak. A copy has no
# encoder to overshoot; this covers the response headers and little else.
HLS_LOSSLESS_BANDWIDTH_HEADROOM = 1.1


def get_mobile_cache_lock(cache_key: str) -> threading.Lock:
    with MOBILE_CACHE_LOCKS_GUARD:
        lock = MOBILE_CACHE_LOCKS.get(cache_key)

        if lock is None:
            # One lock per (track, quality) accumulates forever on a large
            # library; drop idle ones once the table gets big.
            if len(MOBILE_CACHE_LOCKS) >= MOBILE_CACHE_LOCKS_MAX:
                for key in [k for k, v in MOBILE_CACHE_LOCKS.items() if not v.locked()]:
                    del MOBILE_CACHE_LOCKS[key]

            lock = threading.Lock()
            MOBILE_CACHE_LOCKS[cache_key] = lock

        return lock


def source_fingerprint(file_path: Path) -> str:
    """Identity of the *audio content* a cache entry was made from.

    Cache entries used to be keyed by track id alone and validated by mtime
    comparison. Track ids are reassigned by purge + rescan, and library files
    are usually older than the cache — so a stale entry for old track N would
    pass validation and play the wrong song for new track N. Binding entries
    to (path, mtime, size) makes that structurally impossible: different
    audio always means a different cache name.
    """
    stat = file_path.stat()
    raw = f"{file_path}:{stat.st_mtime_ns}:{stat.st_size}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def hls_profile_for(quality: str) -> dict | None:
    """The profile behind an HLS quality: one that exists only as HLS, or a
    mobile one."""
    return HLS_FMP4_PROFILES.get(quality) or MOBILE_STREAM_PROFILES.get(quality)


def hls_is_fmp4(quality: str) -> bool:
    """Whether this quality's segments are fragmented MP4 (the lossless
    ladder) and not MPEG-TS (everything else)."""
    return quality in HLS_FMP4_PROFILES


def source_is_flac(file_path: Path) -> bool:
    """Whether the file is FLAC: by its name, and by how it begins.

    The name alone is not enough. A file called .flac that holds something
    else would be copied into the stream as whatever it is and announced as
    FLAC, and the player would fail on it. A FLAC stream opens with `fLaC`;
    some taggers put an ID3 tag in front of that, which is stepped over.
    """
    if file_path.suffix.lower() != ".flac":
        return False

    try:
        with file_path.open("rb") as source:
            head = source.read(10)
            if len(head) == 10 and head[:3] == b"ID3":
                # The tag's length, four bytes of seven bits each, plus its
                # ten-byte header and a ten-byte footer when it has one.
                size = (
                    (head[6] & 0x7F) << 21
                    | (head[7] & 0x7F) << 14
                    | (head[8] & 0x7F) << 7
                    | (head[9] & 0x7F)
                )
                source.seek(10 + size + (10 if head[5] & 0x10 else 0))
                head = source.read(4)
            return head[:4] == b"fLaC"
    except OSError:
        return False


def require_flac_source(file_path: Path) -> None:
    if not source_is_flac(file_path):
        raise HTTPException(
            status_code=400,
            detail="Lossless streaming is only available for FLAC files",
        )


def require_lossless_source(file_path: Path, stream_ext: str | None = None) -> None:
    """A lossless stream can be made of this file: it is a FLAC, or it is
    handed over as one (an AIFF, a lossless WMA). Nothing is converted here;
    the build does that (see ensure_hls_stream_cache)."""
    conversion = source_conversion_for(file_path, stream_ext)
    if conversion is not None and conversion[0] == SOURCE_FLAC_QUALITY:
        return
    require_flac_source(file_path)


# HLS cache path helper
def get_hls_cache_paths(track_id: int, quality: str, fingerprint: str):
    track_dir = HLS_CACHE_ROOT / f"track_{track_id}_{fingerprint}" / quality
    playlist_path = track_dir / "index.m3u8"
    segment_pattern = track_dir / ("segment_%05d.m4s" if hls_is_fmp4(quality) else "segment_%05d.ts")

    return {
        "track_dir": track_dir,
        "playlist_path": playlist_path,
        "segment_pattern": segment_pattern,
    }


def get_hls_ffmpeg_args(profile: dict) -> list[str]:
    args = list(profile.get("ffmpeg_args", []))
    cleaned_args = []
    index = 0

    while index < len(args):
        current_arg = args[index]

        if current_arg == "-f" and index + 1 < len(args):
            index += 2
            continue

        if current_arg == "-movflags" and index + 1 < len(args):
            index += 2
            continue

        if current_arg in {"-id3v2_version", "-write_xing"} and index + 1 < len(args):
            index += 2
            continue

        cleaned_args.append(current_arg)
        index += 1

    return cleaned_args


def _touch_cache_entry(file_path: Path) -> None:
    """Bump the mtime of a cache file (never a library file) once an hour."""
    try:
        resolved = file_path.resolve()
        cache_root = Path("data").resolve()
        if cache_root not in resolved.parents:
            return
        now = time.time()
        if now - resolved.stat().st_mtime > 3600:
            os.utime(resolved, (now, now))
    except OSError:
        pass


def iter_file_range(file_path: Path, start: int, end: int, chunk_size: int = 256 * 1024):
    with file_path.open("rb") as file:
        file.seek(start)
        remaining = end - start + 1

        while remaining > 0:
            chunk = file.read(min(chunk_size, remaining))

            if not chunk:
                break

            remaining -= len(chunk)
            yield chunk


def range_file_response(
    request: Request,
    file_path: Path,
    media_type: str,
    filename: str,
    cache_seconds: int = 86400,
):
    stat = file_path.stat()
    file_size = stat.st_size
    range_header = request.headers.get("range")

    # Mark the entry as used. Eviction orders by this, not by atime, which
    # Docker volumes and NAS exports leave frozen under noatime.
    _touch_cache_entry(file_path)

    # A validator, so a client that cached half of one rendition cannot splice
    # bytes from another after the source was re-tagged: the fingerprint is
    # in the cache file's name, so size + mtime is the whole identity here.
    etag = f'"{stat.st_size:x}-{stat.st_mtime_ns:x}"'
    last_modified = formatdate(stat.st_mtime, usegmt=True)

    base_headers = {
        "Accept-Ranges": "bytes",
        # `private`: these responses are unlocked by a bearer token, and a
        # shared cache on the path (a proxy with caching on, a carrier proxy
        # over plain http) must not hand them to the next client.
        "Cache-Control": f"private, max-age={cache_seconds}, no-transform",
        "Vary": "X-Stream-Token",
        "Content-Disposition": f'inline; filename="{filename}"',
        "ETag": etag,
        "Last-Modified": last_modified,
    }

    # If-Range: a range is only meaningful against the representation the
    # client already holds; otherwise send the whole file (RFC 9110 §13.1.5).
    if_range = request.headers.get("if-range")
    if range_header and if_range and if_range.strip() not in (etag, last_modified):
        range_header = None

    # Multiple ranges are allowed to be ignored (RFC 9110 §14.2); a single
    # 200 with the whole file is what every player copes with.
    if range_header and "," in range_header:
        range_header = None

    if not range_header:
        headers = {
            **base_headers,
            "Content-Length": str(file_size),
        }

        return StreamingResponse(
            iter_file_range(file_path, 0, file_size - 1),
            media_type=media_type,
            headers=headers,
            status_code=200,
        )

    if not range_header.startswith("bytes="):
        raise HTTPException(status_code=416, detail="Invalid range header")

    range_value = range_header.replace("bytes=", "", 1).strip()
    start_text, _, end_text = range_value.partition("-")

    try:
        if start_text:
            start = int(start_text)
            # An end past the file is satisfiable and means "to the end"
            # (RFC 9110 §14.1.2); some players probe with a huge one.
            end = min(int(end_text), file_size - 1) if end_text else file_size - 1
        else:
            suffix_length = int(end_text)
            start = max(file_size - suffix_length, 0)
            end = file_size - 1
    except ValueError:
        raise HTTPException(status_code=416, detail="Invalid range header")

    if start < 0 or start >= file_size or start > end:
        return StreamingResponse(
            iter(()),
            status_code=416,
            headers={
                **base_headers,
                "Content-Range": f"bytes */{file_size}",
            },
        )

    content_length = end - start + 1
    headers = {
        **base_headers,
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Content-Length": str(content_length),
    }

    return StreamingResponse(
        iter_file_range(file_path, start, end),
        media_type=media_type,
        headers=headers,
        status_code=206,
    )



# Helper: ensure mobile stream cache
def ensure_mobile_stream_cache(
    track: Track,
    file_path: Path,
    profile: dict,
    quality: str,
    foreground: bool = True,
) -> Path:
    cache_dir = Path("data/mobile_cache")
    cache_dir.mkdir(parents=True, exist_ok=True)

    output_extension = profile["extension"]
    cache_version = profile.get("cache_version", "v1")
    fingerprint = source_fingerprint(file_path)
    cache_basename = f"track_{track.id}_{fingerprint}_{quality}_{cache_version}"
    cached_file_path = cache_dir / f"{cache_basename}{output_extension}"
    temp_file_path = cache_dir / f"{cache_basename}_{uuid4().hex}.tmp{output_extension}"

    # The fingerprint in the name carries source identity (path+mtime+size),
    # so existence is validity — no mtime comparison to get wrong.
    def is_cache_valid() -> bool:
        return cached_file_path.exists() and cached_file_path.stat().st_size > 0

    if is_cache_valid():
        return cached_file_path

    cache_key = f"{track.id}:{quality}:{cache_version}"
    cache_lock = get_mobile_cache_lock(cache_key)

    with cache_lock:
        if is_cache_valid():
            return cached_file_path

        # Partials from earlier runs, each named with its own uuid: a restart
        # mid-transcode left them behind for ever, and the sweeper counted
        # them as valid entries because their identity was current.
        for stale in cache_dir.glob(f"{cache_basename}_*.tmp*"):
            try:
                stale.unlink()
            except OSError:
                pass

        ffmpeg_command = [
            "ffmpeg",
            "-y",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(file_path),
            *profile["ffmpeg_args"],
            str(temp_file_path),
        ]

        logger.info("Transcoding track %s (%s) for mobile cache", track.id, quality)

        with transcode_slot(f"mobile transcode of track {track.id} ({quality})", foreground=foreground):
            try:
                result = subprocess.run(
                    ffmpeg_command_prefix(foreground) + ffmpeg_command + ffmpeg_thread_args(foreground),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=ffmpeg_timeout_for(getattr(track, "duration_seconds", None)),
                )
            except subprocess.TimeoutExpired:
                if temp_file_path.exists():
                    temp_file_path.unlink()

                logger.error(
                    "ffmpeg timed out transcoding track %s (%s)", track.id, quality
                )
                raise HTTPException(
                    status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                    detail="Audio conversion timed out.",
                )

        if result.returncode != 0:
            if temp_file_path.exists():
                temp_file_path.unlink()

            # ffmpeg stderr contains absolute library paths; log it, don't return it.
            logger.error(
                "Mobile transcode failed for track %s (%s): %s",
                track.id,
                quality,
                result.stderr.strip(),
            )
            raise HTTPException(
                status_code=500,
                detail="Failed to create mobile stream",
            )

        if temp_file_path.exists():
            temp_file_path.replace(cached_file_path)
        elif not cached_file_path.exists():
            raise HTTPException(
                status_code=500,
                detail="Mobile stream cache file was not created",
            )

    from app.services.stream_cache_maintenance import schedule_budget_check

    schedule_budget_check()

    return cached_file_path


def playable_source(track: Track, file_path: Path, foreground: bool = True) -> tuple[Path, str]:
    """The file to hand a client that asks for the song itself, and its
    content type: the library's file, or the copy of one no player takes,
    converted now if this is the first time it is asked for."""
    conversion = source_conversion_for(file_path, getattr(track, "stream_ext", None))
    if conversion is None:
        return file_path, media_type_for(file_path)

    quality, profile = conversion
    converted = ensure_mobile_stream_cache(
        track=track,
        file_path=file_path,
        profile=profile,
        quality=quality,
        foreground=foreground,
    )
    return converted, profile["media_type"]


def lossless_source(track: Track, file_path: Path, foreground: bool = True) -> Path:
    """The FLAC a lossless stream is cut from: the file itself, or the FLAC
    an AIFF or a lossless WMA is handed over as. 400 for anything else."""
    conversion = source_conversion_for(file_path, getattr(track, "stream_ext", None))
    if conversion is not None and conversion[0] == SOURCE_FLAC_QUALITY:
        return playable_source(track, file_path, foreground=foreground)[0]

    require_flac_source(file_path)
    return file_path


# HLS streaming cache helper
def _hls_segment_count(track_dir: Path) -> int:
    try:
        return sum(1 for entry in track_dir.iterdir() if entry.suffix in {".ts", ".m4s"})
    except OSError:
        return 0


def _hls_playlist_complete(playlist_path: Path) -> bool:
    try:
        return playlist_path.exists() and HLS_END_TAG in playlist_path.read_text()
    except OSError:
        return False


def _run_hls_build(
    track_id: int,
    quality: str,
    ffmpeg_command: list[str],
    track_dir: Path,
    playlist_path: Path,
    done: "threading.Event",
    cache_key: str,
    foreground: bool = True,
    timeout_seconds: int = FFMPEG_TIMEOUT_SECONDS,
):
    """The ffmpeg run, off the request thread.

    Holds a transcode slot for its whole duration, exactly as the blocking
    build did; what changed is that the first request no longer waits for it
    to finish. A failure or a timeout removes the directory, so the next poll
    for the playlist is a 404 and the player falls into its own recovery.
    """
    try:
        with transcode_slot(f"HLS build of track {track_id} ({quality})", foreground=foreground):
            with _HLS_BUILDS_GUARD:
                _HLS_BUILD_STARTED[cache_key] = time.monotonic()
            try:
                result = subprocess.run(
                    ffmpeg_command_prefix(foreground) + ffmpeg_command + ffmpeg_thread_args(foreground),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=timeout_seconds,
                )
            except subprocess.TimeoutExpired:
                shutil.rmtree(track_dir, ignore_errors=True)
                logger.error("ffmpeg timed out building HLS for track %s (%s)", track_id, quality)
                return

        if result.returncode != 0 or not _hls_playlist_complete(playlist_path):
            shutil.rmtree(track_dir, ignore_errors=True)
            # ffmpeg stderr contains absolute library paths; log it, don't return it.
            logger.error(
                "HLS generation failed for track %s (%s): %s",
                track_id,
                quality,
                (result.stderr or "").strip(),
            )
            return

        from app.services.stream_cache_maintenance import schedule_budget_check

        schedule_budget_check()
    except HTTPException as error:
        # No slot, or no disk: nothing was written.
        shutil.rmtree(track_dir, ignore_errors=True)
        logger.warning("HLS build of track %s (%s) refused: %s", track_id, quality, error.detail)
    except Exception:
        shutil.rmtree(track_dir, ignore_errors=True)
        logger.exception("HLS build of track %s (%s) crashed", track_id, quality)
    finally:
        with _HLS_BUILDS_GUARD:
            _HLS_BUILDS.pop(cache_key, None)
            _HLS_BUILD_STARTED.pop(cache_key, None)
        done.set()


def ensure_hls_stream_cache(
    track: Track,
    file_path: Path,
    profile: dict,
    quality: str,
    wait_for_completion: bool = False,
    foreground: bool = True,
):
    """The HLS playlist for this track and quality, building it if needed.

    The playlist is served while it grows. ffmpeg writes the first segment
    within a second of starting; the old code waited for the whole track to
    finish before answering, which on a NAS meant a minute or two of silence
    after pressing play and a 504 for anything over an hour. Now the playlist
    comes back as soon as a couple of segments exist, without an end tag, and
    the player re-polls it until ffmpeg appends one. `wait_for_completion` is
    for the explicit prepare endpoints.
    """
    if profile.get("passthrough"):
        raise HTTPException(
            status_code=400,
            detail="Original quality is not supported for HLS streaming",
        )

    cache_version = profile.get("cache_version", "v1")
    fingerprint = source_fingerprint(file_path)
    cache_key = f"hls:{track.id}:{fingerprint}:{quality}:{cache_version}"
    cache_lock = get_mobile_cache_lock(cache_key)

    paths = get_hls_cache_paths(track.id, quality, fingerprint)
    track_dir = paths["track_dir"]
    playlist_path = paths["playlist_path"]
    segment_pattern = paths["segment_pattern"]

    if _hls_playlist_complete(playlist_path):
        return playlist_path

    with cache_lock:
        if _hls_playlist_complete(playlist_path):
            return playlist_path

        with _HLS_BUILDS_GUARD:
            done = _HLS_BUILDS.get(cache_key)

        # No build is running, so what is on disk is final. A build that
        # finished between the look above and this one left a whole stream
        # behind, and deleting it as a partial pulled the segments out from
        # under whoever had just been handed the playlist. A lossless build
        # is over in a few hundredths of a second, which is what made that
        # gap wide enough to fall into.
        if done is None and _hls_playlist_complete(playlist_path):
            return playlist_path

        if done is None:
            # Whatever is there is a partial from an interrupted run.
            if track_dir.exists():
                shutil.rmtree(track_dir, ignore_errors=True)

            track_dir.mkdir(parents=True, exist_ok=True)

            # The lossless rung is a copy of a FLAC's own frames, so for an
            # AIFF it is cut from the FLAC the AIFF is handed over as. Every
            # other rung is encoded, and from the file itself.
            source_path = (
                lossless_source(track, file_path, foreground=foreground)
                if quality == HLS_LOSSLESS_QUALITY
                else file_path
            )

            ffmpeg_command = [
                "ffmpeg",
                "-y",
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(source_path),
                *get_hls_ffmpeg_args(profile),
                "-f",
                "hls",
                "-hls_time",
                str(HLS_SEGMENT_DURATION_SECONDS),
                # Event, not VOD: the playlist is appended to as segments land
                # and only gains its end tag when ffmpeg finishes.
                "-hls_playlist_type",
                "event",
                # Fragmented MP4 for the lossless ladder: segments, and one
                # init file beside the playlist that describes them.
                *(
                    ["-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", HLS_FMP4_INIT_NAME]
                    if hls_is_fmp4(quality)
                    else []
                ),
                "-hls_segment_filename",
                str(segment_pattern),
                str(playlist_path),
            ]

            logger.info("Generating HLS stream for track %s (%s)", track.id, quality)

            done = threading.Event()
            with _HLS_BUILDS_GUARD:
                _HLS_BUILDS[cache_key] = done

            timeout_seconds = ffmpeg_timeout_for(getattr(track, "duration_seconds", None))
            threading.Thread(
                target=_run_hls_build,
                args=(track.id, quality, ffmpeg_command, track_dir, playlist_path, done, cache_key),
                kwargs={"foreground": foreground, "timeout_seconds": timeout_seconds},
                name=f"hls-build-{track.id}-{quality}",
                daemon=True,
            ).start()

    if wait_for_completion:
        timeout_seconds = ffmpeg_timeout_for(getattr(track, "duration_seconds", None))
        done.wait(timeout=timeout_seconds + TRANSCODE_WAIT_TIMEOUT_SECONDS + 5)
        if not _hls_playlist_complete(playlist_path):
            raise HTTPException(status_code=500, detail="Failed to create HLS stream")
        return playlist_path

    # Enough to start: segments on disk, the playlist listing them, and a lead
    # the player can live on at the speed this host is building. Once the
    # lead exists the request still waits a moment for the whole build, so a
    # fast host answers with a complete playlist.
    started = time.monotonic()
    deadline = started + HLS_START_WAIT_SECONDS
    # From the build's start, not this request's: the master and the index
    # playlist are asked for in turn, and each waiting its own hold put two
    # holds between the press and the first note.
    with _HLS_BUILDS_GUARD:
        build_started = _HLS_BUILD_STARTED.get(cache_key, started)
    hold_until = build_started + HLS_HOLD_FOR_COMPLETE_SECONDS

    while time.monotonic() < deadline:
        if _hls_playlist_complete(playlist_path):
            return playlist_path

        if (
            playlist_path.exists()
            and _hls_segment_count(track_dir) >= HLS_MIN_SEGMENTS_TO_START
            and time.monotonic() >= hold_until
        ):
            return playlist_path

        if done.is_set():
            # Finished without a playlist: the build failed and cleaned up.
            raise HTTPException(status_code=500, detail="Failed to create HLS stream")

        done.wait(timeout=0.1)

    raise HTTPException(
        status_code=status.HTTP_504_GATEWAY_TIMEOUT,
        detail="Audio conversion is taking too long to start.",
    )


# When each (track, quality) build was first handed to a client as a partial
# playlist; the pace of what later requests may see counts from then.
_HLS_FIRST_PARTIAL_SERVE: dict[str, float] = {}
_HLS_FIRST_PARTIAL_GUARD = threading.Lock()


def hls_cache_key(track_id: int, fingerprint: str, quality: str, profile: dict) -> str:
    return f"hls:{track_id}:{fingerprint}:{quality}:{profile.get('cache_version', 'v1')}"


def hls_playlist_shown_in_part(cache_key: str) -> bool:
    """Whether a client has been handed part of this build's playlist and is
    still being shown the rest (see pace_hls_playlist). Asked before the
    playlist is paced for a request: the request that completes the reveal
    is one of those the answer is for."""
    with _HLS_FIRST_PARTIAL_GUARD:
        return cache_key in _HLS_FIRST_PARTIAL_SERVE


def trim_hls_playlist(playlist_text: str, allowed_segments: int) -> tuple[str, bool]:
    """The playlist cut to its first `allowed_segments` segments.

    Returns the text and whether it is still the complete playlist. A cut
    playlist loses its end tag, so the player keeps reloading until the rest
    has been revealed.
    """
    lines = playlist_text.splitlines()
    total = sum(1 for line in lines if line.strip() and not line.startswith("#"))
    if allowed_segments >= total:
        return playlist_text, HLS_END_TAG in playlist_text

    kept: list[str] = []
    segments = 0
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            if segments >= allowed_segments:
                break
            segments += 1
            kept.append(line)
            continue
        if stripped.startswith("#EXTINF") and segments >= allowed_segments:
            break
        if stripped == HLS_END_TAG:
            continue
        kept.append(line)
    return "\n".join(kept) + "\n", False


def pace_hls_playlist(cache_key: str, playlist_text: str, now: float | None = None) -> tuple[str, bool]:
    """What a client may see of a build right now.

    A complete playlist that no client has ever seen partial goes out whole.
    Once a partial has been served, later requests reveal segments at
    HLS_REVEAL_SEGMENTS_PER_SECOND from that moment, so the player's view
    grows the way a build at a sane speed would have grown it.
    """
    now = time.monotonic() if now is None else now
    complete = HLS_END_TAG in playlist_text
    with _HLS_FIRST_PARTIAL_GUARD:
        first = _HLS_FIRST_PARTIAL_SERVE.get(cache_key)
        if complete and first is None:
            return playlist_text, True
        if first is None:
            first = now
            _HLS_FIRST_PARTIAL_SERVE[cache_key] = first

    allowed = HLS_MIN_SEGMENTS_TO_START + int((now - first) * HLS_REVEAL_SEGMENTS_PER_SECOND)
    text, still_complete = trim_hls_playlist(playlist_text, allowed)
    if still_complete:
        with _HLS_FIRST_PARTIAL_GUARD:
            _HLS_FIRST_PARTIAL_SERVE.pop(cache_key, None)
    return text, still_complete


def hls_variant_listable(track_id: int, quality: str, fingerprint: str, requested_quality: str) -> bool:
    """The rung being started on always; any other only once its playlist is complete."""
    if quality == requested_quality:
        return True
    paths = get_hls_cache_paths(track_id, quality, fingerprint)
    return _hls_playlist_complete(paths["playlist_path"])


def hls_rung_served_whole(track_id: int, quality: str, fingerprint: str) -> bool:
    """Whether a client asking for this rung's playlist now would be handed
    all of it: the build is finished, and no client is still being shown it
    a few segments at a time (see pace_hls_playlist)."""
    paths = get_hls_cache_paths(track_id, quality, fingerprint)
    try:
        playlist_text = paths["playlist_path"].read_text()
    except OSError:
        return False

    if HLS_END_TAG not in playlist_text:
        return False

    cache_key = hls_cache_key(track_id, fingerprint, quality, hls_profile_for(quality) or {})
    with _HLS_FIRST_PARTIAL_GUARD:
        first = _HLS_FIRST_PARTIAL_SERVE.get(cache_key)

    if first is None:
        return True

    allowed = HLS_MIN_SEGMENTS_TO_START + int((time.monotonic() - first) * HLS_REVEAL_SEGMENTS_PER_SECOND)
    return trim_hls_playlist(playlist_text, allowed)[1]


def measure_hls_playlist(playlist_path: Path) -> tuple[int, int] | None:
    """The peak and the average bit rate of a finished playlist, in bits a
    second, off the segments on disk. None when there is nothing to measure.

    The peak is the HLS one: the busiest stretch of segments about as long
    as a segment is meant to be. A last segment a fraction of a second long
    is counted with the one before it, or the bytes of its header over
    almost no time would read as a rate no part of the song has.
    """
    try:
        lines = playlist_path.read_text().splitlines()
    except OSError:
        return None

    segments: list[tuple[float, int]] = []
    duration: float | None = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#EXTINF:"):
            try:
                duration = float(stripped[len("#EXTINF:"):].split(",")[0])
            except ValueError:
                duration = None
            continue
        if not stripped or stripped.startswith("#") or duration is None:
            continue
        try:
            size = (playlist_path.parent / Path(stripped).name).stat().st_size
        except OSError:
            return None
        segments.append((duration, size))
        duration = None

    total_seconds = sum(seconds for seconds, _ in segments)
    total_bytes = sum(size for _, size in segments)
    if total_seconds <= 0 or total_bytes <= 0:
        return None

    # Stretches at least half a segment long, each a run of whole segments.
    shortest = HLS_SEGMENT_DURATION_SECONDS / 2
    stretches: list[list[float]] = []
    for seconds, size in segments:
        if stretches and stretches[-1][0] < shortest:
            stretches[-1][0] += seconds
            stretches[-1][1] += size
        else:
            stretches.append([seconds, size])
    if len(stretches) > 1 and stretches[-1][0] < shortest:
        seconds, size = stretches.pop()
        stretches[-1][0] += seconds
        stretches[-1][1] += size

    peak = max(size * 8 / seconds for seconds, size in stretches if seconds > 0)
    return round(peak), round(total_bytes * 8 / total_seconds)


def lossless_variants_for(peak: int, average: int) -> list[dict]:
    """The lossless ladder for one track, best first: its lossless rung with
    the bandwidth just measured, and the AAC rungs that cost less.

    Not every FLAC is big. A spoken word, a mono transfer of an old record
    or a very quiet piece can run below what the top AAC rung declares, and
    a player picks by declared bandwidth: offered both, it would take the
    lossy rung for the better one and climb off the lossless stream on to
    it. An AAC rung that is not cheaper than the real thing has no reason
    to be on the ladder, so it is not built and not listed.
    """
    bandwidth = round(peak * HLS_LOSSLESS_BANDWIDTH_HEADROOM)
    lossless = {
        **HLS_LOSSLESS_VARIANTS[0],
        "bandwidth": bandwidth,
        "average_bandwidth": average,
    }
    return [lossless, *(variant for variant in HLS_LOSSLESS_VARIANTS[1:] if variant["bandwidth"] < bandwidth)]


def hls_ladder_for(requested_quality: str) -> list[str]:
    """The rungs a request for `requested_quality` may be offered, best first.

    The requested rung and everything below it. Never one above: the
    requested quality is the listener's ceiling (Data Saver must not climb
    to the top rung because the server happened to have it built), and a
    client that has seen a song stall asks for a lower ceiling to keep the
    player off a rung the link cannot carry.
    """
    # A ladder of its own (see HLS_LOSSLESS_VARIANTS). This is the most it
    # can be: a track whose lossless rung is already smaller than an AAC
    # rung is offered less of it (see lossless_variants_for).
    if requested_quality == HLS_LOSSLESS_QUALITY:
        return list(HLS_LOSSLESS_LADDER)

    # Builds in the field ask for the retired aac_256 by name; it is the top
    # rung in all but name.
    quality = "aac_320" if requested_quality == "aac_256" else requested_quality
    if quality not in HLS_LADDER:
        return [requested_quality]
    ladder = HLS_LADDER[HLS_LADDER.index(quality):]
    if requested_quality == "aac_256":
        ladder = ["aac_256", *ladder[1:]]
    return ladder


def get_requested_hls_start(request: Request, ladder: list[str]) -> str:
    """The rung a client wants listed first, which is the one a player starts on.

    `start=` names it; it must be on the ladder the request is offered, and
    anything else (absent, unknown, above the ceiling) is the top of that
    ladder, which is what every client before this parameter got.
    """
    start = request.query_params.get("start") or ""
    start = HLS_QUALITY_SUBSTITUTIONS.get(start, start)
    # On the lossless ladder the AAC rungs go by other names. A client that
    # knows the rungs as aac_128 and aac_64 may say so here.
    if start not in ladder and HLS_FMP4_TWINS.get(start) in ladder:
        start = HLS_FMP4_TWINS[start]
    return start if start in ladder else ladder[0]


def hls_build_states(
    track_id: int,
    fingerprint: str,
    ladder: list[str] | None = None,
) -> dict[str, str]:
    """Each rung's state for one track: "complete", "building" or "absent".

    The rungs of the ordinary ladder, unless another ladder (the lossless
    one) is named.
    """
    states: dict[str, str] = {}
    with _HLS_BUILDS_GUARD:
        building = set(_HLS_BUILDS)
    for quality in ladder or HLS_LADDER:
        profile = hls_profile_for(quality) or {}
        paths = get_hls_cache_paths(track_id, quality, fingerprint)
        if _hls_playlist_complete(paths["playlist_path"]):
            states[quality] = "complete"
        elif hls_cache_key(track_id, fingerprint, quality, profile) in building:
            states[quality] = "building"
        else:
            states[quality] = "absent"
    return states


def build_hls_variant_playlist_url(
    track_id: int,
    quality: str,
    token: str,
    fast_start_only: bool = False,
) -> str:
    fast_start_param = "&fast_start=1" if fast_start_only else ""
    return f"/api/tracks/{track_id}/hls/{quality}/index.m3u8?token={token}{fast_start_param}"


def get_requested_hls_quality(request: Request) -> str:
    requested_quality = request.query_params.get("quality") or HLS_DEFAULT_QUALITY

    # A ladder of its own, asked for by name. Whether this track can have it
    # (its file has to be FLAC) is settled once the track is known.
    if requested_quality == HLS_LOSSLESS_QUALITY:
        return requested_quality

    # An HLS ladder is AAC-only, but a client's *preference* need not be. Map
    # the MP3 tiers onto their nearest AAC rung rather than refusing them.
    #
    # This used to 400 on anything outside the ladder, which meant a phone with
    # "MP3 320 kbps" selected played nothing at all the moment it left Wi-Fi.
    # Newer builds resolve the substitution before they ask, but builds already
    # installed do not, and they are the ones this protects.
    requested_quality = HLS_QUALITY_SUBSTITUTIONS.get(
        requested_quality, requested_quality
    )

    profile = MOBILE_STREAM_PROFILES.get(requested_quality)

    if not profile or profile.get("passthrough"):
        raise HTTPException(status_code=400, detail="Invalid HLS quality")

    if requested_quality not in HLS_ACCEPTED_QUALITIES:
        raise HTTPException(status_code=400, detail="Invalid HLS quality")

    return requested_quality


def prepare_hls_variants_in_background(
    track_id: int,
    file_path_text: str,
    ladder: list[str] | None = None,
    skip: str | None = None,
):
    """Build the rungs a player may step to, behind the one it started on.

    `ladder` is what the request is offered (all of it by default) and
    `skip` the rung already being built for the player. Smallest first: the
    rung a starving player needs soonest is the one below it, and the small
    ones are also the quickest to make.
    """
    file_path = Path(file_path_text)
    wanted = set(ladder or HLS_LADDER)
    skip = skip or HLS_STARTUP_QUALITY
    # The two ladders share no rung, so one of them is asked for at a time,
    # and each has its own turn below: an ordinary ladder being built must
    # not be the reason a lossless one is not, nor the other way about.
    lossless = HLS_LOSSLESS_QUALITY in wanted
    variants = HLS_LOSSLESS_VARIANTS if lossless else HLS_QUALITY_VARIANTS

    if not file_path.exists():
        return

    # Callers fire-and-forget one thread per request. Repeated requests for a
    # track whose variants are still building used to stack threads that all
    # queued on the transcode semaphore; one build per track is enough.
    with inflight_build(f"hls:{track_id}:lossless" if lossless else f"hls:{track_id}") as owner:
        if not owner:
            logger.debug("HLS variants for track %s already building", track_id)
            return

        track_stub = Track(id=track_id, file_path=file_path_text)

        for variant in reversed(variants):
            quality = variant["quality"]

            if quality == skip or quality not in wanted:
                continue

            profile = hls_profile_for(quality)

            if not profile or profile.get("passthrough"):
                continue

            try:
                ensure_hls_stream_cache(
                    track=track_stub,
                    file_path=file_path,
                    profile=profile,
                    quality=quality,
                    foreground=False,
                )
            except HTTPException:
                # Transcode queue was full (503) or ffmpeg timed out — this is
                # opportunistic pre-building, so drop it and let the next
                # on-demand request rebuild.
                logger.info(
                    "Skipped background HLS variant for track %s (%s): busy",
                    track_id,
                    quality,
                )
            except Exception:
                logger.exception(
                    "Background HLS generation failed for track %s (%s)",
                    track_id,
                    quality,
                )


def replace_primary_artist_credit(db: Session, track: Track, new_artist: str | None) -> None:
    """Point the track's primary credit at `new_artist`, keeping the rest."""
    from app.models.track_artist import TrackArtist

    if not new_artist:
        return

    credits = (
        db.query(TrackArtist)
        .filter(TrackArtist.track_id == track.id)
        .order_by(TrackArtist.position.asc(), TrackArtist.id.asc())
        .all()
    )

    others = [credit for credit in credits if credit.position != 0]
    primary = next((credit for credit in credits if credit.position == 0), None)

    # The new name may already be a secondary credit; it moves to the front.
    duplicate = next(
        (credit for credit in others if credit.artist_name.casefold() == new_artist.casefold()),
        None,
    )
    if duplicate is not None:
        db.delete(duplicate)
        db.flush()

    if primary is None:
        db.add(TrackArtist(track_id=track.id, artist_name=new_artist, position=0))
    else:
        primary.artist_name = new_artist


def create_stream_token(track_id: int, user_id: int, session_id: str) -> str:
    expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=STREAM_TOKEN_EXPIRE_SECONDS
    )

    payload = {
        "sub": str(user_id),
        "track_id": track_id,
        "purpose": "mobile_stream",
        "exp": expires_at,
        # The sign-in it was minted under. A stream token travels in URLs and
        # lives an hour; it stops when that session does, not an hour later.
        "sid": session_id,
    }

    return jwt.encode(
        payload,
        settings.auth_secret_key,
        algorithm=settings.auth_algorithm,
    )


def get_stream_token(request: Request) -> str | None:
    """Prefer header transport; keep the query param for HLS playlist URLs.

    Playlist rewriting has to embed the token in segment URLs (media players
    fetch them without custom headers), but clients that can set headers should
    keep tokens out of URLs, logs, and referrers.
    """
    header_token = request.headers.get("x-stream-token")
    if header_token:
        return header_token

    authorization = request.headers.get("authorization")
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()

    return request.query_params.get("token")


def verify_stream_token(token: str, track_id: int, db: Session) -> bool:
    try:
        payload = jwt.decode(
            token,
            settings.auth_secret_key,
            algorithms=[settings.auth_algorithm],
        )
    except jwt.PyJWTError:
        return False

    if payload.get("purpose") != "mobile_stream":
        return False

    if payload.get("track_id") != track_id:
        return False

    # A token must not outlive its user: deactivating an account revokes
    # streaming immediately instead of at token expiry.
    try:
        user_id = int(payload.get("sub", ""))
    except (TypeError, ValueError):
        return False

    user = get_user_by_id(db, user_id)
    if not user or not user.is_active:
        return False

    # Nor its session: signing out, or the session being ended any other
    # way, stops the streams minted under it. A token that names no session
    # was minted before sessions existed, and is minted again on asking.
    return live_session(db, payload.get("sid"), user_id) is not None


def _stream_device_id(request: Request) -> str | None:
    """Which device is asking: the header, or the query twin a media player
    that cannot set headers (an <audio> element, an HLS request) carries."""
    return request.headers.get("x-adjacent-device") or request.query_params.get("device")


def _stream_is_exempt(request: Request) -> bool:
    """Downloads save for offline and are never gated."""
    return (request.headers.get("x-adjacent-purpose") or "").lower() == "download"


def _stream_token_user_id(token: str) -> int | None:
    try:
        payload = jwt.decode(token, settings.auth_secret_key, algorithms=[settings.auth_algorithm])
        return int(payload.get("sub"))
    except (jwt.PyJWTError, TypeError, ValueError):
        return None


def _enforce_stream_lease(db: Session, user_id: int | None, request: Request) -> None:
    """Refuse a stream for a device that does not hold the lease while another
    device is playing. Fail open: any doubt, and the music plays."""
    if user_id is None or _stream_is_exempt(request):
        return
    from app.services.handoff import stream_allowed

    if not stream_allowed(db, user_id, _stream_device_id(request)):
        raise HTTPException(
            status_code=409,
            detail={"message": "Another device is playing.", "code": "device_not_active"},
        )


def get_album_artwork_path(
    db: Session, album_name: str | None, artist: str | None = None
) -> str | None:
    keys = album_artwork_keys(album_name, artist)
    if not keys:
        return None

    rows = (
        db.query(AlbumArtwork.album_key, AlbumArtwork.artwork_path)
        .filter(AlbumArtwork.album_key.in_(keys))
        .all()
    )
    return resolve_album_artwork(
        {row.album_key: row.artwork_path for row in rows}, album_name, artist
    )


def get_artist_artwork_path(db: Session, artist_name: str | None) -> str | None:
    if not artist_name:
        return None

    artist_key = normalize_artist_name(artist_name)

    if not artist_key:
        return None

    artwork = (
        db.query(ArtistArtwork)
        .filter(ArtistArtwork.artist_key == artist_key)
        .first()
    )

    return artwork.artwork_path if artwork else None


def build_track_response(track: Track, db: Session | None = None) -> TrackResponse:
    """Single-track wrapper over the shared batched builder. List endpoints
    should call build_track_responses() so artwork resolves in two queries
    total instead of two per track."""
    if db is None:
        return build_track_response_from_maps(track, {}, {})

    return build_single_track_response(db, track)


def build_track_responses_for_ids(track_ids: list[int], db: Session) -> list[TrackResponse]:
    if not track_ids:
        return []

    tracks = (
        db.query(Track)
        .options(
            selectinload(Track.track_artists),
            selectinload(Track.track_genres),
        )
        .filter(Track.id.in_(track_ids))
        .all()
    )

    track_by_id = {track.id: track for track in tracks}
    ordered_tracks = [
        track_by_id[track_id] for track_id in track_ids if track_id in track_by_id
    ]

    return build_track_responses(db, ordered_tracks)


@router.get("/tracks/count", tags=["tracks"])
def get_track_count(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    count = db.query(func.count(Track.id)).scalar()
    return {"count": count}


@router.get("/tracks", tags=["tracks"])
def list_tracks(
    limit: int | None = Query(None, ge=1, le=500),
    offset: int = Query(0, ge=0),
    search: str | None = Query(None),
    sort_by: str = Query("artist", pattern="^(title|album|artist)$"),
    section: str | None = Query(None, pattern="^(\\$#|[A-Za-z])$"),
    fields: str | None = Query(None, pattern="^(list|full)$"),
    # The audio's flags (services/track_flags.py): "instrumental" is the
    # library's instrumental filter; "clean" leaves explicit tracks out.
    vocal_state: str | None = Query(None, pattern="^(vocal|instrumental)$"),
    explicit_state: str | None = Query(None, pattern="^(explicit|clean)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Track).options(*track_load_options(fields))
    if vocal_state:
        query = query.filter(Track.vocal_state == vocal_state)
    if explicit_state:
        query = query.filter(Track.explicit_state == explicit_state)

    cleaned_search = search.strip() if search else ""

    if cleaned_search:
        pattern = f"%{cleaned_search.lower()}%"
        query = query.filter(
            func.lower(Track.title).like(pattern)
            | func.lower(Track.artist).like(pattern)
            | func.lower(Track.album).like(pattern)
            | func.lower(Track.genre).like(pattern)
        )

    total = query.count()

    sort_columns = {
        "title": [
            func.lower(Track.title),
            func.lower(Track.artist),
            func.lower(Track.album),
            Track.id,
        ],
        "album": [
            func.lower(Track.album),
            func.lower(Track.artist),
            func.lower(Track.title),
            Track.id,
        ],
        "artist": [
            func.lower(Track.artist),
            func.lower(Track.album),
            func.lower(Track.title),
            Track.id,
        ],
    }

    query = query.order_by(*sort_columns.get(sort_by, sort_columns["artist"]))

    if section:
        sort_field = {
            "title": Track.title,
            "album": Track.album,
            "artist": Track.artist,
        }.get(sort_by, Track.artist)
    
        sort_value = func.lower(func.coalesce(sort_field, ""))
        normalized_section = section.lower()
    
        if normalized_section == "$#":
            offset = 0
        else:
            offset = query.filter(sort_value < normalized_section).count()
    
    if limit is not None:
        query = query.offset(offset).limit(limit)
    else:
        # Legacy flat listing (used by clients that load the whole library).
        # Bounded so a single request can never build an arbitrarily large
        # response; real libraries sit far below this.
        query = query.limit(MAX_UNPAGED_TRACKS)

    tracks = query.all()

    items = build_track_payloads(db, tracks, fields)

    if limit is None:
        return items

    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
    }


@router.get("/tracks/{track_id}/stream", tags=["tracks"])
def stream_track(
    track_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    track = db.query(Track).filter(Track.id == track_id).first()

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    # Only the device holding the lease may be served while another plays; a
    # request with no device header is an old client and passes untouched.
    _enforce_stream_lease(db, current_user.id, request)

    file_path = Path(track.file_path)

    # The lookup needed the connection for a millisecond; the body can take
    # minutes. FastAPI only closes the dependency after the response has been
    # sent, so sixteen slow downloads used to hold the whole pool and every
    # other endpoint answered 500 for thirty seconds at a time.
    db.close()

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    # An AIFF or a WMA goes out as the copy a browser can play.
    served_path, media_type = playable_source(track, file_path)
    if served_path != file_path:
        _touch_cache_entry(served_path)

    return FileResponse(
        path=served_path,
        media_type=media_type,
        filename=Path(file_path.name).with_suffix(served_path.suffix).name,
        content_disposition_type="inline",
        headers={"Cache-Control": "private, max-age=3600, no-transform"},
    )


@router.get("/tracks/{track_id}/mobile-stream-token", tags=["tracks"])
def get_mobile_stream_token(
    track_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    track = db.query(Track).filter(Track.id == track_id).first()

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    return {
        "token": create_stream_token(
            track_id=track.id,
            user_id=current_user.id,
            session_id=request.state.session_id,
        )
    }



# Endpoint: Prepare mobile stream cache
@router.post("/tracks/{track_id}/mobile-stream-cache/prepare", tags=["tracks"])
def prepare_mobile_stream_cache(
    track_id: int,
    quality: str = Query("mp3_320"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    profile = MOBILE_STREAM_PROFILES.get(quality)

    if not profile:
        raise HTTPException(status_code=400, detail="Invalid mobile stream quality")

    track = db.query(Track).filter(Track.id == track_id).first()

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    file_path = Path(track.file_path)

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    if profile.get("passthrough"):
        # A file that is handed over as a copy has its copy made now.
        if source_conversion_for(file_path, track.stream_ext) is not None:
            playable_source(track, file_path, foreground=False)
        return {"prepared": True, "passthrough": True}
    else:
        cached_file_path = ensure_mobile_stream_cache(
            track=track,
            file_path=file_path,
            profile=profile,
            quality=quality,
            foreground=False,
        )

    return {
        "prepared": True,
        "track_id": track.id,
        "quality": quality,
        "size_bytes": cached_file_path.stat().st_size,
    }


# Endpoint: Mobile stream

@router.get("/tracks/{track_id}/mobile-stream", tags=["tracks"])
def mobile_stream_track(
    track_id: int,
    request: Request,
    quality: str = Query("mp3_320"),
    db: Session = Depends(get_db),
):
    token = get_stream_token(request)

    if not token or not verify_stream_token(token, track_id, db):
        raise HTTPException(status_code=401, detail="Invalid or expired stream token")

    _enforce_stream_lease(db, _stream_token_user_id(token), request)

    profile = MOBILE_STREAM_PROFILES.get(quality)

    if not profile:
        raise HTTPException(status_code=400, detail="Invalid mobile stream quality")

    track = db.query(Track).filter(Track.id == track_id).first()

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    file_path = Path(track.file_path)
    track_id_value = track.id

    # Nothing below needs the database: a transcode can take a minute and
    # the body longer, and neither may hold a pooled connection (see
    # stream_track).
    db.close()

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    source_extension = file_path.suffix.lower()

    if profile.get("passthrough"):
        # The file as it is; for an AIFF or a WMA, the copy a player takes.
        served_path, media_type = playable_source(
            track,
            file_path,
            foreground=request.query_params.get("prefetch") != "1",
        )
        return range_file_response(
            request=request,
            file_path=served_path,
            media_type=media_type,
            filename=f"track-{track_id_value}{served_path.suffix.lower() or source_extension}",
        )

    output_extension = profile["extension"]
    # A client marks the items it queues *behind* the playing one with
    # `prefetch=1`; those are warm-ups and must not take the playing track's
    # slot. Anything else is a device about to play this.
    cached_file_path = ensure_mobile_stream_cache(
        track=track,
        file_path=file_path,
        profile=profile,
        quality=quality,
        foreground=request.query_params.get("prefetch") != "1",
    )

    return range_file_response(
        request=request,
        file_path=cached_file_path,
        media_type=profile["media_type"],
        filename=f"track-{track_id_value}{output_extension}",
    )


# HLS streaming endpoints

@router.get("/tracks/{track_id}/hls/master.m3u8", tags=["tracks"])
def get_hls_master_playlist(
    track_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    token = get_stream_token(request)
    fast_start_only = request.query_params.get("fast_start") == "1"
    requested_hls_quality = get_requested_hls_quality(request)

    if not token or not verify_stream_token(token, track_id, db):
        raise HTTPException(status_code=401, detail="Invalid or expired stream token")

    _enforce_stream_lease(db, _stream_token_user_id(token), request)

    track = db.query(Track).filter(Track.id == track_id).first()

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    file_path = Path(track.file_path)

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    # What this request may be offered (its quality and the rungs below),
    # and the rung the player starts on: the client's choice for the link it
    # is on, the top of its ladder when it names none.
    ladder = hls_ladder_for(requested_hls_quality)
    start_quality = get_requested_hls_start(request, ladder)
    startup_profile = hls_profile_for(start_quality)

    if not startup_profile or startup_profile.get("passthrough"):
        raise HTTPException(status_code=500, detail="Invalid HLS startup quality")

    db.close()

    prefetch = request.query_params.get("prefetch") == "1"
    fingerprint = source_fingerprint(file_path)
    build_other_rungs = not fast_start_only and not prefetch
    lossless = requested_hls_quality == HLS_LOSSLESS_QUALITY
    variants = HLS_QUALITY_VARIANTS

    if lossless:
        require_lossless_source(file_path, track.stream_ext)

        # The lossless rung first, and all of it: a copy, done in a few
        # hundredths of a second, and the playlist cannot be written without
        # it. What it declares is measured off the segments just made.
        lossless_playlist = ensure_hls_stream_cache(
            track=track,
            file_path=file_path,
            profile=HLS_FMP4_PROFILES[HLS_LOSSLESS_QUALITY],
            quality=HLS_LOSSLESS_QUALITY,
            wait_for_completion=True,
            foreground=not prefetch,
        )
        measured = measure_hls_playlist(lossless_playlist)

        if measured is None:
            raise HTTPException(status_code=500, detail="Failed to create HLS stream")

        # This track's ladder: the AAC rungs that cost less than its
        # lossless one. A start on a rung that is not among them is a start
        # on the lossless rung, which is the smaller of the two.
        variants = lossless_variants_for(*measured)
        ladder = [variant["quality"] for variant in variants]
        if start_quality not in ladder:
            start_quality = HLS_LOSSLESS_QUALITY
            startup_profile = HLS_FMP4_PROFILES[HLS_LOSSLESS_QUALITY]

    # The rest of the ladder is started before the wait for the first rung,
    # not after it: on a quick host all of them are done by the time this
    # answers, and the player has somewhere to step down to from its first
    # play. They queue behind the playing rung for a slot, as before.
    if build_other_rungs:
        threading.Thread(
            target=prepare_hls_variants_in_background,
            args=(track.id, str(file_path), ladder, start_quality),
            daemon=True,
        ).start()

    start_playlist = ensure_hls_stream_cache(
        track=track,
        file_path=file_path,
        profile=startup_profile,
        quality=start_quality,
        foreground=not prefetch,
    )

    # A host quick enough to have finished the first rung already gets a
    # moment to finish the others (see HLS_LADDER_HOLD_SECONDS). Not when
    # the first rung is the lossless one: that is finished at once on any
    # host, so the wait would be spent on every first play, and no host
    # converts a song three times over in the second it lasts. Its AAC
    # rungs are listed from the next time the song is asked for.
    if (
        build_other_rungs
        and len(ladder) > 1
        and start_quality != HLS_LOSSLESS_QUALITY
        and _hls_playlist_complete(start_playlist)
    ):
        hold_until = time.monotonic() + HLS_LADDER_HOLD_SECONDS
        while time.monotonic() < hold_until:
            states = hls_build_states(track.id, fingerprint, ladder if lossless else None)
            if all(states.get(quality) == "complete" for quality in ladder if quality in states):
                break
            time.sleep(0.05)

    # On the lossless ladder, a starting rung that is still growing is
    # listed with nothing above it, the lossless rung included. A player
    # handed a growing playlist to start on and a finished one above it
    # takes a seek past what the growing one has shown as a seek to the end:
    # the song was over and the next one began (measured with AVPlayer, a
    # seek six seconds into a song never played before). With only the
    # growing rung and the ones below it, the same seek is refused and the
    # song plays on, as it does on the ordinary ladder. The cost is one
    # play that cannot climb, for a song nobody had asked for before, on a
    # link thin enough for the client to have named an AAC start; the rungs
    # above are listed from the next request. A start on the lossless rung
    # is never growing.
    held_back: set[str] = set()
    if (
        lossless
        and start_quality != HLS_LOSSLESS_QUALITY
        and not hls_rung_served_whole(track.id, start_quality, fingerprint)
    ):
        held_back = set(ladder[: ladder.index(start_quality)])

    # Fragmented MP4 needs version 6 of the protocol in the rungs' own
    # playlists (ffmpeg writes 7 there); nothing in a master asks for more
    # than the ordinary one's 3, and 7 here says the same as the playlists
    # under it. Every segment of an audio stream stands on its own, and
    # saying so lets a player change rung at any of them.
    lines = (
        ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-INDEPENDENT-SEGMENTS"]
        if lossless
        else ["#EXTM3U", "#EXT-X-VERSION:3"]
    )

    # A real master playlist: the ladder's rungs are listed so ABR-capable
    # players can actually adapt (the old master carried only the requested
    # quality, which made the master/variant indirection decorative). The
    # starting rung goes first — players start with the first variant, so
    # the client's choice lands before adaptation kicks in.
    ordered_variants = sorted(
        (variant for variant in variants if variant["quality"] in ladder or variant["quality"] == start_quality),
        key=lambda variant: variant["quality"] != start_quality,
    )
    # aac_256, asked for by name by old builds, is not on the advertised
    # list; it is served under its own name as the top of its ladder.
    if start_quality not in {variant["quality"] for variant in ordered_variants}:
        ordered_variants.insert(
            0, {"quality": start_quality, "bandwidth": 256000, "name": "AAC High", "codecs": "mp4a.40.2"}
        )

    for variant in ordered_variants:
        quality = variant["quality"]
        profile = hls_profile_for(quality)

        if not profile or profile.get("passthrough"):
            continue

        # Only rungs that exist. Listing a variant that had not been built yet
        # invited the starving player to switch to it, and that build then
        # queued behind the one it was abandoning — or was refused outright.
        # (The lossless rung always exists by now: it was built above.)
        if not hls_variant_listable(track.id, quality, fingerprint, start_quality):
            continue

        if quality in held_back:
            continue

        # A measured rung says its average as well as its peak.
        average = (
            f',AVERAGE-BANDWIDTH={variant["average_bandwidth"]}'
            if "average_bandwidth" in variant
            else ""
        )
        lines.append(
            f'#EXT-X-STREAM-INF:BANDWIDTH={variant["bandwidth"]}{average},NAME="{variant["name"]}",CODECS="{variant["codecs"]}"'
        )
        lines.append(
            build_hls_variant_playlist_url(track.id, quality, token, fast_start_only)
            + ("&prefetch=1" if prefetch else "")
        )

    return Response(
        content="\n".join(lines) + "\n",
        media_type="application/vnd.apple.mpegurl",
        headers={"Cache-Control": "private, max-age=60", "Vary": "X-Stream-Token"},
    )


HLS_MAP_URI_PATTERN = re.compile(r'URI="([^"]*)"')


def render_variant_playlist(
    playlist_text: str, *, complete: bool, segment_url, start_at_zero: bool | None = None
) -> list[str]:
    """ffmpeg's playlist with segment URIs rewritten, and — while it is still
    growing, or for a client that watched it grow — a start offset of zero.

    A playlist with no end tag is "live" to the players: AVPlayer and ExoPlayer
    both begin three target durations before its end, not at the start. With
    four segments on disk a track began at four seconds; with six, at twelve —
    and the player then waited there for a lead it was never going to get. The
    START tag puts the playhead at zero, where the lead actually is. It needs
    protocol version 6, which the players this serves all speak.

    `start_at_zero` keeps the tag on a playlist that is whole. A player that
    first read the playlist without its end tag has taken the song for a
    live one, and ExoPlayer decides that once: when the end tag arrives it
    still works out where to begin as it would for a broadcast. With the tag
    gone from that last answer, a song Android had loaded ahead of its turn
    began three target durations from its end, and played its last ten
    seconds. Left unsaid, the tag goes on a growing playlist only.
    """
    if start_at_zero is None:
        start_at_zero = not complete

    lines: list[str] = []
    for line in playlist_text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            lines.append(segment_url(Path(stripped).name))
            continue
        if start_at_zero and stripped.startswith("#EXT-X-VERSION:"):
            # At least 6. A fragmented-MP4 playlist is already at 7 and
            # stays there.
            version = stripped.partition(":")[2]
            lines.append(f"#EXT-X-VERSION:{max(int(version), 6) if version.isdigit() else 6}")
            lines.append("#EXT-X-START:TIME-OFFSET=0,PRECISE=YES")
            continue
        if stripped.startswith("#EXT-X-MAP:"):
            # The init file of a fragmented-MP4 rung is fetched like a
            # segment, so its address carries the token like one.
            lines.append(
                HLS_MAP_URI_PATTERN.sub(
                    lambda match: f'URI="{segment_url(Path(match.group(1)).name)}"',
                    stripped,
                )
            )
            continue
        lines.append(line)
    return lines


@router.get("/tracks/{track_id}/hls/{quality}/index.m3u8", tags=["tracks"])
def get_hls_quality_playlist(
    track_id: int,
    quality: str,
    request: Request,
    db: Session = Depends(get_db),
):
    token = get_stream_token(request)
    fast_start_only = request.query_params.get("fast_start") == "1"

    if not token or not verify_stream_token(token, track_id, db):
        raise HTTPException(status_code=401, detail="Invalid or expired stream token")

    _enforce_stream_lease(db, _stream_token_user_id(token), request)

    profile = hls_profile_for(quality)

    if not profile or profile.get("passthrough"):
        raise HTTPException(status_code=400, detail="Invalid HLS quality")

    track = db.query(Track).filter(Track.id == track_id).first()

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    file_path = Path(track.file_path)

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    track_id_value = track.id
    db.close()

    lossless = quality == HLS_LOSSLESS_QUALITY

    if lossless:
        require_lossless_source(file_path, track.stream_ext)

    prefetch = request.query_params.get("prefetch") == "1"
    # The lossless rung is a copy and is waited for: it is whole in a moment
    # and is only ever handed out whole.
    playlist_path = ensure_hls_stream_cache(
        track=track,
        file_path=file_path,
        profile=profile,
        quality=quality,
        wait_for_completion=lossless,
        foreground=not prefetch,
    )

    if quality == HLS_DEFAULT_QUALITY and not fast_start_only and not prefetch:
        threading.Thread(
            target=prepare_hls_variants_in_background,
            args=(track_id_value, str(file_path), None, quality),
            daemon=True,
        ).start()

    playlist_text = playlist_path.read_text()
    watched_growing = False
    if lossless:
        # Never paced: no client was ever shown a part of it.
        complete = HLS_END_TAG in playlist_text
    else:
        cache_key = hls_cache_key(track_id_value, source_fingerprint(file_path), quality, profile)
        # Before the pacing, which forgets the build once it has shown all
        # of it: this may be the answer that shows the last of it.
        watched_growing = hls_playlist_shown_in_part(cache_key)
        playlist_text, complete = pace_hls_playlist(cache_key, playlist_text)
    segment_suffix = ("&fast_start=1" if fast_start_only else "") + ("&prefetch=1" if prefetch else "")
    rewritten_lines = render_variant_playlist(
        playlist_text,
        complete=complete,
        # A player that watched the playlist grow is told where to start on
        # the whole one as well (see render_variant_playlist).
        start_at_zero=not complete or watched_growing,
        segment_url=lambda name: f"/api/tracks/{track_id_value}/hls/{quality}/{name}?token={token}{segment_suffix}",
    )

    # A playlist still growing is re-fetched by the player every few
    # seconds; it must not be served from any cache in between.
    cache_control = "private, max-age=60" if complete else "no-store"

    return Response(
        content="\n".join(rewritten_lines) + "\n",
        media_type="application/vnd.apple.mpegurl",
        headers={"Cache-Control": cache_control, "Vary": "X-Stream-Token"},
    )




@router.get("/tracks/{track_id}/hls/{quality}/{segment_name}", tags=["tracks"])
def get_hls_segment(
    track_id: int,
    quality: str,
    segment_name: str,
    request: Request,
    db: Session = Depends(get_db),
):
    token = get_stream_token(request)

    if not token or not verify_stream_token(token, track_id, db):
        raise HTTPException(status_code=401, detail="Invalid or expired stream token")

    # Both values become path components; only ffmpeg-generated names are valid.
    profile = hls_profile_for(quality)
    if not profile or profile.get("passthrough"):
        raise HTTPException(status_code=400, detail="Invalid HLS quality")

    # And only the names of this quality's own container: .m4s and the init
    # file for a fragmented-MP4 rung, .ts for the rest.
    fmp4 = hls_is_fmp4(quality)
    name_pattern = HLS_FMP4_SEGMENT_NAME_PATTERN if fmp4 else HLS_SEGMENT_NAME_PATTERN

    if not name_pattern.fullmatch(segment_name):
        raise HTTPException(status_code=404, detail="HLS segment not found")

    # The cache directory embeds the source fingerprint, so the track's file
    # identity is needed to locate segments.
    track = db.query(Track).filter(Track.id == track_id).first()

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    file_path = Path(track.file_path)
    db.close()

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    segment_path = (
        get_hls_cache_paths(track_id, quality, source_fingerprint(file_path))["track_dir"]
        / segment_name
    )

    if not segment_path.exists():
        raise HTTPException(status_code=404, detail="HLS segment not found")

    return FileResponse(
        path=segment_path,
        media_type="video/mp4" if fmp4 else "video/mp2t",
        filename=segment_name,
        content_disposition_type="inline",
        headers={
            "Cache-Control": "private, max-age=86400",
            "Vary": "X-Stream-Token",
        },
    )


@router.get("/tracks/{track_id}/hls/status", tags=["tracks"])
def get_hls_status(
    track_id: int,
    quality: str | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Whether this track's stream is still being built, rung by rung.

    For a player that has stopped moving. A stream the server is still
    building and a link too thin to carry it look the same from the phone,
    a frozen position with no error, and they want opposite answers:
    wait for the server, or ask for less. This is how the phone tells.
    Reads the cache directory and the list of running builds; starts
    nothing.

    The rungs of the ordinary ladder, as it always was; those of the
    lossless ladder when asked with `quality=lossless`.
    """
    track = db.query(Track).filter(Track.id == track_id).first()

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    file_path = Path(track.file_path)
    db.close()

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    states = hls_build_states(
        track_id,
        source_fingerprint(file_path),
        HLS_LOSSLESS_LADDER if quality == HLS_LOSSLESS_QUALITY else None,
    )
    return {
        "building": any(state == "building" for state in states.values()),
        "qualities": states,
    }


def prepare_lossless_hls_stream(track: Track, file_path: Path) -> dict:
    """A FLAC's lossless stream made ready ahead of its play: the lossless
    rung now, and the AAC rungs under it started behind this answer, so the
    song's first play can be offered the whole ladder."""
    track_id = track.id
    require_lossless_source(file_path, track.stream_ext)

    playlist_path = ensure_hls_stream_cache(
        track=track,
        file_path=file_path,
        profile=HLS_FMP4_PROFILES[HLS_LOSSLESS_QUALITY],
        quality=HLS_LOSSLESS_QUALITY,
        wait_for_completion=True,
    )
    measured = measure_hls_playlist(playlist_path)

    if measured is None:
        raise HTTPException(status_code=500, detail="Failed to create HLS stream")

    ladder = [variant["quality"] for variant in lossless_variants_for(*measured)]

    if len(ladder) > 1:
        threading.Thread(
            target=prepare_hls_variants_in_background,
            args=(track_id, str(file_path), ladder, HLS_LOSSLESS_QUALITY),
            daemon=True,
        ).start()

    return {
        "prepared": True,
        "track_id": track_id,
        "qualities": [
            {
                "quality": HLS_LOSSLESS_QUALITY,
                "playlist": str(playlist_path),
            }
        ],
    }


@router.post("/tracks/{track_id}/hls/prepare", tags=["tracks"])
def prepare_hls_stream(
    track_id: int,
    quality: str = Query("all"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    track = db.query(Track).filter(Track.id == track_id).first()

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    file_path = Path(track.file_path)

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    if quality == HLS_LOSSLESS_QUALITY:
        # Nothing past here needs the database (see stream_track).
        db.close()
        return prepare_lossless_hls_stream(track, file_path)

    requested_qualities = (
        [variant["quality"] for variant in HLS_QUALITY_VARIANTS]
        if quality == "all"
        else [quality]
    )

    requested_qualities = [
        HLS_QUALITY_SUBSTITUTIONS.get(requested_quality, requested_quality)
        for requested_quality in requested_qualities
    ]

    prepared = []

    for requested_quality in requested_qualities:
        profile = MOBILE_STREAM_PROFILES.get(requested_quality)

        if not profile or profile.get("passthrough"):
            raise HTTPException(status_code=400, detail="Invalid HLS quality")

        playlist_path = ensure_hls_stream_cache(
            track=track,
            file_path=file_path,
            profile=profile,
            quality=requested_quality,
        )

        prepared.append(
            {
                "quality": requested_quality,
                "playlist": str(playlist_path),
            }
        )
    if quality != "all":
        threading.Thread(
            target=prepare_hls_variants_in_background,
            args=(track.id, str(file_path)),
            daemon=True,
        ).start()
    return {
        "prepared": True,
        "track_id": track.id,
        "qualities": prepared,
    }

@router.post(
    "/tracks/{track_id}/musicbrainz-recording",
    response_model=TrackResponse,
    tags=["tracks"],
)
def fetch_musicbrainz_recording_id(
    track_id: int,
    force: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    track = (
        db.query(Track)
        .options(
            selectinload(Track.track_artists),
            selectinload(Track.track_genres),
        )
        .filter(Track.id == track_id)
        .first()
    )

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    if track.musicbrainz_recording_id and not force:
        return build_track_response(track, db)

    mbid = find_recording_mbid(
        track.title,
        track.artist,
        raw_title=track.raw_title,
        raw_artist=track.raw_artist,
    )

    if not mbid:
        raise HTTPException(status_code=404, detail="No MusicBrainz recording match found")

    track.musicbrainz_recording_id = mbid
    db.commit()

    track = (
        db.query(Track)
        .options(
            selectinload(Track.track_artists),
            selectinload(Track.track_genres),
        )
        .filter(Track.id == track_id)
        .first()
    )

    return build_track_response(track, db)


@router.delete("/tracks/purge", tags=["tracks"])
def purge_tracks(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    deleted_tracks = db.query(Track).count()

    # Every table referencing tracks is cleared explicitly, in bulk statements
    # that execute immediately (per-object ORM assignments sat unflushed in
    # this autoflush=False session and tripped FKs). Explicit ordering matters
    # for another reason too: whether a table's FK carries ON DELETE CASCADE
    # depends on which schema vintage created it, so cascades cannot be
    # trusted on databases that predate the current migrations.
    db.query(PlaylistTrack).delete()
    db.query(PlaybackQueueItem).delete()

    db.query(PlaybackSession).update(
        {
            PlaybackSession.current_track_id: None,
            PlaybackSession.queue_index: -1,
            PlaybackSession.current_time_seconds: 0,
            PlaybackSession.is_playing: False,
        },
        synchronize_session=False,
    )

    db.query(TrackSimilarity).delete()
    db.query(TrackCooccurrence).delete()
    db.query(TrackUserStats).delete()
    db.query(ListeningEvent).delete()
    db.query(TrackLyrics).delete()
    db.query(TrackArtist).delete()
    db.query(TrackGenre).delete()
    db.query(Track).delete()

    db.commit()
    invalidate_library_caches()

    # The transcode caches are derived from the tracks that no longer exist;
    # dropping them reclaims disk and removes any chance of an old entry
    # shadowing a future track (ids restart after a purge).
    clear_stream_caches()

    return {
        "message": "All stored tracks purged",
        "deleted_count": deleted_tracks,
    }


@router.get("/tracks/by-ids", response_model=list[TrackResponse], tags=["tracks"])
def get_tracks_by_ids(
    ids: str = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    track_ids = []

    for raw_track_id in ids.split(","):
        cleaned_track_id = raw_track_id.strip()

        if not cleaned_track_id:
            continue

        try:
            track_ids.append(int(cleaned_track_id))
        except ValueError:
            continue

        if len(track_ids) >= MAX_TRACKS_BY_IDS:
            break

    return build_track_responses_for_ids(track_ids, db)


@router.get("/tracks/{track_id}", response_model=TrackResponse, tags=["tracks"])
def get_track(
    track_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    track = (
        db.query(Track)
        .options(
            selectinload(Track.track_artists),
            selectinload(Track.track_genres),
        )
        .filter(Track.id == track_id)
        .first()
    )

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    return build_track_response(track, db)


@router.patch("/tracks/{track_id}", response_model=TrackResponse, tags=["tracks"])
def update_track(
    track_id: int,
    payload: TrackUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    track = (
        db.query(Track)
        .options(
            selectinload(Track.track_artists),
            selectinload(Track.track_genres),
        )
        .filter(Track.id == track_id)
        .first()
    )

    if not track:
        raise HTTPException(status_code=404, detail="Track not found")

    track.title = payload.title
    track.album = payload.album

    if payload.artist != track.artist:
        track.artist = payload.artist
        # The artist index and artist pages are built from track_artists,
        # not from tracks.artist; editing one without the other left the
        # old name in the index and the new one on the track.
        replace_primary_artist_credit(db, track, payload.artist)

    if payload.genres is not None:
        normalized_genres = normalize_genre_list(", ".join(payload.genres))

        track.genre = normalized_genres[0] if normalized_genres else None

        db.query(TrackGenre).filter(
            TrackGenre.track_id == track.id
        ).delete(synchronize_session=False)

        for genre_name in normalized_genres:
            db.add(
                TrackGenre(
                    track_id=track.id,
                    genre=genre_name,
                    source=GENRES_SET_BY_ADMIN,
                )
            )

        # Set by hand: the nightly music-data job keeps out of these genres
        # from now on.
        track.genres_set_by = GENRES_SET_BY_ADMIN

    db.commit()
    invalidate_library_caches()

    track = (
        db.query(Track)
        .options(
            selectinload(Track.track_artists),
            selectinload(Track.track_genres),
        )
        .filter(Track.id == track_id)
        .first()
    )

    return build_track_response(track, db)