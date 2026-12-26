import { apiClient } from "./apiClient";

/**
 * The shape of the app settings row, in one place. `PUT /api/settings` is a full
 * replace — every optional field left out is written as null — so both the read and the
 * write go through these mappers to guarantee the round trip keeps every field.
 * Dropping two of them on the way back in is what previously let a second save silently
 * turn off a scheduled job.
 */
export function toAppSettings(data) {
  return {
    cleanup_enabled: Boolean(data.cleanup_enabled),
    cleanup_time: data.cleanup_time || "",
    scan_enabled: Boolean(data.scan_enabled),
    scan_time: data.scan_time || "",
    watch_enabled: Boolean(data.watch_enabled),
    lyrics_generation_enabled: Boolean(data.lyrics_generation_enabled),
    lyrics_model: data.lyrics_model || "base",
    lyrics_time: data.lyrics_time || "",
    // Audio analysis defaults to on; an older server without it reads as on
    // too, which only matters for the card it never shows.
    audio_analysis_enabled: data.audio_analysis_enabled !== false,
    audio_analysis_time: data.audio_analysis_time || "03:30",
    // Music data is on by default too.
    music_data_enabled: data.music_data_enabled !== false,
    music_data_time: data.music_data_time || "02:00",
    // Filling gaps from MusicBrainz is off unless the admin switches it on:
    // it sends album and artist names. An older server reads as off.
    lookup_enabled: Boolean(data.lookup_enabled),
  };
}

export async function getSettings(options) {
  const data = await apiClient.get("/api/settings", options);
  return toAppSettings(data);
}

export async function saveSettings(settings) {
  const data = await apiClient.put("/api/settings", {
    cleanup_enabled: settings.cleanup_enabled,
    cleanup_time: settings.cleanup_time || null,
    scan_enabled: settings.scan_enabled,
    scan_time: settings.scan_time || null,
    watch_enabled: Boolean(settings.watch_enabled),
    lyrics_generation_enabled: Boolean(settings.lyrics_generation_enabled),
    lyrics_model: settings.lyrics_model || "base",
    lyrics_time: settings.lyrics_time || null,
    audio_analysis_enabled: settings.audio_analysis_enabled !== false,
    audio_analysis_time: settings.audio_analysis_time || null,
    music_data_enabled: settings.music_data_enabled !== false,
    music_data_time: settings.music_data_time || null,
    lookup_enabled: Boolean(settings.lookup_enabled),
  });

  return toAppSettings(data);
}

/* ---------- library maintenance ---------- */

/**
 * Starts a background scan; resolves to { started, reason }. The scan itself can run
 * for a long time on a big library — poll getScanProgress() to follow it.
 */
export function scanLibrary(limit = 100000, { reread = false } = {}) {
  // `reread` reads every known file again with the current reader (API 27);
  // an older server ignores it and runs an ordinary scan.
  const params = reread ? { limit, reread: true } : { limit };
  return apiClient.post("/api/scan", undefined, { params, noStore: true });
}

/** In-memory on the server: { is_running, files_seen, added, last_result, error,
 * source, folders, reread, summary } plus `watch`, the folder watcher's state
 * (see watchStatus.js). `summary` is what the last scan did beyond adding
 * tracks: { reread, healed, topped_up, copies_skipped, regrouped, covers, … }. */
export function getScanProgress(options) {
  return apiClient.get("/api/scan/progress", { ...options, noStore: true });
}

/**
 * Without `force` the server only removes tracks that have stayed missing for
 * its grace period, and answers 409 (code "cleanup_refused") instead of
 * removing more than its safety limit — see handleCleanup for the follow-up.
 */
export function runCleanup(force = false) {
  return apiClient.post("/api/maintenance/cleanup", undefined, {
    params: force ? { force: true } : undefined,
    noStore: true,
  });
}

/* ---------- MusicBrainz ---------- */

export function resumeMusicbrainzBackfill() {
  return apiClient.post("/api/settings/musicbrainz/resume");
}

/* ---------- database / multi-user ---------- */

export function getDatabaseStatus(options) {
  return apiClient.get("/api/settings/database", { ...options, noStore: true });
}

export function testDatabaseConnection(connection) {
  return apiClient.post("/api/settings/database/test", connection);
}

export function startDatabaseMigration(connection) {
  return apiClient.post("/api/settings/database/migrate", connection);
}

export function getDatabaseMigrationProgress(options) {
  return apiClient.get("/api/settings/database/migration", {
    ...options,
    noStore: true,
  });
}

export function pingHealth(options) {
  return apiClient.get("/api/health", { ...options, noStore: true });
}
