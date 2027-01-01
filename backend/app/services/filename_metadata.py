"""What a file's name and its folders say about a track.

Used where the tags are silent. There is no list of name patterns here: a
name that nobody thought of is read the same way as one somebody did.

1. The name is put the way a person would have typed it: composed
   characters, spaces where underscores or dots stood in for them, the
   brackets a download leaves on the end taken off.
2. It is cut into fields wherever a separator stands between spaces (a
   dash of any kind, "~", "|", "·"), and a number at its front, written in
   any of the ways people write one, is set aside as a possible position.
3. The fields are given their meaning by evidence, not by where they sit:

   * what the folders above the file name as its artist and its album;
   * what the tags of the file say, and the tags of the files beside it;
   * what the library already knows to be an artist;
   * what the other names in the folder do. A field every file shares is
     an artist or an album, never a title. A field that differs in every
     file is a title. Numbers that run 1, 2, 3 are positions; one file
     called "7 Rings" among files with no numbers is a song.

   Each of these can settle a reading or overrule another. Only when none
   of them speaks does the order of the fields decide, by the convention
   "Artist - Title", and a reading that rests on that alone says so
   (`settled` is False).

A name that fits nothing comes out whole, as the title: nothing is ever
made an artist because of where it stood in a name the reader could not
make sense of.

Then the folders. Artist/Album (Year)/[Disc 2]/file is the layout most
libraries follow, with "Artist - Album (Year)" in one folder a close
second; shelves ("Albums", "Jazz", "M", "2004") are stepped over, and a
folder name is read with the same evidence where it could mean two things.
"""

import math
import os
import re
import unicodedata
from collections import Counter, OrderedDict
from dataclasses import dataclass, field, replace
from functools import lru_cache
from html import unescape
from pathlib import Path
from typing import Callable, Iterable, Optional, Tuple
from urllib.parse import unquote

from app.services.genre_normalizer import ALIASES as _GENRE_NAMES
from app.utils.artist_parsing import split_artist_names
from app.utils.files import SUPPORTED_AUDIO_EXTENSIONS

# --- Separators ------------------------------------------------------------------

_DASHES = "-–—―‐‑−－﹣"
# Marks that stand between the fields of a name. Not "&", "+" or "x": those
# join two artists.
_MARKS = _DASHES + "~〜～·•|:»>=*／"
# Between spaces, a run of these cuts a name into fields: "A - B", "A — B",
# "A -- B", "A ~ B", "A | B", "A · B", "A : B", "A _ B". An underscore
# serves as the space too ("A_-_B"), and a dash needs a space on one side
# only ("A- B", "A -B").
_FIELD_SEPARATOR = re.compile(
    r"[\s_]+[" + re.escape(_MARKS) + r"]{1,3}[\s_]+"
    r"|\s+_{1,3}\s+"
    r"|(?<=[^\s_])_{2,3}(?=[^\s_])"
    r"|(?<=[^\s" + re.escape(_MARKS) + r"])[" + re.escape(_DASHES) + r"]{1,2}\s+(?=\S)"
    r"|(?<=\S)\s+[" + re.escape(_DASHES) + r"]{1,2}(?=[^\s\d" + re.escape(_MARKS) + r"])"
)
# An underscore between two words of a name typed with spaces. Usually a
# character a file's name may not hold ("AC_DC" for AC/DC, "Face_Off");
# now and then what separates two fields ("Marlow Finch_Glass Harbor"),
# which only a known name on one side can show.
_UNDERSCORE_BETWEEN = re.compile(r"(?<=[^\s_])_(?=[^\s_])")
# With no space either side a dash is usually part of a word ("Half-Light",
# "Self-Esteem"), so a cut there is only believed when something else names
# one of the halves.
_TIGHT_DASH = re.compile(r"(?<=[^\W_])[" + re.escape(_DASHES) + r"](?=[^\W_])")

# --- A number at the front of a name ---------------------------------------------

# "07", "7.", "07)", "(07)", "[07]", "#07", "Track 07", "No. 07", and a disc
# with it: "1-07", "2.07", "1x07", "d1t07", "CD1-07". ("No." only announces
# a number and makes it no surer: "No. 1 Party Anthem" is a title.)
_INDEX = re.compile(
    r"""^(?:(?P<open>[\(\[\{])\s*|(?P<hash>\#)\s*)?
        (?:
            (?P<dprefix>(?:cd|disc|disk|d)\s?)?(?P<disc>0?[1-9]|[1-9]\d)(?P<join>[-.x]|t)(?P<dtrack>\d{1,3})
          | (?:(?P<word>(?:audio\s*)?(?:track|trk|titel|piste|pista|faixa)\s*[-_\#.]?\s*)
              | (?P<announced>(?:no|nr|num|núm)\.\s*|n[º°]\.?\s*))?(?P<number>0\d{3}|\d{1,3})
          | (?P<side>[A-Ha-h])(?P<sidetrack>[1-9]\d?)(?=\s*[.\-_:)]|\s|$)
        )
        (?(open)\s*[\)\]\}])
        (?P<sep>\s*[.\-_:)]+\s*|\s+|$)
        (?P<rest>.*)$""",
    flags=re.IGNORECASE | re.VERBOSE,
)
# A number that is a field of its own in the middle of a name:
# "Artist - 07 - Title", "Artist - Album - 1-07 - Title".
_NUMBER_FIELD = re.compile(r"^(?:(?:cd|disc|disk|d)\s?)?(?:([1-9]\d?)[-.x])?(\d{1,3})\.?$", flags=re.IGNORECASE)

# How sure a number is of being a position, read alone. A doubtful one
# ("203_1999": digits all the way along) is only ever a position when the
# rest of the folder is numbered.
_STRONG, _MEDIUM, _WEAK, _DOUBTFUL = 3, 2, 1, 0

# A number that is a whole field, for "2 - 07 - Title": the disc, then the
# track.
_PLAIN_NUMBER = re.compile(r"^\d{1,3}$")
# A field that begins with a track's number: "01 Salt", "3. Salt".
_FIELD_LED_BY_NUMBER = re.compile(r"^(0\d|\d{1,2}(?=[.)]))[.)]?\s+(\S.*)$")
# One word of a name that is a number and nothing else: "01", "(01)", "01.".
_NUMBER_WORD = re.compile(r"^[\(\[#]?(\d{1,3})[\)\].]?$")
# What a second copy of a file is marked with: "Salt (2)", "Salt - Copy".
_COPY_MARK = re.compile(
    r"^(?P<head>.*\S)\s*(?:\(\d\)|[" + re.escape(_DASHES) + r"]\s*copy(?:\s*\(\d+\))?|\s+copy(?:\s+\d+)?)$",
    flags=re.IGNORECASE,
)
# "Salt-DESKTOP-4K2M9QX": the copy a second computer made, named after it.
_COPY_BY_A_MACHINE = re.compile(r"^(?P<head>.*\S)-[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
_COPY_COUNTED = re.compile(r"^(?P<head>.*[^\W\d_].*?)\s+\d$")
# A catalogue's number for one song: the disc and the place on it. (Not
# the numbers composers' works are known by.)
_DISC_AND_TRACK_ID = re.compile(
    r"^(?!(?:bwv|kv|hwv|rv|hob|woo|twv|bux|op)\d)[A-Za-z]{2,6}\d{2,5}-\d{1,3}$", flags=re.IGNORECASE
)
# A field that names a disc: "Disc 2", "CD1".
_DISC_FIELD = re.compile(r"^(?:disc|disk|cd)\s*[-_ ]?\s*(\d{1,2})$", flags=re.IGNORECASE)

# Acts whose names begin with what looks like a padded track number. Known
# artists, like the ones the library learns from its tags.
_NUMBER_LED_ACTS = ("03 Greedo", "070 Shake", "007", "06 Boyz")

_YEAR_TEXT = re.compile(r"^(?:19|20)\d{2}$")

# Words that say which recording of a song this is. A field made of them is
# the end of a title ("Song - Live", "Song - Radio Edit"), never an artist.
_VERSION_WORDS = {
    "live", "acoustic", "remix", "mix", "edit", "version", "remaster", "remastered", "demo",
    "instrumental", "extended", "mono", "stereo", "explicit", "clean", "unplugged",
}
# Words that go with them: "Radio Edit", "Album Version", "2011 Remaster".
_VERSION_HELPERS = {"radio", "single", "album", "original", "bonus", "track", "session", "the", "a", "at", "in", "from"}

# --- Folders ---------------------------------------------------------------------

# Folders that sit between an album and its files.
# A count written out: "Disc One", "CD II".
_COUNT_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12,
    "i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10,
}
_COUNT_WORD = "|".join(sorted(_COUNT_WORDS, key=len, reverse=True))
# (Only a disc is counted in words: "Volume One" and "Part Two" are what
# records are called.)
_DISC_FOLDER = re.compile(
    r"^(?:(?:disc|disk|cd|dvd|side|vol\.?|volume|part)\s*[-_ ]?\s*(?:\d+|[a-z])?"
    r"|(?:disc|disk|cd)[\s_-]+(?:" + _COUNT_WORD + r")"
    r"|\d{1,2}\s*(?:vinyl|cd|disc|disk)\s*\d*)$",
    flags=re.IGNORECASE,
)
# "Disc 1 - LA Forum", "CD2: Live", "Disc 1 of 2", "Disc One - Morning".
_NAMED_DISC_FOLDER = re.compile(
    r"^(?:disc|disk|cd)(?:\s*[-_ ]?\s*(\d{1,2})|[\s_-]+(" + _COUNT_WORD + r"))\s*(?:[-–—:]\s*\S.*|\s+of\s+\d{1,2})$",
    flags=re.IGNORECASE,
)
_DISC_FOLDER_NUMBER = re.compile(
    r"^(?:(?:disc|disk|cd|dvd|vol\.?|volume|part)\s*[-_ ]?\s*(\d{1,2})|(?:disc|disk|cd)[\s_-]+(" + _COUNT_WORD + r"))$",
    flags=re.IGNORECASE,
)
_DISC_FOLDER_TRAILING_NUMBER = re.compile(r"^\d{1,2}\s*(?:vinyl|cd|disc|disk)\s*(\d{1,2})$", flags=re.IGNORECASE)

# What a release's media are called, the way a tagger names the folders of
# its discs: "Digital Media 03", "Enhanced CD 01", "12 Vinyl 02", "Hybrid
# SACD 1". (Not "LP" or "Tape": "LP1" and "Tape 2" are what records are
# called.)
_MEDIUM_WORDS = {
    "cd", "disc", "disk", "vinyl", "cassette", "sacd", "hdcd", "dvd", "minidisc", "dualdisc", "bluray", "digitalmedia",
}
_MEDIUM_HELPERS = {"enhanced", "hybrid", "shm", "audio", "video", "copy", "control", "inch", "in"}
_MEDIUM_PHRASES = re.compile(r"\b(blu|digital)[\s_-]*(ray|media)\b")
_INCHES = re.compile(r"^(?:7|10|12)(?:\"|''|in)?$")

# The names MusicBrainz gives the media a release comes on. Taggers that
# file by them (Lidarr's default is "{Medium Format} {medium:00}") write a
# disc's folder as one of these and a number: "CD-R 01", "Shellac 02",
# "Hybrid SACD (CD layer) 01". The catalogue's list is closed, and this is
# the whole of it but "Other", which is what folders are called anyway.
_MEDIUM_NAMES = (
    "Compact Disc", "Copy Control CD", "Data CD", "DTS CD", "Enhanced CD", "HDCD", "Mixed Mode CD", "CD-R",
    "8cm CD", "Blu-spec CD", "Minimax CD", "SHM-CD", "HQCD", "CD+G", "8cm CD+G", "Vinyl", "Flexi-disc",
    "Digital Media", "Cassette", "Microcassette", "DVD", "DVD-Audio", "DVD-Video", "SACD", "Hybrid SACD",
    "SHM-SACD", "DualDisc", "MiniDisc", "Blu-ray", "Blu-ray-R", "HD-DVD", "VCD", "SVCD", "CDV", "UMD", "Shellac",
    "Acetate", "SD card", "slotMusic", "Betamax", "Cartridge", "HiPac", "PlayTape", "CED", "DAT", "DCC",
    "DVDplus", "Edison Diamond Disc", "Floppy Disk", "Zip Disk", "LaserDisc", "Download Card", "Pathé disc",
    "Piano roll", "Playbutton", "Reel-to-reel", "Tefifon", "USB Flash Drive", "VHD", "VHS", "VinylDisc",
    "Wax Cylinder",
)
# A size before the name ('7" Vinyl', '3.5" Floppy Disk', "12 inch Shellac")
# and whatever stands in brackets after it ("(CD layer)", "(DVD-Video
# side)") say which of a medium's kinds it is, not what it is.
_MEDIUM_SIZE = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2})?)\s*(?:\"|''|in\b\.?|inch\b|cm\b)?\s*")
_BRACKETED = re.compile(r"\s*[\(\[][^\(\)\[\]]*[\)\]]")


def _medium_key(text: str) -> str:
    return "".join(char for char in text.casefold() if char.isalnum())


_MEDIUM_KEYS = {_medium_key(name) for name in _MEDIUM_NAMES}


def _is_medium_name(text: str) -> bool:
    """Whether the text is what a medium is called, with or without its
    size and its bracketed kind."""
    plain = _BRACKETED.sub("", text.replace("”", '"').replace("″", '"')).strip()
    if not plain:
        return False
    if _medium_key(plain) in _MEDIUM_KEYS:
        return True
    sized = _MEDIUM_SIZE.sub("", plain, count=1)
    return sized != plain and _medium_key(sized) in _MEDIUM_KEYS


def _medium_folder_number(name: str) -> Optional[int]:
    """The disc a folder named after its medium is, or None."""
    stripped = name.strip()
    numbered = re.match(r"^(?P<medium>.*\S)[\s_-]+(?P<number>\d{1,2})$", stripped)
    if numbered and _is_medium_name(numbered.group("medium")):
        return int(numbered.group("number")) or None
    lowered = _MEDIUM_PHRASES.sub(r"\1\2", stripped.casefold().replace("”", '"').replace("″", '"'))
    words = [word for word in re.split(r"[\s_-]+", lowered) if word]
    if len(words) < 2 or not re.fullmatch(r"\d{1,2}", words[-1]):
        return None
    named = words[:-1]
    if not any(word in _MEDIUM_WORDS for word in named):
        return None
    if not all(word in _MEDIUM_WORDS or word in _MEDIUM_HELPERS or _INCHES.match(word) for word in named):
        return None
    return int(words[-1]) or None


# The disc at the end of an album's name: "HIStory CD1", "Double Live (Disc
# 2)", "Physical Graffiti [CD 2]", "Album - Disc 2".
_DISC_SUFFIX_BRACKETED = re.compile(
    r"^(?P<head>.*\S)[\s,_-]*[\(\[]\s*(?:disc|disk|cd)"
    r"(?:\s*[-_ ]?\s*(?P<number>\d{1,2})|[\s_-]+(?P<word>" + _COUNT_WORD + r"))"
    r"(?:\s*(?:of|/)\s*\d{1,2})?\s*[\)\]]$",
    flags=re.IGNORECASE,
)
_DISC_SUFFIX_BARE = re.compile(
    r"^(?P<head>.*\S)(?:\s*[-,]\s*|\s+)(?:disc|disk|cd)"
    r"(?:\s*[-_ ]?\s*(?P<number>\d{1,2})|[\s_-]+(?P<word>" + _COUNT_WORD + r"))(?:\s+of\s+\d{1,2})?$",
    flags=re.IGNORECASE,
)

# Folder names nothing should be named after, wherever they sit.
_GENERIC_FOLDERS = {
    "downloads", "download", "flac", "mp3", "lossless", "various",
    "various artists", "compilations", "soundtracks", "ost", "unknown",
    "unknown artist", "unknown album", "new folder", "misc", "other",
    "unsorted", "cd rip", "cd rips", "rips", "recordings", "voice memos",
    "itunes", "itunes media", "my music", "temp", "tmp", "incoming",
    "desktop", "documents", "va", "v.a.", "singles", "albums", "artists",
    "untitled folder", "soundtrack", "original soundtrack", "original soundtracks",
    "new", "sorted", "to sort", "music library", "my library", "collection",
    "playlists", "playlist", "mixes", "favorites", "favourites", "tracks", "mp3s", "all music",
    "music files", "my songs", "imports", "import", "backup", "backups", "old", "new music",
    "torrents", "random", "stuff", "samplers", "sampler", "compilation",
    # Where files were taken from or are kept until someone sorts them.
    "youtube", "soundcloud", "bandcamp", "beatport", "yt-dlp", "youtube-dl", "ytdl", "dj pool", "crate",
    "crates", "shared", "loose", "loose tracks", "cdrip", "cd-rip", "rip", "ripped", "non-album", "non album",
    # Programs that fetch or keep files, and the folders they make.
    "soulseek", "soulseek downloads", "nicotine", "limewire", "frostwire", "emule", "kazaa", "incomplete",
    "downloaded", "zotify", "zotify music", "liked songs", "saved songs", "saved tracks", "ipod_control",
    "ipod control", "cd rec",
    # What the files are made of.
    "ogg", "ogg vorbis", "vorbis", "wav", "m4a", "alac", "wma", "aiff",
    # "My Documents" and "My Music", as other languages have them.
    "my documents", "eigene dateien", "eigene musik", "meine musik", "mes documents", "ma musique",
    "mis documentos", "mi música", "mi musica", "meus documentos", "minha música", "minhas músicas",
    "minha musica", "minhas musicas", "documenti", "la mia musica", "mijn documenten", "mijn muziek",
    "mina dokument", "min musik", "moje dokumenty", "moja muzyka", "мои документы", "моя музыка",
    "мої документи", "моя музика", "我的文档", "我的文檔", "我的音乐", "我的音樂", "マイ ドキュメント",
    "マイ ミュージック", "내 문서", "내 음악", "belgelerim", "müziğim",
    # "Albums" and "Singles", as other languages have them.
    "alben", "álbumes", "albumes", "álbuns", "albuns", "albumy", "альбомы", "альбоми", "专辑", "專輯",
    "アルバム", "앨범", "sencillos", "singoli", "single's", "синглы", "сингли", "单曲", "單曲", "シングル", "싱글",
}
# What a new folder is called until somebody names it. A second one gets a
# number: "New folder (2)", "untitled folder 3".
_NEW_FOLDER_NAMES = {
    "new folder", "untitled folder", "neuer ordner", "unbenannter ordner", "nouveau dossier",
    "dossier sans titre", "nueva carpeta", "carpeta sin título", "carpeta sin titulo", "nova pasta",
    "pasta sem título", "pasta sem titulo", "nuova cartella", "cartella senza titolo", "nieuwe map",
    "naamloze map", "ny mapp", "ny mappe", "namnlös mapp", "uusi kansio", "nowy folder", "nová složka",
    "új mappa", "yeni klasör", "новая папка", "нова папка", "νέος φάκελος", "新建文件夹", "新建文件夾",
    "新增資料夾", "未命名文件夹", "新しいフォルダー", "新しいフォルダ", "名称未設定フォルダ", "새 폴더",
}
_NEW_FOLDER_COUNT = re.compile(r"\s*(?:\(\d{1,3}\)|\d{1,3})$")


def _is_new_folder(lowered: str) -> bool:
    """ "New folder", "Neuer Ordner (2)": a folder nobody has named yet."""
    return lowered in _NEW_FOLDER_NAMES or _NEW_FOLDER_COUNT.sub("", lowered) in _NEW_FOLDER_NAMES
# Names that are a folder's job description at the top of a library and a
# record's title under an artist: Madonna's "Music" is an album.
_GENERIC_UNLESS_UNDER_AN_ARTIST = {
    "music", "media", "audio", "library", "songs",
    # A program's own folder, and where it puts what it makes.
    "audacity", "complete", "completed", "finished", "bounces", "bounce", "exports", "export", "exported",
    "renders", "mixdowns", "output", "converted", "split", "encoded", "masters", "stems", "sessions", "projects",
    # Shelves for what is not a record, and for what waits to be sorted.
    "shows", "radio shows", "podcasts", "podcast", "audiobooks", "audiobook", "audio books", "hörspiele",
    "hörbücher", "hoerspiele", "hoerbuecher", "karaoke", "full albums", "dj mixes", "dj sets", "live sets",
    "stock music", "sound effects", "sfx", "ringtones", "to tag", "untagged", "to be sorted", "needs tagging",
    "tape transfers", "vinyl rips", "from the web", "sound recordings", "voice recorder", "sound recorder",
    "audio recorder", "call recordings",
    # What an export, a backup or a shop's program is filed under.
    "takeout", "steamapps", "steamlibrary", "filehistory", "uploads",
    # The folders a phone makes for itself.
    "alarms", "notifications", "ui sounds",
    # "Music", "Songs" and "Downloads" as other languages write them.
    "música", "musica", "músicas", "musicas", "musique", "musik", "muziek", "muzyka", "muzika", "müzik",
    "музыка", "музика", "音乐", "音樂", "音楽", "음악", "เพลง", "موسيقى", "מוזיקה", "संगीत",
    "canciones", "chansons", "lieder", "canzoni", "piosenki", "şarkılar", "песни", "歌曲", "노래", "أغاني",
    "שירים", "गाने", "descargas", "téléchargements", "telechargements", "scaricati", "transferências",
    "pobrane", "загрузки", "下载", "下載", "ダウンロード", "다운로드", "ดาวน์โหลด", "التنزيلات", "הורדות",
    "डाउनलोड",
}
# Words a folder is called by for what it holds, where that came from, what
# was done to it or what it is kept on. A name made of nothing else says
# who filed the music, not who made it: "music-inbox", "Crate Music",
# "Downloaded 2021-06", "Old Laptop Backup", "Shop MP3".
_HOLDING_WORDS = {
    "music", "musik", "musique", "música", "musica", "muziek", "muzyka", "музыка", "музика", "audio", "song",
    "songs", "track", "tracks", "tunes", "mp3", "mp3s", "flac", "flacs", "wav", "wavs", "m4a", "ogg", "files",
    "media", "recordings", "recorded", "upload", "uploads", "uploaded", "download", "downloads", "downloaded",
    "backup", "backups", "export", "exports", "exported", "import", "imports", "imported", "transfer",
    "transfers", "transferred", "rip", "rips", "ripped", "converted", "collection", "library", "archive",
    "archives", "stuff", "added", "bought", "purchased", "purchases", "copied", "saved", "synced", "takeout",
    "youtube", "soundcloud", "bandcamp", "spotify", "itunes", "amazon", "google", "deezer", "tidal", "qobuz",
    "beatport", "telegram", "whatsapp", "phone", "iphone", "ipod", "ipad", "android", "usb", "laptop", "pc",
    "computer", "hdd", "ssd", "nas", "sd", "mac", "macbook", "tablet",
}
# Words that go with them and say nothing either: whose, how old, which
# language the songs are in, which month they came.
_HOLDING_HELPERS = {
    "my", "our", "the", "and", "of", "from", "for", "to", "on", "in", "new", "old", "all", "more", "other",
    "misc", "dj", "play", "apple", "card", "drive", "stick", "desktop", "car",
    "hindi", "tamil", "telugu", "punjabi", "bengali", "marathi", "malayalam", "kannada", "gujarati", "urdu",
    "bollywood", "english", "spanish", "french", "german", "italian", "portuguese", "arabic", "turkish",
    "korean", "japanese", "chinese", "russian", "greek", "polish", "dutch", "swedish",
    "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    "january", "february", "march", "april", "june", "july", "august", "september", "october", "november",
    "december",
}


@lru_cache(maxsize=4096)
def _says_only_what_it_holds(lowered: str) -> bool:
    """Whether a folder's name is made of nothing but words for what it
    holds, where from, since when and on what: "music-inbox", "YouTube
    and YouTube Music", "Downloaded 2021-06", "Telugu Mp3 Songs". (Not
    "The Music", "The Collection": those are what bands and records are
    called.)"""
    words = [word for word in re.split(r"[^\w'’]+", lowered.replace("_", " ")) if word.strip("'’")]
    if not 2 <= len(words) <= 6 or not any(word in _HOLDING_WORDS for word in words):
        return False
    if len(words) == 2 and words[0] == "the":
        return False
    # ("From Kai's laptop": whose machine it came from. A name with a
    # possessive and no machine, "The Baker's Music", is a name.)
    whose = any(word in _MACHINES for word in words)
    return all(
        word in _HOLDING_WORDS
        or word in _HOLDING_HELPERS
        or word.isdigit()
        or (whose and word.endswith(("'s", "’s")) and len(word) > 3)
        for word in words
    )


_MACHINES = {
    "laptop", "phone", "iphone", "ipod", "ipad", "pc", "computer", "mac", "macbook", "usb", "hdd", "ssd", "nas",
    "tablet", "android",
}
# "zz - to tag", "!! unsorted", "000 new": what is put in front of a
# folder's name to send it to one end of a list.
_SORTING_PREFIX = re.compile(r"^(?:z{2,}|a{3,}|0{2,}|!+|~+|#+)[\s\-_.]*(?=\S)")
# "jack-7b0c2e1f": a ripper's folder for a disc it could not name, called
# by the disc's eight-figure id.
_DISC_ID_FOLDER = re.compile(r"^[a-z]+[-_ ](?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{8}$")


def _sorted_to_an_end(lowered: str) -> bool:
    """ "zz - to tag": a folder that names nothing, with a mark in front
    that sorts it to the end of the list."""
    plain = _SORTING_PREFIX.sub("", lowered)
    return plain != lowered and (
        plain in _GENERIC_FOLDERS or plain in _GENERIC_UNLESS_UNDER_AN_ARTIST or _says_only_what_it_holds(plain)
    )


# The folder a system or a player keeps all the music in. With folders
# inside it that name something, it is the top of the collection: what
# stands above it is the way there (a user, a computer, a backup, a
# program), and nobody's name.
_COLLECTION_ROOTS = {
    "music", "my music", "music library", "all music", "itunes media", "itunes music", "media", "audio",
    "eigene musik", "meine musik", "ma musique", "mi música", "mi musica", "minha música", "minha musica",
    "la mia musica", "mijn muziek", "min musik", "moja muzyka", "моя музыка", "моя музика", "我的音乐",
    "我的音樂", "マイ ミュージック", "내 음악", "müziğim", "música", "musica", "musique", "musik", "muziek",
    "muzyka", "muzika", "müzik", "музыка", "музика", "音乐", "音樂", "音楽", "음악",
}
# Where a system keeps each user's folders: the folder inside is a
# person's, and so is nothing above it.
_USERS_FOLDERS = {
    "users", "documents and settings", "benutzer", "utilisateurs", "usuarios", "usuários", "utenti",
    "gebruikers", "användare", "brukere", "użytkownicy", "пользователи", "用户", "使用者", "ユーザー", "사용자",
}
# "120-124", "110-116 BPM", "128bpm": the speeds a crate of dance records
# is sorted by.
_TEMPO_SHELF = re.compile(r"^(?:(\d{2,3})\s*[-–]\s*(\d{2,3})(?:\s*bpm)?|\d{2,3}\s*bpm)$", flags=re.IGNORECASE)
# "com.whatsapp", "org.videolan.vlc": the folder a phone gives a program.
_PACKAGE_NAME = re.compile(r"^(?:com|org|net|io|app|de|co|tv|me|ru|cn)(?:\.[a-z0-9_]+){1,4}$")
# "HBR031D-mp3", "PAL118-flac": what a shop calls a download, the release's
# number in the label's catalogue and the format bought.
_CATALOGUE_AND_FORMAT = re.compile(
    r"^[A-Za-z]{2,6}[-_ ]?\d{2,5}[A-Za-z]{0,2}[-_ ](?:mp3|flac|wav|aiff|alac|aac|ogg|m4a|320|v0|web|lossless)$",
    flags=re.IGNORECASE,
)


# "cd_rip": words with one underline between each, and none at the ends.
_UNDERLINED_WORDS = re.compile(r"[^\W_]+(?:_[^\W_]+)+")


def _is_tempo_shelf(lowered: str) -> bool:
    match = _TEMPO_SHELF.match(lowered)
    if not match:
        return False
    if match.group(1) is None:
        return True
    slowest, fastest = int(match.group(1)), int(match.group(2))
    return "bpm" in lowered or (50 <= slowest < fastest <= 250 and fastest - slowest <= 40)


# Parts of a mount path. They only ever sit above the library, so they
# count when the caller could not say where the library begins.
_MOUNT_FOLDERS = {"volumes", "mnt", "srv", "data", "home", "users", "shares", "share", "nas"}
# Shelves an artist's own folder is divided into: the artist is the folder
# above one of these, not the shelf.
_ARTIST_SHELVES = {
    "albums", "album", "singles", "single", "eps", "ep", "discography", "studio albums", "live albums",
    "live", "bootlegs", "demos", "mixtapes", "compilations", "soundtracks", "other", "misc",
    "unsorted", "loose", "non-album", "non album", "non-album tracks", "b-sides", "bsides", "rarities",
    "unreleased", "tracks", "songs",
    # ... and in other languages.
    "alben", "álbumes", "albumes", "álbuns", "albuns", "albumy", "альбомы", "альбоми", "专辑", "專輯",
    "アルバム", "앨범", "sencillos", "singoli", "single's", "синглы", "сингли", "单曲", "單曲", "シングル", "싱글",
    "studioalben", "livealben", "álbumes de estudio", "álbuns de estúdio", "albums studio", "en vivo",
    "en directo", "ao vivo", "en concert", "konzerte", "концерты", "recopilatorios", "recopilaciones",
    "compilaciones", "coletâneas", "kompilationen", "raccolte", "сборники", "diskografie", "discografía",
    "discografia", "discographie", "дискография", "raretés", "rarezas", "raridades", "raritäten", "maquetas",
}
# The shelf a tagger keeps songs that belong to no record on, one folder
# per artist: what stands on it is an artist's folder, wherever it is.
_SHELVES_OF_LOOSE_SONGS = {"non-album", "non album", "non-album tracks", "nonalbum"}
# A shelf of playlists: what stands on it is somebody's choice of songs,
# numbered in the order they chose, and no record.
_PLAYLIST_SHELVES = {"playlists", "playlist"}
# The folder a player or a ripper files songs in when it knows no record
# for them: the folder above it is the artist's, and there is no record.
_NO_RECORD_NAMES = {"unknown album", "no album", "non-album tracks", "unknown"}
# What a record keeps apart from its own songs, in a folder inside it.
_PARTS_OF_A_RECORD = {
    "bonus", "bonus tracks", "bonus track", "bonus material", "bonus songs", "extras", "extra", "demos",
    "instrumentals", "instrumental", "remixes", "b-sides", "bsides", "b sides", "outtakes", "acapellas",
    "alternate takes", "alternates", "live tracks",
}
# The folders a recorder or a player counts its files into: "FOLDER01",
# "ZOOM0001", "F00".
_DEVICE_COUNTER = re.compile(r"^[A-Z]{1,8}_?0\d{1,5}$")
# What a label files a release under, standing as a field of its own in
# front of the names: "HBR027 - Marlow Finch - Glass Harbor".
_CATALOGUE_FIELD = re.compile(r"^[A-Za-z]{2,8}(?:[-_ ]?\d{3,6}|[-_ ]?0\d{1,5})[A-Za-z]?$")
# A place in somebody's order: "01 - Glass Harbor", "03 Marlow Finch - Low
# Tide".
_ORDINAL_FIELD = re.compile(r"^\d{1,3}$")
_ORDINAL_LEAD = re.compile(r"^(\d{1,3})[.)]?\s+(?P<rest>[^\W\d_].*)$")
# "Finch, Marlow", "Finch, Marlow & Vale, Ada": names written for sorting.
_SORT_NAME = re.compile(r"^[^,&]+,\s+[^,&]+(?:\s+&\s+[^,&]+,\s+[^,&]+)*$")
# Shelves a library is divided into by the kind of release, as a ripper
# does it: what stands on one is a record, not the shelf's.
_RELEASE_KIND_SHELVES = {
    "album", "albums", "ep", "eps", "single", "singles", "compilation", "compilations", "soundtrack",
    "soundtracks", "bootleg", "bootlegs", "demo", "demos", "mixtape", "mixtapes", "studio albums",
    "live albums", "discography", "broadcast", "spokenword", "audiobook", "interview", "remix",
}
# What a soundtrack is called beside the name of what it is the music of:
# "Port Aldry - Original Motion Picture Soundtrack".
_SOUNDTRACK_FIELD = re.compile(
    r"^(?:the\s+)?(?:(?:complete|official|original)\s+)*"
    r"(?:(?:motion\s+picture|television|tv|series|film|movie|video\s+game|game|broadway|london|cast)\s+)*"
    r"(?:soundtrack|score|cast\s+recording|ost)(?:\s+(?:album|recording))?$"
    r"|^o\.s\.t\.?$|^(?:music|songs)\s+from\s+(?:and\s+inspired\s+by\s+)?the\s+.+$",
    flags=re.IGNORECASE,
)
# What a record's name ends in and a performer's does not.
_CALLED_A_RECORD = re.compile(
    r"\S\s+(?:(?:original\s+)?(?:(?:motion\s+picture|video\s+game|game|film|movie|tv|television)\s+)?soundtrack"
    r"|ost|o\.s\.t\.?|original\s+score|e\.?p\.?|l\.?p\.?)$",
    flags=re.IGNORECASE,
)
# A shelf of compilations: what stands on it has many performers.
_COMPILATION_SHELVES = {"compilations", "compilation", "samplers"}
# A shelf of artists: what stands on it is an artist's folder.
_SHELVES_OF_ARTISTS = {"artists", "artist", "bands", "interpreten", "artistes", "artistas", "by artist"}

# What a folder or an album-artist tag calls a record with many performers.
VARIOUS_ARTISTS = "Various Artists"
_VARIOUS_NAMES = {
    "various artists", "various artist", "various", "va", "v.a.", "v.a", "v/a",
    "<various>", "[various artists]", "varios artistas", "vários artistas",
    "verschiedene interpreten", "verschiedene", "artistes divers", "divers",
    "diverse", "diversos", "aa.vv.", "artisti vari",
    "vv.aa.", "vv.aa", "vv. aa.", "vvaa", "aa.vv", "aa. vv.", "v. a.", "v.v.a.a.", "autori vari",
    "multiple artists", "multi-artistes", "artistes variés", "varios intérpretes", "vários intérpretes",
    "varios", "vários", "diverse interpreten", "div. interpreten", "diverse artiesten",
    "verschillende artiesten", "diverse artister", "blandade artister", "eri esittäjiä",
    "różni wykonawcy", "różni", "různí interpreti", "různí", "különböző előadók", "çeşitli sanatçılar",
    "разные исполнители", "различные исполнители", "разные", "сборник", "різні виконавці",
    "διάφοροι καλλιτέχνες", "διάφοροι", "אמנים שונים", "فنانون متنوعون",
    "群星", "合辑", "合輯", "华语群星", "華語群星", "オムニバス", "ヴァリアス・アーティスト", "ヴァリアス",
    "여러 아티스트", "various interprets",
}

# What a program writes where it was told nothing, in the languages
# programs are sold in: a word for "unknown" beside a word for what is not
# known ("Artiste inconnu", "Unbekanntes Album", "Unknown Title"), the
# names a tag database keeps for the same ("[unknown]", "[non-album
# tracks]"), and the ones written in no words a rule can pair.
_UNKNOWN_WORDS = frozenset({
    "unknown", "unknow", "no", "untitled", "inconnu", "inconnue", "unbekannt", "unbekannte", "unbekannter",
    "unbekanntes", "desconocido", "desconocida", "sconosciuto", "sconosciuta", "desconhecido", "desconhecida",
    "onbekend", "onbekende", "okänd", "okänt", "ukendt", "ukjent", "tuntematon", "nieznany", "nieznana",
    "neznámý", "neznámé", "ismeretlen", "bilinmeyen", "неизвестный", "неизвестная", "неизвестен",
    "невідомий", "άγνωστος", "άγνωστο",
})
_PLACEHOLDER_ROLES = {
    **dict.fromkeys(
        (
            "artist", "artists", "artiste", "interpret", "interpreten", "interprète", "künstler", "kuenstler",
            "artista", "artiest", "kunstner", "esittäjä", "wykonawca", "előadó", "sanatçı", "исполнитель",
            "виконавець", "καλλιτέχνης", "performer",
        ),
        "artist",
    ),
    **dict.fromkeys(
        ("album", "álbum", "albüm", "albumi", "альбом", "άλμπουμ", "disc", "disk", "cd", "release"), "album"
    ),
    **dict.fromkeys(("title", "titel", "titre", "título", "titolo", "track", "song"), "title"),
}
_PLACEHOLDER_NAMES = {
    "unknown": "any", "不明": "any", "未知": "any",
    "non-album tracks": "album", "non album tracks": "album", "standalone recordings": "album",
    "不明なアーティスト": "artist", "不明なアルバム": "album",
    "未知艺术家": "artist", "未知藝術家": "artist", "未知艺人": "artist", "未知藝人": "artist", "未知歌手": "artist",
    "未知表演者": "artist", "未知演出者": "artist", "未知专辑": "album", "未知專輯": "album", "未知唱片": "album",
    "알 수 없는 아티스트": "artist", "알 수 없는 음악가": "artist", "알 수 없는 앨범": "album",
}


def placeholder_kind(text: Optional[str]) -> Optional[str]:
    """What a name stands in for when it is no name at all: "artist",
    "album", "title", "any" ("Unknown" by itself), or None for a name."""
    if not text:
        return None
    lowered = " ".join(_nfc(text).replace("_", " ").casefold().split()).strip("[]()<>{} ")
    lowered = " ".join(lowered.split())
    if lowered in _PLACEHOLDER_NAMES:
        return _PLACEHOLDER_NAMES[lowered]
    words = lowered.split()
    if len(words) == 2:
        for unknown, role in (words, words[::-1]):
            if unknown in _UNKNOWN_WORDS and role in _PLACEHOLDER_ROLES:
                return _PLACEHOLDER_ROLES[role]
    return None

_YEAR_SUFFIX = re.compile(r"\s*(?:[\(\[\{]\s*((?:19|20)\d{2})\s*[\)\]\}]|,\s*((?:19|20)\d{2}))\s*$")
_YEAR_PREFIX = re.compile(
    r"^[\(\[\{]?((?:19|20)\d{2})[\)\]\}]?"
    r"(?:\s+[" + re.escape(_MARKS) + r"]{1,3}\s+|\.\s+|\s*_+\s*|[" + re.escape(_DASHES) + r"](?=[^\W\d_]))(?P<rest>\S.*)$"
)
_YEAR_PREFIX_BRACKETED = re.compile(
    r"^[\(\[\{]((?:19|20)\d{2})(?:[-._/](?:0?[1-9]|1[0-2])(?:[-._/](?:[0-2]?\d|3[01]))?)?[\)\]\}]"
    r"\s*(?:[" + re.escape(_MARKS) + r"_]{1,3}\s*)?(?P<rest>\S.*)$"
)
# "2004-05-12 - Live at the Orpheum": a recording filed by its date.
_DATE_PREFIX = re.compile(
    r"^((?:19|20)\d{2})[-._](?:0[1-9]|1[0-2])[-._](?:[0-2]\d|3[01])\s*(?:[" + re.escape(_MARKS) + r"_]{1,3}\s*)?(?P<rest>[^\W\d_].*)$"
)
# A year in brackets inside a name: "Marlow Finch (2004) Glass Harbor".
_YEAR_INSIDE = re.compile(r"(?<=\S)\s*[\(\[\{]\s*((?:19|20)\d{2})\s*[\)\]\}]\s*(?=\S)")
# A year between dashes with no spaces, in a name that has spaces: "Marlow
# Finch-2004-Glass Harbor"; and at the end of one: "Glass Harbor-2004",
# "Glass Harbor_2004".
_TIGHT_YEAR_INSIDE = re.compile(
    r"(?<=[^\W\d_])[" + re.escape(_DASHES) + r"]((?:19|20)\d{2})[" + re.escape(_DASHES) + r"](?=[^\W\d_])"
)
_TIGHT_YEAR_END = re.compile(r"^(?P<head>.*[^\W\d_])(?P<mark>[" + re.escape(_DASHES) + r"_.])((?:19|20)\d{2})$")
# What an artist's folder is decorated with: "Marlow Finch - Discography
# (1994-2020)", "Marlow Finch [Complete Discography]".
_ARTIST_DECORATION = re.compile(
    r"\s*(?:[" + re.escape(_DASHES) + r"]\s*)?[\(\[\{]?\s*(?:the\s+)?(?:complete\s+|full\s+)?"
    r"(?:discography|discograf[ií]a|discographie|discografie|diskografie|diskografi|diskografia"
    r"|дискография|дискографія|ディスコグラフィー?|collection)\b[^/]*$",
    flags=re.IGNORECASE,
)
# What a release is labelled with between dashes, in names typed without
# spaces: "Marlow_Finch-Glass_Harbor-CD-FLAC-2004-GRP".
_RELEASE_LABELS = {
    "web", "cd", "cds", "cdm", "cdr", "ep", "lp", "vinyl", "tape", "flac", "mp3", "aac", "alac", "ogg", "opus",
    "wav", "lossless", "320", "v0", "v2", "256", "192", "retail", "promo", "proper", "repack", "dvd", "sacd",
    "24bit", "16bit", "hires", "digital", "single", "album", "advance", "bootleg",
    "reissue", "rerip", "readnfo", "dirfix", "nfofix", "internal", "ltd",
}
# "2004 Low Tide Season": a year, or the start of a title ("1989 Was Loud").
_YEAR_PREFIX_BARE = re.compile(r"^((?:19|20)\d{2})\s+(?P<rest>[^\W\d_].*)$")
# "Low Tide Season 2004": a year, or the end of a title ("Ibiza Annual 2004").
_YEAR_SUFFIX_BARE = re.compile(r"^(?P<rest>.*[^\W\d_].*?)\s+((?:19|20)\d{2})$")
# "Marlow Finch 2004 Glass Harbor": a year between two names, or part of one
# ("Summer 2004 Tour").
_YEAR_BETWEEN_WORDS = re.compile(r"^(?P<head>.*[^\W\d_].*?)\s+((?:19|20)\d{2})\s+(?P<rest>[^\W\d_].*)$")
_FORMAT_SUFFIX = re.compile(
    r"\s*[\(\[]\s*(?:flac|mp3|aac|alac|m4a|ogg|opus|wav|web|cd|vinyl|lossless|hi-?res"
    r"|\d{2,4}\s*(?:kbps|k|bit)|\d+\s*bit|16-?bit|24-?bit|\d+(?:\.\d+)?\s*khz)[^\)\]]*[\)\]]\s*$",
    flags=re.IGNORECASE,
)

# --- What a download leaves on a name --------------------------------------------

# Matched against the whole content of one bracket: sizes, formats, sites.
_JUNK_GROUP = re.compile(
    r"""^(?:
        \d{3,4}p | \d{2,3}\s*k(?:bps|b/s|bit/s)? | \d{2,3}\s*kbit
      | (?:mp3|flac|m4a|aac|wav|ogg|opus|alac|vorbis)(?:[\s_]+\d{2,3}\s*k(?:bps|bit)?)? | cbr | vbr
      | \d{2,3}\s*k(?:bps|bit)?[\s_]+(?:mp3|flac|m4a|aac|wav|ogg|opus|alac|vorbis)
      | full\s+(?:album|ep|lp|mixtape|tape|single)(?:\s+stream)?
      | (?:[áa]lbum|disco)\s+complet[oa]? | album\s+complet
      | .*\bconflicted\s+copy\b.* | .*\bcase\s+conflict\b.* | .*\bin\s+konflikt\s+stehende\s+kopie\b.*
      | .*\bcopie\s+en\s+conflit\b.* | .*\bcopia\s+en\s+conflicto\b.*
      | free\s+(?:download|dl) | out\s+now
      | \d{2,3}\s*bpm | q(?:10|\d) | (?:vinyl|cd|tape|web|radio)\s*rip
      | (?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.
        (?:com|net|org|info|biz|co|io|me|ru|cc|to|fm|tv|ws|kz|pk|in|uk|de|fr|es|it|nl|pl|br)(?:/\S*)?
      | (?:https?://)?www\.[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?
    )$""",
    flags=re.IGNORECASE | re.VERBOSE,
)
# Words a video or a download is labelled with and no song is called. A
# bracket holding only these (at least one of the first set) is dropped,
# in whatever order they come: "(Official Video)", "[Lyric Video]",
# "(Official HD Audio)", "(Video)".
_JUNK_WORDS = {
    "official", "video", "audio", "lyric", "lyrics", "visualizer", "visualiser", "clip", "mqms2", "mqms",
    "mv", "hd", "hq", "uhd", "4k", "8k", "2160p", "1080p", "720p", "480p",
    "oficial", "officiel", "officielle", "offizielles", "ufficiale", "videoclip", "vidéo", "vídeo",
    "youtube", "soundcloud", "vevo",
}
# "Lyrics", "clip", "subtitled" and "official" as other languages say them.
_JUNK_WORDS_ABROAD = {
    "letra", "letras", "paroles", "testo", "songtext", "clipe", "videoclipe", "musikvideo", "áudio",
    "legendado", "legendada", "subtitulado", "subtitulada", "subtítulos", "subtitulos", "sottotitoli",
    "tekst", "текст", "клип", "официальный", "официальное", "официальная", "видео", "аудио",
    "官方", "官方mv", "官方版", "官方音频", "官方音訊", "公式", "歌词", "歌詞", "歌词版", "歌詞版", "가사",
    "뮤직비디오", "공식", "高清",
}
_JUNK_WORDS |= _JUNK_WORDS_ABROAD
_JUNK_HELPERS = {"music", "the", "with", "full", "only", "new", "in", "and"}
# ("With" and "and", where the words above are said.)
_JUNK_HELPERS_ABROAD = {"con", "com", "avec", "mit", "e", "y", "et", "und"}
# Dropped from a file's name, kept in a tag: someone typed a tag. (Not
# "Explicit", in either: it says which version a song is.)
_JUNK_IN_NAMES_ONLY = {"youtube", "soundcloud", "vevo"} | _JUNK_WORDS_ABROAD
# Where a file was taken from, as a field of its own at either end of a
# name: "Artist - Title - YouTube".
_SITE_WORDS = {"youtube", "soundcloud", "vevo", "bandcamp", "spotify"}
# A bit rate at the end of a name, in no bracket: "Artist - Title 320kbps".
_BIT_RATE_END = re.compile(r"[\s_-]+\d{2,3}\s?k(?:bps|bit/s|b/s|b)$|[\s_]+(?:vbr|cbr)$", flags=re.IGNORECASE)
# The brackets a name is decorated with, by their opening mark.
_BRACKETS = {"(": ")", "[": "]", "{": "}", "（": "）", "［": "］", "【": "】"}
_OPENERS = {closer: opener for opener, closer in _BRACKETS.items()}
# The marks a title is quoted in: "Artist「Title」", "歌手《歌名》".
_QUOTED_TITLE = re.compile(
    r"^(?P<head>[^「『《]*[^\s「『《])\s*[「『《](?P<title>[^」』》]+)[」』》]\s*(?P<tail>[\(\[（［][^「『《」』》]*)?$"
)
# The same in the quotes of Western names, which a title may also end in
# ("Song for “Emma”"): read that way only where the head is a known artist.
_WESTERN_QUOTED = re.compile(r"^(?P<head>[^“”„«»\"]*[^\s“”„«»\"])\s*[“„«\"](?P<title>[^“”„«»\"]+)[”“»\"]$")
_TITLE_BY = re.compile(r"^(?P<title>.+?)\s+by\s+(?P<artist>.+)$", flags=re.IGNORECASE)
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
# The same id joined to the end of a name by a bare dash, as an older
# downloader writes it: "Title (Official Video)-dQ7xLm2pK9s".
_VIDEO_ID_END = re.compile(r"^(?P<head>.*(?:[^\W_]|[\)\]\}]))-(?P<id>[A-Za-z0-9_-]{11})$")
_DOMAIN = r"(?:https?://)?(?:www\.)?[a-z0-9-]+\.(?:com|net|org|info|biz|co|io|me|ru|cc|to|fm|tv|ws)"
# The endings an address has had since: taken for a site only as a field of
# its own in front of two more ("Tunesilo.app - Marlow Finch - Salt"), for
# a name may end the same way.
_NEWER_DOMAIN = (
    r"(?:https?://)?(?:www\.)?[a-z0-9-]+\."
    r"(?:app|site|online|xyz|vip|mobi|link|lol|ai|gg|ly|pw|su|kz|pk|top|club|live|pro|cx|is|im|nu|wtf|download)"
)
# A site's address standing as the first or the last word of a name:
# "tunesilo.com Marlow Finch - Salt".
_SITE_LEAD = re.compile(r"^" + _DOMAIN + r"\s+(?:[" + re.escape(_DASHES) + r"|_]\s+)?(?=\S)", flags=re.IGNORECASE)
_NEWER_SITE_LEAD = re.compile(
    r"^" + _NEWER_DOMAIN + r"\s+[" + re.escape(_DASHES) + r"|]\s+(?=\S.*\s[" + re.escape(_DASHES) + r"]\s+\S)",
    flags=re.IGNORECASE,
)
_SITE_END = re.compile(r"(?<=\S)\s+(?:[" + re.escape(_DASHES) + r"|_]\s+)?" + _DOMAIN + r"$", flags=re.IGNORECASE)
# What a site announces a song with, in front of its name: "Premiere: ".
_LEAD_LABEL = re.compile(r"^(?:premiere|exclusive|free\s+download|out\s+now)\s*[:_|]\s*(?=\S)", flags=re.IGNORECASE)
# A long number in front of a name: the id a shop files the track under.
_ID_LEAD = re.compile(r"^\d{6,}[\s_]+(?=\S*[^\W\d_])")
# Where a downloader took a file from and what the place calls it, in one
# bracket: "(youtube, kT3vQx8LmZo)".
_SERVICE_AND_ID = re.compile(
    r"(?:youtube|soundcloud|vimeo|bandcamp|tiktok|twitter|instagram|facebook|twitch|bilibili|dailymotion|rutube)"
    r"\s*,\s*(?P<id>[A-Za-z0-9_-]{6,})",
    flags=re.IGNORECASE,
)
# (What a site calls a song is no word: it has a digit in it, or capitals
# in the middle of it.)
_NO_WORD = re.compile(r"\d|[a-z_-][A-Z]|_")

_PLAIN_WORD = re.compile(r"^(?:[A-Z]?[a-z]+|[A-Z]+)$")
_LETTER_WORD = re.compile(r"[^\W\d_]{2,}")


@dataclass(frozen=True)
class FilenameParts:
    artist: Optional[str]
    album: Optional[str]
    title: Optional[str]
    track_number: Optional[int]
    disc_number: Optional[int]
    year: Optional[int] = None
    # False when which field is the artist was decided by nothing but the
    # order they stand in.
    settled: bool = True
    # The folder is a pile of loose songs: its names carry no numbers, each
    # says who plays, and the folders above do not name any of them. How
    # downloads are named, and not how a record is.
    loose: bool = False
    # The name is a machine's: a recorder's counter or the time it was
    # switched on. Nobody named the file, and nobody filed it either.
    unnamed: bool = False
    # The number is the count in a name that is one word and a count
    # ("audio_01"): the order of songs nobody named, where nothing better
    # names them.
    counted: bool = False


@dataclass(frozen=True)
class FolderParts:
    artist: Optional[str]
    album: Optional[str]
    year: Optional[int] = None
    disc_number: Optional[int] = None
    # The folders say the record has many performers ("Various Artists/…",
    # "VA - Ibiza Annual").
    various: bool = False
    # The folder named as the album may be an artist's own folder instead:
    # nothing on disk says which. Its name, for whoever can tell.
    possible_artist: Optional[str] = None
    # The artist is the name of a folder of its own (not half of "Artist -
    # Album"): one act, however its name is punctuated.
    own_folder: bool = False
    # The folder is somebody's list of songs: its numbers are the list's.
    playlist: bool = False
    # The record is one volume of a series ("Ibiza Annual/Volume 3") and
    # is named with it. The series' name: whose records they are, where
    # the songs do not say otherwise.
    series: Optional[str] = None


# Characters that take no room and are in a name by accident: zero-width
# spaces and joiners, the byte-order mark, the soft hyphen.
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"))


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text).translate(_INVISIBLE)


# The characters Windows Latin-1 has where Latin-1 has none.
_WINDOWS_BYTES = {
    bytes([byte]).decode("cp1252"): byte for byte in range(0x80, 0xA0) if byte not in (0x81, 0x8D, 0x8F, 0x90, 0x9D)
}
_MAYBE_MISREAD = re.compile(r"[\u00c2-\u00f4]")
# Three or more accented letters in a row with no plain letter beside
# them: no word of a language written in Latin letters.
_RUSSIAN_AS_LATIN = re.compile(r"(?<![A-Za-z])[\u00c0-\u00ff\u00b8\u00a8]{3,}(?![A-Za-z])")


def _as_written(text: str) -> str:
    """ "MaÃ±ana" as "Mañana": a name whose UTF-8 bytes some program once
    read as Windows Latin-1, read again as it was written. Only where
    every character of it is such a byte and the bytes are sound UTF-8,
    which text that was read right never is.

    Two more misreadings no right reading looks like: UTF-8 shown in the
    alphabet of DOS ("Br├╝der" for "Brüder": a box-drawing mark in a
    name), and Russian shown in Latin-1 ("Îðêåñòð" for "Оркестр": a word
    of nothing but accented letters)."""
    if "├" in text or "┬" in text:
        try:
            mended = text.encode("cp437").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            mended = text
        if mended != text and not re.search(r"[\u2500-\u257f]", mended):
            return unicodedata.normalize("NFC", mended)
    if _RUSSIAN_AS_LATIN.search(text):
        def respelt(match: "re.Match") -> str:
            try:
                return match.group(0).encode("cp1252").decode("cp1251")
            except (UnicodeEncodeError, UnicodeDecodeError):
                return match.group(0)

        text = _RUSSIAN_AS_LATIN.sub(respelt, text)
    if not _MAYBE_MISREAD.search(text):
        return text
    raw = bytearray()
    for char in text:
        code = ord(char)
        if code < 0x100:
            raw.append(code)
        elif char in _WINDOWS_BYTES:
            raw.append(_WINDOWS_BYTES[char])
        else:
            return text
    try:
        mended = raw.decode("utf-8")
    except UnicodeDecodeError:
        return text
    if mended == text or any(0x80 <= ord(char) < 0xA0 for char in mended):
        return text
    return unicodedata.normalize("NFC", mended)


# Brackets, stops and numbers typed full-width ("０１．ＴＩＴＬＥ", "（２０１６）"):
# what a name is structured with is read as its plain form. The name's own
# letters stay as they were typed.
_WIDE_MARKS = str.maketrans("（）［］｛｝．，：", "()[]{}.,:")
_WIDE_NUMBER = re.compile(r"^[０-９]{1,4}(?=[\s.\-_)]|$)|(?<=[\(\[\{])\s*[０-９]{1,4}\s*(?=[\)\]\}])")
# "%28Live%29": a character written the way an address writes it.
_ADDRESS_CODE = re.compile(r"%[0-9A-Fa-f]{2}")


# A number at the front of a name in another script's digits ("٠١", "०१"),
# and one drawn as a single sign ("①", "⑴", "❶").
_OTHER_DIGITS = re.compile(r"^(?![0-9])\d{1,4}(?=[\s.\-_)、]|$)")
_LIST_COMMA = re.compile(r"^(\d{1,3})、\s*(?=\S)")


def _plain_marks(text: str) -> str:
    text = text.translate(_WIDE_MARKS)
    text = _WIDE_NUMBER.sub(lambda match: unicodedata.normalize("NFKC", match.group(0)), text)
    if text and not text[0].isascii():
        first = text[0]
        if unicodedata.category(first) == "No":
            value = unicodedata.numeric(first, None)
            if value is not None and value == int(value) and 1 <= value <= 50 and len(text) > 1:
                text = f"{int(value):02d} {text[1:].lstrip(' .、')}"
        elif first.isdecimal():
            text = _OTHER_DIGITS.sub(lambda match: "".join(str(unicodedata.decimal(char)) for char in match.group(0)), text)
    # "01、歌名": the comma lists are written with.
    return _LIST_COMMA.sub(r"\1. ", text)


def _name_key(text: Optional[str]) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", _nfc(text or "").casefold()).split())


_ACTS_JOINED = re.compile(r"\s+(?:[+&/_|]|and|vs\.?|with|x)\s+|\s*/\s*", flags=re.IGNORECASE)


def partners_of(name: Optional[str]) -> frozenset:
    """The acts a name joins ("Marlow Finch + Ada Vale"), as keys; empty
    for one act's name."""
    parts = [_name_key(part) for part in _ACTS_JOINED.split(name or "")]
    return frozenset(key for key in parts if len(key) >= 2) if len(parts) >= 2 else frozenset()


def is_hidden_name(name: str) -> bool:
    """Whether a file or a folder is one the system hides: its name begins
    with a full stop. One that begins with two or more ("...And the Tide
    Came In") is a name somebody chose."""
    return name.startswith(".") and not (name.startswith("..") and bool(name.strip(".")))


# What records are called whoever made them: two folders that end in one
# of these do not share an artist.
_COMMON_RECORD_NAMES = frozenset(
    _name_key(name)
    for name in (
        "Greatest Hits", "Best Of", "The Best Of", "The Very Best Of", "Live", "Unplugged", "Singles", "The Singles",
        "Anthology", "Collection", "The Collection", "Essential", "The Essential", "Essentials", "Demos", "Demo",
        "Remixes", "Remixed", "EP", "LP", "S/T", "Self-Titled", "Self Titled", "Hits", "Gold", "Discography",
        "B-Sides", "Rarities", "Acoustic", "Instrumentals", "Mixtape", "Soundtrack", "OST", "Split", "Untitled",
        "Debut", "Album", "Bootleg", "Sessions", "Collected", "Complete", "Platinum", "Classics",
    )
)


# "and" as a sign and as a word, between two names.
_AND_SIGN = re.compile(r"\s*[&+]\s*")
_AND_WORD = re.compile(r"\s+and\s+", flags=re.IGNORECASE)


class KnownNames:
    """Names the library knows to be artists: what its tagged files call
    theirs. A scan starts it from the database and adds to it as it reads.
    Names are compared without case or punctuation."""

    def __init__(self, names: Iterable[str] = ()):
        self._keys: set[str] = set()
        self.update(names)

    def add(self, name: Optional[str]) -> None:
        key = _name_key(name)
        if key:
            self._keys.add(key)

    def update(self, names: Iterable[str]) -> None:
        for name in names:
            self.add(name)

    def has(self, key: str) -> bool:
        return key in self._keys

    def __contains__(self, name) -> bool:
        return _name_key(name) in self._keys

    def has_act(self, name: Optional[str]) -> bool:
        """Whether the library has an artist of this name, however the
        "and" in it is written: "Hale & Wren", "Hale and Wren" and "Hale +
        Wren" are one act's name."""
        if not name:
            return False
        if name in self:
            return True
        if _AND_SIGN.search(name):
            return _AND_SIGN.sub(" and ", name) in self
        if _AND_WORD.search(name):
            return _AND_WORD.sub(" & ", name) in self
        return False

    def __len__(self) -> int:
        return len(self._keys)


_SEEDED_NAMES = KnownNames(_NUMBER_LED_ACTS)


@dataclass(frozen=True)
class FolderContext:
    """What stands beside a file, for reading its name with: the names
    (without extension) of the audio files in its folder, itself included,
    and the folder's sub-folders; and what else is known about the folder.
    Everything but `stems` is optional; a name read with less is read with
    less to go on, not differently."""

    stems: Tuple[str, ...] = ()
    subfolders: Tuple[str, ...] = ()
    # The artist and the album the folders above (or the tagged files in
    # the folder, where they agree) name.
    folder_artist: Optional[str] = None
    folder_album: Optional[str] = None
    # The folders say the record has many performers.
    various: bool = False
    # What the tags of the files in the folder say: every artist, album
    # and title any of them carries.
    tag_artists: Tuple[str, ...] = ()
    tag_albums: Tuple[str, ...] = ()
    tag_titles: Tuple[str, ...] = ()
    # A folder's name that may be the artist's (see FolderParts).
    possible_artist: Optional[str] = None
    # The folder's own name, as it is written on disk.
    folder_name: Optional[str] = None
    # The artists the library already has.
    known: Optional[KnownNames] = None
    # The folders on disk around this one.
    tree: Optional["FolderTree"] = None


class FolderTree:
    """Which folders stand in which, asked of the disk once per folder and
    kept for as long as the object lives (a scan). It only ever lists."""

    def __init__(self, excluded: Iterable[str] = ()):
        self._excluded = {name.casefold() for name in excluded}
        self._folders: dict[str, Tuple[str, ...]] = {}
        self._songs: dict[str, bool] = {}
        # Answers worked out from the listings, kept with them.
        self.memo: dict = {}

    def folders_in(self, folder: str) -> Tuple[str, ...]:
        kept = self._folders.get(folder)
        if kept is None:
            names = []
            songs = False
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if is_hidden_name(entry.name) or entry.name.casefold() in self._excluded:
                            continue
                        try:
                            if entry.is_dir():
                                names.append(entry.name)
                            elif not songs and os.path.splitext(entry.name)[1].lower() in SUPPORTED_AUDIO_EXTENSIONS:
                                songs = True
                        except OSError:
                            continue
            except OSError:
                pass
            kept = tuple(sorted(names))
            self._folders[folder] = kept
            self._songs[folder] = songs
        return kept

    def holds_songs(self, folder: str) -> bool:
        """Whether audio files lie in the folder itself."""
        self.folders_in(folder)
        return self._songs.get(folder, False)

    def beside(self, folder: str) -> Tuple[str, ...]:
        """The folders in the folder's parent, itself among them."""
        parent = os.path.dirname(folder.rstrip(os.sep))
        return self.folders_in(parent) if parent else ()

    def song_names(self, folder: str) -> frozenset:
        """The names of the audio files in the folder itself, without what
        kind of file each is. (Asked for two folders that may be one
        record twice over, which is rare; kept like the rest.)"""
        kept = self.memo.get(("songs", folder))
        if kept is None:
            names = set()
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        stem, kind = os.path.splitext(entry.name)
                        if kind.lower() in SUPPORTED_AUDIO_EXTENSIONS and not is_hidden_name(entry.name):
                            names.add(stem)
            except OSError:
                pass
            kept = self.memo[("songs", folder)] = frozenset(names)
        return kept


def _count(text: Optional[str]) -> Optional[int]:
    """A count in digits or in words ("2", "two", "II"); None for none."""
    lowered = (text or "").strip().casefold()
    if lowered.isdigit():
        return int(lowered) or None
    return _COUNT_WORDS.get(lowered)


def _as_number(text: str) -> Optional[int]:
    number = int(text)
    return number if number > 0 else None


def is_various_name(name: Optional[str]) -> bool:
    if not name:
        return False
    lowered = " ".join(name.strip().casefold().split())
    if lowered in _VARIOUS_NAMES:
        return True
    # "(Multiple Artists)", "[Varios]", "Various_Artists": the same, as a
    # program writes it.
    return " ".join(lowered.replace("_", " ").strip("[]()<>{} ").split()) in _VARIOUS_NAMES


def _is_video_id(text: str) -> bool:
    """The eleven characters a video site appends: letters, digits, "-" and
    "_" mixed, not an eleven-letter word like "Alternative"."""
    return bool(_VIDEO_ID.match(text)) and not _PLAIN_WORD.match(text)


def _is_junk_bracket(content: str, tagged: bool = False) -> bool:
    """Whether a bracket holds only what a download or a video is labelled
    with: "Official Video", "Lyrics", "HQ", "320 kbps", a site's address.
    `tagged` is for text that came from a tag."""
    text = content.strip()
    if not text:
        return False
    if _JUNK_GROUP.match(text):
        return True
    if not tagged and re.fullmatch(r"[A-Z]{2,6}\d{2,5}-\d{1,3}", text) and _DISC_AND_TRACK_ID.match(text):
        # "Salt (MZK2207-15)".
        return True
    if not tagged:
        # "Salt - Marlow Finch (youtube, kT3vQx8LmZo)".
        sited = _SERVICE_AND_ID.fullmatch(text)
        if sited and _NO_WORD.search(sited.group("id")):
            return True
    junk = _JUNK_WORDS - _JUNK_IN_NAMES_ONLY if tagged else _JUNK_WORDS
    helpers = _JUNK_HELPERS if tagged else _JUNK_HELPERS | _JUNK_HELPERS_ABROAD
    words = [word for word in re.split(r"[^\w]+", text.casefold()) if word]
    if not words or not any(word in junk for word in words):
        return False
    return all(word in junk or word in helpers for word in words)


def _trailing_bracket(text: str) -> Optional[Tuple[str, str, str]]:
    """(what stands before it, its content, its opening mark) for a name
    that ends in a bracket of any kind, with something before it."""
    if not text or text[-1] not in _OPENERS:
        return None
    closer = text[-1]
    opener = _OPENERS[closer]
    start = text.rfind(opener)
    if start <= 0:
        return None
    content = text[start + 1 : -1]
    head = text[:start].rstrip()
    if not head or closer in content:
        return None
    return head, content, opener


def _leading_bracket(text: str) -> Optional[Tuple[str, str, str]]:
    """(its content, what stands after it, its opening mark) for a name
    that begins with a bracket of any kind, with something after it."""
    if not text or text[0] not in _BRACKETS:
        return None
    opener = text[0]
    end = text.find(_BRACKETS[opener])
    if end <= 0:
        return None
    content = text[1:end]
    tail = text[end + 1 :].lstrip()
    tail = re.sub(r"^[-_]\s*", "", tail)
    if not tail or opener in content:
        return None
    return content, tail, opener


_VIDEO_WORDS_AT_END = re.compile(
    r"(?<=\S)\s+(?:official|oficial|officiel|officielle|offizielles|ufficiale)"
    r"(?:\s+(?:music|musical|lyric|lyrics|hd|4k))*"
    r"\s+(?:video|audio|videoclip|vidéo|vídeo|visualizer|visualiser|clip|mv)"
    r"(?:\s+(?:hd|hq|4k|uhd|1080p|720p))*$",
    flags=re.IGNORECASE,
)
_BAR_AT_END = re.compile(r"^(?P<head>.*[^\s|｜])\s*[|｜]\s*(?P<tail>[^|｜]+)$")


def strip_name_junk(text: str, tagged: bool = False) -> str:
    """A name without the brackets a download leaves on it.

    Only whole brackets, of any kind, and only what is never part of a
    title: "(2004 Remaster)", "(Live at Knebworth)" and "(feat. X)" stay.
    `tagged` is for a title that came from a tag, where less is dropped.
    """
    cleaned = text.strip()

    if not tagged:
        cleaned = _SITE_LEAD.sub("", cleaned).strip() or cleaned
        cleaned = _NEWER_SITE_LEAD.sub("", cleaned).strip() or cleaned
        cleaned = _SITE_END.sub("", cleaned).strip() or cleaned
        cleaned = _ID_LEAD.sub("", cleaned).strip() or cleaned
        cleaned = _LEAD_LABEL.sub("", cleaned).strip() or cleaned
        ended = _VIDEO_ID_END.match(cleaned)
        if ended and _is_video_id(ended.group("id")):
            code = ended.group("id")
            # After a bracket nothing else stands there; after a word, only
            # what no word looks like: a digit, a capital and a small letter.
            mixed = bool(re.search(r"\d", code) and re.search(r"[A-Z]", code) and re.search(r"[a-z]", code))
            if ended.group("head")[-1] in _OPENERS or mixed:
                cleaned = ended.group("head").strip()

    for _ in range(4):
        found = _leading_bracket(cleaned)
        if not found:
            break
        # ("[1712043388] Marlow Finch - Salt": the number a site knows the
        # song by.)
        an_id = not tagged and found[2] == "[" and re.fullmatch(r"\d{6,}", found[0].strip())
        if not an_id and not _is_junk_bracket(found[0].strip(), tagged):
            break
        cleaned = found[1].strip()

    for _ in range(6):
        found = _trailing_bracket(cleaned)
        if not found:
            break
        head, content, opener = found
        content = content.strip()
        junk = _is_junk_bracket(content, tagged)
        if not junk and opener != "(" and _is_video_id(content):
            junk = True
        if not junk:
            break
        cleaned = head.strip()

    if not tagged:
        cleaned = _BIT_RATE_END.sub("", cleaned).strip() or cleaned
        barred = _BAR_AT_END.match(cleaned)
        if barred and _is_junk_bracket(barred.group("tail").strip()):
            # "Salt ｜ Official Video": what a page's title goes on to say.
            cleaned = barred.group("head").strip() or cleaned
        # "Salt Official Music Video": the same, with the brackets a
        # converter took off it.
        cleaned = _VIDEO_WORDS_AT_END.sub("", cleaned).strip() or cleaned
    return cleaned or text.strip()


def _stand_in(text: str) -> str:
    """What stands in for the spaces of a name typed without any: "%20",
    or whichever of "_", "+" and "." it has most of; "" when none."""
    if "%20" in text:
        return "%20"
    mark = max("_+.", key=text.count)
    return mark if text.count(mark) else ""


def _respaced(text: str, always: bool = False) -> str:
    """A name typed with no spaces, with its spaces back: whatever stood in
    for them (underscores, dots, plus signs, "%20"). Only when that leaves
    at least two words (unless `always`); a name like "rec_2021-03-04" or
    "A.M." is what it is."""
    mark = _stand_in(text)
    if not mark:
        return text
    spaced = text
    if mark == "_":
        spaced = re.sub(r"_{2,}", " - ", spaced)
    spaced = " ".join(spaced.replace(mark, " ").split())
    return spaced if always or len(_LETTER_WORD.findall(spaced)) >= 2 else text


def _tight_dashes(stem: str) -> int:
    """How many dashes a name typed without spaces has between its words:
    "01-marlow_finch-glass_harbor" has two. They may be what separates its
    fields; the folder says (see `_dash_fields`)."""
    text = _nfc(stem).strip()
    if not text or re.search(r"\s", text) or "%20" in text:
        return 0
    parts = _TIGHT_DASH.sub("\x00", text).split("\x00")
    # "1-800-273-8255", "rec_2021-03-04": numbers joined by dashes are a
    # number or a date. Only what leads the name may be a bare number.
    if any(not _LETTER_WORD.search(part) for part in parts[1:]):
        return 0
    # A name that has separators already ("Half-Light_Society_-_Salt") has
    # its dash in a word.
    if _FIELD_SEPARATOR.search(_respaced(text, always=True)):
        return 0
    return len(parts) - 1


def _dash_fields(stems: Iterable[str]) -> int:
    """How many of the tight dashes in a folder's names stand between
    fields. In a name with no spaces a dash is a separator when the names
    beside it are built the same way (at least three of them, half the
    folder, the same number of dashes), or when the name has two or more
    ("01-artist_name-song_title"); one dash in one name is a hyphen."""
    stems = list(stems)
    counts = [_tight_dashes(stem) for stem in stems]
    dashed = [count for count in counts if count]
    if not dashed:
        return 0
    if len(counts) >= 3 and len(dashed) * 2 >= len(counts):
        return Counter(dashed).most_common(1)[0][0]
    if len(counts) < 3:
        return min(dashed) if min(dashed) >= 2 else 0
    return 0


def _spaced_dashes(tidied: list[str]) -> bool:
    """Whether the one tight dash in a folder's names stands between two
    fields, for names typed with spaces ("Marlow Finch-Glass Harbor"). A
    dash like that is a hyphen in most names, so it takes more to say so:
    at least four names with exactly one and no other separator, and they
    are most of the folder."""
    if len(tidied) < 4:
        return False
    dashed = [text for text in tidied if _has_one_spaced_dash(text)]
    return len(dashed) >= 4 and len(dashed) * 5 >= len(tidied) * 3


# A dash between two letters, no space either side.
_LETTER_DASH = re.compile(r"(?<=[^\W\d_])[" + re.escape(_DASHES) + r"](?=[^\W\d_])")


def _has_one_spaced_dash(text: str) -> bool:
    return bool(re.search(r"\s", text)) and len(_LETTER_DASH.findall(text)) == 1 and not _FIELD_SEPARATOR.search(text)


_INNER_EXTENSION = re.compile(
    r"(?<=[^\s.])\.(?:mp3|flac|m4a|m4b|aac|ogg|oga|opus|wav|wma|aiff?|ape|wv|mpc|mp4|webm|mkv)[-_. ]*$", flags=re.IGNORECASE
)
# What a program that keeps two machines alike adds to the copy it could
# not merge: "Salt.sync-conflict-20210314-221503-K7QWXYZ".
_SYNC_CONFLICT = re.compile(r"\.sync-conflict-\d{8}-\d{6}(?:-[A-Z0-9]{5,8})?$")
_TEMPLATE_JOIN = re.compile(r"\]\s*[" + re.escape(_DASHES) + r"_]\s*\[")


def _without_template_brackets(text: str) -> str:
    """ "[Marlow Finch]-[Salt]": a renamer's template with its brackets
    left around every field. They are the template's and not the names'; a
    bracket of the name's own ("[Salt [Demo]]") stays."""
    if not (text.startswith("[") and text.endswith("]")):
        return text
    parts = [part.strip() for part in _TEMPLATE_JOIN.split(text[1:-1])]
    if len(parts) < 2 or not all(part and part.count("[") == part.count("]") for part in parts):
        return text
    return " - ".join(parts)


# A character written the way a web page writes it: "&amp;", "&#39;".
_PAGE_CODE = re.compile(r"&(?:#\d{2,6}|#[xX][0-9A-Fa-f]{2,5}|[A-Za-z][A-Za-z0-9]{1,7});")
# ... and the way an address writes it, inside a name that has its spaces:
# a letter of two or more bytes ("%C3%A9"), or a mark a name may hold.
_ADDRESS_RUN = re.compile(r"(?:%[0-9A-Fa-f]{2})+")
_ADDRESS_MARKS = set("&'(),!?[]+=@#$;")
# What a program adds to a file's name to say how far it got with it.
# (As the program writes it, in small letters: "Vol.Temp" is a name.)
_STATE_SUFFIX = re.compile(r"(?<=[^\s.])\.(?:complete|partial|part|tmp|temp|download|crdownload|bak|orig)$")


def _without_codes(text: str) -> str:
    """A name with the characters a web page or an address escaped put back
    ("Salt &amp; Kelp", "Caf%C3%A9"). Only where the code stands for a
    letter or a mark a name can hold."""
    if "&" in text and ";" in text:
        def page(match: "re.Match") -> str:
            found = unescape(match.group(0))
            return found if len(found) == 1 and found.isprintable() and found not in "/\\" else match.group(0)

        text = _PAGE_CODE.sub(page, text)
    if "%" in text:
        def address(match: "re.Match") -> str:
            try:
                found = unquote(match.group(0), errors="strict")
            except UnicodeDecodeError:
                return match.group(0)
            if not found or not found.isprintable() or any(char in "/\\" for char in found):
                return match.group(0)
            if all((not char.isascii() and char.isalpha()) or char in _ADDRESS_MARKS for char in found):
                return found
            return match.group(0)

        text = _ADDRESS_RUN.sub(address, text)
    return text


_TWO_SPACES = re.compile(r"(?<=\S) {2,}(?=\S)")


def _tidy_stem(stem: str, dashes: int = 0) -> str:
    """The name as a person would have typed it: composed, spaced, the
    download brackets gone. `dashes` is how many of its tight dashes the
    folder says are separators."""
    text = _plain_marks(_without_codes(_as_written(_nfc(stem).strip())))
    text = _STATE_SUFFIX.sub("", text).strip() or text
    text = _SPLIT_TIMES.sub("_", _BACKUP_STAMP.sub("", text).strip()) or text
    # "Salt.flac" (of "Salt.flac.mp3"), "Salt.mp3-": what a converter or a
    # recorder left of the name the file had before.
    text = _SYNC_CONFLICT.sub("", text).strip() or text
    text = _INNER_EXTENSION.sub("", text).strip() or text
    text = _STAMP_LEAD.sub("", text).strip() or text
    text = _without_template_brackets(text)
    if text and not re.search(r"\s", text) and _ADDRESS_CODE.search(text):
        # A name saved as its address was written: "Low%20Tide%20%28Live%29".
        decoded = unquote(text)
        if decoded and "\ufffd" not in decoded and "/" not in decoded:
            text = decoded.strip()
    if text and not re.search(r"\s", text):
        if dashes and _tight_dashes(text) == dashes:
            # (A name with more dashes than the names beside it has one in
            # a word, and nothing says which: it is left whole.)
            parts = _TIGHT_DASH.sub("\x00", text, count=dashes).split("\x00")
            spaced = [" ".join(part.replace(_stand_in(text), " ").split()) if _stand_in(text) else part for part in parts]
            text = " - ".join(part for part in spaced if part)
        else:
            text = _respaced(text)
    if _TWO_SPACES.search(text):
        # "y2mate.com - Marlow Finch  Salt": a converter's site takes the
        # marks out of a name and leaves the two spaces that stood round
        # the dash. Only under such a site's own name: two spaces typed
        # by hand are a slip.
        bare = _NEWER_SITE_LEAD.sub("", _SITE_LEAD.sub("", text)).strip()
        if bare and bare != text and len(_TWO_SPACES.findall(bare)) == 1 and not _FIELD_SEPARATOR.search(bare):
            text = _TWO_SPACES.sub(" - ", bare)
    text = " ".join(text.split())
    quoted = _QUOTED_TITLE.match(text)
    if quoted and quoted.group("head").rstrip(_EDGE_MARKS):
        # (A mark may stand before the quote, "歌手 -《歌名》", and a
        # bracket after it, "歌手《歌名》(Live)".)
        title = f"{quoted.group('title').strip()} {(quoted.group('tail') or '').strip()}".strip()
        text = f"{quoted.group('head').rstrip(_EDGE_MARKS)} - {title}"
    return strip_name_junk(text).strip()


def _capitalise_words(text: Optional[str]) -> Optional[str]:
    if not text:
        return text
    return " ".join(word[:1].upper() + word[1:] for word in text.split(" "))


def _is_all_lower(text: str) -> bool:
    letters = [char for char in text if char.isalpha()]
    return bool(letters) and not any(char.isupper() for char in letters)


def _is_version_text(text: str) -> bool:
    """"Live", "Radio Edit", "2011 Remaster": which recording, not a name."""
    words = [word for word in re.split(r"[^\w]+", text.casefold()) if word]
    if not any(word in _VERSION_WORDS for word in words):
        return False
    return all(word in _VERSION_WORDS or word in _VERSION_HELPERS or word.isdigit() for word in words)


# --- 2. Cutting a name ------------------------------------------------------------


@dataclass(frozen=True)
class _Index:
    """A number that may be a position."""

    track: int
    disc: Optional[int]
    strength: int
    # An unpadded three-digit number: maybe a disc and a track run together.
    hundreds: bool = False
    padded_hundreds: bool = False
    # "B2": the side of a record and the track on it.
    side: str = ""
    # For a disc and a track ("01-22"): the same text read as a number and
    # a name that begins with one, (number, the rest, how sure).
    plain: Optional[Tuple[int, str, int]] = None
    # Two digits with a nought in front: "07".
    padded: bool = False
    # "No. 7": said to be a number.
    announced: bool = False


@dataclass(frozen=True)
class _Cut:
    """A name cut into fields, with the numbers that may be positions."""

    stem: str
    fields: Tuple[str, ...]
    # A number leading the name, and what is left of the first field
    # without it ("" when the number was the whole field).
    lead: Optional[_Index] = None
    lead_rest: str = ""
    # A number that is a field of its own further in, and where.
    inner: Optional[_Index] = None
    inner_at: int = 0
    # Every field that could be that number, as (where, the number, as
    # written): "Artist - 21 - 03 - Title" has two, and one is the record.
    inners: Tuple[Tuple[int, _Index, str], ...] = ()
    # "Disc 2 - 07 - Title": the disc, named in a field of its own.
    disc: Optional[int] = None
    # A number that is the last field: "Artist - Title - 07".
    tail: Optional[int] = None


def _leading_index(field: str, more_fields: bool) -> Tuple[Optional[_Index], str]:
    match = _INDEX.match(field)
    if not match:
        return None, ""
    rest = match.group("rest").strip()
    separator = match.group("sep")
    # "1-800-273-8255", "07-04-2021": digits all the way along are a name
    # or a date, not a position and a title, unless the folder says so.
    doubtful = rest[:1].isdigit() and not re.search(r"\s", separator)
    bracketed = bool(match.group("open")) or bool(match.group("hash"))
    punctuated = bool(separator.strip())

    if match.group("side"):
        # Only ever a position when the whole folder is numbered by side.
        number = _as_number(match.group("sidetrack"))
        if not number or doubtful:
            return None, ""
        return _Index(number, None, _DOUBTFUL, side=match.group("side").upper()), rest

    if match.group("dtrack"):
        if match.group("join").lower() == "t" and not match.group("dprefix"):
            return None, ""
        track = _as_number(match.group("dtrack"))
        disc = _as_number(match.group("disc"))
        if not track or not disc:
            return None, ""
        sure = bool(match.group("dprefix")) or match.group("dtrack").startswith("0")
        plain = None
        if not match.group("dprefix") and not match.group("open") and not match.group("hash"):
            padded = match.group("disc").startswith("0")
            plain = (
                disc,
                (match.group("dtrack") + separator + match.group("rest")).strip(),
                _STRONG if padded else _MEDIUM,
            )
        if doubtful or len(match.group("dtrack")) == 1 or (not rest and not more_fields):
            # "1-7 Title", "01-22": as easily something else.
            return _Index(track, disc, _DOUBTFUL, plain=plain), rest
        return _Index(track, disc, _STRONG if sure else _MEDIUM, plain=plain), rest

    text = match.group("number")
    track = _as_number(text)
    if not track:
        if len(text) == 2 and not doubtful and (rest or more_fields):
            # "00 - Yard Call": the track before the first.
            return _Index(0, None, _STRONG), rest
        return None, ""
    padded = text.startswith("0") and len(text) >= 2
    if len(text) == 4 and not doubtful:
        return _Index(track, None, _STRONG), rest
    if len(text) == 3 and not padded:
        return _Index(track, None, _DOUBTFUL if doubtful else _WEAK, hundreds=True), rest
    if doubtful:
        return _Index(track, None, _DOUBTFUL, padded_hundreds=padded and len(text) == 3), rest
    if padded or match.group("word"):
        strength = _STRONG
    elif bracketed or punctuated or (not rest and more_fields):
        # "7. Title", "(7) Title", "7 - Title": written as a list is.
        strength = _MEDIUM
    else:
        # "7 Rings", "22": a number and a name, or a name.
        strength = _WEAK
    return (
        _Index(
            track,
            None,
            strength,
            padded_hundreds=padded and len(text) == 3,
            padded=padded and len(text) == 2,
            announced=bool(match.group("announced")),
        ),
        rest,
    )


def _is_label_field(field: str) -> bool:
    """A field that is a download's label and no part of a name: a site's
    address, a bit rate, "Official Video". One word alone is not enough
    ("Video" is a song)."""
    text = field.strip()
    if _JUNK_GROUP.match(text):
        return True
    return len(text.split()) >= 2 and _is_junk_bracket(text)


# The key and the tempo a DJ's tool writes on a name: "8A", "124".
_KEY_FIELD = re.compile(r"^(?:1[0-2]|0?[1-9])[ABab]$")
_TEMPO_FIELD = re.compile(r"^(\d{2,3})(?:\s*bpm)?$", flags=re.IGNORECASE)


def _without_key_and_tempo(fields: tuple) -> tuple:
    """"8A - 124 - Artist - Title", "Artist - Title - 124 - 8A": a key and a
    tempo together at one end of a name are neither a position nor a name.
    Only as a pair, and only with two fields left."""
    if len(fields) < 4:
        return fields
    for pair, rest in ((fields[:2], fields[2:]), (fields[-2:], fields[:-2])):
        keys = [field for field in pair if _KEY_FIELD.match(field)]
        tempos = [field for field in pair if _TEMPO_FIELD.match(field) and 50 <= int(_TEMPO_FIELD.match(field).group(1)) <= 220]
        if len(keys) == 1 and len(tempos) == 1:
            return rest
    return fields


def _whole_brackets(fields: Tuple[str, ...]) -> Tuple[str, ...]:
    """ "Salt (rehearsal take - with count-in)" is one field: a separator
    inside a bracket separates nothing. Fields are put back together where
    one opens a bracket and the next, or the one after, closes it."""
    if len(fields) < 2:
        return fields
    joined: list[str] = []
    position = 0
    while position < len(fields):
        field = fields[position]
        opened = _left_open(field)
        end = position
        if opened:
            for ahead in (position + 1, position + 2):
                if ahead >= len(fields):
                    break
                opened = _left_open(fields[ahead], opened)
                if not opened:
                    end = ahead
                    break
                if opened is None:
                    break
        joined.append(" - ".join(fields[position : end + 1]))
        position = end + 1
    return tuple(joined)


def _left_open(text: str, already: Optional[str] = "") -> Optional[str]:
    """The brackets `text` leaves open, after those `already` open: "" when
    every one is closed, None when it closes one that was never opened."""
    stack = list(already or "")
    for char in text:
        if char in _BRACKETS:
            stack.append(char)
        elif char in _OPENERS:
            if not stack or stack[-1] != _OPENERS[char]:
                return None
            stack.pop()
    return "".join(stack)


def _cut(stem: str) -> _Cut:
    fields = _whole_brackets(tuple(part.strip() for part in _FIELD_SEPARATOR.split(stem) if part.strip()))
    fields = _without_key_and_tempo(fields)
    if len(fields) >= 2 and fields[0] == "NA":
        # What a downloader writes where it was told nothing: no artist.
        fields = fields[1:]
    if len(fields) >= 3 and _DISC_AND_TRACK_ID.match(fields[0]):
        # "SBK041-07 - Marlow Finch - Salt": the disc a song is on and its
        # place there, as a catalogue numbers them. Not a name.
        fields = fields[1:]
    if len(fields) >= 3:
        # "www.site.com - Artist - Title", "Artist - Title - Official Video",
        # "Artist - Title - YouTube".
        last = len(fields) - 1
        kept = tuple(
            field
            for position, field in enumerate(fields)
            if not _is_label_field(field) and not (position in (0, last) and field.casefold() in _SITE_WORDS)
        )
        if len(kept) >= 2:
            fields = kept
    elif len(fields) == 2 and (_JUNK_GROUP.match(fields[1]) or fields[1].casefold() in _SITE_WORDS):
        fields = fields[:1]
    elif len(fields) == 2 and _JUNK_GROUP.match(fields[0]):
        fields = fields[1:]
    if not fields:
        return _Cut(stem=stem, fields=(stem,) if stem else ())
    disc = None
    if len(fields) >= 2:
        named = _DISC_FIELD.match(fields[0])
        if named and int(named.group(1)) > 0:
            disc = int(named.group(1))
            fields = fields[1:]
    tail = None
    if len(fields) >= 2 and _PLAIN_NUMBER.match(fields[-1]):
        tail = _as_number(fields[-1])
    lead, rest = _leading_index(fields[0], len(fields) > 1)
    if lead is None and len(fields) >= 2:
        # "Marlow Finch - 01 Salt", "Marlow Finch - Glass Harbor - 03. Salt":
        # the number leads the last field. Only one written the way a
        # track's is; "Artist - 99 Problems" is a title.
        led = _FIELD_LED_BY_NUMBER.match(fields[-1])
        if led and _as_number(led.group(1)):
            fields = fields[:-1] + (led.group(1), led.group(2).strip())
    inner = None
    inner_at = 0
    # Not the first field (that is the lead) and not the last: "Artist -
    # Title - 07" ends in a title.
    inners = []
    for position in range(1, len(fields) - 1):
        match = _NUMBER_FIELD.match(fields[position])
        if not match:
            continue
        track = _as_number(match.group(2))
        if track or set(match.group(2)) == {"0"}:
            # ("00" is a number too: the track before the first.)
            found = _Index(track or 0, _as_number(match.group(1)) if match.group(1) else None, _STRONG)
            inners.append((position, found, fields[position]))
    if inners:
        # More than one: a record can be called "21" or "10-10". The one
        # written the way a track's number is, else the one nearest the
        # title. (The folder may say otherwise: see `_tracks_that_vary`.)
        padded = [entry for entry in inners if re.fullmatch(r"0\d+\.?", entry[2])]
        inner_at, inner, _text = (padded or inners)[-1]
    return _Cut(
        stem=stem, fields=fields, lead=lead, lead_rest=rest, inner=inner, inner_at=inner_at, disc=disc, tail=tail,
        inners=tuple(inners),
    )


@dataclass(frozen=True)
class _Numbering:
    """How the numbers that lead a folder's names are to be taken."""

    # "all": they run like positions, so every one is. "strong": most files
    # have none, so only one that could be nothing else. "plain": each on
    # its own strength.
    mode: str = "plain"
    # 101, 102 … 201: the first digit is the disc.
    hundreds: bool = False
    # "A1", "A2", "B1": (side, number) -> the position on the record.
    sides: Optional[dict] = None
    # "2 - 07 - Title": the number in front is the disc.
    disc_field: bool = False
    # The folder's names end in their number: "Artist - Title - 07".
    tails: bool = False
    # Files are numbered "001", "002": three digits wide, so "100" is the
    # hundredth and not a disc and a track.
    wide: bool = False
    # Every name leads with two digits, no number twice, and some of them
    # with a nought in front ("02 …", "06 …", "10 …"): a few songs of a
    # record, and "10" is as much a position as "06" is.
    two_wide: bool = False


def _sides(cuts: list[_Cut]) -> Optional[dict]:
    """The positions of a folder numbered the way a record's sleeve is:
    A1, A2, B1 … At least three files, nearly all of them so numbered, no
    number twice, and a side A that begins at one."""
    sided = [cut.lead for cut in cuts if cut.lead is not None and cut.lead.side]
    if len(cuts) < 2 or len(sided) * 5 < len(cuts) * 4:
        return None
    if len(cuts) < 3 and (len(sided) != len(cuts) or {lead.side for lead in sided} != {"A", "B"}):
        # Two files: only a single's two sides, "A1" and "B1".
        return None
    places = sorted({(lead.side, lead.track) for lead in sided})
    if len(places) != len(sided) or places[0] != ("A", 1):
        return None
    return {place: position + 1 for position, place in enumerate(places)}


def _disc_fields(cuts: list[_Cut]) -> bool:
    """Whether the folder's names read "disc - track - title": at least two
    files lead with a bare number, and nearly all of those follow it with
    another."""
    led = [cut for cut in cuts if cut.lead is not None and not cut.lead_rest and len(cut.fields) >= 3 and not cut.lead.side]
    if len(led) < 2 or len(led) * 2 < len(cuts):
        return False
    paired = [cut for cut in led if _PLAIN_NUMBER.match(cut.fields[1])]
    if len(paired) * 5 < len(led) * 4:
        return False
    # The number in front repeats (it is the disc); the one behind does not.
    return len({(cut.lead.track, int(cut.fields[1])) for cut in paired}) == len(paired) and (
        len({cut.lead.track for cut in paired}) < len(paired) or len(paired) == 1
    )


def _tails(cuts: list[_Cut]) -> bool:
    """Whether the folder's names end in their number: at least three
    files, nearly all ending in a number, no number twice, beginning at one
    or two, and no numbers in front."""
    if len(cuts) < 3 or any(cut.lead is not None and cut.lead.strength >= _MEDIUM for cut in cuts):
        return False
    tails = [cut.tail for cut in cuts if cut.tail is not None]
    if len(tails) * 5 < len(cuts) * 4 or len(set(tails)) != len(tails):
        return False
    return min(tails) <= 2 and max(tails) <= len(cuts) + 3


def _without_false_discs(cuts: list[_Cut]) -> list[_Cut]:
    """The cuts, with a number that looks like a disc and a track ("02-7",
    "04-22") read as a number and a name where that is what the folder's
    numbers are: at most half of them look that way, the rest are plain."""
    leads = [cut.lead for cut in cuts if cut.lead is not None and not cut.lead.side]
    paired = [lead for lead in leads if lead.disc is not None and lead.plain is not None]
    if not paired or len(paired) * 2 > len(leads) or len(leads) < 3:
        return cuts
    adjusted = []
    for cut in cuts:
        lead = cut.lead
        if lead is not None and lead.disc is not None and lead.plain is not None:
            number, rest, strength = lead.plain
            cut = replace(cut, lead=_Index(number, None, strength), lead_rest=rest)
        adjusted.append(cut)
    return adjusted


def _inner_at(cut: _Cut, place: int) -> int:
    return next(entry[1].track for entry in cut.inners if entry[0] == place)


def _counts_up(numbers: list[int]) -> bool:
    """Whether a folder's numbers look like positions on a record: no two
    alike, starting at the beginning, with no more gaps than files."""
    return len(set(numbers)) == len(numbers) and min(numbers) <= 2 and max(numbers) <= len(numbers) * 2 + 1


def _tracks_that_vary(cuts: list[_Cut]) -> list[_Cut]:
    """Names with two numbers that could be the track's ("Artist - 9 - 10 -
    Title"): across a folder, the one that changes from file to file is the
    track, and the one every file shares is part of a name."""
    groups: dict[tuple, list[int]] = {}
    for index, cut in enumerate(cuts):
        if len(cut.inners) >= 2:
            groups.setdefault((len(cut.fields), tuple(entry[0] for entry in cut.inners)), []).append(index)
    settled = list(cuts)
    for (_columns, places), members in groups.items():
        if len(members) < 3:
            continue
        spread = {
            place: len({next(entry[2] for entry in cuts[index].inners if entry[0] == place) for index in members})
            for place in places
        }
        most = max(spread.values())
        best = [place for place in places if spread[place] == most]
        if len(best) > 1:
            # Both change ("1 - 7", "2 - 22", "3 - 99"): the one that
            # counts up from the start is the track; the other is a title.
            best = [place for place in best if _counts_up([_inner_at(cuts[index], place) for index in members])]
        if len(best) != 1:
            continue
        for index in members:
            if cuts[index].inner_at != best[0]:
                found = next(entry for entry in cuts[index].inners if entry[0] == best[0])
                settled[index] = replace(cuts[index], inner=found[1], inner_at=found[0])
    return settled


def _numbering(cuts: list[_Cut]) -> _Numbering:
    numbering = _numbering_of(cuts)
    if sum(1 for cut in cuts if cut.lead is not None and cut.lead.padded_hundreds) >= 2:
        numbering = replace(numbering, wide=True)
    if numbering.mode == "plain" and _two_wide(cuts):
        numbering = replace(numbering, two_wide=True)
    if numbering.mode != "all" and not numbering.sides and _tails(cuts):
        return replace(numbering, tails=True)
    return numbering


# How many songs a record runs to, at the most, for a number with nothing
# else to vouch for it.
_LONGEST_RECORD = 30


def _is_two_wide(lead: Optional[_Index]) -> bool:
    """A lead written as two digits and nothing more: "07", "10"."""
    return (
        lead is not None
        and not lead.side
        and lead.disc is None
        and not lead.hundreds
        and not lead.padded_hundreds
        and (lead.padded or (10 <= lead.track <= 99 and lead.strength in (_WEAK, _MEDIUM)))
    )


def _two_wide(cuts: list[_Cut]) -> bool:
    """Whether a folder's names all lead with two digits, no number twice,
    and at least one with a nought in front: what is left of a record when
    only some of its songs are kept ("01", "02", "06", "10")."""
    if len(cuts) < 2:
        return False
    leads = [cut.lead for cut in cuts]
    if not all(_is_two_wide(lead) for lead in leads):
        return False
    numbers = [lead.track for lead in leads]
    return len(set(numbers)) == len(numbers) and any(lead.padded for lead in leads)


def _numbering_of(cuts: list[_Cut]) -> _Numbering:
    total = len(cuts)
    sides = _sides(cuts)
    if sides:
        return _Numbering(mode="all", sides=sides)
    disc_field = _disc_fields(cuts)
    leads = [cut.lead for cut in cuts if cut.lead is not None and not cut.lead.side]
    if total == 2 and len(leads) == 2 and {lead.track for lead in leads} == {1, 2} and not any(lead.disc for lead in leads):
        # A single and its other side.
        return _Numbering(mode="all", disc_field=disc_field)
    if total < 3 or not leads:
        return _Numbering(hundreds=_hundreds(cuts), disc_field=disc_field)
    share = len(leads) / total
    if share < 0.5:
        return _Numbering(mode="strong", disc_field=disc_field)
    hundreds = _hundreds(cuts)
    if disc_field:
        return _Numbering(mode="all", hundreds=False, disc_field=True)
    if share >= 0.8:
        tracks = [(lead.disc or 0, lead.track) for lead in leads]
        if hundreds:
            tracks = [(track // 100, track % 100) if lead.hundreds else (disc, track) for lead, (disc, track) in zip(leads, tracks)]
        distinct = len(set(tracks))
        numbers = [track for _disc, track in tracks]
        plain = sum(1 for lead in leads if lead.strength > _DOUBTFUL or (lead.hundreds and hundreds))
        if (
            distinct >= 0.8 * len(tracks)
            and min(numbers) <= 2
            and max(numbers) <= len(tracks) + 3
            and plain * 2 >= len(leads)
        ):
            return _Numbering(mode="all", hundreds=hundreds)
        if (
            len(leads) == total
            and total >= 4
            and not hundreds
            and not any(lead.disc for lead in leads)
            and distinct == len(tracks)
            and max(numbers) - min(numbers) + 1 == len(tracks)
            and plain * 2 >= len(leads)
        ):
            # "8 …", "9 …", "10 …", "11 …": every file numbered, a run with
            # no gap in it. Part of a record, wherever the rest of it is.
            return _Numbering(mode="all")
    return _Numbering(mode="plain", hundreds=hundreds)


def _hundreds(cuts: list[_Cut]) -> bool:
    """Whether the folder's files are numbered 101, 102 … 201: the first
    digit the disc. True when at least two files lead with different
    three-digit numbers, each a possible disc and track with a track one
    among them, no file is numbered 001, and such files are most of the
    folder. (Two singles by 112 and 311 in one folder are not a set.)"""
    if len(cuts) < 2:
        return False
    numbers = set()
    for cut in cuts:
        if cut.lead is None:
            continue
        if cut.lead.padded_hundreds:
            return False
        if cut.lead.hundreds:
            numbers.add(cut.lead.track)
    if len(numbers) < 2 or len(numbers) * 2 < len(cuts):
        return False
    if not all(1 <= number % 100 <= 99 for number in numbers):
        return False
    return any(number % 100 == 1 for number in numbers)


@dataclass(frozen=True)
class _Name:
    """A name with its number settled: the text fields that are left, how
    many of them stood in front of a number in the middle, and the number."""

    stem: str
    fields: Tuple[str, ...]
    heads: int = 0
    track: Optional[int] = None
    disc: Optional[int] = None
    # The name was nothing but its number ("05", "Track 05").
    bare: bool = False
    # ... and the number is a machine's count of its recordings, or the
    # name the time one was made.
    unnamed: bool = False
    counted: bool = False


def _settle_number(cut: _Cut, numbering: _Numbering, is_name: Callable[[str], bool]) -> _Name:
    fields = list(cut.fields)
    lead = cut.lead
    rest_text = cut.lead_rest
    if numbering.tails and cut.tail is not None:
        return _Name(stem=cut.stem, fields=tuple(fields[:-1]), track=cut.tail, disc=cut.disc)
    if lead is not None and lead.side:
        place = numbering.sides.get((lead.side, lead.track)) if numbering.sides else None
        if place is None:
            lead = None
        else:
            lead = _Index(place, None, _STRONG)
    if lead is not None and numbering.disc_field and not cut.lead_rest and len(fields) >= 3 and _PLAIN_NUMBER.match(fields[1]):
        track = _as_number(fields[1])
        if track:
            return _Name(stem=cut.stem, fields=tuple(fields[2:]), track=track, disc=lead.track)
    if lead is not None:
        if numbering.mode == "all":
            taken = True
        elif is_name(_name_key(fields[0])):
            # "50 Cent", "070 Shake": the folders, the tags or the library
            # know the whole field as an artist.
            taken = False
        elif lead.hundreds:
            taken = numbering.hundreds or numbering.wide
        elif numbering.mode == "strong":
            taken = lead.strength >= _STRONG
        elif lead.strength == _WEAK and rest_text and len(fields) >= 2 and is_name(_name_key(rest_text)):
            # "3 Marlow Finch - Salt", where Marlow Finch is known.
            taken = True
        elif numbering.two_wide and _is_two_wide(lead) and (lead.padded or lead.track <= _LONGEST_RECORD):
            # "10 Last Bus Home" beside "02 …" and "06 …". (Not "99 Paper
            # Boats": past what a record runs to, it is as likely a name.)
            taken = True
        else:
            taken = lead.strength >= _MEDIUM
            if not taken and lead.strength == _WEAK and rest_text and len(fields) == 1 and not lead.announced:
                # "7 Rings", with no folder to say which it is: the name is
                # kept whole and the number kept too. Either is right for
                # one of the two things it can be, and neither does harm.
                return _Name(stem=cut.stem, fields=tuple(fields), track=lead.track)
        if taken:
            track, disc = lead.track, lead.disc
            if lead.hundreds and numbering.hundreds:
                track, disc = lead.track % 100, lead.track // 100
            disc = disc or cut.disc
            if rest_text:
                fields[0] = rest_text
            else:
                fields = fields[1:]
            if not fields:
                return _Name(stem=cut.stem, fields=(cut.stem,), track=track, disc=disc, bare=True)
            return _Name(stem=cut.stem, fields=tuple(fields), track=track, disc=disc)
    if cut.inner is not None:
        position = cut.inner_at
        rest = fields[:position] + fields[position + 1:]
        return _Name(
            stem=cut.stem, fields=tuple(rest), heads=position, track=cut.inner.track, disc=cut.inner.disc or cut.disc
        )
    return _Name(stem=cut.stem, fields=tuple(fields), disc=cut.disc)


# --- 3. What each field is --------------------------------------------------------


@dataclass(frozen=True)
class _Evidence:
    """What is known about a folder from outside its names."""

    artists: frozenset = frozenset()
    albums: frozenset = frozenset()
    titles: frozenset = frozenset()
    known: Optional[KnownNames] = None
    # The artists the tags of the folder's files name (not its folders).
    tagged: frozenset = frozenset()
    # The albums without what stands in brackets at their end.
    album_cores: frozenset = frozenset()
    # The folder's own name, when it may be an artist's (see FolderParts).
    possible: str = ""
    # The acts a folder's artist is made of, where it names several ("Marlow
    # Finch + Ada Vale"): each may be who plays one of its songs.
    partners: frozenset = frozenset()
    # Something other than the names says who the artist is.
    has_artist: bool = False
    # And something other than that folder's name agrees: a tag in the
    # folder, or the library.
    artist_confirmed: bool = False
    various: bool = False

    def is_artist(self, key: str) -> bool:
        return bool(key) and (key in self.artists or _SEEDED_NAMES.has(key) or (self.known is not None and self.known.has(key)))


@dataclass
class _Group:
    """The names in a folder that are cut the same way, column by column."""

    size: int
    # How many names the whole folder has.
    folder: int
    columns: int
    heads: int
    shared: list
    distinct: list
    artist_hits: list
    album_hits: list
    title_hits: list
    years: list
    template: Optional[Tuple[str, ...]] = None
    # For each column: its fields differ by a count and nothing else
    # ("Chapter One", "Chapter Two"), and how many of them say which
    # recording and no more ("Live", "Acoustic").
    counted: list = field(default_factory=list)
    versions: list = field(default_factory=list)
    # The names in front of the numbers differ, and each has its own count
    # from one: the files of several records lie in the one folder.
    restarts: bool = False


@dataclass
class _FolderReading:
    names: dict
    groups: dict
    dominant: Optional[_Group]
    # How many of the names end in each bracketed year; counted when asked.
    year_endings: Optional[dict] = None
    # The artists its names carry; worked out when asked.
    artists_named: Optional[frozenset] = None
    # Four names in five have no number and more than one field.
    unnumbered: bool = False


def _names_ending_in_year(reading: _FolderReading, year: str) -> int:
    if reading.year_endings is None:
        counts: dict[str, int] = {}
        for other in reading.names.values():
            ending = _trailing_bracket(other.stem)
            if ending and _YEAR_TEXT.match(ending[1].strip()):
                counts[ending[1].strip()] = counts.get(ending[1].strip(), 0) + 1
        reading.year_endings = counts
    return reading.year_endings.get(year, 0)


_EDGE_MARKS = " " + _MARKS + "_.,"


# What a file manager calls a copy: "Copy of Salt", "Salt - Copy".
_COPY_OF = re.compile(r"^copy\s+(?:\(\d+\)\s+)?of\s+(?=\S)", flags=re.IGNORECASE)
_COPY_FIELD_END = re.compile(
    r"^(?P<head>.*\S)\s+[" + re.escape(_DASHES) + r"]\s+copy(?:\s*\(\d+\))?$", flags=re.IGNORECASE
)
# What a browser calls a file it has downloaded before: "Salt (1)".
_DOWNLOADED_AGAIN = re.compile(r"^(?P<head>.*[^\W\d_].*?)\s*\([1-9]\)$")


def _without_copy_marks(tidied: list[str]) -> list[str]:
    """ "Salt (2)", "Salt copy": a second copy of a file, where the file it
    is a copy of stands beside it. What only a copy is ever called goes
    wherever it stands: "Copy of Salt", "Salt - Copy", and "Salt (1)" on a
    name with no track number in front (a record's "03 Intro (2)" may be
    called that)."""
    keys = {_name_key(text) for text in tidied}
    cleaned = []
    for text in tidied:
        text = _COPY_OF.sub("", text).strip() or text
        ended = _COPY_FIELD_END.match(text)
        if ended:
            text = ended.group("head").rstrip(_EDGE_MARKS) or text
        match = _COPY_MARK.match(text) or _COPY_BY_A_MACHINE.match(text)
        if not match and re.match(r"^\d", text):
            # "03 Salt 1" beside "03 Salt": a position holds one song, so
            # the second file with it is a second copy.
            match = _COPY_COUNTED.match(text)
        head = match.group("head").rstrip(_EDGE_MARKS) if match else ""
        again = _DOWNLOADED_AGAIN.match(text)
        if head and _name_key(head) in keys:
            text = head
        elif again and not re.match(r"^[\(\[#]?\d", text):
            text = again.group("head").rstrip(_EDGE_MARKS) or text
        cleaned.append(text)
    return cleaned


def _numbers_after_a_shared_start(tidied: list[str]) -> list[str]:
    """ "Marlow Finch - Glass Harbor 01 Salt": a number that stands at the
    same place in a folder's names, after words they all share, is the
    track's, whatever does or does not separate it from them. Only numbers
    written the way a record's are (one of them "0N", or a run from the
    start); a folder of "Artist - 99 Problems" and "Artist - 7 Rings" is
    left alone."""
    if len(tidied) < 3:
        return tidied
    words = [text.split() for text in tidied]
    places: dict[tuple, list[int]] = {}
    for index, listed in enumerate(words):
        cut = _cut(tidied[index])
        if cut.lead is not None or cut.inner is not None or cut.disc is not None:
            # Numbered already, the way names are ("Track 01 - Salt").
            continue
        for place in range(1, len(listed) - 1):
            if _NUMBER_WORD.match(listed[place]):
                places.setdefault((place, tuple(word.casefold() for word in listed[:place])), []).append(index)
    rewritten = list(tidied)
    done: set[int] = set()
    for (place, start), members in sorted(places.items(), key=lambda item: (-len(item[1]), item[0][0])):
        if len(members) < 3 or len(members) * 5 < len(tidied) * 4 or not any(_LETTER_WORD.search(word) for word in start):
            continue
        digits = [_NUMBER_WORD.match(words[index][place]).group(1) for index in members]
        numbers = sorted({int(text) for text in digits})
        if len(numbers) * 5 < len(members) * 4:
            continue
        padded = any(len(text) >= 2 and text.startswith("0") for text in digits)
        run = numbers[0] <= 2 and (numbers[-1] - numbers[0] + 1) * 2 <= len(numbers) * 3
        if not (padded or run):
            continue
        for index, number in zip(members, digits):
            if index in done:
                continue
            head = " ".join(words[index][:place]).rstrip(_EDGE_MARKS)
            rest = " ".join(words[index][place + 1:]).lstrip(_EDGE_MARKS)
            if head and rest:
                rewritten[index] = f"{head} - {number} - {rest}"
                done.add(index)
    return rewritten


# A number between two bare dashes, in a name that has spaces: "Marlow
# Finch-Glass Harbor-03-Salt".
_TIGHT_NUMBER = re.compile(r"(?<=[^\W\d_])[" + re.escape(_DASHES) + r"](\d{1,3})[" + re.escape(_DASHES) + r"](?=[^\W_])")


def _numbers_between_bare_dashes(tidied: list[str], evidence: Optional["_Evidence"] = None) -> list[str]:
    """ "Marlow Finch-Glass Harbor-03-Salt": typed with a bare dash for a
    separator. A number standing between two of them is the track's, where
    the names beside it are written that way too (three of them, most of
    the folder) or it is written the way a track's is ("03"). What stands
    in front of it is cut at its dash when it has one, and the names
    beside it have one too."""
    found = []
    for index, text in enumerate(tidied):
        if _FIELD_SEPARATOR.search(text) or not re.search(r"\s", text):
            continue
        matches = list(_TIGHT_NUMBER.finditer(text))
        if len(matches) == 1:
            found.append((index, matches[0]))
    if not found:
        return tidied
    agreed = len(found) >= 3 and len(found) * 5 >= len(tidied) * 3
    taken = [
        (index, match) for index, match in found
        if agreed or (len(match.group(1)) == 2 and match.group(1).startswith("0"))
    ]
    heads = [tidied[index][: match.start()] for index, match in taken]
    # What stands whole in front of another name's number: a name by itself.
    alone = {_name_key(head) for head in heads if not _LETTER_DASH.search(head)} - {""}

    def vouched(text: str) -> bool:
        key = _name_key(text)
        return bool(key) and (
            key in alone or (evidence is not None and (evidence.is_artist(key) or key in evidence.albums))
        )

    def one_dash(head: str) -> Optional["re.Match"]:
        # ("Jay-Z-01-Intro": a dash in a name typed without a space is in
        # a word.)
        if len(_LETTER_DASH.findall(head)) != 1 or not re.search(r"\s", head):
            return None
        return _LETTER_DASH.search(head)

    dashed = sum(1 for head in heads if one_dash(head))
    most = len(taken) >= 3 and dashed * 5 >= len(taken) * 4
    rewritten = list(tidied)
    for (index, match), head in zip(taken, heads):
        rest = tidied[index][match.end():]
        dash = one_dash(head)
        if dash and not (evidence is not None and evidence.is_artist(_name_key(head))):
            left, right = head[: dash.start()].strip(), head[dash.end():].strip()
            if most or vouched(left) or vouched(right):
                head = f"{left} - {right}"
        rewritten[index] = f"{head} - {match.group(1)} - {rest}"
    return rewritten


_SIDE_LETTER = re.compile(r"^([A-Ha-h])\s*[" + re.escape(_DASHES) + r".:)]\s+(\S.*)$")


def _lettered_sides(tidied: list[str]) -> list[str]:
    """ "A - Salt", "B - Low Tide": a record's sides with one song each.
    Only when every name in the folder is lettered, from A on, none twice."""
    if len(tidied) < 2:
        return tidied
    found = [_SIDE_LETTER.match(text) for text in tidied]
    if not all(found):
        return tidied
    letters = sorted(match.group(1).upper() for match in found)
    if letters != [chr(ord("A") + place) for place in range(len(letters))]:
        return tidied
    return [f"{ord(match.group(1).upper()) - ord('A') + 1:02d} - {match.group(2)}" for match in found]


def _names_led_by_the_artist(stems: Iterable[str], tidied: list[str], evidence: _Evidence) -> list[str]:
    """ "01_Marlow_Finch_Salt": a name typed with no spaces has nothing
    between its fields. Where the folder or the tags in it say who the
    artist is, and the folder's names begin with that name, it is cut
    there."""
    if not evidence.artists:
        return tidied
    candidates = []
    for index, (stem, text) in enumerate(zip(stems, tidied)):
        if re.search(r"\s", stem.strip()) or _FIELD_SEPARATOR.search(text):
            continue
        listed = text.split()
        lead = 1 if listed and _NUMBER_WORD.match(listed[0]) else 0
        for count in range(min(len(listed) - lead - 1, 6), 0, -1):
            if _name_key(" ".join(listed[lead : lead + count])) in evidence.artists:
                candidates.append((index, lead, count, listed))
                break
    if len(candidates) < 2 or len(candidates) * 5 < len(tidied) * 4:
        return tidied
    rewritten = list(tidied)
    for index, lead, count, listed in candidates:
        number = f"{listed[0]} - " if lead else ""
        rewritten[index] = f"{number}{' '.join(listed[lead : lead + count])} - {' '.join(listed[lead + count:])}"
    return rewritten


def _without_the_releasers_name(stems: Tuple[str, ...], folder_name: Optional[str]) -> list[str]:
    """ "01-marlow_finch-salt-mossa" in "Marlow_Finch-Glass_Harbor-2004-MOSSA":
    the name a release ends in, on every file of it. Only what the folder
    ends in too, on names typed without spaces, and most of them."""
    listed = list(stems)
    folder = _nfc(folder_name or "").strip()
    if not folder or re.search(r"\s", folder):
        return listed
    pieces = _TIGHT_DASH.sub("\x00", folder).split("\x00")
    tag = pieces[-1].casefold()
    if len(pieces) < 3 or not re.fullmatch(r"[^\W_]{2,12}", tag) or _YEAR_TEXT.match(tag):
        return listed

    def marked(stem: str) -> bool:
        return (
            not re.search(r"\s", stem)
            and len(stem) > len(tag) + 1
            and stem[-len(tag) - 1] in _DASHES
            and stem.casefold().endswith(tag)
        )

    hits = [marked(stem) for stem in listed]
    if sum(hits) < 3 or sum(hits) * 5 < len(listed) * 4:
        return listed
    return [stem[: -len(tag) - 1] if hit else stem for stem, hit in zip(listed, hits)]


# The mark a release's files end in: who made it, or what from ("-SMR").
_SHARED_MARK = re.compile(r"^[A-Z0-9]{2,6}$")


def _without_a_shared_mark(stems: list[str], evidence: _Evidence) -> list[str]:
    """ "01-01-Marlow_Finch-Salt-SMR": a short mark in capitals that every
    name in the folder ends in, on names typed without spaces. No title
    is on every file, and no artist's name known here is dropped."""
    if len(stems) < 3:
        return stems
    tails = []
    for stem in stems:
        text = _nfc(stem).strip()
        pieces = _TIGHT_DASH.sub("\x00", text).split("\x00")
        if re.search(r"\s", text) or len(pieces) < 3 or not _SHARED_MARK.match(pieces[-1]):
            return stems
        if not re.search(r"[a-z]", text):
            return stems
        tails.append(pieces[-1])
    if len(set(tails)) != 1 or re.fullmatch(r"\d+", tails[0]) or evidence.is_artist(_name_key(tails[0])):
        return stems
    return [_nfc(stem).strip()[: -len(tails[0]) - 1] for stem in stems]


_SHARED_LEAD = re.compile(r"^([A-Z]{2,5})_(?=[^\s_])")


def _without_a_shared_lead(stems: list[str], evidence: _Evidence) -> list[str]:
    """ "ES_Paper Boats - Marlow Finch": a few capitals and an underscore
    that every name in the folder begins with, on names that have spaces
    of their own. Where a library stamps what it gives out."""
    if len(stems) < 3:
        return stems
    leads = set()
    for stem in stems:
        match = _SHARED_LEAD.match(stem.strip())
        if not match or " " not in stem.strip():
            return stems
        leads.add(match.group(1))
    if len(leads) != 1 or evidence.is_artist(_name_key(next(iter(leads)))):
        return stems
    return [stem.strip()[len(next(iter(leads))) + 1:] for stem in stems]


# A label's number for a release, in front of a file's own number:
# "hbr031_01_marlow_finch_-_salt".
_CODE_LEAD = re.compile(r"^(?P<code>[A-Za-z]{2,8}[-_]?\d{2,6}[A-Za-z]?)[\s_.\-]+(?=\d{1,3}(?!\d))")


def _without_the_labels_number(stems: list[str], folder_name: Optional[str]) -> list[str]:
    """Names that all begin with the number the folder's own name files
    the release under, without it."""
    folder = _nfc(folder_name or "").casefold()
    if not folder or len(stems) < 3:
        return stems
    leads = [_CODE_LEAD.match(stem) for stem in stems]
    codes = {lead.group("code").casefold() for lead in leads if lead}
    if len(codes) != 1 or not all(leads):
        return stems
    code = next(iter(codes))
    if not re.search(r"(?<![^\W_])" + re.escape(code) + r"(?![^\W_])", folder):
        return stems
    return [stem[lead.end():] for stem, lead in zip(stems, leads)]


def _records_in_brackets(stems: list[str]) -> list[str]:
    """ "(Marlow Finch - Glass Harbor) 01 - Salt": whose song and off what
    record, in a bracket in front of every name. Read as the fields they
    are, where most of the folder is named so and each bracket stands on
    more than one name."""
    opened = [_leading_bracket(_nfc(stem).strip()) for stem in stems]
    carried = [
        found is not None and found[2] in "([" and len([part for part in _FIELD_SEPARATOR.split(found[0]) if part.strip()]) == 2
        for found in opened
    ]
    if sum(carried) < 3 or sum(carried) * 5 < len(stems) * 4:
        return stems
    counts = Counter(found[0] for found, hit in zip(opened, carried) if hit)
    return [
        f"{found[0]} - {found[1]}" if hit and counts[found[0]] >= 2 else stem
        for stem, found, hit in zip(stems, opened, carried)
    ]


# A file's number in brackets, standing as a field: "Artist - (01) - Title".
_NUMBER_IN_BRACKETS = re.compile(
    r"(?<=\s[" + re.escape(_DASHES) + r"]\s)[\(\[]\s*(\d{1,3})\s*[\)\]](?=\s[" + re.escape(_DASHES) + r"]\s)"
)


# "audio_01", "split-track01", "TASCAM_0007", "Recording (2)": one word (or
# two) and a count.
_COUNTER_NAME = re.compile(
    r"^(?P<word>[^\W\d_](?:[^\d]*?[^\W\d_])?)[\s_.#-]*(?P<open>[\(\[]?)(?P<number>\d{1,6})[\)\]]?$"
)
_STAMP_DATE = r"(?:(?:19|20)\d{2}[-._]?(?:0[1-9]|1[0-2])[-._]?(?:[0-2]\d|3[01]))"
# A time of day written the way a clock is read, not the way a year is:
# "22h15m03s", "10.15.23", "10-15-23", "101523".
_STAMP_TIME = r"(?:[01]\d|2[0-3])(?:h[0-5]\d(?:m(?:[0-5]\ds?)?)?|[:.\-_][0-5]\d(?:[:.\-_][0-5]\d)?|[0-5]\d[0-5]\d)"
# "2019-08-30_07h41m26s", "Recording 2019-03-14 10.15.23", "…part2".
_STAMP_NAME = re.compile(
    r"^(?:[^\W\d_]+[\s_-]+){0,2}" + _STAMP_DATE + r"[\sT_-]+" + _STAMP_TIME + r"(?:[\s_-]*(?:part|pt)?[\s_.-]*\d{1,3})?$",
    flags=re.IGNORECASE,
)
# The same in front of a name: "vlc-record-2016-11-02-19h42m07s-Marlow
# Finch - Salt". When it was recorded, which is not when it came out.
_STAMP_LEAD = re.compile(
    r"^(?:[^\W\d_]{2,12}[\s_-]+){0,2}" + _STAMP_DATE + r"[\sT_-]" + _STAMP_TIME + r"[\s_-]+(?=.*[^\W\d_])",
    flags=re.IGNORECASE,
)


_UNDERSCORED_NUMBER = re.compile(r"(?<=[^_\s])_(?:\d{1,3}|\d{1,2}-\d{1,3})_(?=[^_\s])")


def _underscores_between_fields(stems: list[str]) -> list[str]:
    """ "Marlow Finch_Glass Harbor_03_Salt": in names that have spaces of
    their own, an underscore does not stand for one. Where the folder's
    names have their number between two of them, they are what the fields
    are parted by."""
    marked = {
        stem
        for stem in stems
        if " " in stem.strip()
        and _UNDERSCORED_NUMBER.search(stem)
        # ("Marlow Finch_-_03_-_Salt" is parted by its dashes.)
        and not re.search(r"[_\s][" + re.escape(_DASHES) + r"]+[_\s]", stem)
    }
    if len(marked) < 2 or len(marked) * 5 < len(stems) * 4:
        return stems
    return [re.sub(r"\s*_\s*", " - ", stem) if stem in marked else stem for stem in stems]


_WIDE_NUMBER_IN_LAST_FIELD = re.compile(r"^(?P<head>.*\S - )(?P<number>\d{3})\s+(?P<rest>[^\s-].*)$")
_LETTERED_NUMBER = re.compile(r"^(\d{1,3})([a-z])(?=\s*[-._:)]|\s|$)")
_NUMBER_OF_TOTAL = re.compile(r"^(\d{1,3})\s+of\s+(\d{1,3})(?=\s*[-._:)]|\s|$)", flags=re.IGNORECASE)
_NUMBER_AND_TOTAL = re.compile(r"^(\d{1,2})[-/](\d{1,2})(?=\s*[._:)]|\s|$)")


def _numbers_as_written(tidied: list[str]) -> list[str]:
    """Three ways a position is written that say more than the position:
    "05a" and "05b" (two parts of the fifth), "1 of 3", and "01-03" where
    the 03 is how many there are. Each only where the folder shows that is
    what it is."""
    lettered = Counter(match.group(1) for match in map(_LETTERED_NUMBER.match, tidied) if match)
    if any(count >= 2 for count in lettered.values()):
        tidied = [
            _LETTERED_NUMBER.sub(r"\1", text, count=1)
            if (match := _LETTERED_NUMBER.match(text)) and lettered[match.group(1)] >= 2
            else text
            for text in tidied
        ]
    wide = [match for match in map(_WIDE_NUMBER_IN_LAST_FIELD.match, tidied) if match]
    if (
        len(wide) >= 2
        and len(wide) * 5 >= len(tidied) * 4
        and len({(match.group("head"), match.group("number")) for match in wide}) == len(wide)
    ):
        # "Marlow Finch - Glass Harbor - 001 Salt": a number three digits
        # wide in front of the last field, on every name.
        tidied = [
            f"{match.group('head')}{match.group('number')} - {match.group('rest')}"
            if (match := _WIDE_NUMBER_IN_LAST_FIELD.match(text))
            else text
            for text in tidied
        ]
    for pattern in (_NUMBER_OF_TOTAL, _NUMBER_AND_TOTAL):
        found = [match for match in map(pattern.match, tidied) if match]
        totals = {int(match.group(2)) for match in found}
        places = [int(match.group(1)) for match in found]
        if (
            len(found) >= 2
            and len(totals) == 1
            and len(found) * 5 >= len(tidied) * 4
            and len(set(places)) == len(places)
            and min(places) >= 1
            and max(places) <= next(iter(totals))
            and (pattern is _NUMBER_OF_TOTAL or len(found) >= 3)
        ):
            tidied = [
                f"{int(match.group(1)):02d}{text[match.end():]}" if (match := pattern.match(text)) else text
                for text in tidied
            ]
    return tidied


def _machine_names(stems: Tuple[str, ...]) -> dict:
    """The names of a folder that a machine gave: stem -> (the number a
    disc's track has, or None; whether nobody named the file at all).

    A ripper that could not look a disc up calls its tracks "audio_01",
    "audio_02": one word and a count from one, two digits wide. That is a
    record whose songs have no names, and the count is their order. A
    recorder calls its files "ZOOM0007", "ZOOM0008", or by the clock: a
    count that starts nowhere, or a date and a time. Those are not a
    record, and the folder they were written into is not its name.
    """
    stamped = [stem for stem in stems if _STAMP_NAME.match(_nfc(stem).strip())]
    if stamped and len(stamped) == len(stems):
        return {stem: (None, True) for stem in stems}
    if len(stems) < 2:
        return {}
    word = None
    numbers: dict[str, str] = {}
    brackets = 0
    first_one = None
    for stem in stems:
        text = _nfc(stem).strip()
        match = _COUNTER_NAME.match(text)
        if match:
            key = " ".join(match.group("word").casefold().split())
            numbers[stem] = match.group("number")
            brackets += bool(match.group("open"))
        elif first_one is None:
            # "Recording" beside "Recording (2)": the first of them.
            key = " ".join(text.casefold().split())
            first_one = stem
        else:
            return {}
        if _FIELD_SEPARATOR.search(key):
            return {}
        if word is None:
            word = key
        elif key != word:
            return {}
    if len(numbers) < 2 or len(set(int(number) for number in numbers.values())) != len(numbers):
        return {}
    if first_one is not None and brackets != len(numbers):
        return {}
    counted = sorted(int(number) for number in numbers.values())
    from_one = (counted[0] <= 1 or (first_one is not None and counted[0] == 2)) and counted[-1] <= len(stems) * 2
    width = max(len(number) for number in numbers.values())
    if brackets == len(numbers) or (width >= 3 and not from_one):
        # An app's count of its recordings, or a device's.
        return {stem: (None, True) for stem in stems}
    if from_one and width <= 2 and not brackets:
        return {stem: (int(number) or None, False) for stem, number in numbers.items()}
    return {}


# "Salt (2019_03_14 18_22_07 UTC)": the time a backup program writes on
# every copy of a file it keeps.
_BACKUP_STAMP = re.compile(r"\s*\(\d{4}_\d{2}_\d{2} \d{2}_\d{2}_\d{2} UTC\)$")
# "tape_03_00m_00s__05m_00s": where a splitter cut a long recording, from
# and to. The two underlines stand between two times, not two names.
_SPLIT_TIMES = re.compile(r"(?<=\d[ms])_{2,}(?=\d{1,3}[hm]_\d)")
# What stands in for a slash, which a file's name may not hold.
_SLASH_STAND_INS = "／⧸∕"
# "Salt by Marlow Finch": how a page that plays one song is titled, and
# the same in a few more languages.
_TITLE_BY = re.compile(r"^(?P<title>.+\S)\s+(?:by|von|par|por|door|av)\s+(?P<artist>\S.*)$")
# "(01) [Marlow Finch] Salt": a name in a bracket of its own between the
# number and the title.
_BRACKET_AFTER_NUMBER = re.compile(
    r"^(?P<number>[\(\[#]?\d{1,3}[\)\].]?[\s._-]*)\[(?P<who>[^\[\]]+)\]\s*(?P<title>\S.*)$"
)
_NUMBER_THEN_TWO = re.compile(
    r"^(?P<head>[^\d\s].*?)\s+[-–—]\s+(?P<number>\d{1,3})\s+[-–—]\s+(?P<who>[^-–—]+?)\s*[-–—]\s*(?P<rest>\S.*)$"
)


_SHORT_FILE_NAME = re.compile(r"^(?P<number>\d{2})?(?P<rest>[A-Z0-9_]{4,6})~\d$")


def _short_names_read(plain: list) -> list:
    """ "01SALT~1": the eight letters an old system kept of each name. The
    mark at the end is that system's, and two figures in front are the
    song's number where every name in the folder is cut the same way."""
    found = [_SHORT_FILE_NAME.match(stem.strip()) for stem in plain]
    if not found or not all(found):
        return plain
    numbered = len(found) >= 2 and all(match.group("number") for match in found)
    return [
        f"{match.group('number')} {match.group('rest')}" if numbered else stem.strip()[:-2]
        for match, stem in zip(found, plain)
    ]


def _slashes_between_fields(plain: list[str]) -> list[str]:
    """ "曲名／歌手": a song list's "title/artist", with the mark that stands
    in for the slash. Only where it is all that separates anything in the
    folder's names and one side says the same thing on several of them: a
    lone "AC／DC" is a name."""
    if len(plain) < 3:
        return plain
    halves = []
    for stem in plain:
        marks = [char for char in stem if char in _SLASH_STAND_INS]
        left, right = (part.strip() for part in stem.split(marks[0], 1)) if len(marks) == 1 else ("", "")
        halves.append((left, right) if left and right and not _FIELD_SEPARATOR.search(stem) else None)
    found = [pair for pair in halves if pair]
    if len(found) < 3 or len(found) * 5 < len(plain) * 4:
        return plain
    repeated = [
        max(Counter(_name_key(pair[side]) for pair in found).values()) >= 2 for side in (0, 1)
    ]
    if repeated[0] == repeated[1]:
        return plain
    return [f"{pair[0]} - {pair[1]}" if pair else stem for stem, pair in zip(plain, halves)]


def _titles_by_somebody(plain: list[str]) -> list[str]:
    """ "Salt by Marlow Finch" as "Marlow Finch - Salt": the word between a
    title and who plays it. Only in a folder whose names nearly all read
    that way, with nothing else separating anything, and only on the names
    whose "somebody" is on another name too: "Stand by Me" alone is a
    title."""
    if len(plain) < 3:
        return plain
    cut = []
    for stem in plain:
        match = None if _FIELD_SEPARATOR.search(stem) or re.match(r"\s*[\(\[#]?\d", stem) else _TITLE_BY.match(stem.strip())
        cut.append((match.group("title").strip(), match.group("artist").strip()) if match else None)
    found = [pair for pair in cut if pair]
    if len(found) < 3 or len(found) * 5 < len(plain) * 4:
        return plain
    times = Counter(_name_key(artist) for _title, artist in found)
    again = [pair for pair in found if times[_name_key(pair[1])] >= 2]
    if len(again) * 2 < len(found):
        return plain
    return [
        f"{pair[1]} - {pair[0]}" if pair and times[_name_key(pair[1])] >= 2 else stem for stem, pair in zip(plain, cut)
    ]


def _names_in_brackets_after_the_number(plain: list[str], evidence: _Evidence) -> list[str]:
    """ "(01) [Marlow Finch] Salt" as "(01) Marlow Finch - Salt": what a
    splitter writes by itself. Only where the brackets differ from file to
    file (what a releaser or a site stamps on a record is the same on
    every file) and the folders name nobody who plays the whole of it."""
    if len(plain) < 3 or (evidence.has_artist and not evidence.various):
        return plain
    cut = [_BRACKET_AFTER_NUMBER.match(stem.strip()) for stem in plain]
    found = [match for match in cut if match]
    if len(found) < 3 or len(found) * 5 < len(plain) * 4:
        return plain
    said = [match.group("who").strip() for match in found]
    if len({_name_key(who) for who in said}) < 2 or any(
        not _name_key(who)
        or who.isdigit()
        or _is_junk_bracket(who)
        or _is_version_text(who)
        or _format_bracket_year(who)[0]
        for who in said
    ):
        return plain
    return [
        f"{match.group('number')}{match.group('who').strip()} - {match.group('title')}" if match else stem
        for stem, match in zip(plain, cut)
    ]


def _artist_and_record_run_together(tidied: list[str], context: FolderContext) -> list[str]:
    """ "Marlow Finch Glass Harbor - 01 - Salt" in "Marlow Finch/Glass
    Harbor": what stands before the number is the two folders' names one
    after the other, and not the name of somebody else."""
    artist, album = context.folder_artist, context.folder_album
    # (A record called "!" or "?" has no letters to find in a name.)
    if not artist or not album or not _name_key(artist) or not _name_key(album):
        return tidied
    both = _name_key(f"{artist} {album}")
    rewritten = []
    for text in tidied:
        head, mark, rest = text.partition(" - ")
        if mark and rest.strip() and _name_key(head) == both:
            text = f"{artist} - {album} - {rest.strip()}"
        rewritten.append(text)
    return rewritten


def _records_named_before_the_number(tidied: list[str]) -> list[str]:
    """ "Glass Harbor - 003 - Various Artists - Salt": the record, the
    number, who plays, the song. Read so only where the name after the
    number is what many performers are called, which nobody's song is.
    With any other name there, nothing says which of the two is the
    record, and the name in front stays who plays ("Marlow Finch - 03 -
    Suite - Allegro")."""
    rewritten = []
    for text in tidied:
        match = _NUMBER_THEN_TWO.match(text)
        if match:
            head, who = match.group("head").strip(), match.group("who").strip()
            if is_various_name(who):
                text = f"{VARIOUS_ARTISTS} - {head} - {match.group('number')} - {match.group('rest')}"
        rewritten.append(text)
    return rewritten


_PIECE_AND_COUNT = re.compile(
    r"^(?P<word>[^\W\d_]+)\.?\s+(?P<count>\d{1,3}|" + _COUNT_WORD + r")\s*[" + re.escape(_DASHES) + r":]\s+(?=\S)",
    flags=re.IGNORECASE,
)


def _pieces_counted(plain: list) -> list:
    """ "Part 1 - The Harbor", "Part 2 - The Tide": the pieces of one thing,
    each called by a word for a piece and its count. The count is where
    the piece comes and the word is nobody's name, so each is read as
    "01 - Part 1 - The Harbor". Only where the names all use the one word
    and no count comes twice: "Section 25 - Salt" beside "Section 25 -
    Foam" is a band."""
    found = [_PIECE_AND_COUNT.match(stem.strip()) for stem in plain]
    hits = [match for match in found if match and match.group("word").casefold() in _PIECE_WORDS]
    if len(hits) < 2 or len(hits) * 5 < len(plain) * 4:
        return plain
    counts = [_count(match.group("count")) for match in hits]
    if len({match.group("word").casefold() for match in hits}) != 1 or None in counts or len(set(counts)) != len(counts):
        return plain
    return [
        f"{_count(match.group('count')):02d} - {stem.strip()}"
        if match and match.group("word").casefold() in _PIECE_WORDS
        else stem
        for match, stem in zip(found, plain)
    ]


_A_COUNT = re.compile(r"\b(?:\d+|" + _COUNT_WORD + r")\b")


def _differ_by_a_count(keys: list) -> bool:
    """ "chapter one", "chapter two", "chapter three": the same words with a
    different count in each, which is how the parts of one thing are
    called and not how performers are."""
    without = {" ".join(_A_COUNT.sub(" ", key).split()) for key in keys}
    return len(without) == 1 and bool(next(iter(without))) and all(_A_COUNT.search(key) for key in keys)


def _read_names(context: FolderContext, evidence: _Evidence) -> _FolderReading:
    plain = _without_the_releasers_name(context.stems, context.folder_name)
    plain = [_SPLIT_TIMES.sub("_", _BACKUP_STAMP.sub("", stem).strip()) or stem for stem in plain]
    plain = _pieces_counted(_short_names_read(plain))
    plain = _names_in_brackets_after_the_number(_titles_by_somebody(_slashes_between_fields(plain)), evidence)
    plain = _without_a_shared_lead(_without_a_shared_mark(plain, evidence), evidence)
    plain = _records_in_brackets(_without_the_labels_number(plain, context.folder_name))
    plain = _underscores_between_fields(plain)
    dashes = _dash_fields(plain)
    tidied = [_NUMBER_IN_BRACKETS.sub(r"\1", _tidy_stem(stem, dashes)) for stem in plain]
    tidied = _numbers_as_written(tidied)
    tidied = _lettered_sides(_numbers_between_bare_dashes(tidied, evidence))
    if _spaced_dashes(tidied):
        tidied = [_LETTER_DASH.sub(" - ", text) if _has_one_spaced_dash(text) else text for text in tidied]
    tidied = _without_copy_marks(tidied)
    tidied = _numbers_after_a_shared_start(tidied)
    tidied = _records_named_before_the_number(_artist_and_record_run_together(tidied, context))
    tidied = _names_led_by_the_artist(context.stems, tidied, evidence)
    cuts = _tracks_that_vary(_without_false_discs([_cut(text) for text in tidied]))
    numbering = _numbering(cuts)
    names: dict[str, _Name] = {}
    members: dict[Tuple[int, int], list[_Name]] = {}
    machine = _machine_names(tuple(context.stems))
    for stem, cut in zip(context.stems, cuts):
        name = _settle_number(cut, numbering, evidence.is_artist)
        if stem in machine:
            track, unnamed = machine[stem]
            if unnamed or not (name.bare and name.track):
                whole = " ".join(_plain_marks(_as_written(_nfc(stem).strip())).split())
                name = _Name(stem=whole, fields=(whole,), track=track, bare=True, unnamed=unnamed, counted=bool(track))
        names[stem] = name
        members.setdefault((len(name.fields), name.heads), []).append(name)

    groups: dict[Tuple[int, int], _Group] = {}
    for shape, listed in members.items():
        columns, heads = shape
        keys = [[_name_key(name.fields[column]) for name in listed] for column in range(columns)]
        group = _Group(
            size=len(listed),
            folder=len(names),
            columns=columns,
            heads=heads,
            shared=[len(listed) >= 2 and len(set(column)) == 1 for column in keys],
            distinct=[len(set(column)) for column in keys],
            artist_hits=[sum(1 for key in column if evidence.is_artist(key)) for column in keys],
            album_hits=[sum(1 for key in column if key in evidence.albums) for column in keys],
            title_hits=[sum(1 for key in column if key in evidence.titles) for column in keys],
            years=[all(_YEAR_TEXT.match(name.fields[column]) for name in listed) for column in range(columns)],
            counted=[len(set(column)) >= 2 and _differ_by_a_count(column) for column in keys],
            versions=[sum(1 for name in listed if _is_version_text(name.fields[column])) for column in range(columns)],
        )
        if heads == 1 and group.distinct[0] >= 2:
            runs: dict[str, list] = {}
            for name in listed:
                runs.setdefault(_name_key(name.fields[0]), []).append(name.track)
            counted = [sorted(track for track in run if track) for run in runs.values()]
            group.restarts = all(len(run) >= 2 and len(set(run)) == len(run) and run[0] <= 2 for run in counted) and any(
                set(first) & set(second) for index, first in enumerate(counted) for second in counted[index + 1:]
            )
        groups[shape] = group
    for shape, group in groups.items():
        if group.size >= 2:
            votes = Counter(tuple(_roles(name, group, evidence, _NO_TAGS)[0]) for name in members[shape])
            group.template = votes.most_common(1)[0][0]
    dominant = max(groups.values(), key=lambda group: (group.size, -group.columns), default=None)
    plain_names = sum(1 for name in names.values() if not name.bare and name.track is None and len(name.fields) >= 2)
    return _FolderReading(
        names=names, groups=groups, dominant=dominant, unnumbered=bool(names) and plain_names * 5 >= len(names) * 4
    )


@dataclass(frozen=True)
class _OwnTags:
    """What the file's own tags say, as keys."""

    artists: frozenset = frozenset()
    albums: frozenset = frozenset()
    titles: frozenset = frozenset()


_NO_TAGS = _OwnTags()


_JOINED_BY_A_WORD = re.compile(r"\s+(?:feat\.?|ft\.?|featuring|with|vs\.?|x)\s+", flags=re.IGNORECASE)


def _credits_a_known_artist(field: str, evidence: "_Evidence", own: "_OwnTags") -> bool:
    """ "Marlow Finch & Ada Vale", in Marlow Finch's folder: several
    people, one of them who the folders or the tags say the artist is."""
    known = own.artists | evidence.artists
    if not known:
        return False
    people = [name for part in _JOINED_BY_A_WORD.split(field) for name in split_artist_names(part)]
    return len(people) >= 2 and any(_name_key(person) in known for person in people)


def _roles(name: _Name, group: Optional[_Group], evidence: _Evidence, own: _OwnTags) -> Tuple[list, bool]:
    """What each field of a name is: "artist", "album", "title" or "year",
    and whether anything but the order of the fields decided it."""
    fields = name.fields
    count = len(fields)
    keys = [_name_key(field) for field in fields]
    roles = ["title"] * count
    if count <= 1:
        return roles, True

    grouped = group is not None and group.size >= 2

    def shared(column: int) -> bool:
        return grouped and group.shared[column]

    def is_artist(column: int) -> bool:
        key = keys[column]
        if key in own.artists or evidence.is_artist(key) or key in evidence.partners:
            return True
        if _credits_a_known_artist(fields[column], evidence, own):
            return True
        # The folder's own name, standing where every name beside this one
        # has it too: the artist whose folder this is. In one name of many
        # it is a song called after the record.
        return bool(key) and key == evidence.possible and (shared(column) or not grouped)

    def is_album(column: int) -> bool:
        return bool(keys[column]) and (keys[column] in own.albums or keys[column] in evidence.albums)

    def is_title(column: int) -> bool:
        return bool(keys[column]) and keys[column] in own.titles

    def begins_with_the_record(column: int) -> bool:
        # "Piano Concerto No. 1 in G - I. Allegro", in the folder of "Piano
        # Concerto No. 1": the work and its movement, not an artist.
        return any(
            len(album) >= 6 and (keys[column] == album or keys[column].startswith(album + " "))
            for album in (evidence.album_cores | own.albums)
        )

    def says_more_than_the_record(column: int) -> bool:
        # ("Glass Harbor (Disc 1)" says no more than "Glass Harbor".)
        plain = _name_key(split_disc_suffix(_split_decorations(fields[column])[0])[0])
        albums = evidence.album_cores | evidence.albums | own.albums
        return begins_with_the_record(column) and keys[column] not in albums and plain not in albums

    def is_year(column: int) -> bool:
        return bool(_YEAR_TEXT.match(fields[column])) and (not grouped or group.years[column])

    # --- a number stood in the middle: what is in front of it is the artist
    # and the album, what is behind it the title ---
    if name.heads:
        heads = list(range(name.heads))
        if len(heads) >= 2:
            for column in heads:
                if is_year(column):
                    roles[column] = "year"
        named = [column for column in heads if roles[column] != "year"]
        if len(named) == 1:
            column = named[0]
            if grouped and group.restarts and evidence.possible and not is_artist(column) and not evidence.has_artist:
                # "Glass Harbor - 01 - Salt" beside "Low Tide - 01 - Reeds",
                # in one folder with a name of its own: two records, each
                # counted from one, in their artist's folder.
                roles[column] = "album"
            else:
                roles[column] = "album" if is_album(column) and not is_artist(column) else "artist"
        elif len(named) >= 2:
            first, last = named[0], named[-1]
            if len(named) == 2 and is_album(first) and not is_artist(first) and not is_album(last):
                roles[first], roles[last] = "album", "artist"
            else:
                roles[first] = "artist"
                for column in named[1:]:
                    roles[column] = "album"
            behind = list(range(name.heads, count))
            in_front = keys[first]
            vouched = in_front in own.artists or in_front in evidence.tagged or _SEEDED_NAMES.has(in_front) or (
                evidence.known is not None and evidence.known.has(in_front)
            )
            if (
                len(behind) == 2
                and roles[first] == "artist"
                and grouped
                and group.size >= 3
                and group.size * 5 >= group.folder * 4
                and group.shared[first]
                and group.distinct[behind[0]] == group.size
                and group.distinct[behind[1]] * 5 >= group.size * 4
                and not vouched
                and not _is_version_text(fields[behind[1]])
            ):
                # "Harrow Records - Tape Two - 03 Ada Vale - Low Tide": every
                # file names somebody else behind its number, so the name in
                # front of them all is whose record it is (a label, a
                # compiler), not who plays. (A few names of many with a dash
                # behind the number are an artist's titles with a dash in
                # them: "Interlude 1 - Salt".)
                roles[first] = "label"
                roles[behind[0]] = "artist"
        return roles, True

    # --- every field may be anything, so long as one is the title ---
    if count >= 3:
        for column in range(count - 1):
            if is_year(column):
                roles[column] = "year"
    text = [column for column in range(count) if roles[column] != "year"]
    if len(text) <= 1:
        for column in text:
            roles[column] = "title"
        return roles, True

    free = text
    settled = True
    artist = None
    title = None

    named = [column for column in free if is_artist(column)]
    titled = [column for column in free if is_title(column)]
    if titled and len(titled) < len(free):
        title = titled[0]
    elif grouped:
        need = max(2, math.ceil(group.size / 2))
        best = sorted(free, key=lambda column: -group.title_hits[column])
        if group.title_hits[best[0]] >= need and group.title_hits[best[0]] > group.title_hits[best[1]]:
            title = best[0]

    if named and named[0] != title:
        # The folders, the tags or the library name it.
        artist = named[0]
    elif grouped and _one_column_of_artists(group, free) is not None and _one_column_of_artists(group, free) != title:
        # The names beside it that are known artists all stand in one place.
        artist = _one_column_of_artists(group, free)
    elif title is not None:
        # The title is known, so what stands beside it is the artist, or
        # the album when the artist is known from elsewhere and every file
        # carries this.
        others = [column for column in free if column != title]
        first = others[0]
        if not (is_album(first) or (evidence.has_artist and shared(first))):
            artist = first
    elif grouped and any(shared(column) for column in free) and not all(shared(column) for column in free):
        # What every file shares is not a title.
        if not evidence.has_artist:
            candidates = [column for column in free if shared(column) and not is_album(column)]
            if candidates:
                artist = candidates[0]
        elif (
            not evidence.artist_confirmed
            and evidence.albums
            and shared(free[0])
            and not is_album(free[0])
            and not begins_with_the_record(free[0])
            and group.size >= 3
            and group.size * 5 >= group.folder * 4
        ):
            # The folders name an artist and a record, and every name in
            # the record's folder begins with somebody else. "Artist -
            # Title" is how names are written; a folder above a record is
            # as often a shelf ("Folk", "From Dave") as an artist. Nothing
            # else speaks for the folder, so the names have it.
            artist = free[0]
            settled = False
    elif not evidence.has_artist or evidence.various or _every_file_names_someone_else(group, free):
        if name.track is not None and not grouped and not evidence.various:
            # "07 - Intro - Reprise", alone: a numbered track whose title
            # has a dash in it as easily as an artist and a title. Kept
            # whole: an unknown artist does less harm than a wrong one.
            settled = False
        elif len(free) == 2 and _is_version_text(fields[free[1]]) and not grouped:
            # "Hotel Nowhere - Live": which recording, not whose.
            pass
        elif grouped and group.counted and group.counted[free[0]] and not evidence.various:
            # "Chapter One - The Harbor", "Chapter Two - The Tide": what
            # stands in front is the count of the parts, and nobody.
            settled = False
        elif (
            grouped
            and len(free) == 2
            and name.track is None
            and not evidence.various
            and group.size >= 4
            and group.distinct[free[0]] == group.size
            and group.distinct[free[1]] * 2 <= group.size
            and not _is_version_text(fields[free[1]])
        ):
            # "Salt - Marlow Finch", "Reeds - Marlow Finch", "Kelp - Ada
            # Vale", "Foam - Ada Vale": no song is called the same as the
            # next, and who plays comes round again. The names that repeat
            # are the artists.
            artist = free[1]
            settled = False
        else:
            # Nothing says: the convention, "Artist - Title".
            artist = free[0]
            settled = False
    elif (
        grouped
        and len(free) == 2
        and name.track is None
        and not evidence.artist_confirmed
        and group.size >= 3
        and group.size * 5 >= group.folder * 4
        and group.distinct[free[0]] >= 2
        and group.distinct[free[1]] * 5 >= group.size * 4
        and not _is_version_text(fields[free[1]])
    ):
        # "Lynx Diner - Blue Plate", "Lynx Diner - Decaf", "Stoat Electric -
        # Fuse Box": songs with no number, by a few people who come round
        # again, in a folder the names know nothing of. "Artist - Title" is
        # how such names are written, and nothing vouches for the folder.
        artist = free[0]
        settled = False
    # else: the folders name the artist and it is not in this name, so a
    # separator here is one in the title.

    if artist is not None:
        roles[artist] = "artist"

    rest = [column for column in free if column != artist]
    if len(rest) >= 2:
        album = None
        for column in rest:
            if column == title:
                continue
            if is_album(column):
                album = column
                break
        if album is None and grouped:
            for position, column in enumerate(rest[:-1]):
                later = rest[position + 1:]
                if (
                    column != title
                    and shared(column)
                    and any(not shared(other) for other in later)
                    and not says_more_than_the_record(column)
                ):
                    album = column
                    break
        if album is not None:
            roles[album] = "album"

    if not any(role == "title" for role in roles):
        roles[-1] = "title"
    return roles, settled


def _one_column_of_artists(group: _Group, free: list) -> Optional[int]:
    """The one place in a folder's names where the known artists stand:
    at least two of them and half the folder, and more than anywhere else."""
    ranked = sorted(free, key=lambda column: -group.artist_hits[column])
    best, second = ranked[0], ranked[1]
    need = max(2, math.ceil(group.size / 2))
    if group.artist_hits[best] >= need and group.artist_hits[best] > group.artist_hits[second]:
        return best
    return None


def _every_file_names_someone_else(group: Optional[_Group], free: list) -> bool:
    """Every file is "Someone - Something" and the someones all differ: a
    compilation, whatever folder it was filed under."""
    if group is None or group.size < 3:
        return False
    if group.counted and group.counted[free[0]]:
        # "Chapter One - …", "Chapter Two - …": the parts of one thing.
        return False
    if group.versions and len(free) == 2 and group.versions[free[1]] * 2 >= group.size:
        # "Salt - Live", "Foam - Live", "Reeds - Acoustic": songs, and which
        # recording of each.
        return False
    return group.distinct[free[0]] == group.size


def _holds_whatever(folder_name: Optional[str]) -> bool:
    """Whether a folder is called nothing that says what is in it: a
    placeholder ("Unknown Album") or a place ("Music", "New folder")."""
    if not folder_name:
        return True
    return placeholder_kind(folder_name) is not None or _names_nothing(folder_name, True)


def _mostly_numbered(reading: "_FolderReading", group: _Group) -> bool:
    """Whether most of the names cut the way `group` is carry a number."""
    alike = [name for name in reading.names.values() if (len(name.fields), name.heads) == (group.columns, group.heads)]
    return bool(alike) and sum(1 for name in alike if name.track) * 2 > len(alike)


def _fit_template(name: _Name, template: Tuple[str, ...]) -> Optional[list]:
    """A name with more fields than the names beside it, read as they are
    read: the extra fields are more of the title."""
    extra = len(name.fields) - len(template)
    if extra <= 0 or "title" not in template:
        return None
    first = template.index("title")
    last = len(template) - 1 - template[::-1].index("title")
    return list(template[:first]) + ["title"] * (last - first + 1 + extra) + list(template[last + 1:])


# Readings of the last few folders, so a folder's names are compared once
# and not once per file. Keyed by the objects a scan hands in for a folder.
_READINGS: "OrderedDict[tuple, tuple]" = OrderedDict()
_READINGS_KEPT = 8


def _evidence_of(context: FolderContext) -> _Evidence:
    artists = frozenset(key for key in (_name_key(name) for name in (context.folder_artist, *context.tag_artists)) if key)
    folder_key = _name_key(context.folder_artist)
    confirmed = bool(folder_key) and (
        folder_key in {_name_key(name) for name in context.tag_artists}
        or _SEEDED_NAMES.has(folder_key)
        or (context.known is not None and context.known.has(folder_key))
    )
    albums = frozenset(key for key in (_name_key(name) for name in (context.folder_album, *context.tag_albums)) if key)
    titles = frozenset(key for key in (_name_key(name) for name in context.tag_titles) if key)
    cores = set()
    for name in (context.folder_album, *context.tag_albums):
        text = name or ""
        for _ in range(3):
            found = _trailing_bracket(text)
            if not found or not found[0].strip():
                break
            text = found[0]
        cores.add(_name_key(text))
    return _Evidence(
        artists=artists,
        albums=albums,
        titles=titles,
        partners=partners_of(context.folder_artist),
        tagged=frozenset(key for key in (_name_key(name) for name in context.tag_artists) if key),
        album_cores=frozenset(cores - {""}),
        known=context.known,
        possible=_name_key(context.possible_artist),
        has_artist=bool(context.folder_artist),
        artist_confirmed=confirmed,
        various=context.various,
    )


def _reading_of(context: FolderContext) -> Tuple[_FolderReading, _Evidence]:
    key = (
        id(context.stems), len(context.stems), context.folder_artist, context.folder_album, context.various,
        context.possible_artist, context.folder_name, id(context.tag_artists), id(context.tag_albums), id(context.tag_titles),
        id(context.known), len(context.known) if context.known is not None else 0,
    )
    kept = _READINGS.get(key)
    if kept is not None:
        made_from = kept[0]
        if (
            made_from.stems is context.stems
            and made_from.tag_artists is context.tag_artists
            and made_from.tag_albums is context.tag_albums
            and made_from.tag_titles is context.tag_titles
            and made_from.known is context.known
        ):
            _READINGS.move_to_end(key)
            return kept[1], kept[2]
    evidence = _evidence_of(context)
    reading = _read_names(context, evidence)
    # The context is kept with the reading, so none of the objects the key
    # names by address can be replaced by another while the reading is here.
    _READINGS[key] = (context, reading, evidence)
    while len(_READINGS) > _READINGS_KEPT:
        _READINGS.popitem(last=False)
    return reading, evidence


def _own_tags(tags: Optional[dict]) -> _OwnTags:
    if not tags:
        return _NO_TAGS

    def keys(*names) -> frozenset:
        return frozenset(key for key in (_name_key(tags.get(name)) for name in names) if key)

    return _OwnTags(artists=keys("artist", "album_artist"), albums=keys("album"), titles=keys("title"))


def _artists_beside(reading: _FolderReading) -> frozenset:
    """The artists the names in a folder carry, where two or more names
    are cut alike and one of their fields is read as the artist."""
    if reading.artists_named is None:
        found = set()
        for shape, group in reading.groups.items():
            if group.size < 2 or not group.template or "artist" not in group.template:
                continue
            column = group.template.index("artist")
            for other in reading.names.values():
                if (len(other.fields), other.heads) == shape:
                    found.add(_name_key(other.fields[column]))
        reading.artists_named = frozenset(found - {""})
    return reading.artists_named


def _split_tight(name: _Name, evidence: _Evidence, own: _OwnTags, beside: frozenset = frozenset()) -> Optional[Tuple[str, str]]:
    """"Adele-Hello": (artist, title) when one half is a name the folders,
    the tags or the library know as an artist, or the names beside it
    carry as one, and the other is not."""
    if len(name.fields) != 1:
        return None
    field = name.fields[0]
    cuts = list(_TIGHT_DASH.finditer(field))
    if re.search(r"\s", field):
        cuts += list(_UNDERSCORE_BETWEEN.finditer(field))
    for match in cuts:
        left, right = field[: match.start()].strip(), field[match.end():].strip()
        if not left or not right:
            continue
        left_known = _name_key(left) in own.artists or evidence.is_artist(_name_key(left)) or _name_key(left) in beside
        right_known = _name_key(right) in own.artists or evidence.is_artist(_name_key(right)) or _name_key(right) in beside
        if left_known and not right_known:
            return left, right
        if right_known and not left_known:
            return right, left
    return None


def _split_bracketed(name: _Name, evidence: _Evidence, own: _OwnTags) -> Optional[Tuple[str, str]]:
    """"[Marlow Finch] Glass Harbor", "Glass Harbor (Marlow Finch)":
    (artist, title) when what stands in the bracket is a name the folders,
    the tags or the library know as an artist."""
    if len(name.fields) != 1:
        return None
    field = name.fields[0]

    def known(text: str) -> bool:
        key = _name_key(text)
        return bool(key) and (key in own.artists or evidence.is_artist(key) or key == evidence.possible)

    leading = _leading_bracket(field)
    if leading and known(leading[0]):
        return leading[0].strip(), leading[1].strip()
    trailing = _trailing_bracket(field)
    if trailing and known(trailing[1]):
        return trailing[1].strip(), trailing[0].strip()
    # "Marlow Finch “Salt”", "Salt by Marlow Finch".
    quoted = _WESTERN_QUOTED.match(field)
    if quoted and known(quoted.group("head")):
        return quoted.group("head").strip(), quoted.group("title").strip()
    worded = _TITLE_BY.match(field)
    if worded:
        # Only the artist this folder or this file's tags name: with every
        # artist in the library to match, "Killed by Death" is two names.
        key = _name_key(worded.group("artist"))
        if key and (key in own.artists or key in evidence.artists or key == evidence.possible):
            return worded.group("artist").strip(), worded.group("title").strip()
    return None


def parse_filename(
    file_path: str, context: Optional[FolderContext] = None, tags: Optional[dict] = None
) -> FilenameParts:
    """Everything the file's own name says. Fields it does not carry are
    None; a title is always found (the whole name, if nothing else).

    `context`, when the caller has it, is the folder the file sits in and
    what is known about it; `tags` what the file's own tags say (`artist`,
    `album_artist`, `album`, `title`). The name is read with whatever of
    these there is (see the module docstring).
    """
    stem = Path(file_path).stem
    if context is None or stem not in context.stems:
        context = FolderContext(
            stems=(stem,) if context is None else tuple(context.stems) + (stem,),
            subfolders=context.subfolders if context else (),
            folder_artist=context.folder_artist if context else None,
            folder_album=context.folder_album if context else None,
            various=context.various if context else False,
            tag_artists=context.tag_artists if context else (),
            tag_albums=context.tag_albums if context else (),
            tag_titles=context.tag_titles if context else (),
            possible_artist=context.possible_artist if context else None,
            folder_name=context.folder_name if context else None,
            known=context.known if context else None,
            tree=context.tree if context else None,
        )
        evidence = _evidence_of(context)
        reading = _read_names(context, evidence)
    else:
        reading, evidence = _reading_of(context)
    own = _own_tags(tags)
    name = reading.names[stem]
    tidy = name.stem

    if name.bare:
        return FilenameParts(
            None, None, tidy or stem, name.track or None, name.disc, unnamed=name.unnamed, counted=name.counted
        )

    group = reading.groups.get((len(name.fields), name.heads))
    roles = None
    settled = True
    dominant = reading.dominant
    if (
        group is not None
        and group.size == 1
        and dominant is not None
        and dominant.template is not None
        and dominant.heads == name.heads
        and dominant.columns < len(name.fields)
        and not (name.heads == 0 and _credits_a_known_artist(name.fields[0], evidence, own))
        and not (
            name.track is None
            and not evidence.has_artist
            and _mostly_numbered(reading, dominant)
            and _holds_whatever(context.folder_name)
        )
    ):
        # One name with more fields than the rest of its folder. (Not one
        # with no number among numbered names in a folder that is nobody's
        # and no record's, "Unknown Album", "Music": that is a song put
        # there, "Someone - Something", and no track of the others' record.)
        roles = _fit_template(name, dominant.template)
    if roles is None:
        roles, settled = _roles(name, group, evidence, own)

    artist = next((name.fields[column] for column, role in enumerate(roles) if role == "artist"), None)
    album = " - ".join(name.fields[column] for column, role in enumerate(roles) if role == "album") or None
    title = " - ".join(name.fields[column] for column, role in enumerate(roles) if role == "title") or None
    year = next((int(name.fields[column]) for column, role in enumerate(roles) if role == "year"), None)
    disc = name.disc
    if album and artist is None and name.heads == 1 and group is not None and group.restarts and context.possible_artist:
        # Several records in the folder of whoever made them (see `_roles`).
        artist = context.possible_artist
        settled = False
    if name.track is not None and (album or artist):
        # "Marlow Finch (Glass Harbor) - 03 - Salt" in Marlow Finch's
        # folder: the artist, and the record in a bracket beside the name.
        whose = {_name_key(context.folder_artist), _name_key(context.possible_artist)} - {""}
        carrier = None
        if album and (artist is None or _name_key(artist) in whose):
            carrier = album
        elif artist and not album:
            carrier = artist
        beside_artist = _trailing_bracket(carrier) if carrier else None
        if (
            beside_artist
            and _name_key(beside_artist[0]) in whose
            and _name_key(beside_artist[1])
            and not _YEAR_TEXT.match(beside_artist[1].strip())
            and not _is_junk_bracket(beside_artist[1])
            and not _is_version_text(beside_artist[1])
            and not _format_bracket_year(beside_artist[1])[0]
        ):
            artist, album = beside_artist[0].strip(), beside_artist[1].strip()
    if album:
        # "Marlow Finch - Glass Harbor (2004) - 03 - Salt", and "Glass
        # Harbor (Disc 2)" in the same place; "[2004] Glass Harbor".
        dated = _YEAR_PREFIX_BRACKETED.match(album)
        if dated:
            album, year = dated.group("rest").strip(), year or int(dated.group(1))
        # ("Glass Harbor (Full Album)": what a video of it was called.)
        album = strip_name_junk(album) or album
        album, written = _split_decorations(album)
        year = year or written
        album, on_album = split_disc_suffix(album)
        if on_album:
            disc = disc or on_album
            album, written = _split_decorations(album or "")
            year = year or written
        album = album or None

    if artist is None and len(name.fields) == 1:
        halves = _split_tight(name, evidence, own) or _split_bracketed(name, evidence, own)
        if halves:
            artist, title = halves
        else:
            # "Marlow Finch-Salt" beside "Marlow Finch - Low Tide": the
            # names beside it say who that is, as far as they know.
            halves = _split_tight(name, evidence, own, _artists_beside(reading))
            if halves:
                artist, title = halves
                settled = False
            else:
                # "【歌手】歌名" beside another song with the same bracket in
                # front: the bracket a name is written in.
                led = _leading_bracket(name.fields[0])
                if led and led[2] == "【" and not _is_junk_bracket(led[0]) and not _YEAR_TEXT.match(led[0].strip()):
                    alike = sum(
                        1
                        for other in reading.names.values()
                        if len(other.fields) == 1 and other.fields[0].startswith(f"【{led[0]}】")
                    )
                    if alike >= 2:
                        artist, title = led[0].strip(), led[1].strip()
                        settled = False

    if artist and re.fullmatch(r"\d{1,2}", artist.strip()) and not evidence.is_artist(_name_key(artist)):
        # "…-sat-06-30-2012-…": a number of one or two figures that fell
        # where a name goes is a count or part of a date, and nobody.
        artist = None
        settled = False
    if artist and is_various_name(artist):
        # "01 Various Artists - Ibiza Annual - Salt": whose record it is,
        # written where the artist goes. Nobody plays under that name.
        artist = None
    if artist:
        # "Marlow Finch (Glass Harbor) - 03 - Salt": the record, said again
        # beside the artist, where something else calls it that.
        said_again = _trailing_bracket(artist)
        if said_again and _name_key(said_again[1]) and _name_key(said_again[1]) in (evidence.albums | own.albums):
            artist, album = said_again[0].strip(), album or said_again[1].strip()

    ending = _trailing_bracket(title) if title else None
    if ending:
        inside = ending[1].strip()
        if _YEAR_TEXT.match(inside):
            # "Salt (2004)": a year, and maybe part of what the song is
            # called ("Reunion (1999)"). It stays on the title, unless the
            # folder's names all end in it: then it is the record's year,
            # written on every file.
            year = year or int(inside)
            shared = _names_ending_in_year(reading, inside)
            if shared >= 3 and shared * 5 >= len(reading.names) * 4:
                title = ending[0].strip()
        elif not album and _name_key(inside) and _name_key(inside) in (evidence.albums | own.albums):
            # "Salt [Glass Harbor]": the record, where something else
            # calls it that.
            title, album = ending[0].strip(), inside

    loose = False
    if artist and not album and name.track is None and reading.unnumbered:
        # (One artist's or many: a record filed in its own folder does not
        # say who plays on every name and leave the numbers off.)
        whose = _name_key(context.folder_artist) if context.folder_artist else ""
        loose = not whose or whose not in (_artists_beside(reading) | {_name_key(artist)})
    elif not artist and not album and name.track is None and len(name.fields) == 1 and reading.unnumbered:
        # A title alone among names that each say who plays: one more of
        # the pile, not the one song of a record called after the folder.
        beside = _artists_beside(reading)
        whose = _name_key(context.folder_artist) if context.folder_artist else ""
        loose = bool(beside) and (not whose or whose not in beside)
    if loose and ending and _YEAR_TEXT.match(ending[1].strip()) and ending[0].strip() and title != ending[0].strip():
        # "Marlow Finch - Salt (1964)" in a pile of loose songs where
        # another name ends in a year too: the year the song is from, as
        # whoever keeps the pile writes it. (One such name alone may be
        # called that.)
        dated = 0
        for other in reading.names.values():
            last = _trailing_bracket(other.fields[-1]) if other.fields else None
            dated += bool(last and _YEAR_TEXT.match(last[1].strip()))
        if dated >= 2:
            title = ending[0].strip()
    parsed = FilenameParts(
        artist=artist,
        album=album,
        title=title or tidy or stem,
        track_number=name.track or None,
        disc_number=disc,
        year=year,
        settled=settled,
        loose=loose,
    )

    structured = parsed.artist is not None or parsed.track_number is not None
    if _is_all_lower(tidy) and structured and (parsed.artist or parsed.title != tidy):
        # "eminem - lose yourself", "01-dumpweed": typed without capitals,
        # not styled that way. A name with any capital in it is left alone,
        # and so is one that is nothing but itself ("untitled").
        parsed = replace(parsed, album=_capitalise_words(parsed.album), title=_capitalise_words(parsed.title))
    return parsed


def extract_metadata_from_filename(file_path: str) -> Tuple[Optional[str], Optional[str], str]:
    """(artist, album, title) from the file's name; kept for the scripts
    and tests that read it this way."""
    parsed = parse_filename(file_path)
    return parsed.artist, parsed.album, parsed.title or Path(file_path).stem


def extract_track_number_from_filename(file_path: str) -> Optional[int]:
    """The track's number when the name carries one, else None."""
    return parse_filename(file_path).track_number


def clean_folder_name(name: str) -> str:
    """An album folder's name without its year and format decorations:
    "Dune - Part Two (2024) [FLAC]" -> "Dune - Part Two"."""
    return split_folder_year(name)[0]


_FORMAT_WORDS = {
    "flac", "mp3", "aac", "alac", "m4a", "ogg", "opus", "wav", "web", "cd", "vinyl", "lossless", "hires",
    "hi", "res", "kbps", "khz", "bit", "v0", "v2", "320", "256", "192", "128", "16", "24", "44", "48", "96",
    "44.1", "88.2", "176.4", "192khz", "24bit", "16bit", "320kbps", "cbr", "vbr", "rip", "cdrip", "webrip", "scans",
    "inch", "lp", "sacd", "dsd", "ape", "wv", "wma", "aiff", "tracks", "image", "cue", "log", "lossy",
}


_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_DAY = r"(?:0?[1-9]|[12]\d|3[01])"
_MONTH_NUMBER = r"(?:0?[1-9]|1[0-2])"
_A_YEAR = r"((?:19|20)\d{2})"
_FULL_DATE = (
    r"(?:" + _A_YEAR + r"[-./]" + _MONTH_NUMBER + r"[-./]" + _DAY
    + r"|" + _DAY + r"[-./]" + _MONTH_NUMBER + r"[-./]" + _A_YEAR + r")"
)
_RELEASE_MARK = r"(?:released?|rel\.|\(c\)|\(p\)|©|℗|copyright)"
# What says when a record came out and nothing else: "2004-05-12",
# "12.05.2004", "May 2004", "Released 2004", "© 2004".
_RELEASE_DATE = re.compile(
    r"^(?:" + _RELEASE_MARK + r"\s*:?\s*)?(?:"
    + _FULL_DATE
    + r"|" + _A_YEAR + r"[-./]" + _MONTH_NUMBER
    + r"|" + _MONTH_NUMBER + r"[-./]" + _A_YEAR
    + r"|(?:" + _DAY + r"\.?\s+)?" + _MONTH + r"\.?\s+(?:" + _DAY + r",?\s+)?" + _A_YEAR
    + r"|" + _A_YEAR
    + r")$",
    flags=re.IGNORECASE,
)
# The same at the end of a name, in no bracket: "Glass Harbor - 2004-05-12",
# "Glass Harbor © 2004".
_RELEASE_DATE_END = re.compile(
    r"^(?P<head>.*[^\W\d_].*?)\s*(?:[" + re.escape(_DASHES) + r",]\s*)?(?:"
    + _FULL_DATE + r"|(?:\(c\)|\(p\)|©|℗)\s*" + _A_YEAR + r")$",
    flags=re.IGNORECASE,
)


def _release_year(match: "re.Match") -> Optional[int]:
    return next((int(group) for group in match.groups() if group and _YEAR_TEXT.match(group)), None)


# A size a format comes in, written with its unit: "24b", "96khz", "320k",
# "44.1khz", "16bit".
_SIZE_WORD = re.compile(r"^\d{1,4}(?:\.\d)?(?:k|khz|kbps|kbit|bit|b|inch)$")
# What a shop or a label files a release under: "248113907", "HBR003",
# "WARPCD-128". Alone in a bracket on a folder's name it is no part of it.
_RELEASE_ID = re.compile(r"^(?:\d{5,}|[A-Z]{2,8}[-_ ]?\d{2,6}[A-Z]?)$")
# A number that, alone in a bracket, is a bit rate and nothing else.
_BIT_RATES = {"320", "256", "192", "128"}
# "2CD", "3xLP": how many discs a release has.
_DISC_COUNT = re.compile(r"^\d{1,2}x?(?:cd|lp|dvd|sacd|discs?|vinyls?)s?$")


def _format_bracket_year(content: str) -> Tuple[bool, Optional[int]]:
    """Whether a bracket holds nothing but formats, sizes and maybe the
    year ("2004, FLAC", "WEB 24-96", "FLAC 2004"), and the year."""
    words = [word for word in re.split(r"[^\w.]+", content.casefold()) if word]
    if not words:
        return False, None
    years = [word for word in words if _YEAR_TEXT.match(word)]
    others = [word for word in words if word not in years]
    if not others or len(years) > 1:
        return False, None
    def is_format(word: str) -> bool:
        return word in _FORMAT_WORDS or bool(_DISC_COUNT.match(word)) or bool(_SIZE_WORD.match(word))

    lettered = any(is_format(word) and re.search(r"[^\W\d_]", word) for word in others)
    if lettered:
        # "FLAC 24-96", "WEB 320", "2CD": a format's name and its numbers.
        formats = all(is_format(word) or word.replace(".", "").isdigit() for word in others)
    elif len(others) >= 2:
        # Numbers only: every one of them a size a format comes in
        # ("24-96", "16-44.1"), not "(2+12)" or "(3-16)".
        formats = all(word in _FORMAT_WORDS for word in others)
    else:
        formats = others[0] in _BIT_RATES
    if formats:
        return True, int(years[0]) if years else None
    return False, None


# What a name ends in when its format was typed after it with no bracket:
# "Glass Harbor 320kbps", "Glass Harbor @320", "Glass Harbor FLAC".
_BARE_FORMAT_END = re.compile(
    r"^(?P<head>.*[^\W\d_].*?)(?<=[^\W_\)\]])\s+(?:@\s?\d{3}|\d{2,4}\s?(?:kbps|kbit|k)|(?:16|24)[- ]?bit|FLAC|MP3|AAC|ALAC|M4A|OGG|WAV)$"
)
_THAI = re.compile(r"[\u0e00-\u0e7f]")
# A year counted the Thai way, 543 ahead: "(2558)" is 2015.
_THAI_YEAR = re.compile(r"^25\d{2}$")


_SOLAR_YEAR = re.compile(r"^[۱1][۳۴34][۰-۹0-9]{2}$")
_ARABIC_SCRIPT = re.compile(r"[\u0600-\u06ff]")
_SHORT_YEAR = re.compile(r"^['’](\d{2})$")
_TAPING_NOTE = re.compile(
    r"^(?:sbd|aud|fm|pre-?fm|soundboard|audience|matrix|mtx|(?:fm|radio|tv)\s+broadcast)$", flags=re.IGNORECASE
)
_SITE_BRACKET = re.compile(
    r"^(?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\."
    r"(?:com|net|org|info|biz|co|io|me|ru|cc|to|fm|tv|ws|kz|pk|in|uk|de|fr|es|it|nl|pl|br)(?:/\S*)?$",
    flags=re.IGNORECASE,
)
_FOLDER_CREDIT = re.compile(r"^(?:hosted|mixed|compiled|presented|selected)\s+by\s+\S", flags=re.IGNORECASE)
# Where a blog keeps a record for fetching, and in how many pieces.
_HOST_BRACKET = re.compile(
    r"^(?:mediafire|zippyshare|rapidshare|rapidgator|4shared|megaupload|google\s*drive|gdrive"
    r"|\d\s*links?|un\s+link|descarga(?:r)?\s+directa)$",
    flags=re.IGNORECASE,
)
# (The same, in words a record may be called by: only in the square
# brackets such notes are written in.)
_HOST_WORD = re.compile(r"^(?:mega|uploaded|drive|dropbox|torrent|descargar?|download)$", flags=re.IGNORECASE)
_GAME_RIP = re.compile(r"^game\s*rip$", flags=re.IGNORECASE)
# After the year in its bracket: what a blog says it has, and who put it
# there. "… (2014) CD Completo by DJ Reeds".
_UPLOADERS_NOTE = re.compile(
    r"^(?P<head>.*[\)\]])\s+(?:(?:cd|[áa]lbum|disco)\s+complet[oa]?|full\s+(?:album|cd)|album\s+complet)"
    r"(?:\s+(?:by|por|de)\s+\S.*)?$",
    flags=re.IGNORECASE,
)


# What a tagger writes for the kind of release, in small letters, in a
# bracket after a name it had to tell from another: "Glass Harbor [single]".
_RELEASE_TYPES_WRITTEN = {
    "album", "single", "ep", "broadcast", "other", "compilation", "soundtrack", "spokenword", "interview",
    "audiobook", "audio drama", "live", "remix", "dj-mix", "mixtape/street", "demo",
}
# "TuneSilo", "x0r", "kelp4u": one word with a capital inside it or a
# digit among its letters.
_RELEASERS_NAME = re.compile(r"(?=[^\W_]{3,24}$)(?=.*[^\W\d_])(?:.*[a-z][A-Z].*|.*[^\W\d_]\d.*|.*\d[^\W\d_].*)")
# "[Promo]", "[Advance]": how a copy came out, in a bracket of its own.
_HOW_IT_WAS_RELEASED = {"promo", "advance", "retail", "proper", "repack", "rerip", "internal"}
# A country as a release is filed under: two capitals ("GB", "XW").
_RELEASE_COUNTRY = re.compile(r"^[A-Z]{2}$")
_YEAR_AFTER_A_BRACKET = re.compile(r"^(?P<head>.*[\)\]])\s+((?:19|20)\d{2})$")


def _release_details(content: str) -> Tuple[bool, Optional[int]]:
    """Whether a bracket holds what a release is filed with, and the year
    in it: "(GB - Harrow Records HR 0412 - 2011-05-02)", "[Digital Media,
    XW]", "(CD, US, 2004)". The country it came out in is among it, with
    the day or what it was pressed on; one more thing may stand there (the
    label and its number)."""
    parts = [part.strip() for part in re.split(r"\s+[-–—]\s+|\s*[,;]\s*", content) if part.strip()]
    if len(parts) < 2 or not any(_RELEASE_COUNTRY.match(part) for part in parts):
        return False, None
    year = None
    told = 0
    free = 0
    for part in parts:
        if _RELEASE_COUNTRY.match(part):
            continue
        dated = _RELEASE_DATE.match(part)
        if dated or _YEAR_TEXT.match(part):
            year = year or (_release_year(dated) if dated else int(part))
            told += 1
        elif _format_bracket_year(part)[0] or _medium_words_only(part):
            told += 1
        else:
            free += 1
    return (told >= 1 and free <= 1), year


def _medium_words_only(text: str) -> bool:
    if _is_medium_name(text):
        return True
    lowered = _MEDIUM_PHRASES.sub(r"\1\2", text.strip().casefold())
    words = [word for word in re.split(r"[\s_-]+", lowered) if word]
    return bool(words) and any(word in _MEDIUM_WORDS for word in words) and all(
        word in _MEDIUM_WORDS or word in _MEDIUM_HELPERS or _INCHES.match(word) for word in words
    )


def _split_decorations(name: str) -> Tuple[str, Optional[int]]:
    """A folder's name without what stands in brackets at its end: the
    format, the year."""
    cleaned = _nfc(name).strip()
    year = None
    unbracketed = False
    for _ in range(5):
        before = cleaned
        if _DISC_SUFFIX_BRACKETED.match(cleaned):
            # "Glass Harbor [CD2]": which disc, not what it was made from.
            break
        after_bracket = _YEAR_AFTER_A_BRACKET.match(cleaned)
        if after_bracket and not year:
            # "Glass Harbor [Promo] 2009".
            year = int(after_bracket.group(2))
            cleaned = after_bracket.group("head").strip()
        noted = _trailing_bracket(cleaned)
        if noted and noted[2] == "[" and _RELEASERS_NAME.fullmatch(noted[1].strip()):
            # "Glass Harbor (2010) [MP3 320kbps] [TuneSilo]": one word in a
            # bracket of its own after the format, written as no word of
            # a title is (a capital inside it, or a digit), is whoever
            # put the copy out. "[Deluxe]" there is the edition.
            before_it = _trailing_bracket(noted[0].strip())
            if (
                before_it
                and before_it[0].strip()
                and _format_bracket_year(before_it[1])[0]
                and not _is_version_text(noted[1])
                and not _format_bracket_year(noted[1])[0]
                and noted[1].strip().casefold() not in _RELEASE_KINDS
            ):
                cleaned = noted[0].strip()
                continue
        if noted and noted[0].strip():
            details, written = _release_details(noted[1])
            if (
                details
                or (noted[2] == "[" and noted[1].strip() in _RELEASE_TYPES_WRITTEN)
                or (noted[2] == "[" and noted[1].strip().casefold() in _HOW_IT_WAS_RELEASED)
            ):
                year = year or written
                cleaned = noted[0].strip()
                continue
        if noted and (
            _SITE_BRACKET.match(noted[1].strip())
            or _FOLDER_CREDIT.match(noted[1].strip())
            or _HOST_BRACKET.match(noted[1].strip())
            or (noted[2] == "[" and _HOST_WORD.match(noted[1].strip()))
            or _is_junk_bracket(noted[1])
        ):
            # "Glass Harbor (Hosted by DJ Reeds) [tapeattic.com]": where
            # it was fetched from, and who put it together. "[MEGA]", "[1
            # Link]", "(Full Album)": where a blog keeps it, and how.
            cleaned = noted[0].strip()
            continue
        if noted and _GAME_RIP.match(noted[1].strip()):
            # "Pier 1 (SNES) (gamerip)": music taken out of a game, and
            # in the bracket before it the machine it ran on.
            cleaned = noted[0].strip()
            machine = _trailing_bracket(cleaned)
            if (
                machine
                and machine[2] == "("
                and machine[0].strip()
                and len(machine[1]) <= 40
                and not _is_version_text(machine[1])
            ):
                cleaned = machine[0].strip()
            continue
        uploaded = _UPLOADERS_NOTE.match(cleaned)
        if uploaded:
            # "Glass Harbor (2014) CD Completo by DJ Reeds".
            cleaned = uploaded.group("head").strip()
            continue
        bare = _BARE_FORMAT_END.match(cleaned)
        if bare:
            cleaned = bare.group("head").strip()
            unbracketed = True
        found = _trailing_bracket(cleaned)
        if found and _THAI_YEAR.match(found[1].strip()) and _THAI.search(found[0]):
            year = year or int(found[1].strip()) - 543
            cleaned = found[0].strip()
            found = _trailing_bracket(cleaned)
        if found and _SOLAR_YEAR.match(found[1].strip()) and _ARABIC_SCRIPT.search(found[0]):
            # "(۱۳۹۴)": the year as Iran counts it.
            year = year or int(found[1].strip()) + 621
            cleaned = found[0].strip()
            found = _trailing_bracket(cleaned)
        short = _SHORT_YEAR.match(found[1].strip()) if found else None
        if short:
            # "('97)".
            two = int(short.group(1))
            year = year or (1900 + two if two >= 30 else 2000 + two)
            cleaned = found[0].strip()
            found = _trailing_bracket(cleaned)
        if found and _TAPING_NOTE.match(found[1].strip()):
            # "(SBD)", "[AUD]": how a concert was taped.
            cleaned = found[0].strip()
            continue
        if found:
            formats, written = _format_bracket_year(found[1])
            dated = None if formats else _RELEASE_DATE.match(found[1].strip())
            if not formats and not dated and found[2] != "(" and _RELEASE_ID.match(found[1].strip()):
                # "Low Tide [248113907]", "Low Tide {HBR003}".
                cleaned = found[0].strip()
                continue
            if formats:
                year = year or written
                cleaned = found[0].strip()
            elif dated:
                year = year or _release_year(dated)
                cleaned = found[0].strip()
            elif not year:
                # "(Harrow Records, 2004)": a year among what else a
                # release is noted with. The note stays on the name; what
                # an edition is called ("Live, 1999") is no release note.
                noted = [part.strip() for part in re.split(r"\s*[,;]\s*", found[1]) if part.strip()]
                years = [part for part in noted if _YEAR_TEXT.match(part)]
                if len(noted) >= 2 and len(years) == 1 and not any(_is_version_text(part) for part in noted):
                    year = int(years[0])
                elif len(noted) >= 2 and _YEAR_TEXT.match(noted[0]) and all(_is_version_text(part) for part in noted[1:]):
                    # "(1988, remastered 2011)": when it came out, and
                    # which pressing this is. The pressing stays on the name.
                    year = int(noted[0])
                    cleaned = f"{found[0].strip()} {found[2]}{', '.join(noted[1:])}{_BRACKETS[found[2]]}"
        dated_end = _RELEASE_DATE_END.match(cleaned)
        if dated_end:
            year = year or _release_year(dated_end)
            cleaned = dated_end.group("head").strip()
        cleaned = _FORMAT_SUFFIX.sub("", cleaned)
        match = _YEAR_SUFFIX.search(cleaned)
        if match and cleaned[: match.start()].strip():
            year = year or int(match.group(1) or match.group(2))
            cleaned = cleaned[: match.start()]
        cleaned = cleaned.strip()
        if cleaned == before:
            break
    if unbracketed and not year:
        # "Glass Harbor 2004 320kbps": the year stood among the rest of it.
        dated_bare = _YEAR_SUFFIX_BARE.match(cleaned)
        if dated_bare:
            cleaned, year = dated_bare.group("rest").strip(), int(dated_bare.group(2))
    return cleaned, year


def split_folder_year(name: str) -> Tuple[str, Optional[int]]:
    """An album folder's name and the year written on it: "Graduation
    [2007] [FLAC]", "1991 - Metallica", "[1986] Master of Puppets". A
    folder that is only a number ("1989", "21") is a title, not a year."""
    cleaned, year = _split_decorations(name)
    cleaned, leading = _split_leading_year(cleaned)
    return (cleaned or name.strip()), (year or leading)


def _split_leading_year(name: str) -> Tuple[str, Optional[int]]:
    match = _DATE_PREFIX.match(name) or _YEAR_PREFIX.match(name) or _YEAR_PREFIX_BRACKETED.match(name)
    if match:
        return match.group("rest").strip(), int(match.group(1))
    return name, None


def split_disc_suffix(name: Optional[str]) -> Tuple[Optional[str], Optional[int]]:
    """An album's name and the disc written at its end: "Live Killers (Disc
    2)" -> ("Live Killers", 2). A name without one comes back as it is."""
    if not name:
        return name, None
    text = name.strip()
    match = _DISC_SUFFIX_BRACKETED.match(text) or _DISC_SUFFIX_BARE.match(text)
    if not match:
        return name, None
    head = match.group("head").strip(" -,_")
    number = _count(match.group("number") or match.group("word"))
    if not head or not number:
        return name, None
    return head, number


# "(disc 2 of 2 - The Night Sessions)" at the end of a folder's name.
_LONE_UNDERLINE = re.compile(r"(?<=[^\s_])\s+_\s+(?=[^\s_])")
_SPACED_DASH_IN_A_NAME = re.compile(r"\S\s+[" + re.escape(_DASHES) + r"]{1,2}\s+\S")
_NAMED_DISC_BRACKET = re.compile(
    r"^(?P<head>.*\S)[\s,_-]*[\(\[]\s*(?:disc|disk|cd)\s*[-_ ]?\s*(?P<number>\d{1,2})"
    r"(?:\s*(?:of|/)\s*\d{1,2})?\s*[-–—:]\s*[^\(\)\[\]]+[\)\]]$",
    flags=re.IGNORECASE,
)
# What a disc's folder says is on it: "CD III (Bonus)", "Disc 2 [Live]".
_BRACKET_AT_END = re.compile(r"\s*[\(\[][^\(\)\[\]]*[\)\]]\s*$")


def _plain_disc_name(name: str) -> str:
    text = name.strip()
    plain = _BRACKET_AT_END.sub("", text).strip()
    if (
        plain
        and plain != text
        and re.match(r"(?:disc|disk|cd)", plain, flags=re.IGNORECASE)
        and (_DISC_FOLDER.match(plain) or _NAMED_DISC_FOLDER.match(plain))
    ):
        return plain
    return text


def is_disc_folder(name: str) -> bool:
    text = _plain_disc_name(name)
    return bool(_DISC_FOLDER.match(text) or _NAMED_DISC_FOLDER.match(text) or _medium_folder_number(text))


def disc_folder_number(name: str) -> Optional[int]:
    """The disc a disc folder is: "CD2" -> 2, "Disc 1 - LA Forum" -> 1,
    "Side B" and a bare "Disc" -> None."""
    text = _plain_disc_name(name)
    for pattern in (_NAMED_DISC_FOLDER, _DISC_FOLDER_NUMBER, _DISC_FOLDER_TRAILING_NUMBER):
        match = pattern.match(text)
        if match:
            number = _count(next((group for group in match.groups() if group), ""))
            return number if number else None
    return _medium_folder_number(text)


def _depth_below(path: Path, base_path: str) -> Optional[int]:
    """How many folders lie between the library root and the file, or None
    when the file is not under the root.

    Read off the two paths as written where that works: asking the disk to
    resolve them costs a round trip per folder, per file, and the library
    is usually on a network mount. The disk is only asked when the paths
    are written differently (a root given through a symlink).
    """
    try:
        return len(path.relative_to(Path(base_path)).parts) - 1
    except ValueError:
        pass
    try:
        return len(path.resolve().relative_to(Path(base_path).resolve()).parts) - 1
    except (ValueError, OSError):
        return None


def _names_nothing(name: str, inside_library: bool) -> bool:
    lowered = " ".join(name.strip().casefold().split())
    if lowered in _GENERIC_FOLDERS or lowered in _GENERIC_UNLESS_UNDER_AN_ARTIST or _is_new_folder(lowered):
        return True
    if _UNDERLINED_WORDS.fullmatch(lowered) and lowered.replace("_", " ") in _GENERIC_FOLDERS:
        # "cd_rip", "new_music": the same, typed without spaces.
        return True
    if (
        _says_only_what_it_holds(lowered)
        or _is_tempo_shelf(lowered)
        or _PACKAGE_NAME.match(name.strip())
        or _CATALOGUE_AND_FORMAT.match(lowered)
        or _DISC_ID_FOLDER.match(name.strip())
        or _sorted_to_an_end(lowered)
    ):
        return True
    return not inside_library and lowered in _MOUNT_FOLDERS


# --- Shelves: folders that sort a library and name nothing in it ----------------

_GENRE_KEYS = frozenset(_name_key(name) for pair in _GENRE_NAMES.items() for name in pair) - {""}
# "A", "#", "0-9", "A-C": the shelf of everything that begins with it.
# What the last word of a kind of music is: "Post-Rock", "Indie Folk".
_GENRE_ENDINGS = {
    "rock", "metal", "pop", "jazz", "punk", "folk", "house", "techno", "trance", "core", "wave", "hop", "rap",
    "blues", "soul", "funk", "disco", "ambient", "electronic", "electronica", "classical", "country", "reggae",
    "indie", "alternative", "dub", "dubstep", "bass", "gaze", "grind", "psych", "prog", "ska", "latin", "world",
    "instrumental", "experimental", "noise", "industrial", "garage", "grunge", "emo", "hardcore", "lofi",
    "synth", "edm", "dance", "rnb", "gospel", "opera", "baroque", "acoustic", "downtempo", "chillout", "idm",
    "breakbeat", "dnb", "shoegaze", "americana", "bluegrass",
}


def _is_genre_label(text: str) -> bool:
    """Whether a bracket holds a kind of music: one the server knows, or up
    to three words ending in what a kind of music ends in."""
    if _name_key(text) in _GENRE_KEYS:
        return True
    words = [word for word in re.split(r"[^\w]+", text.casefold()) if word]
    return 1 <= len(words) <= 3 and words[-1] in _GENRE_ENDINGS and words[0] not in {"the", "a", "an"}


_INDEX_SHELF = re.compile(r"^(?:[^\W\d_]|\#|\d|0\s*-\s*9|[^\W\d_]\s*-\s*[^\W\d_])$")
# "1990s", "90s", "2000-2009".
_DECADE_SHELF = re.compile(r"^(?:(?:19|20)?\d0'?s|(?:19|20)\d{2}\s*[-–]\s*(?:19|20)?\d{2,4})$", flags=re.IGNORECASE)
_LEADING_ARTICLE = re.compile(r"^(?:the|a|an|der|die|das|le|la|les|el|los|las)\s+", flags=re.IGNORECASE)


def _is_index_shelf(name: str, below: Optional[str]) -> bool:
    """Whether a folder is the shelf its child is filed on by first letter:
    "M" above "Marlow Finch", "#" above "50 Cent", "A-C" above "Beatles"."""
    text = name.strip()
    if not below or not _INDEX_SHELF.match(text):
        return False
    firsts = set()
    for candidate in (below.strip(), _LEADING_ARTICLE.sub("", below.strip())):
        initial = next((char for char in candidate if char.isalnum()), "")
        if initial:
            firsts.add(initial.casefold())
    if not firsts:
        return False
    if text == "#" or text[0].isdigit():
        return any(not initial.isalpha() for initial in firsts)
    if len(text) == 1:
        return text.casefold() in firsts
    low, high = text[0].casefold(), text[-1].casefold()
    return any(low <= initial <= high for initial in firsts)


@lru_cache(maxsize=8192)
def _folder_fields(name: str) -> Tuple[str, Optional[int], Optional[int], Tuple[str, ...]]:
    """An album folder's name cut the way a file's name is: (the name
    without its decorations, the year on it, the disc on it, its fields).
    A bracket that says the record has many performers ("[VA]", "(Various
    Artists)") becomes a field of its own."""
    text = _plain_marks(_as_written(_nfc(name).strip()))
    # "(0000)": what a tagger's script writes where it has no year.
    text = " ".join(re.sub(r"[\(\[]0000[\)\]]", " ", text).split()) or text
    event = _EVENT_LED.match(text)
    if event:
        said = (event.group("event") or event.group("code")).strip()
        circle = event.group("circle").strip()
        if (
            not _YEAR_TEXT.match(said)
            and not _RELEASE_DATE.match(said)
            and not _format_bracket_year(said)[0]
            and not _is_genre_label(said)
            and not _format_bracket_year(circle)[0]
            and not _RELEASE_ID.match(circle)
            and not _CATALOGUE_FIELD.match(circle)
            and not is_various_name(circle)
            and not _FIELD_SEPARATOR.search(event.group("album"))
        ):
            text = f"{circle} - {event.group('album').strip()}"
    labelled_year = None
    labels = _LABELS_IN_FRONT.match(text)
    if labels:
        # "[1993][EP][Remix] Glass Harbor": the year and the kinds of
        # release it is, each in a bracket of its own in front of the name.
        said = [part.strip() for part in re.findall(r"\[([^\[\]]*)\]", labels.group("labels"))]
        years = [part for part in said if _YEAR_TEXT.match(part)]
        kinds = [part for part in said if part.casefold() in _RELEASE_KINDS]
        if kinds and len(years) <= 1 and len(years) + len(kinds) == len(said):
            text = labels.group("rest").strip()
            labelled_year = int(years[0]) if years else None
    else:
        # "Glass Harbor [2001][OST]": the same, written after the name
        # with nothing between the brackets.
        labels = _LABELS_AT_END.match(text)
        if labels:
            said = [part.strip() for part in re.findall(r"\[([^\[\]]*)\]", labels.group("labels"))]
            years = [part for part in said if _YEAR_TEXT.match(part)]
            kinds = [part for part in said if part.casefold() in _RELEASE_KINDS]
            if kinds and len(years) <= 1 and len(years) + len(kinds) == len(said):
                text = labels.group("rest").strip()
                labelled_year = int(years[0]) if years else None
    leading = _leading_bracket(text)
    if leading and is_various_name(leading[0]):
        text = f"{VARIOUS_ARTISTS} - {leading[1]}"
    else:
        # "(Post-Rock) [CD] Marlow Finch - Glass Harbor": the shelf it was
        # filed on and what it was made from, written on the folder.
        for _ in range(3):
            if not leading or not leading[1].strip() or _RELEASE_DATE.match(leading[0].strip()):
                break
            # (A format is never a name; a kind of music may be the first
            # word of one, so it goes only from in front of two fields. So
            # does anything else in square brackets that words follow:
            # "[HBR012] Marlow Finch - Glass Harbor", "[EP] Marlow Finch -
            # Salt". "[Marlow Finch] - Glass Harbor" is a name in brackets.)
            closed = text.find(_BRACKETS[text[0]])
            labels = leading[2] == "[" and text[closed + 1:].lstrip()[:1] not in _DASHES + "_"
            if not _format_bracket_year(leading[0])[0] and not (
                (_is_genre_label(leading[0]) or labels) and _FIELD_SEPARATOR.search(leading[1])
            ):
                break
            text = leading[1].strip()
            leading = _leading_bracket(text)
    tail = _FORMAT_TAIL.search(text)
    if tail and text[: tail.start()].strip():
        # "Glass Harbor - 2004, FLAC (tracks+.cue), lossless".
        text = text[: tail.start()].strip()
    trailing = _trailing_bracket(text)
    if trailing and is_various_name(trailing[1]):
        text = f"{VARIOUS_ARTISTS} - {trailing[0]}"
    released = False
    if text and not re.search(r"\s", text):
        # ("-(HBR-003)-": what stands in a bracket is one thing, whatever
        # dashes it has.)
        text = re.sub(
            r"[\(\[][^\(\)\[\]]*[\)\]]",
            lambda match: re.sub("[" + re.escape(_DASHES) + "]", "\x02", match.group(0)),
            text,
        )
        # ("-(HBR003)-": a bracket between dashes is a field too.)
        text = _DASH_BY_BRACKET.sub("\x00", text).replace("\x00", "-\u2060")
        text = text.replace("-\u2060", "\x01")
        pieces = _TIGHT_DASH.sub("\x00", text).replace("\x01", "\x00").split("\x00")
        text = text.replace("\x01", "-")
        named_pieces = sum(1 for piece in pieces if _LETTER_WORD.search(piece))
        dashes = len(pieces) - 1 if named_pieces >= 2 and _LETTER_WORD.search(pieces[0]) else 0
        if (
            dashes >= 2
            and not _stand_in(text)
            and text == text.lower()
            and all(re.fullmatch(r"[^\W\d_]+", piece) and piece not in _RELEASE_LABELS for piece in pieces)
        ):
            # "crumbs-for-the-ambassador": small letters and dashes only,
            # as a site writes a name into an address. The dashes are its
            # spaces, and it is one name.
            text = " ".join(pieces)
        elif (
            len(pieces) >= 4
            and not _stand_in(text)
            and text == text.lower()
            and _YEAR_TEXT.match(pieces[-1])
            and all(re.fullmatch(r"[^\W\d_]+", piece) and piece not in _RELEASE_LABELS for piece in pieces[:-1])
        ):
            # "hd-glass-harbor-2011": the same with the year at its end.
            # Nothing says where a performer's name would stop, so it is
            # one name and nobody's.
            text = f"{' '.join(pieces[:-1])} ({pieces[-1]})"
        elif dashes >= 2 or (dashes == 1 and _stand_in(text)):
            # "Marlow_Finch-Glass_Harbor-2004": typed without spaces, the
            # dashes stand between the fields.
            mark = _stand_in(text)
            parts = _DASH_BY_BRACKET.sub("\x00", _TIGHT_DASH.sub("\x00", text)).split("\x00")
            text = " - ".join(" ".join(part.replace(mark, " ").split()) if mark else part for part in parts)
            released = dashes >= 2
        else:
            text = _respaced(text)
        text = text.replace("\x02", "-")
    text = " ".join(text.split())
    text, year = _split_decorations(text)
    year = year or labelled_year
    quoted = _QUOTED_TITLE.match(text) if text else None
    if quoted and quoted.group("head").rstrip(_EDGE_MARKS) and not quoted.group("tail"):
        # "歌手《专辑》": the record's name in the marks a title is quoted in.
        text = f"{quoted.group('head').rstrip(_EDGE_MARKS)} - {quoted.group('title').strip()}"
    text, disc = split_disc_suffix(text)
    named_disc = None if disc or not text else _NAMED_DISC_BRACKET.match(text)
    if named_disc:
        # "Glass Harbor (disc 2 of 2 - The Night Sessions)": the disc, and
        # what that disc is called.
        text, disc = named_disc.group("head").strip(" -,_"), int(named_disc.group("number"))
    if disc:
        # "Glass Harbor (2004) CD1": the year stood before the disc.
        text, before_disc = _split_decorations(text or "")
        year = year or before_disc
    if text and re.search(r"\s", text):
        middle = _TIGHT_YEAR_INSIDE.search(text)
        ending = None if middle else _TIGHT_YEAR_END.match(text)
        if middle:
            text = f"{text[: middle.start()]} - {middle.group(1)} - {text[middle.end():]}"
        elif ending:
            head = ending.group("head")
            if ending.group("mark") in _DASHES and _has_one_spaced_dash(head):
                # "Marlow Finch-Glass Harbor-2004": whoever typed it stands
                # a dash between fields, and the name has one more.
                head = _LETTER_DASH.sub(" - ", head)
            text = f"{head} - {ending.group(3)}"
    text, leading = _split_leading_year(text or "")
    year = year or leading
    inside = _YEAR_INSIDE.search(text or "")
    if inside:
        year = year or int(inside.group(1))
        after = text[inside.end():].strip(" -–—_,.")
        if (
            _format_bracket_year(after)[0]
            or (text[inside.end()] in _DASHES and _is_genre_label(after))
            or _says_only_what_it_holds(" ".join(after.casefold().split()))
        ):
            # "Glass Harbor (2004) WEB", "Glass Harbor (2004) - FLAC",
            # "Glass Harbor (2004) - Indie Folk", "Glass Harbor (2004)
            # Telugu Mp3 Songs".
            text = text[: inside.start()]
        elif text[inside.end()] in _BRACKETS:
            # "Glass Harbor (2004) (Deluxe Edition)".
            text = f"{text[: inside.start()]} {text[inside.end():]}"
        else:
            # "Marlow Finch (2004) Glass Harbor": the year stands between
            # two fields.
            text = f"{text[: inside.start()]} - {text[inside.end():].lstrip(_EDGE_MARKS)}"
    # (What stands in a bracket is one thing, whatever dashes it has:
    # "Glass Harbor (Live - Port Aldry)".)
    shielded = re.sub(
        r"[\(\[][^\(\)\[\]]*[\)\]]", lambda match: match.group(0).replace(" ", "\x03"), text or ""
    )
    if len(_LONE_UNDERLINE.findall(shielded)) == 1 and _SPACED_DASH_IN_A_NAME.search(shielded):
        # "Marlow Finch _ Ada Vale - Split": beside a dash, an underline
        # with a space each side is the slash a file system would not
        # take, between two acts or two names of one record.
        shielded = _LONE_UNDERLINE.sub("\x03/\x03", shielded)
    fields = [part.replace("\x03", " ").strip() for part in _FIELD_SEPARATOR.split(shielded) if part.strip()]
    relabelled = False
    if len(fields) >= 3:
        # "Marlow Finch - 2004-05-12 - The Orpheum, Port Aldry": the day
        # of a concert, between who played and where.
        days = [field for field in fields if _DAY_FIELD.match(field)]
        if len(days) == 1 and fields[0] != days[0]:
            year = year or int(days[0][:4])
            fields = [field for field in fields if field != days[0]]
            relabelled = True
    if len(fields) >= 2:
        # "歌手 - [专辑名] 专辑": the record's name in brackets, and the word
        # for what it is.
        plain = []
        for field in fields:
            worded = _RECORD_WORD_END.sub("", field).strip()
            if worded and worded != field:
                field, relabelled = worded, True
            if len(field) > 2 and field[0] == "[" and field[-1] == "]" and "[" not in field[1:-1] and "]" not in field[1:-1]:
                inside = field[1:-1].strip()
                if inside and not _format_bracket_year(inside)[0] and not _RELEASE_ID.match(inside):
                    field, relabelled = inside, True
            plain.append(field)
        fields = plain
    if relabelled:
        text = " - ".join(fields)
    labelled = False
    while len(fields) >= 3 and _format_bracket_year(fields[-1])[0]:
        # "Marlow Finch - Glass Harbor - 2004 - FLAC".
        fields.pop()
        labelled = True
    if labelled:
        text = " - ".join(fields)
    if released and len(fields) >= 3:
        # What a release is labelled with, and after its year the name of
        # whoever released it.
        years = [index for index, field in enumerate(fields) if _YEAR_TEXT.match(field)]
        if years and years[-1] >= 2:
            fields = fields[: years[-1] + 1]
        kept = [
            field
            for place, field in enumerate(fields)
            if field.casefold() not in _RELEASE_LABELS
            and not _DISC_COUNT.match(field.casefold())
            and not _RELEASE_ID.match(field.strip("()[]{}"))
            and not _format_bracket_year(field)[0]
            and not (place >= 2 and field in _RELEASE_PLACES)
        ]
        if len(kept) >= 2:
            fields = kept
            text = " - ".join(fields)
    return text, year, disc, tuple(fields)


_DAY_FIELD = re.compile(r"^(?:19|20)\d{2}[-._](?:0[1-9]|1[0-2])[-._](?:[0-2]\d|3[01])$")
# Two or more square brackets in front of a name, one after the other.
_LABELS_IN_FRONT = re.compile(r"^(?P<labels>(?:\[[^\[\]]{1,24}\]\s*){2,})(?P<rest>[^\[\s].*)$")
_LABELS_AT_END = re.compile(r"^(?P<rest>.*[^\[\]\s])\s+(?P<labels>(?:\[[^\[\]]{1,24}\]){2,})$")
# What kind of release a record is, as a tagger files it.
_RELEASE_KINDS = {
    "album", "ep", "lp", "single", "compilation", "soundtrack", "ost", "live", "remix", "remixes", "bootleg",
    "demo", "demos", "mixtape", "dj-mix", "dj mix", "broadcast", "spokenword", "audiobook", "interview", "other",
    "street", "split", "anthology", "va",
}
# The language or country a release is labelled with, between its name
# and its year: "Artist-Album-DE-2005-GRP".
_RELEASE_PLACES = {
    "DE", "FR", "ES", "IT", "NL", "PL", "SE", "NO", "DK", "FI", "CZ", "SK", "HU", "RO", "BG", "GR", "TR", "RU",
    "UA", "JP", "KR", "CN", "PT", "BR", "UK", "US", "CA", "AU", "AT", "CH", "BE", "HR", "RS", "SI", "IS", "IE",
}
# "专辑" (album), "合辑" (collection): what a record is, after its name.
_RECORD_WORD_END = re.compile(r"(?<=[\]\s.])\s*(?:专辑|專輯|合辑|合輯)$")
# "(C91) [Circle] Album": the fair a record was sold at, and in square
# brackets after it the circle that made it.
_EVENT_LED = re.compile(
    r"^(?:\((?P<event>[^()]{2,14})\)|\[(?P<code>[A-Za-z]{1,4}\d{0,2}-?\d{1,3})\])\s*"
    r"\[(?P<circle>[^\[\]]{2,})\]\s*(?P<album>[^\s\[\(].*)$"
)
# A dash with a bracket on one side of it, in a name typed without spaces.
_DASH_BY_BRACKET = re.compile(
    r"(?<=[\)\]])[" + re.escape(_DASHES) + r"](?=[^\W_\(\[])|(?<=[^\W_])[" + re.escape(_DASHES) + r"](?=[\(\[])"
)
# What follows a comma at the end of a folder's name when it says how the
# files were made: ", FLAC (tracks+.cue), lossless".
_FORMAT_TAIL = re.compile(r"\s*,\s*(?:flac|mp3|ape|wv|wav|alac|aac|ogg|opus|lossless|lossy)\b.*$", flags=re.IGNORECASE)

# Whether a folder's files are numbered the way a record's are; asked once
# per folder.
_NUMBERED: "OrderedDict[int, tuple]" = OrderedDict()


# What an artist's name is told apart with: "Marlow Finch [UK]", "Marlow
# Finch (band)".
_ARTIST_KINDS = {"band", "group", "duo", "trio", "artist", "singer", "rapper", "musician", "dj", "producer", "composer"}
_COUNTRY_CODE = re.compile(r"^[A-Z]{2,3}$")


def _artist_folder_name(name: str) -> str:
    """An artist's folder without what it is decorated with."""
    cleaned = _ARTIST_DECORATION.sub("", name).strip() or name.strip()
    # "Marlow Finch - Topic": the channel a video site keeps an artist's
    # records on.
    cleaned = re.sub(r"\s+[" + re.escape(_DASHES) + r"]\s+Topic$", "", cleaned).strip() or cleaned
    found = _trailing_bracket(cleaned)
    if found and (_COUNTRY_CODE.match(found[1].strip()) or found[1].strip().casefold() in _ARTIST_KINDS):
        cleaned = found[0].strip() or cleaned
    return cleaned


_COUNTED_PART = re.compile(r"(.*[^\W\d_])[\s._#-]*(\d{1,4})")
_VOLUME_FOLDER = re.compile(r"^(?:vol\.?|volume)\s*[-_ ]?\s*\d{1,3}$", flags=re.IGNORECASE)


def _is_a_release_of_its_own(tree: Optional[FolderTree], folder: Path, name: str, discs_below: bool) -> bool:
    """ "Ibiza Annual/Volume 3": a volume of a series, where the volumes
    have discs of their own or the year each came out on them. Then they
    are records; otherwise nothing says they are not the discs of one."""
    if not _VOLUME_FOLDER.match(name.strip()):
        return False
    if discs_below:
        return True
    if tree is None:
        return False
    parent = str(folder.parent)
    for other in tree.beside(str(folder)):
        plain, year = _split_decorations(other)
        if _VOLUME_FOLDER.match(plain.strip()) and (
            year or any(is_disc_folder(inner) for inner in tree.folders_in(os.path.join(parent, other)))
        ):
            return True
    return False


def _numbered_like_a_record(context: Optional[FolderContext]) -> bool:
    if context is None or len(context.stems) < 2:
        return False
    kept = _NUMBERED.get(id(context.stems))
    if kept is not None and kept[0] is context.stems:
        return kept[1]
    dashes = _dash_fields(context.stems)
    cuts = _without_false_discs([_cut(_tidy_stem(stem, dashes)) for stem in context.stems])
    leads = [cut.lead for cut in cuts if cut.lead is not None or cut.inner is not None]
    answer = len(leads) * 5 >= len(cuts) * 4
    _NUMBERED[id(context.stems)] = (context.stems, answer)
    while len(_NUMBERED) > _READINGS_KEPT:
        _NUMBERED.popitem(last=False)
    return answer


def _level_holds_artists(tree: Optional[FolderTree], folder: Path, inside_library: bool) -> bool:
    """Whether the folders beside this one are artists' folders: at least
    two of them, and at least half, hold folders of their own."""
    if tree is None:
        return False
    parent = str(folder.parent)
    others = [
        name
        for name in tree.beside(str(folder))
        if name != folder.name and not _names_nothing(name, inside_library) and not is_disc_folder(name)
    ]
    if len(others) < 2:
        return False
    sample = others[:24]
    holding = sum(
        1
        for name in sample
        if any(not is_disc_folder(inner) for inner in tree.folders_in(os.path.join(parent, name)))
    )
    return holding >= 2 and holding * 2 >= len(sample)


def _album_field(name: str) -> str:
    """The last field of a record folder's name: where its title stands."""
    fields = _folder_fields(name)[3]
    return fields[-1] if fields else ""


def _is_below(folder: Path, base_path: str) -> bool:
    """Whether a folder lies inside the library, and is not its root."""
    try:
        return len(folder.relative_to(Path(base_path)).parts) >= 1
    except ValueError:
        pass
    try:
        return len(folder.resolve().relative_to(Path(base_path).resolve()).parts) >= 1
    except (ValueError, OSError):
        return False


# How many of the folders beside a record's parent are looked into.
_FOLDERS_AROUND = 60


def _folders_around_agree(
    tree: Optional[FolderTree], folder: Path, test: Callable[[str], bool], base_path: str, key: str, least: int = 2
) -> bool:
    """Whether the folders beside this one mostly pass a test; and, where
    it has too few beside it to say (an artist with one record), whether
    the records of the artists around it do: a library is filed one way.
    `key` names the test, for keeping the answer. Nothing outside the
    library is listed."""
    if tree is None:
        return False
    if _folders_beside_agree(tree, folder, test):
        return True
    beside = [name for name in tree.beside(str(folder)) if not is_disc_folder(name)]
    if len(beside) > 2 or not test(folder.name):
        return False
    parent = folder.parent
    if not _is_below(parent, base_path):
        return False
    kept = (str(parent.parent), key)
    if kept not in tree.memo:
        passing = total = 0
        for name in tree.beside(str(parent))[:_FOLDERS_AROUND]:
            for record in tree.folders_in(os.path.join(str(parent.parent), name)):
                if is_disc_folder(record):
                    continue
                total += 1
                passing += bool(test(record))
        tree.memo[kept] = passing >= least and passing * 2 >= total
    return tree.memo[kept]


def _folders_beside_agree(tree: Optional[FolderTree], folder: Path, test: Callable[[str], bool]) -> bool:
    """Whether the folders beside this one (itself among them) mostly pass
    a test: at least two do, and at least half of them."""
    if tree is None:
        return False
    names = [name for name in tree.beside(str(folder)) if not is_disc_folder(name)]
    passing = sum(1 for name in names if test(name))
    return passing >= 2 and passing * 2 >= len(names)


def _is_kind_of_music(name: str) -> bool:
    """A kind of music as a folder's name: one the server knows, words
    that end in what a kind of music ends in, or one word made that way
    ("Krautrock", "Synthpop")."""
    if _name_key(name) in _GENRE_KEYS or _is_genre_label(name):
        return True
    word = name.strip().casefold()
    return bool(re.fullmatch(r"[^\W\d_]+", word)) and any(
        word.endswith(ending) and len(word) >= len(ending) + 3 for ending in _GENRE_ENDINGS
    )


def _kinds_of_music_beside(tree: FolderTree, folder: Path, inside_library: bool) -> bool:
    """Whether the folders beside this one are mostly kinds of music: two
    or more, and at least half of those that name anything."""
    names = [
        name
        for name in tree.beside(str(folder))
        if not is_disc_folder(name) and not _names_nothing(name, inside_library)
    ]
    kinds = sum(1 for name in names if _is_kind_of_music(name))
    return kinds >= 2 and kinds * 2 >= len(names)


def _naming_fields(cut: Tuple[str, ...]) -> list:
    """The fields of a record folder's name that name something: not its
    year, not its place in somebody's order, not a label's number for it."""
    fields = [field for field in cut if not _YEAR_TEXT.match(field)]
    if len(fields) >= 2 and _ORDINAL_FIELD.match(fields[0]):
        fields = fields[1:]
    if len(fields) >= 3 and _CATALOGUE_FIELD.match(fields[0]):
        fields = fields[1:]
    return fields


def _numbered_in_a_row(tree: Optional[FolderTree], folder: Path, place: Callable[[str], Optional[str]]) -> bool:
    """Whether the folders beside this one carry a place in an order where
    it does: at least two of them and at least half, no place twice, and
    written "01", "02" or counted from the start."""
    if tree is None:
        return False
    names = [name for name in tree.beside(str(folder)) if not is_disc_folder(name)]
    places = [found for found in (place(name) for name in names) if found is not None]
    if len(places) < 2 or len(places) * 2 < len(names) or len(set(int(found) for found in places)) != len(places):
        return False
    padded = all(len(found) >= 2 and found.startswith("0") for found in places if int(found) < 10)
    return (padded and any(int(found) < 10 for found in places)) or min(int(found) for found in places) <= 1


def _level_is_a_shelf(tree: Optional[FolderTree], folder: Path) -> bool:
    """Whether the folders beside this one hold records that name somebody
    else in front ("Marlow Finch - Glass Harbor" in "From Dave"): two or
    more such, at least half of what they hold, and not all the same
    somebody. Then these folders are shelves, not artists."""
    if tree is None:
        return False
    parent = str(folder.parent)
    kept = (parent, "shelf-level")
    if kept not in tree.memo:
        firsts = []
        total = 0
        for name in tree.beside(str(folder))[:_FOLDERS_AROUND]:
            own = _name_key(_artist_folder_name(name))
            for record in tree.folders_in(os.path.join(parent, name)):
                if is_disc_folder(record):
                    continue
                total += 1
                cut = _naming_fields(_folder_fields(record)[3])
                if len(cut) >= 2 and own not in {_name_key(cut[0]), _name_key(cut[-1])}:
                    firsts.append(_name_key(cut[0]))
        tree.memo[kept] = len(firsts) >= 2 and len(firsts) * 2 >= total and len(set(firsts)) >= 2
    return tree.memo[kept]


# "GLASSH~1": the eight letters an old system kept of a longer name, and
# the number it told two such names apart by.
_SHORT_NAME_TAIL = re.compile(r"(?<=^[A-Z0-9_]{6})~\d$")


def _folder_name_as_written(name: str) -> str:
    """A folder's name as its owner sees it: the system's ".localized" on a
    folder it shows under a translated name is no part of it."""
    name = _as_written(_nfc(name))
    if name.casefold().endswith(".localized") and len(name) > len(".localized"):
        name = name[: -len(".localized")]
    return _SHORT_NAME_TAIL.sub("", name) or name


# What a program calls the folders it sorts what it receives into, after
# its own name: "WhatsApp/Media/WhatsApp Audio", "SnapTube/SnapTube Video".
_KINDS_OF_FILE = {
    "audio", "audios", "music", "video", "videos", "voice notes", "documents", "images", "pictures", "photos",
    "animated gifs", "sounds", "recordings", "downloads", "files", "media",
}


def _without_a_programs_folders(entries: list) -> list:
    """The folders, without a program's own: one called after a folder
    above it with the kind of file it holds ("Telegram/Telegram Audio"),
    and that folder above. Neither is anybody's name."""
    keys = [" ".join(name.strip().casefold().split()) for _folder, name in entries]
    dropped: set = set()
    for inner, key in enumerate(keys):
        for outer in range(inner + 1, len(keys)):
            program = keys[outer]
            if program and key.startswith(program + " ") and key[len(program) + 1:] in _KINDS_OF_FILE:
                dropped.update((inner, outer))
    if not dropped:
        return entries
    return [entry for place, entry in enumerate(entries) if place not in dropped]


# What a second copy of a folder is called: "Glass Harbor (1)" (a browser,
# an unzipper), "Glass Harbor - Copy" (Windows), "Glass Harbor copy" (a
# Mac).
_FOLDER_COPY_MARK = re.compile(
    r"^(?P<head>.*\S)(?:\s*\((?:[1-9]|copy|copia|kopie|copie|kopia)\)"
    r"|\s+[-–—]\s+(?:copy|copia|kopie|copie|kopia)(?:\s*\(\d\))?|\s+copy(?:\s+\d)?)$",
    flags=re.IGNORECASE,
)


def _folders_without_copy_marks(entries: list, tree: Optional[FolderTree]) -> list:
    """The folders, a copy called by the name of the folder it was copied
    from: one with a copy's mark on it that stands beside the folder
    without the mark and holds what that one holds."""
    if tree is None:
        return entries
    plain = []
    for folder, name in entries:
        marked = _FOLDER_COPY_MARK.match(name.strip())
        if marked:
            head = marked.group("head").strip().rstrip(_DASHES + " ").strip()
            first = next((other for other in tree.beside(str(folder)) if _folder_name_as_written(other).strip() == head), None)
            if first is not None:
                original = os.path.join(str(folder.parent), first)
                songs, others = tree.song_names(str(folder)), tree.song_names(original)
                same_songs = bool(songs) and len(songs & others) * 2 >= len(songs)
                inside = tree.folders_in(str(folder))
                same_folders = not songs and bool(inside) and inside == tree.folders_in(original)
                if same_songs or same_folders:
                    name = head
        plain.append((folder, name))
    return plain


# "418832 Marlow Finch - Salt": a long number in front of a folder's name.
_LONG_NUMBER_LEAD = re.compile(r"^(?P<number>\d{5,})\s+(?=[^\W\d_])")


def _folders_without_a_sites_number(entries: list, tree: Optional[FolderTree]) -> list:
    """The folders, without the number a site or a program knows each by.

    "418832 Marlow Finch - Salt" beside "907155 Marlow Finch - Ember": a
    long number in front, and a different one on each folder there. One
    such folder alone, or the same number on all of them ("10000 Maniacs
    - …"), is a name that begins with a number."""
    if tree is None:
        return entries
    plain = []
    for folder, name in entries:
        led = _LONG_NUMBER_LEAD.match(name.strip())
        if led:
            numbers = [
                found.group("number")
                for found in (
                    _LONG_NUMBER_LEAD.match(_folder_name_as_written(other).strip()) for other in tree.beside(str(folder))
                )
                if found
            ]
            others = [number for number in numbers if number != led.group("number")]
            if len(others) >= 2 and len(set(numbers)) == len(numbers) and len(numbers) * 5 >= len(tree.beside(str(folder))) * 4:
                name = name.strip()[led.end():]
        plain.append((folder, name))
    return plain


# The word for a disc where the record's own language says it ("Disco 1",
# "Disque 2", "Диск 1"), and the words a work is divided by where it is
# not discs ("Act One", "Atto II", "Część 1", "Teil 2").
_DISC_WORDS_ABROAD = {
    "disco", "disque", "диск", "dysk", "płyta", "plyta", "schijf", "skiva", "levy", "lemez", "δίσκος",
    "ディスク", "디스크",
}
_PART_WORDS = {
    "act", "acte", "acto", "atto", "akt", "акт", "parte", "partie", "teil", "część", "czesc", "часть",
    "частина", "deel", "del", "osa", "rész",
}
_DIVISION = re.compile(
    r"^(?P<word>[^\W\d_]+)\s*[-_ ]?\s*(?P<count>\d{1,2}|" + _COUNT_WORD + r")$", flags=re.IGNORECASE
)
# What the pieces of one thing are called before their count: "Part 2",
# "Chapter Three", "Folge 12".
_PIECE_WORDS = _PART_WORDS | {
    "part", "pt", "chapter", "chapitre", "kapitel", "capitolo", "capítulo", "capitulo", "глава", "episode",
    "episodio", "folge", "side", "volume", "vol", "book", "section", "scene", "lesson", "lecture", "session",
    "movement",
}
# What a record keeps beside its discs.
_BESIDE_THE_DISCS = {"scans", "artwork", "covers", "cover", "booklet", "art", "extras", "bonus", "images", "logs"}


def _division_of_the_record_above(tree: Optional[FolderTree], folder: Path, name: str) -> Optional[Tuple[str, int]]:
    """("disc" or "part", which one) for a folder that is one of the
    pieces a record is kept in, called by a word for a disc or for a part
    of a work and a count: "Disco 2", "Atto II". Only where the folders
    beside it are the rest of them, counted from one: "Disco 2" beside
    "Bilingual" and "Very" is a record."""
    match = _DIVISION.match(name.strip())
    if not match or tree is None:
        return None
    word = match.group("word").casefold()
    kind = "disc" if word in _DISC_WORDS_ABROAD else "part" if word in _PART_WORDS else None
    count = _count(match.group("count"))
    if not kind or not count:
        return None
    counts = []
    for other in tree.beside(str(folder)):
        beside = _DIVISION.match(_folder_name_as_written(other).strip())
        if beside and beside.group("word").casefold() == word:
            counts.append(_count(beside.group("count")))
        elif other.strip().casefold() not in _BESIDE_THE_DISCS:
            return None
    if sorted(number or 0 for number in counts) != list(range(1, len(counts) + 1)):
        return None
    return kind, count


def _a_later_part_begins_again(tree: Optional[FolderTree], folder: Path) -> bool:
    """Whether a part after the first has its songs numbered from one
    again, so that the first part is a disc of its own as well."""
    if tree is None:
        return False
    parent = os.path.dirname(str(folder).rstrip(os.sep))
    for other in tree.beside(str(folder)):
        beside = _DIVISION.match(_folder_name_as_written(other).strip())
        if beside and (_count(beside.group("count")) or 0) > 1:
            numbers = [
                int(match.group(1))
                for match in (re.match(r"\D{0,2}(\d{1,3})", stem) for stem in tree.song_names(os.path.join(parent, other)))
                if match
            ]
            if numbers and min(numbers) == 1:
                return True
    return False


def _typed_with_hyphens_for_spaces(entries: list, context: Optional[FolderContext]) -> list:
    """The folders, with two ways of typing a name set right.

    "Marlow-Finch_Glass-Harbor": a shop's download, hyphens for the spaces
    and one underline between who and what. Read so only where the name
    has no space, one underline and two or more hyphens, none of its
    pieces is a year (that is how a releaser types "Artist-Album-2004-
    GRP"), and the files inside are not typed the releaser's way.

    "Marlow Finch_Glass Harbor_CD1" inside it: underlines between fields
    that are the fields of the folder above, and a disc."""
    stems = context.stems if context else ()
    # (A releaser types the files the way it types the folder: "01-band-
    # salt-grp".)
    typed_by_hand = bool(stems) and not any(
        not re.search(r"\s", stem.strip()) and _tight_dashes(stem.strip()) >= 2 for stem in stems
    )
    plain = []
    for folder, name in entries:
        text = name.strip()
        pieces = _TIGHT_DASH.sub("\x00", text).split("\x00")
        if (
            typed_by_hand
            and text.count("_") == 1
            and not re.search(r"\s", text)
            and len(pieces) >= 3
            and not any(_YEAR_TEXT.match(piece.strip("_")) or piece.casefold() in _RELEASE_LABELS for piece in pieces)
        ):
            who, what = (" ".join(_TIGHT_DASH.sub(" ", half).split()) for half in text.split("_"))
            if _LETTER_WORD.search(who) and _LETTER_WORD.search(what):
                name = f"{who} - {what}"
        plain.append((folder, name))
    for place in range(len(plain) - 2, -1, -1):
        folder, name = plain[place]
        above = {_name_key(field) for field in _naming_fields(_folder_fields(plain[place + 1][1])[3])} - {""}
        pieces = [piece.strip() for piece in name.split("_")]
        if len(above) >= 2 and len(pieces) >= 2 and all(pieces) and re.search(r"\s", name):
            said = [piece for piece in pieces if _name_key(piece) in above]
            if len(said) >= 2 and all(_name_key(piece) in above or is_disc_folder(piece) for piece in pieces):
                plain[place] = (folder, " - ".join(pieces))
    return plain


def _each_says_who_plays(context: Optional[FolderContext]) -> bool:
    """Whether a folder's names are those of loose songs: two or more, none
    numbered, each in two fields."""
    stems = context.stems if context else ()
    return len(stems) >= 2 and all(
        not re.match(r"\s*[\(\[#]?\d", stem) and re.search(r"\S\s+[-–—]\s+\S", stem) for stem in stems
    )


def _numbered_from_one(context: Optional[FolderContext]) -> bool:
    """Whether the lowest number the folder's files begin with is one."""
    numbers = [int(match.group(1)) for match in (re.match(r"\D{0,2}(\d{1,3})", stem) for stem in (context.stems if context else ())) if match]
    return bool(numbers) and min(numbers) == 1


# The folders a recording program keeps a song's takes in, inside the
# folder of the project: "Audio Files", "Bounced Files", "Samples/Recorded".
_SESSION_FOLDERS = {
    "audio files", "bounced files", "bounces", "freeze files", "fade files", "session file backups",
    "rendered files", "ableton project info",
}
_SESSION_SAMPLES = {"recorded", "processed", "imported"}


def _without_a_recording_project(entries: list, context: Optional[FolderContext], tree: Optional[FolderTree]) -> list:
    """The folders, without a recording program's project and what is in
    it: the takes and mixes of a song being made are nobody's record, and
    the project is called after the song."""
    keys = [" ".join(name.strip().casefold().split()) for _folder, name in entries]
    # (Only the folder the file is in, or the one above it: a shelf called
    # "Audio Files" with performers on it is a shelf.)
    if keys and keys[0] in _SESSION_FOLDERS:
        return entries[2:]
    for place, key in enumerate(keys[:2]):
        if key in _SESSION_SAMPLES and place + 1 < len(keys) and keys[place + 1] == "samples":
            return entries[place + 3:]
    if entries:
        inside = {" ".join(name.strip().casefold().split()) for name in (context.subfolders if context else ())}
        samples = next((name for name in (context.subfolders if context else ()) if name.strip().casefold() == "samples"), None)
        if inside & _SESSION_FOLDERS or (
            samples is not None
            and tree is not None
            and {name.strip().casefold() for name in tree.folders_in(os.path.join(str(entries[0][0]), samples))} & _SESSION_SAMPLES
        ):
            # A mix lying in the project's own folder.
            return entries[1:]
    return entries


_A_PROGRAMS_STORE = {"files", "cache", "media", "data"}


def _without_the_way_there(entries: list, inside_library: bool) -> list:
    """The folders (nearest the file first), without a person's own folder
    on a computer and all that stands above it: "Users/odo/Music/…",
    "FileHistory/odo/ODO-PC/Data/C/Users/odo/Music/…". The folder is
    taken for a person's when it stands in the system's folder of users
    and holds a folder the system makes for everybody."""
    for place, (_folder, name) in enumerate(entries):
        if _PACKAGE_NAME.match(name.strip()):
            # "Android/data/com.example.player/files/Music/…": the folder a
            # phone gives a program, with the store the program keeps in
            # it, and the way to it.
            below = entries[:place]
            if below and below[-1][1].strip().casefold() in _A_PROGRAMS_STORE:
                below = below[:-1]
            return below
    for place in range(1, len(entries) - 1):
        users = " ".join(entries[place + 1][1].strip().casefold().split())
        if users in _USERS_FOLDERS and _names_nothing(entries[place - 1][1], inside_library):
            return entries[:place]
    return entries


def _unsorted_name(name: str) -> str:
    """ "Finch, Marlow" as it is said: "Marlow Finch"."""
    people = []
    for person in re.split(r"\s+&\s+", name):
        last, _, first = person.partition(",")
        people.append(f"{first.strip()} {last.strip()}".strip())
    return " & ".join(people)


def parse_folders(
    file_path: str,
    base_path: Optional[str] = None,
    context: Optional[FolderContext] = None,
    known_artist=None,
) -> FolderParts:
    """What the folders a file sits in say: artist, album, year and disc.

    Walking up from the file: disc folders give the disc; the first folder
    that names something is the record, and the next one above it that
    names something is the artist. Shelves are stepped over: folders with
    a generic name ("Music", "Albums", "Lossless"), a genre's name, a
    letter their child begins with, a year or a decade. Nothing at or
    above the library root is read.

    The record's folder is cut into fields like a file's name: "Artist -
    Album", "Artist - 2004 - Album", "2004 - Album", "Album (2004) [FLAC]".
    A field that repeats the artist's folder goes; one that is a year is
    the year; what is left is the album. Where a name can be read two ways
    the evidence decides: `known_artist` (what the tags or the file's name
    already gave: a name, or several ways of writing it), what the tagged
    files in the folder say, the artists the
    library has, and how the folders beside it are named.

    A folder straight under the library that holds only files may be a
    record or an artist's loose songs. It is the artist's when something
    says so (it carries the known artist's name, holds album folders, the
    library knows the name, it is filed on a letter shelf, or the folders
    beside it are artists' and its files are not numbered); otherwise it
    stays the record and is offered as `possible_artist`.
    """
    path = Path(file_path)
    folders = list(path.parents)[:-1]  # nearest first, root excluded
    inside_library = False

    if base_path:
        depth = _depth_below(path, base_path)
        if depth is None:
            depth = len(folders)
        else:
            inside_library = True
        folders = folders[:depth]

    entries = [(folder, _folder_name_as_written(folder.name)) for folder in folders if folder.name]
    entries = _without_a_programs_folders(entries)
    entries = _without_the_way_there(entries, inside_library)
    tree = context.tree if context else None
    known = context.known if context else None
    entries = _without_a_recording_project(entries, context, tree)
    entries = _folders_without_a_sites_number(entries, tree)
    entries = _folders_without_copy_marks(entries, tree)
    entries = _typed_with_hyphens_for_spaces(entries, context)

    if any(name.casefold() in ("ipod_control", "ipod control") for _folder, name in entries):
        # A player's own store: folders and names it made up for itself.
        entries = []

    # --- disc folders, nearest the file ---
    disc_number = None
    discs_below = False
    while entries and is_disc_folder(entries[0][1]):
        if _is_a_release_of_its_own(tree, entries[0][0], entries[0][1], discs_below):
            break
        disc_number = disc_number or disc_folder_number(entries[0][1])
        discs_below = True
        entries.pop(0)
    if entries and len(entries) >= 2 and not discs_below and not _names_nothing(entries[1][1], inside_library):
        division = _division_of_the_record_above(tree, entries[0][0], entries[0][1])
        if division:
            # "Glass Harbor/Disco 2": a disc of the record above. "Glass
            # Harbor/Atto II": a part of it, and a disc of its own only
            # where its songs are numbered from one again.
            kind, count = division
            if (
                kind == "disc"
                or (count > 1 and _numbered_from_one(context))
                or (count == 1 and _a_later_part_begins_again(tree, entries[0][0]))
            ):
                disc_number = count
            entries.pop(0)
    if entries and len(entries) >= 2 and disc_number is None and tree is not None:
        # "Glass Harbor/1", "Glass Harbor/2": folders called by nothing but
        # a number from one, a few of them and nothing else beside them, in
        # a folder with a name. The record's discs.
        count = entries[0][1].strip()
        beside = [name.strip() for name in tree.beside(str(entries[0][0]))]
        if (
            re.fullmatch(r"0?[1-9]", count)
            and 2 <= len(beside) <= 6
            and sorted(int(name) for name in beside if re.fullmatch(r"0?[1-9]", name)) == list(range(1, len(beside) + 1))
            and not _names_nothing(entries[1][1], inside_library)
            and not _YEAR_TEXT.match(entries[1][1].strip())
        ):
            disc_number = int(count)
            entries.pop(0)

    # --- the folders that name something, shelves stepped over ---
    named: list[Tuple[Path, str]] = []
    various = False
    year = None
    loose_songs = False      # the file sits on an artist's "Singles" shelf
    filed_by_letter = False  # the nearest naming folder stands on a letter shelf
    loose_shelf = False      # the nearest naming folder stands on a "Non-Album" shelf
    playlist = False         # ... or on a shelf of playlists
    nobody = False           # a folder above says the artist is not known
    top_reached = False      # the folder below was a shelf of the whole collection
    songs_of_a_year = False  # the file sits among the loose songs of a year
    for position, (folder, name) in enumerate(entries):
        if len(named) >= 2:
            break
        if top_reached and not is_various_name(name):
            # "DJ/House/…", "Collection/M/Marlow Finch - Glass Harbor": the
            # folder its shelves stand in is the collection, and nobody.
            break
        lowered = " ".join(name.strip().casefold().split())
        below = named[-1][1] if named else None
        has_above = any(
            not _names_nothing(other, inside_library) and not is_various_name(other)
            for _folder, other in entries[position + 1:]
        )
        if is_various_name(name):
            various = True
            break
        if not named and position == 0 and not discs_below and _YEAR_TEXT.match(lowered) and _each_says_who_plays(context):
            # "Oldies/1962/Marlow Finch - Salt.mp3": the songs of a year,
            # each saying who plays it. A shelf, and what it stands in is
            # the collection.
            year = int(lowered)
            songs_of_a_year = True
            top_reached = True
            continue
        if not named and _DEVICE_COUNTER.match(name.strip()):
            # "H6/FOLDER01/ZOOM0001", "iPod_Control/Music/F00": the folders a
            # device counts its files into. Nothing here or above is a name.
            break
        if named and name == named[-1][1] and len(_folder_fields(name)[3]) >= 2:
            # "Marlow Finch - Glass Harbor/Marlow Finch - Glass Harbor": an
            # archive unpacked into a folder of its own name.
            continue
        if (
            not named
            and lowered in _PARTS_OF_A_RECORD
            and tree is not None
            and tree.holds_songs(str(folder.parent))
        ):
            # "Glass Harbor/Bonus Tracks": more of the record whose songs
            # lie in the folder above.
            continue
        stands_for = placeholder_kind(name)
        if not named and (lowered.strip("[]() ") in _NO_RECORD_NAMES or stands_for in ("album", "title", "any")):
            # "Artist/Unknown Album/Song.mp3". (One with the day it was
            # ripped on it, "Unknown Album (3-14-2009 6-22-41 PM)", stays a
            # record: it is one disc's songs, and that keeps them together.)
            loose_songs = True
            continue
        if stands_for:
            # "Artiste inconnu/Glass Harbor", "[unknown]/Glass Harbor": the
            # folder says that nobody knows. What is under it is a record,
            # and nothing above is its artist.
            nobody = True
            break
        if len(named) == 1 and lowered in _SHELVES_OF_LOOSE_SONGS and not has_above:
            loose_shelf = True
            continue
        if len(named) == 1 and lowered in _PLAYLIST_SHELVES:
            playlist = True
            continue
        if len(lowered.split()) >= 2 and _format_bracket_year(name)[0]:
            # "MP3 320", "FLAC 24-96": the same record in another format.
            continue
        if lowered in _COMPILATION_SHELVES and below:
            various = True
            continue
        if (
            _is_kind_of_music(name)
            and not (known is not None and name in known)
            and tree is not None
            and _kinds_of_music_beside(tree, folder, inside_library)
        ):
            # "Krautrock" beside "Ambient" and "Jazz": the library is
            # filed by kind of music, and this is one of its shelves.
            top_reached = True
            continue
        if lowered in _SHELVES_OF_ARTISTS:
            if len(named) == 1:
                filed_by_letter = True
            top_reached = True
            continue
        if named and lowered in _COLLECTION_ROOTS:
            # "odo/Music/Glass Harbor": the collection begins here.
            break
        if lowered in _GENERIC_FOLDERS or _is_new_folder(lowered) or (not inside_library and lowered in _MOUNT_FOLDERS):
            if not named and lowered in _ARTIST_SHELVES:
                loose_songs = True
            continue
        if _UNDERLINED_WORDS.fullmatch(lowered) and lowered.replace("_", " ") in _GENERIC_FOLDERS:
            continue
        if lowered in _GENERIC_UNLESS_UNDER_AN_ARTIST and (below or not has_above):
            continue
        if (
            _is_tempo_shelf(lowered)
            or _PACKAGE_NAME.match(name.strip())
            or _CATALOGUE_AND_FORMAT.match(lowered)
            or _DISC_ID_FOLDER.match(name.strip())
        ):
            continue
        if (
            (_says_only_what_it_holds(lowered) or _sorted_to_an_end(lowered))
            and (below or not has_above)
            and not (known is not None and name in known)
        ):
            continue
        if below:
            if lowered in _ARTIST_SHELVES and has_above:
                continue
            if _YEAR_TEXT.match(lowered):
                if len(named) == 1:
                    year = year or int(lowered)
                continue
            if _DECADE_SHELF.match(lowered):
                continue
            if _is_index_shelf(name, below):
                if len(named) == 1:
                    filed_by_letter = True
                top_reached = True
                continue
            if _name_key(name) in _GENRE_KEYS and not (known is not None and name in known):
                continue
            if lowered in _RELEASE_KIND_SHELVES and not has_above and not (known is not None and name in known):
                # "ep/Marlow Finch - Glass Harbor": filed by what kind of
                # release it is.
                continue
        named.append((folder, name))

    if len(named) >= 2 and not disc_number:
        # "Glass Harbor (2004)/Glass Harbor - CD1": the record's name again
        # with a disc on it is a disc of the record above. "Glass Harbor
        # (2004)/Marlow Finch - Glass Harbor": a folder that says again
        # what the two above it say is no record of its own.
        inner, _year, inner_disc, inner_fields = _folder_fields(named[0][1])
        outer = _folder_fields(named[1][1])[0]
        position = next(index for index, entry in enumerate(entries) if entry[0] == named[1][0])
        peeled = [named[1]]
        peeled_various = False
        for folder, name in entries[position + 1:]:
            lowered = " ".join(name.strip().casefold().split())
            if is_various_name(name):
                peeled_various = True
                break
            if _names_nothing(name, inside_library) or _name_key(name) in _GENRE_KEYS or _is_index_shelf(name, peeled[0][1]):
                continue
            if _YEAR_TEXT.match(lowered) or _DECADE_SHELF.match(lowered):
                continue
            peeled.append((folder, name))
            break
        above = {_name_key(outer)}
        if len(peeled) > 1:
            above.add(_name_key(_artist_folder_name(peeled[1][1])))
        inner_keys = {_name_key(field) for field in inner_fields if not _YEAR_TEXT.match(field)} - {""}
        same_with_disc = bool(inner_disc) and bool(_name_key(inner)) and _name_key(inner) == _name_key(outer)
        said_again = len(inner_keys) >= 2 and _name_key(outer) in inner_keys and inner_keys <= above
        outer_names = _naming_fields(_folder_fields(named[1][1])[3])
        if not inner_disc and len(outer_names) >= 2 and len(inner_keys) == 1 and inner_keys <= {
            _name_key(field) for field in outer_names
        }:
            # "Marlow Finch - Glass Harbor/Glass Harbor": the folder inside
            # says one of the two names again.
            said_again = True
        if same_with_disc or said_again:
            disc_number = inner_disc
            named = peeled
            various = various or peeled_various

    artist = None
    album = None
    possible_artist = None
    known_keys: set = set()

    if nobody:
        # (Nothing above the placeholder was read, and the one folder
        # below it, if there is one, is the record.)
        named = named[:1]
        loose_songs = False
    if loose_songs and named:
        # "Artist/Singles/Song.mp3".
        return FolderParts(
            artist=named[0][1].strip(), album=None, year=None, disc_number=disc_number, various=various, own_folder=True
        )
    if loose_shelf and len(named) == 1:
        # "Non-Album/Artist/Song.mp3".
        return FolderParts(
            artist=_artist_folder_name(named[0][1]), album=None, year=None, disc_number=disc_number, own_folder=True
        )
    if playlist and len(named) == 1:
        # "Playlists/Sunday Morning/001 - Artist - Song.mp3".
        return FolderParts(artist=None, album=None, year=None, disc_number=disc_number, playlist=True)

    own_folder = False
    if len(named) > 1:
        artist = _artist_folder_name(named[1][1])
        own_folder = True
        if _SORT_NAME.match(artist) and _folders_beside_agree(tree, named[1][0], lambda name: bool(_SORT_NAME.match(name))):
            # "Finch, Marlow" beside "Vale, Ada": a shelf of names written
            # the way they are sorted.
            artist = _unsorted_name(artist)

    if named:
        record_folder, record_name = named[0]
        whole, folder_year, suffix_disc, fields = _folder_fields(record_name)
        disc_number = disc_number or suffix_disc
        year = folder_year or year
        if len(fields) >= 2 and any(placeholder_kind(field) for field in fields):
            # "Unknown Artist - Unknown Album", "Unknown Artist - Glass
            # Harbor": what a ripper writes for what it was not told.
            nobody = nobody or any(placeholder_kind(field) in ("artist", "any") for field in fields)
            fields = tuple(field for field in fields if not placeholder_kind(field))
            if not fields:
                return FolderParts(
                    artist=artist, album=None, year=None, disc_number=disc_number, various=various,
                    own_folder=own_folder and bool(artist),
                )
            whole = " - ".join(fields)

        given = (known_artist,) if isinstance(known_artist, str) else tuple(known_artist or ())
        known_keys = {_name_key(name) for name in given} - {""}
        tag_artists = {_name_key(name) for name in (context.tag_artists if context else ())} - {""}

        def is_known(field: str) -> bool:
            key = _name_key(field)
            return bool(key) and (
                key in known_keys or key in tag_artists or _SEEDED_NAMES.has(key) or (known is not None and known.has(key))
            )

        def beside_agree(test: Callable[[str], bool]) -> bool:
            return _folders_beside_agree(tree, record_folder, test)

        if artist and own_folder and _VOLUME_FOLDER.match((whole or "").strip()) and not is_known(artist):
            # "Ibiza Annual/Volume 3" (a volume that is a record: see
            # `_is_a_release_of_its_own`): the third record of a series,
            # which is what it is called. Whose songs they are, the songs
            # say; if they do not, the series is its artist's name.
            return FolderParts(
                artist=None, album=f"{artist} {whole.strip()}", year=year, disc_number=disc_number,
                various=various or bool(known_keys), series=artist,
            )

        def counted_like_the_rest(field: str) -> bool:
            # "Folge 21 - …" beside "Folge 22 - …": the parts of a series
            # as they are counted, not somebody's name.
            match = _COUNTED_PART.fullmatch(field.strip())
            if not match or tree is None:
                return False
            word = _name_key(match.group(1))
            numbers = set()
            for other in tree.beside(str(record_folder)):
                cut = _naming_fields(_folder_fields(other)[3])
                found = _COUNTED_PART.fullmatch(cut[0].strip()) if len(cut) >= 2 else None
                if found and _name_key(found.group(1)) == word:
                    numbers.add(int(found.group(2)))
            return len(numbers) >= 2

        # A label's number for the record, on its folder: in square
        # brackets in front, or as the first of three names.
        numbered_by_a_label = False
        fronted = _leading_bracket(_plain_marks(record_name.strip()))
        if fronted and fronted[2] == "[" and (_RELEASE_ID.match(fronted[0].strip()) or _CATALOGUE_FIELD.match(fronted[0].strip())):
            numbered_by_a_label = True
        if len([field for field in fields if not _YEAR_TEXT.match(field)]) >= 3 and (
            _CATALOGUE_FIELD.match(fields[0]) and not is_known(fields[0])
        ):
            # "HBR027 - Marlow Finch - Glass Harbor": the number a label
            # files it under.
            fields = tuple(fields[1:])
            numbered_by_a_label = True
        if fields and not is_known(fields[0]):
            def place_field(name: str) -> Optional[str]:
                cut = _folder_fields(name)[3]
                return cut[0] if len(cut) >= 2 and _ORDINAL_FIELD.match(cut[0]) else None

            def place_lead(name: str) -> Optional[str]:
                cut = _folder_fields(name)[3]
                led = _ORDINAL_LEAD.match(cut[0]) if cut else None
                return led.group(1) if led else None

            first = fields[0]
            led = _ORDINAL_LEAD.match(first)
            if len(fields) >= 2 and _ORDINAL_FIELD.match(first) and not _is_version_text(fields[1]):
                # "01 - Glass Harbor", "02 - Low Tide": the order somebody
                # keeps an artist's records in. ("311 - Music" is a band's
                # name: nothing above it, nothing beside it counted so.)
                if (
                    (len(first) >= 2 and first.startswith("0"))
                    or artist
                    or len(fields) >= 3
                    or _numbered_in_a_row(tree, record_folder, place_field)
                ):
                    fields = tuple(fields[1:])
            elif led and not is_known(led.group("rest")) and _numbered_in_a_row(tree, record_folder, place_lead):
                # "03 Marlow Finch - Glass Harbor" beside "04 Ada Vale - Low
                # Tide": the same, with no mark after the number.
                fields = (led.group("rest").strip(),) + tuple(fields[1:])

        if len(fields) == 1 and not artist:
            # One name with no separator a name is cut at. It may still be
            # two: "[Marlow Finch] Glass Harbor", "Marlow Finch-Glass
            # Harbor". Only where something knows one half as an artist, or
            # the folders beside it begin the same way.
            halves = None
            # Ways a name is written that only a known artist's name
            # shows: "Glass Harbor (Marlow Finch)", "Glass Harbor by Marlow
            # Finch", "Marlow Finch 2004 Glass Harbor".
            closing = _trailing_bracket(fields[0])
            worded = _TITLE_BY.match(fields[0])
            dated_inside = _YEAR_BETWEEN_WORDS.match(fields[0])
            if closing and is_known(closing[1]):
                fields = (closing[1].strip(), closing[0].strip())
            elif worded and is_known(worded.group("artist")):
                fields = (worded.group("artist").strip(), worded.group("title").strip())
            elif dated_inside and is_known(dated_inside.group("head")):
                fields = (dated_inside.group("head").strip(), dated_inside.group(2), dated_inside.group("rest").strip())
            bracketed = _leading_bracket(fields[0]) if len(fields) == 1 else None
            unsaid = False
            if bracketed and not _YEAR_TEXT.match(bracketed[0].strip()):
                halves = (bracketed[0].strip(), bracketed[1].strip())
                # "[Marlow Finch] Glass Harbor": with nothing else to say who
                # plays, a name in square brackets in front of a record's is
                # whose it is; a format, a shelf or a number is not a name.
                unsaid = (
                    bracketed[2] != "("
                    and not known_keys
                    and not tag_artists
                    and bool(_LETTER_WORD.search(halves[0]))
                    and not _format_bracket_year(halves[0])[0]
                    and not _RELEASE_ID.match(halves[0])
                    and not _is_genre_label(halves[0])
                    and not _names_nothing(halves[0], inside_library)
                )
            elif len(fields) == 1:
                dash = _LETTER_DASH.search(fields[0]) if len(_LETTER_DASH.findall(fields[0])) == 1 else None
                if dash and re.search(r"\s", fields[0]):
                    halves = (fields[0][: dash.start()].strip(), fields[0][dash.end():].strip())
            if halves and halves[0] and halves[1]:
                head_key = _name_key(halves[0])

                def begins_alike(name: str) -> bool:
                    text = _folder_fields(name)[0]
                    led = _leading_bracket(text)
                    start = led[0] if led else text
                    return _name_key(start[: len(halves[0]) + 2]).startswith(head_key) and _name_key(text) != head_key

                if is_known(halves[0]) or beside_agree(begins_alike) or unsaid:
                    fields = (halves[0], halves[1])

        if len(fields) >= 2 and not artist:
            # "2004 Marlow Finch - Glass Harbor": the year, where the rest of
            # the field is a known artist or the folders beside it are
            # dated the same way.
            dated = _YEAR_PREFIX_BARE.match(fields[0])
            if dated and not is_known(fields[0]):
                rest = dated.group("rest").strip()
                if is_known(rest) or beside_agree(
                    lambda name: bool(_YEAR_PREFIX_BARE.match((_folder_fields(name)[3] or ("",))[0]))
                ):
                    fields = (rest,) + tuple(fields[1:])
                    year = year or int(dated.group(1))

        years = [index for index, field in enumerate(fields) if _YEAR_TEXT.match(field)]
        texts = [index for index in range(len(fields)) if index not in years]
        artist_field = None

        if artist:
            artist_key = _name_key(artist)
            only = fields[texts[0]] if len(texts) == 1 else ""
            if len(only) > len(artist) and _name_key(only[: len(artist)]) == artist_key:
                # The artist's name again, and a mark no name has in it:
                # "Marlow Finch_Glass Harbor", "Marlow Finch 2004 Glass
                # Harbor". ("Marlow Finch II" is a record.)
                after = only[len(artist):]
                marked = re.match(r"^\s*_+\s*(\S.*)$", after)
                dated_after = re.match(r"^\s+((?:19|20)\d{2})\s+(\S.*)$", after)
                said = None
                if marked:
                    said = (artist, marked.group(1).strip())
                elif dated_after:
                    said = (artist, dated_after.group(1), dated_after.group(2).strip())
                if said:
                    fields = tuple(fields[: texts[0]]) + said + tuple(fields[texts[0] + 1:])
                    years = [index for index, field in enumerate(fields) if _YEAR_TEXT.match(field)]
                    texts = [index for index in range(len(fields)) if index not in years]
            if len(fields) >= 2:
                artist_field = next((index for index in texts if _name_key(fields[index]) == artist_key), None)
            if artist_field is None and len(texts) >= 2 and not is_known(artist) and numbered_by_a_label:
                # "Harrow Records/HBR027 - Marlow Finch - Glass Harbor": a
                # record filed under a label's number says itself whose it
                # is, and stands on the label's shelf.
                artist = None
                own_folder = False
            if artist and artist_field is None and len(texts) >= 2 and not is_known(artist):
                vouched = next((index for index in (texts[0], texts[-1]) if is_known(fields[index])), None)
                if vouched is not None:
                    # "From Dave/Marlow Finch - Glass Harbor", and the files
                    # or the library know Marlow Finch: the record's own
                    # folder says whose it is, and the one above is a shelf.
                    artist, artist_field, own_folder = fields[vouched].strip(), vouched, False
            if artist and artist_field is None and len(texts) >= 2 and not is_known(artist) and not counted_like_the_rest(
                fields[texts[0]]
            ):
                # "Rips/Marlow Finch - Glass Harbor" beside "Rips/Ada Vale -
                # Low Tide": the folder above is a shelf of records by
                # different people, not an artist. So it is where the
                # folders beside it hold records named that way.
                def first_of(name: str) -> Optional[str]:
                    named_fields = _naming_fields(_folder_fields(name)[3])
                    return _name_key(named_fields[0]) if len(named_fields) >= 2 else None

                beside = [first_of(name) for name in (tree.beside(str(record_folder)) if tree else ())]
                firsts = [first for first in beside if first]
                if (len(firsts) >= 2 and len(firsts) * 2 >= len(beside) and len(set(firsts)) >= 2) or (
                    inside_library and _level_is_a_shelf(tree, record_folder.parent)
                ):
                    artist = None
                    own_folder = False
        said_various = [index for index in texts if is_various_name(fields[index])]
        if said_various and len(texts) > len(said_various):
            # "VA - Ibiza Annual", "Ibiza Annual - Various Artists".
            various = True
            texts = [index for index in texts if index not in said_various]
            if artist and _name_key(artist) not in known_keys and not own_folder:
                artist = None
        elif not artist and len(texts) >= 2:
            first, last = texts[0], texts[-1]
            if not _names_nothing(fields[first], inside_library):
                evidence_first = is_known(fields[first]) or bool(partners_of(fields[first]) & (known_keys | tag_artists)) or (
                    tree is not None
                    and _folders_beside_agree(
                        tree,
                        record_folder,
                        lambda name: (_folder_fields(name)[3] or ("",))[0].casefold() == fields[first].casefold()
                        and len(_folder_fields(name)[3]) >= 2,
                    )
                )
                evidence_last = is_known(fields[last])
                if not evidence_first and not evidence_last and tree is not None:
                    # "Glass Harbor - Marlow Finch" beside "Low Tide - Marlow
                    # Finch": two records that end in the same name, which
                    # is no name records share. Whose they are.
                    ending = _name_key(fields[last])
                    starts = set()
                    for other in tree.beside(str(record_folder)):
                        cut = _naming_fields(_folder_fields(other)[3])
                        if len(cut) >= 2 and _name_key(cut[-1]) == ending:
                            starts.add(_name_key(cut[0]))
                    evidence_last = (
                        len(starts) >= 2
                        and ending not in _COMMON_RECORD_NAMES
                        and not _is_version_text(fields[last])
                        and not _SOUNDTRACK_FIELD.match(fields[last].strip())
                    )
                files_have_artists = bool(known_keys or tag_artists)
                if evidence_first:
                    artist_field = first
                elif evidence_last:
                    # "Glass Harbor - Marlow Finch".
                    artist_field = last
                elif (
                    not files_have_artists
                    and not various
                    and not _SOUNDTRACK_FIELD.match(fields[last].strip())
                    and not counted_like_the_rest(fields[first])
                ):
                    # Nothing says: "Artist - Album" is how it is written.
                    # (Not on a shelf of records by many people, and not
                    # "Port Aldry - Original Motion Picture Soundtrack":
                    # those are a record's whole name.)
                    artist_field = first
                # else: the files have artists and none is in this name, so
                # the dash is in the record's title.
                if artist_field is not None:
                    artist = fields[artist_field].strip()
        elif not artist and len(texts) == 1 and years and (is_known(fields[texts[0]]) or folder_year):
            # "Taylor Swift - 1989": the number is the record. So it is in
            # "Marlow Finch - 1957 (2003)", where the year is written too.
            artist_field = texts[0]
            artist = fields[artist_field].strip()

        parts = [fields[index] for index in texts if index != artist_field]
        if parts:
            album = " - ".join(parts)
            if years:
                year = year or int(fields[years[0]])
        elif years:
            # Nothing left but a number: that is the record's name.
            album = fields[years[0]]
        else:
            album = whole or None

        if album:
            # "2004 Low Tide Season": the year, when the records beside it
            # are filed that way too, or the tags call it "Low Tide Season".
            bare = _YEAR_PREFIX_BARE.match(album)
            if bare and not year:
                rest = bare.group("rest").strip()
                tag_albums = {_name_key(name) for name in (context.tag_albums if context else ())}
                if _name_key(rest) in tag_albums or _folders_around_agree(
                    tree, record_folder, lambda name: bool(_YEAR_PREFIX_BARE.match(_album_field(name))), base_path, "year-first"
                ):
                    album, year = rest, int(bare.group(1))
            trailing = _YEAR_SUFFIX_BARE.match(album) if not year else None
            if trailing:
                # "Low Tide Season 2004", likewise.
                rest = trailing.group("rest").strip()
                tag_albums = {_name_key(name) for name in (context.tag_albums if context else ())}
                if _name_key(rest) in tag_albums or _folders_around_agree(
                    tree, record_folder, lambda name: bool(_YEAR_SUFFIX_BARE.match(_album_field(name))), base_path, "year-last", 3
                ):
                    album, year = rest, int(trailing.group(2))

        lowered = " ".join((album or "").casefold().strip(_EDGE_MARKS).split())
        if album and is_various_name(album):
            various = True
            album = None
        elif lowered in _GENERIC_FOLDERS or (not inside_library and lowered in _MOUNT_FOLDERS):
            album = None
        elif lowered in _GENERIC_UNLESS_UNDER_AN_ARTIST and not artist:
            album = None
        elif album and not artist and not various and artist_field is None and not nobody:
            # A folder with nothing above it that names an artist: a record,
            # or an artist's own folder.
            def somebody_elses(name: str) -> bool:
                cut = _naming_fields(_folder_fields(name)[3])
                return len(cut) >= 2 and _name_key(album) not in {_name_key(cut[0]), _name_key(cut[-1])}

            inside = [name for name in (context.subfolders if context else ()) if not is_disc_folder(name)]
            holds_albums = any(not somebody_elses(name) for name in inside)
            if _CALLED_A_RECORD.search(album) and not holds_albums:
                # "Pier 1 OST", "Glass Harbor EP": what a record is called
                # and nobody is, whatever its files say again.
                pass
            elif inside and not holds_albums and _name_key(album) not in known_keys and not (known is not None and album in known):
                # "From Dave/Marlow Finch - Glass Harbor" and a loose song
                # beside it: a shelf of other people's records. It is no
                # artist, and no record either.
                album = None
            elif (
                _name_key(album) in known_keys
                or holds_albums
                or (known is not None and album in known)
                or filed_by_letter
                or (_level_holds_artists(tree, record_folder, inside_library) and not _numbered_like_a_record(context))
            ):
                artist, album, year = album, None, None
                own_folder = True
            else:
                possible_artist = album

    return FolderParts(
        artist=artist,
        album=album,
        year=year if album or (songs_of_a_year and not named) else None,
        disc_number=disc_number,
        various=various,
        possible_artist=possible_artist,
        own_folder=own_folder and bool(artist),
    )


def extract_metadata_from_folders(
    file_path: str, base_path: Optional[str] = None
) -> Tuple[Optional[str], Optional[str]]:
    """(artist, album) from the folders a file sits in; see `parse_folders`."""
    parts = parse_folders(file_path, base_path)
    return parts.artist, parts.album
