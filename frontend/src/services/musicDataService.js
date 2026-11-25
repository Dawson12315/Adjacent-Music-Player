import { apiClient } from "./apiClient";

/**
 * Music data: the nightly fetch of genres, similar artists and similar tracks
 * from MusicBrainz and ListenBrainz. It needs no key and sends nothing about
 * the people using the server; see docs/music-data.md.
 */

export function getMusicDataStatus(options) {
  return apiClient.get("/api/music-data/status", options);
}

/** Start a run now rather than tonight. */
export function runMusicDataNow() {
  return apiClient.post("/api/music-data/run", {});
}

export function stopMusicData() {
  return apiClient.post("/api/music-data/stop", {});
}
