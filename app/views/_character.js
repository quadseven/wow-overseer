// The Character page: the member profile's Gear tab at full width (#/m/<name>/gear).
//
// Stats and Molten Core progress on the left, the turntable between its named
// slots in the middle, and what the member is doing now on the right: its run,
// the party or the family, and its step. Each piece draws only what a read
// holds; a run that was not read says so and is never "not in a run".

import { html, raw, iconUrl, wowheadItemUrl, notMeasured, classVar, memberHref, plural } from "../ui.js";
import { tags, talents } from "./_members.js";
import { modelStage } from "./_model.js";

const WEAPONS = ["main hand", "off hand", "ranged"];
const MAIN_STATS = 8;
const SEATS = { tank: "Tank", healer: "Healer", dps: "Damage" };

const cap = (s) => String(s || "").charAt(0).toUpperCase() + String(s || "").slice(1);

export function card(title, aside, body, extra) {
  return html`<section class="${"card ch-card" + (extra ? " " + extra : "")}"><div class="row mb-between"><h2 class="pf-h">${title}</h2>${aside ? html`<span class="dim mb-s">${aside}</span>` : ""}</div>${body}</section>`;
}

export function fact(k, v) {
  return html`<div class="pd-stat"><span>${k}</span><span class="num">${v}</span></div>`;
}

export function namedSlot(s, key) {
  const slot = cap(key);
  if (!s) return html`<span class="ch-slot empty"><span class="ch-ico" aria-hidden="true"></span><span class="ch-txt"><span class="ch-kind">${slot}</span><span class="ch-item">${notMeasured()}</span></span></span>`;
  if (s.empty) return html`<span class="${"ch-slot empty" + (s.empty_kind === "missing" ? " missing" : "")}"><span class="ch-ico" aria-hidden="true"></span><span class="ch-txt"><span class="ch-kind">${slot}</span><span class="ch-item">${s.empty_label || "empty"}</span></span></span>`;
  const quality = Number.isFinite(Number(s.quality)) ? Number(s.quality) : 1;
  const level = s.item_level_mark || s.item_level;
  return html`<a class="${"ch-slot q" + quality}" href="${wowheadItemUrl(s.entry)}" target="_blank" rel="noopener" data-item="${Number(s.entry) || 0}" data-name="${s.name || ""}"><span class="ch-ico">${s.icon ? html`<img src="${iconUrl(s.icon)}" alt="" loading="lazy" decoding="async">` : ""}</span><span class="ch-txt"><span class="ch-kind">${slot}${level ? html` <span class="num">${level}</span>` : ""}</span><span class="ch-item">${s.name}</span></span></a>`;
}

function dollCard(member, doll) {
  const by = new Map((member.slots || []).map((s) => [s.slot, s]));
  const worn = (keys) => (keys || []).filter((k) => !WEAPONS.includes(k) && !(by.get(k) || {}).cosmetic);
  const col = (keys, side) => html`<div class="${"ch-col " + side}">${worn(keys).map((k) => namedSlot(by.get(k), k))}</div>`;
  return html`<section class="card ch-doll" id="${"armory-" + member.name}" aria-label="Worn gear"><div class="row pd-tags">${tags(member)}</div><div class="ch-body">${col(doll && doll.left, "left")}${modelStage(member)}${col(doll && doll.right, "right")}</div><div class="ch-arms">${WEAPONS.map((k) => namedSlot(by.get(k), k))}</div>${talents(member.spec, member.name)}</section>`;
}

function statsCard(member) {
  const rows = (member.stats && member.stats.rows) || [];
  if (!rows.length) return card("Stats", "", notMeasured("Stats not measured"));
  const line = (r) => fact(r.label, r.reading ?? notMeasured());
  const rest = rows.slice(MAIN_STATS);
  return card("Stats", "as last saved", html`<div class="pd-stats">${rows.slice(0, MAIN_STATS).map(line)}</div>${rest.length ? html`<details class="ch-more"><summary>All stats</summary><div class="pd-stats">${rest.map(line)}</div></details>` : ""}`);
}

// The live run whose party holds `name`: undefined when the runs were not read.
export function runOf(now, name) {
  if (!now || !now.data || !Array.isArray(now.data.runs)) return undefined;
  return now.data.runs.find((r) => r.live && (r.party || []).some((p) => p.name === name)) || null;
}

export function runCard(run) {
  if (run === undefined) return card("Current run", "", notMeasured());
  if (!run) return card("Current run", "", html`<p class="muted ch-line">Not in a run.</p><a href="#/runs">All runs</a>`);
  const known = run.bosses_total !== null && run.bosses_total !== undefined && run.bosses_done !== null && run.bosses_done !== undefined;
  const inside = run.seconds_inside === null || run.seconds_inside === undefined ? notMeasured() : Math.floor(run.seconds_inside / 60) + "m inside";
  const pips = known && run.bosses_total <= 20 ? html`<span class="ch-pips" aria-hidden="true">${Array.from({ length: run.bosses_total }, (_, i) => html`<span${i < run.bosses_done ? raw(' class="on"') : ""}></span>`)}</span>` : "";
  return card("Current run", pips, html`<a class="mb-b" href="${"#/runs/" + run.id}">${run.place}</a><div class="row mb-between mb-s"><span class="num">${known ? run.bosses_done + " of " + plural(run.bosses_total, "boss", "bosses") : notMeasured("bosses not measured")}</span><span class="dim num">${inside} | ${plural(run.deaths || 0, "death")}</span></div>`);
}

function seatRow(p, note) {
  return html`<a class="pf-row" href="${memberHref(p.name)}"><span class="mb-b" style="color:${classVar(cap(p["class"]))}">${p.name}</span><span class="dim mb-s">${note}</span></a>`;
}

// The party of its run, or the family when it is in none.
export function partyCard(m, run, roster) {
  if (run) return card("Party", plural(run.party.length, "seat"), run.party.map((p) => seatRow(p, "L" + p.level + " " + (SEATS[p.seat] || cap(p.seat)))));
  const kin = m.family ? (roster.members || []).filter((x) => x.family === m.family) : [];
  if (!kin.length) return "";
  return card(m.family + "'s family", plural(kin.length, "member"), kin.map((x) => seatRow(x, html`${x.zone || "zone not measured"}${x.stuck ? html` | <span class="warn">stuck</span>` : ""}`)));
}

export function setsOf(slots) {
  const sets = new Map();
  for (const s of slots || []) {
    const set = s.tooltip && s.tooltip.set;
    if (set && set.name && !sets.has(set.name)) sets.set(set.name, set);
  }
  return [...sets.values()].sort((a, b) => b.worn - a.worn || a.name.localeCompare(b.name));
}

function setsCard(member) {
  const g = member.gear || {};
  const sets = setsOf(member.slots);
  const body = sets.length
    ? sets.map((s) => html`<div class="ch-set"><div class="row mb-between"><span class="mb-b">${s.name}</span><span class="num dim mb-s">${s.worn} of ${s.total}</span></div><div class="row ch-pieces">${(s.pieces || []).filter((p) => p.worn).map((p) => html`<span class="tag tag-accent">${p.name}</span>`)}</div></div>`)
    : html`<p class="muted ch-line">No piece of an armor set is worn.</p>`;
  return card("Equipped sets", (g.worn ?? "?") + " of " + (g.slots ?? 17) + " slots filled", body);
}

function originCard(member, origin) {
  const rows = (member.slots || []).filter((s) => !s.empty && ((origin || {})[String(s.entry)] || {}).known);
  const body = rows.length
    ? rows.map((s) => html`<div class="ch-origin"><span class="${"mb-b ch-q" + Number(s.quality)}">${s.name}</span><span class="dim mb-s">${origin[String(s.entry)].line}</span></div>`)
    : html`<p class="muted ch-line">No worn piece has a recorded origin.</p>`;
  return card("Where the gear came from", rows.length ? plural(rows.length, "piece") + " recorded" : "", body);
}

export function linksCard(name, here = "gear") {
  const to = [["Character", "gear"], ["Bags", "bags"], ["Bank", "bank"], ["Quests", "quests"], ["Upgrades", "upgrades"]].filter(([, tab]) => tab !== here);
  return card("Quick links", name, html`<div class="ch-links">${to.map(([label, tab]) => html`<a class="btn btn-secondary" href="${memberHref(name, tab)}">${label}</a>`)}</div>`);
}

// `d` is the armory read's {member, doll, origin}; `progress` and `step` are
// the profile's own Molten Core and current step cards.
export function characterGrid({ m, d, roster, run, progress, step }) {
  const member = d.member;
  return html`<div class="ch-grid"><div class="ch-side ch-left">${statsCard(member)}${progress}</div>${dollCard(member, d.doll)}<div class="ch-side ch-right">${runCard(run)}${partyCard(m, run, roster)}${step}</div></div><div class="ch-row">${originCard(member, d.origin)}${setsCard(member)}${linksCard(m.name)}</div>`;
}
