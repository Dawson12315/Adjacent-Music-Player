import { describe, expect, it } from "vitest";

import {
  dayLineFor,
  DEFAULT_THEME,
  easterSunday,
  effectiveTheme,
  isThemeId,
  nextMidnight,
  serverAccepts,
  THEME_IDS,
  themeById,
  themeForDate,
  THEMES,
  windowLabel,
} from "./themes";

const d = (month, day, year = 2026) => new Date(year, month - 1, day, 12);

describe("the catalogue", () => {
  it("has twenty-four themes, Adjacent first and default", () => {
    expect(THEMES).toHaveLength(24);
    expect(THEME_IDS[0]).toBe("adjacent");
    expect(DEFAULT_THEME).toBe("adjacent");
    expect(isThemeId("halloween")).toBe(true);
    expect(isThemeId("green")).toBe(false);
    expect(isThemeId("stpatrick")).toBe(true);
    expect(THEMES.filter((theme) => theme.kind === "year")).toHaveLength(10);
    expect(THEMES.filter((theme) => theme.kind !== "year")).toHaveLength(14);
    expect(themeById("nope").id).toBe("adjacent");
    expect(windowLabel(themeById("halloween"))).toBe("24 Oct – 31 Oct");
    expect(windowLabel(themeById("ember"))).toBe("");
  });
});

describe("themeForDate", () => {
  it("covers the whole year with the four seasons", () => {
    expect(themeForDate(d(1, 15)).id).toBe("winter");
    expect(themeForDate(d(3, 19)).id).toBe("winter");
    expect(themeForDate(d(3, 20)).id).toBe("spring");
    expect(themeForDate(d(6, 20)).id).toBe("spring");
    // Summer begins on 21 June, which is also Music Day; the season shows from the 22nd.
    expect(themeForDate(d(6, 22)).id).toBe("summer");
    expect(themeForDate(d(9, 21)).id).toBe("summer");
    expect(themeForDate(d(9, 22)).id).toBe("autumn");
    expect(themeForDate(d(11, 30)).id).toBe("autumn");
    expect(themeForDate(d(12, 1)).id).toBe("winter");
  });

  it("lets a holiday take over its season, and hands back after", () => {
    expect(themeForDate(d(10, 23)).id).toBe("autumn");
    expect(themeForDate(d(10, 24)).id).toBe("halloween");
    expect(themeForDate(d(10, 31)).id).toBe("halloween");
    expect(themeForDate(d(11, 1)).id).toBe("autumn");
    expect(themeForDate(d(12, 13)).id).toBe("winter");
    expect(themeForDate(d(12, 14)).id).toBe("festive");
    expect(themeForDate(d(12, 26)).id).toBe("festive");
    expect(themeForDate(d(12, 27)).id).toBe("winter");
    expect(themeForDate(d(12, 31)).id).toBe("newyear");
    expect(themeForDate(d(1, 1)).id).toBe("newyear");
    expect(themeForDate(d(1, 2)).id).toBe("winter");
    expect(themeForDate(d(2, 9)).id).toBe("winter");
    expect(themeForDate(d(2, 10)).id).toBe("valentine");
    expect(themeForDate(d(2, 14)).id).toBe("valentine");
    expect(themeForDate(d(2, 15)).id).toBe("winter");
  });

  it("moves the seasons six months south, and leaves the holidays where they are", () => {
    expect(themeForDate(d(1, 15), { southern: true }).id).toBe("summer");
    expect(themeForDate(d(7, 15), { southern: true }).id).toBe("winter");
    expect(themeForDate(d(4, 10), { southern: true }).id).toBe("autumn");
    expect(themeForDate(d(10, 10), { southern: true }).id).toBe("spring");
    expect(themeForDate(d(10, 31), { southern: true }).id).toBe("halloween");
    expect(themeForDate(d(12, 25), { southern: true }).id).toBe("festive");
  });
});

describe("effectiveTheme", () => {
  it("is the chosen theme unless the seasons are followed", () => {
    expect(effectiveTheme({ theme: "ember" }, d(10, 31)).id).toBe("ember");
    expect(effectiveTheme({ theme: "ember", seasonal: true }, d(10, 31)).id).toBe("halloween");
    expect(effectiveTheme({}, d(10, 31)).id).toBe("adjacent");
    expect(effectiveTheme({ theme: "adjacent", seasonal: true, southern: true }, d(1, 15)).id).toBe("summer");
  });
});

describe("the day line and the clock", () => {
  it("speaks on the day only", () => {
    expect(dayLineFor(d(10, 31))).toBe("Happy Halloween.");
    expect(dayLineFor(d(10, 30))).toBe("");
    expect(dayLineFor(d(12, 31))).toBe("Happy New Year.");
    expect(dayLineFor(d(1, 1))).toBe("Happy New Year.");
    expect(dayLineFor(d(2, 14))).toBe("Happy Valentine's Day.");
    expect(dayLineFor(d(2, 13))).toBe("");
  });

  it("knows the next local midnight", () => {
    const at = new Date(2026, 9, 31, 22, 15);
    const next = nextMidnight(at);
    expect(next.getDate()).toBe(1);
    expect(next.getMonth()).toBe(10);
    expect(next.getHours()).toBe(0);
  });
});

describe("the second set of themes", () => {
  it("labels a single day, and the coming dates of a day that moves", () => {
    expect(windowLabel(themeById("duckday"))).toBe("13 Jan");
    expect(windowLabel(themeById("stpatrick"))).toBe("17 Mar");
    expect(windowLabel(themeById("lunar"), d(11, 28, 2026))).toBe("6 Feb – 8 Feb");
    expect(windowLabel(themeById("easter"), d(11, 28, 2026))).toBe("26 Mar – 29 Mar");
    expect(windowLabel(themeById("diwali"), d(11, 1, 2026))).toBe("7 Nov – 9 Nov");
    expect(windowLabel(themeById("diwali"), d(11, 28, 2026))).toBe("28 Oct – 30 Oct");
    expect(windowLabel(themeById("lunar"), d(6, 1, 2040))).toBe("moves each year");
  });

  it("offers the second set of themes only to a server that knows them", () => {
    const added = THEMES.filter((theme) => theme.since).map((theme) => theme.id);
    expect(added.sort()).toEqual(["diwali", "duckday", "easter", "garnet", "glacier", "lunar", "midnight", "mocha", "musicday", "orchid", "stpatrick"]);
    expect(serverAccepts(themeById("garnet"), 19)).toBe(false);
    expect(serverAccepts(themeById("garnet"), 20)).toBe(true);
    expect(serverAccepts(themeById("garnet"), null)).toBe(false);
    // The first thirteen, Spring's new colour included, need nothing newer.
    expect(serverAccepts(themeById("spring"), 13)).toBe(true);
    expect(serverAccepts(themeById("halloween"), 0)).toBe(true);
  });

  it("keeps green to three calendar themes", () => {
    const green = THEMES.filter((theme) => theme.green);
    expect(green.map((theme) => theme.id)).toEqual(["spring", "easter", "stpatrick"]);
    expect(green.every((theme) => theme.kind !== "year")).toBe(true);
  });
});

describe("the days that move, and the days that fall together", () => {
  it("knows Easter Sunday", () => {
    expect(easterSunday(2026)).toEqual([4, 5]);
    expect(easterSunday(2027)).toEqual([3, 28]);
    expect(easterSunday(2030)).toEqual([4, 21]);
    expect(easterSunday(2038)).toEqual([4, 25]);
  });

  it("turns on each new day on its date and off again after", () => {
    expect(themeForDate(d(1, 13, 2027)).id).toBe("duckday");
    expect(themeForDate(d(1, 14, 2027)).id).toBe("winter");
    expect(themeForDate(d(3, 17, 2027)).id).toBe("stpatrick");
    expect(themeForDate(d(3, 18, 2027)).id).toBe("winter");
    expect(themeForDate(d(6, 21, 2027)).id).toBe("musicday");
    expect(themeForDate(d(6, 22, 2027)).id).toBe("summer");
    // Good Friday to Easter Monday, 2027.
    expect(themeForDate(d(3, 25, 2027)).id).toBe("spring");
    expect(themeForDate(d(3, 26, 2027)).id).toBe("easter");
    expect(themeForDate(d(3, 29, 2027)).id).toBe("easter");
    expect(themeForDate(d(3, 30, 2027)).id).toBe("spring");
    // Lunar New Year: the day and the two after.
    expect(themeForDate(d(2, 5, 2027)).id).toBe("winter");
    expect(themeForDate(d(2, 6, 2027)).id).toBe("lunar");
    expect(themeForDate(d(2, 8, 2027)).id).toBe("lunar");
    expect(themeForDate(d(2, 9, 2027)).id).toBe("winter");
    // Diwali: the day and one either side.
    expect(themeForDate(d(11, 7, 2026)).id).toBe("diwali");
    expect(themeForDate(d(11, 9, 2026)).id).toBe("diwali");
    expect(themeForDate(d(11, 10, 2026)).id).toBe("autumn");
  });

  it("gives a shared day to the shorter window", () => {
    // Diwali 2027 falls in Halloween week.
    expect(themeForDate(d(10, 27, 2027)).id).toBe("halloween");
    expect(themeForDate(d(10, 29, 2027)).id).toBe("diwali");
    expect(themeForDate(d(10, 31, 2027)).id).toBe("halloween");
    // Lunar New Year 2032 falls in Valentine's week.
    expect(themeForDate(d(2, 10, 2032)).id).toBe("valentine");
    expect(themeForDate(d(2, 11, 2032)).id).toBe("lunar");
    expect(themeForDate(d(2, 14, 2032)).id).toBe("valentine");
  });

  it("does not mark a moving day past the end of its table", () => {
    expect(themeForDate(d(2, 12, 2040)).id).toBe("valentine");
    expect(themeForDate(d(1, 26, 2040)).id).toBe("winter");
  });

  it("wishes the new days only to an app that is wearing them", () => {
    expect(dayLineFor(d(3, 28, 2027))).toBe("");
    expect(dayLineFor(d(3, 28, 2027), "easter")).toBe("Happy Easter.");
    expect(dayLineFor(d(2, 6, 2027), "lunar")).toBe("Happy Lunar New Year.");
    expect(dayLineFor(d(11, 8, 2026), "diwali")).toBe("Happy Diwali.");
    expect(dayLineFor(d(1, 13, 2027), "duckday")).toBe("Happy Duck Day.");
    expect(dayLineFor(d(3, 17, 2027), "stpatrick")).toBe("Happy St Patrick's Day.");
    expect(dayLineFor(d(6, 21, 2027), "musicday")).toBe("Happy Music Day.");
    expect(dayLineFor(d(6, 21, 2027), "summer")).toBe("");
    // The three that always spoke still speak to everyone.
    expect(dayLineFor(d(10, 31, 2027))).toBe("Happy Halloween.");
  });
});
