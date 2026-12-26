"""Scan every library under a folder with the scanner and write down what
the API would report for each track.

    scanner_formats_run.py <root> <work folder> <out.json>

Run by test_scanner_formats.py in a process of its own, for the reasons
scanner_corpus_run.py gives: an empty scratch SQLite database per library,
whatever engine the rest of the suite runs on, and never the network.
"""

import json
import os
import sys
from pathlib import Path

root, work, out = (Path(value) for value in sys.argv[1:4])
work.mkdir(parents=True, exist_ok=True)

os.environ["DATABASE_URL"] = f"sqlite:///{work}/formats.db"
os.environ.setdefault("AUTH_SECRET_KEY", "adjacent-test-secret-key-0123456789abcdef")
os.environ.setdefault("SETUP_TOKEN", "adjacent-test-setup-token")
os.environ.setdefault("APP_ENV", "development")
os.environ["MUSIC_LIBRARY_PATH"] = str(root)
os.environ.pop("LEGACY_TAG_ENCODING", None)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: E402,F401
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models.track import Track  # noqa: E402
from app.services import scanner  # noqa: E402
from app.services.track_responses import build_track_responses  # noqa: E402

# Never the network from a test.
scanner.start_musicbrainz_backfill_background = lambda: False

report = {}
for folder in sorted(path for path in root.iterdir() if path.is_dir()):
    home = work / folder.name
    home.mkdir(parents=True, exist_ok=True)
    # Covers are kept under the working directory, like every upload.
    os.chdir(home)
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    # Twice, as a library is: the second scan must change nothing.
    scanner.scan_directory(str(folder), limit=100000)
    scanner.scan_directory(str(folder), limit=100000)
    db = SessionLocal()
    tracks = db.query(Track).order_by(Track.id).all()
    rows = {}
    for track, response in zip(tracks, build_track_responses(db, tracks)):
        rows[os.path.relpath(track.file_path, folder)] = {
            "title": response.title,
            "artist": response.artist,
            "album": response.album,
            "album_artist": response.album_artist,
            "track": response.track_number,
            "disc": response.disc_number,
            "year": response.year,
        }
    db.close()
    report[folder.name] = rows

out.write_text(json.dumps(report, ensure_ascii=False, default=str))
