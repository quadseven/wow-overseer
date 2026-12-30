// Runs: every guild run in one place (#/runs). The groups inside a dungeon
// now, the ones that have stalled, the ones still forming, the ones back
// in the last 24 hours, and the families that are not in a run.
//
// The runs come from /api/guildruns (`active` and `recent`); each group out
// now is read on its own too (/api/v2/run) for its boss names and kill
// times. The families come from /api/v3/now. A run counts as stalled by the
// run page's own stall line, over 40 minutes with no boss down, and only
// when the record can say so: a run whose counted kills carry no names has
// no time for its last boss, so it stays with the runs inside.

import { html, plural, pageHead, pendingRead, notMeasured, readState, duration, classVar, memberHref } from "../ui.js";
import { guildRuns, formedAt, endedAt, bossText, cause } from "../models/guildruns.js";
import { nowSeconds, since } from "../models/time.js";
import { guilds } from "../families.js";
import * as D from "./now/data.js";
import { seatOrder, seatIcon, runHref, runState, isInside } from "./_runs.js";
import { stallLine, unverified, shortfall, insideSeconds } from "./run.js";

const RUNS = "/api/guildruns";
const NOW = "/api/v3/now";
const ONE = (id) => "/api/v2/run?id=" + encodeURIComponent(id);
const DAY = 24 * 3600;
// The finished runs drawn before the rest fold away.
const SHOWN = 6;

// The reads the router polls for this route (see after()).
let routed = [];

function activeReads(ctx) {
  return guildRuns(ctx.get(RUNS)).active.map((r) => ONE(r.id));
}

// A run out now with its own read laid over its list row: the same shape
// plus the named bosses. The row alone stands in until that read answers.
function full(ctx, r) {
  const one = ctx.get(ONE(r.id));
  return (one.data && one.data.run) || r;
}

// True when a run came back within the last 24 hours.
export function endedLately(r, now) {
  const at = endedAt(r);
  return Boolean(at) && now - at <= DAY;
}

// True for a run inside with no boss down for over 40 minutes, measured: a
// kill with a time on it, or no kill counted at all.
export function hasStalled(r, now) {
  const stall = stallLine(r, now);
  if (!stall || stall.tone !== "bad" || unverified(r)) return false;
  return !Number(r.bosses_done) || (r.bosses || []).some((b) => b.killed);
}

// How many runs came back in the day. The read holds only the latest ones, so
// when every row of it is from the day there may be more than it lists.
export function backCount(recent, now) {
  const n = recent.filter((r) => endedLately(r, now)).length;
  return n && n === recent.length ? n + " or more" : String(n);
}

// Every run in the group it belongs to: the ones out in the payload's order,
// the ones back newest first.
export function groups(active, recent, now) {
  const out = { inside: [], stalled: [], forming: [], finished: [] };
  active.forEach((r) => {
    if (!isInside(r)) { out.forming.push(r); return; }
    (hasStalled(r, now) ? out.stalled : out.inside).push(r);
  });
  out.finished = recent.filter((r) => endedLately(r, now)).sort((a, b) => endedAt(b) - endedAt(a));
  return out;
}

// The families with no member seated in a run that is out now.
export function familiesOut(families, active) {
  const seated = new Set();
  active.forEach((r) => (r.members || []).forEach((m) => seated.add(m.name)));
  return families.filter((f) => f && !(f.members || []).some((m) => seated.has(m.name)));
}

// ---- one run ---------------------------------------------------------------

function bossBlock(r) {
  const total = Number(r.bosses_total) || 0;
  if (!total) return html`<span class="rn-count">${bossText(r)}</span>`;
  const done = Number(r.bosses_done) || 0;
  if (unverified(r)) return html`<span class="rn-count warn">${done}/${total} counted, not named</span>`;
  const cells = [];
  for (let i = 0; i < total; i++) cells.push(html`<span class="${i < done ? "on" : ""}"></span>`);
  return html`<span class="rn-pips" role="img" aria-label="${done} of ${total} bosses down">${cells}</span><span class="rn-count">${done}/${total} bosses</span>`;
}

// The bosses by name: the ones down, the next one up in the accent, and how
// many come after it. Past the next one the names are the run page's.
function bossLine(r) {
  const bosses = r.bosses || [];
  if (!bosses.length || unverified(r)) return "";
  const down = bosses.filter((b) => b.killed).map((b) => b.name);
  const up = bosses.filter((b) => !b.killed);
  const parts = [];
  if (down.length) parts.push(html`<span><span class="dim">Down:</span> ${down.join(", ")}</span>`);
  if (up.length) parts.push(html`<span><span class="dim">Next:</span> <span class="rn-next">${up[0].name}</span></span>`);
  if (up.length > 1) parts.push(html`<span class="dim">${up.length - 1} more after it</span>`);
  return html`<p class="rn-bosses">${parts}</p>`;
}

function seats(r) {
  const list = seatOrder(r.members);
  if (!list.length) return html`<span class="muted">Seats ${notMeasured()}</span>`;
  return html`<span class="rn-seats" role="group" aria-label="${plural(list.length, "seat")}">${list.map((m) => html`<a class="rn-seat" href="${memberHref(m.name)}" style="color:${classVar(m.class)}">${seatIcon(m.seat)}${m.name}</a>`)}</span>`;
}

const TAGS = {
  inside: ["Live", "live"],
  stalled: ["Stalled", "stalled"],
  forming: ["Forming", "quiet"],
};

function tagOf(r, kind) {
  if (TAGS[kind]) return TAGS[kind];
  const s = runState(r);
  return [s.text, s.tone === "bad" ? "bad" : shortfall(r) ? "warn" : "quiet"];
}

// The last line of a card: what a reader wants to know next about it.
function noteOf(r, kind, now) {
  if (kind === "finished") return [since(endedAt(r)), cause(r) || shortfall(r) || ""].filter(Boolean).join(" | ");
  if (kind === "forming") return "Formed " + (since(formedAt(r)) || "just now") + ", not inside yet";
  const stall = stallLine(r, now);
  return stall ? stall.text : "Time since the last boss is not measured";
}

function card(r, kind, now) {
  const [word, tone] = tagOf(r, kind);
  const secs = insideSeconds(r, now);
  const figs = [
    kind === "forming" ? "" : secs !== null ? (duration(secs) || "0m") + " inside" : "time not measured",
    kind === "forming" ? "" : typeof r.deaths === "number" ? plural(r.deaths, "death") : "deaths not measured",
  ].filter(Boolean);
  return html`<article class="rn-card" data-kind="${kind}">
<div class="rn-top"><div class="rn-who"><div class="rn-title"><h3><a href="${runHref(r)}">${r.place || "A dungeon"}</a></h3><span class="rn-tag" data-tone="${tone}">${word}</span></div><span class="rn-sub">${r.guild || "guild not recorded"}${r.proposer ? html` | asked by ${r.proposer}` : ""}</span></div><div class="rn-prog">${kind === "forming" ? "" : bossBlock(r)}</div></div>
${kind === "finished" ? "" : bossLine(r)}
<div class="rn-row">${seats(r)}<span class="rn-figs">${figs.map((f) => html`<span>${f}</span>`)}</span></div>
<div class="rn-row rn-foot"><span class="rn-note">${noteOf(r, kind, now)}</span><a class="btn btn-secondary rn-open" href="${runHref(r)}" aria-label="${"Open run " + r.id + ", " + (r.place || "a dungeon")}">Open run</a></div>
</article>`;
}

function group(id, title, aside, body) {
  return html`<section class="rn-group" aria-labelledby="${"rn-" + id}"><div class="rn-head"><h2 id="${"rn-" + id}">${title}</h2><span class="rn-aside">${aside}</span></div>${body}</section>`;
}

const grid = (list, kind, now) => html`<div class="rn-grid">${list.map((r) => card(r, kind, now))}</div>`;

// ---- the page ---------------------------------------------------------------

// The page's summary line: every group's count, drawn as one strip.
function strip(g, back, out, total) {
  const cell = (tone, text) => html`<span class="rn-fact" data-tone="${tone}">${tone ? html`<span class="rn-dot" aria-hidden="true"></span>` : ""}${text}</span>`;
  const facts = [
    cell(g.inside.length ? "live" : "", g.inside.length + " inside now"),
    cell(g.stalled.length ? "stalled" : "", g.stalled.length + " stalled"),
    g.forming.length ? cell("", g.forming.length + " forming") : "",
    cell("", back + " finished in 24 hours"),
    cell("", out === null ? "families in no run: not measured" : plural(out.length, "family", "families") + " not in a run"),
  ].filter(Boolean);
  return html`<span class="rn-facts">${facts}</span>${total === null ? "" : html`<span class="rn-aside">${total} families tracked</span>`}`;
}

function familyRow(f) {
  const lead = (f.members || []).find((m) => m && m.name === f.leader);
  const names = (f.members || []).map((m) => m.name).join(", ");
  const doing = lead && lead.doing ? lead.doing : "what it is doing is not measured";
  return html`<a class="rn-fam" href="${"#/now/family/" + encodeURIComponent(String(f.key).toLowerCase())}"><span class="rn-fam-name">${f.key} family${f.guild ? " | " + f.guild : ""}</span><span class="muted">${names}</span><span class="rn-fam-doing">${doing}</span></a>`;
}

function finishedBody(list, now) {
  if (!list.length) return html`<p class="muted">No run has come back in the last 24 hours.</p>`;
  const rest = list.slice(SHOWN);
  return html`${grid(list.slice(0, SHOWN), "finished", now)}${rest.length ? html`<details class="rn-more"><summary>${plural(rest.length, "more run")} from the last 24 hours</summary>${grid(rest, "finished", now)}</details>` : ""}`;
}

export default {
  css: ["views/runs.css"],
  every: 15000,
  reads: (ctx) => {
    routed = [RUNS, NOW, ...activeReads(ctx)];
    return routed;
  },
  title: () => "Runs",
  render(ctx) {
    const read = ctx.get(RUNS);
    const wait = pendingRead(read, 3);
    if (wait) {
      const loading = readState(read) === "loading";
      return html`${pageHead({ title: "Runs", summary: loading ? "Reading the guild runs..." : html`The guild runs are ${notMeasured()}: the world did not answer.`, tone: loading ? "" : "bad", cls: "rn-page-head" })}${wait}`;
    }
    const now = nowSeconds();
    const m = guildRuns(read);
    const active = m.active.map((r) => full(ctx, r));
    const g = groups(active, m.recent, now);
    const back = backCount(m.recent, now);
    const model = D.nowModel(ctx.get(NOW));
    const out = model ? familiesOut(model.families, active) : null;
    const history = guilds().map((x) => html`<a href="${"#/guilds/" + x.slug + "/runs"}">All ${x.name} runs</a>`);
    return html`${pageHead({ title: "Runs", summary: strip(g, back, out, model ? model.families.length : null), cls: "rn-page-head" })}
${group("inside", "Inside now", g.inside.length + " active", g.inside.length ? grid(g.inside, "inside", now) : html`<p class="muted">${g.stalled.length ? "Every group inside a dungeon has stalled." : "No group is inside a dungeon right now."}</p>`)}
${g.stalled.length ? group("stalled", "Stalled", "no boss down for over 40 minutes", grid(g.stalled, "stalled", now)) : ""}
${g.forming.length ? group("forming", "Forming", g.forming.length + " on the way", grid(g.forming, "forming", now)) : ""}
${out && out.length ? group("out", "Not in a run", plural(out.length, "family", "families"), html`<div class="rn-fams">${out.map(familyRow)}</div>`) : ""}
${group("finished", "Finished in the last 24 hours", back + " back", finishedBody(g.finished, now))}
<p class="rn-links">${history}</p>`;
  },
  // Which runs are out is known only once the list answers. When a run's own
  // read is not among this route's reads, route again (same hash, so the
  // place is kept) and the reads list picks it up.
  after(main, ctx) {
    const want = activeReads(ctx);
    if (!want.some((p) => !routed.includes(p))) return;
    routed = routed.concat(want);
    window.setTimeout(() => window.dispatchEvent(new HashChangeEvent("hashchange")), 0);
  },
};
