"""The order a scan meets the folders of a library in.

A disk lists a folder in whatever order it likes: one by name, another by
a hash of the name, so the same library is walked differently on two
machines. A reading that rests on which folder came first is right on one
of them and wrong on the other, and a test of it passes or fails by where
it happened to run. (2 Jan 2027: a check that had passed for weeks failed
on the machine that builds the release, on a reading that was wrong in the
build before it too.)

`list_folders_by_name` takes the disk's order out of a test. The whole
suite can be run with it, forwards or backwards, by setting
SCAN_WALK_ORDER (conftest.py); the two runs the release is checked by use
one each.
"""

from pathlib import Path


def list_folders_by_name(monkeypatch, backwards: bool = False) -> None:
    """Have a scan meet a library's folders in name order, or in that
    order backwards: a folder's entries together, then each folder inside
    it, as the walk of a real disk hands them over."""
    listed = Path.rglob

    def rglob(self, pattern, **options):
        if pattern != "*":
            return listed(self, pattern, **options)

        def walk(folder):
            try:
                entries = sorted(folder.iterdir(), key=lambda entry: entry.name, reverse=backwards)
            except OSError:
                return
            yield from entries
            for entry in entries:
                if entry.is_dir() and not entry.is_symlink():
                    yield from walk(entry)

        return walk(self)

    monkeypatch.setattr(Path, "rglob", rglob)
