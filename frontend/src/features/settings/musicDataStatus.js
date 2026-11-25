const PHASES = {
  genres: "Fetching genres",
  artists: "Asking for similar artists",
  tracks: "Asking for similar tracks",
};

/** One line under the Music data card: what the job is doing, or where it stands. */
export function describeMusicData(status, wanted) {
  if (!status) return null;
  const job = status.job || {};
  const tracks = status.tracks || 0;
  const coverage = `${(status.tracks_asked || 0).toLocaleString()} of ${tracks.toLocaleString()} tracks looked up`;

  if (job.is_running) {
    const phase = PHASES[job.phase] || "Working";
    const progress = job.total ? `, ${(job.done || 0).toLocaleString()} of ${job.total.toLocaleString()}` : "";
    return { tone: "ok", text: `${phase}${progress}.` };
  }
  if (wanted && !job.enabled) return { tone: "muted", text: `${coverage}. Save settings to turn the fetch on.` };
  if (!wanted && job.enabled) return { tone: "muted", text: `${coverage}. Save settings to turn the fetch off.` };
  if (!job.enabled) return { tone: "muted", text: `${coverage}. The fetch is off; radio keeps what it already has.` };
  if (tracks && !status.tracks_with_id) {
    return { tone: "warn", text: "No track has a MusicBrainz id yet. They are matched after a scan; the fetch starts once they are." };
  }
  if (job.last_error) return { tone: "warn", text: `${coverage}. Last run stopped early: ${describeError(job.last_error)}` };
  return { tone: "ok", text: `${coverage}. Next run at ${job.time}.` };
}

function describeError(error) {
  if (error === "rate_limited") return "the service asked for a pause. It carries on at the next run.";
  if (String(error).startsWith("network")) return "the service could not be reached. It carries on at the next run.";
  return `${error}. It carries on at the next run.`;
}

/** "35,229 tracks given genres · 1,240 set by hand · 770 artists with neighbours · 4,100 tracks with similar tracks". */
export function describeMusicDataCoverage(status) {
  if (!status) return null;
  const parts = [];
  if (status.tracks_with_fetched_genres) parts.push(`${status.tracks_with_fetched_genres.toLocaleString()} tracks given genres`);
  if (status.tracks_with_hand_set_genres) parts.push(`${status.tracks_with_hand_set_genres.toLocaleString()} set by hand and left alone`);
  if (status.artists_with_neighbours) parts.push(`${status.artists_with_neighbours.toLocaleString()} artists with neighbours`);
  if (status.tracks_with_similar_tracks) parts.push(`${status.tracks_with_similar_tracks.toLocaleString()} tracks with similar tracks`);
  return parts.length ? parts.join(" · ") : null;
}
