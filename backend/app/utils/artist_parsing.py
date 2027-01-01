import re
from typing import Optional, List

# Names that contain a separator and are one act. Splitting these made
# "Dunn", "Wind" and "The Creator" into artists of their own and removed the
# band from the index. Matched case-insensitively: the whole of an artist
# field, or a name inside a list of them ("Hale & Wren, Ada Vale").
#
# This list is the one place the scanner goes by names it was given. A
# name that is not on it is one act only by its shape (a leader and "his"
# band) or, for a guest, by the library having an artist of that name.
_PROTECTED_AS_WRITTEN = (
    "Brooks & Dunn",
    "Earth, Wind & Fire",
    "Tyler, The Creator",
    "Simon & Garfunkel",
    "Hall & Oates",
    "Daryl Hall & John Oates",
    "Mumford & Sons",
    "Of Mice & Men",
    "She & Him",
    "Crosby, Stills & Nash",
    "Crosby, Stills, Nash & Young",
    "Emerson, Lake & Palmer",
    "Peter, Paul and Mary",
    "Peter, Paul & Mary",
    "Belle & Sebastian",
    "Belle and Sebastian",
    "Salt-N-Pepa",
    "Ike & Tina Turner",
    "Sonny & Cher",
    "Captain & Tennille",
    "Big & Rich",
    "Montgomery Gentry",
    "Florida Georgia Line",
    "Dan + Shay",
    "Zac Brown Band",
    "Sam & Dave",
    "Chas & Dave",
    "Iron & Wine",
    "Angus & Julia Stone",
    "Kool & The Gang",
    "Huey Lewis & The News",
    "Tom Petty & The Heartbreakers",
    "Bob Marley & The Wailers",
    "Nick Cave & The Bad Seeds",
    "Florence + The Machine",
    "Florence & The Machine",
    "Bruce Springsteen & The E Street Band",
    "Katrina & The Waves",
    "Prince & The Revolution",
    "Sly & The Family Stone",
    "Martha & The Vandellas",
    "Gladys Knight & The Pips",
    "Echo & The Bunnymen",
    "Derek & The Dominos",
    "Bill Haley & His Comets",
    "Elvis Costello & The Attractions",
    "Booker T. & The M.G.'s",
    "Marvin Gaye & Tammi Terrell",
    "Calvin Harris & Rag'n'Bone Man",
    "Mike & The Mechanics",
    "Toots & The Maytals",
    "Junior Senior",
    # Added 15 Oct 2026: acts the separators were cutting in two.
    "AC/DC",
    "Maddie & Tae",
    "Blood, Sweat & Tears",
    "Hootie & The Blowfish",
    "Lil Jon & The East Side Boyz",
    "KC & The Sunshine Band",
    "Joan Jett & The Blackhearts",
    "George Thorogood & The Destroyers",
    "Bob Seger & The Silver Bullet Band",
    "Southside Johnny & The Asbury Jukes",
    "Big Head Todd & The Monsters",
    "Diana Ross & The Supremes",
    "Smokey Robinson & The Miracles",
    "Martha Reeves & The Vandellas",
    "Jr. Walker & The All Stars",
    "Harold Melvin & The Blue Notes",
    "Frankie Valli & The Four Seasons",
    "Little Anthony & The Imperials",
    "Dion & The Belmonts",
    "Frankie Lymon & The Teenagers",
    "Danny & The Juniors",
    "Buddy Holly & The Crickets",
    "Gene Vincent & His Blue Caps",
    "Sam The Sham & The Pharaohs",
    "Tommy James & The Shondells",
    "Gary Puckett & The Union Gap",
    "Mitch Ryder & The Detroit Wheels",
    "Paul Revere & The Raiders",
    "Jay & The Americans",
    "Country Joe & The Fish",
    "Big Brother & The Holding Company",
    "Graham Parker & The Rumour",
    "Lloyd Cole & The Commotions",
    "Adam & The Ants",
    "Siouxsie & The Banshees",
    "Prince & The New Power Generation",
    "Me First & The Gimme Gimmes",
    "Noah & The Whale",
    "Marina & The Diamonds",
    "Edward Sharpe & The Magnetic Zeros",
    "Nathaniel Rateliff & The Night Sweats",
    "The Mamas & The Papas",
    "Puff Daddy & The Family",
    "Eric B. & Rakim",
    "Pete Rock & CL Smooth",
    "Pete Rock & C.L. Smooth",
    "DJ Jazzy Jeff & The Fresh Prince",
    "Rob Base & DJ E-Z Rock",
    "Nice & Smooth",
    "8Ball & MJG",
    "Method Man & Redman",
    "K-Ci & JoJo",
    "Zapp & Roger",
    "Womack & Womack",
    "Ashford & Simpson",
    "Peaches & Herb",
    "McFadden & Whitehead",
    "Yarbrough & Peoples",
    "René & Angela",
    "Mel & Kim",
    "Loggins & Messina",
    "Seals & Crofts",
    "England Dan & John Ford Coley",
    "Brewer & Shipley",
    "Zager & Evans",
    "Jan & Dean",
    "Peter & Gordon",
    "Chad & Jeremy",
    "Flatt & Scruggs",
    "Rodgers & Hammerstein",
    "Gilbert & Sullivan",
    "Lerner & Loewe",
    # Added 25 Dec 2026.
    "Years & Years",
    "Above & Beyond",
    "Chase & Status",
    "Macklemore & Ryan Lewis",
    "Sérgio Mendes & Brasil '66",
    "Selena Gomez & The Scene",
    "Dimitri Vegas & Like Mike",
    "Aly & AJ",
    "Tegan & Sara",
    "Matt & Kim",
    "Up, Bustle & Out",
    "Gerry & The Pacemakers",
    "Iggy & The Stooges",
    "Neil Young & Crazy Horse",
    "Ian Dury & The Blockheads",
    "Kid Creole & The Coconuts",
    "St. Paul & The Broken Bones",
    "Grace Potter & The Nocturnals",
    "Ben Harper & The Innocent Criminals",
    "Josh Homme & The Eagles of Death Metal",
    "Bob Wills & His Texas Playboys",
    "Zion & Lennox",
    "Wisin & Yandel",
    "Jowell & Randy",
    "Alexis & Fido",
    "Jesse & Joy",
    "Dan & Shay",
)

PROTECTED_ARTIST_NAMES = {name.casefold() for name in _PROTECTED_AS_WRITTEN}

# What separates credited artists. Slashes and semicolons always do; commas
# and ampersands do unless the whole string is a protected name.
_SPLIT_PATTERN = re.compile(r"\s*;\s*|\s*/\s*|\s*&\s*|\s*,\s*")
_HARD_SPLIT_PATTERN = re.compile(r"\s*;\s*|\s*/\s*")

# "Louis Armstrong & His All Stars", "Bill Haley and His Comets": a backing
# band belongs to the act's name.
_BACKING_BAND = re.compile(r"\S\s*(?:&|\band)\s+(?:his|her|their)\s+\S", flags=re.IGNORECASE)


# "Beatles, The", "Rolling Stones, The".
_FILED_UNDER_THE = re.compile(r"^([^,&]+),\s*the$", flags=re.IGNORECASE)

# "Sammy Davis, Jr.", "Harry Connick, Jr": what follows that comma is the
# end of a man's name, not another artist.
_NAME_SUFFIX = re.compile(
    r"(?<=\S)\s*,\s*((?:jr|sr)\.?|ii|iii|iv)(?=\s*(?:$|[,;/&]|\band\b))", flags=re.IGNORECASE
)
_KEPT_COMMA = "\x00"


def _shape(name: str) -> str:
    """A name with its punctuation and spacing gone and "&" read as "and":
    "Earth Wind & Fire" and "Earth, Wind and Fire" have one shape."""
    return re.sub(r"[^a-z0-9]+", "", name.casefold().replace("&", " and "))


def _protected_spellings() -> dict[str, str]:
    spellings: dict[str, str] = {}
    # The names as written in the list above, by shape; the first spelling
    # of a shape is the one handed back.
    for name in _PROTECTED_AS_WRITTEN:
        spellings.setdefault(_shape(name), name)
    return spellings


def protected_spelling(name: str) -> Optional[str]:
    """The protected act a string is a loose spelling of, if it is one:
    "Earth Wind & Fire" -> "Earth, Wind & Fire". Only asked of a string that
    would otherwise be cut at a separator."""
    return _PROTECTED_BY_SHAPE.get(_shape(name))


def is_one_act(name: str) -> bool:
    """Whether a string with an ampersand in it is plainly one act: a leader
    and "his" band. (A name twice over is not: "Lil Wayne & LiL Wayne" is a
    tag that names its artist twice; Years & Years is on the list above.)"""
    return bool(_BACKING_BAND.search(name))


def split_artist_names(artist_value: Optional[str]) -> List[str]:
    if not artist_value:
        return []

    raw_value = artist_value.strip()
    if not raw_value:
        return []

    if raw_value.casefold() in PROTECTED_ARTIST_NAMES:
        return [raw_value]

    whole = protected_spelling(raw_value) if _SPLIT_PATTERN.search(raw_value) else None
    if whole:
        return [whole]

    parts: List[str] = []
    # Split on the separators that never sit inside a name first, then
    # decide about commas and ampersands per piece.
    for piece in _HARD_SPLIT_PATTERN.split(raw_value):
        piece = piece.strip()
        if not piece:
            continue
        if piece.casefold() in PROTECTED_ARTIST_NAMES:
            parts.append(piece)
            continue
        if _SPLIT_PATTERN.search(piece):
            known = protected_spelling(piece)
            if known:
                parts.append(known)
                continue
            if is_one_act(piece):
                parts.append(piece)
                continue
        filed = _FILED_UNDER_THE.match(piece)
        if filed:
            # "Beatles, The": how a shelf files The Beatles.
            parts.append(f"The {filed.group(1).strip()}")
            continue
        # What is left is a list. A name inside it that is one act is one
        # act there too: "Hale & Wren, Ada Vale" is two names, not three.
        parts.extend(_names_between(piece, _SPLIT_PATTERN))

    cleaned: List[str] = []
    seen: set[str] = set()

    for part in parts:
        name = part.strip()
        if not name:
            continue

        dedupe_key = name.casefold()
        if dedupe_key in seen:
            continue

        seen.add(dedupe_key)
        cleaned.append(name)

    return cleaned


# Between the names of a guest list: what `_SPLIT_PATTERN` cuts at, and the
# words such a list is written with: "A, B and C", "A, B, and C", "A w/ B".
# An "and" before "the", "his", "her" or "their" is left alone: what follows
# is the band of whoever stands before it ("Ada Vale and the Low Tide").
_GUEST_SEPARATOR = re.compile(
    r"\s+w/\s*|\s*[;/]\s*|\s*&\s*|\s*,\s*(?:and\s+)?|\s+and\s+(?!(?:the|his|her|their)\s)",
    flags=re.IGNORECASE,
)
# A list longer than this is not searched for names that span a separator:
# every stretch of it would be tried, and no list of guests is that long.
_LONGEST_SEARCHED_LIST = 24


def _with_its_letter(text: str, spans: List[tuple[int, int]], known=None) -> List[tuple[int, int]]:
    """The spans of a list, without a cut made before a single letter by
    "and" or "&": "Tides and I" is a name that ends in a word. The letter
    is an act of its own where the library has an artist of that name."""
    joined: List[tuple[int, int]] = []
    for start, end in spans:
        if joined and end - start == 1 and text[start].isalpha():
            between = text[joined[-1][1] : start].strip().casefold()
            if between in ("and", "&") and not (known is not None and known(text[start:end])):
                joined[-1] = (joined[-1][0], end)
                continue
        joined.append((start, end))
    return joined


def _one_act_of(candidate: str, pieces: int, known=None) -> Optional[str]:
    """The one act a stretch of a list is, or None: a name on the list at
    the top of this file, one with the shape of one (a leader and "his"
    band, "Beatles, The"), or an artist the library has (`known`)."""
    if candidate.casefold() in PROTECTED_ARTIST_NAMES:
        return candidate
    spelled = protected_spelling(candidate)
    if spelled:
        return spelled
    filed = _FILED_UNDER_THE.match(candidate)
    if filed:
        return f"The {filed.group(1).strip()}"
    if pieces == 2 and is_one_act(candidate):
        return candidate
    if known is not None and known(candidate):
        return candidate
    return None


def _names_between(text: str, separator, known=None, letters: bool = False) -> List[str]:
    """The names of a list cut at `separator`, each as it is written. A
    stretch of the list that is one act (`_one_act_of`) is one name, the
    longest such stretch first; "Jr." stays with the name it ends."""
    held = _NAME_SUFFIX.sub(lambda match: _KEPT_COMMA + match.group(1), text)
    spans: List[tuple[int, int]] = []
    start = 0
    for match in separator.finditer(held):
        if match.start() > start:
            spans.append((start, match.start()))
        start = match.end()
    if start < len(held):
        spans.append((start, len(held)))
    if letters:
        spans = _with_its_letter(held, spans, known)

    names: List[str] = []
    index = 0
    searched = len(spans) <= _LONGEST_SEARCHED_LIST
    while index < len(spans):
        taken = None
        if searched:
            for last in range(len(spans) - 1, index, -1):
                stretch = held[spans[index][0] : spans[last][1]].replace(_KEPT_COMMA, ", ")
                taken = _one_act_of(stretch, last - index + 1, known)
                if taken:
                    index = last + 1
                    break
        if not taken:
            taken = held[spans[index][0] : spans[index][1]].replace(_KEPT_COMMA, ", ")
            index += 1
        names.append(taken)
    return names


def split_guest_names(text: Optional[str], known=None) -> List[str]:
    """The acts a list of guests names, each as it is written.

    A guest list is written with more than an artist field is ("A, B and
    C", "A w/ B"), so it is cut at more; and a name inside it that holds a
    separator of its own is one act all the same: "Tyler, The Creator &
    Ada Vale" is two names, not three. Such a name is known by the list
    above, by its shape (a leader and "his" band, "Jr."), or by the library
    having an artist of that name: `known` answers that for a name, when
    whoever calls has a library to ask.
    """
    raw = (text or "").strip().strip(",;&").strip()
    if not raw:
        return []

    cleaned: List[str] = []
    seen: set[str] = set()
    for name in _names_between(raw, _GUEST_SEPARATOR, known, letters=True):
        name = name.strip()
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        cleaned.append(name)
    return cleaned


# "feat. X", "ft X", "featuring X" and the older "f/ X" and "w/ X".
_FEATURE_PATTERN = re.compile(
    r"[\(\[]?\s*(?:\b(?:feat\.?|ft\.?|featuring)\s+|(?<![^\s\(\[])[fw]/\s*)([^\)\]]+)[\)\]]?",
    flags=re.IGNORECASE,
)


def extract_featured_artists(text: Optional[str], known=None) -> List[str]:
    """Every name after a feat./ft./featuring, wherever it sits in the text."""
    if not text:
        return []

    cleaned: List[str] = []
    seen: set[str] = set()

    for match in _FEATURE_PATTERN.findall(text):
        for part in split_guest_names(match, known):
            name = part.strip()
            if not name:
                continue

            dedupe_key = name.casefold()
            if dedupe_key in seen:
                continue

            seen.add(dedupe_key)
            cleaned.append(name)

    return cleaned


_PROTECTED_BY_SHAPE = _protected_spellings()


# A known name with a character no file name can hold is written on disk
# with something in its place, or with nothing: "AC_DC", "AC-DC", "AC DC",
# "ACDC". Read back, it is the name again.
_UNWRITABLE = set('/\\:*?"<>|')


def _letters(name: str) -> str:
    return "".join(char for char in name.casefold() if char.isalnum())


_KNOWN_UNWRITABLE = {
    _letters(name): name for name in _PROTECTED_AS_WRITTEN if any(char in _UNWRITABLE for char in name)
}


def as_known(name: str) -> str:
    """The known name this is a file-name spelling of, or the name itself."""
    return _KNOWN_UNWRITABLE.get(_letters(name), name)
