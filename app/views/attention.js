// Attention (#/attention): every family, member and run that needs a look,
// worst first, then the four families, their streams and the runs.
//
// Reads /api/v3/attention, where the server ranks the rows and says why each
// is there, and /api/wall for which game clients are connected. A phone shows
// the first members of a long list until ?all=1.

import { html, pageHead, pendingRead, readState, ready, notMeasured, classVar, memberHref, duration, plural } from "../ui.js";
import { ageOf } from "../models/time.js";
import { attentionHref } from "./now/data.js";

const READ = "/api/v3/attention";
const WALL = "/api/wall";
const PHONE_ROWS = 8;
const DOWN = ["ghost", "dead"];

const badge = (kind, word) => html`<span class="${"at-badge at-" + kind}">${word}</span>`;
const age = (at) => { const s = ageOf(at); return s === null ? notMeasured() : duration(s); };
const dots = (...parts) => parts.filter(Boolean).join(" \u00b7 ");

// How long a row has stood, on its right edge.
const stood = (at) => html`<span class="at-since"><span class="at-k">For</span> <span class="at-n">${age(at)}</span></span>`;

function seat(m) {
  const life = DOWN.includes(m.life) ? html`<span class="at-bad">${m.life === "ghost" ? "Ghost" : "Dead"}</span> ` : "";
  return html`<li class="at-seat"><span class="at-row"><a class="at-name" href="${memberHref(m.name)}" style="color:${classVar(m.class)}">${m.name}</a><span class="at-k">${m.level ? "Level " + m.level : ""}</span></span><span class="at-k">${dots(m.zone)}</span><span class="at-doing">${life}${m.doing || notMeasured("Doing not measured")}</span></li>`;
}

function familyCard(row, fam) {
  return html`<article class="at-stall"><div class="at-row"><span class="at-title">${badge("bad", "Stalled")}<a class="at-name" href="${attentionHref(row.to)}">${row.subject} family</a><span class="at-k">${dots(row.guild, row.zone)}</span></span>${stood(row.since)}</div><p>${row.problem}</p>${fam && fam.members.length ? html`<ul class="at-seats">${fam.members.map(seat)}</ul>` : ""}</article>`;
}

function runCard(row) {
  return html`<article class="at-stall at-run"><div class="at-row"><span class="at-title">${badge(row.tone === "bad" ? "bad" : "warn", "Run")}<a class="at-name" href="${attentionHref(row.to)}">${row.subject}</a><span class="at-k">${row.guild}</span></span>${stood(row.since)}</div><p>${row.problem}</p></article>`;
}

function memberRow(row) {
  const word = row.kind === "stuck" ? "Stuck" : row.kind === "ghost" ? "Ghost" : "Dead";
  const who = dots(row.class && row.level ? row.class + " " + row.level : row.class, row.guild, row.zone);
  const life = row.kind === "stuck" && DOWN.includes(row.life) ? badge("bad", row.life === "ghost" ? "Ghost" : "Dead") : "";
  return html`<li class="at-member"><div class="at-row"><span class="at-title">${badge(row.kind === "stuck" ? "warn" : "bad", word)}${life}<a class="at-name" href="${attentionHref(row.to)}" style="color:${classVar(row.class)}">${row.subject}</a><span class="at-k">${who}</span></span>${row.kind === "stuck" ? stood(row.since) : ""}</div><p>${row.problem}</p></li>`;
}

function section(id, title, aside, rows, draw, none) {
  return html`<section class="at-sec" aria-labelledby="${"at-" + id}"><div class="at-row"><h2 id="${"at-" + id}">${title} (${rows.length})</h2><span class="at-k">${aside}</span></div>${rows.length ? draw(rows) : html`<p class="at-none">${none}</p>`}</section>`;
}

function members(rows, whole) {
  const shown = whole ? rows : rows.slice(0, PHONE_ROWS);
  const left = rows.length - shown.length;
  return html`<ul class="at-members">${shown.map(memberRow)}</ul>${left ? html`<a class="at-more" href="#/attention?all=1">The other ${plural(left, "member")}</a>` : ""}`;
}

function card(title, aside, rows, none) {
  return html`<section class="at-card"><div class="at-row"><h2>${title}</h2><span class="at-k">${aside}</span></div>${rows.length ? html`<ul>${rows}</ul>` : html`<p class="at-none">${none}</p>`}</section>`;
}

const line = (left, right) => html`<li class="at-row"><span class="at-title">${left}</span><span class="at-k">${right}</span></li>`;

function familiesCard(families) {
  if (!families) return card("Families", "", [], notMeasured());
  const rows = families.map((f) => {
    const lead = f.members.find((m) => m.lead) || {};
    const v = f.verdict || {};
    return line(html`${badge(f.stalled ? "bad" : v.tone === "ok" ? "ok" : v.tone === "warn" ? "warn" : "quiet", f.stalled ? "Stalled" : v.label || "Not measured")}<a class="at-name" href="${"#/now/family/" + f.key.toLowerCase()}">${f.key}</a>`, lead.zone || notMeasured());
  });
  return card("Families", families.filter((f) => !f.stalled).length + " of " + families.length + " not stalled", rows, "No family is reported.");
}

function streamsCard(read) {
  if (!ready(read) || !Array.isArray(read.data.members)) return card("Game clients", "", [], notMeasured());
  const list = read.data.members;
  const up = list.filter((m) => m.client && m.client.connected).length;
  const rows = list.map((m) => {
    const c = m.client;
    const word = !c ? badge("quiet", "Not measured") : c.connected ? badge("ok", "Connected") : badge("bad", "Down");
    return line(html`${word}<a class="at-name" href="${memberHref(m.name)}" style="color:${classVar(m.class)}">${m.name}</a>`, c ? age(c.since) : notMeasured());
  });
  return card("Game clients", up + " of " + list.length + " connected", rows, "No character is streamed.");
}

function runsCard(title, runs, right, none) {
  if (!runs) return card(title, "", [], notMeasured());
  const rows = runs.map((r) => line(html`<a class="at-name" href="${"#/runs/" + r.id}">${r.place}</a><span class="at-k">${r.guild}</span>`, right(r)));
  return card(title, plural(runs.length, "run"), rows, none);
}

// The page's first line: what needs a look, by kind, or that nothing does.
function summary(d) {
  if (d.attention === null) return { summary: html`What needs a look is ${notMeasured()}: the world did not answer.`, tone: "bad" };
  const count = (...kinds) => d.attention.filter((r) => kinds.includes(r.kind)).length;
  const said = [plural(count("stalled_family"), "family stalled", "families stalled"), plural(count("run"), "run needs a look", "runs need a look"), plural(count("stuck"), "member stuck", "members stuck"), plural(count(...DOWN), "ghost or corpse", "ghosts or corpses")];
  const part = d.attention_total === null ? " One of the two reads behind this did not answer, so there may be more." : "";
  return { summary: said.join(", ") + "." + part, tone: "" };
}

export default {
  css: ["views/attention.css"],
  every: 15000,
  reads: () => [READ, WALL],
  title: () => "Attention",
  render(ctx) {
    const read = ctx.get(READ);
    const wait = pendingRead(read, 3);
    if (wait) return html`${pageHead({ title: "Attention", summary: "Reading what needs a look..." })}${wait}`;
    if (readState(read) !== "ready") return html`${pageHead({ title: "Attention", ...summary({ attention: null }) })}`;
    const d = read.data.data;
    const rows = d.attention || [];
    const of = (...kinds) => rows.filter((r) => kinds.includes(r.kind));
    const byKey = new Map((d.families || []).map((f) => [f.key, f]));
    const [families, runs] = [of("stalled_family"), of("run")];
    const whole = !ctx.isPhone || ctx.query.all === "1";
    return html`${pageHead({ title: "Attention", ...summary(d) })}
${d.attention === null ? "" : html`<div class="at-list">${section("stalled", "Stalled", "Families without progress, runs without a boss", families.concat(runs), () => html`<div class="at-stalls">${families.map((r) => familyCard(r, byKey.get(r.family)))}${runs.length ? html`<div class="at-runs">${runs.map(runCard)}</div>` : ""}</div>`, "No family and no run is stalled.")}
${section("stuck", "Stuck", "Members outside a stalled family", of("stuck"), (all) => members(all, whole), "No member is stuck.")}
${section("ghosts", "Ghosts", "Dead or walking back to a corpse", of(...DOWN), (all) => members(all, whole), "No ghost, and no member lies dead.")}</div>`}
<div class="at-cards">${familiesCard(d.families)}${streamsCard(ctx.get(WALL))}${runsCard("Runs inside now", d.runs && d.runs.filter((r) => r.live), (r) => (r.seconds_inside === null ? notMeasured() : duration(r.seconds_inside)), "No run is inside.")}${runsCard("Just ended", d.recent_runs && d.recent_runs.slice(0, 5), (r) => (r.verdict ? r.verdict.label : notMeasured()), "No run ended lately.")}</div>`;
  },
};
