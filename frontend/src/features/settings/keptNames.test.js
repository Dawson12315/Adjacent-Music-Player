import { describe, expect, it } from "vitest";

import { describeKept, describeKeptName } from "./keptNames";

describe("the names kept from an older version", () => {
  it("says which name is shown and which the files give", () => {
    expect(describeKeptName({ field: "artist", shown: "Marlow Finch", in_files: "The Marlow Finch", tracks: 429 })).toBe(
      "Artist: Marlow Finch, in the files as The Marlow Finch · 429 songs",
    );
    expect(describeKeptName({ field: "album", shown: "salt", in_files: "Salt", tracks: 1 })).toBe(
      "Album: salt, in the files as Salt · 1 song",
    );
  });

  it("counts names and songs, and says nothing when there are none", () => {
    expect(describeKept(null)).toBeNull();
    expect(describeKept({ total: 0, tracks: 0, names: [] })).toBeNull();
    expect(describeKept({ total: 1, tracks: 1, names: [] })).toBe("1 name on 1 song");
    expect(describeKept({ total: 95, tracks: 2461, names: [] })).toBe("95 names on 2,461 songs");
  });
});
