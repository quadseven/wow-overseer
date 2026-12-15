// The fetch layer. Every read is a GET under the page's own mount (see
// basepath.py: an origin-relative URL under a prefix would read another
// realm). Answers are kept in memory and served at once while a fresh copy is
// fetched (stale-while-revalidate); the server's ETag turns an unchanged
// answer into a 304, which the browser answers from its own cache. Only the reads of the view on screen are polled, and
// polling stops while the page is hidden. The last good answer to each read is
// also kept on this device (localStorage), so a reload paints at once from it,
// marked "saved" until the world answers again (see the end of this file).

// A page has a document; a view rendered to text under node (the tests, which
// import views that import this) does not, and must still be able to load it.
const HAS_DOM = typeof document !== "undefined";

const BASE = (function () {
  const meta = HAS_DOM && document.querySelector('meta[name="overseer-base"]');
  const raw = meta ? meta.getAttribute("content") || "" : "";
  return raw.charAt(0) === "/" ? raw.replace(/\/+$/, "") : "";
})();

export function u(path) { return BASE + path; }

// The build this page was served with (index.html stamps it). The app's own
// files are addressed by it, /app/<build>/<file>, so the browser keeps a file
// for good and relative imports stay inside one build. Without a stamped
// build (a test, an old page) the plain path is used.
const BUILD = (function () {
  const meta = HAS_DOM && document.querySelector('meta[name="overseer-build"]');
  const raw = meta ? meta.getAttribute("content") || "" : "";
  return /^[0-9a-f]{12}$/.test(raw) ? raw : "";
})();

// A file under app/, e.g. appUrl("views/now.css").
export function appUrl(path) { return u("/app/" + (BUILD ? BUILD + "/" : "") + path); }

// Some reads (the decree console) take over ten seconds on a busy realm.
const TIMEOUT_MS = 30000;
const cache = new Map(); // path -> entry
const listeners = new Set();
const staticPaths = new Set(); // paths loaded once per session via loadOnce()

// Payload fields that tick with the clock rather than the world: an uptime
// or a "generated at" stamp differs on every poll even when nothing else
// moved. A read is "changed" by its stable projection (below), which drops
// these keys at any depth, so a poll whose only news is a ticking clock
// redraws nothing. The data itself is still served whole and fresh; only
// the changed judgement ignores the clock.
const VOLATILE_KEYS = new Set([
  "uptime_seconds",
  "when_seconds",
  "generated_at",
  "freshest_seconds",
  "checked_at",
]);

function stableValue(v, depth = 0) {
  if (Array.isArray(v)) return v.map((item) => stableValue(item, depth + 1));
  if (v && typeof v === "object") {
    // No prototype: a payload key like "__proto__" is data to carry, not a
    // prototype to set (assigning it to a plain object would lose the key
    // and let different answers share one projection).
    const out = Object.create(null);
    Object.keys(v).sort().forEach((k) => {
      if (VOLATILE_KEYS.has(k)) return;
      if (depth === 0 && k === "now" && typeof v[k] === "number") return;
      out[k] = stableValue(v[k], depth + 1);
    });
    return out;
  }
  return v;
}

function stableProjectionData(data) {
  return JSON.stringify(stableValue(data));
}

// The canonical text a read is compared by: parsed, clock fields dropped,
// keys in a fixed order. Text that is not JSON compares as itself.
export function stableProjection(text) {
  try {
    return stableProjectionData(JSON.parse(text));
  } catch (err) {
    return text;
  }
}

function entry(path) {
  let e = cache.get(path) || restore(path);
  if (!e) {
    e = { data: undefined, text: "", projection: "", at: 0, error: null, failures: 0, inflight: null, saved: false };
    cache.set(path, e);
  }
  return e;
}

// `changed` is false for a 304: the age moved, the data did not.
function notify(path, changed) { listeners.forEach((fn) => fn(path, changed)); }

export function onChange(fn) { listeners.add(fn); return () => listeners.delete(fn); }

// What is known about a read right now, without fetching.
export function peek(path) {
  const e = cache.get(path) || restore(path);
  if (!e) return { data: undefined, at: 0, error: null, failures: 0, loading: true, saved: false };
  return { data: e.data, at: e.at, error: e.error, failures: e.failures, loading: e.data === undefined && !e.error, saved: e.saved };
}

// Fetch once (or join the fetch in flight). Resolves to the entry; never
// rejects, so a view can always draw what it has.
//
// Revalidation is the browser's: `cache: "no-cache"` sends the stored ETag
// and turns the server's 304 into the stored body. An answer is "changed"
// when its stable projection differs from the last one (see
// stableProjection), so an unchanged poll, or one whose only news is a
// ticking clock, redraws nothing.
export function load(path, opts) {
  const e = entry(path);
  if (e.inflight) return e.inflight;
  const cacheMode = (opts && opts.cache) || "no-cache";
  e.inflight = fetch(u(path), { cache: cacheMode, signal: AbortSignal.timeout(TIMEOUT_MS) })
    .then(async (r) => {
      if (!r.ok) throw new Error("HTTP " + r.status);
      const text = await r.text();
      if (e.data !== undefined && text === e.text) {
        const wasSaved = e.saved;
        e.at = Date.now(); e.error = null; e.failures = 0; e.saved = false;
        if (wasSaved) save(path, e);
        return wasSaved;
      }
      let data;
      try { data = JSON.parse(text); } catch (err) { throw new Error("not JSON from " + path); }
      const projection = stableProjectionData(data);
      const changed = projection !== e.projection;
      // The freshest answer is always what views are served, clock fields
      // and all; a clock-only answer just does not count as a change.
      e.data = data; e.text = text; e.projection = projection;
      // A saved copy the world has just confirmed is still a change on
      // screen: its "saved" mark has to go.
      const wasSaved = e.saved;
      e.at = Date.now(); e.error = null; e.failures = 0; e.saved = false;
      if (changed || wasSaved) save(path, e);
      return changed || wasSaved;
    })
    .catch((err) => { e.error = err; e.failures += 1; return true; })
    .then((changed) => { e.inflight = null; if (e.data !== undefined) { oncePaths.delete(path); bootPaths.delete(path); } notify(path, changed); return e; });
  return e.inflight;
}

export function loadAll(paths) { return Promise.all(paths.map((p) => load(p))); }

// Load once per session; reuse live cache.
export function loadOnce(path) {
  staticPaths.add(path);
  const e = entry(path);
  if (e.data !== undefined && !e.saved && !e.error) return Promise.resolve(e);
  return load(path, { cache: "default" });
}

// Polling for the view on screen, restarted on every route. One timer per
// pace: the view's reads at its own `every`, and the few it names as `quick`
// at their shorter one. A pace waits for its own reads to answer before it
// counts again, so a slow read never piles up behind itself.
const bootPaths = new Set();
let pollPaths = [];
let oncePaths = new Set();
let paces = []; // [{paths, every, timer}]
let watchGen = 0;
let retryTimer = null;
let retryMs = 0;

function pendingOnce() {
  const out = [];
  for (const s of [oncePaths, bootPaths]) {
    for (const p of s) {
      if (peek(p).data !== undefined) s.delete(p);
      else if (!out.includes(p)) out.push(p);
    }
  }
  return out;
}

function retryPending(paths) {
  return Promise.all(paths.map((p) => (oncePaths.has(p) ? loadOnce(p) : load(p))));
}

function scheduleRetry(gen) {
  if (!HAS_DOM || document.hidden || (gen !== undefined && gen !== watchGen)) return;
  const due = pendingOnce().filter((p) => { const e = cache.get(p); return e && e.failures > 0 && !e.inflight; });
  if (!due.length) return;
  const delay = Math.min(...due.map((p) => Math.min(30000, 2000 * (2 ** Math.min(4, cache.get(p).failures - 1)))));
  if (retryTimer && retryMs <= delay) return;
  if (retryTimer) window.clearTimeout(retryTimer);
  const cur = watchGen;
  retryMs = delay;
  retryTimer = window.setTimeout(() => {
    retryTimer = null; retryMs = 0;
    if (document.hidden || cur !== watchGen) return;
    const list = pendingOnce();
    if (list.length) retryPending(list).finally(() => scheduleRetry(cur));
  }, delay);
}

// Startup read retried until data loads; stays out of staticPaths.
export function loadBoot(path) {
  if (peek(path).data === undefined) {
    bootPaths.delete(path);
    bootPaths.add(path);
    if (bootPaths.size > 16) bootPaths.delete([...bootPaths][0]);
  }
  return load(path).finally(() => scheduleRetry());
}

function tick(p) {
  p.timer = null;
  if (document.hidden || !p.paths.length) return;
  loadAll(p.paths).finally(() => schedule(p));
}

function schedule(p) {
  if (p.timer || !p.every || document.hidden || !paces.includes(p)) return;
  p.timer = window.setTimeout(() => tick(p), p.every);
}

function stop() {
  paces.forEach((p) => { if (p.timer) { window.clearTimeout(p.timer); p.timer = null; } });
  if (retryTimer) { window.clearTimeout(retryTimer); retryTimer = null; retryMs = 0; }
}

// `quick`: {reads, every} for fast polls; `once`: [paths] loaded once.
export function watch(paths, everyMs, quick, once) {
  watchGen += 1;
  const gen = watchGen;
  stop();
  const onceList = Array.isArray(once) ? [...new Set(once)] : [];
  oncePaths = new Set(onceList.filter((p) => peek(p).data === undefined));
  pollPaths = paths.filter((p) => !onceList.includes(p));
  const fast = quick && quick.every ? pollPaths.filter((p) => quick.reads.includes(p)) : [];
  paces = [{ paths: pollPaths.filter((p) => !fast.includes(p)), every: everyMs || 0, timer: null }];
  if (fast.length) paces.push({ paths: fast, every: quick.every, timer: null });
  // A read that answered a moment ago (the roster a member page widened its
  // reads from) is not asked again straight away.
  const recurring = readNow(pollPaths.filter((p) => !justRead(p)));
  if (!onceList.length) return recurring;
  return Promise.all([recurring, Promise.all(onceList.map(loadOnce))]).finally(() => scheduleRetry(gen));
}

export function refreshNow() { return readNow(pollPaths, true); }

function readNow(paths, includePending) {
  stop();
  const now = paces;
  const gen = watchGen;
  const due = includePending ? pendingOnce() : [];
  const run = due.length ? Promise.all([loadAll(paths), retryPending(due)]) : loadAll(paths);
  return run.finally(() => {
    now.forEach(schedule);
    scheduleRetry(gen);
  });
}

// Back on screen: read at once rather than at the next tick, so a page left
// in a pocket for an hour does not show an hour's data. main.js does the same
// when the network comes back.
if (HAS_DOM) {
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
    else refreshNow();
  });
}

// The age and health of what the screen shows: the oldest successful read
// among the view's reads, and how many reads in a row failed. "stale" means a
// read that had answered before has stopped answering; a read that never
// answered is the view's own error card, not the banner's business.
export function health(paths) {
  const raw = (paths && paths.length ? paths : pollPaths);
  const live = raw.filter((path) => !staticPaths.has(path));
  const list = (live.length ? live : raw).map(peek);
  if (!list.length) return { at: 0, failures: 0, state: "loading" };
  const ats = list.map((p) => p.at).filter(Boolean);
  const at = ats.length ? Math.min(...ats) : 0;
  const had = list.filter((p) => p.data !== undefined);
  const failures = Math.max(0, ...had.map((p) => p.failures));
  let state = "fresh";
  if (!had.length) state = list.some((p) => p.error) ? "error" : "loading";
  else if (failures) state = "stale";
  else if (had.some((p) => p.saved)) state = "saved";
  return { at, failures, state };
}

// The one write, used only by the operator view after a person has confirmed
// it. A JSON body to a path under the mount; a header (the Watcher's token)
// when given. Never rejects: resolves to {ok, status, body, failed}, where
// `body` is the server's JSON answer (its refusal sentence on a 4xx) or null,
// and `failed` says why no answer came. A chat waits on the language model,
// so the wait is longer than a read's.
const POST_TIMEOUT_MS = 150000;

export async function post(path, body, headers) {
  try {
    const r = await fetch(u(path), {
      method: "POST",
      cache: "no-store",
      headers: Object.assign({ "Content-Type": "application/json" }, headers || {}),
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(POST_TIMEOUT_MS),
    });
    let data = null;
    try { data = await r.json(); } catch (err) { data = null; }
    return { ok: r.ok, status: r.status, body: data, failed: "" };
  } catch (err) {
    return { ok: false, status: 0, body: null, failed: String((err && err.message) || err) };
  }
}

function justRead(path) {
  const e = cache.get(path);
  return !!(e && e.at && !e.saved && !e.error && Date.now() - e.at < 1000);
}

// ---- the copy kept on this device ------------------------------------------------
// The last good answer to each read is kept for a day under the page's mount
// and build. A reload draws from it at once with its real age, flagged `saved`
// until the world answers. Storage can be off, full or throw: every touch is
// guarded, and without it the app reads as before. Errors are never kept, and
// an oversized answer drops the old copy rather than leaving it current.
const SAVE_PREFIX = "overseer.read:";
const SAVE_MAX_CHARS = 1000000;
const SAVE_MAX_TOTAL_CHARS = 1500000;
const SAVE_MAX_AGE_MS = 24 * 60 * 60 * 1000;
const SAVE_MOUNT_PREFIX = SAVE_PREFIX + encodeURIComponent(BASE || "/") + ":";
const SAVE_NAMESPACE = SAVE_MOUNT_PREFIX + (BUILD || "unversioned") + ":";
let storagePruned = false;
// In-memory index of SAVE_NAMESPACE entries: key -> { key, size, at }.
let savedIndex = null;

function saveKey(path) { return SAVE_NAMESPACE + path; }

function removeSaved(key) {
  if (savedIndex) savedIndex.delete(key);
  try { window.localStorage.removeItem(key); } catch (err) { /* storage off */ }
}

function rebuildSavedIndex(storage) {
  const index = new Map();
  for (let i = 0; i < storage.length; i++) {
    const key = storage.key(i);
    if (!key || !key.startsWith(SAVE_NAMESPACE)) continue;
    const raw = storage.getItem(key);
    if (typeof raw !== "string") continue;
    let kept = null;
    try { kept = JSON.parse(raw); } catch (err) { continue; }
    if (!kept || !Number.isFinite(kept.at)) continue;
    index.set(key, { key, size: key.length + raw.length, at: kept.at });
  }
  savedIndex = index;
  return index;
}

// Remove stale versions and expired or malformed entries for this mount.
// Other mounts on the same origin keep their own copies.
function pruneSavedCopies() {
  if (storagePruned) return;
  try {
    const storage = window.localStorage;
    const index = new Map();
    for (let i = 0; i < storage.length; i++) {
      const key = storage.key(i);
      if (!key || !key.startsWith(SAVE_MOUNT_PREFIX)) continue;
      let remove = !key.startsWith(SAVE_NAMESPACE);
      let raw = null;
      let kept = null;
      if (!remove) {
        raw = storage.getItem(key);
        try { kept = JSON.parse(raw); } catch (err) { remove = true; }
        if (!kept || typeof kept.text !== "string" || !Number.isFinite(kept.at) ||
          kept.at <= 0 || Date.now() - kept.at > SAVE_MAX_AGE_MS) remove = true;
      }
      if (remove) { storage.removeItem(key); i--; }
      else index.set(key, { key, size: key.length + raw.length, at: kept.at });
    }
    savedIndex = index;
    storagePruned = true;
  } catch (err) {
    savedIndex = null;
    storagePruned = true;
  }
}

function currentSavedEntries(storage, replacingKey, forceScan = false) {
  const index = (!forceScan && savedIndex) ? savedIndex : rebuildSavedIndex(storage);
  const entries = [];
  index.forEach((item, key) => {
    if (key !== replacingKey) entries.push(item);
  });
  return entries;
}

function save(path, e) {
  const key = saveKey(path);
  try {
    const storage = window.localStorage;
    if (e.text.length > SAVE_MAX_CHARS) { removeSaved(key); return; }
    pruneSavedCopies();
    const value = JSON.stringify({ at: e.at, text: e.text });
    const needed = key.length + value.length;
    if (needed > SAVE_MAX_TOTAL_CHARS) { removeSaved(key); return; }
    const entries = currentSavedEntries(storage, key);
    let total = entries.reduce((size, item) => size + item.size, 0);
    entries.sort((a, b) => a.at - b.at);
    while (total + needed > SAVE_MAX_TOTAL_CHARS && entries.length) {
      const oldest = entries.shift();
      storage.removeItem(oldest.key);
      if (savedIndex) savedIndex.delete(oldest.key);
      total -= oldest.size;
    }
    if (total + needed > SAVE_MAX_TOTAL_CHARS) { removeSaved(key); return; }
    try {
      storage.setItem(key, value);
    } catch (quotaErr) {
      // Quota error or external storage change: rebuild index from a full scan
      // and evict oldest entries until setItem succeeds.
      const fresh = currentSavedEntries(storage, key, true);
      fresh.sort((a, b) => a.at - b.at);
      let wrote = false;
      while (fresh.length) {
        const oldest = fresh.shift();
        storage.removeItem(oldest.key);
        if (savedIndex) savedIndex.delete(oldest.key);
        try {
          storage.setItem(key, value);
          wrote = true;
          break;
        } catch (retryErr) { /* continue evicting */ }
      }
      if (!wrote) throw quotaErr;
    }
    if (savedIndex) savedIndex.set(key, { key, size: needed, at: e.at });
  } catch (err) { removeSaved(key); }
}

function restore(path) {
  pruneSavedCopies();
  let kept = null;
  try {
    const raw = window.localStorage.getItem(saveKey(path));
    kept = raw ? JSON.parse(raw) : null;
  } catch (err) { kept = null; }
  if (!kept || typeof kept.text !== "string" || !Number.isFinite(kept.at) ||
    kept.at <= 0 || Date.now() - kept.at > SAVE_MAX_AGE_MS) {
    removeSaved(saveKey(path));
    return null;
  }
  let data;
  try { data = JSON.parse(kept.text); } catch (err) {
    removeSaved(saveKey(path));
    return null;
  }
  const e = { data, text: kept.text, projection: stableProjection(kept.text), at: kept.at, error: null, failures: 0, inflight: null, saved: true };
  cache.set(path, e);
  return e;
}
