// The Runs preview: one v3 read per list tab, and the detail read only
// when a run is opened. The shell around it keeps its own reads.
//
// The server ranks live groups and decides every verdict. This view does
// not repair its answer: null says not measured, a cut read says it was
// cut, and named kills are never padded into a list of bosses still up.

import {
  duration,
  html,
  notMeasured,
  pageHead,
  pendingRead,
  plural,
  readState,
  state,
  tabs,
  value,
} from "../ui.js";
import { since } from "../models/time.js";

const TONES = ["ok", "warn", "bad", "unknown", "neutral"];
const TABS = ["live", "recent", "records"];
const rows = (v) => (Array.isArray(v) ? v : null);
const tone = (v) => (TONES.includes(v) ? v : "unknown");
const present = (v) => v !== null && v !== undefined && v !== "";
const idText = (v) => (/^[1-9][0-9]{0,9}$/.test(String(v || "")) ? String(v) : "");

function screen(ctx) {
  const id = (ctx.params || {}).id;
  if (present(id)) return idText(id) ? { id: idText(id) } : null;
  const query = ctx.query || {};
  const tab = TABS.includes(query.tab) ? query.tab : "live";
  if (!present(query.cursor)) return { tab, cursor: "" };
  const cursor = idText(query.cursor);
  return tab === "recent" && cursor ? { tab, cursor } : null;
}

function readPath(ctx) {
  const at = screen(ctx);
  if (!at) return "";
  if (at.id) return "/api/v3/runs/" + at.id;
  if (at.tab === "recent") {
    return "/api/v3/runs?status=recent&limit=20" +
      (at.cursor ? "&cursor=" + at.cursor : "");
  }
  return "/api/v3/runs?status=" + at.tab;
}

function tabRow(tab) {
  return tabs("Runs", TABS.map((name) => ({
    label: name.charAt(0).toUpperCase() + name.slice(1),
    href: "#/next/runs?tab=" + name,
    current: name === tab,
  })));
}

function verdict(v) {
  const row = v || {};
  const label = String(row.label || "").trim() ? row.label : "";
  return html`<span class="nr-verdict" data-tone="${label ? tone(row.tone) : "unknown"}">${label || "Not measured"}</span>`;
}

function dataAge(payload, read) {
  const age = present(payload.generated_at)
    ? "Data generated " + since(payload.generated_at) + "."
    : html`Data age ${notMeasured()}.`;
  if (read.failures) {
    return html`${read.saved ? "Stale saved copy." : "Stale data."} ${age} The latest read did not answer.`;
  }
  if (read.saved) return html`Saved copy. ${age} Reading the world for fresh data.`;
  return age;
}

function notes(payload, data) {
  const out = [];
  if (payload.partial) {
    out.push(html`<div class="nr-note-box" role="status"><strong>Some data is missing.</strong> Sections without data say not measured.</div>`);
  }
  if (data.truncated) {
    out.push(html`<p class="nr-note">This read was cut at its bound, so it is not the whole realm.</p>`);
  }
  if (data.basis) out.push(html`<p class="nr-note">${data.basis}</p>`);
  return out;
}

function bossLine(row) {
  const done = row.bosses_done;
  const named = row.named_bosses;
  const total = row.bosses_total;
  const missing = present(total) ? "" : html` Boss total ${notMeasured()}.`;
  if (!present(named)) {
    return html`Boss kills ${notMeasured()}. The realm reports ${present(done) ? plural(done, "boss", "bosses") : notMeasured()} down.${missing}`;
  }
  if (row.unverified || done !== named) {
    return html`Boss count not verified: the realm reports ${present(done) ? plural(done, "boss", "bosses") : notMeasured()} down, and named kills show ${named}.${present(total) ? " Boss total " + total + "." : missing}`;
  }
  return html`${named} named ${named === 1 ? "boss" : "bosses"} down${present(total) ? " of " + total : ""}.${missing}`;
}

function party(row) {
  const members = rows(row.party) || [];
  if (!members.length) return html`<p class="nr-note">Party ${notMeasured()}.</p>`;
  return html`<ul class="nr-party">${members.map((person) => html`<li>
    <span>${person.name || "Unnamed member"}</span>
    <span class="nr-meta">${[person.seat, person.class,
      present(person.level) ? "Level " + person.level : ""].filter(Boolean).join("; ")}${present(person.level) ? "" : html` Level ${notMeasured()}`}</span>
  </li>`)}</ul>`;
}

function runCard(row, detail) {
  const id = idText(row.id);
  const title = row.place || "Unnamed place";
  return html`<article class="card nr-card">
    <div class="nr-card-head">
      <h3>${detail || !id ? title : html`<a class="nr-link" href="${"#/next/runs/" + id}">${title}</a>`}</h3>
      ${verdict(row.verdict)}
    </div>
    <p class="nr-meta">${[row.guild, row.band ? "Levels " + row.band : "",
      row.state].filter(Boolean).join("; ")}</p>
    <p class="nr-meta">${present(row.started_at)
      ? "Started " + since(row.started_at)
      : html`Start time ${notMeasured()}`}${present(row.ended_at)
      ? "; ended " + since(row.ended_at)
      : present(row.last_boss_at) ? "; last named boss " + since(row.last_boss_at) : ""}</p>
    <p>${bossLine(row)}</p>
    <dl class="nr-facts">
      <div><dt>Deaths</dt><dd>${value(row.deaths)}</dd></div>
      <div><dt>Time inside</dt><dd>${present(row.seconds_inside) ? duration(row.seconds_inside) : notMeasured()}</dd></div>
    </dl>
    ${detail && row.composition_line ? html`<p class="nr-note">${row.composition_line}</p>` : ""}
    ${detail && row.why ? html`<p>${row.why}</p>` : ""}
    ${party(row)}
  </article>`;
}

function listBody(data, at) {
  if (at.tab === "records") {
    const records = rows(data.records);
    if (!records) return state("unmeasured", "Records not measured", "This section was not measured in the latest read.");
    if (!records.length) return state("empty", "No records in this read", "The run read answered and named no entered runs in its window.");
    return html`<div class="nr-grid">${records.map((row) => html`<article class="card nr-card">
      <h3>${row.place || row.keyword || "Unnamed place"}</h3>
      <p class="nr-meta">${[row.band ? "Levels " + row.band : "", row.composition].filter(Boolean).join("; ")}</p>
      <p>${present(row.cleared) && present(row.runs)
        ? row.cleared + " cleared of " + plural(row.runs, "entered run")
        : html`Record ${notMeasured()}`}</p>
    </article>`)}</div>`;
  }
  const runs = rows(data.runs);
  if (!runs) return state("unmeasured", "Runs not measured", "This section was not measured in the latest read.");
  const empty = at.tab === "live"
    ? state("empty", "No groups are out now", "The run read answered and named no live groups.")
    : state("empty", "No ended runs in this page", "The run read answered and named no ended runs here.");
  const cursor = idText(data.next_cursor);
  return html`${runs.length ? html`<div class="nr-grid">${runs.map((row) => runCard(row, false))}</div>` : empty}
    ${at.tab === "recent" && (at.cursor || cursor) ? html`<nav class="nr-pages" aria-label="Recent run pages">
      ${at.cursor ? html`<a class="btn btn-secondary" href="#/next/runs?tab=recent">Newest runs</a>` : ""}
      ${cursor ? html`<a class="btn btn-secondary" href="${"#/next/runs?tab=recent&cursor=" + cursor}">Older runs</a>` : ""}
    </nav>` : ""}`;
}

function detailBody(data) {
  const run = data.run;
  if (!run || typeof run !== "object") {
    return state("unmeasured", "Run not measured", "The latest read carried no run.");
  }
  const kills = rows(run.named_kills);
  const named = !kills
    ? html`<p class="nr-note">Named kills ${notMeasured()}.</p>`
    : !kills.length
      ? html`<p class="nr-note">No kill row names a boss for this run.</p>`
      : html`<ul class="nr-party">${kills.map((kill) => html`<li>
          <span>${kill.name || "Unnamed boss"}</span>
          <span class="nr-meta">${[kill.by ? "By " + kill.by : "",
            present(kill.at) ? since(kill.at) : ""].filter(Boolean).join("; ")}</span>
        </li>`)}</ul>`;
  return html`${runCard(run, true)}
    <section class="section"><h2>Named kills</h2>${named}</section>`;
}

export default {
  css: ["views/nextruns.css"],
  reads: (ctx) => (readPath(ctx) ? [readPath(ctx)] : []),
  every: 15000,
  title: () => "Runs preview",
  render(ctx) {
    const at = screen(ctx);
    const head = pageHead("Runs preview", "This view's data in one read, with the server's verdicts.");
    if (!at) {
      return html`<div class="nextruns">${head}${tabRow("live")}${state("error", "That runs link is not one this preview answers", "Pick a tab, or open a run from the list.")}</div>`;
    }
    const read = ctx.get(readPath(ctx));
    const nav = at.id
      ? html`<nav class="nr-pages"><a class="btn btn-secondary" href="#/next/runs?tab=live">All runs</a></nav>`
      : tabRow(at.tab);
    const wait = pendingRead(read, 3);
    if (wait) return html`<div class="nextruns">${head}${nav}${wait}</div>`;
    const payload = read.data;
    if (at.id && payload && payload.error === "no such run") {
      return html`<div class="nextruns">${head}${nav}${state("empty", "No such run", "The run table holds no run with that id.")}</div>`;
    }
    if (readState(read) === "refused" || !payload || typeof payload !== "object" ||
        !payload.data || typeof payload.data !== "object") {
      return html`<div class="nextruns">${head}${nav}${state("error", "The preview did not answer",
        html`The latest read carried no Runs data. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`)}</div>`;
    }
    return html`<div class="nextruns">${head}${nav}
      <p class="nr-age">${dataAge(payload, read)}</p>
      ${notes(payload, payload.data)}
      ${at.id ? detailBody(payload.data) : listBody(payload.data, at)}
    </div>`;
  },
};
