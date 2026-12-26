# How Adjacent reads your library

[← Back to the README](../README.md)

A scan walks the music folder and works out, for every file, what song it
is: its title, artist, album, the album's artist, its track and disc number,
its year and its cover. It never writes to your files or your folders.

Tags are the best source and a well-tagged library is read exactly as its
tags say. This page is about everything else: downloads with no tags, rips
named `07 - Title.flac`, albums tagged by three different people.

## Where each fact comes from

For each fact, the first of these that has it wins:

1. **The file's tags.** ID3 (every version, and the older ID3v1 and APEv2
   blocks some MP3s still carry), Vorbis comments, MP4 atoms, the INFO
   block of a WAV, and the tags of AIFF and WMA files. Adjacent reads them
   with its own reader, which only ever opens a file to read it.
2. **The file's name**, read together with the names beside it (see
   [How a name is read](#how-a-name-is-read)).
3. **The files beside it.** If most files in a folder are tagged and agree
   on the album and its artist, an untagged file among them belongs to that
   album too.
4. **The folders above it.** `Artist/Album (1997)/CD2/07 - Title.flac` gives
   the artist, the album, the year and the disc.
5. **MusicBrainz**, only if you switch it on, only for what none of the
   above gives, and only where it leaves no doubt (see
   [Filling in what the files do not say](#filling-in-what-the-files-do-not-say)).

(The year is the one exception: a year on the album's folder stands before
one on a file's name, which may be the year of that recording.)

Tags that say nothing count as no tag: "Unknown Artist", "Unknown Album",
"Track 03". So do the artist names video downloads leave behind
("Dua Lipa - Topic", "DuaLipaVEVO"); the real name is taken from the title
tag or the file's name when it is there.

A tag that lost a letter to a bad conversion (the black diamond with a
question mark, where an "ö" or an apostrophe was) is put right from the
file's name or its folder, when one of them spells the same thing whole.
Nothing is guessed: every other letter has to agree, and a tag that is
mostly lost is left as it is.

"Sammy Davis, Jr." is one artist: the comma before "Jr.", "Sr." or "III"
does not separate two names, as a comma between two artists does.

A file or folder name that some program once read in the wrong alphabet
(`MaÃ±ana` for "Mañana") is read as it was written. Only where every
letter of it fits: a name that was read right is never touched.

## How a name is read

There is no list of name formats. A name is cut into its fields wherever
something separates them, and what each field is comes from everything
there is to go on, so the same reading covers `07 - Title`,
`Artist - Title`, `Artist_-_Album_-_07_-_Title`, `07. Artist – Title`,
`Title (Artist)`, `Artist「Title」` and names nobody listed.

- **What separates fields.** A dash, a long dash, a tilde, a bar, a dot or
  a colon with space round it; two underscores; and, in a name typed with
  no spaces, the dashes between its words. Underscores, dots, `+` and `%20`
  standing in for spaces are put back first. A dash inside a bracket
  separates nothing: `Title (live at the Quay - 3 March 2001)` is one title.
- **Numbers.** `07`, `7.`, `(07)`, `[07]`, `#07`, `Track 07`, `A1` on a
  vinyl rip; `1-07`, `1.07`, `107`, `CD1-07`, `d1t07` and `Disc 1 - 07` for
  a disc and a track. The folder decides the doubtful ones: `7 Rings` beside
  `22` and `99 Problems` is three titles; `02-7` among `01-Intro` and
  `03-Salt` is track 2, called "7"; `01-01 … 02-03` in every name is discs
  and tracks. A number that sits after words the whole folder shares
  (`Artist - Album 07 Title`) is the track. Where a record is called by a
  number (`Artist - 21 - 03 - Title`), the track is the number that changes
  from file to file.
- **Which field is which.** A field is the artist when it is the folder's
  artist, an artist in the tags of the files beside it, or an artist your
  library already has; the album likewise. A field every file in the folder
  shares is never a title. A number in the middle has the artist before it
  and the title after. Only when none of that speaks does the order decide
  (`Artist - Title`), and the scan record says so: the artist's source is
  "filename order".
- **What is dropped.** Download leftovers: `(Official Video)`, `[HD]`,
  `(Lyrics)`, `320kbps`, a site's address, a video id in brackets, `- YouTube`
  at the end. `(Live at Wembley)`, `(Remastered 2011)` and `[Explicit]` stay,
  because they say which recording it is. A year in brackets at the end of
  a title (`Reunion (1999)`) is read as the year and stays on the title;
  when every name in the folder ends in the same one it is the record's
  year, and is taken off.
- **What the whole folder carries.** Something on every name in a folder is
  not part of any title: the mark a release's files end in (`-SMR`), a
  label's number in front (`hbr031_01_…`, where the folder carries it too),
  the artist and record in a bracket in front of each name
  (`(Artist - Album) 01 - Title`).
- **Who plays, where the order is not the usual one.** In a folder of songs
  with no numbers, the names that come round again are the artists and the
  ones that never repeat are the titles, whichever side of the dash they
  stand on. Two runs of numbers in one folder, each from 1
  (`Album One - 01 - Title`, `Album Two - 01 - Title`), are two records in
  their artist's folder.
- **When nothing settles it.** Two words either side of a dash, no tags and
  no folder that says which is the artist: the name is read as it is usually
  written, or kept whole as the title. A wrong artist is the one thing the
  scan would rather not give you.

A folder's name is read the same way. `Artist - Album (1997)`,
`1997 - Album`, `[1997] Album`, `Artist-1997-Album`, `Album (12.05.1997)`,
`Album [FLAC]`, `Album 2009 320kbps`, `Album (1997) CD2`, `Disc One`,
`Digital Media 03`, `Artist - Discography` and `Artist [UK]` are all
understood. A bare year (`1997 Album`) is taken as the year only where the
folders around it are filed the same way, because `1989` is also a title.

What stands in front of a record's name and is no part of it is dropped: a
label's number (`[HBR012] Artist - Album`, `HBR027 - Artist - Album`), the
kind of release (`[EP] Artist - Album`), a genre (`(Folk) Artist - Album`),
and the place in somebody's order (`01 - First Album`, `02 - Second Album`
under an artist; `03 Artist - Album` beside `04 Artist - Album`). A number
that is an act's name (`311 - Album`) stays, because nothing beside it is
counted the same way.

Folders that name nothing are stepped over:

- **Shelves**: `Music`, `Albums`, `Rock`, `M`, `1990s`, and "Music", "Songs"
  and "Downloads" in other languages. A library filed by genre is seen as
  one when the folders side by side are mostly genres.
- **Where files came from**: a download program's folder and the folders of
  the people it fetched from, a ripper's or an editor's own folder, a folder
  named after a format (`flac`, `Ogg Vorbis`).
- **A device's own folders**: a recorder's `FOLDER01/ZOOM0001`, a player's
  `iPod_Control/Music/F17`. Their files are imported under their file names.
- **Part of a record**: `Bonus Tracks`, `Demos`, `Instrumentals` inside a
  record's folder are more of that record. The same folder inside an
  archive unpacked into a folder of its own name is one folder.

Whether the folder above a record is its artist is decided by what else
there is. `From Dave/Artist - Album` is Artist's record when the files or
your library know Artist, when the folders beside it hold other people's
records, or when the record is filed under a label's number.
`Artist/Album - Live` stays Artist's. `Finch, Marlow` is read as "Marlow
Finch" where the folders beside it are written for sorting too.

## Albums

- **One album, one entry.** An album is filed under its album artist. Where
  the files have no album-artist tag, the folder decides: if most of an
  album's tracks are by one artist, the guest tracks are filed with them; if
  three or more artists share it and no one has most of it, it is filed
  under Various Artists. A folder of loose singles that happen to share an
  album title ("Greatest Hits") is left as separate records.
- **Discs.** `CD1`, `Disc 2`, `Disc 1 - Dawn` folders, folders named after
  the medium the way a tagger files a box set (`Digital Media 03`,
  `Enhanced CD 01`, `12" Vinyl 02`), `(Disc 2)` at the end of an album's
  name, and files numbered `101, 102 … 201` are all read as disc numbers,
  and the set stays one album.
- **Spelling.** A new file whose artist or album differs from what the
  library already has only in capitals, accents or punctuation ("JAY-Z",
  "Jay Z", "Beyonce") takes the spelling already there.
- **Covers.** A picture inside the files, or `cover`, `folder`, `front` or
  `album` (.jpg or .png) beside them. A cover you set in Adjacent is never
  replaced.
- **Copies.** `Song (1).mp3`, `Song - Copy.mp3` and `Copy of Song.mp3` are
  passed over when they are byte-for-byte the file beside them. So is an MP3
  that sits next to the same song as a FLAC.

## Filling in what the files do not say

Off unless you switch it on: **Settings → Automation → Fill gaps from
MusicBrainz after each scan**. It is for files that carry no names at all
(a disc ripped as `Track 01` to `Track 12`) and for the few fields a
well-named file still lacks.

What it may do:

- **A record with a name.** A folder of three files or more whose album and
  artist are known is looked up by those names. It is taken for the release
  only if the release has the same number of tracks and every track is as
  long as your file, to within three seconds; where your files have titles,
  they have to be the release's titles. Then the empty fields are filled:
  a title that is only "Track 05", a missing year, a missing track number.
- **A disc with no names.** A folder of six files or more that says nothing
  is looked up by its track lengths alone, the way a CD player finds a
  disc. Every release that fits has to be the same record by the same
  artist; a field they disagree on is left empty.
- **A loose `A - B`** where nothing says which is the artist is settled when
  MusicBrainz knows a recording one way round and none the other.

What it may not do:

- **Change anything your files say.** A field that came from a tag, from a
  name, from a folder, or from you is never touched. A near match is not a
  match: a track four seconds out ends it.
- **Work unseen.** Everything it filled is listed under the switch, with
  what was there before and a link to the MusicBrainz page it came from.
  **Put back** undoes one file, **Put everything back** all of them, and a
  field you put back is never filled again.

What it sends to MusicBrainz: the album and artist names of the folders it
looks up, or the track lengths of a folder with no names, and the two names
of a loose file. Never a file, a path, or anything about who listens.

MusicBrainz allows about one request a second and is often busy, so a big
library is worked through over several scans. Folders it found nothing for
are asked about again after thirty days. The names it gives are
MusicBrainz core data, which is in the public domain.

## After an update: read every file again

Adjacent does not rename what is already in your library behind your back.
After an update that reads files better:

- The **next scan** (the nightly one, or **Settings → Scan library now**)
  fills in what was missing: years, disc numbers, covers, and albums that
  were split across several artists. Titles, artists and albums stay as they
  are.
- **Settings → Library → Read every file again** reads every file afresh and
  brings titles, artists and albums up to what Adjacent makes of them today.
  Anything you changed by hand in Adjacent is kept. On a big library it
  takes a while; nothing is lost if it is interrupted, and it can be run
  again.

A name you corrected in Adjacent stays until you edit that tag in the file
itself; then the file's newer word wins.

## Which files

MP3, FLAC, M4A / MP4, AAC, Ogg Vorbis, Opus, WAV, AIFF and WMA.

**AIFF and WMA** are read like any other file (tags, cover, lyrics), but
no browser or phone plays them as they are, so Adjacent plays a copy. The
first time one is played in the web player, or at Original quality on a
phone, the server converts it and keeps the copy in its stream cache:

- an **AIFF** becomes a FLAC, the same audio to the last sample;
- a **WMA** becomes an M4A (AAC), at the best quality the server makes;
- a **lossless WMA** becomes a FLAC.

The first play of such a song takes a few seconds longer on a slow server.
The lower qualities are made straight from your file, as they are for every
format. Your file is never changed, and nothing is written beside it.

A WMA that sits beside the same song as FLAC, WAV or AIFF is taken for its
lossy copy and passed over, like an MP3 would be.

## Tags in an old code page

Files tagged years ago on a Windows PC set to Russian, Chinese, Japanese,
Korean or Greek often hold their text in that PC's code page. Russian is
recognised and read correctly. The others cannot be told apart by looking,
so name the code page and Adjacent will use it for text that is not plain
Western or Unicode:

```yaml
    environment:
      - LEGACY_TAG_ENCODING=gbk        # or shift_jis, euc_kr, cp1253 …
```

Then run **Read every file again**.

## How well it does

A library with good tags is read as its tags say. The numbers below are for
the hard case, files with **no tags at all**, where everything has to come
from names and folders. "Right" means every fact about the song is right:
title, artist, album, album artist, track, disc and year.

| Scanned with no tags | Songs | Right |
| --- | --- | --- |
| Eleven designed libraries (loose downloads, box sets, compilations …) | 251 | 248 |
| Random layouts the reader was built against | 1,423 | 98.0% (every song the files settle) |
| Random layouts it was never shown | 1,492 | 87.6% (92.0% of the songs the files settle) |
| The 120 commonest naming habits (programs, shops, rippers), written by someone who had not seen the scanner | 1,196 | 77.6% at first sight, 97.1% after the rules that run taught |
| 60 less common ones, written the same way | 638 | 52.8% at first sight, 89.2% after |
| 60 rarer still (recorders, splitters, placeholder names, damaged names), scanned once and never looked at | 604 | 35.8% |

Each of the last three sets was made of habits the one before did not
have, so they run from common to rare. The last line is the one to go by
for a naming habit the scanner has never met, and it is not a good number:
on that set the title was right for 73 songs in 100, the artist for 69, the
album for 53, the track number for 89 and the year for 94. Half of that
set's songs have no single right answer even for a person (a recorder's
`REC_0042`, a name cut to eight letters); of the half that do, 49.4% came
out right.

A wrong artist is the mistake that matters most, and the reader is built to
leave the artist empty before guessing one. On the common habits it gives a
wrong one to about 1 song in 200; on the rarest set it still gave one to 1
in 4. What cures an unusual library is tags, or, for discs ripped without
names, the MusicBrainz switch above.

## What it cannot do yet

- **A WMA with copy protection** (bought from an old music store) cannot be
  converted, so it is listed and does not play.
- **A file that says nothing at all** (`Track 01.mp3` in a folder called
  `New Folder`, no tags) is imported under its file name. Tag it, or move it
  under `Artist/Album/`.
- **`Adele-Hello.mp3`**, alone, with no spaces round the hyphen, is taken
  as a title: nothing says it is two names and not one ("Half-Light"). It is
  split when your library already has an artist called Adele, or when the
  folder is full of names written that way.
- **A name written the other way round** (`Title - Artist`, a folder called
  `Album - Artist`) is read correctly only when something else names the
  artist: a tag in the folder, the folder above, or your library.
- **Capitals an older version changed** ("Abba" for a file tagged "ABBA")
  cannot be told from a correction you made, so they are kept. Edit the
  artist in Adjacent to put them right.
- **Concert recordings named in a taper's code** (`ab2001-03-03d1t01.flac`):
  the act and the date are in a code only a list of shows could read. The
  disc and track are read; the rest is the file's name.
- **Classical music with no tags.** A name says "Composer - Work" as often
  as "Performer - Work", and nothing in it says which. One of them is filed
  as the artist.
- **What an editor wrote for itself** (`Song v3 FINAL`, `Song [MASTER]`)
  stays in the title.
- **A folder of loose songs by many people, with a name of its own**
  (`Road Trip`) is shown as an album called that.
- **Four digits in front** (`0101 Title`) may be disc 1, track 1 or track
  101, and a lone folder called `2001 Album` may be a year or a name. Both
  are settled only by what stands beside them.
