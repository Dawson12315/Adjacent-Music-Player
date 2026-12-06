/**
 * The icon set.
 *
 * Replaces seven 1024px photographic PNGs — 6.5 MB in total, rendered at about 40px —
 * that spanned five unrelated colour families and mixed filled and outlined styles at
 * random. These are one geometric family: a 24px grid, 1.75 stroke, round caps and
 * joins, drawn in `currentColor` so they inherit whatever the surface needs.
 *
 * Solid glyphs (play, pause, the filled heart) are deliberate exceptions — a transport
 * control needs the visual weight.
 */

const STROKE = {
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.75,
  strokeLinecap: "round",
  strokeLinejoin: "round",
};

const SOLID = { fill: "currentColor", stroke: "none" };

const icons = {
  /* ---------- navigation ---------- */
  home: (
    <>
      <path {...STROKE} d="M3.5 10.5 12 3.5l8.5 7" />
      <path {...STROKE} d="M5.5 9.5v10h13v-10" />
      <path {...STROKE} d="M9.75 19.5v-5.25h4.5v5.25" />
    </>
  ),
  tracks: (
    <>
      <path {...STROKE} d="M9 18V5.5l10-2V16" />
      <circle {...STROKE} cx="6.75" cy="18" r="2.25" />
      <circle {...STROKE} cx="16.75" cy="16" r="2.25" />
    </>
  ),
  artists: (
    <>
      <circle {...STROKE} cx="12" cy="8" r="3.75" />
      <path {...STROKE} d="M4.75 20c0-3.5 3.25-5.75 7.25-5.75s7.25 2.25 7.25 5.75" />
    </>
  ),
  albums: (
    <>
      <circle {...STROKE} cx="12" cy="12" r="8.5" />
      <circle {...STROKE} cx="12" cy="12" r="2.75" />
    </>
  ),
  genres: (
    <>
      <path {...STROKE} d="M4 6.5h9M4 12h9M4 17.5h6" />
      <path {...STROKE} d="M17.5 17V8l3.5-.75" />
      <circle {...STROKE} cx="16" cy="17.5" r="1.75" />
    </>
  ),
  insights: (
    <>
      <path {...STROKE} d="M4 20V4" />
      <path {...STROKE} d="M4 20h16" />
      <path {...STROKE} d="M8 16.5v-4M12 16.5v-8M16 16.5v-6" />
    </>
  ),
  settings: (
    <>
      <path {...STROKE} d="M5 7.5h14M5 16.5h14" />
      <circle {...STROKE} cx="9.5" cy="7.5" r="2.25" />
      <circle {...STROKE} cx="15" cy="16.5" r="2.25" />
    </>
  ),

  /* ---------- transport ---------- */
  play: <path {...SOLID} d="M8 5.5v13l11-6.5z" />,
  pause: (
    <>
      <rect {...SOLID} x="7" y="5.5" width="3.5" height="13" rx="1.25" />
      <rect {...SOLID} x="13.5" y="5.5" width="3.5" height="13" rx="1.25" />
    </>
  ),
  previous: (
    <>
      <path {...SOLID} d="M18 6v12l-9-6z" />
      <rect {...SOLID} x="5" y="6" width="2.5" height="12" rx="1" />
    </>
  ),
  next: (
    <>
      <path {...SOLID} d="M6 6v12l9-6z" />
      <rect {...SOLID} x="16.5" y="6" width="2.5" height="12" rx="1" />
    </>
  ),
  shuffle: (
    <>
      <path {...STROKE} d="M3.5 7h3.2c1.4 0 2.2.8 3.1 2l4 6c.9 1.2 1.7 2 3.1 2h3.6" />
      <path {...STROKE} d="M3.5 17h3.2c1.4 0 2.2-.8 3.1-2" />
      <path {...STROKE} d="M14 9c.9-1.2 1.7-2 3.1-2h3.4" />
      <path {...STROKE} d="m18.2 4.6 2.3 2.4-2.3 2.4M18.2 14.6l2.3 2.4-2.3 2.4" />
    </>
  ),
  repeat: (
    <>
      <path {...STROKE} d="M6.5 8.5h11a2.5 2.5 0 0 1 2.5 2.5v1" />
      <path {...STROKE} d="M17.5 15.5h-11A2.5 2.5 0 0 1 4 13v-1" />
      <path {...STROKE} d="m8.6 6 -2.4 2.5L8.6 11M15.4 13l2.4 2.5-2.4 2.5" />
    </>
  ),
  // Radio is the duck: the mark's own bird, side on and facing right, beak
  // open, three sound arcs leaving it. One colour, like the rest of the set;
  // the eye is a hole, so it sits on any ground. The phone draws the twin.
  radio: (
    <>
      <g transform="translate(-0.4 5.8) scale(0.62)" fill="currentColor" stroke="none">
        <path d="M3.4 20.6 L1 17.4 L5.2 17.9 Z" />
        <path d="M4 20.8c0-3.5 4-6 9-6s9 2.5 9 6-4 6-9 6-9-2.5-9-6Z" />
        <path
          fillRule="evenodd"
          d="M25.1 12.4a5.9 5.9 0 1 1-11.8 0 5.9 5.9 0 0 1 11.8 0Z M21.85 11a1.25 1.25 0 1 1-2.5 0 1.25 1.25 0 0 1 2.5 0Z"
        />
        <path d="M24.3 10.6 L30.8 11.8 L24.6 12.4 Z" />
        <path d="M24.6 13.1 L29.6 14.25 L24.8 15.4 Z" />
      </g>
      <path {...STROKE} strokeWidth="1.45" d="M20.01 11.33A1.9 1.9 0 0 1 20.01 13.87" />
      <path {...STROKE} strokeWidth="1.45" d="M21.05 10.39A3.3 3.3 0 0 1 21.05 14.81" />
      <path {...STROKE} strokeWidth="1.45" d="M22.09 9.46A4.7 4.7 0 0 1 22.09 15.74" />
    </>
  ),
  queue: (
    <>
      <path {...STROKE} d="M4 7h11M4 12h11M4 17h7" />
      <path {...STROKE} d="M18 10v7.5" />
      <circle {...STROKE} cx="16.5" cy="18" r="1.5" />
    </>
  ),
  lyrics: (
    <>
      <path {...STROKE} d="M5 6h14M5 10h10M5 14h14M5 18h8" />
    </>
  ),
  volume: (
    <>
      <path {...STROKE} d="M4.5 9.5h3L11.5 6v12L7.5 14.5h-3z" />
      <path {...STROKE} d="M15 9.5a3.5 3.5 0 0 1 0 5M17.5 7a7 7 0 0 1 0 10" />
    </>
  ),
  volumeMute: (
    <>
      <path {...STROKE} d="M4.5 9.5h3L11.5 6v12L7.5 14.5h-3z" />
      <path {...STROKE} d="m15.5 9.5 4.5 5M20 9.5l-4.5 5" />
    </>
  ),
  heart: (
    <path
      {...STROKE}
      d="M12 19.5S4.5 15 4.5 9.9A3.9 3.9 0 0 1 12 8a3.9 3.9 0 0 1 7.5 1.9c0 5.1-7.5 9.6-7.5 9.6Z"
    />
  ),
  heartFilled: (
    <path
      {...SOLID}
      d="M12 19.5S4.5 15 4.5 9.9A3.9 3.9 0 0 1 12 8a3.9 3.9 0 0 1 7.5 1.9c0 5.1-7.5 9.6-7.5 9.6Z"
    />
  ),
  /* The DuckMark silhouette as a monochrome glyph — the like control wears it.
     The eye is a real evenodd cutout rather than a background-coloured dot, so
     the glyph holds up on any surface and under a glow. */
  duck: (
    <g transform="translate(0.7 0) scale(0.72)">
      <path {...SOLID} d="M3.4 20.6 1 17.4l4.2.5Z" />
      <path {...SOLID} d="M4 20.8c0-3.5 4-6 9-6s9 2.5 9 6-4 6-9 6-9-2.5-9-6Z" />
      <path
        {...SOLID}
        fillRule="evenodd"
        d="M13.3 12.4a5.9 5.9 0 1 0 11.8 0 5.9 5.9 0 1 0-11.8 0Zm6.05-1.4a1.25 1.25 0 1 0 2.5 0 1.25 1.25 0 1 0-2.5 0Z"
      />
      <path {...SOLID} d="m24.4 10.9 6 1.7-6 2Z" />
    </g>
  ),

  /* ---------- interface ---------- */
  search: (
    <>
      <circle {...STROKE} cx="11" cy="11" r="6.25" />
      <path {...STROKE} d="m16 16 4 4" />
    </>
  ),
  plus: <path {...STROKE} d="M12 5.5v13M5.5 12h13" />,
  close: <path {...STROKE} d="m6.5 6.5 11 11M17.5 6.5l-11 11" />,
  thumbUp: (
    <>
      <path {...STROKE} d="M7.5 10.5v9H4.8a.8.8 0 0 1-.8-.8v-7.4a.8.8 0 0 1 .8-.8h2.7Z" />
      <path {...STROKE} d="M7.5 10.5 11.6 4a1.9 1.9 0 0 1 3.4 1.4l-.7 3.6h4a1.9 1.9 0 0 1 1.9 2.2l-1.1 6.7a1.9 1.9 0 0 1-1.9 1.6H7.5" />
    </>
  ),
  thumbDown: (
    <>
      <path {...STROKE} d="M16.5 13.5v-9h2.7a.8.8 0 0 1 .8.8v7.4a.8.8 0 0 1-.8.8h-2.7Z" />
      <path {...STROKE} d="m16.5 13.5-4.1 6.5a1.9 1.9 0 0 1-3.4-1.4l.7-3.6h-4a1.9 1.9 0 0 1-1.9-2.2l1.1-6.7A1.9 1.9 0 0 1 6.8 4.5h9.7" />
    </>
  ),
  stop: <rect {...SOLID} x="6.5" y="6.5" width="11" height="11" rx="1.6" />,
  less: (
    <>
      <circle {...STROKE} cx="12" cy="12" r="7.5" />
      <path {...STROKE} d="M8.5 12h7" />
    </>
  ),
  more: (
    <>
      <circle {...SOLID} cx="6" cy="12" r="1.6" />
      <circle {...SOLID} cx="12" cy="12" r="1.6" />
      <circle {...SOLID} cx="18" cy="12" r="1.6" />
    </>
  ),
  chevronRight: <path {...STROKE} d="m9.5 5.5 6.5 6.5-6.5 6.5" />,
  chevronLeft: <path {...STROKE} d="M14.5 5.5 8 12l6.5 6.5" />,
  menu: <path {...STROKE} d="M4 7h16M4 12h16M4 17h16" />,
  refresh: (
    <>
      <path {...STROKE} d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3" />
      <path {...STROKE} d="M19.5 4v4h-4" />
    </>
  ),
  clock: (
    <>
      <circle {...STROKE} cx="12" cy="12" r="8" />
      <path {...STROKE} d="M12 7.5V12l3 2" />
    </>
  ),
  skip: (
    <>
      <path {...STROKE} d="M5 12h11" />
      <path {...STROKE} d="m12.5 8 4 4-4 4" />
      <path {...STROKE} d="M19.5 7v10" />
    </>
  ),
  sparkle: (
    <path
      {...STROKE}
      d="M12 4.5c0 3.6 1.9 5.5 5.5 5.5-3.6 0-5.5 1.9-5.5 5.5 0-3.6-1.9-5.5-5.5-5.5 3.6 0 5.5-1.9 5.5-5.5Z"
    />
  ),
  music: (
    <>
      <path {...STROKE} d="M9 17V6l9-1.75V15" />
      <circle {...STROKE} cx="6.75" cy="17.25" r="2.25" />
      <circle {...STROKE} cx="15.75" cy="15.25" r="2.25" />
    </>
  ),
  /* Device handoff: the record from the app mark with two arcs leaving it —
     "this music is going somewhere". The mobile set has the twin, path for path. */
  /* A watch: the case and the two ends of its strap. The phone draws the twin. */
  watch: (
    <>
      <rect {...STROKE} x="7" y="7" width="10" height="10" rx="2.75" />
      <path {...STROKE} d="M9 7l.6-3.5h4.8L15 7M9 17l.6 3.5h4.8L15 17" />
    </>
  ),
  handoff: (
    <>
      <circle {...STROKE} cx="10" cy="14" r="6.5" />
      <circle {...SOLID} cx="10" cy="14" r="1.2" />
      <path {...STROKE} d="M13.25 5.07A9.5 9.5 0 0 1 18.93 10.75" />
      <path {...STROKE} d="M14.28 2.25A12.5 12.5 0 0 1 21.75 9.72" />
    </>
  ),
};

export function Icon({ name, size = 20, className, title }) {
  const glyph = icons[name];

  if (!glyph) {
    return null;
  }

  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      width={size}
      height={size}
      role={title ? "img" : "presentation"}
      aria-label={title}
      aria-hidden={title ? undefined : "true"}
      focusable="false"
    >
      {glyph}
    </svg>
  );
}
