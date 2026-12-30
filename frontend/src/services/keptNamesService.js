import { apiClient } from "./apiClient";

/**
 * Kept names: the artists and albums a library still shows under a name an
 * older version of Adjacent gave them. Versions before API 29 carried a
 * list of names to show differently from the files; this one shows a name
 * as the file gives it, keeps the ones that list had already changed, and
 * lets an admin put any of them back. See docs/library-scan.md. Needs a
 * server at API 29 (capability "scan-kept-names").
 */

/** { total, tracks, names: [{ field, shown, in_files, tracks }] }. */
export function getKeptNames(options) {
  return apiClient.get("/api/scan/kept-names", { ...options, noStore: true });
}

/** Show these names as their files give them. */
export function putBackKeptNames(names) {
  return apiClient.post("/api/scan/kept-names/put-back", {
    names: names.map((name) => ({ field: name.field, shown: name.shown, in_files: name.in_files })),
  });
}

export function putBackAllKeptNames() {
  return apiClient.post("/api/scan/kept-names/put-back", { all: true });
}
