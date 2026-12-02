"""Where each letter starts in a list sorted by name.

A television has no scroll bar to drag and no keyboard to type a letter on:
getting to the Ms in five thousand albums is five thousand presses of the
remote. Its A to Z strip needs to know, for each letter, how far down the
list that letter begins, and it needs that in one answer, not by reading
the list to find out.

The positions are positions in the list as the server orders it. So the
names are passed in that order, whatever the database's idea of
alphabetical is, and nothing here sorts.
"""

import unicodedata

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
OTHER = "#"


def section_of(name: str | None) -> str | None:
    """The section a name files under: its first letter, or "#".

    An accented first letter files under the letter it is an accent on
    (Édith under E), which is where a database that sorts by language puts
    her. A name with nothing in it files nowhere.
    """
    first = (name or "").strip()[:1]
    if not first:
        return None
    plain = unicodedata.normalize("NFKD", first)[:1].upper()
    return plain if plain in LETTERS else OTHER


def letter_index(names) -> dict[str, int]:
    """{section: position of the first name in it}, for the sections that have one."""
    found: dict[str, int] = {}
    for position, name in enumerate(names):
        section = section_of(name)
        if section is not None and section not in found:
            found[section] = position
    return found
