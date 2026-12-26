const FIELD_NAMES = {
  title: "Title",
  artist: "Artist",
  album: "Album",
  album_artist: "Album artist",
  track_number: "Track",
  disc_number: "Disc",
  year: "Year",
};

/** One line under the lookups card: what the job is doing, or how it ended. */
export function describeLookups(data, wanted) {
  if (!data) return null;
  const job = data.status || {};
  const filled = (data.total || 0).toLocaleString();
  const files = data.total === 1 ? "file" : "files";

  if (job.running) {
    const progress = job.folders
      ? `, ${(job.folders_done || 0).toLocaleString()} of ${job.folders.toLocaleString()} folders`
      : "";
    return { tone: "ok", text: `Asking MusicBrainz${progress}.` };
  }
  if (wanted && !data.enabled) return { tone: "muted", text: "Save settings to turn lookups on." };
  if (!wanted && data.enabled) return { tone: "muted", text: "Save settings to turn lookups off." };
  if (job.last_result === "unavailable") {
    return {
      tone: "warn",
      text: "MusicBrainz was too busy to answer. Nothing was changed for the folders it did not answer for; they are asked again at the next run.",
    };
  }
  if (job.last_result === "error") {
    return { tone: "warn", text: "The last run stopped on an error. See the server log; it runs again after the next scan." };
  }
  if (!data.enabled) {
    return data.total
      ? { tone: "muted", text: `Lookups are off. ${filled} ${files} filled in earlier ${data.total === 1 ? "keeps" : "keep"} what was filled.` }
      : { tone: "muted", text: "Lookups are off. Nothing is sent anywhere." };
  }
  if (job.last_result === "completed" && !job.fields_filled) {
    return { tone: "ok", text: `The last run found nothing new to fill in. ${filled} ${files} filled in so far.` };
  }
  return { tone: "ok", text: `${filled} ${files} filled in so far. Lookups run after each scan.` };
}

/** "Title: Track 05 → Breakwater", with nothing where there was nothing. */
export function describeChange(change) {
  const name = FIELD_NAMES[change.field] || change.field;
  const was = change.was === null || change.was === undefined || change.was === "" || change.was === 0 ? "empty" : String(change.was);
  return `${name}: ${was} → ${change.now}`;
}

/** The MusicBrainz page a change came from, or null. */
export function sourceLink(change) {
  const source = String(change.from || "");
  return /^(release|recording)\/[0-9a-f-]{36}$/.test(source) ? `https://musicbrainz.org/${source}` : null;
}

/** The last two parts of a path: the folder and the file. */
export function shortPath(path) {
  const parts = String(path || "").split(/[\\/]/).filter(Boolean);
  return parts.slice(-2).join(" / ");
}
