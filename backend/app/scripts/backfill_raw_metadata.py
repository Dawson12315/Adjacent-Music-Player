from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models.track import Track
from app.services.metadata import extract_track_metadata


def read_metadata(file_path: str):
    try:
        metadata = extract_track_metadata(file_path)
    except Exception:  # noqa: BLE001 - a file that cannot be read has no tags to give
        metadata = {}

    return {
        "title": metadata.get("title"),
        "artist": metadata.get("artist") or metadata.get("album_artist"),
        "album": metadata.get("album"),
    }


def backfill_raw_metadata(db: Session):
    tracks = db.query(Track).all()
    updated_count = 0

    for track in tracks:
        current_raw_title = (track.raw_title or "").strip()
        current_raw_artist = (track.raw_artist or "").strip()
        current_raw_album = (track.raw_album or "").strip()

        if current_raw_title and current_raw_artist and current_raw_album:
            continue

        metadata = read_metadata(track.file_path)

        track.raw_title = metadata["title"] or track.title or ""
        track.raw_artist = metadata["artist"] or track.artist or ""
        track.raw_album = metadata["album"] or track.album or ""

        updated_count += 1

    db.commit()
    return updated_count


def main():
    db = SessionLocal()
    try:
        updated_count = backfill_raw_metadata(db)
        print(f"Backfilled raw metadata for {updated_count} tracks.")
    finally:
        db.close()


if __name__ == "__main__":
    main()