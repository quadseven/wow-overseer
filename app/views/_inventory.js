// The Bags and Bank pages: the member profile's Inventory tab at full width
// (#/m/<name>/bags and /bank).
//
// Each bag its own card, then the items by kind; beside them the counts, what
// needs a look, and the run and party. The kind of an item is the server's
// (`category`): a read without it says so and is not sorted by guess.

import { html, wowheadItemUrl, notMeasured, plural } from "../ui.js";
import { card, fact, linksCard, partyCard, runCard } from "./_character.js";

// At or below this many free slots the bridge holds a member for a town trip
// (bag_pressure.TOWN_RUN_FREE_SLOTS), so the page warns at the same count.
export const LOW_FREE = 3;

const KIND_OF = { Consumables: "Consumables", "Quest items": "Quest items", Weapons: "Gear", Armor: "Gear" };
// vclient.py ranks every trade goods label below its other kinds.
const TRADE_RANKS = 10;
const kindOf = (c) => KIND_OF[c.category] || (c.category_rank < TRADE_RANKS ? "Trade goods" : "Other");
const KINDS = ["Consumables", "Trade goods", "Quest items", "Gear", "Other"];
const SHOWN = 8;

const cellsOf = (f) => (f.containers || []).flatMap((c) => c.cells || []).filter(Boolean);
const usedOf = (c) => (c.cells || []).filter(Boolean).length;

// The items by kind, each item once with its whole count, most first; null
// when the read carries no kinds.
export function byKind(f) {
  const cells = cellsOf(f);
  if (cells.length && !cells.some((c) => c.category)) return null;
  const items = new Map();
  for (const c of cells) {
    const seen = items.get(c.entry);
    if (seen) seen.count += c.count;
    else items.set(c.entry, { ...c, kind: kindOf(c) });
  }
  const all = [...items.values()].sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
  return KINDS.map((kind) => [kind, all.filter((i) => i.kind === kind)]).filter(([, list]) => list.length);
}

function itemRow(i) {
  return html`<a class="${"inv-row ch-q" + Number(i.quality ?? 1)}" data-item-row="${i.name}" href="${wowheadItemUrl(i.entry)}" target="_blank" rel="noopener" data-item="${Number(i.entry) || 0}" data-name="${i.name}"><span>${i.name}</span><span class="num dim">x${i.count}</span></a>`;
}

function kindsCard(f, bank) {
  const kinds = byKind(f);
  const title = bank ? "Stored items by kind" : "Items by kind";
  if (!kinds) return card(title, "", notMeasured("Item kinds not measured"));
  if (!kinds.length) return card(title, "", html`<p class="muted ch-line">Nothing here.</p>`);
  return card(title, plural(kinds.reduce((n, [, l]) => n + l.length, 0), "different item"), html`<div class="inv-kinds">${kinds.map(([kind, list]) => html`<div class="inv-kind"><h3 class="mb-kick">${kind} <span class="num">${list.length}</span></h3>${list.slice(0, SHOWN).map(itemRow)}${list.length > SHOWN ? html`<details class="ch-more"><summary>${list.length - SHOWN} more</summary>${list.slice(SHOWN).map(itemRow)}</details>` : ""}</div>`)}</div>`);
}

function gridsCard(f, grid) {
  const bags = f.containers || [];
  return card("Slots", (f.used ?? "?") + " of " + (f.total ?? "?") + " used, " + (f.free ?? "?") + " free", html`<div class="inv-boxes">${bags.map((c, i) => {
    const cells = c.cells || [];
    const used = usedOf(c);
    const full = cells.length > 0 && used === cells.length;
    return html`<section class="${"inv-box" + (full ? " full" : "") + (i === 0 && cells.length > 20 ? " wide" : "")}" aria-label="${c.name}"><h3 class="inv-bag-head"><span>${c.name}</span>${full ? html`<span class="tag tag-warn">full</span>` : ""}<span class="num">${used} of ${cells.length}</span></h3><div class="inv-grid">${cells.length ? grid(cells) : html`<span class="dim mb-s">Slots not measured.</span>`}</div></section>`;
  })}</div>`);
}

// What needs a look, in words: few free slots, and bag slots with no bag.
export function flagsOf(f, bank) {
  const out = [];
  if (typeof f.free === "number" && f.total && f.free <= LOW_FREE) out.push(f.free === 0 ? "No free slot." : "Only " + plural(f.free, "free slot") + ".");
  const bare = (f.bag_slots || []).filter((s) => !s.bag).length;
  if (bare) out.push(plural(bare, bank ? "bank bag slot" : "bag slot") + (bare === 1 ? " has" : " have") + " no bag.");
  return out;
}

function lookCard(f, bank) {
  const flags = flagsOf(f, bank);
  return flags.length ? card("Needs a look", "", flags.map((t) => html`<p class="ch-line">${t}</p>`), "inv-look") : "";
}

function summaryCard(f, bank) {
  const bags = (f.containers || []).filter((c) => (c.cells || []).length);
  const fullest = bags.slice().sort((a, b) => usedOf(b) / b.cells.length - usedOf(a) / a.cells.length || b.cells.length - a.cells.length)[0];
  const m = f.money;
  return card(bank ? "Bank summary" : "Bags summary", "", html`<div class="pd-stats">${fact("Free slots", f.free ?? notMeasured())}${fact("Fullest", fullest ? fullest.name + ", " + usedOf(fullest) + " of " + fullest.cells.length : notMeasured())}${bank ? "" : fact("Gold", m ? m.gold + "g " + m.silver + "s " + m.copper + "c" : notMeasured())}</div>`);
}

// The stacks the bank policy placed, with its own line for each.
function placedCard(f) {
  const placed = new Map(cellsOf(f).filter((c) => c.why).map((c) => [c.entry, c]));
  if (!placed.size) return "";
  return card("Where stacks go", plural(placed.size, "item"), [...placed.values()].map((c) => html`<div class="ch-origin"><span class="${"mb-b ch-q" + Number(c.quality ?? 1)}">${c.name}</span><span class="dim mb-s">${c.why}</span></div>`));
}

export function inventoryPage({ m, f, bank, roster, grid, run }) {
  return html`<div class="inv-page"><div class="ch-side">${gridsCard(f, grid)}${kindsCard(f, bank)}</div><div class="ch-side">${lookCard(f, bank)}${summaryCard(f, bank)}${placedCard(f)}${runCard(run)}${partyCard(m, run, roster)}${linksCard(m.name, bank ? "bank" : "bags")}</div></div>`;
}
