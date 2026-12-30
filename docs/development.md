# Local development

[← Back to the README](../README.md)

The [deploy guides](deploy/) run the published containers. To run from source, you need
both services up at once — the web app talks to the API over HTTP, so a web server on
its own just shows "Could not reach the server".

**Both at once (recommended):**

```bash
./scripts/dev.sh
# or, equivalently:
cd frontend && npm run dev:all
```

That starts the API on `:8000` and the web app on `:5173`, prefixes their logs so you
can tell them apart, and stops both on Ctrl+C. Override ports with
`API_PORT=8010 WEB_PORT=5180 ./scripts/dev.sh`.

**Or separately, in two terminals:**

```bash
# Terminal 1 — API
cd backend && .venv/bin/python -m uvicorn app.main:app --reload --port 8000

# Terminal 2 — web app
cd frontend && npm run dev
```

Then open `http://localhost:5173`. Interactive API docs are at `http://localhost:8000/docs`.

## First-time setup

```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cd frontend && npm install
```

`backend/.env` controls the API. `MUSIC_LIBRARY_PATH` must point at a directory that
actually exists, or scanning finds nothing and playback returns 404 for every track —
browsing and insights still work off the indexed database.

## Checks

```bash
cd frontend
npm run test    # unit + integration suite
npm run lint
npm run build
```

## How a file becomes a track

`backend/app/services/track_resolution.py` is the one place that decides a
track's title, artist, album and credits, for new imports and re-reads alike.
The order of trust, for every field: the tag, then the file's name, then its
folders.

- Tags are read by `tag_reader.py`, the server's own reader (it depends on
  nothing and never opens a file to write), which hands MP3, FLAC, M4A, OGG,
  Opus, WAV, AIFF and WMA tags over under the same names. Multi-valued artist
  and genre tags are joined with `; ` and split again by the normaliser. A
  missing tag is `None`, never the filename. The tests write their tags with
  `tests/tag_writer.py`; no tagging library is installed, for the server or
  for the tests.
- The name reader (`filename_metadata.py`) has no list of formats. A name is
  cut into fields wherever something separates them, and what each field is
  (artist, album, title, number, year) is decided from everything there is:
  the names beside it, the folders above, the tags of the files in the
  folder, and the artists the library's tagged files already have. Where
  only the order of the fields decides, the row's scan record says
  "filename order".
- Folders are read by the same module: `Artist/Album (Year)/[Disc 2]/file`,
  `Artist - Album`, and which folders name nothing (shelves, download
  folders, a device's own folders).
- `library_grouping.py` runs after the walk, over the folders it touched:
  spellings, one album under one album artist (a record whose songs are
  all by one artist is theirs, whatever calls it a compilation),
  `separate_releases` (two folders that claim the same places of one
  album are two releases) and `settle_places` (no two songs of a record
  in one place: the numbers in the names where the tags clash, a record
  tagged by its sides counted through). Each pass changes only what the
  scanner set and writes what it did into the row's scan record. What the
  passes need of a file beside the fields it gave (the number in its name,
  the side its tag names, the record its folder names, the disc its folder
  is) is kept in the record under `_seen`.
- The reader carries no list of names to show differently. The list that
  builds before 27 Dec 2026 applied lives in `older_readers.py`, where it
  is only used to tell an older build's work from a person's
  (`scanner.legacy_record`). A name it changed is marked `renamed` in the
  row's record (artist, album, and the album artist where the record is
  that artist's), kept through re-reads, and listed and put back by
  `kept_names.py` (`GET /api/scan/kept-names`,
  `POST /api/scan/kept-names/put-back`, API 29). The whole-library cases
  are in `tests/test_scanner_whole_library.py`.
- `SCAN_VERSION` goes up when the reader takes something it did not take
  before; rows of an older version are read once more as a scan passes
  them (mode "top-up": gaps are filled, names are not changed).
- `metadata_lookup.py` fills what none of that gave from MusicBrainz, when
  an admin has switched it on. It never changes a field that came from the
  file, and every field it sets can be listed and put back
  (`GET /api/scan/lookups`, `POST /api/scan/lookups/undo`). Its tests answer
  for MusicBrainz themselves; no test uses the network.

### Measuring the reader

A change to the reader is judged by numbers, not by the case that prompted
it:

- `tests/test_scanner_corpus.py`: eleven designed libraries (well tagged,
  loose downloads, no tags, box sets, compilations, old encodings …) with
  the few known misses listed by name. A new miss fails the test.
- `tests/test_scanner_formats.py`: libraries laid out at random, in a *seen*
  part the reader was worked on and an *unseen* part whose misses are never
  read: only its totals are held. If a change helps the seen part and not
  the unseen one, it is a list of cases, not a reading.
- `tests/test_scanner_unshown.py`, `tests/test_scanner_unshown_second.py`,
  `tests/test_scanner_unshown_third.py`, `tests/test_scanner_unshown_fourth.py`,
  `tests/test_scanner_unshown_fifth.py`:
  the rules that came from sets of
  real-world naming conventions written by someone who had not seen the
  scanner. Each rule stands beside the name that looks the same and must be
  left alone. A set is scanned once before anyone reads it; that first
  score is the honest one, and once a set has been read it only guards
  against going backwards. The scores, and those of a sixth set (two
  halves, each scanned once and never read), are in
  [How Adjacent reads your library](library-scan.md#how-well-it-does).

A rule written for one layout does not belong in the reader. Ask what the
name says that a person would go by, and whether the same name could mean
something else in another folder.

To see how one file would be imported:

```bash
cd backend && .venv/bin/python -m app.scripts.debug_metadata_resolution "/music/Artist/Album/07 - Title.flac"
```

Rows the old reader misread (an artist that is a bare number, no artist at
all, an `.m4a` with no tags recorded) are re-read by the scanner on its next
walk. To do the whole library at once instead:

```bash
cd backend && .venv/bin/python -m app.scripts.backfill_filename_metadata
```

It re-reads only those rows from their files; every other row is re-resolved
from the tags it already stored. Genres are left alone.

## Track durations

Durations are read from file tags during a scan. To fill them in for tracks that were
indexed before that existed:

```bash
cd backend && .venv/bin/python -m app.scripts.backfill_durations
```

It needs the music volume mounted, and skips files it cannot find.
