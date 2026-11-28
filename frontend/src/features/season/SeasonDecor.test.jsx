import { render } from "@testing-library/react";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

const { theming } = vi.hoisted(() => ({ theming: { theme: { id: "winter" }, decor: { enabled: true } } }));
vi.mock("../../contexts/ThemeContext", () => ({ useTheme: () => theming }));

import { SeasonBar, SeasonCorner, SeasonGhost, SeasonGlyph, SeasonSky, SeasonThumb } from "./SeasonDecor";
import { GREEN_DECOR_PAINT, DECOR_PAINT, THEMES } from "../../theme/themes";

/**
 * jsdom lays nothing out, so every element is as wide as the test says.
 * A layer draws into the box it measures; with none it draws nothing.
 */
let box = { width: 800, height: 132 };
beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => box.width });
  Object.defineProperty(HTMLElement.prototype, "clientHeight", { configurable: true, get: () => box.height });
});
afterAll(() => {
  // The real ones are inherited from Element; taking these away brings them back.
  delete HTMLElement.prototype.clientWidth;
  delete HTMLElement.prototype.clientHeight;
});

beforeEach(() => {
  box = { width: 800, height: 132 };
  theming.theme = { id: "winter" };
  theming.decor = { enabled: true };
});

function Everything() {
  return (
    <div>
      <SeasonSky />
      <SeasonBar />
      <SeasonCorner />
      <SeasonGlyph />
      <SeasonThumb />
      <SeasonGhost />
    </div>
  );
}

/** What was placed, and whether each has a drawing in it. */
function placed(themeId) {
  theming.theme = { id: themeId };
  const { container, unmount } = render(<Everything />);
  const found = [...container.querySelectorAll("[data-season]")].map((node) => `${node.dataset.season}${node.querySelector("svg")?.innerHTML ? "" : ":empty"}`);
  const markup = container.innerHTML;
  unmount();
  return { found, markup };
}

describe("the seasonal decorations on the web", () => {
  it("lays a sitting kit along the player bar and leaves loose pieces beside the greeting", () => {
    expect(placed("winter").found).toEqual(["sky", "bar", "corner", "glyph", "thumb"]);
    // Spring's own edge is its grass: it grows on the bar too.
    expect(placed("spring").found).toEqual(["sky", "bar", "corner", "glyph", "thumb"]);
  });

  it("hangs a hanging kit beside the greeting and puts nothing on the bar", () => {
    expect(placed("festive").found).toEqual(["sky", "corner", "glyph", "thumb"]);
    // Easter hangs its eggs and grows grass as well.
    expect(placed("easter").found).toEqual(["sky", "bar", "corner", "glyph", "thumb"]);
  });

  it("draws the hanging line no deeper than the greeting row", () => {
    theming.theme = { id: "autumn" };
    const { container } = render(<SeasonSky />);
    // Autumn's branch is the deepest kit; every y it draws at stays inside the band.
    const ys = [...container.innerHTML.matchAll(/translate\(([\d.-]+) ([\d.-]+)\)/g)].map((match) => Number(match[2]));
    expect(ys.length).toBeGreaterThan(5);
    expect(Math.max(...ys)).toBeLessThan(132);
  });

  it("leaves a narrow column alone", () => {
    box = { width: 240, height: 132 };
    theming.theme = { id: "festive" };
    const { container } = render(<SeasonSky />);
    expect(container.querySelector("[data-season=sky] svg")).toBeNull();
  });

  it("lets the duck ghosts out for Halloween only", () => {
    expect(placed("halloween").found).toEqual(["sky", "corner", "glyph", "thumb", "ghost"]);
    for (const theme of THEMES.filter((item) => item.kind !== "year" && item.id !== "halloween")) {
      expect([theme.id, placed(theme.id).found.includes("ghost")]).toEqual([theme.id, false]);
    }
  });

  it("clips a printed corner to the cover", () => {
    theming.theme = { id: "halloween" };
    box = { width: 196, height: 196 };
    const { container } = render(<SeasonCorner radius={8} scale={1.2} />);
    const clip = container.querySelector("clipPath rect");
    // The layer spills 26px past the cover on every side; the clip is the cover itself.
    expect([clip.getAttribute("x"), clip.getAttribute("width"), clip.getAttribute("rx")]).toEqual(["26", "144", "8"]);
  });

  it("decorates every calendar theme and no year-round colour", () => {
    for (const theme of THEMES) {
      const { found } = placed(theme.id);
      if (theme.kind === "year") expect([theme.id, found]).toEqual([theme.id, []]);
      else {
        expect([theme.id, found.includes("sky"), found.includes("thumb")]).toEqual([theme.id, true, true]);
        expect([theme.id, found.filter((name) => name.endsWith(":empty"))]).toEqual([theme.id, []]);
      }
    }
  });

  it("draws nothing when the switch is off, or outside the provider", () => {
    theming.decor = { enabled: false };
    expect(placed("winter").found).toEqual([]);
    expect(placed("halloween").found).toEqual([]);
    theming.decor = undefined;
    expect(placed("festive").found).toEqual([]);
  });

  it("keeps out of the way: nothing is read out and nothing takes a click", () => {
    theming.theme = { id: "halloween" };
    const { container } = render(<Everything />);
    for (const node of container.querySelectorAll("[data-season]")) {
      expect([node.dataset.season, node.getAttribute("aria-hidden")]).toEqual([node.dataset.season, "true"]);
      expect(node.querySelector("a, button, [tabindex]")).toBeNull();
    }
  });

  it("takes the knob's colours from the page, so they follow the theme", () => {
    expect(placed("winter").markup).toContain("var(--blue-600)");
    expect(placed("musicday").markup).toContain("var(--blue)");
  });

  it("paints green only where a green theme is worn", () => {
    const greens = GREEN_DECOR_PAINT.map((name) => DECOR_PAINT[name]);
    const allowed = THEMES.filter((theme) => theme.green).map((theme) => theme.id);
    for (const theme of THEMES.filter((item) => item.kind !== "year")) {
      const { markup } = placed(theme.id);
      const used = greens.filter((hex) => markup.includes(hex));
      if (!allowed.includes(theme.id)) expect([theme.id, used]).toEqual([theme.id, []]);
    }
    expect(greens.some((hex) => placed("spring").markup.includes(hex))).toBe(true);
  });
});
