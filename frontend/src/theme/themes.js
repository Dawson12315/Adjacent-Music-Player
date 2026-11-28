/**
 * The themes the app can wear, and when.
 *
 * A theme is a palette: an accent in five steps, a bias for the near-black
 * grounds, and the ten gradients the generated artwork draws from. The CSS
 * for each lives in tokens.css under `:root[data-theme]`; this file is the
 * catalogue — ids, names, calendar windows, the duck's dress — shared word
 * for word with the phone, so both clients turn on the same day.
 *
 * Adjacent is the default and the look the app ships with. There is no free
 * colour: the list is the whole menu.
 *
 * Green is a calendar colour only. No year-round theme is green and none may
 * be added. Three calendar themes wear it, marked `green`: Spring and Easter
 * the brand's own soft green (Lily Pad, #A6D89B), St Patrick's its holiday
 * green for the one day. A test (noGreen.test.js) refuses green in every
 * other palette.
 */

export const DEFAULT_THEME = "adjacent";

/**
 * Ten year-round colours, then the fourteen that follow the calendar, in the
 * order the year brings them from spring. `green` marks the three calendar
 * themes allowed to wear green; `since` the API version a server must be at
 * to save one as the account's pick.
 */
export const THEMES = [
  { id: "adjacent", name: "Adjacent", kind: "year", accent: "#2F7CFF", ground: "#0A0C11", dress: null, blurb: "The blue it ships with." },
  { id: "ultraviolet", name: "Ultraviolet", kind: "year", accent: "#8A6BFF", ground: "#0B0A12", dress: null, blurb: "Violet on violet-black." },
  { id: "rosewood", name: "Rosewood", kind: "year", accent: "#FF5C8A", ground: "#120A0D", dress: null, blurb: "Rose on wine-black." },
  { id: "ember", name: "Ember", kind: "year", accent: "#FF7A45", ground: "#120D0A", dress: null, blurb: "Coral on warm black." },
  { id: "graphite", name: "Graphite", kind: "year", accent: "#E8ECF5", ground: "#0A0B0E", dress: null, blurb: "Off-white on neutral black; the duck is the only colour." },
  { id: "garnet", name: "Garnet", kind: "year", accent: "#F25555", ground: "#120A0A", dress: null, since: 20, blurb: "A true red on wine-black." },
  { id: "orchid", name: "Orchid", kind: "year", accent: "#E06BF0", ground: "#100A12", dress: null, since: 20, blurb: "Magenta-violet on plum-black." },
  { id: "glacier", name: "Glacier", kind: "year", accent: "#62C6FF", ground: "#080C11", dress: null, since: 20, blurb: "Ice blue on blue-black." },
  { id: "mocha", name: "Mocha", kind: "year", accent: "#D9A074", ground: "#100C09", dress: null, since: 20, blurb: "Caramel on espresso." },
  { id: "midnight", name: "Midnight", kind: "year", accent: "#2F7CFF", ground: "#000000", dress: null, since: 20, blurb: "The blue it ships with, on true black." },
  { id: "spring", name: "Spring", kind: "season", accent: "#A6D89B", ground: "#0A0F0B", dress: "crown", from: [3, 20], to: [6, 20], green: true, blurb: "Lily Pad green, with blossom and lilac." },
  { id: "easter", name: "Easter", kind: "holiday", accent: "#A6D89B", ground: "#0C0A13", dress: "ears", moves: "easter", span: [-2, 1], green: true, since: 20, blurb: "Lily Pad green, with pastel eggs." },
  { id: "summer", name: "Summer", kind: "season", accent: "#3FA7FF", ground: "#0A0D14", dress: "shades", from: [6, 21], to: [9, 21], blurb: "Sea blue, coral and sun." },
  { id: "musicday", name: "Music Day", kind: "holiday", accent: "#B866FF", ground: "#0D0A14", dress: "headphones", from: [6, 21], to: [6, 21], since: 20, blurb: "Stage violet, pink and electric blue." },
  { id: "autumn", name: "Autumn", kind: "season", accent: "#E8742E", ground: "#110C09", dress: "scarf", from: [9, 22], to: [11, 30], blurb: "Rust, amber and plum." },
  { id: "diwali", name: "Diwali", kind: "holiday", accent: "#F0489A", ground: "#120A10", dress: "garland", moves: "diwali", span: [-1, 1], since: 20, blurb: "Rani pink and marigold, with lamps." },
  { id: "halloween", name: "Halloween", kind: "holiday", accent: "#FF7A1A", ground: "#0C0813", dress: "witch", from: [10, 24], to: [10, 31], blurb: "Pumpkin on violet-black." },
  { id: "winter", name: "Winter", kind: "season", accent: "#7FB4FF", ground: "#090C12", dress: "beanie", from: [12, 1], to: [3, 19], blurb: "Ice, steel and silver." },
  { id: "festive", name: "Festive", kind: "holiday", accent: "#E8415A", ground: "#120A0C", dress: "santa", from: [12, 14], to: [12, 26], blurb: "Crimson and gold." },
  { id: "newyear", name: "New Year", kind: "holiday", accent: "#FFD166", ground: "#080A14", dress: "party", from: [12, 31], to: [1, 1], blurb: "Gold on midnight." },
  { id: "duckday", name: "Duck Day", kind: "holiday", accent: "#5DBEFF", ground: "#080C12", dress: "bubbles", from: [1, 13], to: [1, 13], since: 20, blurb: "Bath blue and bubbles." },
  { id: "lunar", name: "Lunar New Year", kind: "holiday", accent: "#F2503C", ground: "#130908", dress: "lantern", moves: "lunar", span: [0, 2], since: 20, blurb: "Vermilion and gold, with lanterns." },
  { id: "valentine", name: "Valentine's", kind: "holiday", accent: "#FF4F79", ground: "#120A0E", dress: "heart", from: [2, 10], to: [2, 14], blurb: "Rose and blush." },
  { id: "stpatrick", name: "St Patrick's", kind: "holiday", accent: "#5FBF6A", ground: "#08100A", dress: "hat", from: [3, 17], to: [3, 17], green: true, since: 20, blurb: "Shamrock green and gold, for the day only." },
];

export const THEME_IDS = THEMES.map((theme) => theme.id);
const BY_ID = Object.fromEntries(THEMES.map((theme) => [theme.id, theme]));

export function themeById(id) {
  return BY_ID[id] || BY_ID[DEFAULT_THEME];
}

/**
 * A theme the server may not know yet: the ones added after the first
 * thirteen carry `since`, the API version that accepts them. The calendar
 * may still wear one on an older server (that is decided on the device);
 * what an older server cannot do is save one as the account's pick.
 */
export function serverAccepts(theme, apiVersion) {
  return !theme?.since || (Number(apiVersion) || 0) >= theme.since;
}

export function isThemeId(id) {
  return typeof id === "string" && Object.prototype.hasOwnProperty.call(BY_ID, id);
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAY_MS = 86400000;

/**
 * The days that move. Lunar New Year and Diwali follow lunar calendars and
 * are kept as a table of [month, day]; past the table the app does not mark
 * them. Easter is computed. Diwali is its main day, and calendars differ by
 * a day on it, which its window (a day either side) takes in.
 */
const MOVING = {
  lunar: { 2026: [2, 17], 2027: [2, 6], 2028: [1, 26], 2029: [2, 13], 2030: [2, 3], 2031: [1, 23], 2032: [2, 11], 2033: [1, 31], 2034: [2, 19], 2035: [2, 8], 2036: [1, 28] },
  diwali: { 2026: [11, 8], 2027: [10, 29], 2028: [10, 17], 2029: [11, 5], 2030: [10, 26], 2031: [11, 14], 2032: [11, 2], 2033: [10, 22], 2034: [11, 10], 2035: [10, 30], 2036: [10, 18] },
};

/** Easter Sunday in the Gregorian calendar, as [month, day]. */
export function easterSunday(year) {
  const a = year % 19;
  const b = Math.floor(year / 100);
  const c = year % 100;
  const d = Math.floor(b / 4);
  const e = b % 4;
  const f = Math.floor((b + 8) / 25);
  const g = Math.floor((b - f + 1) / 3);
  const h = (19 * a + b - d - g + 15) % 30;
  const i = Math.floor(c / 4);
  const k = c % 4;
  const l = (32 + 2 * e + 2 * i - h - k) % 7;
  const m = Math.floor((a + 11 * h + 22 * l) / 451);
  const n = h + l - 7 * m + 114;
  return [Math.floor(n / 31), (n % 31) + 1];
}

/** The day a moving theme turns on, as [month, day], or null past its table. */
function anchorIn(theme, year) {
  if (theme.moves === "easter") return easterSunday(year);
  return MOVING[theme.moves]?.[year] || null;
}

/** A moving theme's first and last day in `year`, as local dates. */
function movingWindow(theme, year) {
  const anchor = anchorIn(theme, year);
  if (!anchor) return null;
  const at = (offset) => new Date(year, anchor[0] - 1, anchor[1] + offset);
  return [at(theme.span[0]), at(theme.span[1])];
}

const short = (date) => `${date.getDate()} ${MONTHS[date.getMonth()]}`;

/**
 * "24 Oct – 31 Oct" for a theme with a window, "13 Jan" for a single day,
 * the coming dates for one that moves; "" for a year-round one.
 */
export function windowLabel(theme, now = new Date()) {
  if (theme?.moves) {
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const coming = [today.getFullYear(), today.getFullYear() + 1]
      .map((year) => movingWindow(theme, year))
      .find((span) => span && span[1] >= today);
    return coming ? `${short(coming[0])} – ${short(coming[1])}` : "moves each year";
  }
  if (!theme?.from) return "";
  const [fm, fd] = theme.from;
  const [tm, td] = theme.to;
  if (fm === tm && fd === td) return `${fd} ${MONTHS[fm - 1]}`;
  return `${fd} ${MONTHS[fm - 1]} – ${td} ${MONTHS[tm - 1]}`;
}

function inWindow(theme, month, day, year) {
  if (theme.moves) {
    const span = movingWindow(theme, year);
    if (!span) return false;
    const on = new Date(year, month - 1, day);
    return on >= span[0] && on <= span[1];
  }
  if (!theme.from) return false;
  const [fm, fd] = theme.from;
  const [tm, td] = theme.to;
  const value = month * 100 + day;
  const start = fm * 100 + fd;
  const end = tm * 100 + td;
  // A window that wraps the year end (Winter, New Year) is two spans.
  return start <= end ? value >= start && value <= end : value >= start || value <= end;
}

/** How many days a window covers. Where two holidays share a day, the shorter wins. */
function windowDays(theme) {
  if (theme.moves) return theme.span[1] - theme.span[0] + 1;
  const [fm, fd] = theme.from;
  const [tm, td] = theme.to;
  const wraps = fm * 100 + fd > tm * 100 + td;
  return Math.round((new Date(wraps ? 2002 : 2001, tm - 1, td) - new Date(2001, fm - 1, fd)) / DAY_MS) + 1;
}

/**
 * The theme the calendar picks for a date: a holiday first, else the
 * season. Where two holidays fall together (Diwali in Halloween week, Lunar
 * New Year in Valentine's), the one with the shorter window wins. `southern`
 * moves the four seasons by six months; holidays keep their dates. Always
 * answers — the seasons cover the whole year.
 */
export function themeForDate(date, { southern = false } = {}) {
  const month = date.getMonth() + 1;
  const day = date.getDate();
  const year = date.getFullYear();
  const holidays = THEMES.filter((theme) => theme.kind === "holiday" && inWindow(theme, month, day, year));
  if (holidays.length) return holidays.reduce((best, theme) => (windowDays(theme) < windowDays(best) ? theme : best));
  const seasonMonth = southern ? ((month + 5) % 12) + 1 : month;
  return THEMES.find((theme) => theme.kind === "season" && inWindow(theme, seasonMonth, day, year)) || BY_ID[DEFAULT_THEME];
}

/**
 * What the app wears, from the account's preference and the date: the
 * calendar's theme when the seasons are followed, else the chosen one.
 */
export function effectiveTheme({ theme, seasonal = false, southern = false } = {}, date = new Date()) {
  if (seasonal) return themeForDate(date, { southern });
  return themeById(theme);
}

/**
 * One line for the day itself, never for a whole season. Halloween, New
 * Year and Valentine's greet everyone, as they always have. The days added
 * since greet only an app that is wearing them (`worn` is the worn theme's
 * id): nobody is wished a holiday they did not choose to follow.
 */
export function dayLineFor(date = new Date(), worn = null) {
  const month = date.getMonth() + 1;
  const day = date.getDate();
  const year = date.getFullYear();
  if (month === 10 && day === 31) return "Happy Halloween.";
  if ((month === 12 && day === 31) || (month === 1 && day === 1)) return "Happy New Year.";
  if (month === 2 && day === 14) return "Happy Valentine's Day.";
  const on = (pair) => Boolean(pair) && pair[0] === month && pair[1] === day;
  if (worn === "duckday" && on([1, 13])) return "Happy Duck Day.";
  if (worn === "stpatrick" && on([3, 17])) return "Happy St Patrick's Day.";
  if (worn === "musicday" && on([6, 21])) return "Happy Music Day.";
  if (worn === "lunar" && on(MOVING.lunar[year])) return "Happy Lunar New Year.";
  if (worn === "easter" && on(easterSunday(year))) return "Happy Easter.";
  if (worn === "diwali" && on(MOVING.diwali[year])) return "Happy Diwali.";
  return "";
}

/** The next local midnight after `date`, when a window may begin. */
export function nextMidnight(date = new Date()) {
  const next = new Date(date);
  next.setHours(24, 0, 0, 0);
  return next;
}

/** What the duck can wear; the vectors live in DuckMark. */
export const DRESS_IDS = ["crown", "shades", "scarf", "witch", "beanie", "santa", "party", "heart", "ears", "headphones", "garland", "bubbles", "lantern", "hat"];

/** The theme the account asks for, from the user record the server sends. */
export function preferencesOf(user) {
  return {
    theme: isThemeId(user?.theme) ? user.theme : DEFAULT_THEME,
    seasonal: Boolean(user?.theme_seasonal),
    southern: Boolean(user?.theme_southern),
  };
}

export const THEME_STORAGE_KEY = "adjacent.theme";

/**
 * What the seasonal decorations are painted with (seasonDecor.js draws them
 * and names no colour of its own). Fixed, as a real bauble is: the few parts
 * that take the theme's colour are handed it by the caller.
 */
export const DECOR_PAINT = Object.freeze({
  blossom: "#F07CB0",
  lilac: "#D0B0FF",
  straw: "#FFE08A",
  cream: "#FFF1C8",
  butter: "#FFE08A",
  ink: "#0B0E14",
  brim: "#1B1528",
  snow: "#F2F4F8",
  bone: "#F2F4F8",
  white: "#FFFFFF",
  ice: "#B6D2FF",
  sky: "#7FB4FF",
  sea: "#3FA7FF",
  water: "#5DBEFF",
  electric: "#4E8CFF",
  violet: "#A76BF0",
  stage: "#B866FF",
  spider: "#C9B8F5",
  lilacEgg: "#B8A0FF",
  pink: "#FF5CA8",
  rani: "#F0489A",
  rose: "#FF4F79",
  blush: "#FF9AB4",
  crimson: "#E8415A",
  vermilion: "#F2503C",
  maple: "#C4472B",
  coral: "#F0916B",
  rust: "#E8742E",
  pumpkin: "#FF7A1A",
  pumpkinDeep: "#E06410",
  marigold: "#FF9A2E",
  amber: "#E8A040",
  gold: "#FFD166",
  goldDeep: "#E8B43C",
  duck: "#FFC93C",
  bill: "#FE8D09",
  terracotta: "#B85338",
  branch: "#7A5A48",
  stem: "#7A5238",
  bark: "#6E4B3A",
  barkLight: "#9A7560",
  vein: "rgba(0,0,0,0.28)",
  rib: "rgba(0,0,0,0.2)",
  thread: "rgba(242,244,248,0.5)",
  blushThread: "rgba(255,154,180,0.7)",
  bubbleFill: "rgba(255,255,255,0.10)",
  bubbleEdge: "rgba(255,255,255,0.7)",
  shine: "rgba(255,255,255,0.9)",
  gleam: "rgba(255,255,255,0.5)",
  groove: "rgba(255,255,255,0.25)",
  // Green paint. For Spring, Easter and St Patrick's and nothing else: a
  // test draws every other theme's decorations and refuses any green in them.
  lily: "#A6D89B",
  grass: "#7CC088",
  grassDeep: "#4E9A63",
  shamrock: "#5FBF6A",
  shamrockDeep: "#2F7F3C",
});

/** The decoration paint that is green on purpose. */
export const GREEN_DECOR_PAINT = ["lily", "grass", "grassDeep", "shamrock", "shamrockDeep"];
