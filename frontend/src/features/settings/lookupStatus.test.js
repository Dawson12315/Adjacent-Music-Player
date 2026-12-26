import { describe, expect, it } from "vitest";

import { describeChange, describeLookups, shortPath, sourceLink } from "./lookupStatus";

const IDLE = { running: false, folders: 0, folders_done: 0, tracks_filled: 0, fields_filled: 0, last_result: null };

describe("the lookups status line", () => {
  it("says nothing before the first read", () => {
    expect(describeLookups(null, false)).toBeNull();
  });

  it("says plainly that nothing is sent while lookups are off", () => {
    const line = describeLookups({ enabled: false, status: IDLE, total: 0 }, false);
    expect(line).toEqual({ tone: "muted", text: "Lookups are off. Nothing is sent anywhere." });
  });

  it("keeps saying what was filled in after lookups are switched off", () => {
    const line = describeLookups({ enabled: false, status: IDLE, total: 12 }, false);
    expect(line.text).toBe("Lookups are off. 12 files filled in earlier keep what was filled.");
  });

  it("says when the switch is waiting to be saved", () => {
    expect(describeLookups({ enabled: false, status: IDLE, total: 0 }, true).text).toBe("Save settings to turn lookups on.");
    expect(describeLookups({ enabled: true, status: IDLE, total: 0 }, false).text).toBe("Save settings to turn lookups off.");
  });

  it("shows how far a run has got", () => {
    const line = describeLookups({ enabled: true, status: { ...IDLE, running: true, folders: 1240, folders_done: 31 }, total: 4 }, true);
    expect(line).toEqual({ tone: "ok", text: "Asking MusicBrainz, 31 of 1,240 folders." });
  });

  it("says when MusicBrainz was too busy, and that nothing was changed for it", () => {
    const line = describeLookups({ enabled: true, status: { ...IDLE, last_result: "unavailable" }, total: 4 }, true);
    expect(line.tone).toBe("warn");
    expect(line.text).toContain("too busy to answer");
    expect(line.text).toContain("Nothing was changed");
  });

  it("counts what has been filled in, one file or many", () => {
    expect(describeLookups({ enabled: true, status: IDLE, total: 1 }, true).text).toBe("1 file filled in so far. Lookups run after each scan.");
    const done = describeLookups({ enabled: true, status: { ...IDLE, last_result: "completed" }, total: 2310 }, true);
    expect(done.text).toBe("The last run found nothing new to fill in. 2,310 files filled in so far.");
  });
});

describe("one filled-in field", () => {
  it("reads as what was there and what is there now", () => {
    expect(describeChange({ field: "title", was: "Track 05", now: "Breakwater" })).toBe("Title: Track 05 → Breakwater");
    expect(describeChange({ field: "artist", was: null, now: "Marsh Lamp" })).toBe("Artist: empty → Marsh Lamp");
    expect(describeChange({ field: "track_number", was: 0, now: 5 })).toBe("Track: empty → 5");
    expect(describeChange({ field: "album_artist", was: "", now: "Various Artists" })).toBe("Album artist: empty → Various Artists");
  });

  it("links to the MusicBrainz page it came from, and to nothing else", () => {
    const id = "3c8cbdc8-555f-3987-8f03-6baf9488d1b0";
    expect(sourceLink({ from: `release/${id}` })).toBe(`https://musicbrainz.org/release/${id}`);
    expect(sourceLink({ from: `recording/${id}` })).toBe(`https://musicbrainz.org/recording/${id}`);
    expect(sourceLink({ from: "javascript:alert(1)" })).toBeNull();
    expect(sourceLink({ from: null })).toBeNull();
  });

  it("names a file by its folder and its name", () => {
    expect(shortPath("/music/Marsh Lamp/Tidewrack/Track 05.mp3")).toBe("Tidewrack / Track 05.mp3");
    expect(shortPath("C:\\Music\\rips\\Track 05.mp3")).toBe("rips / Track 05.mp3");
    expect(shortPath("")).toBe("");
  });
});
