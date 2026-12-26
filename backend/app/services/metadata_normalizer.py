import re
from typing import Optional, List

from app.utils.artist_parsing import extract_featured_artists, split_artist_names
from app.services.genre_normalizer import normalize_genre
from app.utils.genre_parsing import split_genre_names


# A feature credit in a title, in the forms taggers actually write: "(feat.
# X)", "(feat X)", "[ft. X]", "(featuring X)", and the bare "Title feat. X"
# and "Title ft. X" with nothing around them. The bare form stops at a
# bracket so "Song feat. X (Remix)" keeps its "(Remix)". The credit itself
# is not lost: raw_title keeps it, and the enrichment reads it from there.
FEATURE_PATTERNS = [
    r"\s*\((?:feat\.?|ft\.?|featuring)\s+[^)]*\)",
    r"\s*\[(?:feat\.?|ft\.?|featuring)\s+[^\]]*\]",
    r"\s+(?:feat\.|ft\.|featuring)\s+[^()\[\]]+",
]

EXTRA_TITLE_PATTERNS = [
    r"\s+\(instrumental\)",
    r"\s+\[instrumental\]",
    r"\s+\(a capella\)",
    r"\s+\[a capella\]",
    r"\s+\(acapella\)",
    r"\s+\[acapella\]",
    r"\s+\(live version\)",
    r"\s+\[live version\]",
]

ALBUM_SUFFIX_PATTERNS = [
    r"\s*-\s*single$",
    r"\s*-\s*ep$",
]

ARTIST_ALIASES = {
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

ALBUM_ALIASES = {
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

# Acts that write their name without capitals. An all-lower-case name is
# otherwise taken for one typed in a hurry and given capitals.
LOWERCASE_ACTS = {
    "a-ha", "deadmau5", "will.i.am", "k.d. lang", "blackbear", "gnash",
    "mxmtoon", "girl in red", "bbno$", "fun.", "half·alive",
    "boygenius", "clipping.", "dvsn", "letlive.", "iann dior",
    "lovelytheband", "mgk", "glaive", "ericdoa", "underscores", "brakence",
    "aldn", "keshi",
}


def _collapse_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def normalize_artist(value: Optional[str]) -> Optional[str]:
    if not value:
        return value

    cleaned = value.strip()

    # remove bracketed featured artist expressions
    cleaned = re.sub(r"\s+\(feat\.[^)]+\)", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+\(ft\.[^)]+\)", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+\[feat\.[^\]]+\]", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+\[ft\.[^\]]+\]", "", cleaned, flags=re.IGNORECASE)

    # remove inline featured artist expressions
    cleaned = re.sub(r"\s+feat\.?\s+.*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+ft\.?\s+.*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+featuring\s+.*$", "", cleaned, flags=re.IGNORECASE)
    # The older "Dr. Dre f/ Snoop Dogg" and "A w/ B".
    cleaned = re.sub(r"\s+[fw]/\s*\S.*$", "", cleaned, flags=re.IGNORECASE)
    # "Timbaland (feat OneRepublic)", "Eminem Feat Dido": the same without a dot.
    cleaned = re.sub(r"\s+[\(\[](?:feat|ft|featuring)\s+[^\)\]]+[\)\]]", "", cleaned, flags=re.IGNORECASE)

    cleaned = cleaned.replace("_", " ")
    cleaned = cleaned.replace("&", " & ")
    cleaned = _collapse_spaces(cleaned)

    # apply full-string alias cleanup first
    cleaned = ARTIST_ALIASES.get(cleaned, cleaned)

    return cleaned

def normalize_artist_name(value: Optional[str]) -> Optional[str]:
    """
    Normalize a single artist name only.
    This should be used after splitting a multi-artist string.
    """
    if not value:
        return value

    cleaned = value.strip()
    cleaned = cleaned.replace("_", " ")
    cleaned = _collapse_spaces(cleaned)

    # Only an all-lower-case name is retyped; an all-caps one is usually an
    # acronym (MGMT, ABBA, KISS) and "Mgmt" is not the band. Each word gets
    # a capital first letter and nothing else: str.title() also capitalises
    # after digits and apostrophes ("d4vd" became "D4Vd", "o'neal" "O'Neal").
    if cleaned.islower() and cleaned not in LOWERCASE_ACTS:
        cleaned = " ".join(word[:1].upper() + word[1:] for word in cleaned.split(" "))

    cleaned = ARTIST_ALIASES.get(cleaned, cleaned)
    return cleaned


def normalize_artist_list(value: Optional[str]) -> List[str]:
    """
    Normalize a raw artist field into a clean list of artist names.
    Example:
        '2Pac, Left Eye' -> ['2Pac', 'Left Eye']
        '$Uicideboy$ & Travis Barker' -> ['$Uicideboy$', 'Travis Barker']
    """
    cleaned = normalize_artist(value)
    if not cleaned:
        return []

    # The credited artists, then whoever was featured: a feature is a credit
    # too, and used to be deleted from the field and lost.
    split_names = split_artist_names(cleaned) + extract_featured_artists(value)

    normalized: List[str] = []
    seen = set()

    for name in split_names:
        normalized_name = normalize_artist_name(name)
        if not normalized_name:
            continue

        key = normalized_name.casefold()
        if key in seen:
            continue

        seen.add(key)
        normalized.append(normalized_name)

    return normalized


def normalize_primary_artist(value: Optional[str]) -> Optional[str]:
    """
    Returns the first artist from the normalized artist list.
    Keeps your existing Track.artist behavior intact.
    """
    artists = normalize_artist_list(value)
    return artists[0] if artists else None

def normalize_title(value: Optional[str]) -> Optional[str]:
    if not value:
        return value

    cleaned = value.strip()

    for pattern in FEATURE_PATTERNS:
        cleaned = re.sub(pattern, " ", cleaned, flags=re.IGNORECASE)

    for pattern in EXTRA_TITLE_PATTERNS:
        cleaned = re.sub(pattern, " ", cleaned, flags=re.IGNORECASE)

    cleaned = _collapse_spaces(cleaned)
    # "Fiesta (With Someone Feat. A Guest)" lost its guest and kept the
    # gap: "(With Someone )". A bracket left empty goes altogether.
    cleaned = re.sub(r"\s+([\)\]])", r"\1", cleaned)
    cleaned = re.sub(r"\s*(?:\(\s*\)|\[\s*\])", "", cleaned).strip()
    # A title that was nothing but a credit ("feat. X") keeps its name.
    return cleaned or _collapse_spaces(value)


def normalize_album(value: Optional[str]) -> Optional[str]:
    if not value:
        return value

    cleaned = value.strip()

    for pattern in FEATURE_PATTERNS:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)

    for pattern in ALBUM_SUFFIX_PATTERNS:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)

    cleaned = _collapse_spaces(cleaned)
    cleaned = ALBUM_ALIASES.get(cleaned, cleaned)
    return cleaned

def normalize_genre_list(value: Optional[str]) -> List[str]:
    if not value:
        return []

    cleaned = value.strip()

    split_names = split_genre_names(cleaned)

    normalized: List[str] = []
    seen: set[str] = set()

    for name in split_names:
        normalized_name = normalize_genre(name)

        if not normalized_name:
            continue

        dedupe_key = normalized_name.casefold()
        if dedupe_key in seen:
            continue

        seen.add(dedupe_key)
        normalized.append(normalized_name)

    return normalized