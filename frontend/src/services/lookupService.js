import { apiClient } from "./apiClient";

/**
 * Lookups: filling in what a file does not say (a title that is only "Track
 * 05", a missing artist, album or year) from MusicBrainz, the open music
 * catalogue. Off unless the admin switches it on, because asking sends the
 * album and artist names read off folders and file names. See
 * docs/library-scan.md. Needs a server at API 28 (capability "scan-lookups").
 */

/** { enabled, status, total, changes: [{ track_id, file, title, artist, album,
 * changes: [{ field, was, now, from, at }] }] }. */
export function getLookups({ limit = 50, offset = 0 } = {}, options) {
  return apiClient.get("/api/scan/lookups", { ...options, params: { limit, offset }, noStore: true });
}

/** Start the lookups now rather than after the next scan. */
export function runLookupsNow() {
  return apiClient.post("/api/scan/lookups/run", {});
}

export function stopLookups() {
  return apiClient.post("/api/scan/lookups/stop", {});
}

/** Put back what a lookup filled in for these tracks. A field put back is
 * never filled again. */
export function undoLookups(trackIds) {
  return apiClient.post("/api/scan/lookups/undo", { track_ids: trackIds });
}

export function undoAllLookups() {
  return apiClient.post("/api/scan/lookups/undo", { all: true });
}
