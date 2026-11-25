import { describe, expect, it } from "vitest";

import { describeMusicData, describeMusicDataCoverage } from "./musicDataStatus";

const STATUS = {
  tracks: 44280,
  tracks_with_id: 44267,
  tracks_asked: 44267,
  tracks_with_fetched_genres: 198,
  tracks_with_hand_set_genres: 44073,
  artists_identified: 1090,
  artists_asked: 1090,
  artists_with_neighbours: 980,
  tracks_with_similar_tracks: 6100,
  job: { enabled: true, time: "02:00", is_running: false, phase: null, done: 0, total: 0, last_error: null },
};

describe("the music data status line", () => {
  it("says nothing before the first read", () => {
    expect(describeMusicData(null, true)).toBeNull();
    expect(describeMusicDataCoverage(null)).toBeNull();
  });

  it("reports how much of the library has been looked up and when it runs next", () => {
    const line = describeMusicData(STATUS, true);
    expect(line.tone).toBe("ok");
    expect(line.text).toBe("44,267 of 44,280 tracks looked up. Next run at 02:00.");
  });

  it("names the phase and its progress while a run is going", () => {
    const line = describeMusicData({ ...STATUS, job: { ...STATUS.job, is_running: true, phase: "artists", done: 120, total: 1090 } }, true);
    expect(line.text).toBe("Asking for similar artists, 120 of 1,090.");
  });

  it("says when a change is waiting to be saved, and when the fetch is off", () => {
    expect(describeMusicData(STATUS, false).text).toContain("Save settings to turn the fetch off");
    const off = { ...STATUS, job: { ...STATUS.job, enabled: false } };
    expect(describeMusicData(off, true).text).toContain("Save settings to turn the fetch on");
    expect(describeMusicData(off, false).text).toContain("The fetch is off");
  });

  it("explains an early stop in plain words, and a library with no ids yet", () => {
    const limited = describeMusicData({ ...STATUS, job: { ...STATUS.job, last_error: "rate_limited" } }, true);
    expect(limited.tone).toBe("warn");
    expect(limited.text).toContain("asked for a pause");
    const unreachable = describeMusicData({ ...STATUS, job: { ...STATUS.job, last_error: "network: ConnectionError" } }, true);
    expect(unreachable.text).toContain("could not be reached");
    const noIds = describeMusicData({ ...STATUS, tracks_with_id: 0, tracks_asked: 0 }, true);
    expect(noIds.tone).toBe("warn");
    expect(noIds.text).toContain("MusicBrainz id");
  });

  it("lists what came back, leaving out what is empty", () => {
    expect(describeMusicDataCoverage(STATUS)).toBe(
      "198 tracks given genres · 44,073 set by hand and left alone · 980 artists with neighbours · 6,100 tracks with similar tracks",
    );
    expect(describeMusicDataCoverage({ tracks: 10 })).toBeNull();
  });
});
