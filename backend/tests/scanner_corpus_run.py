"""Scan every corpus library with the scanner and write down what the API
would report for each track.

    scanner_corpus_run.py <corpus root> <work folder> <out.json>

Run by test_scanner_corpus.py in a process of its own: each library needs
an empty database and its own folder for the covers the scan finds, and the
app's engine is decided at import. The database here is always a scratch
SQLite file, whatever engine the rest of the suite runs on.
"""

import hashlib
import json
import os
import sys
from pathlib import Path

corpus_root, work, out = (Path(value) for value in sys.argv[1:4])
work.mkdir(parents=True, exist_ok=True)

os.environ["DATABASE_URL"] = f"sqlite:///{work}/corpus.db"
os.environ.setdefault("AUTH_SECRET_KEY", "adjacent-test-secret-key-0123456789abcdef")
os.environ.setdefault("SETUP_TOKEN", "adjacent-test-setup-token")
os.environ.setdefault("APP_ENV", "development")
os.environ["MUSIC_LIBRARY_PATH"] = str(corpus_root)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import app.models  # noqa: E402,F401
import scanner_corpus  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models.track import Track  # noqa: E402
from app.services import scanner  # noqa: E402
from app.services.track_responses import build_track_responses  # noqa: E402

# Never the network from a test.
scanner.start_musicbrainz_backfill_background = lambda: False

digests = scanner_corpus.cover_names_by_digest()
report = {}
for library in scanner_corpus.LIBRARIES:
    folder = corpus_root / library.name
    home = work / library.name
    home.mkdir(parents=True, exist_ok=True)
    # Covers are kept under the working directory, like every upload.
    os.chdir(home)
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    first = scanner.scan_directory(str(folder), limit=100000)
    second = scanner.scan_directory(str(folder), limit=100000)

    db = SessionLocal()
    tracks = db.query(Track).order_by(Track.id).all()
    rows = {}
    for track, response in zip(tracks, build_track_responses(db, tracks)):
        cover = None
        if response.artwork_path:
            try:
                data = (home / "data" / response.artwork_path.lstrip("/")).read_bytes()
                cover = digests.get(hashlib.md5(data).hexdigest(), "other")
            except OSError:
                cover = "missing-file"
        rows[os.path.relpath(track.file_path, folder)] = {
            "title": response.title,
            "artist": response.artist,
            "album": response.album,
            "album_artist": response.album_artist,
            "track": response.track_number,
            "disc": response.disc_number,
            "year": response.year,
            "cover": cover,
            "credits": list(response.artists),
        }
    db.close()
    report[library.name] = {"rows": rows, "first": first, "second": second}

out.write_text(json.dumps(report, ensure_ascii=False, default=str))
