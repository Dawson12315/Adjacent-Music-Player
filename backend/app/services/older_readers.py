"""What builds before 27 Dec 2026 made of a tag, kept so that their work can
be told from a person's.

Those builds changed names in ways this one does not:

* they carried a list of artist and album names to show differently
  ("The Rolling Stones" as "Rolling Stones", an album "Recess" as
  "recess"). The list was written by hand for one library and applied to
  every library, where it was wrong as often as right;
* they took "(Instrumental)", "(A Capella)" and "(Live Version)" off the
  end of a title, which left a record's song and its instrumental under
  one name;
* they gave every all-lower-case artist capitals.

And builds before 31 Dec 2026 read a guest's credit in a title less well:
"Song Feat X" kept its credit, and "Song feat. X - Live" lost its "- Live"
with the guest.

And builds before 27 Dec 2026 read two numbers joined by a dash or a dot
as a disc and a track wherever in a file's name they stood, so a record
called "12:12", written "12-12" in its files' names, had every song on
disc 12.

Nothing here is applied to a file that is read today. It is only asked,
of a row from before scan records were kept, whether the name the row
shows is what such a build would have made of the file's tag
(`scanner.legacy_record`): if so the name is that build's work and not a
correction someone typed. A name the list changed is kept as it is, and
listed in Settings where it can be put back (`kept_names`); a name the
other two rules changed follows the file again when it is next re-read.
"""

import re
from typing import Optional

_VERSION_WORDS = [
    r"\s+\(instrumental\)",
    r"\s+\[instrumental\]",
    r"\s+\(a capella\)",
    r"\s+\[a capella\]",
    r"\s+\(acapella\)",
    r"\s+\[acapella\]",
    r"\s+\(live version\)",
    r"\s+\[live version\]",
]

_ARTIST_NAMES = {
    "Dj Snake": "DJ Snake",
    "Jid": "J.I.D",
    "Givēon": "Giveon",
    "Beyonce": "Beyoncé",
    "Bigxthaplug": "BigXthaPlug",
    "Bts": "BTS",
    "Nf": "NF",
    "Sza": "SZA",
    "Xxxtentacion": "XXXTentacion",
    "PartyNextDoor": "PARTYNEXTDOOR",
    "Partynextdoor": "PARTYNEXTDOOR",
    "The Black Eyed Peas": "Black Eyed Peas",
    "The Eagles": "Eagles",
    "The Red Hot Chili Peppers": "Red Hot Chili Peppers",
    "The Bee Gees": "Bee Gees",
    "The Rolling Stones": "Rolling Stones",
    "The Chainsmokers with Tritonal": "The Chainsmokers",
    "Brooks And Dunn": "Brooks & Dunn",
    "She And Him": "She & Him",
    "Of Mice And Men": "Of Mice & Men",
    "Calvin Harris And Ragnbone Man": "Calvin Harris & Rag'n'Bone Man",
    "Lady GaGa": "Lady Gaga",
    "Lana Del Ray": "Lana Del Rey",
    "Jason DeRulo": "Jason Derulo",
    "Jason Derülo": "Jason Derulo",
    "Jason Der�lo": "Jason Derulo",
    "Ke$ha": "Kesha",
    "Bring Me The Horizon": "Bring Me the Horizon",
    "Cage The Elephant": "Cage the Elephant",
    "Kings Of Leon": "Kings of Leon",
    "Motionless In White": "Motionless in White",
    "P!Nk": "P!nk",
    "We The Kings": "We the Kings",
    "Fred AgAin..": "Fred Again..",
    "Bangtan Boys": "BTS",
    "방탄소년단": "BTS",
    "Jason Derulo And Shouse": "Jason Derulo & Shouse",
    "David Guetta And Morten": "David Guetta & MORTEN",
    "David Guetta and MORTEN": "David Guetta & MORTEN",
    "David Guetta X Morten": "David Guetta & MORTEN",
    "David Guetta x MORTEN x Prophecy": "David Guetta & MORTEN",
    "Fred Again.. And The Blessed Madonna": "Fred Again.. & The Blessed Madonna",
    "Motionless In White, Crystal Joilena": "Motionless in White, Crystal Joilena",
    "Motionless In White, Kerli": "Motionless in White, Kerli",
    "We The Kings;Anna Maria Island": "We the Kings, Anna Maria Island",
    "We The Kings;Elena Coats": "We the Kings, Elena Coats",
    "A Boogie Wit da Hoodie": "A Boogie Wit Da Hoodie",
    "A Boogie wit da Hoodie": "A Boogie Wit Da Hoodie",
    "Ac-Dc": "AC/DC",
    "Acdc": "AC/DC",
    "Ac/Dc": "AC/DC",
    "AC DC": "AC/DC",
    "Ac Dc": "AC/DC",
    "AC-DC": "AC/DC",
    "ACDC": "AC/DC",
    "Alice In Chains": "Alice in Chains",
    "BONES & Dylan Ross": "Bones & Dylan Ross",
    "Bbno$;Yung Gravy": "bbno$ & Yung Gravy",
    "Bones, cat soup": "Bones & Cat Soup",
    "Bones, Lyson": "Bones & Lyson",
    "Calvin Harris X Rag'n'bone Man": "Calvin Harris & Rag'n'Bone Man",
    "Chance The Rapper": "Chance the Rapper",
    "DJ Snake, J Balvin": "DJ Snake & J Balvin",
    "David Guetta X Cedric Gervais": "David Guetta & Cedric Gervais",
    "David Guetta, Sia": "David Guetta & Sia",
    "David Guetta VS The Egg": "David Guetta vs. The Egg",
    "Diplo, SIDEPIECE": "Diplo & SIDEPIECE",
    "Foster The People": "Foster the People",
    "Fred again..": "Fred Again..",
    "J. Balvin": "J Balvin",
    "KiD CuDi": "Kid Cudi",
    "Kidrock": "Kid Rock",
    "MY Chemical Romance": "My Chemical Romance",
    "Meek Mills": "Meek Mill",
    "Nct Dream": "NCT Dream",
    "Onerepublic": "OneRepublic",
    "PARTYNEXTDOOR, Drake": "PARTYNEXTDOOR & Drake",
    "PARTYNEXTDOOR/Drake": "PARTYNEXTDOOR & Drake",
    "Panic! At the Disco": "Panic! At The Disco",
    "Panic! at the Disco": "Panic! At The Disco",
    "Paul Woolford, Diplo & Kareen Lomax": "Paul Woolford & Diplo & Kareen Lomax",
    "Post Malone, The Weeknd": "Post Malone & The Weeknd",
    "Reneé Rapp": "Renee Rapp",
    "Selena Gomez, Benny Blanco": "Selena Gomez & Benny Blanco",
    "Slaugher To Prevail": "Slaughter to Prevail",
    "Slaughter To Prevail": "Slaughter to Prevail",
    "System Of A Down": "System of a Down",
    "Tate Mcrae": "Tate McRae",
    "The Marías": "The Marias",
    "Tommy Richman, mynameisntjmack": "Tommy Richman & mynameisntjmack",
    "Ty Dolla Sign": "Ty Dolla $ign",
    "bbno$, Yung Gravy": "bbno$ & Yung Gravy",
    "Bbno$, Yung Gravy": "bbno$ & Yung Gravy",
}

_ALBUM_NAMES = {
    "AfterLife": "Afterlife",
    "BLOOM": "Bloom",
    "BULLY": "Bully",
    "BasketCase": "Basket Case",
    "Confessions Of A Dangerous Mind": "Confessions of a Dangerous Mind",
    "Hail To The King": "Hail to the King",
    "I HOPE YOU'RE HAPPY": "I Hope You're Happy",
    "InLovingMemory": "in loving memory",
    "Live At Billy Bob's Texas": "Live at Billy Bob's Texas",
    "NEVER ENOUGH": "Never Enough",
    "Recess": "recess",
    "SAVE ME": "Save Me",
    "TYCOON": "Tycoon",
    "To Plant A Seed": "To Plant a Seed",
    "This Ones For You": "This One's For You",
    "Tranquility Base Hotel + Casino": "Tranquility Base Hotel & Casino",
    "What I Do": "what i do",
    "CREEP": "Creep",
    "LosT": "Lost",
    "Whatever": "whatever",
    "Willow": "willow",
    "boom.": "boom",
}


def _spaced(value) -> str:
    return " ".join(str(value or "").split())


# How a guest's credit was taken off a title before 31 Dec 2026.
_OLDER_FEATURE_PATTERNS = [
    r"\s*\((?:feat\.?|ft\.?|featuring)\s+[^)]*\)",
    r"\s*\[(?:feat\.?|ft\.?|featuring)\s+[^\]]*\]",
    r"\s+(?:feat\.|ft\.|featuring)\s+[^()\[\]]+",
]


def older_credit_reading(tagged: Optional[str]) -> Optional[str]:
    """The title a build before 31 Dec 2026 made of a title tag."""
    if not tagged:
        return tagged
    cleaned = tagged.strip()
    for pattern in _OLDER_FEATURE_PATTERNS:
        cleaned = re.sub(pattern, " ", cleaned, flags=re.IGNORECASE)
    cleaned = _spaced(cleaned)
    cleaned = re.sub(r"\s+([\)\]])", r"\1", cleaned)
    cleaned = re.sub(r"\s*(?:\(\s*\)|\[\s*\])", "", cleaned).strip()
    return cleaned or _spaced(tagged)


def older_title(read: Optional[str]) -> Optional[str]:
    """The title an older build showed for one read as `read` today."""
    if not read:
        return read
    cleaned = read
    for pattern in _VERSION_WORDS:
        cleaned = re.sub(pattern, " ", cleaned, flags=re.IGNORECASE)
    return _spaced(cleaned) or read


def _capitalised(name: str) -> str:
    if name.islower():
        return " ".join(word[:1].upper() + word[1:] for word in name.split(" "))
    return name


def older_artists(names) -> dict[str, bool]:
    """The names an older build may have shown for an artist read as one
    of `names` today: each mapped to whether its list of names is what
    made the difference (True) or only its capitals (False)."""
    found: dict[str, bool] = {}
    for name in names:
        name = _spaced(name)
        if not name:
            continue
        capitalised = _capitalised(name)
        if capitalised != name:
            found.setdefault(capitalised, False)
        for candidate in (name, capitalised):
            listed = _ARTIST_NAMES.get(candidate)
            if listed and listed != name:
                found[listed] = True
    return found


def older_album(read: Optional[str]) -> Optional[str]:
    """The album an older build's list showed for one read as `read`
    today, or None when the list did not name it."""
    listed = _ALBUM_NAMES.get(_spaced(read))
    return listed if listed and listed != _spaced(read) else None


# A track number as a part of a file's name, as those builds read it: "7",
# "07", and "1-07" or "2.07" for a disc and a track.
_OLD_NUMBER_PART = re.compile(r"^(?:(\d{1,2})[-.])?(\d{1,3})\.?$")
_OLD_NUMBERED_STEM = re.compile(r"^(?:(\d{1,2})[-.])?(\d{1,3})(?:\.\s*|\)\s*|[-_]+\s*|\s+-\s+|\s+)\S.*$")


def older_name_disc(stem: str) -> Optional[int]:
    """The disc number a build before 27 Dec 2026 read off a file's name;
    None where it read none.

    The first part of the name (between " - ") that is a number, or two
    joined by a dash or a dot, was the track, and the first of the two
    the disc: "Marlow Finch - 2-07 - Salt", and just as readily "Marlow
    Finch - 12-12 - 01 - Salt" for a record called "12:12".
    """
    stem = (stem or "").strip()
    parts = [part.strip() for part in stem.split(" - ") if part.strip()]
    if len(parts) >= 2:
        for index, part in enumerate(parts):
            match = _OLD_NUMBER_PART.match(part)
            if not match:
                continue
            disc_text, number_text = match.groups()
            if index == 0 and len(number_text) == 3 and not number_text.startswith("0"):
                continue
            if not parts[index + 1 :]:
                continue
            return int(disc_text) if disc_text and int(disc_text) > 0 else None
        return None
    numbered = _OLD_NUMBERED_STEM.match(stem)
    if numbered and numbered.group(1) and int(numbered.group(1)) > 0:
        return int(numbered.group(1))
    return None
