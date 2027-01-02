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

**A name is shown as the file gives it.** Adjacent carries no list of
artists or albums to show under another name. What it changes is the same
for every library: a guest's credit moves from the title to the song's
credits (`Song (feat. Someone)`, see [Who is on a song](#who-is-on-a-song)),
` - Single` and ` - EP` come off the end of an album's name, a disc written
into an album's name becomes the disc number, and where one artist is
spelled several ways in a library the files agree on one
([Albums](#albums)). A title keeps everything else, its `(Instrumental)`,
`(A Capella)` and `(Live Version)` included: those are what tell two songs
of a record apart.

**A track number that names a side.** Vinyl and tape are often tagged by
side: `A1`, `A2`, `B1`. That is the first song of side B, not the record's
track 1. The number in the file's name is the place where it has one;
otherwise the record is counted through side by side once its files are
seen together, and a single's `A` and `B` are its first and second song.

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
  In names that have spaces of their own and carry their number between two
  underscores (`Artist Name_Album Name_07_Song Title`), the underscores are
  what part the fields.
- **Numbers.** `07`, `7.`, `(07)`, `[07]`, `#07`, `Track 07`, `A1` on a
  vinyl rip; `1-07`, `1.07`, `107`, `CD1-07`, `d1t07` and `Disc 1 - 07` for
  a disc and a track. The folder decides the doubtful ones: `7 Rings` beside
  `22` and `99 Problems` is three titles; `02-7` among `01-Intro` and
  `03-Salt` is track 2, called "7"; `01-01 … 02-03` in every name is discs
  and tracks. A number that sits after words the whole folder shares
  (`Artist - Album 07 Title`) is the track. Where a record is called by a
  number (`Artist - 21 - 03 - Title`), the track is the number that changes
  from file to file. `00` is the track before the first, not a name; `05a`
  and `05b` are two parts of track 5; `1 of 12`, and `01-12` where the 12
  is on every name, are a position and how many there are. A number that is
  announced (`No. 07`, `Nr. 7`, `Nº 7`), drawn as one sign (`①`, `⑦`),
  written in another script's digits (`٠٧`) or followed by a list's comma
  (`07、`) is read the same way; `No. 1 Party Anthem`, alone, is a title.
  In a folder that holds only some of a record's songs (`02 …`, `06 …`,
  `10 Last Bus Home`), a two-digit number is the position when the others
  are written with a nought in front and no two names share one. Past
  thirty it stays in the name: `99 Paper Boats` is as likely a title.
- **Which field is which.** A field is the artist when it is the folder's
  artist, an artist in the tags of the files beside it, or an artist your
  library already has; the album likewise. A field every file in the folder
  shares is never a title. A number in the middle has the artist before it
  and the title after. Only when none of that speaks does the order decide
  (`Artist - Title`), and the scan record says so: the artist's source is
  "filename order".
- **What is dropped.** Download leftovers: `(Official Video)`, `[HD]`,
  `(Lyrics)`, `320kbps`, a site's address, a video id in brackets, `- YouTube`
  at the end, `(Full Album)`, the bit rate and format a downloader notes
  (`(128kbit_AAC)`, `(MP3_160K)`), a karaoke disc's number for the song
  (`SBK041-07 - Artist - Title`); the same labels in other languages
  (`(Letra)`, `(Clipe Oficial)`, `(Paroles)`, `(Offizielles Video)`,
  `(官方MV)`); where a downloader says it fetched the song and what the
  place calls it (`(youtube, kT3vQx8LmZo)`, `[1712043388] Artist - Title`);
  a site as a field of its own in front (`tunesilo.app - Artist - Title`).
  Characters a web page or an address escaped are put back (`&amp;`,
  `&#39;`, `Caf%C3%A9`), and what a program adds to a name while it works
  on the file (`.complete`, `.part`) is taken off. What other programs leave: an extension
  inside the name (`Song.flac.mp3`), the brackets of a renamer's template
  (`[Artist]-[Title]`), a recorder's date and time in front
  (`rec-2016-11-02-19h42m07s-Artist - Title`), and what marks a second copy
  (`(Dana's conflicted copy 2019-03-14)`, `.sync-conflict-…`, `03 Song 1`
  beside `03 Song`). What a video page's title goes on to say after a bar
  (`Title ｜ Official Video`), the same words with the brackets a converter
  took off (`Title Official Music Video`), and the time a backup program
  stamps on a copy (`Title (2019_03_14 10_22_31 UTC)`) go too. Under a
  converter site's own name, two spaces are where it took a dash out
  (`site.com - Artist  Title`); typed by hand they are a slip, and nothing
  is made of them. `(Live at Wembley)`, `(Remastered 2011)` and
  `[Explicit]` stay, because they say which recording it is. A year in brackets at the end of
  a title (`Reunion (1999)`) is read as the year and stays on the title;
  when every name in the folder ends in the same one it is the record's
  year, and is taken off; so is the year on loose songs where more than
  one of them carries one (`Artist - Title (2004)`).
- **What the whole folder carries.** Something on every name in a folder is
  not part of any title: the mark a release's files end in (`-SMR`), a
  label's number in front (`hbr031_01_…`, where the folder carries it too),
  the artist and record in a bracket in front of each name
  (`(Artist - Album) 01 - Title`), a few capitals and an underscore a music
  library stamps on everything it gives out (`ES_Title - Artist`).
- **Names a machine gave.** A ripper that could not look a disc up calls
  its files `audio_01`, `audio_02` or `split-track01`: one word and a count
  from one. The count is taken as the order of the songs and the word is
  never an artist. A recorder's count that starts nowhere (`ZOOM0007`), an
  app's `Recording (2)`, and a date with a time of day
  (`2019-08-30_07h41m26s`) mean nobody named the file, and then the folder
  it was written into is not taken for its artist or its album either.
- **Names that stand for "not known".** `Unknown Artist`, `Unknown Album`
  and the same in other languages (`Artiste inconnu`, `Unbekanntes Album`,
  `Artista desconocido`, `不明なアーティスト` …), and the names a tag database
  keeps for the same (`[unknown]`, `[no artist]`, `[non-album tracks]`), are
  read as nothing, in a tag, a folder or half of a folder's name.
  `Various Artists` is known in as many languages (`VV.AA.`, `Разные
  исполнители`, `群星` …) and is never taken for the artist of a song.
- **Who plays, where the order is not the usual one.** In a folder of songs
  with no numbers, the names that come round again are the artists and the
  ones that never repeat are the titles, whichever side of the dash they
  stand on. Two runs of numbers in one folder, each from 1
  (`Album One - 01 - Title`, `Album Two - 01 - Title`), are two records in
  their artist's folder. `Artist (Album) - 01 - Title` in the artist's
  folder is the artist, and the record in the bracket beside the name.
  `Title by Artist` and `Title／Artist` (the sign that stands in for a
  slash) are read that way round only where most of a folder is written so
  and the artists come round again: `Stand by Me` is a title. `01 [Artist]
  Title` on every name of a folder with no artist of its own is who plays
  each song; `01 [Demo] Title` is not. `Artist Album - 01 - Title` inside
  `Artist/Album` is the two folders' names run together, not somebody
  else.
- **The parts of one thing.** `Chapter One - …`, `Chapter Two - …` and
  `Part 1 - …`, `Part 2 - …` differ by a count and nothing else: the count
  is where each part comes, and the word in front is nobody (so a book read
  aloud is its author's, not "Chapter One"'s). `Section 25 - Title` on
  every name is a band. `Title - Live` beside `Title - Acoustic` under an
  artist are that artist's songs and which recording of each, where
  `Somebody - Title` on every name is a mix of other people's songs.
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
So are `Album ('97)`, `Album (1988, remastered 2011)` (1988, and the
remaster note stays), a year as Thailand or Iran counts it, the day of a
concert between who played and where (`Artist - 2004-05-12 - Venue, Town`),
and the notes `(SBD)`, `(Hosted by …)` and `[site.com]`, which are taken
off. `(C91) [Circle] Album` is the fair a record was sold at, the circle
that made it and the record; `Artist.-.[Album].专辑.(MP3)` is an artist and
a record. A tagger's year and kinds of release, in brackets side by side
(`[1993][EP][Remix] Album`, `Album [2001][OST]`), what a release is
labelled with between its name and its year (`Artist-Album-DE-2005-GRP`,
`…-Reissue-CD-FLAC-2011-GRP`), where a blog kept a record for fetching
(`[MEGA]`, `[1 Link]`, `(Álbum Completo)`, `CD Completo by …`) and the
`(SNES) (gamerip)` on music taken out of a game are no part of the name
either. `Album [Live] [2004]` keeps its `[Live]`, and a record called
`Drive` or `Mega` keeps its name.

More of what a tagger or a shop puts on a folder: where and how a copy came
out (`Album (2004, GB, CD)`, `Album (2004-03-01, GB, Label, CD)`; `Album
(US)` alone is kept), the kind of release in a square bracket (`Album
[single]`, `Album [Promo]`), the year written where there is none
(`(0000)`), a disc with a name of its own (`Album (disc 2 of 2 - The Night
Sessions)`), whoever put a copy out, after its format (`Album (2010) [MP3
320kbps] [TuneSilo]`; `[Deluxe]` there is the edition and stays), and "all
of an artist's records" in other languages (`Discografía`, `Diskografie`,
`Дискография`). A dash inside a bracket separates nothing (`Album (Live -
Port Aldry)`). A shop's download typed with hyphens for spaces and one
underline between who and what (`Artist-Name_Album-Name`) is read as the
two names; a releaser's folder (`Artist-Album-2004-GRP`) is still read the
releaser's way. Beside a dash, an underline with a space each side is the
slash a file system would not take: `Band A _ Band B - Split` is a record
two acts share. A folder called what only a record is called (`Game OST`,
`Film Original Soundtrack`) is nobody, even when its files say its name
again in front of each number.

A record kept in pieces is one record: `Disco 1`, `Disque 2`, `Диск 1` are
discs in the record's own language, and `Act 1`, `Teil 2`, `Parte 3` are
discs where each is counted from one again (counted straight through, they
are one disc). Only where the folders beside them are the rest of the
pieces: `Disco 2` beside other records is a record. A copy of a folder
(`Album (1)`, `Album - Copy` beside `Album`, holding the same songs) is
called what the folder is; `Album (2)` with other songs in it is a second
record.

What stands in front of a record's name and is no part of it is dropped: a
label's number (`[HBR012] Artist - Album`, `HBR027 - Artist - Album`), the
kind of release (`[EP] Artist - Album`), a genre (`(Folk) Artist - Album`),
and the place in somebody's order (`01 - First Album`, `02 - Second Album`
under an artist; `03 Artist - Album` beside `04 Artist - Album`). A number
that is an act's name (`311 - Album`) stays, because nothing beside it is
counted the same way. The count of a series' parts (`Folge 21 - Title`
beside `Folge 22 - Title`) is not an artist either: the folder above is,
and the whole name is the record's.

Which side the artist is on, in a folder of two names, is settled the way a
file's is: by a tag, by your library, or by the folders beside it.
`Album One - Artist` beside `Album Two - Artist` are two records by the
name they end in, unless that name is what records are called (`Greatest
Hits`). `Band A + Band B - Album`, with each file naming one of the two, is
a record they share: each song is its band's, the album is filed under the
pair.

Folders that name nothing are stepped over:

- **Shelves**: `Music`, `Albums`, `Rock`, `M`, `1990s`, and "Music", "Songs",
  "Albums", "Singles", "Downloads" and "My Documents" in other languages;
  the name a system gives a new folder (`New folder (2)`, `Neuer Ordner`,
  `untitled folder`); shelves for other kinds of sound and
  for what waits to be sorted (`Podcasts`, `Audiobooks`, `Hörspiele`,
  `Karaoke`, `To tag`). A library filed by genre is seen as one when the
  folders side by side are mostly genres.
- **Where files came from**: a download program's folder and the folders of
  the people it fetched from, a ripper's or an editor's own folder, a folder
  named after a format (`flac`, `Ogg Vorbis`).
- **A device's own folders**: a recorder's `FOLDER01/ZOOM0001`, a player's
  `iPod_Control/Music/F17`. Their files are imported under their file names.
  A phone's `Notifications` and `Alarms`, Apple's `Media.localized`, and the
  folders a program keeps what it received in (`Chatter/Media/Chatter
  Audio`) name nothing either.
- **Part of a record**: `Bonus Tracks`, `Demos`, `Instrumentals` inside a
  record's folder are more of that record. The same folder inside an
  archive unpacked into a folder of its own name is one folder.
- **A folder called after what is kept in it**: `iTunes Export 2019`,
  `Phone Backup`, `My Music Collection`, `From Dave's laptop`, `zz - to
  tag`. Every word says what the folder holds, where it came from or what
  it is waiting for, and none says whose it is. `The Music`, `Music for
  Airports` and `Library Hours` are names.
- **The way to the library**: a person's own folder on a computer and all
  that stands above it (`Users/odo/Music/…`), whatever stands above a
  folder called `Music`, and the folder a phone gives a program
  (`Android/data/com.example.player/files/…`). The folder above shelves of
  kinds of music (`Dave/Rock/…`, `Dave/Jazz/…`) is where they are kept, not
  an artist.
- **How songs are sorted, and numbers that are not names**: a shelf of
  speeds (`120-130`, `128 BPM`), a shop's number for a download and its
  format (`HBR031D-mp3`), a ripper's folder for a disc it could not name
  (`ripper-7b0c2e1f`), the number a site knows each folder by where every
  folder beside it carries another (`418832 Artist - Title`). A shelf for a
  year that holds loose songs (`Oldies/1962/Artist - Title`) gives them the
  year and no album.
- **A recording program's project**: the takes and mixes in `Audio Files`,
  `Bounced Files` or `Samples/Recorded` under a folder named after the
  song being made are nobody's record. They are imported under their file
  names, with no artist and no album.

**A pile of loose songs is not an album.** A folder whose files have no
numbers and each say who plays (`Artist - Title`) is how downloads are
kept, not how a record is. Its songs are imported with no album, whatever
the folder is called, unless the folder above is that artist, the folder
carries the year it came out, or it is filed under Various Artists. A file
there with a title and nothing else is one more of the pile. And one
`Artist - Title` among numbered tracks, in a folder that says nothing of
what is in it (`Unknown Album`, `Music`), is that artist's song, not a
track of the others' record.

Whether the folder above a record is its artist is decided by what else
there is. `From Dave/Artist - Album` is Artist's record when the files or
your library know Artist, when the folders beside it hold other people's
records, or when the record is filed under a label's number.
`Artist/Album - Live` stays Artist's. `Finch, Marlow` is read as "Marlow
Finch" where the folders beside it are written for sorting too.

## Who is on a song

A song has one artist, whose song it is, and may credit others after them.
Both are shown under the title ("Marlow Finch, Ada Vale"), and the song is
listed on each one's page.

- **Several names in the artist tag** (`Marlow Finch; Ada Vale`, `Marlow
  Finch & Ada Vale`, `Marlow Finch feat. Ada Vale`) are the artist and the
  others, in the order the tag gives them. An act whose own name holds an
  "&" or a comma is one name there too, where it is one Adjacent knows
  (see [What it cannot do yet](#what-it-cannot-do-yet)) or has the shape
  of one: `Hale & Wren, Ada Vale` is Hale & Wren's song with Ada Vale on
  it, not a song by Hale.
- **One act, or two artists.** `Hale & Wren` may be a duo, or Hale and
  Wren on a song together, and nothing in a file says which. Read alone it
  is two: the song is Hale's and Wren is credited. Your library settles it
  after every scan. Where neither Hale nor Wren is credited on any song
  that does not say "Hale & Wren", and that name is the artist of more
  than one song, it is one act: its songs, its credit on other people's
  songs and its records go under `Hale & Wren`. The day a song of Wren's
  own arrives, the two are parted again. The versions of one song (`Salt`,
  `Salt (Remix)`) count as one song. The end of a longer list (`Ada Vale,
  Hale & Wren`, `Ada Vale feat. Hale & Wren`) counts for nothing by
  itself: three artists on one song are not one artist and a duo, and two
  guests who play all through one record are two guests. It is read as the
  act once the act has songs of its own, or once the library names the
  pair that way on songs of more than one record and never either of them
  without the other. A longer name (`Hale, Wren & Finch`) is one
  act where it is the whole artist of every song that writes it, and of
  more than one. One song is enough where the second name is a band's
  behind its leader's (`Hale & The Wrens`, `Hale & Los Wrens`) and neither
  is named anywhere else: two people who made one song are not called
  that. A song that spells the join out (`Hale and Wren`) is the same act.
  A name you typed, and one MusicBrainz filled in, is left alone.
- **The artists a file lists one by one.** Some taggers (Picard and the
  music managers built on it) write a second tag beside the artist line:
  the song's artists, each as a value of its own. Where a file has that
  list and it names the same people as the artist line, the line is cut
  as the list cuts it: `Hale & Wren` given as one value is one act,
  whatever else the library has, on that song and on the library's other
  songs by them; an artist line run together (`Marlow Finchfeat.Ada Vale`)
  is read; and a name the list has and the line leaves out is credited as
  a guest. A list of one value, and one that names other people than the
  artist line, says nothing.
- **A name drawn with slashes.** A slash between two names parts them
  (`Marlow Finch/Ada Vale`). A slash written tight against a backslash or
  an upright stroke is part of a letter someone drew (`/\` for an A,
  `/\/` for an N), and the name stays whole.
- **A guest named in the title.** `Salt (feat. Ada Vale)`, `Salt [ft. Ada
  Vale]`, `Salt featuring Ada Vale`, `Salt Feat Ada Vale - Live`: the words
  come off the title and Ada Vale is credited after the song's artist. A
  list is cut into its names (`feat. Ada Vale, Ori Penn & Tam Ross`), and a
  name that holds a comma or an "and" of its own stays one name where its
  shape says so (a leader and "his" band, "Jr.") or where your library has
  an artist of that name, however the credit writes the "and" (`Hale &
  Wren`, `Hale and Wren`). It makes no difference which of the two a scan
  meets first: a guest list read before the act's own folder is put right
  when that scan ends, and one already in the library is put right by the
  scan that brings the act. A single letter after "and" belongs to the name
  before it (`Tides and I`) unless your library has an artist called by
  that letter. A guest named in the artist tag is read the same way. A
  guest is never a song's only name: a file with no artist gains none from
  its title. `6 ft. Under` and `Best Feat of Strength` are titles, and
  stay whole.
- **Sung with.** `Salt (with Ada Vale)` is how many libraries name a second
  artist, and `Salt (With You)` is a song's name; nothing in the words tells
  them apart. Your library does: the bracket is a credit where it names
  someone the library credits on another song too (one name of several is
  enough), or where it says `duet with`. The title keeps its words either
  way. A song that arrives before the artist it is sung with gains the
  credit on the scan that brings them. The same goes for the word in
  Spanish and Italian (`con`), French (`avec`), German (`mit`) and
  Portuguese (`com`, and `part.`): `Sal (con Ada Vale)` is a credit where
  the library has Ada Vale, and `Calma (Con Calma)` is a title.
- **Names joined by a word.** `Marlow Finch and Ada Vale`, `Marlow Finch
  with Ada Vale`, `Marlow Finch x Ada Vale`, `Marlow Finch vs. Ada Vale`
  (and `y`, `e`, `et`, `und`, `con`, `avec`, `mit`, `com`, `+`, `meets`)
  may be two artists or one act's name, and nothing in the words says
  which: `Gorse and the Whinchats` is a band. A file read alone keeps the
  name whole, except on a record whose album-artist tag says it is Marlow
  Finch's, where Ada Vale is a guest on it. Your library settles the rest
  after every scan. Where it credits Marlow Finch, or Ada Vale, on some
  other song, the name joins two artists: the song is Marlow Finch's, Ada
  Vale is billed beside them, and a record filed under the whole line is
  filed under Marlow Finch. Where it has neither anywhere else, the name
  stays as it is written. A band's name behind an "and" (`Ada Vale and The
  Low Tide`) stays with its leader's whatever else of the leader's the
  library has, and is parted only where the library credits that band by
  itself. An act Adjacent keeps whole by name with an `&` is kept whole
  with another language's "and" too. Decided again after every scan: the
  name is put back whole if
  the song that showed them apart leaves the library. A name you typed,
  and one MusicBrainz filled in, is left alone. `Marlow Finch duet with
  Ada Vale` is two wherever it stands.
- **The same artist once.** A guest the artist tag already names is not
  added again from the title, and a song whose tag names one artist in two
  spellings credits them once.
- **Spelled as the library spells them.** A guest takes the spelling most
  of the library's songs use for that artist ([Spelling](#albums)), so they
  are listed once.

**The Artists list** shows the artists your library has songs and records
by: a name that is some song's artist, the artist of the record a song is
on, or someone billed beside the artist on most of a record (`Marlow Finch
& Ada Vale` on every song of an album makes the album Ada Vale's too, and
only one of them can be the name it is filed under). A single has no
"most of the record": it is its song, and is theirs whom its artist line
bills (`Marlow Finch & Ada Vale`), whichever of them its album-artist tag
files it under. Two things say otherwise. A title that calls her a guest
(`Salt (feat. Ada Vale)`) has the last word, on a single and on a record
alike, whatever the artist line puts between the names. And one song kept
from a longer record is not a single: where the file's tags name its
album, count it (song 7, or one of 12) and do not call the release a
single, whoever is billed beside its artist is billed on one song of
somebody's record, and is listed only where that record's album-artist
tag names them too.
Someone who is only ever a guest on other people's songs is credited
under each of those songs, and their name there opens a page of them, but
they are not a line in the list. That goes for a guest named with `feat.`,
and for someone named second in the artist tag of one song on somebody
else's record, which is how many taggers write a guest (`Marlow Finch; Ada
Vale`). A library of 50,000 songs names some 2,500 such people, most of
them once. (For a client that wants everyone, the list endpoints take
`guests=true`.)

**Songs already in your library.** Versions before 31 December 2026 took
the guest's name off the title and kept it nowhere. The first start after
the update puts those names back as credits. It reads them from the title
tags Adjacent already holds, so no file is opened and it takes a second or
two; it runs once. A credit you take off a song by hand afterwards is not
put back. The first start after the 1 January 2027 update does the same
for the acts an `&` joins, for the names a word joins, and for who is
billed on each song: once, from what Adjacent already holds, in a few
seconds.

## Albums

- **One album, one entry.** An album is filed under its album artist. Where
  the files have no album-artist tag, the folder decides: if most of an
  album's tracks are by one artist, the guest tracks are filed with them; if
  three or more artists share it and no one has most of it, it is filed
  under Various Artists. A folder of loose singles that happen to share an
  album title ("Greatest Hits") is left as separate records.
- **A record by one artist is that artist's.** Some taggers write `VA` as
  the album artist of everything, and a compilation flag is sometimes left
  on one song. Where every song of a record in the library is by the same
  artist, it is filed under that artist whatever the tag or the flag says,
  and a flag on a few songs does not move a record that is mostly one
  artist's. Two songs picked out of a long compilation (tracks 7 and 23)
  are too little to say so, and stay under Various Artists, as a single
  song does.
- **Two releases with one name.** An album is known by its title and its
  artist. A single filed in a folder of its own but tagged with the album
  it led to, or a 1998 record and its 2011 remake under one title, would be
  one album with two songs in every place. Where two folders hold the same
  album and both claim the same places, the smaller one takes the name its
  own folder gives it (`Night Ferry`), or what its own tags say it is
  where they say (`Night Drive - Single`, `Night Drive - EP`, from a
  release-type tag), or the title with its year (`Open Water (2011)`),
  or, where the two have a song in common as an album and its single do,
  a name by its size: `Night Drive - Single` for up to three songs, `Night
  Drive - EP` for up to six, `Night Drive (8 songs)` beyond, and always
  the count for one its tags call an album. With none of that to go on,
  and for the parts of a record that lie inside its own folder, they stay
  one album. So does a second copy of a record's files (`Night Drive
  copy`, `Night Drive 2`): the same songs at the same places are a copy
  and no release of their own where they are the whole record over again,
  or where their tags say nothing else of the release than the record's
  do. A shorter edition says something else: another number of songs or
  of discs, another barcode or catalogue number, another kind of release,
  another thing it was ripped from. It is a record of its own. Where its
  tags say none of that, its files may: a folder that holds the record
  from its first song on with no gap, in files that are not the record's
  own files over again (they are other sizes), and whose tags do not count
  more songs than it has, is the shorter edition. The very files again,
  songs out of the middle of the record, and one song alone are a copy.
- **Two releases in one folder.** A music manager files what it downloads
  by the album its tags name, so an album's folder can end up holding its
  single too: two songs at track 1, two at track 2, and files named by the
  same rule. The tags part them. Each file says how many songs its release
  has (`1/11` beside `1/3`), or some lie in the record's disc folders and
  some loose beside those; and where those say nothing, what else the
  tags say of the release does: its MusicBrainz release, its barcode or
  catalogue number, its kind (`Single` beside `Album`), what it was
  ripped from, its number of discs. Where two such sets still claim the
  same places after the files' names and the disc folders have been
  heard, and they have a song in common, the smaller is shown as a record
  of its own, named as above, and takes its order from its files' names
  where its tags give two songs one place (a twelve-inch numbered by its
  sides). With no song in common they are the parts of one record and
  stay one. These tags are read when the file is: songs imported before
  1 January 2027 get this from *Read every file again*.
- **A second disc in a folder beside the first.** `Night Drive Disc 2`
  next to `Night Drive`, with tags that say disc 1: the folder's word is
  taken, and the two are one album with two discs.
- **A place for every song.** Where the tags of a record's files put two
  songs in one place, the numbers in the files' names are used instead,
  when those give every song a place of its own. Where a record's discs
  lie in folders of their own and every file's tag says the same disc, the
  folders say which disc a song is on. Tags that do not clash are never
  overruled, and a place you set by hand is never moved.
- **Discs.** `CD1`, `Disc 2`, `Disc 1 - Dawn`, `Disc 1 of 2`, `CD III
  (Bonus)` folders, folders called `1`, `2`, `3` and nothing else inside a
  record's folder, folders named after
  the medium the way a tagger files a box set (`Digital Media 03`,
  `Enhanced CD 01`, `12" Vinyl 02`, `CD-R 01`, `Shellac 02`, `Hybrid SACD
  (CD layer) 01`: any of the media MusicBrainz names, which is what Lidarr
  and Picard write), `(Disc 2)` at the end of an album's
  name, and files numbered `101, 102 … 201` are all read as disc numbers,
  and the set stays one album. `Volume 1`, `Volume 2` inside a record are
  its discs too, unless the volumes have discs or years of their own
  (`Series/Volume 4 (2009)/CD1`): then each is a record, called by the
  series and the volume ("Series Volume 4").
- **Spelling.** A new file whose artist or album differs from what the
  library already has only in capitals, accents or punctuation ("JAY-Z",
  "Jay Z", "Beyonce") takes the spelling already there. For an artist, the
  spaces and dots inside the name count for nothing either (`Cee-Lo` and
  `CeeLo`, `J.I.V` and `JIV`), `+` is "and", and a `$` or a `!` inside a
  word is the letter it stands for (`Va$e`, `V!le`): among several such
  spellings, the one most of the library's songs use is shown. A name you
  typed in Adjacent is never respelled.
- **A leading "The"** is different: "Prodigy" and "The Prodigy" are two
  artists. `The Low Tide` and `Low Tide` are taken for one only where your
  library shows it: songs of one record carry both, or records under both
  stand in a folder named for that artist.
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

That next scan opens every file once, so it takes as long as reading the
whole library: over a network share, tens of thousands of files can take
most of an hour. With **Watch folder for new files** on it starts by itself
when the server comes back up after the update. Only one scan runs at a
time, so the scan buttons in Settings are greyed out until it ends. While
it runs, the button counts the files read (the count of tracks added stays
at 0 when there is nothing new, which is the usual case here), and the line
under it says what started the scan: the button, the daily scan, or the
folder watcher.

A name you corrected in Adjacent stays until you edit that tag in the file
itself; then the file's newer word wins.

A track number, a disc number or a year a song already has is not traded
for nothing at a re-read, since it may be one you set. One exception: a
disc number that a version before 27 December 2026 read off the file's
name, where today's reading finds none. Those versions took two numbers
joined by a dash as a disc and a track wherever they stood, so a record
called `12:12`, written `12-12` in its files' names, had every song on
disc 12. *Read every file again* clears exactly those: a number that the
old reading of that file's name gives, and that no tag carries.

### Names kept from an older version

Versions before 27 December 2026 carried a list of artists and albums that
were shown under another name than their files give ("The Rolling Stones"
as "Rolling Stones", any album called "Recess" in lower case). The list was
written for one library and was wrong for others, and it is gone: a library
set up today never sees it.

A library that was imported by such a version already shows those names,
and Adjacent does not undo them behind your back:

- They stay as they are, through **Read every file again** too, and files
  of the same artist that arrive later join them, so no artist is listed
  twice. A kept name holds for the artist's own songs, for the records
  filed under them, and where they are a guest on someone else's song. It
  holds for that artist only: a file that comes to be read as somebody
  else's never carries a kept name over to them.
- **Settings → Automation → Names kept from an older version** lists each
  one with the name the files give and the number of songs, and puts back
  the ones you choose, or all of them, the later arrivals with them. The
  card is only there when the library has such names. A name put back is
  the file's from then on.

What the 31 December 2026 update brings, and when. At the first start:
the guests named in titles and the artists songs are sung "with"
([Who is on a song](#who-is-on-a-song)), and an Artists list without the
names that are only ever guests. With **Read every file again**: one
spelling for an artist listed under two (`Va$e` and `Vase`), an artist
joined to a guest on their own record read as the two they are, an act
named beside another in the artist tag kept whole (`Hale & Wren, Ada
Vale`), and a title whose credit is written without its dot (`Salt Feat
Ada Vale`) losing those words. A re-read never has to be run for the first
group, and changes nothing in it.

What the 1 January 2027 update brings, and when. At the first start: the
acts an `&` joins shown under their whole name ([One act, or two
artists](#who-is-on-a-song)), the credits `con`, `avec`, `mit` and `com`
mark in a title, and an Artists list that also shows whoever is billed
through a record beside its artist, and on a single, and leaves out
whoever a title calls a guest. With **Read every file again**: an album and its single in one
folder shown as two records, a second disc in a folder beside the first
joined to its album ([Albums](#albums)), a name drawn with slashes
read as one name, and a title an older version left with a space or an
empty bracket where it took a guest out (`Salt (Dusk Remix )`, `Salt ( )`)
tidied to what the file gives. That last one is told from a title you
typed by its shape alone: nothing else differs from the file's own title.

Two other things those versions did are simply put right by **Read every
file again**, because nobody chose them: `(Instrumental)`, `(A Capella)` and
`(Live Version)` return to the titles they were taken off, and an artist
who writes their name without capitals gets it back that way.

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

Hidden files and folders (a name that begins with a full stop) are passed
over, as are recycle bins and caches. A name that begins with two or more
full stops (`...And the Tide Came In`) is a name and is read.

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
| The 120 commonest naming habits (programs, shops, rippers), written by someone who had not seen the scanner | 1,196 | 77.6% at first sight, 97.8% after the rules that run taught |
| 60 less common ones, written the same way | 638 | 52.8% at first sight, 91.1% after |
| 60 rarer still (recorders, splitters, placeholder names, damaged names) | 604 | 35.8% at first sight, 83.1% after |
| 30 everyday libraries, written without sight of any set above | 314 | 86.6% at first sight, 93.3% after |
| 30 rare habits that none of the sets above has | 316 | 57.9% at first sight, 90.8% after |
| 30 more everyday libraries, written the same way | 313 | 92.0% at first sight, 95.2% after |
| 30 more rare habits that none of the sets above has | 322 | 41.3% at first sight, 93.5% after |
| 30 everyday libraries again; scanned once and never looked at | 294 | 91.2% |
| 30 rare habits again, none of them in any set above; scanned once and never looked at | 288 | 30.2% |

The seven sets in the middle were each read after their first scan, so
their second number says what the reader learned from them, not what it
would do with a library it has not met. The last two lines say that: both
sets were written by someone who never saw the reader, scanned once when
it was finished, and never read.

- **A library named the way programs and people usually name files:**
  about 91 songs in 100 come out wholly right (96 in 100 of those whose
  right answer is not in doubt). Title 97, artist 95, album 93, track
  number 98, year 99 in 100. The reader as it stood one round of rules
  earlier scored 86 on the same libraries, and gave a wrong artist to 29
  songs where this one gives it to 11: what it learns from one set of
  everyday libraries does carry to the next. At first sight the three
  everyday sets scored 87, 92 and 91 in 100.
- **A naming habit the scanner has never met:** 30 songs in 100 wholly
  right. Title 67, artist 53, album 51 in 100; the track number 85, the
  disc 96 and the year 92 in 100. Each rare set is written to repeat
  nothing from the sets before it. A whole round of rules learned from the
  rare set before this one moved the artist here from 50 to 53 in 100 and
  left the songs wholly right where they were. At first sight the four
  rare sets scored 36, 58, 41 and 30 in 100: that is the range to expect
  from a habit nobody has shown the scanner, and it is not rising.

A wrong artist is the mistake that matters most, and the reader is built to
leave the artist empty before guessing one. On the commonest habits it
gives a wrong one to about 1 song in 200, and on the two fresh everyday
sets to 1 in 300 and 1 in 27. On the fresh rare set it gave one to 2 songs
in 5 (1 in 3, 1 in 10 and 1 in 4 on the rare sets before it): an unusual
library is where a wrong artist comes from. Rules cure the habits they were
learned from and not the next one: the round aimed only at wrong artists
took those of the set it read from 109 to 8, and those of the next unread
rare set from 123 to 114. What cures an unusual library is tags, or, for
discs ripped without names, the MusicBrainz switch above.

## What it cannot do yet

- **`Salt (with Ada Vale)` when Ada Vale is nowhere else in the library**
  stays a title and no credit: nothing tells it from `Salt (With You)`.
  The credit appears on the scan after a song of hers arrives. The other
  way round is possible too, and rare: `Letters (With Love)` credits an
  artist called Love if the library has one. Take the credit off the song
  in Adjacent and it stays off.
- **Two artists joined by a word, when the library has neither of them
  anywhere else** (`Marlow Finch with Ada Vale`, `Marlow Finch x Ada
  Vale`) are listed as one name, as the tags give it: nothing says
  whether it is a band or two people. They are parted on the scan that
  brings a song by either ([Names joined by a
  word](#who-is-on-a-song)).
- **An act whose name holds "and" or "with", one of whose words is also
  somebody else in the library.** `Wisp and Yarrow` is one duo; if the
  library also credits an artist called Yarrow, the name is read as Wisp
  and Yarrow on a song together, which is what it would be for two
  soloists. Type the artist on those songs in Adjacent: a name you typed
  is never cut.
- **An act whose name joins two names with `&`, when the library cannot
  show it is one.** `Hale & Wren` becomes one act when neither name is
  credited anywhere without the other and the pair has more than one song
  ([One act, or two artists](#who-is-on-a-song)), or when a file's own
  list of artists gives it as one. That leaves three cases read as two
  artists, the song under the first name and the second credited: a
  leader who also has songs of their own (`Hollis Vane & the Night
  Herons`, beside records by Hollis Vane alone), which is also what a
  singer and a band who made one record together look like; a duo with
  one song in the library, which looks the same as two people who made
  one song (unless the second name is a band's, `& The …`); and a duo
  that is only ever written at the end of a longer list (`Ada Vale, Hale &
  Wren`) on one song, or on the songs of one record. The other way round:
  two guests who are named together on two people's records, and nowhere
  apart, are read as one act until a song by either arrives.
  About 150 well-known acts are kept whole by name whatever the library
  shows, and so is anything that says `& His`, `& Her`, `& Their`. That
  list is the one place the scanner goes by names it was given.
- **Two people with two songs together and nothing else in the library**
  (`Marlow Finch & Ada Vale` on a single and its B-side, neither of them
  anywhere else) are shown as one act of that name, as the tag writes it.
  They are parted on the scan that brings a song by either alone.
- **A title with the word `Feat` or `Ft` in it** (`Back To Ft Worth`, `A
  Feat Worth Singing`) is read as a credit: the title ends before the word
  and what follows is taken for a guest. "Feat of" and a length (`6 ft
  under`) are known for what they are, and nothing more is. Type the
  title in Adjacent: a title you typed is kept.
- **A guest marked by a word Adjacent does not read.** `con`, `avec`,
  `mit` and `com` in a title's bracket are read ([Sung
  with](#who-is-on-a-song)), and so are the words that join two names in
  an artist line ([Names joined by a word](#who-is-on-a-song)); a guest
  marked by any other word than `feat.`, `ft.`, `featuring` and those is
  not.
- **A guest written like a second artist, on a single.** `Marlow Finch &
  Ada Vale` as the artist of a single is both artists' song, and both are
  in the Artists list. Where Ada Vale was a guest and the file says so
  nowhere (no `feat.` in the artist line or the title), she is listed all
  the same: nothing in the file tells the two apart. The same goes for a
  song kept from a longer record whose tags give it no number or name no
  album: it reads as a single.
- **Two artists whose names differ only in dots, spaces or a `$`**
  (`M.O.T.H.` and `Moth`) are taken for one, and shown under the spelling
  more of the library's songs use. Type the name you want on the songs of
  one of them in Adjacent: a name you typed is never respelled. `$` for S
  and `!` for i are the two signs read as the letters they stand for; a
  name written with another (`M@x`) is not joined to its plain spelling.
- **A credit with words after it and no bracket** (`Salt feat. Ada Vale
  Radio Edit`): the guest is taken to be everything after "feat.", and
  comes out as "Ada Vale Radio Edit". A bracket or a spaced dash ends the
  name.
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
- **Two songs that both claim one place, with nothing to part them.** Two
  copies of a song in one folder, two different songs whose tags and names
  give the same number, or two editions in one folder whose tags count the
  same number of songs: both stay where their tags put them. Give one of
  them its own number, or its own album name. An album and its single in
  one folder are parted by the number of songs each one's tags count
  ([Two releases in one folder](#albums)); where no file says how many
  songs its release has, and none lies in a disc folder, they are not.
  Nor are they where the tags say nothing of the release either (no
  kind, barcode, source or disc count). And a short release in a folder of
  its own that is, song for song and place for place, the start of a
  longer edition of the same name is a record of its own where its tags
  say something else of the release than the longer one's do, or where
  its files are other files than the longer one's ([Two releases with one
  name](#albums)). That reading has two sides. The first songs of a record
  converted to another format and kept in a second folder are other files
  too, and are shown as a shorter edition. And a shorter edition whose
  files are the longer one's, byte for byte, is read as a second copy of
  them and stays with it.
- **A record's second disc in the same folder as the first, with no disc
  in any tag** and files numbered from 1 again: the songs share places,
  and nothing says which disc comes first. Put each disc in a folder
  (`CD 1`, `CD 2`), or number the files through.
- **A song or two picked out of a compilation** and tagged "Various
  Artists" stay there: one song, or tracks 7 and 23 by the same artist, do
  not show that the whole record was theirs. A record is filed under its
  one artist when its numbered songs cover at least half of it, or, with no
  numbers, from three songs up.
- **A compilation with no numbers, no year and no "Various Artists"**
  (`Road Trip/Artist - Title.mp3`) looks exactly like a pile of downloads
  and is read as one: its songs have the right artists and titles and no
  album. Number the files, put the year on the folder, or file it under
  `Various Artists/`.
- **One file alone, named `07 - Something - Something`**, with nothing
  beside it and no artist above: the dash may part an artist from a title or
  sit inside the title. It is kept whole, with no artist.
- **A recorder's files in a folder you named** (`Marsh, June/ZOOM0007.wav`):
  the folder is not taken for an album, because nothing tells it from the
  recorder's own folder.
- **Names cut to eight letters** (`ARTIST~1/ALBUMN~1/01TITL~1.mp3`, from an
  old MP3 CD): the mark at the end is taken off and the two figures in
  front are read as the number, but what the names were cut from cannot be
  put back. The fragments are what you get.
- **The working files of a music program** (takes, stems): imported under
  their file names, with no artist and no album. A game's `audio.mp3` in a
  folder named after the song gets its artist from the folder and keeps
  `audio` as its title.
- **An artist's folder that holds a folder called `Music`** with records in
  it (`Artist/Music/Album/…`): the artist is lost, because what stands
  above `Music` is nearly always a person's or a drive's name. The album
  and the titles are right.
- **A shop's `Album-001-Artist-Title`** with nothing else to go by: nothing
  says which of the two names is the record and which is who plays, and
  the first is taken for the artist.
- **Songs that all have a dash in their names, under their artist**
  (`Artist/Score/01 First Light - Arrival`, every one different): they look
  exactly like a mix of other people's songs, and what stands before each
  dash is taken for who plays.
- **Four digits in front** (`0101 Title`) may be disc 1, track 1 or track
  101, and a lone folder called `2001 Album` may be a year or a name. Both
  are settled only by what stands beside them.
- **A mix or a playlist kept as numbered files** (`Summer Mix/01 - Artist -
  Title.mp3`) is read as a record by various artists, because that is also
  how a compilation is kept. The artists and titles are right; the folder
  becomes an album.
- **A compilation scattered under its artists** (the same `Album (1998)`
  folder under six artists, each with its own two songs) is read as six
  short records, one for each artist.
- **A song whose own name begins with a small two-digit number**, with no
  track number in front, among a record's numbered files (`02 …`, `06 …`
  and `16 Paper Boats`): the number is taken for its place on the record.
- **A disc ripped without a lookup** (`Unknown Album (14-03-2011 19-42-08)`)
  keeps that folder's name as its album, so that the disc's songs stay
  together and apart from the next unnamed disc. `Self-Titled` as a folder
  is kept as the album's name too.
- **A label or a channel in front of the artist** on a download
  (`Label - Artist - Title`) is read as the artist, with the rest as the
  title: nothing in the name says the first field is not who plays.
- **The numbers a stem separator counts its batch with**
  (`1_Artist - Title_(Vocals)`) are taken for track numbers.
