from pathlib import Path
from typing import Optional, Union

SUPPORTED_AUDIO_EXTENSIONS = {
    ".mp3",
    ".flac",
    ".m4a",
    ".mp4",
    ".aac",
    ".ogg",
    ".wav",
    ".opus",
    ".aif",
    ".aiff",
    ".wma",
}

# Files the library holds and no player takes as they are: an AIFF plays in
# Safari and nowhere else, a WMA plays nowhere. They are imported like any
# other file, and where a client asks for the file itself (the web player,
# Original quality on a phone) the server hands over a copy it converts the
# first time the song is played: FLAC for an AIFF, which is the same
# samples, and for a WMA an M4A, or FLAC when the WMA is a lossless one
# (the scanner notes that on the row, see `Track.stream_ext`). The lower
# qualities are made from the file itself, as they are for every format.
#
# The value is what the copy is, without its dot.
CONVERTED_AUDIO_EXTENSIONS = {
    ".aif": "flac",
    ".aiff": "flac",
    ".wma": "m4a",
}


def is_supported_audio_file(path: Union[str, Path]) -> bool:
    file_path = Path(path)
    return file_path.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS


def converted_extension(path: Union[str, Path, None], stream_ext: Optional[str] = None) -> Optional[str]:
    """What a file no player takes is converted to ("flac", "m4a"), or None
    for a file that is handed over as it is. `stream_ext` is what the
    scanner noted on the row, which outranks the guess by file name."""
    suffix = Path(str(path or "")).suffix.lower()
    default = CONVERTED_AUDIO_EXTENSIONS.get(suffix)
    if default is None:
        return None
    if stream_ext in ("flac", "m4a"):
        return stream_ext
    return default


def served_extension(path: Union[str, Path, None], stream_ext: Optional[str] = None) -> Optional[str]:
    """The kind of file a client is handed for this one at Original quality,
    without its dot: its own extension, or what it is converted to."""
    converted = converted_extension(path, stream_ext)
    if converted:
        return converted
    suffix = Path(str(path or "")).suffix.lstrip(".").lower()
    return suffix or None
