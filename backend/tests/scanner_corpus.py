"""A music library the way people actually keep one, and what a careful
person would say each file is.

Eleven small libraries, one per habit: tagged well, loose downloads named
"Artist - Title", folders with no tags, multi-disc sets, compilations,
guest credits written every way, half-tagged albums, old tag encodings,
one artist spelled five ways, copies, and files that say nothing at all.

Every song carries the tags to write (`tags`, or None for none) and the
answer (`want`): title, artist, album, album_artist (the artist the album is
filed under, as the API reports it), track, disc, year and cover. `want` is
what a person reading the folder would say, not what the scanner happens to
do: where the scanner cannot know, the song stays in the corpus and counts
against it.

`build(root)` writes the libraries from the blank audio under
tests/fixtures/audio (a fifth of a second each), so the whole corpus is this
file and a few kilobytes of fixtures. `score` compares what a scan produced
with the answers. tests/test_scanner_corpus.py pins the score; the scratch
harness (`measure.py`, outside the repo) prints it per field and per library
for any copy of the backend.
"""

from __future__ import annotations

import hashlib
import shutil
import struct
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from tag_writer import (
    id3_picture,
    id3_text,
    mp4_cover,
    mp4_flag,
    mp4_pair,
    mp4_text,
    write_ape,
    write_asf,
    write_id3,
    write_mp4,
    write_vorbis,
)

FIXTURES = Path(__file__).parent / "fixtures"
BLANKS = FIXTURES / "audio"
COVERS = FIXTURES / "covers"

COVER_FILES = {
    "red": "cover-red.jpg",
    "blue": "cover-blue.jpg",
    "green": "cover-green.jpg",
    "yellow": "cover-yellow.png",
}

FIELDS = ("title", "artist", "album", "album_artist", "track", "disc", "year", "cover")


@dataclass
class Song:
    path: str
    tags: dict | None
    want: dict
    # How the tags are stored when not the container's ordinary way: "v23"
    # (ID3v2.3, UTF-16), "id3v1", "id3v1:cp1251", "latin1" (declared and
    # really Latin-1), "latin1:cp1251" / "latin1:utf-8" / "latin1:gbk" /
    # "latin1:shift_jis" (declared Latin-1, really the other), "apev2",
    # "riff-info".
    style: str = ""
    # Byte-for-byte copy of another song in the same library.
    copy_of: str | None = None


@dataclass
class Library:
    name: str
    about: str
    songs: list[Song]
    # Picture files beside the music: path -> cover name.
    pictures: dict[str, str] = field(default_factory=dict)


def _want(title, artist, album=None, track=None, disc=None, year=None, cover=None, album_artist=None, credits=None, present=True):
    return {
        "title": title,
        "artist": artist,
        "album": album,
        # An album with no artist of its own is filed under the track's.
        "album_artist": album_artist if album_artist is not None else artist,
        "track": track,
        "disc": disc,
        "year": year,
        "cover": cover,
        "credits": credits,
        "present": present,
    }


def S(path, tags, style="", copy_of=None, **want) -> Song:
    return Song(path=path, tags=tags, want=_want(**want), style=style, copy_of=copy_of)


def T(title=None, artist=None, album=None, albumartist=None, track=None, disc=None, date=None, genre=None, compilation=False, cover=None, raw=None):
    tags = {
        "title": title,
        "artist": artist,
        "album": album,
        "albumartist": albumartist,
        "track": track,
        "disc": disc,
        "date": date,
        "genre": genre,
        "compilation": compilation,
        "cover": cover,
        "raw": raw or {},
    }
    return tags


# --- 1. Tagged well: every container, everything in the tags ------------------

_WALL = dict(artist="Pink Floyd", album="The Wall", albumartist="Pink Floyd", date="1979-11-30", genre="Progressive Rock", cover="red")
_WALL_WANT = dict(artist="Pink Floyd", album="The Wall", year=1979, cover="red")

TIDY = Library(
    "tidy",
    "Tagged well, in every container: must come out exactly as it does today.",
    [
        S("Pink Floyd/The Wall (1979)/CD1/01 - In the Flesh.flac", T("In the Flesh?", track="1/13", disc="1/2", **_WALL), title="In the Flesh?", track=1, disc=1, **_WALL_WANT),
        S("Pink Floyd/The Wall (1979)/CD1/02 - The Thin Ice.flac", T("The Thin Ice", track="2/13", disc="1/2", **_WALL), title="The Thin Ice", track=2, disc=1, **_WALL_WANT),
        S("Pink Floyd/The Wall (1979)/CD2/01 - Hey You.flac", T("Hey You", track="1/13", disc="2/2", **_WALL), title="Hey You", track=1, disc=2, **_WALL_WANT),
        S("Pink Floyd/The Wall (1979)/CD2/02 - Is There Anybody Out There.flac", T("Is There Anybody Out There?", track="2/13", disc="2/2", **_WALL), title="Is There Anybody Out There?", track=2, disc=2, **_WALL_WANT),
        S("Daft Punk/Discovery/01 One More Time.m4a", T("One More Time", "Daft Punk", "Discovery", "Daft Punk", track="1/14", disc="1/1", date="2001-03-12T08:00:00Z", genre="Electronic", cover="blue"), title="One More Time", artist="Daft Punk", album="Discovery", track=1, disc=1, year=2001, cover="blue"),
        S("Daft Punk/Discovery/02 Aerodynamic.m4a", T("Aerodynamic", "Daft Punk", "Discovery", "Daft Punk", track="2/14", disc="1/1", date="2001-03-12T08:00:00Z", genre="Electronic", cover="blue"), title="Aerodynamic", artist="Daft Punk", album="Discovery", track=2, disc=1, year=2001, cover="blue"),
        S("Nirvana/Nevermind/Nirvana - Nevermind - 01 - Smells Like Teen Spirit.mp3", T("Smells Like Teen Spirit", "Nirvana", "Nevermind", "Nirvana", track="1", date="1991", genre="Grunge"), style="v23", title="Smells Like Teen Spirit", artist="Nirvana", album="Nevermind", track=1, year=1991, cover="green"),
        S("Nirvana/Nevermind/Nirvana - Nevermind - 02 - In Bloom.mp3", T("In Bloom", "Nirvana", "Nevermind", "Nirvana", track="2", date="1991", genre="Grunge"), style="v23", title="In Bloom", artist="Nirvana", album="Nevermind", track=2, year=1991, cover="green"),
        S("Portishead/Dummy/01 - Mysterons.ogg", T("Mysterons", "Portishead", "Dummy", "Portishead", track="1", date="1994", genre="Trip Hop", cover="yellow"), title="Mysterons", artist="Portishead", album="Dummy", track=1, year=1994, cover="yellow"),
        S("Portishead/Dummy/02 - Sour Times.opus", T("Sour Times", "Portishead", "Dummy", "Portishead", track="2", date="1994", genre="Trip Hop", cover="yellow"), title="Sour Times", artist="Portishead", album="Dummy", track=2, year=1994, cover="yellow"),
        S("Miles Davis/Kind of Blue/01 So What.wav", T("So What", "Miles Davis", "Kind of Blue", "Miles Davis", track="1/5", date="1959", genre="Jazz", cover="blue"), title="So What", artist="Miles Davis", album="Kind of Blue", track=1, year=1959, cover="blue"),
        S("Miles Davis/Kind of Blue/02 Freddie Freeloader.aiff", T("Freddie Freeloader", "Miles Davis", "Kind of Blue", "Miles Davis", track="2/5", date="1959", genre="Jazz", cover="blue"), title="Freddie Freeloader", artist="Miles Davis", album="Kind of Blue", track=2, year=1959, cover="blue"),
        S("Norah Jones/Come Away with Me/01 Don't Know Why.wma", T("Don't Know Why", "Norah Jones", "Come Away with Me", "Norah Jones", track="1", date="2002", genre="Jazz", cover="yellow"), title="Don't Know Why", artist="Norah Jones", album="Come Away with Me", track=1, year=2002, cover="yellow"),
        S("Norah Jones/Come Away with Me/02 Seven Years.wma", T("Seven Years", "Norah Jones", "Come Away with Me", "Norah Jones", track="2", date="2002", genre="Jazz", cover="yellow"), title="Seven Years", artist="Norah Jones", album="Come Away with Me", track=2, year=2002, cover="yellow"),
        S("Various Artists/Pulp Fiction (1994)/01 - Misirlou.mp3", T("Misirlou", "Dick Dale", "Pulp Fiction", "Various Artists", track="1", date="1994", genre="Soundtrack", cover="red"), title="Misirlou", artist="Dick Dale", album="Pulp Fiction", album_artist="Various Artists", track=1, year=1994, cover="red"),
        S("Various Artists/Pulp Fiction (1994)/02 - Jungle Boogie.mp3", T("Jungle Boogie", "Kool & The Gang", "Pulp Fiction", "Various Artists", track="2", date="1994", genre="Soundtrack", cover="red"), title="Jungle Boogie", artist="Kool & The Gang", album="Pulp Fiction", album_artist="Various Artists", track=2, year=1994, cover="red"),
        S("Ariana Grande/My Everything/02 Problem.mp3", T("Problem (feat. Iggy Azalea)", "Ariana Grande feat. Iggy Azalea", "My Everything", "Ariana Grande", track="2", date="2014-08-25"), title="Problem", artist="Ariana Grande", album="My Everything", track=2, year=2014, credits=["Ariana Grande", "Iggy Azalea"]),
        S("Kodak Black/Kodak The Blessing (2026)/Kodak Black - Kodak The Blessing - 15 - Idols Turn Into Rivals.flac", T("Idols Turn Into Rivals", "Kodak Black", "Kodak The Blessing", "Kodak Black", track="15", date="2026"), title="Idols Turn Into Rivals", artist="Kodak Black", album="Kodak The Blessing", track=15, year=2026),
        S("Earth, Wind & Fire/Greatest Hits/01 September.mp3", T("September", "Earth, Wind & Fire", "Greatest Hits", "Earth, Wind & Fire", track="1", date="1998"), title="September", artist="Earth, Wind & Fire", album="Greatest Hits", track=1, year=1998),
    ],
    pictures={"Nirvana/Nevermind/cover.jpg": "green"},
)

# --- 2. Loose downloads: one flat folder, the name is most of what there is ---

LOOSE = Library(
    "loose",
    "One flat folder of downloads and converted videos, mostly untagged.",
    [
        S("Queen - Bohemian Rhapsody.mp3", None, title="Bohemian Rhapsody", artist="Queen"),
        S("Queen - Bohemian Rhapsody (1).mp3", None, copy_of="Queen - Bohemian Rhapsody.mp3", title="Bohemian Rhapsody", artist="Queen", present=False),
        S("Daft Punk - Get Lucky (Official Audio).mp3", None, title="Get Lucky", artist="Daft Punk"),
        S("The Weeknd - Blinding Lights (Official Video) [4NRXx6U8ABQ].mp3", None, title="Blinding Lights", artist="The Weeknd"),
        S("Dua Lipa - Levitating (Lyrics).m4a", None, title="Levitating", artist="Dua Lipa"),
        S("eminem_-_lose_yourself.mp3", None, title="Lose Yourself", artist="Eminem"),
        S("01 - Queen - Don't Stop Me Now.mp3", None, title="Don't Stop Me Now", artist="Queen", track=1),
        S("Fleetwood Mac - Dreams (2004 Remaster).flac", None, title="Dreams (2004 Remaster)", artist="Fleetwood Mac"),
        S("Coldplay - Viva la Vida [320kbps].mp3", None, title="Viva la Vida", artist="Coldplay"),
        S("Kendrick Lamar - HUMBLE. (www.example.com).mp3", None, title="HUMBLE.", artist="Kendrick Lamar"),
        S("Bob Marley & The Wailers - Three Little Birds.mp3", None, title="Three Little Birds", artist="Bob Marley & The Wailers"),
        S("Calvin Harris feat. Rihanna - This Is What You Came For.mp3", None, title="This Is What You Came For", artist="Calvin Harris", credits=["Calvin Harris", "Rihanna"]),
        S("Drake - One Dance (feat. Wizkid & Kyla).mp3", None, title="One Dance", artist="Drake", credits=["Drake", "Wizkid", "Kyla"]),
        S("Adele-Hello.mp3", None, title="Hello", artist="Adele"),
        S("Shape of You.mp3", T("Shape of You", "Ed Sheeran"), title="Shape of You", artist="Ed Sheeran"),
        S("ed sheeran perfect.mp3", T("Ed Sheeran - Perfect"), title="Perfect", artist="Ed Sheeran"),
        S("The Weeknd - Save Your Tears (Official Music Video).mp3", T("The Weeknd - Save Your Tears (Official Music Video)", "TheWeekndVEVO"), title="Save Your Tears", artist="The Weeknd"),
        S("Tones And I - Dance Monkey.mp3", T("Dance Monkey", "Tones And I - Topic", "Dance Monkey"), title="Dance Monkey", artist="Tones And I", album="Dance Monkey"),
        S("AUD-20210314-WA0007.mp3", None, title="AUD-20210314-WA0007", artist=None),
        S("07 Karma Police.mp3", None, title="Karma Police", artist=None, track=7),
        S("Arctic Monkeys - AM - 02 - R U Mine.mp3", None, title="R U Mine", artist="Arctic Monkeys", album="AM", track=2),
        S("Billie Eilish - bad guy.opus", None, title="bad guy", artist="Billie Eilish"),
        S("Lady Gaga, Bradley Cooper - Shallow.mp3", None, title="Shallow", artist="Lady Gaga", credits=["Lady Gaga", "Bradley Cooper"]),
        S("Guns N' Roses - Sweet Child O' Mine.mp3", None, title="Sweet Child O' Mine", artist="Guns N' Roses"),
        S("AC_DC - Back In Black.mp3", None, title="Back In Black", artist="AC/DC"),
        S("Queen & David Bowie - Under Pressure.mp3", None, title="Under Pressure", artist="Queen", credits=["Queen", "David Bowie"]),
        S("Journey - Don't Stop Believin' (Audio).wav", None, title="Don't Stop Believin'", artist="Journey"),
        S("a-ha - Take On Me (Official Video) [4K].mp3", None, title="Take On Me", artist="a-ha"),
        S("Toto - Africa (HQ).mp3", None, title="Africa", artist="Toto"),
        S("Oasis - Wonderwall (Live at Knebworth).mp3", None, title="Wonderwall (Live at Knebworth)", artist="Oasis"),
    ],
)

# --- 3. Folders, no tags: the structure is the only source ------------------

_NFD = lambda text: unicodedata.normalize("NFD", text)  # noqa: E731

FOLDERS = Library(
    "folders",
    "Artist and album folders in the layouts people use, files with no tags.",
    [
        S("Radiohead/OK Computer/01 Airbag.mp3", None, title="Airbag", artist="Radiohead", album="OK Computer", track=1, cover="red"),
        S("Radiohead/OK Computer/02 Paranoid Android.mp3", None, title="Paranoid Android", artist="Radiohead", album="OK Computer", track=2, cover="red"),
        S("Radiohead/In Rainbows (2007)/01. 15 Step.mp3", None, title="15 Step", artist="Radiohead", album="In Rainbows", track=1, year=2007),
        S("Radiohead/In Rainbows (2007)/02. Bodysnatchers.mp3", None, title="Bodysnatchers", artist="Radiohead", album="In Rainbows", track=2, year=2007),
        S("Arctic Monkeys - AM (2013)/01 - Do I Wanna Know.mp3", None, title="Do I Wanna Know", artist="Arctic Monkeys", album="AM", track=1, year=2013, cover="blue"),
        S("Arctic Monkeys - AM (2013)/02 - R U Mine.mp3", None, title="R U Mine", artist="Arctic Monkeys", album="AM", track=2, year=2013, cover="blue"),
        S("Metallica/1991 - Metallica/01 - Enter Sandman.mp3", None, title="Enter Sandman", artist="Metallica", album="Metallica", track=1, year=1991, cover="yellow"),
        S("Metallica/[1986] Master of Puppets/02 - Master of Puppets.mp3", None, title="Master of Puppets", artist="Metallica", album="Master of Puppets", track=2, year=1986),
        S("Music/Rock/Led Zeppelin/Led Zeppelin IV/04 Stairway to Heaven.flac", None, title="Stairway to Heaven", artist="Led Zeppelin", album="Led Zeppelin IV", track=4),
        S("Beatles, The/Revolver/01 Taxman.mp3", None, title="Taxman", artist="The Beatles", album="Revolver", track=1),
        S("Taylor Swift/1989/01 Welcome to New York.mp3", None, title="Welcome to New York", artist="Taylor Swift", album="1989", track=1),
        S("Adele/21/01 Rolling in the Deep.mp3", None, title="Rolling in the Deep", artist="Adele", album="21", track=1, cover="blue"),
        S("Dr. Dre/2001/02 - The Watcher.mp3", None, title="The Watcher", artist="Dr. Dre", album="2001", track=2),
        S("Blink-182/Enema of the State/01-dumpweed.mp3", None, title="Dumpweed", artist="Blink-182", album="Enema of the State", track=1),
        S("Unknown Artist/Unknown Album/Track 01.mp3", None, title="Track 01", artist=None, album=None, track=1),
        S("Bob Dylan/Highway 61 Revisited/Bob Dylan - Like a Rolling Stone.mp3", None, title="Like a Rolling Stone", artist="Bob Dylan", album="Highway 61 Revisited"),
        S("Kanye West/Graduation [2007] [FLAC]/03 - Stronger.flac", None, title="Stronger", artist="Kanye West", album="Graduation", track=3, year=2007, cover="green"),
        S("David Bowie/David Bowie - 1972 - The Rise and Fall of Ziggy Stardust/05 Starman.mp3", None, title="Starman", artist="David Bowie", album="The Rise and Fall of Ziggy Stardust", track=5, year=1972),
        S("Johnny Cash - At Folsom Prison/01 Folsom Prison Blues.mp3", None, title="Folsom Prison Blues", artist="Johnny Cash", album="At Folsom Prison", track=1),
        S(_NFD("Sigur Rós/Ágætis byrjun/03 - Starálfur.mp3"), None, title="Starálfur", artist="Sigur Rós", album="Ágætis byrjun", track=3),
        S("Queen/Queen - Under Pressure.mp3", None, title="Under Pressure", artist="Queen", album=None),
        S("The Cure/Disintegration (Deluxe Edition)/(02) Pictures of You.mp3", None, title="Pictures of You", artist="The Cure", album="Disintegration (Deluxe Edition)", track=2),
        S("Nas/Illmatic/[05] Life's a Bitch.mp3", None, title="Life's a Bitch", artist="Nas", album="Illmatic", track=5),
        S("Fleetwood Mac/Rumours/Fleetwood Mac - Rumours - 02 - Dreams.mp3", None, title="Dreams", artist="Fleetwood Mac", album="Rumours", track=2),
        S("Massive Attack/Mezzanine/03_teardrop.mp3", None, title="Teardrop", artist="Massive Attack", album="Mezzanine", track=3),
        S("2Pac/All Eyez on Me/04 - 2 of Amerikaz Most Wanted.mp3", None, title="2 of Amerikaz Most Wanted", artist="2Pac", album="All Eyez on Me", track=4),
        # A record called what a library's top folder is usually called.
        S("Madonna/Music/01 Music.mp3", None, title="Music", artist="Madonna", album="Music", track=1),
    ],
    pictures={
        "Radiohead/OK Computer/folder.jpg": "red",
        "Arctic Monkeys - AM (2013)/cover.jpg": "blue",
        "Metallica/1991 - Metallica/front.png": "yellow",
        "Kanye West/Graduation [2007] [FLAC]/Folder.jpg": "green",
        "Adele/21/AlbumArt_{B5020207-474E-4720-0000-000000000000}_Large.jpg": "blue",
    },
)

# --- 4. Multi-disc sets -----------------------------------------------------

_MELLON = dict(artist="The Smashing Pumpkins", album="Mellon Collie and the Infinite Sadness")

DISCS = Library(
    "discs",
    "Sets of two and three discs: disc folders, disc in the album name, 101/201 numbering.",
    [
        # Tagged, but the disc is only in the folder.
        S("The Smashing Pumpkins/Mellon Collie and the Infinite Sadness/CD1/01 - Mellon Collie and the Infinite Sadness.mp3", T("Mellon Collie and the Infinite Sadness", track="1", **_MELLON), title="Mellon Collie and the Infinite Sadness", track=1, disc=1, **_MELLON),
        S("The Smashing Pumpkins/Mellon Collie and the Infinite Sadness/CD1/02 - Tonight, Tonight.mp3", T("Tonight, Tonight", track="2", **_MELLON), title="Tonight, Tonight", track=2, disc=1, **_MELLON),
        S("The Smashing Pumpkins/Mellon Collie and the Infinite Sadness/CD2/01 - Where Boys Fear to Tread.mp3", T("Where Boys Fear to Tread", track="1", **_MELLON), title="Where Boys Fear to Tread", track=1, disc=2, **_MELLON),
        S("The Smashing Pumpkins/Mellon Collie and the Infinite Sadness/CD2/02 - Bodies.mp3", T("Bodies", track="2", **_MELLON), title="Bodies", track=2, disc=2, **_MELLON),
        # Untagged, disc folders.
        S("The Beatles/The Beatles (White Album)/Disc 1/01 Back in the U.S.S.R..mp3", None, title="Back in the U.S.S.R.", artist="The Beatles", album="The Beatles (White Album)", track=1, disc=1),
        S("The Beatles/The Beatles (White Album)/Disc 2/01 Birthday.mp3", None, title="Birthday", artist="The Beatles", album="The Beatles (White Album)", track=1, disc=2),
        # The disc written into the album tag, the way older taggers did.
        S("Queen/Live Killers/d1-01.mp3", T("We Will Rock You", "Queen", "Live Killers (Disc 1)", track="1"), title="We Will Rock You", artist="Queen", album="Live Killers", track=1, disc=1),
        S("Queen/Live Killers/d2-01.mp3", T("Don't Stop Me Now", "Queen", "Live Killers (Disc 2)", track="1"), title="Don't Stop Me Now", artist="Queen", album="Live Killers", track=1, disc=2),
        S("Led Zeppelin/Physical Graffiti/a.mp3", T("Custard Pie", "Led Zeppelin", "Physical Graffiti [CD 1]", track="1", disc="1"), title="Custard Pie", artist="Led Zeppelin", album="Physical Graffiti", track=1, disc=1),
        S("Led Zeppelin/Physical Graffiti/b.mp3", T("In the Light", "Led Zeppelin", "Physical Graffiti [CD 2]", track="1", disc="2"), title="In the Light", artist="Led Zeppelin", album="Physical Graffiti", track=1, disc=2),
        # 101, 102, 201: the first digit is the disc.
        S("Bruce Springsteen/Live 1975-85/101 - Thunder Road.mp3", None, title="Thunder Road", artist="Bruce Springsteen", album="Live 1975-85", track=1, disc=1),
        S("Bruce Springsteen/Live 1975-85/102 - Adam Raised a Cain.mp3", None, title="Adam Raised a Cain", artist="Bruce Springsteen", album="Live 1975-85", track=2, disc=1),
        S("Bruce Springsteen/Live 1975-85/201 - Hungry Heart.mp3", None, title="Hungry Heart", artist="Bruce Springsteen", album="Live 1975-85", track=1, disc=2),
        S("Bruce Springsteen/Live 1975-85/301 - Born in the U.S.A..mp3", None, title="Born in the U.S.A.", artist="Bruce Springsteen", album="Live 1975-85", track=1, disc=3),
        # 1-01, 2-01.
        S("Wu-Tang Clan/Wu-Tang Forever/1-01 Wu-Revolution.mp3", None, title="Wu-Revolution", artist="Wu-Tang Clan", album="Wu-Tang Forever", track=1, disc=1),
        S("Wu-Tang Clan/Wu-Tang Forever/2-01 Intro.mp3", None, title="Intro", artist="Wu-Tang Clan", album="Wu-Tang Forever", track=1, disc=2),
        # A disc folder with a name of its own.
        S("Led Zeppelin/How the West Was Won/Disc 1 - LA Forum/01 LA Drone.mp3", None, title="LA Drone", artist="Led Zeppelin", album="How the West Was Won", track=1, disc=1),
        S("Led Zeppelin/How the West Was Won/Disc 2 - Long Beach Arena/01 Dazed and Confused.mp3", None, title="Dazed and Confused", artist="Led Zeppelin", album="How the West Was Won", track=1, disc=2),
        # One folder per disc, the disc at the end of the folder's name.
        S("Michael Jackson/HIStory CD1/01 Billie Jean.mp3", None, title="Billie Jean", artist="Michael Jackson", album="HIStory", track=1, disc=1),
        S("Michael Jackson/HIStory CD2/01 Scream.mp3", None, title="Scream", artist="Michael Jackson", album="HIStory", track=1, disc=2),
        S("Garth Brooks/Double Live (Disc 1)/01 Callin' Baton Rouge.mp3", None, title="Callin' Baton Rouge", artist="Garth Brooks", album="Double Live", track=1, disc=1),
        S("Garth Brooks/Double Live (Disc 2)/01 The Thunder Rolls.mp3", None, title="The Thunder Rolls", artist="Garth Brooks", album="Double Live", track=1, disc=2),
    ],
)

# --- 5. Compilations and soundtracks ---------------------------------------

_NOW = dict(album="Now That's What I Call Music 50", album_artist="Various Artists")
_GOTG = "Guardians of the Galaxy: Awesome Mix Vol. 1"
_INTER = dict(album="Interstellar", date="2014")

COMPILATIONS = Library(
    "compilations",
    "Records with many performers: tagged with and without an album artist, and not tagged at all.",
    [
        # Untagged, "NN - Artist - Title" under a Various Artists folder.
        S("Various Artists/Now That's What I Call Music 50/01 - Kylie Minogue - Can't Get You Out of My Head.mp3", None, title="Can't Get You Out of My Head", artist="Kylie Minogue", track=1, **_NOW),
        S("Various Artists/Now That's What I Call Music 50/02 - Daniel Bedingfield - Gotta Get Thru This.mp3", None, title="Gotta Get Thru This", artist="Daniel Bedingfield", track=2, **_NOW),
        S("Various Artists/Now That's What I Call Music 50/03 - Shakira - Whenever, Wherever.mp3", None, title="Whenever, Wherever", artist="Shakira", track=3, **_NOW),
        S("Various Artists/Now That's What I Call Music 50/04 - Gorillaz - Clint Eastwood.mp3", None, title="Clint Eastwood", artist="Gorillaz", track=4, **_NOW),
        # Tagged per track, no album artist anywhere: one record, not five.
        S("Compilations/Awesome Mix Vol. 1/01 Hooked on a Feeling.mp3", T("Hooked on a Feeling", "Blue Swede", _GOTG, track="1", date="2014"), title="Hooked on a Feeling", artist="Blue Swede", album=_GOTG, album_artist="Various Artists", track=1, year=2014),
        S("Compilations/Awesome Mix Vol. 1/02 Go All the Way.mp3", T("Go All the Way", "Raspberries", _GOTG, track="2", date="2014"), title="Go All the Way", artist="Raspberries", album=_GOTG, album_artist="Various Artists", track=2, year=2014),
        S("Compilations/Awesome Mix Vol. 1/03 Spirit in the Sky.mp3", T("Spirit in the Sky", "Norman Greenbaum", _GOTG, track="3", date="2014"), title="Spirit in the Sky", artist="Norman Greenbaum", album=_GOTG, album_artist="Various Artists", track=3, year=2014),
        S("Compilations/Awesome Mix Vol. 1/04 Moonage Daydream.mp3", T("Moonage Daydream", "David Bowie", _GOTG, track="4", date="2014"), title="Moonage Daydream", artist="David Bowie", album=_GOTG, album_artist="Various Artists", track=4, year=2014),
        S("Compilations/Awesome Mix Vol. 1/05 Fooled Around and Fell in Love.mp3", T("Fooled Around and Fell in Love", "Elvin Bishop", _GOTG, track="5", date="2014"), title="Fooled Around and Fell in Love", artist="Elvin Bishop", album=_GOTG, album_artist="Various Artists", track=5, year=2014),
        # The compilation flag iTunes sets, and nothing else.
        S("Compilations/Garden State/01 Don't Panic.m4a", T("Don't Panic", "Coldplay", "Garden State", track="1", compilation=True), title="Don't Panic", artist="Coldplay", album="Garden State", album_artist="Various Artists", track=1),
        S("Compilations/Garden State/02 Caring Is Creepy.m4a", T("Caring Is Creepy", "The Shins", "Garden State", track="2", compilation=True), title="Caring Is Creepy", artist="The Shins", album="Garden State", album_artist="Various Artists", track=2),
        S("Compilations/Garden State/03 In the Waiting Line.mp3", T("In the Waiting Line", "Zero 7", "Garden State", track="3", compilation=True), title="In the Waiting Line", artist="Zero 7", album="Garden State", album_artist="Various Artists", track=3),
        # A score: one composer on nearly every track, one guest, no album artist.
        S("Soundtracks/Interstellar/01 Dreaming of the Crash.flac", T("Dreaming of the Crash", "Hans Zimmer", track="1", **_INTER), title="Dreaming of the Crash", artist="Hans Zimmer", album="Interstellar", track=1, year=2014),
        S("Soundtracks/Interstellar/02 Cornfield Chase.flac", T("Cornfield Chase", "Hans Zimmer", track="2", **_INTER), title="Cornfield Chase", artist="Hans Zimmer", album="Interstellar", track=2, year=2014),
        S("Soundtracks/Interstellar/03 Dust.flac", T("Dust", "Hans Zimmer", track="3", **_INTER), title="Dust", artist="Hans Zimmer", album="Interstellar", track=3, year=2014),
        S("Soundtracks/Interstellar/04 Day One.flac", T("Day One", "Hans Zimmer", track="4", **_INTER), title="Day One", artist="Hans Zimmer", album="Interstellar", track=4, year=2014),
        S("Soundtracks/Interstellar/05 Stay.flac", T("Stay", "Hans Zimmer", track="5", **_INTER), title="Stay", artist="Hans Zimmer", album="Interstellar", track=5, year=2014),
        S("Soundtracks/Interstellar/06 Do Not Go Gentle.flac", T("Do Not Go Gentle Into That Good Night", "John Lithgow", track="6", **_INTER), title="Do Not Go Gentle Into That Good Night", artist="John Lithgow", album="Interstellar", album_artist="Hans Zimmer", track=6, year=2014),
        # The album artist spelled the short ways.
        S("VA - Ibiza Annual 2004/01.mp3", T("Call on Me", "Eric Prydz", "Ibiza Annual 2004", "VA", track="1"), title="Call on Me", artist="Eric Prydz", album="Ibiza Annual 2004", album_artist="Various Artists", track=1),
        S("VA - Ibiza Annual 2004/02.mp3", T("Flashdance", "Deep Dish", "Ibiza Annual 2004", "Various", track="2"), title="Flashdance", artist="Deep Dish", album="Ibiza Annual 2004", album_artist="Various Artists", track=2),
        S("VA - Ibiza Annual 2004/03.mp3", T("Put 'Em High", "Stonebridge", "Ibiza Annual 2004", "various artists", track="3"), title="Put 'Em High", artist="Stonebridge", album="Ibiza Annual 2004", album_artist="Various Artists", track=3),
        # A backing band is part of the act's name.
        S("Various Artists/Surf Classics/01.mp3", T("Misirlou", "Dick Dale & His Del-Tones", "Surf Classics", "Various Artists", track="1"), title="Misirlou", artist="Dick Dale & His Del-Tones", album="Surf Classics", album_artist="Various Artists", track=1, credits=["Dick Dale & His Del-Tones"]),
        # Guards: two artists' records of one title stay two, in separate
        # folders and thrown together in one.
        S("Queen/Greatest Hits/01 Bohemian Rhapsody.mp3", T("Bohemian Rhapsody", "Queen", "Greatest Hits", track="1"), title="Bohemian Rhapsody", artist="Queen", album="Greatest Hits", track=1),
        S("Queen/Greatest Hits/02 Another One Bites the Dust.mp3", T("Another One Bites the Dust", "Queen", "Greatest Hits", track="2"), title="Another One Bites the Dust", artist="Queen", album="Greatest Hits", track=2),
        S("ABBA/Greatest Hits/01 SOS.mp3", T("SOS", "ABBA", "Greatest Hits", track="1"), title="SOS", artist="ABBA", album="Greatest Hits", track=1),
        S("ABBA/Greatest Hits/02 Waterloo.mp3", T("Waterloo", "ABBA", "Greatest Hits", track="2"), title="Waterloo", artist="ABBA", album="Greatest Hits", track=2),
        S("Mixed/Eagles - Hotel California.mp3", T("Hotel California", "Eagles", "Their Greatest Hits", track="1"), title="Hotel California", artist="Eagles", album="Their Greatest Hits", track=1),
        S("Mixed/Eagles - Take It Easy.mp3", T("Take It Easy", "Eagles", "Their Greatest Hits", track="2"), title="Take It Easy", artist="Eagles", album="Their Greatest Hits", track=2),
        S("Mixed/Eagles - Desperado.mp3", T("Desperado", "Eagles", "Their Greatest Hits", track="3"), title="Desperado", artist="Eagles", album="Their Greatest Hits", track=3),
        S("Mixed/Bee Gees - Stayin' Alive.mp3", T("Stayin' Alive", "Bee Gees", "Their Greatest Hits", track="1"), title="Stayin' Alive", artist="Bee Gees", album="Their Greatest Hits", track=1),
        S("Mixed/Bee Gees - Night Fever.mp3", T("Night Fever", "Bee Gees", "Their Greatest Hits", track="2"), title="Night Fever", artist="Bee Gees", album="Their Greatest Hits", track=2),
        S("Mixed/Bee Gees - Jive Talkin'.mp3", T("Jive Talkin'", "Bee Gees", "Their Greatest Hits", track="3"), title="Jive Talkin'", artist="Bee Gees", album="Their Greatest Hits", track=3),
        # Three artists' singles off three records of one title, in one
        # folder: three records, not a compilation.
        S("Hits/Tom Petty - Free Fallin'.mp3", T("Free Fallin'", "Tom Petty", "Greatest Hits", track="1"), title="Free Fallin'", artist="Tom Petty", album="Greatest Hits", track=1),
        S("Hits/Journey - Only the Young.mp3", T("Only the Young", "Journey", "Greatest Hits", track="1"), title="Only the Young", artist="Journey", album="Greatest Hits", track=1),
        S("Hits/Foreigner - Feels Like the First Time.mp3", T("Feels Like the First Time", "Foreigner", "Greatest Hits", track="1"), title="Feels Like the First Time", artist="Foreigner", album="Greatest Hits", track=1),
    ],
)

# --- 6. Guest credits and names with separators ----------------------------


def _credit(index, artist, title, credits, want_title=None, albumartist=None, ext="mp3"):
    return S(
        # Not "01.mp3": a bare number is a position, and these have none.
        f"credit {index:02d}.{ext}",
        T(title, artist, albumartist=albumartist),
        title=want_title or title,
        artist=credits[0] if credits else None,
        credits=credits,
    )


CREDITS = Library(
    "credits",
    "Guests written every way, and acts whose names contain an ampersand or a comma.",
    [
        _credit(1, "Jay-Z feat. Alicia Keys", "Empire State of Mind", ["Jay-Z", "Alicia Keys"]),
        _credit(2, "Jay-Z ft. Rihanna & Kanye West", "Run This Town", ["Jay-Z", "Rihanna", "Kanye West"]),
        _credit(3, "Eminem Feat Dido", "Stan", ["Eminem", "Dido"]),
        _credit(4, "Eminem featuring Rihanna", "Love the Way You Lie", ["Eminem", "Rihanna"]),
        _credit(5, "Timbaland (feat. OneRepublic)", "Apologize", ["Timbaland", "OneRepublic"]),
        _credit(6, "Dr. Dre f/ Snoop Dogg", "Still D.R.E.", ["Dr. Dre", "Snoop Dogg"]),
        _credit(7, "Santana Ft Rob Thomas", "Smooth", ["Santana", "Rob Thomas"]),
        _credit(8, "Katy Perry", "California Gurls (feat. Snoop Dogg)", ["Katy Perry", "Snoop Dogg"], want_title="California Gurls"),
        _credit(9, "Lady Gaga", "Telephone [feat. Beyoncé]", ["Lady Gaga", "Beyoncé"], want_title="Telephone"),
        _credit(10, "Jason Mraz", "Lucky (with Colbie Caillat)", ["Jason Mraz"]),
        _credit(11, ["Robert Plant", "Alison Krauss"], "Please Read the Letter", ["Robert Plant", "Alison Krauss"], ext="flac"),
        _credit(12, ["Above & Beyond", "Zoë Johnston"], "We're All We Need", ["Above & Beyond", "Zoë Johnston"], ext="flac"),
        _credit(13, "Years & Years", "King", ["Years & Years"]),
        _credit(14, "Chase & Status", "Blind Faith", ["Chase & Status"], albumartist="Chase & Status"),
        _credit(15, "Macklemore & Ryan Lewis", "Thrift Shop", ["Macklemore & Ryan Lewis"], albumartist="Macklemore & Ryan Lewis"),
        _credit(16, "Simon & Garfunkel", "The Sound of Silence", ["Simon & Garfunkel"]),
        _credit(17, "Tyler, The Creator", "EARFQUAKE", ["Tyler, The Creator"]),
        _credit(18, "Crosby, Stills, Nash & Young", "Ohio", ["Crosby, Stills, Nash & Young"]),
        _credit(19, "Post Malone & Swae Lee", "Sunflower", ["Post Malone", "Swae Lee"]),
        _credit(20, "Earth Wind & Fire", "Boogie Wonderland", ["Earth, Wind & Fire"]),
        _credit(21, "Florence and the Machine", "Dog Days Are Over", ["Florence and the Machine"]),
        _credit(22, "DJ Snake/Justin Bieber", "Let Me Love You", ["DJ Snake", "Justin Bieber"]),
        _credit(23, "AC/DC", "Thunderstruck", ["AC/DC"]),
        _credit(24, "Sleeping With Sirens", "If You Can't Hang", ["Sleeping With Sirens"]),
        _credit(25, "Panic! At The Disco", "High Hopes", ["Panic! At The Disco"]),
        _credit(26, "Beyoncé;Jay-Z", "Crazy in Love", ["Beyoncé", "Jay-Z"]),
        _credit(27, "Louis Armstrong & His All Stars", "Mack the Knife", ["Louis Armstrong & His All Stars"]),
        _credit(28, "The Mamas & the Papas", "California Dreamin'", ["The Mamas & the Papas"]),
        _credit(29, "Kygo, Selena Gomez", "It Ain't Me", ["Kygo", "Selena Gomez"]),
        _credit(30, "Mark Ronson feat. Bruno Mars", "Uptown Funk (feat. Bruno Mars)", ["Mark Ronson", "Bruno Mars"], want_title="Uptown Funk"),
        _credit(31, "Sérgio Mendes & Brasil '66", "Mas que nada", ["Sérgio Mendes & Brasil '66"]),
        _credit(32, "Hall & Oates", "Maneater", ["Hall & Oates"]),
        _credit(33, "Lil Nas X", "Old Town Road", ["Lil Nas X"]),
        _credit(34, "Selena Gomez & The Scene", "Love You Like a Love Song", ["Selena Gomez & The Scene"], albumartist="Selena Gomez & The Scene"),
    ],
)

# --- 7. Half-tagged albums and placeholder tags ----------------------------

_RUMOURS = dict(artist="Fleetwood Mac", album="Rumours", date="1977")

PARTIAL = Library(
    "partial",
    "Albums where some files are tagged and some are not, and tags that are only placeholders.",
    [
        S("Fleetwood Mac - Rumours [1977]/01 Second Hand News.mp3", T("Second Hand News", track="1", **_RUMOURS), title="Second Hand News", artist="Fleetwood Mac", album="Rumours", track=1, year=1977),
        S("Fleetwood Mac - Rumours [1977]/02 Dreams.mp3", T("Dreams", track="2", **_RUMOURS), title="Dreams", artist="Fleetwood Mac", album="Rumours", track=2, year=1977),
        S("Fleetwood Mac - Rumours [1977]/03 Never Going Back Again.mp3", T("Never Going Back Again", track="3", **_RUMOURS), title="Never Going Back Again", artist="Fleetwood Mac", album="Rumours", track=3, year=1977),
        S("Fleetwood Mac - Rumours [1977]/04 Don't Stop.mp3", T("Don't Stop"), title="Don't Stop", artist="Fleetwood Mac", album="Rumours", track=4, year=1977),
        S("Oasis/(What's the Story) Morning Glory/03 - Wonderwall.mp3", T("Wonderwall"), title="Wonderwall", artist="Oasis", album="(What's the Story) Morning Glory", track=3),
        S("Queen/Queen - Under Pressure.mp3", T("Under Pressure", "Queen"), title="Under Pressure", artist="Queen", album=None),
        S("Coldplay/Parachutes/05 Yellow.mp3", T("Track 5", "Unknown Artist", "Unknown Album", track="5"), title="Yellow", artist="Coldplay", album="Parachutes", track=5),
        S("Imagine Dragons - Believer.mp3", T("Believer", "<unknown>"), title="Believer", artist="Imagine Dragons"),
        S("Radiohead/OK Computer/07 - Karma Police.mp3", T("07 - Karma Police", "Radiohead", "OK Computer"), title="Karma Police", artist="Radiohead", album="OK Computer", track=7),
        S("U2/The Joshua Tree/01 - Where the Streets Have No Name.mp3", T(None, "U2", "The Joshua Tree"), title="Where the Streets Have No Name", artist="U2", album="The Joshua Tree", track=1),
        S("The Killers/Hot Fuss/02 - Mr. Brightside.mp3", T("Mr. Brightside", " "), title="Mr. Brightside", artist="The Killers", album="Hot Fuss", track=2),
        S("Lorde/Pure Heroine/01 Tennis Court.mp3", T("Tennis Court", "Lorde", track="1"), title="Tennis Court", artist="Lorde", album="Pure Heroine", track=1, year=2013),
        S("Lorde/Pure Heroine/02 400 Lux.mp3", T("400 Lux", "Lorde", "Pure Heroine", "Lorde", track="2", date="2013"), title="400 Lux", artist="Lorde", album="Pure Heroine", track=2, year=2013),
        S("Lorde/Pure Heroine/03 Royals.mp3", T("Royals", "Lorde", "Pure Heroine", "Lorde", track="3", date="2013"), title="Royals", artist="Lorde", album="Pure Heroine", track=3, year=2013),
        S("Amy Winehouse/Back to Black (2006)/01 Rehab.mp3", T("Rehab", "Amy Winehouse", "Back to Black", track="1"), title="Rehab", artist="Amy Winehouse", album="Back to Black", track=1, year=2006),
        S("The Strokes/Is This It/Track 04.mp3", T(None, "The Strokes", "Is This It"), title="Track 04", artist="The Strokes", album="Is This It", track=4),
        S("Gorillaz/Demon Days/05.mp3", T("Dirty Harry", "Gorillaz"), title="Dirty Harry", artist="Gorillaz", album="Demon Days", track=5),
    ],
)

# --- 8. Old encodings and tags kept in other places ------------------------

ENCODINGS = Library(
    "encodings",
    "ID3v1 only, tags in a legacy code page, APE tags on an MP3, a WAV with only RIFF info.",
    [
        S("a/roxette.mp3", T("The Look", "Roxette", "Look Sharp!", track="1", date="1988"), style="id3v1", title="The Look", artist="Roxette", album="Look Sharp!", track=1, year=1988),
        S("a/kino.mp3", T("Группа крови", "Кино", "Группа крови", track="1", date="1988"), style="id3v1:cp1251", title="Группа крови", artist="Кино", album="Группа крови", track=1, year=1988),
        S("a/track02.mp3", T("Звезда по имени Солнце", "Кино", "Звезда по имени Солнце", track="2", date="1989"), style="latin1:cp1251", title="Звезда по имени Солнце", artist="Кино", album="Звезда по имени Солнце", track=2, year=1989),
        S("a/halo.mp3", T("Halo", "Beyoncé", "I Am… Sasha Fierce", track="4"), style="latin1:utf-8", title="Halo", artist="Beyoncé", album="I Am… Sasha Fierce", track=4),
        S("a/hoppipolla.mp3", T("Hoppípolla", "Sigur Rós", "Takk…", track="5"), style="latin1:utf-8", title="Hoppípolla", artist="Sigur Rós", album="Takk…", track=5),
        S("a/first-love.mp3", T("First Love", "宇多田ヒカル", "First Love", track="2"), style="v23", title="First Love", artist="宇多田ヒカル", album="First Love", track=2),
        # Real Latin-1: must be left exactly as it is.
        S("a/feelgood.mp3", T("Dr. Feelgood", "Mötley Crüe", "Dr. Feelgood", track="2"), style="latin1", title="Dr. Feelgood", artist="Mötley Crüe", album="Dr. Feelgood", track=2),
        S("a/vie-en-rose.mp3", T("La Vie en rose", "Édith Piaf", "Éternelle", track="1"), style="latin1", title="La Vie en rose", artist="Édith Piaf", album="Éternelle", track=1),
        S("a/jogá.mp3", T("Jóga", "Björk", "Homogenic", track="2"), style="latin1", title="Jóga", artist="Björk", album="Homogenic", track=2),
        S("a/sone.mp3", T("Soñé", "Zoé", "Memo Rex Commander", track="3"), style="latin1", title="Soñé", artist="Zoé", album="Memo Rex Commander", track=3),
        S("a/ca-ira.mp3", T("Désenchantée", "Mylène Farmer", "L'Autre…", track="1"), style="v23", title="Désenchantée", artist="Mylène Farmer", album="L'Autre…", track=1),
        # Tags that are not ID3 at all.
        S("a/teardrop.mp3", T("Teardrop", "Massive Attack", "Mezzanine", track="3", date="1998"), style="apev2", title="Teardrop", artist="Massive Attack", album="Mezzanine", track=3, year=1998),
        S("a/take1.wav", T("So What", "Miles Davis", "Kind of Blue", track="1", date="1959"), style="riff-info", title="So What", artist="Miles Davis", album="Kind of Blue", track=1, year=1959),
        # Vorbis comments under the other names taggers use.
        S("a/angel.flac", T("Angel", "Massive Attack", "Mezzanine", raw={"ALBUM ARTIST": "Massive Attack", "YEAR": "1998", "TRACKNUMBER": "1/11", "DISCNUMBER": "1/1"}), title="Angel", artist="Massive Attack", album="Mezzanine", track=1, disc=1, year=1998),
        # Code pages that cannot be told apart safely by looking: counted,
        # not expected to be solved without the listener saying which.
        S("a/qilixiang.mp3", T("七里香", "周杰伦", "七里香", track="2"), style="latin1:gbk", title="七里香", artist="周杰伦", album="七里香", track=2),
        S("a/automatic.mp3", T("オートマティック", "宇多田ヒカル", "First Love", track="1"), style="latin1:shift_jis", title="オートマティック", artist="宇多田ヒカル", album="First Love", track=1),
    ],
)

# --- 9. One artist, one album, spelled several ways ------------------------


def _variant(index, artist, album, title, want_artist, want_album, track):
    return S(f"{index:02d}.mp3", T(title, artist, album, track=str(track)), title=title, artist=want_artist, album=want_album, track=track)


VARIANTS = Library(
    "variants",
    "The same artist and album spelled with different capitals, accents and punctuation.",
    [
        _variant(1, "The Beatles", "Abbey Road", "Come Together", "The Beatles", "Abbey Road", 1),
        _variant(2, "The Beatles", "Abbey Road", "Something", "The Beatles", "Abbey Road", 2),
        _variant(3, "the beatles", "abbey road", "Maxwell's Silver Hammer", "The Beatles", "Abbey Road", 3),
        _variant(4, "THE BEATLES", "Abbey Road", "Oh! Darling", "The Beatles", "Abbey Road", 4),
        _variant(5, "Beatles, The", "Abbey Road", "Octopus's Garden", "The Beatles", "Abbey Road", 5),
        _variant(6, "The Beatles ", "Abbey  Road", "I Want You (She's So Heavy)", "The Beatles", "Abbey Road", 6),
        _variant(7, "Beyoncé", "Lemonade", "Formation", "Beyoncé", "Lemonade", 12),
        _variant(8, "Beyoncé", "Lemonade", "Hold Up", "Beyoncé", "Lemonade", 2),
        _variant(9, "Beyonce", "LEMONADE", "Sorry", "Beyoncé", "Lemonade", 4),
        _variant(10, "BEYONCÉ", "Lemonade", "Freedom", "Beyoncé", "Lemonade", 10),
        _variant(11, "Jay-Z", "The Blueprint", "Takeover", "Jay-Z", "The Blueprint", 2),
        _variant(12, "Jay-Z", "The Blueprint", "Izzo (H.O.V.A.)", "Jay-Z", "The Blueprint", 3),
        _variant(13, "JAY-Z", "The Blueprint", "Heart of the City", "Jay-Z", "The Blueprint", 8),
        _variant(14, "Jay Z", "The Blueprint", "Renegade", "Jay-Z", "The Blueprint", 12),
        _variant(15, "*NSYNC", "No Strings Attached", "Bye Bye Bye", "*NSYNC", "No Strings Attached", 1),
        _variant(16, "*NSYNC", "No Strings Attached", "It's Gonna Be Me", "*NSYNC", "No Strings Attached", 2),
        _variant(17, "*Nsync", "No Strings Attached", "Space Cowboy", "*NSYNC", "No Strings Attached", 3),
        _variant(18, "NSYNC", "No Strings Attached", "This I Promise You", "*NSYNC", "No Strings Attached", 7),
        _variant(19, "Guns N' Roses", "Appetite for Destruction", "Welcome to the Jungle", "Guns N' Roses", "Appetite for Destruction", 1),
        _variant(20, "Guns N' Roses", "Appetite for Destruction", "Paradise City", "Guns N' Roses", "Appetite for Destruction", 6),
        _variant(21, "Guns N’ Roses", "Appetite For Destruction", "Sweet Child o' Mine", "Guns N' Roses", "Appetite for Destruction", 9),
        _variant(22, "Guns N Roses", "Appetite for Destruction", "Nightrain", "Guns N' Roses", "Appetite for Destruction", 3),
        _variant(23, "Sigur Rós", "Takk...", "Glósóli", "Sigur Rós", "Takk...", 2),
        _variant(24, "Sigur Rós", "Takk...", "Sæglópur", "Sigur Rós", "Takk...", 6),
        _variant(25, unicodedata.normalize("NFD", "Sigur Rós"), "Takk...", "Hoppípolla", "Sigur Rós", "Takk...", 5),
        # Guards: names that only look alike stay apart.
        _variant(26, "Prodigy", "H.N.I.C.", "Keep It Thoro", "Prodigy", "H.N.I.C.", 3),
        _variant(27, "The Prodigy", "The Fat of the Land", "Firestarter", "The Prodigy", "The Fat of the Land", 8),
        _variant(28, "Pink", "Missundaztood", "Get the Party Started", "Pink", "Missundaztood", 2),
        _variant(29, "Pink Floyd", "The Dark Side of the Moon", "Time", "Pink Floyd", "The Dark Side of the Moon", 4),
    ],
)

# --- 10. Copies -------------------------------------------------------------

_KID_A = dict(artist="Radiohead", album="Kid A", albumartist="Radiohead", date="2000")

DUPLICATES = Library(
    "duplicates",
    "The same song twice: a copy the file manager made, and a second format beside the first.",
    [
        S("Radiohead/Kid A/01 Everything in Its Right Place.flac", T("Everything in Its Right Place", track="1", **_KID_A), title="Everything in Its Right Place", artist="Radiohead", album="Kid A", track=1, year=2000),
        S("Radiohead/Kid A/01 Everything in Its Right Place.mp3", T("Everything in Its Right Place", track="1", **_KID_A), title="Everything in Its Right Place", artist="Radiohead", album="Kid A", track=1, year=2000, present=False),
        S("Radiohead/Kid A/02 Kid A.flac", T("Kid A", track="2", **_KID_A), title="Kid A", artist="Radiohead", album="Kid A", track=2, year=2000),
        S("Radiohead/Kid A/02 Kid A.mp3", T("Kid A", track="2", **_KID_A), title="Kid A", artist="Radiohead", album="Kid A", track=2, year=2000, present=False),
        S("Radiohead/Kid A/03 The National Anthem.mp3", T("The National Anthem", track="3", **_KID_A), title="The National Anthem", artist="Radiohead", album="Kid A", track=3, year=2000),
        S("Radiohead/Kid A/03 The National Anthem (1).mp3", None, copy_of="Radiohead/Kid A/03 The National Anthem.mp3", title="The National Anthem", artist="Radiohead", album="Kid A", track=3, year=2000, present=False),
        S("Radiohead/Kid A/04 How to Disappear Completely.mp3", T("How to Disappear Completely", track="4", **_KID_A), title="How to Disappear Completely", artist="Radiohead", album="Kid A", track=4, year=2000),
        S("Radiohead/Kid A/04 How to Disappear Completely - Copy.mp3", None, copy_of="Radiohead/Kid A/04 How to Disappear Completely.mp3", title="How to Disappear Completely", artist="Radiohead", album="Kid A", track=4, year=2000, present=False),
        S("Radiohead/Kid A/Copy of 05 Treefingers.mp3", None, copy_of="Radiohead/Kid A/05 Treefingers.mp3", title="Treefingers", artist="Radiohead", album="Kid A", track=5, year=2000, present=False),
        S("Radiohead/Kid A/05 Treefingers.mp3", T("Treefingers", track="5", **_KID_A), title="Treefingers", artist="Radiohead", album="Kid A", track=5, year=2000),
        # Guard: "(1)" in a name that is not a copy stays.
        S("Radiohead/Kid A/06 Optimistic (1).mp3", T("Optimistic", track="6", **_KID_A), title="Optimistic", artist="Radiohead", album="Kid A", track=6, year=2000),
    ],
)

# --- 11. Files that say nothing ---------------------------------------------

BLANK = Library(
    "blank",
    "No tags and names that carry nothing: the scanner must not invent an artist or an album.",
    [
        S("New Folder/Track 01.mp3", None, title="Track 01", artist=None, track=1),
        S("New Folder/Track 02.mp3", None, title="Track 02", artist=None, track=2),
        S("untitled.wav", None, title="untitled", artist=None),
        S("Voice 001.m4a", None, title="Voice 001", artist=None),
        S("Recordings/rec_2021-03-04.flac", None, title="rec_2021-03-04", artist=None),
        S("My Music/iTunes/iTunes Media/Music/Unknown Artist/Unknown Album/01 Audio Track.aiff", None, title="Audio Track", artist=None, track=1),
        S("CD Rip/01 Track 1.mp3", None, title="Track 1", artist=None, track=1),
        # What Windows Media Player leaves of a CD it could not look up. The
        # dated folder is kept as the album: it is all that holds one disc's
        # tracks together and apart from the next unknown disc's.
        S("My Music/Unknown Artist/Unknown Album (25-12-2009 10-14-22)/01 Track 1.wma", None, title="Track 1", artist=None, album="Unknown Album (25-12-2009 10-14-22)", track=1),
        S("My Music/Unknown Artist/Unknown Album (25-12-2009 10-14-22)/02 Track 2.wma", None, title="Track 2", artist=None, album="Unknown Album (25-12-2009 10-14-22)", track=2),
        S("Downloads/audio.ogg", None, title="audio", artist=None),
        S("misc/2019-07-04 14.22.31.mp3", None, title="2019-07-04 14.22.31", artist=None),
    ],
)

LIBRARIES: list[Library] = [TIDY, LOOSE, FOLDERS, DISCS, COMPILATIONS, CREDITS, PARTIAL, ENCODINGS, VARIANTS, DUPLICATES, BLANK]
BY_NAME = {library.name: library for library in LIBRARIES}


# --- Building ----------------------------------------------------------------


def cover_bytes(name: str) -> bytes:
    return (COVERS / COVER_FILES[name]).read_bytes()


def cover_names_by_digest() -> dict[str, str]:
    return {hashlib.md5(cover_bytes(name)).hexdigest(): name for name in COVER_FILES}


def _cover_mime(name: str) -> str:
    return "image/png" if COVER_FILES[name].endswith(".png") else "image/jpeg"


def _year_of(date: str | None) -> str:
    return (date or "")[:4]


def _as_list(value) -> list[str]:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _id3_frames(tags: dict, encoding: int, version: int, wrong: str | None = None):
    """ID3 frames for the tags. `wrong` names the code page the text is
    really in while the frame declares Latin-1."""
    def text(value: str) -> str:
        if wrong:
            return value.encode(wrong).decode("latin-1")
        return value

    frames = []
    if tags.get("title"):
        frames.append(id3_text("TIT2", text(tags["title"]), encoding, version))
    if tags.get("artist"):
        frames.append(id3_text("TPE1", [text(v) for v in _as_list(tags["artist"])], encoding, version))
    if tags.get("album"):
        frames.append(id3_text("TALB", text(tags["album"]), encoding, version))
    if tags.get("albumartist"):
        frames.append(id3_text("TPE2", text(tags["albumartist"]), encoding, version))
    if tags.get("track"):
        frames.append(id3_text("TRCK", tags["track"], 0, version))
    if tags.get("disc"):
        frames.append(id3_text("TPOS", tags["disc"], 0, version))
    if tags.get("date"):
        if version == 4:
            frames.append(id3_text("TDRC", tags["date"], 0, version))
        else:
            # ID3v2.3 keeps the year in one frame and the day in another.
            frames.append(id3_text("TYER", _year_of(tags["date"]), 0, version))
            if len(tags["date"]) >= 10:
                frames.append(id3_text("TDAT", tags["date"][8:10] + tags["date"][5:7], 0, version))
    if tags.get("genre"):
        frames.append(id3_text("TCON", text(tags["genre"]), encoding, version))
    if tags.get("compilation"):
        frames.append(id3_text("TCMP", "1", 0, version))
    if tags.get("cover"):
        frames.append(id3_picture(_cover_mime(tags["cover"]), cover_bytes(tags["cover"])))
    return frames


def _write_id3(path: Path, tags: dict, style: str) -> None:
    wrong = None
    encoding = 3  # UTF-8
    version = 4
    if style == "v23":
        encoding, version = 1, 3  # UTF-16
    elif style.startswith("latin1"):
        encoding, version = 0, 3
        wrong = style.partition(":")[2] or None
    write_id3(path, _id3_frames(tags, encoding, version, wrong), version)


def _write_id3v1(path: Path, tags: dict, encoding: str) -> None:
    def cell(value, size):
        data = (value or "").encode(encoding)[:size]
        return data + b"\x00" * (size - len(data))

    track = int(str(tags.get("track") or "0").split("/")[0] or 0)
    block = (
        b"TAG"
        + cell(tags.get("title"), 30)
        + cell(_as_list(tags.get("artist"))[0] if tags.get("artist") else "", 30)
        + cell(tags.get("album"), 30)
        + cell(_year_of(tags.get("date")), 4)
        + cell("", 28)
        + b"\x00"
        + bytes([track])
        + bytes([255])
    )
    with open(path, "ab") as handle:
        handle.write(block)


def _write_apev2(path: Path, tags: dict) -> None:
    items = []
    for key, name in (("title", "Title"), ("album", "Album"), ("albumartist", "Album Artist"), ("track", "Track"), ("disc", "Disc"), ("genre", "Genre")):
        if tags.get(key):
            items.append((name, tags[key]))
    if tags.get("artist"):
        items.append(("Artist", _as_list(tags["artist"])))
    if tags.get("date"):
        items.append(("Year", _year_of(tags["date"])))
    write_ape(path, items)


def _write_riff_info(path: Path, tags: dict) -> None:
    """A LIST/INFO chunk appended to a WAV: the only tags many recorders and
    older rippers write."""
    def chunk(name: bytes, value: str) -> bytes:
        data = value.encode("utf-8") + b"\x00"
        if len(data) % 2:
            data += b"\x00"
        return name + struct.pack("<I", len(data)) + data

    body = b"INFO"
    for key, name in (("title", b"INAM"), ("album", b"IPRD"), ("genre", b"IGNR")):
        if tags.get(key):
            body += chunk(name, tags[key])
    if tags.get("artist"):
        body += chunk(b"IART", _as_list(tags["artist"])[0])
    if tags.get("date"):
        body += chunk(b"ICRD", _year_of(tags["date"]))
    if tags.get("track"):
        body += chunk(b"ITRK", tags["track"].split("/")[0])

    data = path.read_bytes()
    data += b"LIST" + struct.pack("<I", len(body)) + body
    data = data[:4] + struct.pack("<I", len(data) - 8) + data[8:]
    path.write_bytes(data)


def _write_vorbis(path: Path, tags: dict) -> None:
    comments = []
    for key, name in (("title", "TITLE"), ("album", "ALBUM"), ("albumartist", "ALBUMARTIST"), ("track", "TRACKNUMBER"), ("disc", "DISCNUMBER"), ("date", "DATE"), ("genre", "GENRE")):
        if tags.get(key):
            comments.append((name, tags[key]))
    for artist in _as_list(tags.get("artist")):
        comments.append(("ARTIST", artist))
    if tags.get("compilation"):
        comments.append(("COMPILATION", "1"))
    for name, value in (tags.get("raw") or {}).items():
        # (A list is the same comment once per value, as taggers write a
        # field that has several.)
        for item in value if isinstance(value, (list, tuple)) else [value]:
            comments.append((name, item))
    pictures = [(3, _cover_mime(tags["cover"]), cover_bytes(tags["cover"]))] if tags.get("cover") else []
    write_vorbis(path, comments, pictures, keep=True)


def _write_mp4(path: Path, tags: dict) -> None:
    def pair(value: str) -> tuple[int, int]:
        head, _, tail = value.partition("/")
        return int(head), int(tail or 0)

    items = []
    if tags.get("title"):
        items.append(mp4_text(b"\xa9nam", tags["title"]))
    if tags.get("artist"):
        items.append(mp4_text(b"\xa9ART", _as_list(tags["artist"])))
    if tags.get("album"):
        items.append(mp4_text(b"\xa9alb", tags["album"]))
    if tags.get("albumartist"):
        items.append(mp4_text(b"aART", tags["albumartist"]))
    if tags.get("track"):
        items.append(mp4_pair(b"trkn", *pair(tags["track"])))
    if tags.get("disc"):
        items.append(mp4_pair(b"disk", *pair(tags["disc"])))
    if tags.get("date"):
        items.append(mp4_text(b"\xa9day", tags["date"]))
    if tags.get("genre"):
        items.append(mp4_text(b"\xa9gen", tags["genre"]))
    if tags.get("compilation"):
        items.append(mp4_flag(b"cpil"))
    if tags.get("cover"):
        items.append(mp4_cover(cover_bytes(tags["cover"]), png=_cover_mime(tags["cover"]) == "image/png"))
    write_mp4(path, items, keep=True)


def _write_asf(path: Path, tags: dict) -> None:
    """Tags as Windows Media Player writes them into a WMA."""
    attributes = []
    if tags.get("title"):
        attributes.append(("Title", tags["title"]))
    for artist in _as_list(tags.get("artist")):
        attributes.append(("Author", artist))
    if tags.get("album"):
        attributes.append(("WM/AlbumTitle", tags["album"]))
    if tags.get("albumartist"):
        attributes.append(("WM/AlbumArtist", tags["albumartist"]))
    if tags.get("track"):
        attributes.append(("WM/TrackNumber", tags["track"].split("/")[0]))
    if tags.get("disc"):
        attributes.append(("WM/PartOfSet", tags["disc"]))
    if tags.get("date"):
        attributes.append(("WM/Year", tags["date"]))
    if tags.get("genre"):
        attributes.append(("WM/Genre", tags["genre"]))
    if tags.get("compilation"):
        attributes.append(("WM/IsCompilation", True))
    if tags.get("cover"):
        data = cover_bytes(tags["cover"])
        mime = _cover_mime(tags["cover"]).encode("utf-16-le") + b"\x00\x00"
        attributes.append(("WM/Picture", struct.pack("<BI", 3, len(data)) + mime + b"\x00\x00" + data))
    write_asf(path, attributes)


def write_tags(path: Path, tags: dict | None, style: str = "") -> None:
    if not tags:
        return
    suffix = path.suffix.lower()
    if style.startswith("id3v1"):
        _write_id3v1(path, tags, style.partition(":")[2] or "latin-1")
    elif style == "apev2":
        _write_apev2(path, tags)
    elif style == "riff-info":
        _write_riff_info(path, tags)
    elif suffix in (".mp3", ".wav", ".aiff", ".aif"):
        _write_id3(path, tags, style)
    elif suffix in (".flac", ".ogg", ".opus"):
        _write_vorbis(path, tags)
    elif suffix in (".m4a", ".mp4"):
        _write_mp4(path, tags)
    elif suffix == ".wma":
        _write_asf(path, tags)
    else:
        raise ValueError(f"No tag writer for {path}")


def build_library(library: Library, root: Path) -> Path:
    """Write one library under `root/<name>` and return that folder."""
    base = root / library.name
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)

    copies = []
    for song in library.songs:
        target = base / song.path
        target.parent.mkdir(parents=True, exist_ok=True)
        if song.copy_of:
            copies.append(song)
            continue
        shutil.copyfile(BLANKS / f"untagged{target.suffix.lower()}", target)
        write_tags(target, song.tags, song.style)

    for song in copies:
        shutil.copyfile(base / song.copy_of, base / song.path)

    for path, cover in library.pictures.items():
        target = base / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(cover_bytes(cover))

    return base


def build(root: Path, names: list[str] | None = None) -> dict[str, Path]:
    root.mkdir(parents=True, exist_ok=True)
    return {
        library.name: build_library(library, root)
        for library in LIBRARIES
        if names is None or library.name in names
    }


# --- Scoring -----------------------------------------------------------------


def _nfc(value):
    return unicodedata.normalize("NFC", value) if isinstance(value, str) else value


def field_right(name: str, want, got) -> bool:
    if name == "disc":
        return (want or 1) == (got or 1)
    if name in ("track", "year"):
        return (want or None) == (got or None)
    return _nfc(want) == _nfc(got)


def score_library(library: Library, rows: dict[str, dict]) -> dict:
    """Compare a scan's rows (relative path -> what the API reports) with
    the answers.

    A song that should be in the library and is not counts as wrong in every
    field; a copy that should not be there and is counts as wrong in every
    field too. Returns per-field right/total, the misses, and how many
    albums and artists the library lists against how many it should.
    """
    totals = {name: [0, 0] for name in FIELDS}
    totals["credits"] = [0, 0]
    misses: list[dict] = []
    whole = [0, 0]
    rows = {_nfc(path): row for path, row in rows.items()}

    for song in library.songs:
        want = song.want
        got = rows.get(_nfc(song.path))
        whole[1] += 1
        song_right = True

        if not want["present"]:
            # Only presence is asked of a copy.
            if got is not None:
                song_right = False
                misses.append({"path": song.path, "field": "present", "want": False, "got": True})
            for name in FIELDS:
                totals[name][1] += 1
                totals[name][0] += 1 if got is None else 0
            whole[0] += 1 if song_right else 0
            continue

        for name in FIELDS:
            totals[name][1] += 1
            if got is not None and field_right(name, want[name], got.get(name)):
                totals[name][0] += 1
            else:
                song_right = False
                misses.append({"path": song.path, "field": name, "want": want[name], "got": None if got is None else got.get(name)})

        if want["credits"] is not None:
            totals["credits"][1] += 1
            if got is not None and [_nfc(v) for v in got.get("credits") or []] == [_nfc(v) for v in want["credits"]]:
                totals["credits"][0] += 1
            else:
                song_right = False
                misses.append({"path": song.path, "field": "credits", "want": want["credits"], "got": None if got is None else got.get("credits")})

        whole[0] += 1 if song_right else 0

    wanted = [song.want for song in library.songs if song.want["present"]]
    want_albums = {(w["album"], w["album_artist"]) for w in wanted if w["album"]}
    want_artists = {name for w in wanted for name in (w["credits"] or ([w["artist"]] if w["artist"] else []))}
    got_albums = {(_nfc(r.get("album")), _nfc(r.get("album_artist"))) for r in rows.values() if r.get("album")}
    got_artists = {_nfc(name) for r in rows.values() for name in (r.get("credits") or [])}

    return {
        "fields": {name: {"right": right, "total": total} for name, (right, total) in totals.items()},
        "songs": {"right": whole[0], "total": whole[1]},
        "albums": {"want": len(want_albums), "got": len(got_albums)},
        "artists": {"want": len(want_artists), "got": len(got_artists)},
        "misses": misses,
    }
