// Boot: theme, shell, router, fetch layer, search, tooltips and gestures.
//
// A view is a module in app/views/ whose default export is
//   { reads(ctx) -> [paths], every?: ms, quick?: {reads, every}, title?(ctx), render(ctx) -> markup,
//     after?(main, ctx), thumb?(ctx) -> {label, items}, css?: ["views/x.css"] }
// (app/README.md has the whole contract).
// render() draws from ctx.get(path) (what is cached, never a fetch), and is
// called again whenever one of its reads answers with new data.

import * as api from "./api.js";
import * as shell from "./shell.js";
import * as search from "./search.js";
import "./searchv2.js";
import * as tooltip from "./tooltip.js";
import * as gestures from "./gestures.js";
import * as update from "./update.js";
import { installWorker } from "./worker.js";
import { legacy, parse, resolve } from "./router.js";
import { captureAnchor, resolveAnchor, scrollShift, restoreTarget } from "./scrollanchor.js";
import { captureFocus, restoreFocus } from "./focus.js";
import { makeHold, makeGate, endOnce } from "./redraw.js";
import { NARROW, onCross } from "./breakpoint.js";
import { learn as learnRealm } from "./families.js";
import { savedTheme, saveTheme, lastPage, saveLastPage, stampVisit, previousVisit, savedSlashShortcut, saveSlashShortcut } from "./store.js";
import { html, ago, plural, clearStatusAnnouncement, duration } from "./ui.js";
import { stripPlaces, placeStrips } from "./tabstrip.js";
import badgeProviders from "./badges.js";
import { afterFirstDraw, waitForRouteRealm } from "./startup.js";

const root = document.getElementById("app");
shell.mount(root);
const main = document.getElementById("main");
const views = new Map();
let current = null;   // {view, module, ctx, reads, hash}
let pulling = false;

// ---- theme ---------------------------------------------------------------
function effectiveTheme() {
  const t = document.documentElement.getAttribute("data-theme");
  if (t === "light" || t === "dark") return t;
  return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

function applyTheme(t) {
  if (t) document.documentElement.setAttribute("data-theme", t);
  // The page's background token, so the bar matches whichever theme won.
  const bg = getComputedStyle(document.documentElement).getPropertyValue("--color-bg").trim();
  if (bg) document.querySelectorAll('meta[name="theme-color"]').forEach((m) => m.setAttribute("content", bg));
}

function toggleTheme() {
  const next = effectiveTheme() === "light" ? "dark" : "light";
  saveTheme(next);
  applyTheme(next);
  drawShell();
}

applyTheme(savedTheme());
search.syncShortcut(savedSlashShortcut());
window.matchMedia("(prefers-color-scheme: light)").addEventListener("change", () => { applyTheme(savedTheme()); drawShell(); });

// ---- shell -----------------------------------------------------------------
// The reads the data age describes: the view's own, or the realm read for a
// view that has none.
function ageReads() { return current && current.reads.length ? current.reads : ["/api/realm"]; }

// The top bar's pill: the families' members online, and how long the realm is up.
function realmPill() {
  const now = api.peek("/api/v3/now").data;
  const realm = api.peek("/api/realm").data;
  const fams = (now && now.data && now.data.families) || [];
  const all = fams.reduce((n, f) => n + ((f && f.members) || []).length, 0);
  const on = fams.reduce((n, f) => n + ((f && f.online) || 0), 0);
  const tiers = (now && now.data && now.data.realm && now.data.realm.tiers) || [];
  const world = tiers.find((t) => t && t.tier === "REALM");
  return {
    state: world ? (world.state === "ON" ? "up" : "down") : "unknown",
    online: all ? on + "/" + all + " online" : "",
    up: realm && typeof realm.reported_seconds === "number" ? "up " + duration(realm.reported_seconds) : "",
  };
}

function drawShell() {
  shell.setPill(realmPill());
  shell.update(root, {
    section: current ? current.section : "",
    hash: location.hash || "#/now",
    health: api.health(ageReads()),
    theme: effectiveTheme(),
    slashShortcut: savedSlashShortcut(),
    refreshing: pulling,
  });
}

function toggleSlashShortcut() {
  const next = !savedSlashShortcut();
  saveSlashShortcut(next);
  drawShell();
  search.syncShortcut(next);
}

function triggerRefresh() {
  if (pulling) return Promise.resolve();
  pulling = true;
  shell.setRefreshing(root, true);
  draw(true);
  return api.refreshNow().finally(() => {
    pulling = false;
    shell.setRefreshing(root, false);
    draw(true);
  });
}

// ---- views -----------------------------------------------------------------
function loadView(name) {
  if (!views.has(name)) {
    views.set(name, import("./views/" + name + ".js").then((m) => m.default, (e) => {
      // A load that failed is not kept: the next visit asks again instead
      // of answering with the same rejection until a full reload.
      views.delete(name);
      throw e;
    }));
  }
  return views.get(name);
}

const isPhone = () => window.matchMedia(NARROW).matches;

// A view's own stylesheet (paths under app/), linked once and awaited before
// first paint so dynamic view styles never shift initial skeletons.
function useCss(path) {
  const href = api.appUrl(path);
  const existing = document.querySelector('link[data-view-css="' + CSS.escape(path) + '"]');
  if (existing) return existing._ready || Promise.resolve();
  const link = document.createElement("link");
  link.rel = "stylesheet"; link.href = href; link.setAttribute("data-view-css", path);
  link._ready = new Promise((resolve) => {
    let settled = false;
    const done = () => { if (!settled) { settled = true; resolve(); } };
    link.addEventListener("load", done, { once: true });
    link.addEventListener("error", done, { once: true });
    window.setTimeout(done, 1500);
  });
  document.head.appendChild(link);
  return link._ready;
}

function banner(h) {
  if (h.state === "saved") return savedBanner(h);
  if (h.state !== "stale") return "";
  const secs = h.at ? (Date.now() - h.at) / 1000 : null;
  return html`<div class="banner" role="status"><i class="ph ph-clock-countdown" aria-hidden="true"></i><div><div style="font-weight:500">Showing data from ${ago(secs)}</div><div class="muted">The world did not answer the last ${plural(h.failures, "read")}. Nothing below has been refreshed since then.</div></div></div>`;
}

// A reload drawn from the copy this tab kept (api.js), until the world answers.
function savedBanner(h) {
  const secs = h.at ? (Date.now() - h.at) / 1000 : null;
  return html`<div class="banner" role="status" data-stale-cache><i class="ph ph-clock-counter-clockwise" aria-hidden="true"></i><div><div style="font-weight:500">Showing the copy saved ${ago(secs)}</div><div class="muted">Reading the world for fresh data.</div></div></div>`;
}

// The reader's line for scroll anchoring: a fixed depth into the viewport,
// below the phone's header, where the eye rests while scrolling.
const READ_LINE = 160;

// The line sits below the stage when one is pinned over the page.
function readLine() {
  const st = document.getElementById("stage");
  return st && !st.hidden ? Math.max(READ_LINE, st.getBoundingClientRect().bottom + 16) : READ_LINE;
}

// Now's stage belongs to Now alone.
function hideStage() {
  const st = document.getElementById("stage");
  if (st) st.hidden = true;
  document.documentElement.removeAttribute("data-stage");
}

function onceReads(module, ctx) {
  return (typeof module.once === "function" ? module.once(ctx) : module.once) || [];
}

// A view may widen its reads once its first data is in (a member page reads
// the roster first, then that member's own reads), so they are asked again
// after every draw and polling follows when they change.
function widenReads(module, ctx) {
  const next = module.reads(ctx) || [];
  const nextOnce = onceReads(module, ctx);
  if (next.join("\n") !== current.reads.join("\n") || nextOnce.join("\n") !== current.once.join("\n")) {
    current.reads = next;
    current.once = nextOnce;
    api.watch(next, module.every || 15000, module.quick, nextOnce);
  }
}

const gate = makeGate();

function draw(keepPlace) {
  if (!current) return;
  const { module, ctx } = current;
  const y = window.scrollY;
  // The element at the reader's line, named before the swap so the restore
  // below can follow the content when the redraw moves it (scrollanchor.js).
  // A reader parked at the very top is not anchored: the top is the top.
  const line = readLine();
  const anchor = keepPlace && y > 0 ? captureAnchor(main, line) : null;
  const focusSnap = keepPlace ? captureFocus(main, document.activeElement) : null;
  const h = api.health(current.reads);
  const pull = pulling ? html`<div class="refreshing" role="status"><i class="ph ph-arrows-clockwise" aria-hidden="true"></i>Refreshing. Data was ${h.at ? ago((Date.now() - h.at) / 1000) : "not read yet"}.</div>` : "";
  const hadSkeleton = !!main.querySelector(".skeleton");
  const strips = keepPlace ? stripPlaces(main) : null;
  const body = html`${pull}${banner(h)}${module.render(ctx)}`.s;
  // A body identical to the one on screen (and nothing the view draws from
  // outside its markup changed) is not swapped in: a swap re-lays out the
  // page for nothing.
  const key = body + "\u0000" + (module.stamp ? module.stamp(ctx) : "");
  const differs = gate.changed(current.hash, key);
  if (keepPlace && !differs) {
    widenReads(module, ctx);
    drawShell();
    return;
  }
  // A view may swap its own body in, to keep what a plain swap would take out
  // of the document: Now keeps the wall's playing pictures (keepslots.js).
  if (!(module.swap && module.swap(main, body))) main.innerHTML = body;
  if (hadSkeleton && !main.querySelector(".skeleton")) easeIn();
  if (module.after) module.after(main, ctx);
  placeStrips(main, strips);
  widenReads(module, ctx);
  if (keepPlace) {
    // Follow the anchored content to its new place: the pixel restore alone
    // lands on different content whenever the redraw changed a height above
    // the reader. Nothing is written when the page is already there.
    const anchorEl = anchor ? resolveAnchor(main, anchor) : null;
    const shift = anchorEl ? scrollShift(anchorEl, anchor, line) : 0;
    const to = restoreTarget(y, shift, window.scrollY, hold.scrolling);
    if (to !== null) window.scrollTo(0, to);
    if (focusSnap) restoreFocus(main, focusSnap);
  }
  if (current.view !== "now") hideStage();
  root.setAttribute("data-view", current.view);
  shell.setThumb(root, module.thumb ? module.thumb(ctx) : null);
  drawShell();
}

// ---- redraws that wait for the reader's finger ---------------------------------
// A poll's new data redraws the page. While a touch is down, or the page
// scrolled a moment ago, that redraw waits and is applied once the scroll has
// settled (redraw.js); a redraw the reader asked for (a pull, a stage switch)
// does not wait.
const hold = makeHold({
  now: () => Date.now(),
  setTimer: (fn, ms) => window.setTimeout(fn, ms),
  clearTimer: (id) => window.clearTimeout(id),
  apply: () => draw(true),
});
// The end is heard on the touched element itself: a pull redraws <main> and
// removes it, and nothing from a removed element reaches window.
window.addEventListener("touchstart", (e) => {
  hold.touchStart();
  endOnce(e.target, () => hold.touchEnd());
}, { passive: true });
// Turning the screen across the breakpoint redraws the current view once.
onCross(() => {
  if (!isPhone()) shell.closeMore(true);
  draw(true);
});
window.addEventListener("scroll", () => hold.scrolled(), { passive: true });
window.addEventListener("scrollend", () => hold.scrollEnd(), { passive: true });
window.addEventListener("overseer:redraw", () => draw(true));

let entered = false;

async function route() {
  clearStatusAnnouncement();
  let hash = location.hash;
  if (!hash || hash === "#" || hash === "#/") {
    const to = lastPage() || "#/now";
    history.replaceState(null, "", to);
    hash = to;
  }
  await waitForRouteRealm(hash, hasRealmLists(), realmReady);
  if (location.hash !== hash) return;
  const old = legacy(hash);
  if (old) { history.replaceState(null, "", old); hash = old; }
  const parsed = parse(hash);
  const r = resolve(parsed);
  if (r.redirect) { history.replaceState(null, "", r.redirect); return route(); }
  saveLastPage(hash);
  const module = await loadView(r.view);
  // Navigated on again while the module loaded: the newer route() owns
  // the page now, and drawing this one would put the wrong view under
  // the hash and poll its reads.
  if (location.hash !== hash) return;
  await Promise.all((module.css || []).map(useCss));
  if (location.hash !== hash) return;
  const ctx = {
    view: r.view, section: r.section, params: r.params, query: parsed.query, hash,
    get: api.peek, isPhone: isPhone(), previousVisit: previousVisit(),
  };
  const reads = module.reads(ctx) || [];
  const once = onceReads(module, ctx);
  const fresh = !current || current.hash !== hash;
  current = { view: r.view, section: r.section, module, ctx, reads, once, hash };
  document.title = (module.title ? module.title(ctx) : "Overseer") + " | Overseer";
  draw(!fresh);
  if (fresh) {
    window.scrollTo(0, update.takePlace(hash));
    // The first view of a visit leaves focus where the browser starts. Moved here
    // by script before any click, it reads as a keyboard's and rings the page.
    if (entered) main.focus({ preventScroll: true });
    entered = true;
    easeIn();
  }
  api.watch(current.reads, module.every || 15000, module.quick, current.once);
  startBadges();
}

api.onChange((path, changed) => {
  if (!current) return;
  if (path === "/api/v2/roster" && current.reads.includes("/api/v2/roster")) {
    const membersBadge = badgeProviders.find((b) => b.section === "members");
    if (membersBadge) shell.setBadge(membersBadge.section, membersBadge.compute(api.peek, badgeCtx()));
  }
  if (changed && (current.reads.includes(path) || current.once.includes(path))) hold.request();
  else drawShell();
});

window.addEventListener("hashchange", () => {
  if (update.reloadIfPending()) return;
  search.close(true);
  shell.closeMore(true);
  route();
});

// ---- global controls ---------------------------------------------------------
document.addEventListener("click", (e) => {
  const a = e.target.closest("[data-action]");
  if (!a) return;
  const what = a.getAttribute("data-action");
  if (what === "search") { e.preventDefault(); search.open(); }
  else if (what === "more") { e.preventDefault(); shell.toggleMore(root); }
  else if (what === "theme") { e.preventDefault(); toggleTheme(); }
  else if (what === "refresh") { e.preventDefault(); triggerRefresh(); }
  else if (what === "slash-shortcut") { e.preventDefault(); toggleSlashShortcut(); }
  else if (what === "retry") { e.preventDefault(); api.refreshNow(); }
  else if (what === "skip") { e.preventDefault(); main.focus(); }
});

document.addEventListener("keydown", (e) => {
  if (!search.shouldOpenSearchKey(e, {
    isOpen: search.isOpen(),
    slashEnabled: savedSlashShortcut(),
    activeElement: document.activeElement,
  })) return;
  e.preventDefault();
  search.open();
});

gestures.install(main, {
  onPull(show) { if (show !== pulling) { pulling = show; draw(true); } },
  onRefresh() { triggerRefresh(); },
});

tooltip.install();
update.install();
installWorker();

document.addEventListener("visibilitychange", () => { if (document.hidden) stampVisit(); });
window.addEventListener("pagehide", stampVisit);
// Back on the network: read at once, as api.js does when the page is shown again.
window.addEventListener("online", () => { if (!document.hidden) api.refreshNow(); });
// The data age counts up by the second, between the reads that reset it.
window.setInterval(() => {
  if (document.hidden) return;
  const health = api.health(ageReads());
  shell.updateAge(root, health);
  shell.updateDeploy(root, health);
}, shell.AGE_TICK_MS);

// ---- realm tag and operator flag (read once) ------------------------------------
const realmReady = api.loadBoot("/api/realm");
api.loadBoot("/api/v2/operator");

// ---- realm state banner (realmstate.js): whatever is on screen -------------------
// Read on its own pace, not with the view's reads: a realm that is down is
// news on every page. A failed read leaves the last answer on screen.
const REALM_STATE_PATH = "/api/v2/realm-status";
function refreshRealmState() {
  if (document.hidden) return;
  api.load(REALM_STATE_PATH).then((e) => {
    shell.setRealmState(e.data);
    shell.updateRealmState(root);
  });
}
refreshRealmState();
window.setInterval(refreshRealmState, 30000);

// ---- nav badges (badges.js): refreshed every minute, whatever is on screen --
function badgeCtx() {
  return {
    previousVisit: previousVisit(),
    viewReads: current ? current.reads : [],
  };
}

function refreshBadges() {
  if (document.hidden) return;
  const bctx = badgeCtx();
  // The bar's pill is on every page; Now reads this itself.
  if (!bctx.viewReads.includes("/api/v3/now")) api.loadAll(["/api/v3/now"]);
  badgeProviders.forEach((b) => {
    const paths = (typeof b.reads === "function" ? b.reads(bctx) : b.reads) || [];
    const run = paths.length ? api.loadAll(paths) : Promise.resolve();
    run.then(() => {
      shell.setBadge(b.section, b.compute(api.peek, bctx));
      drawShell();
    });
  });
}
const startBadges = afterFirstDraw(refreshBadges, 60000, (fn, ms) => window.setInterval(fn, ms));

// ---- easing in -------------------------------------------------------------------
// A new page, and a page's first data replacing its skeletons, ease in
// (app.css, main.enter). The reduced-motion rule there turns it off.
// The class comes off once the motion is done, so a later redraw (a poll's
// new data) does not ease in again.
let easing = 0;
function easeIn() {
  main.classList.remove("enter");
  void main.offsetWidth;
  main.classList.add("enter");
  window.clearTimeout(easing);
  easing = window.setTimeout(() => main.classList.remove("enter"), 400);
}

// iOS Safari applies :active (the press feedback in app.css) only on a page
// that listens for touches.
document.addEventListener("touchstart", () => {}, { passive: true });

// ---- the realm's families and guilds (families.js) ------------------------------
// Family and guild routes wait until the lists are known; other routes load
// immediately. A saved copy can supply the lists at once, and later answers
// are learned too.
api.onChange((path) => {
  if (path === "/api/v3/now") {
    shell.setPill(realmPill());
    shell.updatePill(root);
  } else if (path === "/api/realm") {
    const d = api.peek(path).data;
    shell.setDeploy(d && d.deploy);
    if (d && d.realm) shell.setRealmTag(d.realm);
    if (learnRealm(d) || (d && (d.deploy || d.realm))) drawShell();
  } else if (path === "/api/v2/operator") {
    const d = api.peek(path).data;
    if (d !== undefined) { shell.setOperator(!!d.enabled); drawShell(); }
  }
});
function hasRealmLists() {
  const data = api.peek("/api/realm").data;
  return !!data && Array.isArray(data.families) && Array.isArray(data.guilds);
}
learnRealm(api.peek("/api/realm").data);
route();
