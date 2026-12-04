// The frame around every view: the sidebar (760px and wider), the phone
// header and bottom tab bar, the data-age readout, badges and the theme
// button. Drawn once; `update` moves the current item, badges and age.

import { html, raw, ago } from "./ui.js";
import { families, guilds } from "./families.js";
import { marker } from "./deploy.js";
import { realmLine } from "./realmstate.js";

const NAV = [
  { key: "now", label: "Now", icon: "pulse", href: "#/now" },
  { key: "guilds", label: "Guilds", icon: "users-three", href: "#/guilds" },
  { key: "members", label: "Members", icon: "user-list", href: "#/members" },
  { key: "quests", label: "Quests", icon: "scroll", href: "#/quests" },
  { key: "raid", label: "Raid", icon: "sword", href: "#/raid/mc" },
  { key: "economy", label: "Economy", icon: "coins", href: "#/economy" },
  { key: "gaming", label: "Gaming", icon: "game-controller", href: "#/gaming" },
];

// The guilds' links (the Guilds and Raid sub-items) and the families' ones are
// the realm's own families and guilds (families.js), so they are drawn when
// the nav is.
const familyLinks = () => families().map((f) => [f.key + " family", "#/now/family/" + f.slug]);
const guildLinks = (prefix) => guilds().map((g) => [g.name, prefix + g.slug]);

const SUBS = {
  get now() { return [["Now", "#/now"], ...familyLinks(), ["World map", "#/now/map"], ["Server", "#/now/server"]]; },
  get guilds() { return guildLinks("#/guilds/"); },
  members: [["Roster", "#/members"], ["Gear", "#/members/gear"], ["Gear changes", "#/gear-changes"]],
  get raid() { return guildLinks("#/raid/mc/"); },
  economy: [["Bags and gold", "#/economy"], ["Auction house", "#/economy/auction"], ["Trades", "#/economy/trades"], ["Skill levels", "#/economy/professions"], ["Guild bank", "#/economy/bank"]],
};

// Badges set by sections: {members: {n, tone, href}, guilds: {n, tone}}.
const badges = {};
let realmTag = "";
let deployInfo;
let operatorOn = false;
let realmState;

export function setBadge(section, badge) { badges[section] = badge || null; }
export function setRealmTag(tag) { realmTag = tag || ""; }
export function setDeploy(d) { deployInfo = d || undefined; }
export function setOperator(on) { operatorOn = !!on; }
export function setRealmState(s) { realmState = s || undefined; }

function hrefFor(n) {
  const b = badges[n.key];
  return b && b.href ? b.href : n.href;
}

function sideNav(section, hash) {
  return NAV.map((n) => {
    const cur = n.key === section;
    const b = badges[n.key];
    const icon = "ph" + (cur ? "-fill" : "") + " ph-" + n.icon;
    const subs = cur ? (SUBS[n.key] || []).map(([label, href]) => {
      const on = hash === href || hash.startsWith(href + "/") || hash.startsWith(href + "?");
      return html`<a class="subnav" href="${href}"${on ? raw(' aria-current="page"') : ""}>${label}</a>`;
    }) : "";
    return html`<a class="navlink" href="${hrefFor(n)}"${cur ? raw(' aria-current="page"') : ""}><i class="${icon}" aria-hidden="true"></i><span class="label">${n.label}</span>${b && b.n ? html`<span class="badge badge-${b.tone || "accent"}" aria-label="${b.label || ""}">${b.n}</span>` : ""}</a>${subs}`;
  });
}

function tabBar(section) {
  return NAV.map((n) => {
    const cur = n.key === section;
    const b = badges[n.key];
    const icon = "ph" + (cur ? "-fill" : "") + " ph-" + n.icon;
    return html`<a class="tab" href="${hrefFor(n)}"${cur ? raw(' aria-current="page"') : ""}><i class="${icon}" aria-hidden="true"></i>${n.label}${b && b.n ? html`<span class="dot dot-${b.tone || "accent"}" aria-label="${b.label || ""}"></span>` : ""}</a>`;
  });
}

export function mount(root) {
  root.innerHTML = html`
<aside class="sidebar" aria-label="Overseer">
  <a class="brand" href="#/now"><span class="brand-name">Overseer</span><span class="tag tag-neutral" data-slot="realm"></span></a>
  <button type="button" class="search-btn" data-action="search"><i class="ph ph-magnifying-glass" aria-hidden="true"></i><span style="flex:1">Search</span><span class="kbd" aria-hidden="true">/</span></button>
  <nav aria-label="Sections" data-slot="sidenav"></nav>
  <div class="sidebar-foot">
    <div class="age" data-slot="age"></div>
    <div class="age deploy" data-slot="deploy" hidden></div>
    <a class="op-link" href="#/operator" data-slot="op"></a>
    <button type="button" class="btn btn-secondary theme-btn" data-action="theme"></button>
  </div>
</aside>
<div class="column">
  <div class="realm-state" data-slot="realm-state" role="status" hidden></div>
  <!-- Now's stage on a phone (views/now/stage.js). Drawn once, outside <main>, so a redraw never touches it; first in the column, so the picture is at the top edge at load. -->
  <section class="stage" id="stage" aria-label="Live picture" hidden>
    <div class="stage-strip" data-stage-strip>
      <span class="stage-strip-dot" aria-hidden="true"></span>
      <span class="stage-msg">Checking live picture</span>
      <button type="button" class="stage-retry" data-stage-retry hidden>Retry</button>
      <button type="button" class="btn btn-icon" aria-label="Search" data-action="search"><i class="ph ph-magnifying-glass" aria-hidden="true"></i></button>
      <a class="btn btn-icon op-icon" href="#/operator" data-slot="op-icon" aria-label="Operator actions: off" data-state="off"><i class="ph ph-lock-simple" aria-hidden="true"></i></a>
      <button type="button" class="btn btn-icon" data-action="theme" data-slot="theme-icon"></button>
    </div>
    <div class="st-slot stage-slot" data-stream=""></div>
    <div class="stage-switch" role="group" aria-label="Family on stage" hidden></div>
  </section>
  <header class="topbar">
    <span class="age" data-slot="age-short"></span>
    <span class="age deploy" data-slot="deploy" hidden></span>
    <button type="button" class="btn btn-icon" aria-label="Search" data-action="search"><i class="ph ph-magnifying-glass" aria-hidden="true"></i></button>
    <a class="btn btn-icon op-icon" href="#/operator" data-slot="op-icon" aria-label="Operator actions: off" data-state="off"><i class="ph ph-lock-simple" aria-hidden="true"></i></a>
    <button type="button" class="btn btn-icon" data-action="theme" data-slot="theme-icon"></button>
  </header>
  <main class="main" id="main" tabindex="-1"></main>
  <nav data-slot="thumb" aria-label="Switch guild" hidden></nav>
  <span class="sr-only" role="status" data-slot="age-state"></span>
  <nav class="tabbar" aria-label="Sections" data-slot="tabbar"></nav>
</div>`.s;
}

export function update(root, opts) {
  const { section, hash, health, theme } = opts;
  root.querySelector('[data-slot="sidenav"]').innerHTML = sideNav(section, hash).map(String).join("");
  root.querySelector('[data-slot="tabbar"]').innerHTML = tabBar(section).map(String).join("");
  root.querySelectorAll('[data-slot="realm"]').forEach((el) => { el.textContent = realmTag; el.hidden = !realmTag; });
  updateAge(root, health);
  updateDeploy(root, health);
  updateRealmState(root);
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

export { NAV, SUBS };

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
