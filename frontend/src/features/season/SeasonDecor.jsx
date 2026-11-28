import { memo, useLayoutEffect, useMemo, useRef, useState } from "react";

import { useTheme } from "../../contexts/ThemeContext";
import { duckGhost, scatter } from "../../theme/seasonDecor";
import { useSeasonKit } from "./useSeasonKit";

/**
 * The seasonal decorations, placed.
 *
 * theme/seasonDecor.js draws them (the same file as the phone's); these are
 * the few places the web puts them: beside the greeting on Home, along the
 * top of the player bar, on the corner of the first "For you" cover, and
 * the knob on the progress bar. That is the whole budget, on purpose.
 *
 * Nothing here takes a click or is read out: every layer is
 * `pointer-events: none` and `aria-hidden`. Each returns nothing when the
 * worn theme is a year-round colour or decorations are switched off in
 * Settings → Appearance.
 *
 * The markup set with `dangerouslySetInnerHTML` is built by seasonDecor.js
 * from numbers and its own paint; nothing a person typed reaches it.
 */

/** The theme's own colours, for the few shapes that take them: the page's tokens, so they follow the theme. */
const PALETTE = { accent: "var(--blue)", accent600: "var(--blue-600)", field: "var(--field)" };

/** The web's wide window draws a little larger than a phone. */
const WIDE = 1.45;

function Drawing({ width, height, inner }) {
  return <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} focusable="false" dangerouslySetInnerHTML={{ __html: inner }} />;
}

/**
 * A layer that learns its own size and draws into it. The drawing is made
 * again only when the layer is rendered again, and each one here is a
 * memoised component with next to no props: that is when the theme, the
 * switch or its own size changes.
 */
function Layer({ name, className = "", draw }) {
  const ref = useRef(null);
  const [box, setBox] = useState(null);

  useLayoutEffect(() => {
    const node = ref.current;
    if (!node) return undefined;
    const measure = () => {
      const next = { width: Math.round(node.clientWidth), height: Math.round(node.clientHeight) };
      setBox((current) => (current && current.width === next.width && current.height === next.height ? current : next));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const inner = box && box.width > 0 ? draw(box.width, box.height) : "";

  return (
    <div ref={ref} className={`season season--${name} ${className}`.trim()} data-season={name} aria-hidden="true">
      {inner ? <Drawing width={box.width} height={box.height} inner={inner} /> : null}
    </div>
  );
}

const SKY_LINE = -8;
const SKY_ROOM = 118;
const SKY_MIN_WIDTH = 260;
const SKY_SPOTS = [[0.4, 84], [0.69, 112], [0.89, 68]];

/**
 * Beside the greeting on Home, in the room to its right. A `hang` kit hangs
 * its line there, drawn no deeper than the greeting row so nothing reaches
 * the tiles below; the others leave three loose pieces. Too narrow a column
 * gets neither.
 */
export const SeasonSky = memo(function SeasonSky() {
  const kit = useSeasonKit();
  if (!kit) return null;
  return (
    <Layer
      name="sky"
      draw={(w) => {
        if (w < SKY_MIN_WIDTH) return "";
        if (kit.mode !== "hang") return scatter(kit, SKY_SPOTS.map(([across, down]) => [w * across, down]), 1.6);
        const k = Math.min(WIDE, SKY_ROOM / (kit.depth + 8));
        return kit.edge(0, w + 36, SKY_LINE, k);
      }}
    />
  );
});

const BAR_HEIGHT = 56;
const BAR_LIP = 4;

/**
 * Along the top of the player bar: a `sit` kit's edge, or the ground of a
 * kit that grows one. It starts just clear of the sidebar and runs off the
 * right-hand side.
 */
export const SeasonBar = memo(function SeasonBar() {
  const kit = useSeasonKit();
  if (!kit) return null;
  const drawn = kit.mode === "sit" ? kit.edge : kit.ground;
  if (!drawn) return null;
  return <Layer name="bar" draw={(w) => drawn(0, BAR_HEIGHT, w + 52, 0, WIDE, true)} />;
});

const SPILL = 26;

/**
 * On the top right corner of a cover, as a child of a box that wraps the
 * cover exactly. `inside` kits are printed in the corner and clipped to the
 * cover; the rest rest on it and may spill past, which `SPILL` leaves room
 * for.
 */
export const SeasonCorner = memo(function SeasonCorner({ radius = 8, scale = 1.2 }) {
  const kit = useSeasonKit();
  const worn = useTheme()?.theme?.id;
  if (!kit) return null;
  return (
    <Layer
      name="corner"
      draw={(w) => {
        const art = w - 2 * SPILL;
        if (art <= 0) return "";
        if (kit.inside) {
          return `<defs><clipPath id="season-cover-${worn}"><rect x="${SPILL}" y="${SPILL}" width="${art}" height="${art}" rx="${radius}"/></clipPath></defs><g clip-path="url(#season-cover-${worn})">${kit.corner(SPILL + art, SPILL, scale, -1, [SPILL, SPILL, art, radius])}</g>`;
        }
        return kit.corner(SPILL + art - 3 * scale, SPILL + 3 * scale, scale, -1, [SPILL, SPILL, art, radius]);
      }}
    />
  );
});

const GLYPH = 20;

/** One loose piece, where a section's icon would be. */
export const SeasonGlyph = memo(function SeasonGlyph() {
  const kit = useSeasonKit();
  const inner = useMemo(() => (kit ? kit.piece(GLYPH / 2, GLYPH / 2, 1.5, 0) : ""), [kit]);
  if (!kit) return null;
  return (
    <span className="season-glyph" data-season="glyph" aria-hidden="true">
      <Drawing width={GLYPH} height={GLYPH} inner={inner} />
    </span>
  );
});

const THUMB = { width: 64, height: 34, x: 48, y: 17 };

/** The knob on the progress bar: the kit's own. Its centre is `THUMB.x` from its left edge. */
export const SeasonThumb = memo(function SeasonThumb() {
  const kit = useSeasonKit();
  const inner = useMemo(() => (kit ? kit.thumb(THUMB.x, THUMB.y, 0.95, PALETTE) : ""), [kit]);
  if (!kit) return null;
  return (
    <span className="season-thumb" data-season="thumb" aria-hidden="true">
      <Drawing width={THUMB.width} height={THUMB.height} inner={inner} />
    </span>
  );
});

/**
 * A duck ghost peeking over an edge, Halloween only. It is drawn whole and
 * shown down to `peek`, so it reads as standing behind whatever edge its
 * box is set against. `className` places it.
 */
export const SeasonGhost = memo(function SeasonGhost({ size = 34, peek = 20, flip = 1, tilt = 0, className = "" }) {
  const kit = useSeasonKit();
  const worn = useTheme()?.theme?.id;
  const width = Math.round(size * 1.9);
  const height = Math.round(size * 1.3);
  const inner = useMemo(() => duckGhost(width / 2, size * 0.64, size, flip, tilt), [width, size, flip, tilt]);
  if (!kit || worn !== "halloween") return null;
  return (
    <span className={`season-ghost ${className}`.trim()} data-season="ghost" aria-hidden="true" style={{ width, height: peek, marginTop: -peek }}>
      <Drawing width={width} height={height} inner={inner} />
    </span>
  );
});
