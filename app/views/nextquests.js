// The Quests preview: broken work first from one v3 page, and attempts
// only when a quest is opened. Production Quests keeps its own route.
// The server ranks and decides every verdict; null says not measured.

import { html, notMeasured, pageHead, pendingRead, plural, raw, state } from "../ui.js";

const STATUSES = ["broken", "abandoned", "taken", "not_reached", "completed"];
const FACTIONS = ["horde", "alliance", "both"];
const TONES = ["ok", "warn", "bad", "unknown", "neutral"];
const present = (v) => v !== null && v !== undefined && v !== "";
const idText = (v) => (/^[1-9][0-9]{0,9}$/.test(String(v || "")) ? String(v) : "");
const cursorText = (v) =>
  (typeof v === "string" && v.length <= 2048 && /^[A-Za-z0-9_-]+$/.test(v) ? v : "");
const num = (v, low, high) =>
  (/^[0-9]+$/.test(String(v || "")) && +v >= low && +v <= high ? String(+v) : "");

function screen(ctx) {
  const id = (ctx.params || {}).id;
  if (present(id)) return idText(id) ? { id: idText(id) } : null;
  const q = ctx.query || {};
  const at = {
    status: STATUSES.includes(q.status) ? q.status : "",
    faction: FACTIONS.includes(q.faction) ? q.faction : "",
    zone: num(q.zone, 1, 100000),
    level_min: num(q.level_min, 1, 60),
    level_max: num(q.level_max, 1, 60),
    cursor: cursorText(q.cursor),
  };
  for (const k of ["status", "faction", "zone", "level_min", "level_max", "cursor"]) {
    if (present(q[k]) && !at[k]) return null;
  }
  if (at.level_min && at.level_max && +at.level_min > +at.level_max) return null;
  return at;
}

function query(at, over) {
  const held = { ...at, ...(over || {}) };
  const keys = ["status", "faction", "zone", "level_min", "level_max", "cursor"];
  const parts = keys.filter((k) => held[k]).map((k) => k + "=" + encodeURIComponent(held[k]));
  return parts.length ? "?" + parts.join("&") : "";
}

function readPath(ctx) {
  const at = screen(ctx);
  if (!at) return "";
  return at.id ? "/api/v3/quests/" + at.id : "/api/v3/quests" + query(at);
}

function controls(at) {
  const link = (label, over, current) => html`<a class="nq-control"
    href="${"#/next/quests" + query(at, { cursor: "", ...over })}"
    ${current ? raw('aria-current="page"') : ""}>${label}</a>`;
  return html`<nav class="nq-controls" aria-label="Quest filters">
    ${link("Broken first", { status: "" }, !at.status)}
    ${STATUSES.map((s) => link(s.replace("_", " "), { status: s }, at.status === s))}
    ${FACTIONS.map((f) => link(f, { faction: at.faction === f ? "" : f }, at.faction === f))}
  </nav>`;
}

function verdict(row) {
  const v = row.verdict || {};
  const label = String(v.label || "").trim();
  return html`<span class="nq-verdict" data-tone="${label && TONES.includes(v.tone) ? v.tone : "unknown"}">${label || "State not measured"}</span>`;
}

function card(row, detail) {
  const id = idText(row.id);
  const title = row.title || "Unnamed quest";
  return html`<article class="card nq-card">
    <div class="nq-head"><h3>${detail || !id ? title
      : html`<a class="nq-control" href="${"#/next/quests/" + id}">${title}</a>`}</h3>
      ${verdict(row)}</div>
    <p class="nq-meta">${[present(row.level) ? "Level " + row.level : "",
      row.zone_name, row.faction].filter(Boolean).join("; ")}
      ${present(row.level) ? "" : html` Level ${notMeasured()}`}</p>
    <p>${present(row.attempts) ? plural(row.attempts, "attempt") : html`Attempts ${notMeasured()}`}</p>
    ${row.status === "broken" ? html`<p>${present(row.reason) ? row.reason
      : html`Broken reason ${notMeasured()}.`}</p>` : ""}
  </article>`;
}

function listBody(data, at) {
  if (!Array.isArray(data.quests)) {
    return state("unmeasured", "Quests not measured", "The quest read did not answer.");
  }
  const next = cursorText((data.page || {}).next_cursor);
  return html`${data.quests.length
      ? html`<div class="nq-grid">${data.quests.filter((r) => r && typeof r === "object").map((r) => card(r, false))}</div>`
      : state("empty", "No quests in this page", "The read answered and named none here.")}
    ${at.cursor || next ? html`<nav class="nq-controls" aria-label="Quest pages">
      ${at.cursor ? html`<a class="nq-control" href="${"#/next/quests" + query(at, { cursor: "" })}">First page</a>` : ""}
      ${next ? html`<a class="nq-control" href="${"#/next/quests" + query(at, { cursor: next })}">Next page</a>` : ""}
    </nav>` : ""}`;
}

function detailBody(data) {
  if (!data.quest || typeof data.quest !== "object") {
    return state("unmeasured", "Quest not measured", "The latest read carried no quest.");
  }
  const attempts = Array.isArray(data.attempts) ? data.attempts : null;
  return html`${card(data.quest, true)}
    <section class="section"><h2>Attempts</h2>
    ${!attempts ? html`<p>Attempts ${notMeasured()}.</p>`
      : !attempts.length ? html`<p>No quester attempt is recorded.</p>`
      : html`<ul class="nq-attempts">${attempts.filter((a) => a && typeof a === "object").map((a) => html`<li>
          <strong>${a.character || "Unnamed quester"}</strong>
          <span>${[a.state, a.guild, a.first_taken, a.finished, a.reason].filter(Boolean).join("; ")}</span>
        </li>`)}</ul>`}
    </section>`;
}

export default {
  css: ["views/nextquests.css"],
  reads: (ctx) => (readPath(ctx) ? [readPath(ctx)] : []),
  every: 30000,
  title: () => "Quests preview",
  render(ctx) {
    const at = screen(ctx);
    const head = pageHead("Quests preview", "Broken quests first, with the server's verdicts.");
    if (!at) {
      return html`<div class="nextquests">${head}${state("error",
        "That quests link is not one this preview answers", "Open the preview again.")}</div>`;
    }
    const nav = at.id
      ? html`<nav class="nq-controls"><a class="nq-control" href="#/next/quests">All quests</a></nav>`
      : controls(at);
    const read = ctx.get(readPath(ctx));
    const wait = pendingRead(read, 3);
    if (wait) return html`<div class="nextquests">${head}${nav}${wait}</div>`;
    const payload = read.data;
    if (!payload || typeof payload !== "object" || !payload.data) {
      return html`<div class="nextquests">${head}${nav}${state("error",
        "The preview did not answer", "The latest read carried no quest data.")}</div>`;
    }
    return html`<div class="nextquests">${head}${nav}
      ${payload.partial ? html`<p class="nq-note" role="status">Some data is missing. Missing facts say not measured.</p>` : ""}
      ${at.id ? detailBody(payload.data) : listBody(payload.data, at)}
    </div>`;
  },
};
