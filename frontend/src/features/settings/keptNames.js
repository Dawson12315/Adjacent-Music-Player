const KINDS = { artist: "Artist", album: "Album" };

/** "Artist: Rolling Stones, in the files as The Rolling Stones · 429 songs". */
export function describeKeptName(name) {
  const kind = KINDS[name.field] || name.field;
  const songs = `${(name.tracks || 0).toLocaleString()} ${name.tracks === 1 ? "song" : "songs"}`;
  return `${kind}: ${name.shown}, in the files as ${name.in_files} · ${songs}`;
}

/** The line on the button that opens the list, or null when there is none. */
export function describeKept(data) {
  if (!data || !data.total) return null;
  const names = `${data.total.toLocaleString()} ${data.total === 1 ? "name" : "names"}`;
  const songs = `${(data.tracks || 0).toLocaleString()} ${data.tracks === 1 ? "song" : "songs"}`;
  return `${names} on ${songs}`;
}
