// The Quests page: the member profile's Quests tab at full width
// (#/m/<name>/quests).
//
// What can be handed in, what is under way, what failed and what was only
// taken, each from the quest log read, then the class quest chains. Beside
// them are the counts, what needs a look, how far the member is from Molten
// Core, and its run and party. A quest with no countable objective says so
// and gets no bar.

import { html, notMeasured, plural, state } from "../ui.js";
import { card, fact, linksCard, partyCard, runCard } from "./_character.js";

const SHOWN = 8;

const isReady = (x) => !!x.ready;
const isFailed = (x) => !x.ready && !!x.failed;
const begun = (x) => (x.objectives || []).some((o) => o.have > 0);

// The log in four parts. "Under way" is a quest with progress on an objective.
export function partsOf(quests) {
  const rest = (quests || []).filter((x) => !isReady(x) && !isFailed(x));
  return { ready: (quests || []).filter(isReady), failed: (quests || []).filter(isFailed), active: rest.filter(begun), taken: rest.filter((x) => !begun(x)) };
}

function questRow(x, name) {
  const goals = x.objectives || [];
  const need = goals.reduce((n, o) => n + o.need, 0);
  const have = goals.reduce((n, o) => n + Math.min(o.have, o.need), 0);
  const others = (x.held_by || []).filter((n) => n !== name);
  const count = need ? have + " of " + need : x.ready ? "" : "no count";
  return html`<li class="qp-q"><div class="row mb-between"><span>${x.id ? html`<a class="mb-b" href="${"#/quests/" + x.id}">${x.title}</a>` : html`<span class="mb-b">${x.title}</span>`}${x.level > 0 ? html` <span class="dim mb-s">L${x.level}</span>` : ""}</span><span class="num mb-s">${count}</span></div>${need && !x.ready ? html`<span class="qp-bar" aria-hidden="true"><span style="width:${Math.round((100 * have) / need)}%"></span></span>` : ""}${goals.length ? html`<span class="muted mb-s">${goals.map((o) => o.have + "/" + o.need + " " + o.what).join(", ")}</span>` : ""}${others.length ? html`<span class="dim mb-s">Also held by ${others.join(", ")}</span>` : ""}</li>`;
}

function questCard(title, list, name, extra) {
  if (!list.length) return "";
  const rows = (some) => html`<ul class="qp-list">${some.map((x) => questRow(x, name))}</ul>`;
  return card(title, plural(list.length, "quest"), html`${rows(list.slice(0, SHOWN))}${list.length > SHOWN ? html`<details class="ch-more"><summary>${list.length - SHOWN} more</summary>${rows(list.slice(SHOWN))}</details>` : ""}`, extra);
}

function logCards(mem) {
  if (!mem) return state("unmeasured", "No quest log", "The quest log was not read for this member.");
  const p = partsOf(mem.quests);
  if (!(mem.quests || []).length) return card("Quest log", "", html`<p class="muted ch-line">The log is empty.</p>`);
  return html`${questCard("Ready to hand in", p.ready, mem.name, "qp-ready")}${questCard("Failed", p.failed, mem.name, "inv-look")}${questCard("Under way", p.active, mem.name)}${questCard("Taken, no progress yet", p.taken, mem.name)}`;
}

function summaryCard(mem) {
  if (!mem) return card("Quests summary", "", notMeasured("Quest log not measured"));
  const p = partsOf(mem.quests);
  return card("Quests summary", "", html`<div class="pd-stats">${fact("Ready to hand in", p.ready.length)}${fact("Under way", p.active.length)}${fact("No progress yet", p.taken.length)}${fact("Failed", p.failed.length)}${fact("Quest log", (mem.used ?? "?") + " of " + (mem.slots ?? "?") + " slots")}${fact("Handed in so far", mem.turned_in ?? notMeasured())}</div>`);
}

// What needs a look, in words. `chains` is null when they were not read.
export function questFlags(mem, chains) {
  const out = [];
  if (mem && mem.free === 0) out.push("The quest log is full.");
  else if (mem && mem.full) out.push("The quest log is nearly full: " + plural(mem.free, "slot") + " free.");
  const failed = mem ? partsOf(mem.quests).failed.length : 0;
  if (failed) out.push(plural(failed, "quest") + " failed.");
  for (const c of chains || []) {
    const at = (c.steps || []).find((s) => s.state === "blocked");
    if (at) out.push("Class quest " + c.title + " is blocked at " + at.title + ".");
  }
  return out;
}

// `chains` are the read's class quest chains (null when not read), `chainCards`
// and `progress` the profile's own chain and Molten Core cards.
export function questPage({ m, mem, chains, chainCards, progress, roster, run }) {
  const flags = questFlags(mem, chains);
  const look = flags.length ? card("Needs a look", "", flags.map((t) => html`<p class="ch-line">${t}</p>`), "inv-look") : "";
  return html`<div class="inv-page"><div class="ch-side qs-logcol">${logCards(mem)}<div class="qs-chains qp-chains">${chainCards}</div></div><div class="ch-side">${look}${summaryCard(mem)}${progress}${runCard(run)}${partyCard(m, run, roster)}${linksCard(m.name, "quests")}</div></div>`;
}
