// The frame around every view: the top bar (760px and wider), the phone
// header and bottom tab bar, the data-age readout, badges and the theme
// button. Drawn once; `update` moves the current item, badges and age.

import { html, raw, ago } from "./ui.js";
import { marker } from "./deploy.js";
import { realmLine } from "./realmstate.js";
import { openModal } from "./modal.js";

const NAV = [
  { key: "now", label: "Now", icon: "pulse", href: "#/now" },
  { key: "guilds", label: "Guilds", icon: "users-three", href: "#/guilds" },
  { key: "runs", label: "Runs", icon: "door-open", href: "#/runs" },
  { key: "members", label: "Members", icon: "user-list", href: "#/members" },
  { key: "quests", label: "Quests", icon: "scroll", href: "#/quests" },
  { key: "raid", label: "Raid", icon: "sword", href: "#/raid/mc" },
  { key: "economy", label: "Economy", icon: "coins", href: "#/economy" },
  { key: "gaming", label: "Gaming", icon: "game-controller", href: "#/gaming" },
];

const PRIMARY_KEYS = ["now", "guilds", "runs", "members"];
const PRIMARY_SET = new Set(PRIMARY_KEYS);
const PRIMARY_NAV = PRIMARY_KEYS.map((k) => NAV.find((n) => n.key === k)).filter(Boolean);
const MORE_NAV = NAV.filter((n) => !PRIMARY_SET.has(n.key));
const MORE_SET = new Set(MORE_NAV.map((n) => n.key));
const MORE_ICON = '<svg class="tab-ic" viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.75"/><circle cx="12" cy="12" r="1.75"/><circle cx="19" cy="12" r="1.75"/></svg>';
const KEYBOARD_ICON = '<svg class="kbd-ic" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="5" width="20" height="14" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/></svg>';

// Badges set by sections: {members: {n, tone, href}, guilds: {n, tone}}.
const badges = {};
let realmTag = "";
let deployInfo;
let operatorOn = false;
let realmState;
let currentSection = "";
let moreScrim = null;
let moreModal = null;
let moreRoot = null;
let moreTrigger = null;

export function setBadge(section, badge) { badges[section] = badge || null; }
export function setRealmTag(tag) { realmTag = tag || ""; }
export function setDeploy(d) { deployInfo = d || undefined; }
export function setOperator(on) { operatorOn = !!on; }
export function setRealmState(s) { realmState = s || undefined; }

function hrefFor(n) {
  const b = badges[n.key];
  return b && b.href ? b.href : n.href;
}

function navLink(n, section) {
  const cur = n.key === section;
  const b = badges[n.key];
  return html`<a class="navlink" href="${hrefFor(n)}"${cur ? raw(' aria-current="page"') : ""}><span class="label">${n.label}</span>${b && b.n ? html`<span class="badge badge-${b.tone || "accent"}" aria-label="${b.label || ""}">${b.n}</span>` : ""}</a>`;
}

// The four sections of the top bar. The rest are in its More menu.
function sideNav(section) {
  return PRIMARY_NAV.map((n) => navLink(n, section));
}

function barMenu(section) {
  const extra = [["Gear changes", "#/gear-changes"], ["World map", "#/now/map"], ["Server", "#/now/server"]].map(([label, href]) => html`<a class="navlink" href="${href}"><span class="label">${label}</span></a>`);
  return MORE_NAV.map((n) => navLink(n, section)).concat(extra);
}

export function sectionTitle(section) {
  const n = NAV.find((x) => x.key === section);
  return n ? n.label : "Overseer";
}

// "20/20 online", beside a dot that says whether the realm answers.
let pill = null;
export function setPill(p) { pill = p || null; }

export function updatePill(root) {
  const p = pill || {};
  const words = [p.online, p.up].filter(Boolean);
  if (!words.length) words.push("not measured");
  root.querySelectorAll('[data-slot="pill"]').forEach((el) => {
    // nosemgrep: elder-js-unescaped-html-sink -- escaped via ui.js html tag
    el.innerHTML = html`<span class="pill-dot" data-state="${p.state || "unknown"}" aria-hidden="true"></span><span class="sr-only">${p.state === "up" ? "Worldserver up. " : p.state === "down" ? "Worldserver not answering. " : ""}</span>${words.map((w, i) => html`${i ? html`<span class="pill-sep" aria-hidden="true">\u00b7</span>` : ""}<span class="${i ? "pill-more" : "pill-main"}">${w}</span>`)}`.s;
  });
}

function moreBadge() {
  const active = MORE_NAV.map((n) => badges[n.key]).filter((b) => b && b.n);
  if (!active.length) return null;
  const tone = active.some((b) => b.tone === "warn") ? "warn" : (active[0].tone || "accent");
  const label = active.map((b) => b.label).filter(Boolean).join(", ");
  return { n: active.reduce((s, b) => s + b.n, 0), tone, label };
}

function tabBar(section) {
  const items = PRIMARY_NAV.map((n) => {
    const cur = n.key === section;
    const b = badges[n.key];
    const icon = "ph" + (cur ? "-fill" : "") + " ph-" + n.icon;
    return html`<a class="tab" href="${hrefFor(n)}"${cur ? raw(' aria-current="page"') : ""}><i class="${icon}" aria-hidden="true"></i>${n.label}${b && b.n ? html`<span class="dot dot-${b.tone || "accent"}" aria-label="${b.label || ""}"></span>` : ""}</a>`;
  });
  const open = isMoreOpen();
  const active = MORE_SET.has(section);
  const mb = moreBadge();
  items.push(html`<button type="button" class="tab tab-more" data-action="more" aria-haspopup="dialog" aria-expanded="${open ? "true" : "false"}" aria-controls="more-sheet"${active ? raw(' data-active="true"') : ""}>${raw(MORE_ICON)}More${mb ? html`<span class="dot dot-${mb.tone}" aria-label="${mb.label}"></span>` : ""}</button>`);
  return items;
}

export function moreSheetItems(section) {
  return MORE_NAV.map((n) => {
    const cur = n.key === section;
    const b = badges[n.key];
    const icon = "ph" + (cur ? "-fill" : "") + " ph-" + n.icon;
    return html`<a class="more-link" href="${hrefFor(n)}"${cur ? raw(' aria-current="page"') : ""}><i class="${icon}" aria-hidden="true"></i><span class="label">${n.label}</span>${b && b.n ? html`<span class="dot dot-${b.tone || "accent"}" aria-label="${b.label || ""}"></span>` : ""}</a>`;
  });
}

function ensureMoreSheet() {
  if (moreScrim || typeof document === "undefined" || !document.body) return moreScrim;
  moreScrim = document.createElement("div");
  moreScrim.className = "scrim more-scrim";
  moreScrim.hidden = true;
  // nosemgrep: elder-js-unescaped-html-sink -- static markup escaped via ui.js html tag
  moreScrim.innerHTML = html`<div class="sheet more-sheet" id="more-sheet" role="dialog" aria-modal="true" aria-labelledby="more-sheet-title"><span class="grab" aria-hidden="true"></span><div class="more-head"><h2 class="more-title" id="more-sheet-title">More sections</h2><button type="button" class="btn btn-ghost more-close" data-close>Close</button></div><nav class="more-list" aria-label="Additional sections"></nav></div>`.s;
  document.body.appendChild(moreScrim);
  moreScrim.addEventListener("click", (e) => {
    if (e.target === moreScrim || (e.target.closest && e.target.closest("[data-close]"))) closeMore(false);
    else if (e.target.closest && e.target.closest(".more-link")) closeMore(true);
  });
  return moreScrim;
}

function syncMoreButton() {
  if (!moreRoot || typeof moreRoot.querySelector !== "function") return;
  const btn = moreRoot.querySelector('[data-action="more"]');
  if (btn && typeof btn.setAttribute === "function") {
    btn.setAttribute("aria-expanded", isMoreOpen() ? "true" : "false");
  }
}

function renderMoreSheet(section) {
  if (!moreScrim) return;
  const list = moreScrim.querySelector(".more-list");
  // nosemgrep: elder-js-unescaped-html-sink -- escaped via ui.js html tag
  if (list) list.innerHTML = moreSheetItems(section).map(String).join("");
}

export function isMoreOpen() {
  return !!moreScrim && !moreScrim.hidden;
}

export function openMore(root) {
  if (root) moreRoot = root;
  const scrim = ensureMoreSheet();
  if (!scrim || isMoreOpen()) return;
  moreTrigger =
    (moreRoot && typeof moreRoot.querySelector === "function" && moreRoot.querySelector('[data-action="more"]')) ||
    (typeof document !== "undefined" ? document.activeElement : null);
  renderMoreSheet(currentSection);
  scrim.hidden = false;
  syncMoreButton();
  if (!moreModal) {
    moreModal = openModal({
      scrim,
      dialog: scrim.querySelector(".more-sheet") || scrim,
      onClose: (opts) => closeMore(!!(opts && opts.quiet)),
      returnFocus: () =>
        (moreRoot && typeof moreRoot.querySelector === "function" && moreRoot.querySelector('[data-action="more"]')) ||
        moreTrigger,
    });
  }
  const target =
    scrim.querySelector('.more-link[aria-current="page"]') ||
    scrim.querySelector(".more-link") ||
    scrim.querySelector(".more-sheet");
  if (target && typeof target.focus === "function") target.focus({ preventScroll: true });
}

export function closeMore(navigated) {
  if (!moreScrim || moreScrim.hidden) return;
  moreScrim.hidden = true;
  syncMoreButton();
  if (moreModal) {
    const m = moreModal;
    moreModal = null;
    m.close({ quiet: !!navigated });
  }
}

export function toggleMore(root) {
  if (isMoreOpen()) closeMore(false);
  else openMore(root);
}

export function mount(root) {
  root.innerHTML = html`
<header class="deskbar" aria-label="Overseer">
  <div class="deskbar-in">
    <div class="bar-lead">
      <a class="bar-title" href="#/now" data-slot="bar-title"></a>
      <a class="bar-pill" href="#/now/server" data-slot="pill"></a>
    </div>
    <div class="bar-end">
      <nav class="bar-nav" aria-label="Sections" data-slot="sidenav"></nav>
      <details class="bar-more" data-slot="bar-more">
        <summary class="navlink"><span class="label">More</span><i class="ph ph-caret-down" aria-hidden="true"></i></summary>
        <div class="bar-menu">
          <nav aria-label="More sections" data-slot="barmenu"></nav>
          <div class="bar-tools">
            <span class="tag tag-neutral" data-slot="realm"></span>
            <div class="age" data-slot="age"></div>
            <div class="age deploy" data-slot="deploy" hidden></div>
            <button type="button" class="btn btn-secondary refresh-btn" data-action="refresh" aria-label="Refresh data"><i class="ph ph-arrows-clockwise" aria-hidden="true"></i><span>Refresh</span></button>
            <a class="op-link" href="#/operator" data-slot="op"></a>
            <button type="button" class="btn btn-secondary shortcut-btn" data-action="slash-shortcut" data-slot="slash-toggle" aria-pressed="true"></button>
            <button type="button" class="btn btn-secondary theme-btn" data-action="theme"></button>
          </div>
        </div>
      </details>
      <button type="button" class="search-btn" data-action="search"><i class="ph ph-magnifying-glass" aria-hidden="true"></i><span class="search-words">Search families, zones...</span><span class="kbd" data-slot="slash-kbd" aria-hidden="true">/</span></button>
    </div>
  </div>
</header>
<div class="column">
  <div class="realm-state" data-slot="realm-state" role="status" hidden></div>
  <header class="topbar">
    <div class="topbar-row">
      <a class="bar-title" href="#/now" data-slot="bar-title"></a>
      <a class="bar-pill" href="#/now/server" data-slot="pill"></a>
      <span class="age" data-slot="age-short"></span>
      <span class="age deploy" data-slot="deploy" hidden></span>
    </div>
    <div class="topbar-row">
      <button type="button" class="search-btn" data-action="search" aria-label="Search"><i class="ph ph-magnifying-glass" aria-hidden="true"></i><span class="search-words">Search families, zones...</span></button>
      <button type="button" class="btn btn-icon" aria-label="Refresh data" data-action="refresh"><i class="ph ph-arrows-clockwise" aria-hidden="true"></i></button>
      <a class="btn btn-icon op-icon" href="#/operator" data-slot="op-icon" aria-label="Operator actions: off" data-state="off"><i class="ph ph-lock-simple" aria-hidden="true"></i></a>
      <button type="button" class="btn btn-icon" data-action="theme" data-slot="theme-icon"></button>
    </div>
  </header>
  <!-- Now's stage on a phone (views/now/stage.js). Drawn once, outside <main>, so a redraw never touches it; under the header, and it stays at the top edge as the page scrolls. -->
  <section class="stage" id="stage" aria-label="Live picture" hidden>
    <div class="stage-strip" data-stage-strip>
      <span class="stage-strip-dot" aria-hidden="true"></span>
      <span class="stage-msg">Checking live picture</span>
      <button type="button" class="stage-retry" data-stage-retry hidden>Retry</button>
    </div>
    <div class="st-slot stage-slot" data-stream=""></div>
    <div class="stage-switch" role="group" aria-label="Family on stage" hidden></div>
  </section>
  <main class="main" id="main" tabindex="-1"></main>
  <nav data-slot="thumb" aria-label="Switch guild" hidden></nav>
  <span class="sr-only" role="status" data-slot="age-state"></span>
  <div class="sr-only" role="status" aria-live="polite" aria-atomic="true" data-slot="live-status"></div>
  <span class="sr-only" role="status" aria-live="polite" data-slot="clipboard-status"></span>
  <nav class="tabbar" aria-label="Sections" data-slot="tabbar"></nav>
</div>`.s;
}

export function update(root, opts) {
  const { section, hash, health, theme, slashShortcut, refreshing } = opts;
  currentSection = section || "";
  moreRoot = root;
  root.querySelector('[data-slot="sidenav"]').innerHTML = sideNav(section).map(String).join("");
  drawBar(root, section, hash);
  root.querySelector('[data-slot="tabbar"]').innerHTML = tabBar(section).map(String).join("");
  if (isMoreOpen()) renderMoreSheet(currentSection);
  root.querySelectorAll('[data-slot="realm"]').forEach((el) => { el.textContent = realmTag; el.hidden = !realmTag; });
  updateAge(root, health);
  updateDeploy(root, health);
  updateRealmState(root);
  const slashOn = slashShortcut !== false;
  const kbd = root.querySelector('[data-slot="slash-kbd"]');
  if (kbd) kbd.hidden = !slashOn;
  const slashBtn = root.querySelector('[data-slot="slash-toggle"]');
  if (slashBtn) {
    slashBtn.setAttribute("aria-pressed", slashOn ? "true" : "false");
    // nosemgrep: elder-js-unescaped-html-sink -- static SVG icon and fixed On/Off label via ui.js html tag
    slashBtn.innerHTML = html`${raw(KEYBOARD_ICON)}<span>Slash shortcut: ${slashOn ? "On" : "Off"}</span>`.s;
  }
  if (refreshing !== undefined) setRefreshing(root, refreshing);
  const themeLabel = theme === "light" ? "Dark theme" : "Light theme";
  const themeIcon = theme === "light" ? "ph ph-moon" : "ph ph-sun";
  root.querySelectorAll('[data-action="theme"]').forEach((b) => {
    b.setAttribute("aria-label", themeLabel);
    b.innerHTML = b.classList.contains("btn-icon")
      ? html`<i class="${themeIcon}" aria-hidden="true"></i>`.s
      : html`<i class="${themeIcon}" aria-hidden="true"></i>${themeLabel}`.s;
  });
  const opLabel = "Operator actions: " + (operatorOn ? "on" : "off");
  const opIcon = "ph ph-lock-simple" + (operatorOn ? "-open" : "");
  const op = root.querySelector('[data-slot="op"]');
  // nosemgrep: elder-js-unescaped-html-sink -- escaped via ui.js html tag from fixed icon/label strings
  if (op) op.innerHTML = html`<i class="${opIcon}" aria-hidden="true"></i>${opLabel}`.s;
  root.querySelectorAll('[data-slot="op-icon"]').forEach((el) => {
    el.setAttribute("aria-label", opLabel);
    el.setAttribute("data-state", operatorOn ? "on" : "off");
    // nosemgrep: elder-js-unescaped-html-sink -- escaped via ui.js html tag from fixed icon class
    el.innerHTML = html`<i class="${opIcon}" aria-hidden="true"></i>`.s;
  });
}

let drawnHash = "";

function drawBar(root, section, hash) {
  const menu = root.querySelector('[data-slot="barmenu"]');
  // nosemgrep: elder-js-unescaped-html-sink -- escaped via ui.js html tag
  if (menu) menu.innerHTML = barMenu(section).map(String).join("");
  root.querySelectorAll('[data-slot="bar-title"]').forEach((el) => { el.textContent = sectionTitle(section); });
  const more = root.querySelector('[data-slot="bar-more"]');
  if (more) {
    more.setAttribute("data-active", MORE_SET.has(section) ? "true" : "false");
    if (hash !== drawnHash) more.open = false;
  }
  drawnHash = hash;
  updatePill(root);
}

export function setRefreshing(root, busy) {
  if (!root || typeof root.querySelectorAll !== "function") return;
  const active = !!busy;
  root.querySelectorAll('[data-action="refresh"]').forEach((b) => {
    b.disabled = active;
    if (typeof b.setAttribute === "function") b.setAttribute("aria-busy", active ? "true" : "false");
  });
  if (active && typeof root.querySelector === "function") {
    const el = root.querySelector('[data-slot="age-state"]');
    if (el) el.textContent = "Refreshing data";
  }
}

export function updateAge(root, health) {
  const h = health || { state: "loading", at: 0 };
  const secs = h.at ? (Date.now() - h.at) / 1000 : null;
  const long = h.state === "loading" ? "Reading the world" : h.state === "error" ? "The world did not answer" : "Data " + ago(secs);
  const short = h.state === "loading" ? "reading" : h.state === "error" ? "no answer" : ago(secs);
  const dot = html`<span class="age-dot" data-state="${h.state}" aria-hidden="true"></span>`;
  const a = root.querySelector('[data-slot="age"]');
  const b = root.querySelector('[data-slot="age-short"]');
  if (a) a.innerHTML = html`${dot}<span>${long}</span>`.s;
  if (b) b.innerHTML = html`${dot}<span>${short}</span>`.s;
  sayAgeState(root, h.state);
}

export function updateRealmState(root) {
  const el = root.querySelector('[data-slot="realm-state"]');
  if (!el) return;
  const line = realmLine(realmState);
  el.hidden = !line.show;
  el.setAttribute("data-tone", line.tone);
  el.textContent = line.text;
}

export function updateDeploy(root, health) {
  const dep = marker(deployInfo, health && health.state);
  root.querySelectorAll('[data-slot="deploy"]').forEach((el) => {
    el.textContent = dep.text;
    el.hidden = !dep.text;
    el.setAttribute("data-restarting", dep.restarting ? "1" : "0");
  });
}

// The floating guild switch on phone (Guilds and Raid).
export function setThumb(root, opts) {
  const slot = root.querySelector('[data-slot="thumb"]');
  slot.hidden = !opts;
  if (!opts) { slot.innerHTML = ""; return; }
  slot.innerHTML = html`<div class="thumb"><div class="seg" role="group" aria-label="${opts.label}">${opts.items.map((o) => html`<a href="${o.href}"${o.current ? raw(' aria-current="page"') : ""}>${o.label}</a>`)}</div></div>`.s;
}

export { NAV, PRIMARY_KEYS };

// ---- the ticking age -----------------------------------------------------------
// The age is redrawn every second (main.js), which is too often for a live
// region: a screen reader would read "Data 4s ago" without end. So the
// counting text is silent, and one polite region says only when the state of
// the data changes.
export const AGE_TICK_MS = 1000;
const AGE_WORDS = {
  loading: "Reading the world",
  fresh: "Data is current",
  stale: "Data is stale: the world stopped answering",
  error: "The world did not answer",
};
let saidState = "";

function sayAgeState(root, state) {
  if (state === saidState) return;
  const el = root.querySelector('[data-slot="age-state"]');
  if (!el) return;
  saidState = state;
  el.textContent = AGE_WORDS[state] || "";
}
