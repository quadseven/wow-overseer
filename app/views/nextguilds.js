// The Guilds preview: v3 reads only, beside the current guild routes.
//
// The server decides every verdict. Placed raid seats are never called
// ready, a null says not measured rather than zero or green, and attunement
// keeps the server's wording: a rewarded quest shortcut, not an entry gate.

import { html, notMeasured, pageHead, pendingRead, readState, sectionHead, state } from "../ui.js";
import { since, toSeconds } from "../models/time.js";

const TONES = ["ok", "warn", "bad", "unknown", "neutral"];
const rows = (v) => (Array.isArray(v) ? v : null);
const present = (v) => v !== null && v !== undefined && v !== "";
const num = (v) => (present(v) ? String(v) : notMeasured());
const tone = (v) => (TONES.includes(v) ? v : "unknown");

function verdict(v) {
  const label = v && String(v.label || "").trim() ? v.label : "";
  return html`<span class="ng-verdict" data-tone="${label ? tone(v.tone) : "unknown"}">${label || "Not measured"}</span>`;
}

function partial(payload) {
  if (!payload.partial) return "";
  const down = Object.entries(payload.sources || {})
    .filter(([, s]) => ["failed", "partial"].includes((s || {}).state))
    .map(([name]) => name);
  return html`<p class="ng-partial"><strong>Some data is missing.</strong> ${down.length ? "Did not fully answer: " + down.join(", ") + "." : ""}</p>`;
}

// A saved copy, or a copy whose latest poll failed, says so with the
// envelope age, like the Now preview. The guild page holds two reads, so
// each is labeled on its own: a fresh raid never borrows the overview's
// stale mark, and a missing clock is not measured, never invented.
function staleNotice(label, read, payload) {
  const failed = Boolean(read && (read.failures || read.error));
  if (!read || (!read.saved && !failed)) return "";
  const age = toSeconds(payload.generated_at) > 0
    ? label + " data generated " + since(payload.generated_at) + "."
    : html`${label} data age ${notMeasured()}.`;
  if (failed) {
    return html`<p class="ng-partial"><strong>${read.saved ? "Stale saved copy." : "Stale data."}</strong> ${age} The latest read did not answer.</p>`;
  }
  return html`<p class="ng-partial"><strong>Saved copy.</strong> ${age} Reading the world for fresh data.</p>`;
}

function readinessLine(g) {
  if (!g.readiness) {
    return g.readiness_state === "none"
      ? html`<p class="ng-note">No approved raid.</p>`
      : html`<p class="ng-note">Raid readiness ${notMeasured()}.</p>`;
  }
  const r = g.readiness;
  const placed = present(r.placed) && present(r.seats)
    ? r.placed + " of " + r.seats + " seats placed"
    : html`Seats placed ${notMeasured()}`;
  return html`<p class="ng-note">${placed}; readiness ${present(r.total_percent) ? r.total_percent + "%" : notMeasured()}${r.top_blocker ? html`; top blocker: ${r.top_blocker.text} (${num(r.top_blocker.seats_short)} seats)` : ""}.</p>`;
}

function guildCard(g, linked) {
  const name = g.name || "Unnamed guild";
  const head = linked && g.name
    ? html`<a class="ng-link" href="#/next/guilds/${encodeURIComponent(String(g.name).toLowerCase())}">${name}</a>`
    : name;
  const levels = g.levels && present(g.levels.min) && present(g.levels.max) && present(g.levels.median)
    ? "levels " + g.levels.min + " to " + g.levels.max + ", median " + g.levels.median
    : html`levels ${notMeasured()}`;
  return html`<article class="card ng-card">
    <div class="ng-head"><h3>${head}</h3>${verdict(g.verdict)}</div>
    <p class="ng-meta">${num(g.size)} members; ${num(g.online)} online; ${num(g.at_60)} at 60; ${levels}.</p>
    <p class="ng-meta">${num(g.stuck)} stuck; ${num(g.ghosts)} ghosts; ${num(g.dead)} dead; life not measured for ${num(g.life_unmeasured)}; active runs ${num(g.active_runs)}.</p>
    ${readinessLine(g)}
  </article>`;
}

function runsList(label, list) {
  if (!list) return html`<p class="ng-note">${label} ${notMeasured()}.</p>`;
  if (!list.length) return html`<p class="ng-note">No ${label.toLowerCase()} in this read.</p>`;
  return html`<ul class="ng-list">${list.map((r) => html`<li class="ng-row">
    <div class="ng-head"><strong>${present(r.id) ? html`<a class="ng-link" href="#/runs/${encodeURIComponent(String(r.id))}">${r.place || "Run"}</a>` : r.place || "Run"}</strong>${verdict(r.verdict)}</div>
    <p class="ng-meta">Boss count ${num(r.bosses_done)} of ${num(r.bosses_total)}; named bosses ${num(r.named_bosses)}.</p>
  </li>`)}</ul>`;
}

function overviewBody(data) {
  const families = rows(data.families);
  const classes = rows(data.classes);
  return html`
    ${data.guild ? guildCard(data.guild, false) : html`<p class="ng-note">Guild summary ${notMeasured()}.</p>`}
    <section class="section">${sectionHead("01", "Families")}
      ${families ? (families.length ? html`<ul class="ng-list">${families.map((f) => html`<li class="ng-row"><div class="ng-head"><strong>${f.key || "Family"}</strong>${verdict(f.verdict)}</div><p class="ng-meta">${num(f.online)} online${f.blocker ? html`; ${f.blocker}` : ""}.</p></li>`)}</ul>` : state("empty", "No families in this read", "The roster answered and named none.")) : html`<p class="ng-note">Families ${notMeasured()}.</p>`}
    </section>
    <section class="section">${sectionHead("02", "Classes and runs")}
      ${classes ? html`<p class="ng-meta">${classes.filter((c) => c.class && present(c.members)).map((c) => c.class + " " + c.members).join("; ") || "No classes in this read."}</p>` : html`<p class="ng-note">Classes ${notMeasured()}.</p>`}
      ${data.runs ? html`${runsList("Live runs", rows(data.runs.live))}${runsList("Recent runs", rows(data.runs.recent))}` : html`<p class="ng-note">Runs ${notMeasured()}.</p>`}
    </section>`;
}

function gateRow(g) {
  const count = g.state === "not_measured" || !present(g.have) || !present(g.want)
    ? notMeasured()
    : g.have + " of " + g.want + " " + (g.unit || "");
  return html`<li class="ng-row" data-state="${["passing", "short", "not_measured"].includes(g.state) ? g.state : "not_measured"}">
    <div class="ng-head"><strong>${g.key}. ${g.label}</strong><span class="ng-count">${count}</span></div>
    <p class="ng-meta">${g.rule || ""}${g.kind && g.kind !== "milestone" ? " (" + g.kind + ")" : ""}; unread ${num(g.unread)}${g.reason ? html`; ${g.reason}` : ""}.</p>
  </li>`;
}

function raidBody(data) {
  if (!data.raid) {
    return html`<section class="section">${sectionHead("03", "Raid")}<p class="ng-note">${data.readiness_state === "none" ? "No approved raid." : html`Raid readiness ${notMeasured()}.`}</p></section>`;
  }
  const r = data.raid;
  const blockers = rows(r.blockers);
  const gates = rows(r.gates);
  const attempts = r.attempts && r.attempts.measured
    ? html`${num(r.attempts.entered)} entered; Ragnaros ${r.attempts.killed ? "killed" : "not killed"}.`
    : html`Attempts ${notMeasured()}.`;
  return html`<section class="section">${sectionHead("03", "Raid")}
    <div class="ng-head">${verdict(r.verdict)}<span class="ng-count">${present(r.placed) && present(r.seats) ? r.placed + " of " + r.seats + " seats placed" : notMeasured()}</span></div>
    <p class="ng-meta">Readiness ${r.total && present(r.total.percent) ? r.total.percent + "%" : notMeasured()}. ${r.total ? r.total.how || "" : ""} ${attempts}</p>
    ${gates ? html`<ul class="ng-list">${gates.map(gateRow)}</ul>` : html`<p class="ng-note">Milestones ${notMeasured()}.</p>`}
    ${r.attunement ? html`<p class="ng-note">${r.attunement.basis} ${r.attunement.note}</p>` : html`<p class="ng-note">Attunement ${notMeasured()}.</p>`}
    <h3>Blockers, most seats first</h3>
    ${!blockers ? html`<p class="ng-note">Blockers ${notMeasured()}.</p>` : blockers.length ? html`<ol class="ng-list">${blockers.map((b) => html`<li class="ng-row"><div class="ng-head"><strong>${b.text}</strong><span class="ng-count">${num(b.seats_short)} seats</span></div><p class="ng-meta">Milestone ${b.milestone || ""}${(rows(b.names) || []).length ? html`; ${b.names.join(", ")}` : ""}.</p></li>`)}</ol>` : html`<p class="ng-note">No blockers in this read.</p>`}
  </section>`;
}

function answer(read) {
  const payload = read && read.data;
  return readState(read) !== "refused" && payload && typeof payload === "object" &&
    payload.data && typeof payload.data === "object" ? payload : null;
}

const refused = () => state("error", "The preview did not answer",
  html`The latest read carried no guild data. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`);

const readsFor = (ctx) => (ctx.params && ctx.params.guild
  ? ["/api/v3/guilds/" + encodeURIComponent(ctx.params.guild),
     "/api/v3/guild-raid/" + encodeURIComponent(ctx.params.guild)]
  : ["/api/v3/guilds"]);

export default {
  css: ["views/nextguilds.css"],
  reads: readsFor,
  every: 15000,
  title: () => "Guilds preview",
  render(ctx) {
    const slug = ctx.params && ctx.params.guild;
    const head = pageHead("Guilds preview", "The server's verdicts, beside the current guild pages.");
    if (!slug) {
      const read = ctx.get("/api/v3/guilds");
      const wait = pendingRead(read, 2);
      if (wait) return html`<div class="nextguilds">${head}${wait}</div>`;
      const payload = answer(read);
      if (!payload) return html`<div class="nextguilds">${head}${refused()}</div>`;
      const guilds = rows(payload.data.guilds);
      return html`<div class="nextguilds">${head}${staleNotice("Guilds", read, payload)}${partial(payload)}
        ${guilds ? (guilds.length ? html`<div class="ng-grid">${guilds.map((g) => guildCard(g, true))}</div>` : state("empty", "No guilds in this read", "The roster answered and named none.")) : html`<p class="ng-note">Guilds ${notMeasured()}.</p>`}
      </div>`;
    }
    const paths = readsFor(ctx);
    const reads = paths.map((p) => ctx.get(p));
    const one = answer(reads[0]);
    const two = answer(reads[1]);
    const wait = !one && !two ? pendingRead(reads[0], 2) || pendingRead(reads[1], 2) : null;
    if (wait) return html`<div class="nextguilds">${head}${wait}</div>`;
    if (!one && !two) return html`<div class="nextguilds">${head}${refused()}</div>`;
    return html`<div class="nextguilds">${head}
      <p><a class="ng-link" href="#/next/guilds">All guilds</a></p>
      ${one ? staleNotice("Guild overview", reads[0], one) : ""}${two ? staleNotice("Raid", reads[1], two) : ""}
      ${one ? partial(one) : ""}${two ? partial(two) : ""}
      ${one ? overviewBody(one.data) : html`<p class="ng-note">Guild overview ${notMeasured()}.</p>`}
      ${two ? raidBody(two.data) : html`<section class="section">${sectionHead("03", "Raid")}<p class="ng-note">Raid readiness ${notMeasured()}.</p></section>`}
    </div>`;
  },
};
