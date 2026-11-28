/**
 * The Adjacent mark.
 *
 * A real vector, at last — the previous logo was a 290 KB JPEG wrapped in an SVG
 * element, so it could not be recoloured, could not go monochrome, and looked soft at
 * favicon sizes.
 *
 * `tile` draws the app icon: the blue square, a record, and the duck on top of it — the
 * same artwork the favicon and the mobile client's launcher icon are drawn from, so the
 * three cannot drift apart.
 *
 * Without `tile` the duck stands alone, for use against an existing surface. That is
 * deliberately still a bare duck: it is what Ducking Good wears as its cover, and a
 * record inside a playlist tile would be a picture of a record, not a playlist.
 */

/**
 * The record. Near-black with a little blue in it rather than pure black, which against
 * the blue tile reads as a hole punched in the icon.
 */
import { createElement, useContext } from "react";

import { ThemeContext } from "../contexts/ThemeContext";

const WAX = "#0B0E14";

// Two grooves, not the half-dozen a real record has: at favicon size more rings stop
// reading as grooves and start reading as moiré.
const GROOVES = [11.6, 9.7];
/**
 * What the duck wears for the season, drawn in the duck's own coordinates
 * so a hat sits the same on the bare bird and on the tile. Accent-coloured
 * parts read `--blue`, which the theme redefines; the rest are fixed, as a
 * real hat's colours would be.
 */
const DRESSES = {
  crown: (
    <g>
      <circle cx="16.15" cy="7.05" r="1.6" fill="#F07CB0" />
      <circle cx="19.36" cy="5.9" r="1.73" fill="#D0B0FF" />
      <circle cx="22.56" cy="6.92" r="1.6" fill="#FFE08A" />
      <circle cx="16.15" cy="7.05" r=".58" fill="#FFF1C8" />
      <circle cx="19.36" cy="5.9" r=".64" fill="#FFF1C8" />
      <circle cx="22.56" cy="6.92" r=".58" fill="#F07CB0" />
    </g>
  ),
  shades: (
    <g>
      <circle cx="21.67" cy="11.28" r="2.56" fill="#0B0E14" />
      <path d="M13.33 9.23 L19.23 10.26" stroke="#0B0E14" strokeWidth="1.03" strokeLinecap="round" />
      <circle cx="20.9" cy="10.38" r=".64" fill="rgba(255,255,255,0.45)" />
    </g>
  ),
  scarf: (
    <g>
      <path d="M13.85 16.67c2.05 1.41 5.51 1.67 8.2.77" stroke="var(--blue)" strokeWidth="2.95" strokeLinecap="round" fill="none" />
      <path d="M15.13 17.95 L13.59 23.33" stroke="var(--blue)" strokeWidth="2.56" strokeLinecap="round" />
      <path d="M13.85 22.82 L13.33 24.62 M14.49 23.33 L14.74 25" stroke="var(--blue)" strokeWidth=".9" strokeLinecap="round" />
    </g>
  ),
  witch: (
    <g>
      <ellipse cx="19.36" cy="7.95" rx="7.18" ry="1.73" fill="#1B1528" />
      <path d="M15.51 7.95 L23.21 7.95 L20.64 -2.31 Z" fill="#1B1528" />
      <path d="M16.15 7.05 L22.56 7.05 L22.05 5.13 L16.79 5.13 Z" fill="var(--blue)" />
      <ellipse cx="19.36" cy="7.95" rx="7.18" ry="1.73" fill="none" stroke="rgba(255,255,255,0.18)" strokeWidth=".3" />
    </g>
  ),
  beanie: (
    <g>
      <path d="M13.59 8.97 Q19.23 0.26 25 8.97 Z" fill="var(--blue-600)" />
      <rect x="13.08" y="7.95" width="12.31" height="2.44" rx="1.15" fill="#F2F4F8" />
      <circle cx="19.36" cy="1.28" r="1.47" fill="#F2F4F8" />
    </g>
  ),
  santa: (
    <g>
      <path d="M14.23 8.46 L23.85 8.46 Q24.1 1.03 26.67 -1.54 Q20 1.28 14.23 8.46 Z" fill="#E8415A" />
      <rect x="13.46" y="7.31" width="11.28" height="2.56" rx="1.28" fill="#F2F4F8" />
      <circle cx="26.79" cy="-1.41" r="1.47" fill="#F2F4F8" />
    </g>
  ),
  party: (
    <g>
      <path d="M16.79 7.95 L22.44 7.95 L19.74 -1.28 Z" fill="var(--blue)" />
      <path d="M17.69 4.87 L21.54 4.87 M18.33 2.56 L20.9 2.56" stroke="#0B0E14" strokeWidth=".9" strokeOpacity=".35" />
      <circle cx="19.74" cy="-1.28" r="1.15" fill="#F2F4F8" />
      <circle cx="10.77" cy="3.59" r=".7" fill="#F07CB0" />
      <circle cx="29.23" cy="3.85" r=".7" fill="#7FB4FF" />
      <circle cx="27.05" cy=".13" r=".58" fill="var(--blue)" />
      <circle cx="9.23" cy="8.46" r=".58" fill="#A76BF0" />
    </g>
  ),
  heart: (
    <g>
      <path d="M10.77 6.03c0-1.41 1.15-2.44 2.44-2.44.9 0 1.54.51 1.92 1.15.38-.64 1.03-1.15 1.92-1.15 1.28 0 2.44 1.03 2.44 2.44 0 2.56-4.36 5-4.36 5S10.77 8.59 10.77 6.03Z" fill="var(--blue)" />
    </g>
  ),  // Easter: rabbit ears.
  ears: (
    <g>
      <ellipse cx="17.2" cy="4" rx="1.6" ry="4.4" transform="rotate(-14 17.2 7.6)" fill="#F2F4F8" />
      <ellipse cx="17.2" cy="4.5" rx=".72" ry="3" transform="rotate(-14 17.2 7.6)" fill="#F07CB0" />
      <ellipse cx="21.5" cy="3.8" rx="1.6" ry="4.4" transform="rotate(12 21.5 7.4)" fill="#F2F4F8" />
      <ellipse cx="21.5" cy="4.3" rx=".72" ry="3" transform="rotate(12 21.5 7.4)" fill="#F07CB0" />
    </g>
  ),
  // Music Day: headphones, the cup in the theme's own colour.
  headphones: (
    <g>
      <path d="M15.5 10.4 Q16.2 4.5 20.3 5.1 Q23.2 5.6 23.9 8.6" stroke="#F2F4F8" strokeWidth="1.3" strokeLinecap="round" fill="none" />
      <rect x="13.9" y="9.4" width="3.9" height="5.6" rx="1.7" fill="var(--blue)" />
      <rect x="14.95" y="10.6" width="1.8" height="3.2" rx=".9" fill="rgba(11,14,20,0.5)" />
    </g>
  ),
  // Diwali: a marigold garland.
  garland: (
    <g>
      <circle cx="13.9" cy="16.5" r="1.3" fill="#FF9A2E" />
      <circle cx="15.5" cy="17.6" r="1.3" fill="#FFD166" />
      <circle cx="17.3" cy="18.2" r="1.3" fill="#FF9A2E" />
      <circle cx="19.2" cy="18.3" r="1.3" fill="#FFD166" />
      <circle cx="20.9" cy="17.9" r="1.3" fill="#FF9A2E" />
      <circle cx="22.3" cy="17.2" r="1.3" fill="#FFD166" />
      <circle cx="13.9" cy="16.5" r=".42" fill="#B85338" />
      <circle cx="17.3" cy="18.2" r=".42" fill="#B85338" />
      <circle cx="20.9" cy="17.9" r=".42" fill="#B85338" />
    </g>
  ),
  // Duck Day: soap bubbles.
  bubbles: (
    <g>
      <circle cx="24.6" cy="3" r="2.3" fill="rgba(255,255,255,0.18)" stroke="rgba(255,255,255,0.8)" strokeWidth=".4" />
      <circle cx="28.3" cy="6.7" r="1.45" fill="rgba(255,255,255,0.18)" stroke="rgba(255,255,255,0.8)" strokeWidth=".4" />
      <circle cx="21.3" cy=".9" r="1.15" fill="rgba(255,255,255,0.18)" stroke="rgba(255,255,255,0.8)" strokeWidth=".4" />
      <circle cx="23.8" cy="2.2" r=".5" fill="rgba(255,255,255,0.9)" />
      <circle cx="27.8" cy="6.2" r=".32" fill="rgba(255,255,255,0.9)" />
    </g>
  ),
  // Lunar New Year: a red lantern.
  lantern: (
    <g>
      <path d="M11 -2.6 L11 1.4" stroke="#E8B43C" strokeWidth=".4" />
      <ellipse cx="11" cy="5" rx="3.1" ry="3.5" fill="#F2503C" />
      <ellipse cx="11" cy="5" rx="1.45" ry="3.5" fill="none" stroke="rgba(0,0,0,0.2)" strokeWidth=".3" />
      <rect x="9.3" y="1.1" width="3.4" height="1.05" rx=".3" fill="#FFD166" />
      <rect x="9.3" y="7.85" width="3.4" height="1.05" rx=".3" fill="#FFD166" />
      <path d="M11 8.9 L11 11.6 M10.3 9 L10.1 11 M11.7 9 L11.9 11" stroke="#FFD166" strokeWidth=".4" strokeLinecap="round" />
    </g>
  ),
  // St Patrick's: a green hat with a gold buckle. The one green dress, for the one day.
  hat: (
    <g>
      <path d="M15.9 7.7 L16.6 1.1 L22.2 1.1 L22.9 7.7 Z" fill="#5FBF6A" />
      <path d="M16.08 6 L22.72 6 L22.9 7.7 L15.9 7.7 Z" fill="#0B0E14" />
      <ellipse cx="19.4" cy="7.75" rx="6.3" ry="1.45" fill="#2F7F3C" />
      <rect x="18.3" y="5.55" width="2.2" height="2" rx=".25" fill="none" stroke="#FFD166" strokeWidth=".5" />
    </g>
  ),
};

/** The duck itself: tail flick, body, head, beak — in its own coordinates. */
const DUCK_SHAPES = [
  ["path", { d: "M3.4 20.6 L1 17.4 L5.2 17.9 Z", fill: "var(--yellow)" }],
  ["path", { d: "M4 20.8c0-3.5 4-6 9-6s9 2.5 9 6-4 6-9 6-9-2.5-9-6Z", fill: "var(--yellow)" }],
  ["circle", { cx: "19.2", cy: "12.4", r: "5.9", fill: "var(--yellow)" }],
  ["path", { d: "M24.4 10.9 L30.4 12.6 L24.4 14.6 Z", fill: "var(--orange)" }],
];

/**
 * How wide the outline is, in the duck's units: at a 44px cover that is
 * well under a pixel showing on each side — a pencil line, not a border.
 */
const OUTLINE_WIDTH = 1.4;

/**
 * `dress` names what the duck wears (see DRESSES); left out, it is whatever
 * the theme says, which is nothing on a year-round theme.
 *
 * `outline` draws a very thin dark line around the bird. Ducking Good's
 * cover asks for it when a theme is worn: yellow on Ember's orange or
 * Summer's sky has far less edge than yellow on the default blue, and the
 * cover is small. The line is a stroked copy of the silhouette underneath
 * the real one, so it only ever shows outside the duck — the three shapes'
 * overlaps stay seamless.
 */
export function DuckMark({ tile = false, className, title = "Adjacent", dress, outline = false }) {
  const theme = useContext(ThemeContext);
  const worn = dress === undefined ? theme?.dress ?? null : dress;
  const overlay = worn ? DRESSES[worn] || null : null;
  return (
    <svg
      className={className}
      viewBox="0 0 32 32"
      width="100%"
      height="100%"
      role="img"
      aria-label={title}
      focusable="false"
    >
      {tile && <rect width="32" height="32" rx="7.5" fill="var(--blue-600)" />}

      {tile && (
        <>
          <circle cx="16" cy="16" r="13.2" fill={WAX} />
          {GROOVES.map((r) => (
            <circle
              key={r}
              cx="16"
              cy="16"
              r={r}
              fill="none"
              stroke="rgba(255,255,255,0.12)"
              strokeWidth="0.14"
            />
          ))}
          <circle
            cx="16"
            cy="16"
            r="13.2"
            fill="none"
            stroke="rgba(255,255,255,0.18)"
            strokeWidth="0.2"
          />
        </>
      )}

      {/* Centred on the record when there is one, and a little smaller, so the grooves
          read around the bird instead of being covered by it. */}
      <g
        transform={
          tile ? "translate(5.638 5.611) scale(0.66)" : "translate(3.8 3.4) scale(0.78)"
        }
      >
        {outline && (
          <g
            data-outline=""
            fill={WAX}
            stroke={WAX}
            strokeWidth={OUTLINE_WIDTH}
            strokeLinejoin="round"
          >
            {DUCK_SHAPES.map(([shape, attrs], index) => createElement(shape, { ...attrs, key: index, fill: WAX }))}
          </g>
        )}
        {/* Tail flick, then body, then head — one silhouette from three shapes — then the beak. */}
        {DUCK_SHAPES.map(([shape, attrs], index) => createElement(shape, { ...attrs, key: index }))}
        {/* Punched through to whatever sits behind: the record when there is one, the
            page ground when the duck stands alone. */}
        <circle cx="20.6" cy="11" r="1.25" fill={tile ? WAX : "var(--field)"} />
        {overlay && <g data-dress={worn}>{overlay}</g>}
      </g>
    </svg>
  );
}
