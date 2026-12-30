import { describe, expect, it } from "vitest";

import { describeScan } from "./scanStatus";

const NOW = 1_800_000_000_000; // ms
const sec = NOW / 1000;
const at = { now: NOW };

function running(changes = {}) {
  return { is_running: true, files_seen: 0, added: 0, reread: false, source: "manual", started_at: sec - 30, ...changes };
}

describe("the scan cards while a scan runs", () => {
  it("says nothing when no scan is running, or before the first answer", () => {
    expect(describeScan(null)).toBeNull();
    expect(describeScan(undefined)).toBeNull();
    expect(describeScan({ is_running: false, files_seen: 50547, added: 0, last_result: "completed" })).toBeNull();
  });

  it("counts the files read, which moves when nothing new is found", () => {
    // What the first scan after an update looks like: every file read, none added.
    const early = describeScan(running({ files_seen: 25800 }), at);
    const later = describeScan(running({ files_seen: 26000 }), at);

    expect(early.scan.label).toBe(`Scanning… ${(25800).toLocaleString()} files read`);
    expect(later.scan.label).toBe(`Scanning… ${(26000).toLocaleString()} files read`);
    expect(early.scan.label).not.toBe(later.scan.label);
    expect(early.scan.label).not.toMatch(/added/);
  });

  it("adds the new tracks once there are some", () => {
    expect(describeScan(running({ files_seen: 1200, added: 12 }), at).scan.label).toBe(
      `Scanning… ${(1200).toLocaleString()} files read, 12 added`,
    );
    expect(describeScan(running({ files_seen: 1, added: 1 }), at).scan.label).toBe("Scanning… 1 file read, 1 added");
  });

  it("has nothing to count before the first files are reported", () => {
    expect(describeScan(running(), at).scan.label).toBe("Scanning…");
    expect(describeScan(running({ files_seen: null, added: undefined }), at).scan.label).toBe("Scanning…");
    expect(describeScan(running({ files_seen: "not a number", added: -4 }), at).scan.label).toBe("Scanning…");
  });

  it("says how a scan nobody pressed the button for began", () => {
    const catchUp = describeScan(running({ source: "watch-catch-up", started_at: sec - 22 * 60 }), at);
    expect(catchUp.scan.line).toEqual({
      tone: "ok",
      text: "Started by itself 22 min ago, when the server came up, to catch up with the music folder.",
    });

    expect(describeScan(running({ source: "watch", started_at: sec - 5 }), at).scan.line.text).toBe(
      "Started by itself just now: the music folder changed.",
    );
    expect(describeScan(running({ source: "scheduled", started_at: sec - 2 * 3600 }), at).scan.line.text).toBe(
      "The daily scan, started 2 hours ago.",
    );
  });

  it("says when a scan started from the button began", () => {
    expect(describeScan(running({ started_at: sec - 3 * 60 }), at).scan.line.text).toBe("Started 3 min ago.");
    // A source this build does not know is worded like the button's.
    expect(describeScan(running({ source: "something new", started_at: sec - 60 }), at).scan.line.text).toBe(
      "Started 1 min ago.",
    );
  });

  it("leaves out what an older server does not say", () => {
    expect(describeScan({ is_running: true, files_seen: 300, added: 0 }, at).scan.line).toBeNull();
    expect(describeScan(running({ source: "scheduled", started_at: null }), at).scan.line.text).toBe("The daily scan.");
    expect(describeScan(running({ source: "watch", started_at: null }), at).scan.line.text).toBe(
      "Started by itself: the music folder changed.",
    );
  });

  it("tells the other card what it is waiting for", () => {
    const scanning = describeScan(running({ files_seen: 400 }), at);
    expect(scanning.reread.label).toBe("Read every file again");
    expect(scanning.reread.line).toEqual({
      tone: "muted",
      text: "A scan is running. This can start when it is done.",
    });

    const reading = describeScan(running({ reread: true, files_seen: 400 }), at);
    expect(reading.scan.label).toBe("Scan library now");
    expect(reading.scan.line).toEqual({
      tone: "muted",
      text: "Every file is being read again. A scan can start when that is done.",
    });
  });

  it("counts the files of a second reading on its own card", () => {
    const reading = describeScan(running({ reread: true, files_seen: 30400, started_at: sec - 600 }), at);
    expect(reading.reread.label).toBe(`Reading… ${(30400).toLocaleString()} files`);
    expect(reading.reread.line).toEqual({ tone: "ok", text: "Started 10 min ago." });

    expect(describeScan(running({ reread: true, files_seen: 1, added: 2 }), at).reread.label).toBe(
      "Reading… 1 file, 2 added",
    );
    expect(describeScan(running({ reread: true }), at).reread.label).toBe("Reading… 0 files");
  });
});
