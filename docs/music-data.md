# Music data

[← Back to the README](../README.md)

Radio and recommendations need to know what a track is and what it is near.
The files say part of that. The rest comes from two open catalogues run by
the MetaBrainz Foundation: **MusicBrainz**, which knows what a recording is
and which genres people have given it, and **ListenBrainz**, which knows
which artists and recordings are played in the same sittings.

Adjacent asks them once a night. It needs no key and no account, and it
works out of the box.

## What is fetched

For every track that has a MusicBrainz recording id (Adjacent matches those
itself, see the library scan):

- **Genres.** The genres MusicBrainz lists for the recording and for its
  album, weighted by how many people voted for each. The artist's genres are
  added only when the song and album together have fewer than three. Only
  tags on MusicBrainz's own genre list are used, so "seen live" and decades
  never arrive. At most six per track.
- **The artists' identifiers**, so their neighbours can be asked for.
- **Play counts**: how many plays ListenBrainz has counted for the
  recording. Used only to decide which tracks are worth asking similar
  tracks for.

For every artist in the library: **similar artists**, up to a hundred, each
with a strength between 0 and 1.

For every track ListenBrainz has counted at least 250 plays for: **similar
tracks**, kept only where the other track is also in the library.

## What it never touches

**Genres set by hand stay set.** A track whose genres were edited in
Adjacent is never given fetched genres. The file's own genre tag is kept
too: fetched genres are added beside it, not in place of it.

## What is sent

MusicBrainz identifiers of recordings and artists in the library, and
nothing else. Nothing about the people using the server is sent: no account,
no listening history, no play counts. Adjacent does not scrobble: plays are
counted on the server, for its own stats and recommendations, and stay there.

One thing sends more, and only if an admin switches it on: **Fill gaps from
MusicBrainz**, which looks up records whose files do not say what they are.
It sends the album and artist names of the folders it looks up, or the track
lengths of a folder with no names. What it may and may not change is in
[How Adjacent reads your library](library-scan.md#filling-in-what-the-files-do-not-say).

Each request carries a User-Agent naming Adjacent and a contact address, as
both services require. Set `MUSICBRAINZ_EMAIL` to use your own address; the
project's is sent otherwise.

## When it runs, and what it costs

Nightly at 02:00 by default, for at most 75 minutes; Settings can change the
time or switch it off. A fresh install or upgrade starts its first run five
minutes after boot instead of waiting for the night.

Requests are kept to about one a second, as ListenBrainz asks. Genres are
asked for 500 tracks at a time, so a library of 40,000 tracks is covered in
a few minutes. Similar artists take one request per artist. Similar tracks
are asked most-played first, up to five in a request but only ever five from
different genre families and different artists: the service gives a
neighbour two songs share to just one of them, and songs from different
families rarely share any. What cannot be mixed is asked one at a time. A
large library finishes them over several nights.

Answers are kept and asked for again only after a while: genres every 120
days, similar artists every 45, similar tracks every 90. When the run
changes anything, the map is rebuilt.

If the services cannot be reached, the run stops for the night and what the
library already has stays in place.

## How radio and recommendations use it

- A track's **own genres** place it on the map, not only its artist's. A
  country record and a pop record by one artist sit in different places.
- **Similar artists** connect each artist to its nearest few in the
  library.
- **Similar tracks** pull the tracks ListenBrainz pairs toward each other.

See [audio analysis](audio-analysis.md) for what the audio itself adds.

## Licences

| Data | From | Licence |
| --- | --- | --- |
| Recording and artist identifiers, names | MusicBrainz core data | CC0 (public domain) |
| Genres on recordings, albums and artists | MusicBrainz tags | CC BY-NC-SA 3.0 |
| Similar artists, similar tracks, play counts | ListenBrainz | CC0 (public domain) |

Adjacent ships none of this data. Each server fetches it for its own
library and keeps it in its own database.

The genre tags are licensed for non-commercial use, with attribution: they
are © MusicBrainz contributors, from [musicbrainz.org](https://musicbrainz.org).
A private server using them to organise its own library is that kind of
use. If you run Adjacent as part of a business, MetaBrainz asks commercial
users of its data to register, and offers a free tier for small ones: see
[metabrainz.org/supporters](https://metabrainz.org/supporters/account-type).
MetaBrainz also asks, without requiring it, that anyone who relies on the
public-domain data support it.
