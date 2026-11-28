/**
 * The decorations the calendar's themes draw. This file and seasonDecor.js
 * are the phone's word for word; only the import lines differ.
 */
import { describe, expect, it } from "vitest";

import { DECORATED, decorFor, diya, duckGhost, duckling, scatter } from "./seasonDecor";
import { DECOR_PAINT, GREEN_DECOR_PAINT, THEMES } from "./themes";

const pal = { accent: "#2F7CFF", accent600: "#1964E3", field: "#0A0C11" };
const HEX = /#[0-9a-fA-F]{6}\b/g;

function isGreen(hex) {
  const v = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(v.slice(i, i + 2), 16) / 255);
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const delta = max - min;
  if (delta === 0) return false;
  const s = delta / (1 - Math.abs(max + min - 1));
  const h = ((max === r ? ((g - b) / delta) % 6 : max === g ? (b - r) / delta + 2 : (r - g) / delta + 4) * 60 + 360) % 360;
  return h >= 70 && h <= 185 && s > 0.12;
}

/** Everything a kit can draw, as one string. */
function everything(id) {
  const kit = decorFor(id);
  let out = kit.mode === "hang" ? kit.edge(-10, 422, 6, 1) : kit.edge(15, 40, 382, 22, 1) + kit.edge(262, 40, 1200, 0, 1.45, true);
  if (kit.bottom) out += kit.edge(-8, 48, 428, 0, 1.25, false, true);
  if (kit.ground) out += kit.ground(15, 40, 382, 22, 1) + kit.ground(-8, 48, 428, 0, 1.25, false, true);
  out += kit.corner(280, 20, 1.4, -1, [20, 20, 260, 30]) + kit.corner(20, 20, 1, 1, [20, 20, 132, 14]);
  out += kit.thumb(48, 17, 1.15, pal) + scatter(kit, [[10, 10], [50, 30], [90, 20], [130, 60], [170, 40]]);
  return out;
}

describe("the seasonal decorations", () => {
  it("has a kit for every calendar theme and for no year-round colour", () => {
    expect([...DECORATED].sort()).toEqual(THEMES.filter((theme) => theme.kind !== "year").map((theme) => theme.id).sort());
    for (const theme of THEMES.filter((item) => item.kind === "year")) expect(decorFor(theme.id)).toBeNull();
    expect(decorFor("nope")).toBeNull();
  });

  it("answers the same four questions in every kit, with markup and nothing that is not a number", () => {
    for (const id of DECORATED) {
      const kit = decorFor(id);
      expect(["hang", "sit"]).toContain(kit.mode);
      const out = everything(id);
      expect([id, out.length > 200]).toEqual([id, true]);
      expect([id, /NaN|undefined|Infinity/.test(out)]).toEqual([id, false]);
      // Every tag opened is closed.
      const opened = (out.match(/<g[ >]/g) || []).length;
      const closed = (out.match(/<\/g>/g) || []).length;
      expect([id, opened]).toEqual([id, closed]);
    }
  });

  it("draws the same thing every time it is asked", () => {
    for (const id of DECORATED) expect(everything(id)).toBe(everything(id));
  });

  it("keeps green to Spring, Easter and St Patrick's", () => {
    const allowed = THEMES.filter((theme) => theme.green).map((theme) => theme.id);
    expect(allowed).toEqual(["spring", "easter", "stpatrick"]);
    for (const id of DECORATED) {
      if (allowed.includes(id)) continue;
      const greens = (everything(id).match(HEX) || []).filter(isGreen);
      expect([id, greens]).toEqual([id, []]);
    }
    // The paint that is green is named, and nothing else in the box is.
    for (const [name, value] of Object.entries(DECOR_PAINT)) {
      if (value.startsWith("#")) expect([name, isGreen(value)]).toEqual([name, GREEN_DECOR_PAINT.includes(name)]);
    }
    // The extras that are not kits are not green either.
    expect(((duckGhost(0, 0, 26) + diya(0, 0, 8) + duckling(0, 0, 5)).match(HEX) || []).filter(isGreen)).toEqual([]);
  });

  it("thins a card's edge away to nothing at both ends", () => {
    // Winter's drift on a 382-wide card: it starts and ends on the edge line itself.
    const path = /<path d="M([\d.-]+) ([\d.-]+) /.exec(decorFor("winter").edge(0, 36, 382, 16, 1));
    expect(Number(path[2])).toBeCloseTo(36, 1);
    expect(Number(path[1])).toBeGreaterThan(8);
  });

  it("is given a theme's colours where a shape takes them", () => {
    expect(decorFor("winter").thumb(0, 0, 1, pal)).toContain(pal.accent600);
    expect(decorFor("lunar").thumb(0, 0, 1, pal)).toContain(pal.field);
    expect(decorFor("musicday").thumb(0, 0, 1, pal)).toContain(pal.accent);
  });
});
