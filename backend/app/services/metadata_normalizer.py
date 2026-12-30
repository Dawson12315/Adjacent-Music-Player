import re
from typing import Optional, List

from app.utils.artist_parsing import as_known, extract_featured_artists, split_artist_names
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


ALBUM_SUFFIX_PATTERNS = [
    r"\s*-\s*single$",
    r"\s*-\s*ep$",
]

# (There is no list here of names to show differently, and nothing is taken
# off a title but a guest's credit: a name is shown as the file gives it.
# Builds before 27 Dec 2026 did both; see services/older_readers.py.)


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
    cleaned = as_known(_collapse_spaces(cleaned))

    # Only an all-lower-case name is retyped; an all-caps one is usually an
    # acronym (MGMT, ABBA, KISS) and "Mgmt" is not the band. Each word gets
    # a capital first letter and nothing else: str.title() also capitalises
    # after digits and apostrophes ("d4vd" became "D4Vd", "o'neal" "O'Neal").
    if cleaned.islower() and cleaned not in LOWERCASE_ACTS:
        cleaned = " ".join(word[:1].upper() + word[1:] for word in cleaned.split(" "))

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

    return _collapse_spaces(cleaned)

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