// Test raids: what rehearsal raids did on a test server (#/test-raids).
//
// A rehearsal is not history of the live realm. Every card says TEST SERVER,
// and nothing here links into the Chronicle, first kills or achievements. The
// server hands over what each run recorded: a null says "not recorded", never
// zero, and the sentence on how a raid ended is the record's own.

import { classVar, html, notMeasured, pageHead, pendingRead, plural, raw, readState, state } from "../ui.js";
import { ageOf, clock, since, toSeconds } from "../models/time.js";

const READ = "/api/v3/test-raids";
const present = (v) => v !== null && v !== undefined && v !== "";
const missing = () => notMeasured("not recorded");
const or = (v) => (present(v) ? v : missing());

const badge = () => html`<span class="tr-badge">TEST SERVER</span>`;

function day(v) {
  const t = toSeconds(v);
  if (t === null) return missing();
  return new Date(t * 1000).toLocaleDateString([], { day: "numeric", month: "long", year: "numeric" }) + ", " + clock(v);
}

// How far into the raid something happened, beside its clock time.
function into(raid, at) {
  if (!present(at)) return missing();
  const from = toSeconds(raid.started_at);
  const minutes = from === null ? null : Math.max(0, Math.round((toSeconds(at) - from) / 60));
  return clock(at) + (minutes === null ? "" : ", " + minutes + " min in");
}

const deaths = (n) => (present(n) ? (n ? plural(n, "death") : "no deaths") : html`deaths ${missing()}`);

function boss(raid, row) {
  return html`<li class="tr-boss" data-end="down"><i class="ph ph-check-circle" aria-hidden="true"></i>
    <span class="tr-name">${or(row.name)}</span><span class="tr-word">defeated</span>
    <span class="tr-meta">${into(raid, row.at)}; ${deaths(row.deaths)} on the way and in the fight</span></li>`;
}

// The boss the raid wiped at, in its place after the defeated ones.
function standing(raid) {
  const end = raid.end;
  if (!end || end.kind !== "wiped" || !end.boss) return "";
  return html`<li class="tr-boss" data-end="stood"><i class="ph-fill ph-x-circle" aria-hidden="true"></i>
    <span class="tr-name">${end.boss}</span><span class="tr-word">not defeated</span>
    <span class="tr-meta">${into(raid, end.at)}; ${deaths(end.deaths)} in the last fight</span></li>`;
}

function ending(raid) {
  const end = raid.end;
  if (!end) return html`<p class="tr-end">How it ended was ${missing()}.</p>`;
  const wiped = end.kind === "wiped";
  return html`<div class="tr-end" data-end="${wiped ? "wiped" : "time"}">
    <h3>${wiped ? "Ended in a wipe" : "Ended with the test"}${end.boss ? html` at ${end.boss}` : ""}</h3>
    <p>${present(end.why) ? end.why : html`The reason was ${missing()}.`}</p>
    ${wiped ? html`<p class="tr-meta">${into(raid, end.at)}</p>` : ""}</div>`;
}

const DUTIES = [
  ["Tanks", (d) => d.includes("tank")],
  ["Healers", (d) => d.includes("heal")],
  ["Damage", (d) => d !== ""],
  ["Duty not recorded", () => true],
];

function roster(raid) {
  if (!raid.members) return html`<p class="tr-meta">Who was in it was ${missing()}.</p>`;
  const groups = DUTIES.map(([title]) => ({ title, rows: [] }));
  for (const m of raid.members) {
    const duty = String(m.duty || "").toLowerCase();
    groups[DUTIES.findIndex(([, fits]) => fits(duty))].rows.push(m);
  }
  return html`<details class="fold tr-roster"><summary>Who was in it <span class="tr-num">${raid.members.length}</span></summary>
    ${groups.filter((g) => g.rows.length).map((g) => html`<h3>${g.title} <span class="tr-num">${g.rows.length}</span></h3>
      <ul class="tr-people">${g.rows.map((m) => html`<li><span style="color:${raw(classVar(m.class))}">${or(m.name)}</span> <span class="tr-meta">${or(m.class)}</span></li>`)}</ul>`)}
  </details>`;
}

function bosses(raid) {
  const fell = raid.bosses || [];
  const stood = standing(raid);
  const none = raid.bosses ? "No boss was defeated." : html`Which bosses fell was ${missing()}.`;
  return html`${fell.length ? "" : html`<p class="tr-meta">${none}</p>`}
    ${fell.length || stood ? html`<ol class="tr-bosses">${fell.map((b) => boss(raid, b))}${stood}</ol>` : ""}`;
}

function figure(value, label) {
  return html`<div class="tr-fig"><span class="tr-num">${value}</span><span class="tr-meta">${label}</span></div>`;
}

function card(raid) {
  return html`<article class="tr-card">
    <header>${badge()}<h2>${or(raid.guild)} in ${or(raid.place)}</h2><p class="tr-meta">${day(raid.started_at)}</p></header>
    <div class="tr-figs">
      ${figure(raid.bosses ? raid.bosses.length : missing(), "bosses defeated")}
      ${figure(or(raid.deaths), "deaths in all")}
      ${figure(raid.members ? raid.members.length : missing(), "raiders")}
    </div>
    ${bosses(raid)}${ending(raid)}${roster(raid)}
  </article>`;
}

function head(summary, tone) {
  return pageHead({ title: "Test raids", aside: badge(), summary, tone });
}

function notices(read, payload) {
  const out = [];
  const broken = ((payload.sources || {}).records || {}).unreadable;
  if (broken) out.push(html`<p class="tr-notice">${plural(broken, "record")} could not be read and ${broken === 1 ? "is" : "are"} not shown.</p>`);
  if (read.saved || read.failures || read.error) {
    const age = present(payload.generated_at) && ageOf(payload.generated_at) !== null ? since(payload.generated_at) : "earlier";
    out.push(html`<p class="tr-notice">The latest read failed. This is the copy read ${age}.</p>`);
  }
  return out;
}

export default {
  css: ["views/testraids.css"],
  reads: () => [READ],
  every: 300000,
  title: () => "Test raids",
  render(ctx) {
    const read = ctx.get(READ);
    const wait = pendingRead(read, 2);
    if (wait) {
      const failed = readState(read) === "failed";
      return html`<div class="testraids">${failed ? head("The test raids could not be read.", "bad") : head("Reading the test raids...")}${wait}</div>`;
    }
    const payload = readState(read) === "ready" ? read.data : null;
    const raids = payload && payload.data ? payload.data.raids : null;
    if (!Array.isArray(raids)) {
      return html`<div class="testraids">${head("The test raids could not be read.", "bad")}${state("error", "No answer from the records", html`This does not mean that no raid was run. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`)}</div>`;
    }
    const about = "Rehearsals on a throwaway copy of the realm. Nothing here happened on the live realm. Times are in your own time zone.";
    return html`<div class="testraids">${head(about)}${notices(read, payload)}
      ${raids.length ? html`<div class="tr-cards">${raids.map(card)}</div>` : state("empty", "No test raid has been recorded yet", "The next one appears here by itself.")}
    </div>`;
  },
};
