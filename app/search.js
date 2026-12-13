// Global search: "/" anywhere or the search button opens it, Esc closes it,
// arrows move through the hits, Enter opens one. Providers answer a query
// with groups of hits ({label, rows: [{name, sub, href, color, item}]}).
// The shell ships the pages provider; /api/v2/search adds members, items,
// quests, dungeons and runs.

import { html, raw } from "./ui.js";
import { families, guilds } from "./families.js";
import { openModal } from "./modal.js";

const providers = [];
let scrim = null;
let input = null;
let list = null;
let status = null;
let shortcutBtn = null;
let slashEnabled = true;
let modal = null;
let seq = 0;

export function addProvider(fn) { providers.push(fn); }

// The family and guild pages are the realm's own (families.js), listed when
// a query is asked.
const pages = () => [
  ["Now", "#/now", "Realm, families, live streams"],
  ...families().map((f) => [f.key + " family", "#/now/family/" + f.slug, "Family board"]),
  ["World map", "#/now/map", "Where everyone is"],
  ["Server", "#/now/server", "Server tiers"],
  ...guilds().map((g) => [g.name, "#/guilds/" + g.slug, "Guild progress"]),
  ...guilds().map((g) => [g.name + " runs", "#/guilds/" + g.slug + "/runs", "Dungeon runs"]),
  ...guilds().map((g) => [g.name + " chronicle", "#/guilds/" + g.slug + "/chronicle", "Feed, loot, council, guild chat"]),
  ["Roster", "#/members", "Every member"],
  ["Stuck members", "#/members?stuck=1", "Who is stuck and why"],
  ["Gear", "#/members/gear", "Paperdolls"],
  ["Upgrades", "#/members/gear/upgrades", "What to wear next"],
  ["Gear table", "#/members/gear/table", "Every member's gear"],
  ...guilds().map((g) => ["Molten Core, " + g.name, "#/raid/mc/" + g.slug, "Raid readiness"]),
  ["Bags and gold", "#/economy", "Economy"],
  ["Auction house", "#/economy/auction", "Our listings"],
  ["Trades", "#/economy/trades", "Professions and recipes"],
  ["Skill levels", "#/economy/professions", "Profession levels"],
  ["Guild bank", "#/economy/bank", "Tabs and items"],
  ["Operator actions", "#/operator", "Locked unless turned on"],
];

addProvider((q) => {
  const rows = pages().filter(([name, , sub]) => (name + " " + sub).toLowerCase().includes(q))
    .slice(0, 6).map(([name, href, sub]) => ({ name, href, sub }));
  return rows.length ? [{ label: "Pages", rows }] : [];
});

function ensure() {
  if (scrim) return;
  scrim = document.createElement("div");
  scrim.className = "scrim search-scrim";
  scrim.hidden = true;
  scrim.innerHTML = html`<div class="search-box" role="dialog" aria-modal="true" aria-label="Search">
<div class="search-row"><i class="ph ph-magnifying-glass" aria-hidden="true"></i><input type="search" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="search-results" placeholder="Character, item, quest or dungeon" aria-label="Search" autocomplete="off" enterkeyhint="go"><button type="button" class="btn btn-ghost" data-close>Close</button></div>
<div class="search-status sr-only" role="status" aria-live="polite"></div>
<div class="search-results" id="search-results" role="listbox" aria-label="Results"></div>
<div class="search-foot"><button type="button" class="btn btn-ghost search-shortcut-btn" data-action="slash-shortcut" data-slot="slash-toggle" aria-pressed="true">Slash shortcut: On</button><span class="search-hint">Ctrl+K / Cmd+K</span></div></div>`.s;
  document.body.appendChild(scrim);
  input = scrim.querySelector("input");
  list = scrim.querySelector(".search-results");
  status = scrim.querySelector(".search-status");
  shortcutBtn = scrim.querySelector('[data-slot="slash-toggle"]');
  scrim.addEventListener("click", (e) => {
    if (e.target === scrim || e.target.closest("[data-close]")) close();
    else if (e.target.closest(".search-hit")) close(true);
  });
  input.addEventListener("input", () => run(input.value));
  scrim.addEventListener("keydown", onKey);
}

function hits() { return Array.from(list.querySelectorAll(".search-hit")); }

function setActive(all, index) {
  if (!all.length || index < 0 || index >= all.length) {
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    return;
  }
  all.forEach((a, k) => a.setAttribute("aria-selected", k === index ? "true" : "false"));
  input.setAttribute("aria-expanded", "true");
  const id = all[index].id || (typeof all[index].getAttribute === "function" ? all[index].getAttribute("id") : "");
  if (id) input.setAttribute("aria-activedescendant", id);
  else input.removeAttribute("aria-activedescendant");
}

function onKey(e) {
  const all = hits();
  const i = all.findIndex((a) => a.getAttribute("aria-selected") === "true");
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    if (!all.length) return;
    const j = e.key === "ArrowDown" ? Math.min(all.length - 1, i + 1) : Math.max(0, i - 1);
    setActive(all, j);
    if (typeof all[j].scrollIntoView === "function") all[j].scrollIntoView({ block: "nearest" });
  } else if (e.key === "Enter") {
    const pick = all[i >= 0 ? i : 0];
    if (pick) { e.preventDefault(); location.hash = pick.getAttribute("href"); close(true); }
  }
}

export const QUICK_ROWS = [
  { name: "Live now", href: "#/now", sub: "Families and live streams" },
  { name: "Stuck members", href: "#/members?stuck=1", sub: "Who is stuck and why" },
  { name: "World map", href: "#/now/map", sub: "Where everyone is" },
];

export const GROUP_ORDER = ["Members", "Runs", "Dungeons", "Pages", "Items", "Quests"];

export function orderGroups(groups) {
  const rank = (label) => {
    const i = GROUP_ORDER.indexOf(label);
    return i < 0 ? GROUP_ORDER.length : i;
  };
  return groups.slice().sort((a, b) => rank(a.label) - rank(b.label));
}

function renderGroups(groups) {
  let idx = 0;
  return groups.map((g) => html`<div class="search-group">${g.label}</div>${g.rows.map((r) => html`<a class="search-hit" id="${"search-hit-" + (idx++)}" role="option" aria-selected="false" href="${r.href}"${r.item ? raw(' data-item="' + Number(r.item) + '"') : ""}><span class="name"${r.color ? html` style="color:${r.color}"` : ""}>${r.name}</span><span class="sub">${r.sub || ""}</span></a>`)}`).join("");
}

async function run(text) {
  const q = text.trim().toLowerCase();
  const mine = ++seq;
  if (!q) {
    if (status) status.textContent = "";
    // nosemgrep: elder-js-unescaped-html-sink -- renderGroups escapes every field via ui.js html tag
    list.innerHTML = renderGroups([{ label: "Quick", rows: QUICK_ROWS }]);
    setActive(hits(), 0);
    return;
  }
  const answers = await Promise.all(providers.map((p) => Promise.resolve().then(() => p(q)).catch(() => [])));
  if (mine !== seq || !isOpen()) return;
  const groups = orderGroups(answers.flat().filter((g) => g && g.rows && g.rows.length));
  if (!groups.length) {
    const msg = 'Nothing matches "' + text.trim() + '".';
    list.innerHTML = html`<div class="search-note">${msg}</div>`.s;
    if (status) status.textContent = msg;
    setActive([], -1);
    return;
  }
  if (status) status.textContent = "";
  // nosemgrep: elder-js-unescaped-html-sink -- renderGroups escapes every field via ui.js html tag
  list.innerHTML = renderGroups(groups);
  setActive(hits(), 0);
}

export function syncShortcut(on) {
  slashEnabled = on !== false;
  if (!shortcutBtn) return;
  shortcutBtn.setAttribute("aria-pressed", slashEnabled ? "true" : "false");
  shortcutBtn.textContent = "Slash shortcut: " + (slashEnabled ? "On" : "Off");
}

export function shouldOpenSearchKey(e, opts) {
  const o = opts || {};
  if (!e || o.isOpen) return false;
  const key = String(e.key || "");
  if ((e.ctrlKey || e.metaKey) && !e.altKey && key.toLowerCase() === "k") return true;
  if (key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return false;
  if (o.slashEnabled === false) return false;
  const active = o.activeElement;
  const tag = (active && active.tagName) || "";
  if (/^(INPUT|SELECT|TEXTAREA)$/.test(tag) || (active && active.isContentEditable)) return false;
  return true;
}

export function open() {
  ensure();
  syncShortcut(slashEnabled);
  const prev = document.activeElement;
  scrim.hidden = false;
  if (!modal) {
    modal = openModal({
      scrim,
      dialog: scrim.querySelector(".search-box") || scrim,
      onClose: (opts) => close(opts && opts.quiet),
      returnFocus: prev,
    });
  }
  input.value = "";
  run("");
  // Focus now, not on a timer: whatever is typed straight after "/" goes to
  // the box. A deferred focus let a quick "/Grug" lose its letters to the
  // page, and Enter then had no hit to open. The "/" itself is never typed:
  // its keydown is cancelled before this runs.
  input.focus();
}

export function close(navigated) {
  if (!scrim || scrim.hidden) return;
  scrim.hidden = true;
  if (input) {
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }
  if (modal) {
    const m = modal;
    modal = null;
    m.close({ quiet: !!navigated });
  }
}

export function isOpen() { return !!scrim && !scrim.hidden; }
