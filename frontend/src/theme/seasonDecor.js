/**
 * What the calendar's themes decorate the app with, as SVG.
 *
 * Every calendar theme has a small kit, and every kit answers the same
 * questions, so every screen asks them in the same few places:
 *
 *   edge     `hang` kits: edge(x1, x2, y, k) is one long shallow line across
 *            the top with pieces hanging from it at uneven lengths, longest
 *            in the middle; `depth` is how far below y the lowest of them
 *            reaches at k = 1, so a screen can leave it room or draw it
 *            smaller. `sit` kits: edge(x, y, w, rx, k, openEnd) lies
 *            along the top of a card at (x, y), w wide with corners of
 *            radius rx, and thins away to nothing at its ends.
 *   ground   some kits grow along the bottom too (Easter's grass); Spring's
 *            own edge is its ground (`bottom`).
 *   corner   corner(x, y, k, flip, box) on the top corner of a cover (flip
 *            -1 is the right-hand one). `inside` kits are printed in the
 *            corner and meant to be clipped to the cover; the rest rest on it.
 *   piece    piece(x, y, k, i): one small loose piece, the i-th of a few.
 *   thumb    thumb(x, y, k, pal): the knob on the progress bar.
 *
 * `k` is the size of one of the caller's pixels (1 on a phone, about 1.45 in
 * the web's wide window). `pal` carries the theme's own colours for the few
 * shapes that use them: { accent, accent600, field }. Everything returned is
 * SVG markup for inside an <svg>, in the caller's own coordinates.
 *
 * The budget is deliberately small: one edge, one corner, a handful of loose
 * pieces and the knob. This file is the web's and the phone's word for word;
 * its paint is DECOR_PAINT in themes.js, and nothing here names a colour.
 */
import { DECOR_PAINT as D } from "./themes";

const f = (n) => String(Math.round(n * 100) / 100);
const rad = (deg) => (deg * Math.PI) / 180;
const cyc = (seq, i) => seq[((i % seq.length) + seq.length) % seq.length];
const g = (x, y, inner, deg = 0, s = 1, op = null) =>
  `<g transform="translate(${f(x)} ${f(y)}) rotate(${f(deg)}) scale(${f(s)})"${op === null ? "" : ` opacity="${op}"`}>${inner}</g>`;

/** A small repeatable random source, so a drift of snow is the same drift every time. */
function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ---- the pieces ---------------------------------------------------------------

function flower(x, y, r, petal, centre, deg = 0) {
  let p = "";
  for (let a = -90; a < 270; a += 72) p += `<circle cx="${f(Math.cos(rad(a)) * r * 0.6)}" cy="${f(Math.sin(rad(a)) * r * 0.6)}" r="${f(r * 0.5)}" fill="${petal}"/>`;
  return g(x, y, `${p}<circle r="${f(r * 0.34)}" fill="${centre}"/>`, deg);
}
const petalShape = (x, y, s, deg, c, op = 1) => g(x, y, `<ellipse rx="${f(s * 0.5)}" ry="${f(s)}" fill="${c}"/>`, deg, 1, op);
function leaf(x, y, s, deg, c, op = 1) {
  return g(
    x,
    y,
    `<path d="M0 ${f(-s)} C ${f(s * 0.8)} ${f(-s * 0.45)} ${f(s * 0.75)} ${f(s * 0.5)} 0 ${f(s)} C ${f(-s * 0.75)} ${f(s * 0.5)} ${f(-s * 0.8)} ${f(-s * 0.45)} 0 ${f(-s)} Z" fill="${c}"/>` +
      `<path d="M0 ${f(-s * 0.7)} L0 ${f(s * 1.25)}" stroke="${D.vein}" stroke-width="${f(Math.max(0.6, s * 0.1))}" stroke-linecap="round"/>`,
    deg,
    1,
    op
  );
}
function snowflake(x, y, r, c, op = 1) {
  const arm = `<path d="M0 ${f(-r)} L0 ${f(r)} M${f(-r * 0.28)} ${f(-r * 0.62)} L0 ${f(-r * 0.38)} L${f(r * 0.28)} ${f(-r * 0.62)} M${f(-r * 0.28)} ${f(r * 0.62)} L0 ${f(r * 0.38)} L${f(r * 0.28)} ${f(r * 0.62)}" stroke="${c}" stroke-width="${f(Math.max(0.8, r * 0.17))}" stroke-linecap="round" fill="none"/>`;
  return g(x, y, `${arm}<g transform="rotate(60)">${arm}</g><g transform="rotate(120)">${arm}</g>`, 0, 1, op);
}
function bat(x, y, s, c, deg = 0, op = 1) {
  const wing = `<path d="M0 ${f(-s * 0.18)} C ${f(s * 0.2)} ${f(-s * 0.62)} ${f(s * 0.55)} ${f(-s * 0.6)} ${f(s * 0.66)} ${f(-s * 0.2)} C ${f(s * 0.86)} ${f(-s * 0.5)} ${f(s * 1.12)} ${f(-s * 0.36)} ${f(s * 1.2)} ${f(s * 0.06)} C ${f(s)} ${f(-s * 0.08)} ${f(s * 0.86)} ${f(s * 0.02)} ${f(s * 0.8)} ${f(s * 0.26)} C ${f(s * 0.62)} ${f(s * 0.08)} ${f(s * 0.48)} ${f(s * 0.14)} ${f(s * 0.4)} ${f(s * 0.36)} C ${f(s * 0.28)} ${f(s * 0.16)} ${f(s * 0.1)} ${f(s * 0.2)} 0 ${f(s * 0.44)} Z" fill="${c}"/>`;
  const ears = `<path d="M${f(-s * 0.16)} ${f(-s * 0.2)} L${f(-s * 0.12)} ${f(-s * 0.5)} L0 ${f(-s * 0.3)} L${f(s * 0.12)} ${f(-s * 0.5)} L${f(s * 0.16)} ${f(-s * 0.2)} Z" fill="${c}"/>`;
  return g(x, y, `${wing}<g transform="scale(-1 1)">${wing}</g>${ears}`, deg, 1, op);
}
function cobweb(x, y, s, c, flip = 1, op = 0.42) {
  const angles = [0, 30, 60, 90];
  let d = "";
  for (const a of angles) d += `M0 0 L${f(flip * s * Math.cos(rad(a)))} ${f(s * Math.sin(rad(a)))} `;
  for (const k of [0.34, 0.62, 0.9]) {
    const pts = angles.map((a) => [flip * s * k * Math.cos(rad(a)), s * k * Math.sin(rad(a))]);
    d += `M${f(pts[0][0])} ${f(pts[0][1])} `;
    for (let i = 0; i < pts.length - 1; i += 1) d += `Q${f(((pts[i][0] + pts[i + 1][0]) / 2) * 0.86)} ${f(((pts[i][1] + pts[i + 1][1]) / 2) * 0.86)} ${f(pts[i + 1][0])} ${f(pts[i + 1][1])} `;
  }
  return g(x, y, `<path d="${d}" stroke="${c}" stroke-width="${f(Math.max(0.7, s * 0.016))}" fill="none" stroke-linecap="round"/>`, 0, 1, op);
}
function pumpkin(x, y, s, face = true) {
  const body = [[-0.42, D.pumpkinDeep], [0.42, D.pumpkinDeep], [0, D.pumpkin]].map(([dx, c]) => `<ellipse cx="${f(dx * s)}" rx="${f(s * 0.42)}" ry="${f(s * 0.66)}" fill="${c}"/>`).join("");
  const stem = `<path d="M${f(-s * 0.06)} ${f(-s * 0.6)} Q0 ${f(-s * 0.95)} ${f(s * 0.2)} ${f(-s * 0.98)}" stroke="${D.stem}" stroke-width="${f(s * 0.16)}" stroke-linecap="round" fill="none"/>`;
  const eyes = face
    ? `<path d="M${f(-s * 0.36)} ${f(-s * 0.05)} L${f(-s * 0.2)} ${f(-s * 0.3)} L${f(-s * 0.06)} ${f(-s * 0.05)} Z M${f(s * 0.06)} ${f(-s * 0.05)} L${f(s * 0.2)} ${f(-s * 0.3)} L${f(s * 0.36)} ${f(-s * 0.05)} Z M${f(-s * 0.34)} ${f(s * 0.16)} Q0 ${f(s * 0.5)} ${f(s * 0.34)} ${f(s * 0.16)} Q0 ${f(s * 0.3)} ${f(-s * 0.34)} ${f(s * 0.16)} Z" fill="${D.brim}"/>`
    : "";
  return g(x, y, stem + body + eyes);
}
function sun(x, y, r, c, c2, rays = 10) {
  let lines = "";
  const step = Math.floor(360 / rays);
  for (let i = 0, a = 0; a < 360; i += 1, a += step) {
    const far = i % 2 === 0 ? 1.75 : 1.55;
    lines += `<path d="M${f(Math.cos(rad(a)) * r * 1.3)} ${f(Math.sin(rad(a)) * r * 1.3)} L${f(Math.cos(rad(a)) * r * far)} ${f(Math.sin(rad(a)) * r * far)}" stroke="${c2}" stroke-width="${f(Math.max(1, r * 0.16))}" stroke-linecap="round"/>`;
  }
  return g(x, y, `${lines}<circle r="${f(r)}" fill="${c}"/>`);
}
const sparkle = (x, y, r, c, deg = 0, op = 1) => g(x, y, `<path d="M0 ${f(-r)} Q0 0 ${f(r)} 0 Q0 0 0 ${f(r)} Q0 0 ${f(-r)} 0 Q0 0 0 ${f(-r)} Z" fill="${c}"/>`, deg, 1, op);
function star(x, y, r, c, deg = 0) {
  const pts = [];
  for (let i = 0; i < 10; i += 1) {
    const rr = i % 2 === 0 ? r : r * 0.45;
    pts.push(`${f(Math.cos(rad(i * 36 - 90)) * rr)},${f(Math.sin(rad(i * 36 - 90)) * rr)}`);
  }
  return g(x, y, `<polygon points="${pts.join(" ")}" fill="${c}"/>`, deg);
}
function firework(x, y, r, cols, op = 1) {
  let out = "";
  for (let i = 0; i < 12; i += 1) {
    const a = i * 30;
    const c = cyc(cols, i);
    const ca = Math.cos(rad(a));
    const sa = Math.sin(rad(a));
    const k = i % 2 === 0 ? 1 : 0.78;
    out += `<path d="M${f(ca * r * 0.3)} ${f(sa * r * 0.3)} L${f(ca * r * k)} ${f(sa * r * k)}" stroke="${c}" stroke-width="${f(Math.max(0.9, r * 0.05))}" stroke-linecap="round"/><circle cx="${f(ca * r * (k + 0.1))}" cy="${f(sa * r * (k + 0.1))}" r="${f(Math.max(0.8, r * 0.045))}" fill="${c}"/>`;
  }
  return g(x, y, out, 0, 1, op);
}
const confetti = (x, y, s, deg, c, op = 1) => g(x, y, `<rect x="${f(-s * 0.5)}" y="${f(-s * 0.22)}" width="${f(s)}" height="${f(s * 0.44)}" rx="${f(s * 0.1)}" fill="${c}"/>`, deg, 1, op);
const HEART = "M0 0.62 C-0.9 0 -1 -0.72 -0.5 -0.92 C-0.22 -1.02 0 -0.82 0 -0.6 C0 -0.82 0.22 -1.02 0.5 -0.92 C1 -0.72 0.9 0 0 0.62 Z";
const heart = (x, y, s, c, deg = 0, op = 1) => g(x, y, `<path d="${HEART}" fill="${c}"/>`, deg, s, op);
const bubble = (x, y, r, op = 1) =>
  g(x, y, `<circle r="${f(r)}" fill="${D.bubbleFill}" stroke="${D.bubbleEdge}" stroke-width="${f(Math.max(0.7, r * 0.14))}"/><circle cx="${f(-r * 0.36)}" cy="${f(-r * 0.36)}" r="${f(r * 0.2)}" fill="${D.shine}"/>`, 0, 1, op);
/** A duckling, facing right (flip -1 for left). */
export function duckling(x, y, s, flip = 1) {
  return `<g transform="translate(${f(x)} ${f(y)}) scale(${f(flip * s)} ${f(s)})"><ellipse cx="-0.2" cy="0.1" rx="1" ry="0.66" fill="${D.duck}"/><circle cx="0.62" cy="-0.6" r="0.56" fill="${D.duck}"/><path d="M1.1 -0.72 L1.72 -0.56 L1.1 -0.36 Z" fill="${D.bill}"/><circle cx="0.76" cy="-0.72" r="0.11" fill="${D.ink}"/></g>`;
}
const lantern = (x, y, s) =>
  g(
    x,
    y,
    `<ellipse rx="0.86" ry="1" fill="${D.vermilion}"/><ellipse rx="0.4" ry="1" fill="none" stroke="${D.rib}" stroke-width="0.08"/><rect x="-0.5" y="-1.2" width="1" height="0.3" rx="0.08" fill="${D.gold}"/><rect x="-0.5" y="0.9" width="1" height="0.3" rx="0.08" fill="${D.gold}"/><path d="M0 1.2 L0 2 M-0.22 1.22 L-0.28 1.8 M0.22 1.22 L0.28 1.8" stroke="${D.gold}" stroke-width="0.12" stroke-linecap="round"/>`,
    0,
    s
  );
const egg = (x, y, s, c, c2, deg = 0) =>
  g(
    x,
    y,
    `<ellipse rx="0.74" ry="1" fill="${c}"/><path d="M-0.7 -0.2 L-0.42 0.02 L-0.14 -0.2 L0.14 0.02 L0.42 -0.2 L0.7 0.02" stroke="${c2}" stroke-width="0.14" fill="none" stroke-linejoin="round" stroke-linecap="round"/><circle cx="-0.26" cy="0.48" r="0.1" fill="${c2}"/><circle cx="0.26" cy="0.48" r="0.1" fill="${c2}"/><circle cy="-0.58" r="0.1" fill="${c2}"/>`,
    deg,
    s
  );
const note = (x, y, s, c, deg = 0, op = 1) =>
  g(x, y, `<ellipse cx="-0.3" cy="0.72" rx="0.42" ry="0.3" transform="rotate(-20 -0.3 0.72)" fill="${c}"/><path d="M0.08 0.66 L0.08 -0.9 Q0.5 -0.5 0.86 -0.36" stroke="${c}" stroke-width="0.2" fill="none" stroke-linecap="round"/>`, deg, s, op);
/** A small oil lamp, lit. */
export const diya = (x, y, s) =>
  g(
    x,
    y,
    `<path d="M0 -1.5 C0.42 -1 0.42 -0.56 0 -0.34 C-0.42 -0.56 -0.42 -1 0 -1.5 Z" fill="${D.marigold}"/><path d="M0 -1.1 C0.2 -0.86 0.2 -0.64 0 -0.5 C-0.2 -0.64 -0.2 -0.86 0 -1.1 Z" fill="${D.butter}"/><path d="M-1 -0.3 Q0 1 1 -0.3 Q0 -0.02 -1 -0.3 Z" fill="${D.terracotta}"/><path d="M-1 -0.3 Q0 -0.02 1 -0.3" stroke="${D.gold}" stroke-width="0.14" fill="none"/>`,
    0,
    s
  );
function marigold(x, y, r, c = D.marigold, c2 = D.gold) {
  let p = "";
  for (let a = 0; a < 360; a += 45) p += `<circle cx="${f(Math.cos(rad(a)) * r * 0.62)}" cy="${f(Math.sin(rad(a)) * r * 0.62)}" r="${f(r * 0.42)}" fill="${c}"/>`;
  return g(x, y, `${p}<circle r="${f(r * 0.52)}" fill="${c2}"/>`);
}
function rangoli(x, y, r, flip = 1) {
  let out = "";
  for (const [k, c, n] of [[1, D.rani, 5], [0.72, D.gold, 4], [0.44, D.violet, 3]]) {
    for (let i = 0; i < n; i += 1) out += `<g transform="rotate(${f((90 * (i + 0.5)) / n)})"><ellipse cx="${f(r * k * 0.74)}" rx="${f(r * 0.22)}" ry="${f(r * 0.1)}" fill="${c}" opacity="0.92"/></g>`;
    out += `<path d="M${f(r * k)} 0 A${f(r * k)} ${f(r * k)} 0 0 1 0 ${f(r * k)}" stroke="${c}" stroke-width="${f(Math.max(0.7, r * 0.02))}" fill="none" opacity="0.7"/>`;
  }
  return `<g transform="translate(${f(x)} ${f(y)}) scale(${flip} 1)">${out}<circle r="${f(r * 0.16)}" fill="${D.marigold}"/></g>`;
}
const bow = (x, y, s, c, c2) =>
  g(x, y, `<path d="M0 0 L-1.1 -0.62 Q-1.3 0 -1.1 0.62 Z M0 0 L1.1 -0.62 Q1.3 0 1.1 0.62 Z" fill="${c}"/><path d="M-0.12 0.1 L-0.62 1.3 L-0.2 1.1 L0 0.3 L0.2 1.1 L0.62 1.3 L0.12 0.1 Z" fill="${c2}"/><circle r="0.26" fill="${c2}"/>`, 0, s);
const bauble = (x, y, r, c) =>
  g(
    x,
    y,
    `<rect x="${f(-r * 0.3)}" y="${f(-r * 1.3)}" width="${f(r * 0.6)}" height="${f(r * 0.42)}" rx="${f(r * 0.1)}" fill="${D.goldDeep}"/><circle r="${f(r)}" fill="${c}"/><ellipse cx="${f(-r * 0.36)}" cy="${f(-r * 0.38)}" rx="${f(r * 0.2)}" ry="${f(r * 0.32)}" transform="rotate(35 ${f(-r * 0.36)} ${f(-r * 0.38)})" fill="${D.gleam}"/>`
  );
function spider(x, y, s, c) {
  let legs = "";
  for (const sx of [-1, 1]) for (const dy of [-0.5, -0.1, 0.3, 0.7]) legs += `<path d="M0 0 Q${f(sx * s * 0.9)} ${f(dy * s - s * 0.5)} ${f(sx * s * 1.25)} ${f(dy * s + s * 0.35)}" stroke="${c}" stroke-width="${f(Math.max(0.6, s * 0.14))}" fill="none" stroke-linecap="round"/>`;
  return g(x, y, `${legs}<circle r="${f(s * 0.58)}" fill="${c}"/><circle cy="${f(-s * 0.66)}" r="${f(s * 0.34)}" fill="${c}"/>`);
}
function shamrock(x, y, s, c, leaves = 3, stem = true, deg = 0, op = 1) {
  const angles = leaves === 3 ? [0, 120, 240] : [45, 135, 225, 315];
  const body = angles.map((a) => `<g transform="rotate(${a}) translate(0 ${f(-s * 0.26)}) scale(${f(s * 0.64)})"><path d="${HEART}" transform="translate(0 -0.3)" fill="${c}"/></g>`).join("");
  const st = stem ? `<path d="M0 0 Q${f(s * 0.14)} ${f(s * 0.7)} ${f(-s * 0.22)} ${f(s * 1.28)}" stroke="${c}" stroke-width="${f(Math.max(0.7, s * 0.14))}" fill="none" stroke-linecap="round"/>` : "";
  return g(x, y, st + body, deg, 1, op);
}
const coin = (x, y, r) => g(x, y, `<circle r="${f(r)}" fill="${D.gold}"/><circle r="${f(r * 0.72)}" fill="none" stroke="${D.goldDeep}" stroke-width="${f(Math.max(0.5, r * 0.14))}"/>`);
/**
 * A small ghost of a duck: a sheet with a bill. Draw it before whatever it
 * hides behind, so only its top half shows.
 */
export function duckGhost(x, y, s, flip = 1, deg = 0, op = 0.94) {
  const body = `<path d="M${f(-s * 0.5)} ${f(s * 0.62)} L${f(-s * 0.5)} ${f(-s * 0.12)} A${f(s * 0.5)} ${f(s * 0.5)} 0 0 1 ${f(s * 0.5)} ${f(-s * 0.12)} L${f(s * 0.5)} ${f(s * 0.62)} L${f(s * 0.3)} ${f(s * 0.44)} L${f(s * 0.12)} ${f(s * 0.62)} L${f(-s * 0.08)} ${f(s * 0.44)} L${f(-s * 0.28)} ${f(s * 0.62)} Z" fill="${D.bone}"/>`;
  const bill = `<path d="M${f(s * 0.42)} ${f(-s * 0.1)} L${f(s * 0.86)} ${f(s * 0.02)} L${f(s * 0.42)} ${f(s * 0.16)} Z" fill="${D.bill}"/>`;
  const eyes = `<circle cx="${f(-s * 0.06)}" cy="${f(-s * 0.18)}" r="${f(s * 0.075)}" fill="${D.brim}"/><circle cx="${f(s * 0.24)}" cy="${f(-s * 0.18)}" r="${f(s * 0.075)}" fill="${D.brim}"/>`;
  return `<g transform="translate(${f(x)} ${f(y)}) rotate(${f(deg)}) scale(${flip} 1)" opacity="${op}">${bill}${body}${eyes}</g>`;
}

// ---- shapes that lie along an edge, and things that hang from one line ---------------

/** A smooth curve through the points (Catmull-Rom, written as cubic Béziers); no leading M. */
function smooth(pts) {
  let out = "";
  for (let i = 0; i < pts.length - 1; i += 1) {
    const p0 = pts[Math.max(i - 1, 0)];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const p3 = pts[Math.min(i + 2, pts.length - 1)];
    out += `C${f(p1[0] + (p2[0] - p0[0]) / 6)} ${f(p1[1] + (p2[1] - p0[1]) / 6)} ${f(p2[0] - (p3[0] - p1[0]) / 6)} ${f(p2[1] - (p3[1] - p1[1]) / 6)} ${f(p2[0])} ${f(p2[1])} `;
  }
  return out;
}
function ease(a, b, x) {
  const t = Math.max(0, Math.min(1, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
}
/** 1 along the middle, easing to nothing at the ends, so a shape never stops with a cut. */
const taper = (u, edge = 0.16, openEnd = false) => ease(0, edge, u) * (openEnd ? 1 : ease(0, edge, 1 - u));
const wobble = (u, seed = 0) =>
  0.5 + 0.28 * Math.sin(2 * Math.PI * (1.7 * u + seed)) + 0.16 * Math.sin(2 * Math.PI * (4.3 * u + seed * 2.1)) + 0.06 * Math.sin(2 * Math.PI * (9.1 * u + seed * 3.3));
/** Points along a straight top edge: [x, y, normal x, normal y, how far along 0..1]. */
function runTop(x1, x2, y, step = 4) {
  const n = Math.max(8, Math.floor((x2 - x1) / step));
  const run = [];
  for (let i = 0; i <= n; i += 1) run.push([x1 + ((x2 - x1) * i) / n, y, 0, -1, i / n]);
  return run;
}
/** Along the top edge of a rounded box, round its corner and a little way down the side. */
function runCorner(bx, by, bw, rx, along, down, flip = -1) {
  let pts = [];
  for (let i = 0; i < 13; i += 1) pts.push([bx + bw - rx - along * (1 - i / 12), by, 0, -1]);
  for (let i = 1; i < 13; i += 1) {
    const a = rad(-90 + (90 * i) / 12);
    pts.push([bx + bw - rx + rx * Math.cos(a), by + rx + rx * Math.sin(a), Math.cos(a), Math.sin(a)]);
  }
  for (let i = 1; i < 9; i += 1) pts.push([bx + bw, by + rx + (down * i) / 8, 1, 0]);
  if (flip > 0) pts = pts.map(([x, y, nx, ny]) => [2 * bx + bw - x, y, -nx, ny]);
  const lens = [0];
  for (let i = 1; i < pts.length; i += 1) lens.push(lens[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
  return pts.map(([x, y, nx, ny], i) => [x, y, nx, ny, lens[i] / lens[lens.length - 1]]);
}
/** A closed shape lying on the sampled edge: `thick` out from it, `lip` over it. [path, its outer line]. */
function cap(run, thick, lip) {
  const outer = run.map(([x, y, nx, ny, u]) => [x + nx * thick(u), y + ny * thick(u)]);
  const inner = run.map(([x, y, nx, ny, u]) => [x - nx * lip(u), y - ny * lip(u)]).reverse();
  return [`M${f(outer[0][0])} ${f(outer[0][1])} ${smooth(outer)}L${f(inner[0][0])} ${f(inner[0][1])} ${smooth(inner)}Z`, `M${f(outer[0][0])} ${f(outer[0][1])} ${smooth(outer)}`];
}
/** The straight part of a card's top edge, clear of its rounded corners. */
function edgeRun(x, y, w, rx, k, openEnd) {
  const inset = Math.max(rx * 0.8, 6 * k);
  return runTop(x + inset, x + w - (openEnd ? 0 : inset), y, 4 * k);
}
/**
 * One long shallow curve from (x1, y) to (x2, y), with pieces hanging from it
 * at uneven lengths, longest near the middle. `piece(x, y, i)` draws one;
 * `drops` is a repeating list of thread lengths.
 */
function hang(x1, x2, y, k, piece, drops, spacing, line, { lw = 1, sag = 15, thread = null, lo = 0.17, hi = 0.83 } = {}) {
  const cx = (x1 + x2) / 2;
  const cy = y + 2 * sag * k;
  const pt = (t) => [(1 - t) ** 2 * x1 + 2 * (1 - t) * t * cx + t * t * x2, (1 - t) ** 2 * y + 2 * (1 - t) * t * cy + t * t * y];
  let out = `<path d="M${f(x1)} ${f(y)} Q${f(cx)} ${f(cy)} ${f(x2)} ${f(y)}" stroke="${line}" stroke-width="${f(lw * k)}" fill="none" stroke-linecap="round"/>`;
  const n = Math.max(3, Math.round(((x2 - x1) * (hi - lo)) / (spacing * k)));
  for (let i = 0; i < n; i += 1) {
    const t = lo + ((hi - lo) * (i + 0.5)) / n;
    const [px, py] = pt(t);
    const d = cyc(drops, i) * k * (0.22 + 0.78 * Math.sin(Math.PI * t) ** 1.6);
    if (d > 0.5) out += `<path d="M${f(px)} ${f(py)} L${f(px)} ${f(py + d)}" stroke="${thread || line}" stroke-width="${f(0.7 * k)}" stroke-linecap="round"/>`;
    out += piece(px, py + d, i);
  }
  return out;
}
/** Two soft layers of water along a card's top edge. [svg, the run, the front layer's height]. */
function water(x, y, w, rx, k, openEnd, back, front, crestB = 36, crestF = 25) {
  const run = edgeRun(x, y, w, rx, k, openEnd);
  const length = run[run.length - 1][0] - run[0][0];
  const tb = (u) => taper(u, 0.14, openEnd) * (4.6 + 2.2 * Math.sin((2 * Math.PI * u * length) / (crestB * k) + 0.6)) * k;
  const tf = (u) => taper(u, 0.14, openEnd) * (2.9 + 1.7 * Math.sin((2 * Math.PI * u * length) / (crestF * k) + 2.2)) * k;
  const lip = (u) => taper(u, 0.14, openEnd) * 1.3 * k;
  const [db] = cap(run, tb, lip);
  const [df, line] = cap(run, tf, lip);
  return [`<path d="${db}" fill="${back}" opacity="0.42"/><path d="${df}" fill="${front}" opacity="0.9"/><path d="${line}" stroke="${D.white}" stroke-width="${f(0.9 * k)}" fill="none" stroke-linecap="round" opacity="0.6"/>`, run, tf];
}
/**
 * Grass growing up from the line y. `ends`: "both" thins away at each end (on
 * a card), "left" only at the left (the web's player bar), "none" runs off
 * both sides. Flowers sprout from it unless `flowers` is off; `nest` puts
 * something in behind the two front rows of blades.
 */
function grass(x1, x2, y, k, ends = "both", seed = 3, flowers = true, nest = null) {
  const rnd = rng(seed);
  const length = x2 - x1;
  const env = ends === "none" ? () => 1 : (u) => taper(u, 0.12, ends === "left");
  let out = "";
  const rows = [[D.grassDeep, 7.5, 8.5, 3.4, 0.95], [D.grass, 5.5, 7, 3.0, 1], [D.lily, 4, 5.5, 3.8, 1]];
  rows.forEach(([colour, hmin, hvar, step, op], row) => {
    let x = x1 + rnd() * step * k;
    while (x < x2) {
      const u = (x - x1) / length;
      const h = env(u) * (hmin + hvar * rnd()) * k;
      const w = (1.5 + 0.7 * rnd()) * k;
      const lean = (rnd() - 0.5) * 6 * k;
      if (h > 1.2 * k) out += `<path d="M${f(x - w)} ${f(y + 1.2 * k)} Q${f(x + lean * 0.25)} ${f(y - h * 0.55)} ${f(x + lean)} ${f(y - h)} Q${f(x + lean * 0.6 + w * 0.5)} ${f(y - h * 0.45)} ${f(x + w)} ${f(y + 1.2 * k)} Z" fill="${colour}" opacity="${op}"/>`;
      x += step * k * (0.75 + 0.5 * rnd());
    }
    if (row === 0 && nest) out += nest(x1, x2, y, k, env);
  });
  if (flowers) {
    const cols = [[D.blossom, D.straw], [D.snow, D.straw], [D.lilac, D.cream], [D.straw, D.coral]];
    const n = Math.max(3, Math.round(length / (52 * k)));
    for (let i = 0; i < n; i += 1) {
      const u = (i + 0.5 + (rnd() - 0.5) * 0.5) / n;
      const lift = rnd();
      const sway = rnd();
      const size = rnd();
      if (env(u) < 0.75) continue;
      const fx = x1 + length * u;
      const h = (15 + 9 * lift) * k;
      const lean = (sway - 0.5) * 5 * k;
      const [petal, centre] = cyc(cols, i);
      out += `<path d="M${f(fx)} ${f(y)} Q${f(fx + lean * 0.2)} ${f(y - h * 0.6)} ${f(fx + lean)} ${f(y - h)}" stroke="${D.grassDeep}" stroke-width="${f(k)}" fill="none" stroke-linecap="round"/>` + flower(fx + lean, y - h, (3.6 + 1.4 * size) * k, petal, centre, i * 31);
    }
  }
  return out;
}
/** A tapering bough along a curve: thick at b, thin at the tip. [svg, point at t]. */
function limb(b, c, tip, w0, w1, k) {
  const pt = (t) => [(1 - t) ** 2 * b[0] + 2 * (1 - t) * t * c[0] + t * t * tip[0], (1 - t) ** 2 * b[1] + 2 * (1 - t) * t * c[1] + t * t * tip[1]];
  const normal = (t) => {
    const dx = 2 * (1 - t) * (c[0] - b[0]) + 2 * t * (tip[0] - c[0]);
    const dy = 2 * (1 - t) * (c[1] - b[1]) + 2 * t * (tip[1] - c[1]);
    const l = Math.hypot(dx, dy) || 1;
    return [-dy / l, dx / l];
  };
  const wid = (t) => (w0 * (1 - t) ** 1.25 + w1) * k;
  const ts = Array.from({ length: 25 }, (_, i) => i / 24);
  const up = ts.map((t) => [pt(t)[0] + (normal(t)[0] * wid(t)) / 2, pt(t)[1] + (normal(t)[1] * wid(t)) / 2]);
  const dn = ts.map((t) => [pt(t)[0] - (normal(t)[0] * wid(t)) / 2, pt(t)[1] - (normal(t)[1] * wid(t)) / 2]).reverse();
  const under = [...dn].reverse();
  return [
    `<path d="M${f(up[0][0])} ${f(up[0][1])} ${smooth(up)}L${f(dn[0][0])} ${f(dn[0][1])} ${smooth(dn)}Z" fill="${D.bark}"/><path d="M${f(under[0][0])} ${f(under[0][1])} ${smooth(under)}" stroke="${D.barkLight}" stroke-width="${f(0.8 * k)}" fill="none" opacity="0.5"/>`,
    pt,
  ];
}
/**
 * A tree branch reaching down into the screen from the top left: a bough with
 * one fork, the last leaves still on its twigs and a few just let go. It
 * comes in under the status bar and stays clear of the top corners.
 */
function branch(x1, x2, y, k) {
  const cols = [D.rust, D.amber, D.maple];
  const span = x2 - x1;
  const [main, pt] = limb([x1 - 12 * k, y - 1 * k], [x1 + span * 0.36, y + 35 * k], [x1 + span * 0.76, y + 38 * k], 9.4, 1.2, k);
  const f0 = pt(0.44);
  const [fork, fpt] = limb(f0, [f0[0] + span * 0.07, f0[1] + 17 * k], [f0[0] + span * 0.2, f0[1] + 25 * k], 4.3, 0.9, k);
  let twigs = "";
  let leaves = "";
  const twig = (p, ln, ang, i) => {
    const a = rad(ang);
    const ex = p[0] + Math.cos(a) * ln * k;
    const ey = p[1] + Math.sin(a) * ln * k;
    const mx = (p[0] + ex) / 2 - 2.5 * k;
    const my = (p[1] + ey) / 2 - 1.5 * k;
    twigs += `<path d="M${f(p[0])} ${f(p[1])} Q${f(mx)} ${f(my)} ${f(ex)} ${f(ey)}" stroke="${D.bark}" stroke-width="${f(1.9 * k)}" fill="none" stroke-linecap="round"/>`;
    leaves += leaf(ex + 0.5 * k, ey + 6.4 * k, cyc([7.6, 8.4, 7], i) * k, 180 + cyc([16, -12, -22, 8, -14, 20], i), cyc(cols, i));
    if (i % 2 === 0) leaves += leaf(mx - 5 * k, my + 4 * k, 5.8 * k, 210 + cyc([-22, 28, -12], i), cyc(cols, i + 1));
  };
  [[0.58, 14, 80], [0.72, 16, 68], [0.86, 12, 84]].forEach(([t, ln, ang], i) => twig(pt(t), ln, ang, i));
  [[0.5, 12, 76], [0.86, 10, 62]].forEach(([t, ln, ang], i) => twig(fpt(t), ln, ang, i + 3));
  const tip = pt(1);
  const ftip = fpt(1);
  const knot = pt(0.34);
  leaves += leaf(tip[0] + 5.5 * k, tip[1] + 3 * k, 7.4 * k, 110, cols[1]) + leaf(ftip[0] + 4 * k, ftip[1] + 5 * k, 7 * k, 134, cols[0]) + leaf(knot[0] + 1 * k, knot[1] + 8 * k, 6 * k, 168, cols[2]);
  // The ones that have just let go, still close under the bough.
  const fall = [[0.3, 66, 5.4, 298], [0.2, 52, 5, 42], [0.62, 30, 4.6, 320]].map(([fx, fy, fs, deg], i) => leaf(x1 + span * fx, y + fy * k, fs * k, deg, cyc(cols, i + 2), 0.92)).join("");
  return main + fork + twigs + leaves + fall;
}

// ---- the kits -----------------------------------------------------------------------

const KITS = {
  spring: () => {
    const cols = [D.blossom, D.lilac, D.straw];
    return {
      mode: "sit",
      bottom: true,
      edge: (x, y, w, rx, k, openEnd = false, full = false) => {
        if (full) return grass(x, x + w, y, k, "none", 3);
        const inset = Math.max(rx * 0.8, 6 * k);
        return grass(x + inset, x + w - (openEnd ? 0 : inset), y, k, openEnd ? "left" : "both", 3);
      },
      corner: (x, y, k, flip) =>
        `<path d="M${f(x)} ${f(y)} q${f(flip * 14 * k)} ${f(16 * k)} ${f(flip * 40 * k)} ${f(14 * k)} M${f(x + flip * 18 * k)} ${f(y + 13 * k)} q${f(flip * 4 * k)} ${f(12 * k)} ${f(flip * 14 * k)} ${f(18 * k)}" stroke="${D.branch}" stroke-width="${f(1.6 * k)}" fill="none" stroke-linecap="round"/>` +
        leaf(x + flip * 21 * k, y + 20 * k, 4.2 * k, flip * 122, D.grass) +
        leaf(x + flip * 33 * k, y + 8 * k, 3.8 * k, flip * 72, D.lily) +
        flower(x + flip * 12 * k, y + 9 * k, 6 * k, cols[0], D.cream) +
        flower(x + flip * 40 * k, y + 14 * k, 6.6 * k, cols[1], D.cream, 20) +
        flower(x + flip * 31 * k, y + 31 * k, 5.4 * k, cols[2], D.blossom, 40) +
        flower(x + flip * 26 * k, y + 14 * k, 4 * k, D.cream, cols[0]),
      piece: (x, y, k, i) => petalShape(x, y, 4.2 * k, 35 + i * 53, cyc([D.blossom, D.lilac, D.cream], i), 0.9),
      thumb: (x, y, k) => flower(x, y, 7.2 * k, D.blossom, D.straw),
    };
  },
  summer: () => ({
    mode: "sit",
    edge: (x, y, w, rx, k, openEnd = false) => water(x, y, w, rx, k, openEnd, D.sky, D.sea)[0],
    corner: (x, y, k, flip) => sun(x + flip * 14 * k, y + 14 * k, 11 * k, D.straw, D.coral, 12),
    piece: (x, y, k, i) => sparkle(x, y, (3.2 + (i % 3)) * k, cyc([D.straw, D.cream, D.coral], i), i * 20, 0.9),
    thumb: (x, y, k) => sun(x, y, 5 * k, D.straw, D.coral, 8),
  }),
  autumn: () => {
    const cols = [D.rust, D.amber, D.maple];
    return {
      mode: "hang",
      depth: 98,
      edge: (x1, x2, y, k) => branch(x1, x2, y, k),
      corner: (x, y, k, flip) => leaf(x + flip * 26 * k, y + 8 * k, 11 * k, flip * 68, cols[1]) + leaf(x + flip * 10 * k, y + 22 * k, 10 * k, flip * 18, cols[2]) + leaf(x + flip * 12 * k, y + 8 * k, 12.5 * k, flip * 42, cols[0]),
      piece: (x, y, k, i) => leaf(x, y, 5.2 * k, 25 + i * 67, cyc(cols, i), 0.92),
      thumb: (x, y, k) => leaf(x, y - 1 * k, 7.6 * k, 38, D.rust),
    };
  },
  halloween: () => ({
    mode: "hang",
    depth: 56,
    inside: true,
    edge: (x1, x2, y, k) =>
      hang(x1, x2, y, k, (px, py, i) => (i % 3 === 1 ? spider(px, py + 3 * k, 3.4 * k, D.spider) : bat(px, py + 6.4 * k, 8 * k, D.violet, 180)), [2, 24, 3, 4, 17, 2], 62, D.thread, { lw: 0.9, thread: D.thread }),
    corner: (x, y, k, flip) => cobweb(x, y, 54 * k, D.bone, flip, 0.5),
    piece: (x, y, k, i) => bat(x, y, (5 + (i % 2) * 2) * k, D.violet, cyc([-12, 10, 4], i), 0.85),
    thumb: (x, y, k) => pumpkin(x, y + 0.5 * k, 8.4 * k),
  }),
  winter: () => {
    const drift = (run, k, seed, big = 1, openEnd = false, edge = 0.16) => {
      const th = (u) => taper(u, edge, openEnd) * (3.4 + 4.8 * wobble(u, seed)) * k * big;
      const lip = (u) => taper(u, edge, openEnd) * (1.2 + 1.2 * wobble(u, seed + 0.37)) * k;
      const [d] = cap(run, th, lip);
      const [shade] = cap(run, (u) => th(u) * 0.3, lip);
      return `<path d="${d}" fill="${D.snow}"/><path d="${shade}" fill="${D.ice}" opacity="0.6"/>`;
    };
    return {
      mode: "sit",
      edge: (x, y, w, rx, k, openEnd = false) => drift(edgeRun(x, y, w, rx, k, openEnd), k, 0.08, 1, openEnd),
      // Needs the cover's own box: the snow wraps round its corner.
      corner: (x, y, k, flip, box) => {
        const [bx, by, bw, rx] = box;
        return drift(runCorner(bx, by, bw, rx, bw * 0.4, bw * 0.16, flip), k, 0.21, 1.15, false, 0.2) + snowflake(x + flip * 26 * k, y + 26 * k, 4.6 * k, D.ice, 0.85);
      },
      piece: (x, y, k, i) => snowflake(x, y, (3.6 + (i % 3) * 1.2) * k, cyc([D.snow, D.ice], i), 0.85),
      thumb: (x, y, k, pal) => `<circle cx="${f(x)}" cy="${f(y)}" r="${f(8 * k)}" fill="${D.snow}"/>` + snowflake(x, y, 5.2 * k, pal.accent600),
    };
  },
  festive: () => {
    const cols = [D.crimson, D.gold, D.snow];
    return {
      mode: "hang",
      depth: 60,
      edge: (x1, x2, y, k) =>
        hang(
          x1,
          x2,
          y,
          k,
          (px, py, i) => {
            if (i % 5 === 2) return star(px, py + 5 * k, 6.2 * k, D.gold);
            const r = cyc([5.6, 6.8, 4.8], i) * k;
            return bauble(px, py + r * 1.3, r, cyc(cols, i));
          },
          [5, 17, 9, 24, 7, 14, 20],
          44,
          D.goldDeep,
          { lw: 0.9 }
        ),
      corner: (x, y, k, flip) =>
        `<path d="M${f(x + flip * 34 * k)} ${f(y)} L${f(x)} ${f(y + 34 * k)}" stroke="${D.crimson}" stroke-width="${f(5 * k)}" stroke-linecap="butt"/><path d="M${f(x + flip * 34 * k)} ${f(y)} L${f(x)} ${f(y + 34 * k)}" stroke="${D.gold}" stroke-width="${f(1.1 * k)}"/>` +
        bow(x + flip * 17 * k, y + 17 * k, 9 * k, D.crimson, D.gold),
      piece: (x, y, k, i) => sparkle(x, y, (3 + (i % 3) * 1.1) * k, cyc([D.gold, D.snow, D.crimson], i), 0, 0.92),
      thumb: (x, y, k) => star(x, y, 8.4 * k, D.gold),
    };
  },
  newyear: () => {
    const cols = [D.gold, D.snow, D.sky, D.gold, D.blossom];
    return {
      mode: "hang",
      depth: 58,
      edge: (x1, x2, y, k) =>
        hang(x1, x2, y, k, (px, py, i) => sparkle(px, py + 4 * k, cyc([5.4, 7.6, 4.4, 6.4], i) * k, cyc(cols, i)) + `<circle cx="${f(px)}" cy="${f(py + 4 * k)}" r="${f(1.2 * k)}" fill="${D.snow}"/>`, [4, 20, 9, 26, 6, 15, 23, 11], 34, D.goldDeep, { lw: 0.8 }),
      corner: (x, y, k, flip) => firework(x + flip * 16 * k, y + 14 * k, 22 * k, [D.gold, D.sky, D.blossom]) + firework(x + flip * 44 * k, y + 34 * k, 11 * k, [D.violet, D.snow], 0.9),
      piece: (x, y, k, i) => confetti(x, y, 6.4 * k, i * 49, cyc([D.gold, D.sky, D.violet, D.blossom, D.snow], i), 0.95),
      thumb: (x, y, k) => sparkle(x, y, 9 * k, D.gold) + `<circle cx="${f(x)}" cy="${f(y)}" r="${f(2.2 * k)}" fill="${D.snow}"/>`,
    };
  },
  valentine: () => {
    const cols = [D.rose, D.blush];
    return {
      mode: "hang",
      depth: 54,
      edge: (x1, x2, y, k) => hang(x1, x2, y, k, (px, py, i) => heart(px, py + 5 * k, cyc([6.4, 5, 7.4, 4.6], i) * k, cyc(cols, i), cyc([-10, 8, 0], i)), [4, 16, 8, 22, 6, 13], 42, D.blushThread, { lw: 0.9 }),
      corner: (x, y, k, flip) => heart(x + flip * 15 * k, y + 16 * k, 12 * k, D.rose, flip * 14) + heart(x + flip * 34 * k, y + 11 * k, 7 * k, D.blush, -flip * 12) + heart(x + flip * 12 * k, y + 37 * k, 5.4 * k, D.blush, flip * 20),
      piece: (x, y, k, i) => heart(x, y, (3.4 + (i % 3) * 1.2) * k, cyc(cols, i), cyc([-14, 10, 0], i), 0.9),
      thumb: (x, y, k) => heart(x, y + 1 * k, 8 * k, D.rose),
    };
  },
  duckday: () => ({
    mode: "sit",
    edge: (x, y, w, rx, k, openEnd = false) => {
      const [svg, run, tf] = water(x, y, w, rx, k, openEnd, D.sky, D.water, 40, 28);
      const length = run[run.length - 1][0] - run[0][0];
      const n = Math.max(3, Math.round(length / (96 * k)));
      let out = svg;
      for (let i = 0; i < n; i += 1) {
        const u = 0.16 + ((openEnd ? 0.8 : 0.7) * (i + 0.5)) / n;
        out += duckling(run[0][0] + length * u, y - tf(u) - 3 * k, (i % 3 === 1 ? 6.2 : 5) * k);
      }
      return out;
    },
    corner: (x, y, k, flip) => [[12, 10, 9], [29, 7, 6], [20, 26, 5.5], [36, 21, 4], [8, 30, 3.4], [44, 9, 3]].map(([dx, dy, r]) => bubble(x + flip * dx * k, y + dy * k, r * k)).join(""),
    piece: (x, y, k, i) => bubble(x, y, (3 + (i % 4) * 1.3) * k, 0.9),
    thumb: (x, y, k) => duckling(x - 1 * k, y + 2 * k, 7.6 * k),
  }),
  lunar: () => ({
    mode: "hang",
    depth: 62,
    edge: (x1, x2, y, k) => hang(x1, x2, y, k, (px, py, i) => lantern(px, py + cyc([6.4, 7.6], i) * 1.2 * k, cyc([6.4, 7.6], i) * k), [3, 13, 6, 18, 4, 10], 58, D.goldDeep),
    corner: (x, y, k, flip) =>
      `<path d="M${f(x)} ${f(y + 4 * k)} q${f(flip * 16 * k)} ${f(-2 * k)} ${f(flip * 38 * k)} ${f(8 * k)}" stroke="${D.branch}" stroke-width="${f(1.7 * k)}" fill="none" stroke-linecap="round"/>` +
      flower(x + flip * 18 * k, y + 4 * k, 5.4 * k, D.blossom, D.gold) +
      flower(x + flip * 36 * k, y + 11 * k, 4.6 * k, D.blush, D.gold, 30) +
      `<path d="M${f(x + flip * 12 * k)} ${f(y + 5 * k)} L${f(x + flip * 12 * k)} ${f(y + 16 * k)}" stroke="${D.goldDeep}" stroke-width="${f(0.9 * k)}"/>` +
      lantern(x + flip * 12 * k, y + 26 * k, 8.4 * k),
    piece: (x, y, k, i) => flower(x, y, (3.8 + (i % 2)) * k, cyc([D.blossom, D.blush], i), D.gold, i * 31),
    thumb: (x, y, k, pal) =>
      `<circle cx="${f(x)}" cy="${f(y)}" r="${f(8 * k)}" fill="${D.gold}"/><circle cx="${f(x)}" cy="${f(y)}" r="${f(6.2 * k)}" fill="none" stroke="${D.goldDeep}" stroke-width="${f(0.9 * k)}"/><rect x="${f(x - 2.2 * k)}" y="${f(y - 2.2 * k)}" width="${f(4.4 * k)}" height="${f(4.4 * k)}" rx="${f(0.5 * k)}" fill="${pal.field}"/>`,
  }),
  easter: () => {
    const cols = [D.lilacEgg, D.blossom, D.butter, D.sky, D.lily];
    const nest = (x1, x2, y, k, env) => {
      const length = x2 - x1;
      const n = Math.max(3, Math.round(length / (74 * k)));
      let out = "";
      for (let i = 0; i < n; i += 1) {
        const u = (i + 0.5 + cyc([0.12, -0.1, 0.06], i)) / n;
        if (env(u) < 0.8) continue;
        const s = cyc([6.6, 5.6, 7.2], i) * k;
        out += egg(x1 + length * u, y - s * 0.62, s, cyc(cols, i + 1), D.cream, cyc([-16, 12, 22, -8], i));
      }
      return out;
    };
    return {
      mode: "hang",
      depth: 58,
      ground: (x, y, w, rx, k, openEnd = false, full = false) => {
        if (full) return grass(x, x + w, y, k, "none", 9, false, nest);
        const inset = Math.max(rx * 0.8, 6 * k);
        return grass(x + inset, x + w - (openEnd ? 0 : inset), y, k, openEnd ? "left" : "both", 9, false, nest);
      },
      edge: (x1, x2, y, k) => hang(x1, x2, y, k, (px, py, i) => egg(px, py + 7 * k, cyc([7, 6, 7.8], i) * k, cyc(cols, i), D.cream, cyc([-6, 5, 0], i)), [4, 15, 8, 21, 6, 12], 46, D.cream, { lw: 0.9 }),
      corner: (x, y, k, flip) => egg(x + flip * 13 * k, y + 16 * k, 11 * k, cols[0], D.cream, flip * -12) + egg(x + flip * 33 * k, y + 14 * k, 9 * k, cols[2], D.blossom, flip * 14) + egg(x + flip * 23 * k, y + 30 * k, 8 * k, cols[1], D.cream, flip * 28),
      piece: (x, y, k, i) => egg(x, y, (4 + (i % 2)) * k, cyc(cols, i), D.cream, cyc([-20, 15, 40], i)),
      thumb: (x, y, k) => egg(x, y, 8.4 * k, D.butter, D.blossom, 12),
    };
  },
  musicday: () => {
    const cols = [D.stage, D.pink, D.electric];
    return {
      mode: "sit",
      inside: true,
      edge: (x, y, w, rx, k, openEnd = false) => {
        const run = edgeRun(x, y, w, rx, k, openEnd);
        const x1 = run[0][0];
        const x2 = run[run.length - 1][0];
        const rnd = rng(7);
        const bw = 3.6 * k;
        const n = Math.floor((x2 - x1) / (bw + 3 * k));
        let out = "";
        for (let i = 0; i < n; i += 1) {
          const u = (i + 0.5) / n;
          const e = taper(u, 0.26, openEnd);
          const h = Math.max(bw, e * (3 + 14 * Math.abs(Math.sin((u * (x2 - x1)) / (26 * k) + 0.6)) * (0.55 + 0.45 * rnd())) * k);
          out += `<rect x="${f(x1 + (x2 - x1) * u - bw / 2)}" y="${f(y - h)}" width="${f(bw)}" height="${f(h + 0.6 * k)}" rx="${f(bw / 2)}" fill="${cols[Math.min(2, Math.floor(u * 3))]}" opacity="${f(0.3 + 0.65 * e)}"/>`;
        }
        return out;
      },
      corner: (x, y, k, flip) =>
        [[18, cols[1], 1], [31, cols[0], 0.85], [44, cols[2], 0.7]].map(([r, c, o]) => `<circle cx="${f(x)}" cy="${f(y)}" r="${f(r * k)}" stroke="${c}" stroke-width="${f(2.2 * k)}" fill="none" opacity="${o}"/>`).join("") + note(x + flip * 17 * k, y + 16 * k, 6 * k, D.snow),
      piece: (x, y, k, i) => note(x, y, (6 + (i % 2) * 2) * k, cyc(cols, i), cyc([-12, 8, 0], i), 0.95),
      thumb: (x, y, k, pal) =>
        `<circle cx="${f(x)}" cy="${f(y)}" r="${f(8.4 * k)}" fill="${D.ink}" stroke="${pal.accent}" stroke-width="${f(1.6 * k)}"/><circle cx="${f(x)}" cy="${f(y)}" r="${f(4.6 * k)}" fill="none" stroke="${D.groove}" stroke-width="${f(0.6 * k)}"/><circle cx="${f(x)}" cy="${f(y)}" r="${f(2.2 * k)}" fill="${D.pink}"/>`,
    };
  },
  diwali: () => ({
    mode: "hang",
    depth: 48,
    inside: true,
    edge: (x1, x2, y, k) =>
      hang(
        x1,
        x2,
        y,
        k,
        (px, py, i) => {
          let out = marigold(px, py + 0.6 * k, 3.9 * k, cyc([D.marigold, D.gold], i), cyc([D.gold, D.marigold], i));
          // Short strings of flowers let down from it, only towards the middle: the sides stay clear.
          const t = (px - x1) / (x2 - x1);
          if (i % 5 === 2 && t > 0.24 && t < 0.76) [3.3, 2.7, 2.1].forEach((r, j) => (out += marigold(px, py + (8.4 + j * 6) * k, r * k, j % 2 === 0 ? D.rani : D.marigold, D.gold)));
          return out;
        },
        [0],
        12.5,
        D.goldDeep,
        { lw: 0.9, lo: 0.04, hi: 0.96 }
      ),
    corner: (x, y, k, flip) => rangoli(x, y, 44 * k, flip),
    piece: (x, y, k, i) => sparkle(x, y, (3 + (i % 3) * 1.2) * k, cyc([D.gold, D.marigold, D.butter], i), 0, 0.95),
    thumb: (x, y, k) => diya(x, y + 3 * k, 6.4 * k),
  }),
  stpatrick: () => ({
    mode: "hang",
    depth: 58,
    edge: (x1, x2, y, k) =>
      hang(
        x1,
        x2,
        y,
        k,
        (px, py, i) => {
          if (i % 3 === 1) return coin(px, py + 5 * k, 4.6 * k);
          const s = cyc([6.6, 5.4, 7.2], i) * k;
          return shamrock(px, py + s * 1.1, s, i % 2 === 0 ? D.shamrock : D.lily, 3, false, cyc([-10, 0, 12], i));
        },
        [4, 15, 8, 22, 6, 12, 18],
        44,
        D.goldDeep,
        { lw: 0.9 }
      ),
    corner: (x, y, k, flip) => shamrock(x + flip * 16 * k, y + 17 * k, 13 * k, D.shamrock, 3, true, flip * 14) + shamrock(x + flip * 36 * k, y + 12 * k, 8 * k, D.lily, 3, true, -flip * 18) + coin(x + flip * 13 * k, y + 39 * k, 4.4 * k) + coin(x + flip * 40 * k, y + 30 * k, 3.4 * k),
    piece: (x, y, k, i) => (i % 3 === 2 ? sparkle(x, y, 3.4 * k, D.gold, 0, 0.9) : shamrock(x, y, (4 + (i % 2) * 1.4) * k, cyc([D.shamrock, D.lily], i), 3, false, i * 37, 0.9)),
    thumb: (x, y, k) => `<circle cx="${f(x)}" cy="${f(y)}" r="${f(8.6 * k)}" fill="${D.gold}"/>` + shamrock(x, y + 0.6 * k, 6.4 * k, D.shamrockDeep, 4, false),
  }),
};

const made = {};

/** The calendar themes that decorate. */
export const DECORATED = Object.keys(KITS);

/** A theme's kit, or null for a year-round colour: those wear no decorations. */
export function decorFor(themeId) {
  if (!Object.prototype.hasOwnProperty.call(KITS, themeId)) return null;
  if (!made[themeId]) made[themeId] = KITS[themeId]();
  return made[themeId];
}

/** A few loose pieces at the given spots, set back a little. */
export function scatter(kit, spots, k = 1, opacity = 0.72) {
  if (!kit || !spots.length) return "";
  return `<g opacity="${opacity}">${spots.map(([x, y], i) => kit.piece(x, y, k, i)).join("")}</g>`;
}
