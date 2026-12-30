// Per-device memory: the theme picked, the last page open, and when this
// device last looked. localStorage can be missing or throw (private windows,
// blocked site data), so every read and write is guarded and the app works
// the same without it.

const KEYS = {
  theme: "overseer.theme",
  last: "overseer.last",
  visit: "overseer.visit",
  stage: "overseer.stage",
  theater: "overseer.theater",
  slashShortcut: "overseer.shortcut.slash",
};

function read(key) {
  try { return window.localStorage.getItem(key); } catch (e) { return null; }
}

function write(key, value) {
  try { window.localStorage.setItem(key, value); } catch (e) { /* storage off */ }
}

export function savedTheme() {
  const t = read(KEYS.theme);
  return t === "light" || t === "dark" ? t : "";
}

export function saveTheme(theme) { write(KEYS.theme, theme); }

export function lastPage() {
  const h = read(KEYS.last) || "";
  return h.startsWith("#/") ? h : "";
}

export function saveLastPage(hash) {
  if (hash && hash.startsWith("#/") && !hash.startsWith("#/operator")) write(KEYS.last, hash);
}

// The visit before this one, read once at boot so "new since your last
// visit" stays put while the page is open; this visit is stamped when the
// page is hidden or left.
const previous = Number(read(KEYS.visit)) || 0;

export function previousVisit() { return previous; }

export function stampVisit() { write(KEYS.visit, String(Date.now())); }

// The family on Now's stage on a phone: its key, or "" for no choice yet.
// With storage blocked a pick would vanish, so it is also kept for the life
// of the page and the switcher still works.
let stageNow = null;

export function savedStage() { return stageNow !== null ? stageNow : read(KEYS.stage) || ""; }

export function saveStage(family) {
  stageNow = String(family || "");
  write(KEYS.stage, stageNow);
}

// Now's theater layout on a wide screen: the featured player full width
// with the family rail under it, instead of the rail beside it. A view
// state only; it changes no read. Kept for the life of the page too, like
// the stage pick, so the toggle still works with storage blocked.
let theaterNow = null;

export function savedTheater() {
  return theaterNow !== null ? theaterNow : read(KEYS.theater) === "1";
}

export function saveTheater(on) {
  theaterNow = Boolean(on);
  write(KEYS.theater, theaterNow ? "1" : "");
}

// Whether bare "/" opens global search. Enabled by default; with storage
// blocked the toggle still holds for the life of the page.
let slashNow = null;

export function savedSlashShortcut() {
  if (slashNow !== null) return slashNow;
  const v = read(KEYS.slashShortcut);
  return v === "off" || v === "0" || v === "false" ? false : true;
}

export function saveSlashShortcut(on) {
  slashNow = !!on;
  write(KEYS.slashShortcut, slashNow ? "on" : "off");
}
