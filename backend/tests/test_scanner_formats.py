"""The scanner's score on libraries laid out at random.

`scanner_formats.py` makes libraries from pieces chosen at random (the
order of the fields in a name, what separates them, how tracks are
numbered, how the folders are shaped, which tags are there) in two parts.
The scanner was worked on against the *seen* part and never against the
*unseen* one, which is there to say whether what it learned is a reading
of names or a list of cases.

Both are held to what the scanner gets today. A song counts where what is
on disk settles what it is; the few where nothing does (two words either
side of a dash, no tags, no folder that says which is the artist) are
counted apart. The unseen part reports its totals and nothing else: reading
which of its songs went wrong, and fitting the scanner to them, would make
it one more list of cases.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import scanner_formats

TESTS = Path(__file__).resolve().parent

# Songs of the unseen part, of those the files settle, that come out wholly
# right today, and songs of it given an artist that is not theirs. Raise
# the first and lower the second when the scanner gets better.
UNSEEN_SETTLED_RIGHT = 1288
UNSEEN_WRONG_ARTISTS = 78


def _scan(root: Path, work: Path) -> dict:
    out = work / "report.json"
    env = dict(os.environ)
    env.pop("DATABASE_URL", None)
    env.pop("LEGACY_TAG_ENCODING", None)
    done = subprocess.run(
        [sys.executable, str(TESTS / "scanner_formats_run.py"), str(root), str(work), str(out)],
        env=env,
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert done.returncode == 0, done.stderr[-4000:]
    return json.loads(out.read_text())


def _score(part: str, tmp_path_factory) -> dict:
    root = tmp_path_factory.mktemp(f"formats-{part}")
    made = scanner_formats.build(root / "as-found", part)
    rows = _scan(root / "as-found", root / "work")
    # The same libraries with every file fully tagged: what the server
    # shows for a name it was told, which is what a name it read is held to.
    scanner_formats.build(root / "tagged", part, tagged=True)
    twin = _scan(root / "tagged", root / "work-tagged")
    return scanner_formats.score(made, rows, twin)


@pytest.fixture(scope="module")
def seen(tmp_path_factory):
    return _score("seen", tmp_path_factory)


@pytest.fixture(scope="module")
def unseen(tmp_path_factory):
    return _score("unseen", tmp_path_factory)


def test_every_song_the_files_settle_comes_out_right_in_the_seen_part(seen):
    settled = seen["settled"]
    wrong = [
        f"{miss['library']}/{miss['path']}: {miss['field']} is {miss['got']!r}, not {miss['want']!r}"
        for miss in seen["misses"]
    ]
    # (The misses listed include the songs nothing settles; the count does not.)
    assert settled["right"] == settled["total"], "\n".join(wrong[:40])


def test_no_song_of_the_seen_part_is_given_an_artist_that_is_not_its_own(seen):
    assert seen["wrong_artist"] == 0


def test_a_song_nothing_settles_is_left_without_an_artist_not_given_a_guess(seen):
    # 29 of the 1,423: all of them missing an artist, none of them wrong.
    assert seen["unsettled"] == seen["missing_artist"]


def test_the_unseen_part_holds_its_score(unseen):
    settled = unseen["settled"]
    assert settled["right"] >= UNSEEN_SETTLED_RIGHT, (
        f"{settled['right']} of {settled['total']} songs right in formats the scanner was not written for; "
        f"it was {UNSEEN_SETTLED_RIGHT}. (Totals only: do not read which.)"
    )


def test_the_unseen_part_is_given_no_more_wrong_artists(unseen):
    assert unseen["wrong_artist"] <= UNSEEN_WRONG_ARTISTS, (
        f"{unseen['wrong_artist']} songs given an artist that is not theirs; it was {UNSEEN_WRONG_ARTISTS}."
    )
