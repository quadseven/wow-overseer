// Per-device memory: the theme picked, the last page open, and when this
// device last looked. localStorage can be missing or throw (private windows,
// blocked site data), so every read and write is guarded and the app works
// the same without it.

const KEYS = {
  theme: "overseer.theme",
  last: "overseer.last",
  visit: "overseer.visit",
  stage: "overseer.stage",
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

// The operator view and the next-app preview are never the page a reload
// lands on. The same test guards the read, so a preview saved before this
// rule existed is not restored either.
function remembered(hash) {
  return !!hash && hash.startsWith("#/") && !hash.startsWith("#/operator") &&
    hash !== "#/next" && !hash.startsWith("#/next/");
}

export function lastPage() {
  const h = read(KEYS.last) || "";
  return remembered(h) ? h : "";
}

export function saveLastPage(hash) {
  if (remembered(hash)) write(KEYS.last, hash);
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
