"""The scanner's score on the corpus of untidy libraries.

`scanner_corpus.py` describes eleven small libraries — tagged well, loose
downloads, folders with no tags, multi-disc sets, compilations, guest
credits, half-tagged albums, old encodings, spelling variants, copies and
files that say nothing — and what each of their songs is. This builds them
from the blank fixtures, scans each into an empty database, and holds the
scanner to what it gets right today.

When a change makes the scanner better, the misses below shrink and the
test says so; when one makes it worse, it says which song.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import scanner_corpus

TESTS = Path(__file__).resolve().parent

# What the scanner is known not to get, and why. Everything else is right.
KNOWN_MISSES = {
    # "Adele-Hello": nothing in the name says which side of the hyphen is
    # the artist, or that it is not one word ("Self-Esteem").
    ("loose", "Adele-Hello.mp3"),
    # Tags in a code page that cannot be told from Western text by looking.
    # Solved by setting LEGACY_TAG_ENCODING (see the test below).
    ("encodings", "a/qilixiang.mp3"),
    ("encodings", "a/automatic.mp3"),
}


def _scan_corpus(root: Path, work: Path, env_extra: dict | None = None) -> dict:
    out = work / "report.json"
    env = dict(os.environ)
    # The corpus is scored as an install with nothing set would read it.
    env.pop("DATABASE_URL", None)
    env.pop("LEGACY_TAG_ENCODING", None)
    env.update(env_extra or {})
    done = subprocess.run(
        [sys.executable, str(TESTS / "scanner_corpus_run.py"), str(root), str(work), str(out)],
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert done.returncode == 0, done.stderr[-4000:]
    return json.loads(out.read_text())


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("corpus")
    scanner_corpus.build(root)
    return root


@pytest.fixture(scope="module")
def report(corpus, tmp_path_factory):
    return _scan_corpus(corpus, tmp_path_factory.mktemp("corpus-work"))


def _wrong_songs(report: dict) -> set[tuple[str, str]]:
    wrong = set()
    for library in scanner_corpus.LIBRARIES:
        result = scanner_corpus.score_library(library, report[library.name]["rows"])
        wrong |= {(library.name, miss["path"]) for miss in result["misses"]}
    return wrong


def test_every_song_but_the_known_few_comes_out_right(report):
    wrong = _wrong_songs(report)
    newly_wrong = wrong - KNOWN_MISSES
    details = []
    for library in scanner_corpus.LIBRARIES:
        result = scanner_corpus.score_library(library, report[library.name]["rows"])
        details += [
            f"{library.name}: {miss['path']} {miss['field']} want={miss['want']!r} got={miss['got']!r}"
            for miss in result["misses"]
            if (library.name, miss["path"]) in newly_wrong
        ]
    assert not newly_wrong, "\n".join(details)
    assert KNOWN_MISSES - wrong == set(), "a known miss is now right: take it off the list"

    total = sum(len(library.songs) for library in scanner_corpus.LIBRARIES)
    assert total - len(wrong) == total - len(KNOWN_MISSES)


def test_each_library_lists_the_albums_and_artists_it_holds(report):
    """No record split in two and no artist twice under two spellings."""
    for name in ("folders", "discs", "compilations", "credits", "partial", "variants", "duplicates"):
        result = scanner_corpus.score_library(scanner_corpus.BY_NAME[name], report[name]["rows"])
        assert result["albums"]["got"] == result["albums"]["want"], name
        assert result["artists"]["got"] == result["artists"]["want"], name


def test_a_library_tagged_well_is_read_as_its_tags_say(report):
    result = scanner_corpus.score_library(scanner_corpus.TIDY, report["tidy"]["rows"])
    assert result["misses"] == []


def test_a_second_scan_changes_nothing(report):
    for name, result in report.items():
        again = result["second"]
        quiet = {key: value for key, value in again.items() if key not in ("files_seen", "copies_skipped")}
        assert not any(
            value for key, value in quiet.items() if key != "respelled"
        ), (name, again)
        assert again["respelled"] == {"artists": 0, "albums": 0}, name
        # Copies are passed over again, not imported on the second look.
        assert again["copies_skipped"] == result["first"]["copies_skipped"], name


def test_copies_are_passed_over_and_said_so(report):
    assert report["duplicates"]["first"]["copies_skipped"] == 5
    assert report["duplicates"]["first"]["added"] == 6
    assert report["loose"]["first"]["copies_skipped"] == 1


def test_a_named_code_page_reads_the_tags_that_cannot_be_guessed(corpus, tmp_path):
    """LEGACY_TAG_ENCODING=gbk reads the Chinese tags and leaves every
    Western one as it was. (It outranks the guess that reads old Russian
    tags: an install that names a code page has said what its old tags are.)"""
    report = _scan_corpus(corpus, tmp_path, {"LEGACY_TAG_ENCODING": "gbk"})
    rows = report["encodings"]["rows"]
    assert (rows["a/qilixiang.mp3"]["title"], rows["a/qilixiang.mp3"]["artist"]) == ("七里香", "周杰伦")
    assert rows["a/feelgood.mp3"]["artist"] == "Mötley Crüe"
    assert rows["a/vie-en-rose.mp3"]["artist"] == "Édith Piaf"
    # Tags that were already Unicode are never touched by it.
    result = scanner_corpus.score_library(scanner_corpus.TIDY, report["tidy"]["rows"])
    assert result["misses"] == []
