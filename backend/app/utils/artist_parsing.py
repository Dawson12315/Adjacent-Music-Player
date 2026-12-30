import re
from typing import Optional, List

# Names that contain a separator and are one act. Splitting these made
# "Dunn", "Wind" and "The Creator" into artists of their own and removed the
# band from the index. Matched case-insensitively, whole string.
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
        held = _NAME_SUFFIX.sub(lambda match: _KEPT_COMMA + match.group(1), piece)
        parts.extend(part.replace(_KEPT_COMMA, ", ") for part in _SPLIT_PATTERN.split(held))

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


# "feat. X", "ft X", "featuring X" and the older "f/ X" and "w/ X".
_FEATURE_PATTERN = re.compile(
    r"[\(\[]?\s*(?:\b(?:feat\.?|ft\.?|featuring)\s+|(?<![^\s\(\[])[fw]/\s*)([^\)\]]+)[\)\]]?",
    flags=re.IGNORECASE,
)


def extract_featured_artists(text: Optional[str]) -> List[str]:
    """Every name after a feat./ft./featuring, wherever it sits in the text."""
    if not text:
        return []

    cleaned: List[str] = []
    seen: set[str] = set()

    for match in _FEATURE_PATTERN.findall(text):
        for part in re.split(r"\s*&\s*|\s*,\s*|\s+and\s+", match, flags=re.IGNORECASE):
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
