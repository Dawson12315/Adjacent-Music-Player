"""Album covers the library already carries.

Most libraries have their covers with them: a picture inside each file, or
a `cover.jpg` / `folder.jpg` beside the music. The scanner used to read
neither, so a freshly imported library was a wall of blank squares until
someone uploaded every cover by hand.

A cover found here only ever fills a record that has none. One a person
uploaded (or one found on an earlier scan) is never replaced.
"""

import logging
import os
import re
from pathlib import Path
from typing import Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.album_artwork import AlbumArtwork
from app.services.metadata import MAX_EMBEDDED_COVER_BYTES, extract_embedded_cover
from app.services.track_responses import album_artwork_key, album_artwork_keys
from app.utils.images import sniff_image_extension

logger = logging.getLogger(__name__)

# Where uploaded album covers live (routes/albums.py serves from the same
# folder); relative to the working directory, like every upload.
ALBUM_ARTWORK_DIR = "data/uploads/albums"

_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
# What people and rippers call the cover, best first.
_COVER_STEMS = ("cover", "folder", "front", "album", "albumart", "artwork", "albumartlarge")
# Pictures that sit in an album folder and are not its cover.
_NOT_A_COVER = re.compile(r"back|booklet|inlay|tray|inside|disc|\bcd\b|label|matrix|spine|small", flags=re.IGNORECASE)


def _cover_rank(name: str) -> Optional[int]:
    stem = Path(name).stem.casefold()
    for rank, known in enumerate(_COVER_STEMS):
        if stem == known:
            return rank
    for rank, known in enumerate(_COVER_STEMS):
        # "cover-front", "front cover", "AlbumArt_{…}_Large".
        if stem.startswith(known) and not _NOT_A_COVER.search(stem):
            return 20 + rank
    return None


def find_folder_cover(folder: Path) -> Optional[Path]:
    """The picture file in a folder that is its cover: one with a cover's
    name, or the only picture there is."""
    try:
        entries = [entry for entry in os.scandir(folder) if entry.is_file()]
    except OSError:
        return None
    images = [
        entry.name
        for entry in entries
        if Path(entry.name).suffix.lower() in _IMAGE_SUFFIXES and not entry.name.startswith(".")
    ]
    ranked = sorted(
        (rank, name) for name in images if (rank := _cover_rank(name)) is not None
    )
    if ranked:
        return folder / ranked[0][1]
    if len(images) == 1 and not _NOT_A_COVER.search(Path(images[0]).stem):
        return folder / images[0]
    return None


def read_cover_file(path: Path, max_bytes: int = MAX_EMBEDDED_COVER_BYTES) -> Optional[bytes]:
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_bytes()
    except OSError:
        return None


def album_has_cover(db: Session, album: str, artist: Optional[str]) -> bool:
    keys = album_artwork_keys(album, artist)
    if not keys:
        return True  # nothing to key a cover on
    rows = db.query(AlbumArtwork.artwork_path).filter(AlbumArtwork.album_key.in_(keys)).all()
    return any(row.artwork_path for row in rows)


def store_album_cover(db: Session, album: str, artist: Optional[str], data: bytes) -> bool:
    """Keep `data` as the record's cover, if it is an image and the record
    has none. Returns whether it was kept. The caller commits."""
    if not data or len(data) > MAX_EMBEDDED_COVER_BYTES:
        return False
    extension = sniff_image_extension(data[:16])
    if extension is None:
        return False
    key = album_artwork_key(album, artist)
    if not key or album_has_cover(db, album, artist):
        return False

    try:
        from app.services.stream_cache_maintenance import has_room_for_upload

        if not has_room_for_upload(len(data)):
            return False
    except Exception:  # noqa: BLE001
        pass

    os.makedirs(ALBUM_ARTWORK_DIR, exist_ok=True)
    filename = f"{uuid4().hex}{extension}"
    try:
        with open(os.path.join(ALBUM_ARTWORK_DIR, filename), "wb") as handle:
            handle.write(data)
    except OSError as error:
        logger.warning("Could not keep the cover of %s: %s", album, error)
        return False

    artwork_path = f"/uploads/albums/{filename}"
    row = db.query(AlbumArtwork).filter(AlbumArtwork.album_key == key).first()
    if row is None:
        db.add(AlbumArtwork(album_name=album, album_key=key, artwork_path=artwork_path))
    else:
        row.artwork_path = artwork_path
    db.flush()
    return True


def cover_for_files(file_paths: list[str], folders: list[Path]) -> Optional[bytes]:
    """A record's cover: the picture inside one of its files, else the
    cover file in one of its folders."""
    for path in file_paths:
        data = extract_embedded_cover(path)
        if data and sniff_image_extension(data[:16]):
            return data
    for folder in folders:
        found = find_folder_cover(folder)
        if found is None:
            continue
        data = read_cover_file(found)
        if data and sniff_image_extension(data[:16]):
            return data
    return None
