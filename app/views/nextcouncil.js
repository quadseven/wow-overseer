// The Council preview: one family sitting and its consensus, beside the
// current chronicle (#4126).
//
// The sitting comes from GET /api/v3/council?family=X with recorded thought
// identity, in speaking order. The unit is one sitting, not a time-paged
// feed: paging arbitrary lines by time would break the conversation. A
// family that holds no council, a quiet council and a failed source are
// three states; a failed read is null with named unknowns, never an empty
// transcript. A sitting the window cannot prove whole names its earlier
// lines unknown, and the source cap is said out loud.

import { ago, html, notMeasured, pageHead, pendingRead, raw, readState, state } from "../ui.js";
import { build } from "../router.js";
import { familyKeys } from "../families.js";

const present = (v) => v !== null && v !== undefined && v !== "";

function familyOf(query) {
  const keys = familyKeys();
  const asked = String((query && query.family) || "");
  if (asked && keys.includes(asked)) return asked;
  return keys.length ? keys[0] : "";
}

function councilPath(ctx) {
  const f = familyOf(ctx && ctx.query);
  return f ? "/api/v3/council?family=" + encodeURIComponent(f) : "/api/v3/council";
}

const readsFor = (ctx) => [councilPath(ctx)];

function ageFrom(atMs, nowMs) {
  if (typeof atMs !== "number" || !Number.isFinite(atMs) || atMs <= 0) return "";
  return ago(Math.max(0, Math.floor((nowMs - atMs) / 1000)));
}

export function parseUtcMs(rawText) {
  if (typeof rawText !== "string" || !rawText) return NaN;
  const iso = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}$/.test(rawText)
    ? rawText.replace(" ", "T") + "Z"
    : rawText;
  return Date.parse(iso);
}

function formatWhen(rawText, nowMs) {
  if (!present(rawText)) return "";
  const text = String(rawText);
  const ms = parseUtcMs(text);
  const label = Number.isFinite(ms) ? ageFrom(ms, nowMs) : text;
  return html`<time datetime="${text}" title="${text}">${label}</time>`;
}

function notices(read, payload, nowMs) {
  const out = [];
  const data = payload.data || {};
  const sitting = data.sitting && typeof data.sitting === "object" ? data.sitting : {};
  const source = data.source && typeof data.source === "object" ? data.source : {};
  const unknowns = Array.isArray(payload.unknowns) ? payload.unknowns.map(String) : [];

  if (read.saved) {
    const age = ageFrom(read.at, nowMs);
    out.push(html`<p class="ncou-notice"><strong>Saved copy${age ? " (" + age + ")" : ""}.</strong> Showing the saved sitting until the world answers again.</p>`);
  } else if (read.error) {
    const age = ageFrom(read.at, nowMs);
    out.push(html`<p class="ncou-notice"><strong>Latest read failed${age ? " (" + age + ")" : ""}.</strong> Showing the last sitting that answered.</p>`);
  }
  if (sitting.may_be_cut === true || unknowns.includes("sitting.earlier_lines")) {
    out.push(html`<p class="ncou-notice">Earlier lines of this sitting are ${notMeasured()}: the window cannot prove it whole.</p>`);
  }
  if (source.at_limit === true || unknowns.includes("council.older_sittings")) {
    const detail = present(source.rows) && present(source.limit)
      ? ` (${source.rows} of ${source.limit} source rows read)`
      : "";
    out.push(html`<p class="ncou-notice">Older sittings are ${notMeasured()}: the source reached its row cap${detail}.</p>`);
  }
  if (unknowns.includes("sitting.thought_ids")) {
    out.push(html`<p class="ncou-notice">Thought identity is ${notMeasured()} for some lines.</p>`);
  }
  if (payload.partial) {
    out.push(html`<p class="ncou-notice"><strong>Some data is missing.</strong> The council read did not fully answer.</p>`);
  }
  return out;
}

function answer(read) {
  const payload = read && read.data;
  return readState(read) !== "refused" && payload && typeof payload === "object" &&
    payload.data && typeof payload.data === "object" ? payload : null;
}

function refused() {
  return state("error", "The preview did not answer",
    html`The latest council read carried no sitting. Nothing is drawn as empty. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`);
}

export function thoughtRow(line, nowMs) {
  const id = present(line.thought_id) ? String(line.thought_id) : "";
  const who = present(line.who) ? line.who : notMeasured();
  const text = present(line.text) ? line.text : notMeasured();
  const when = formatWhen(line.at, nowMs);
  return html`<li class="ncou-line" data-thought="${id}">
    <span class="ncou-who">${who}</span>
    <span class="ncou-text">${text}</span>
    ${when ? html`<span class="ncou-meta">${when}</span>` : ""}
  </li>`;
}

function consensusBlock(c) {
  if (!c || typeof c !== "object") return "";
  const decision = present(c.decision) ? c.decision : notMeasured();
  const effect = c.in_effect === true ? "In effect." : (c.in_effect === false ? "Not yet in effect." : "");
  return html`<div class="ncou-consensus">
    ${present(c.label) ? html`<p class="ncou-label">${c.label}</p>` : ""}
    <p class="ncou-decision">${decision}</p>
    ${present(c.beneficiary) ? html`<p class="ncou-meta">For ${c.beneficiary}</p>` : ""}
    ${present(c.who_line) ? html`<p class="ncou-meta">${c.who_line}</p>` : ""}
    ${present(c.when_line) ? html`<p class="ncou-meta">${c.when_line}</p>` : ""}
    ${effect ? html`<p class="ncou-meta">${effect}</p>` : ""}
    ${present(c.next_line) ? html`<p class="ncou-meta">${c.next_line}</p>` : ""}
  </div>`;
}

function familySelector(ctx, current) {
  const keys = familyKeys();
  if (!keys.length) return "";
  return html`<div class="ncou-chips" role="group" aria-label="Family">
    ${keys.map((key) => {
      const on = key === current;
      return html`<a class="ncou-chip${on ? " ncou-chip--on" : ""}" href="${build(["next", "council"], { family: key })}"${on ? raw(' aria-current="true"') : ""}>${key}</a>`;
    })}
  </div>`;
}

function councilBody(payload, nowMs) {
  const data = payload.data || {};
  const families = Array.isArray(data.families) ? data.families : null;
  if (!families) {
    return state("error", "Council not measured",
      html`The latest council read carried no families. Nothing is drawn as empty.`);
  }
  const sitting = data.sitting && typeof data.sitting === "object" ? data.sitting : null;
  const lines = sitting && Array.isArray(sitting.lines) ? sitting.lines : null;
  const stateName = present(data.state) ? String(data.state) : "";
  const members = Array.isArray(data.members) ? data.members : null;
  const spoke = sitting && Array.isArray(sitting.spoke) ? sitting.spoke : [];
  const head = html`<div class="ncou-head">
    <h3>${present(data.title) ? data.title : (present(data.family) ? data.family : notMeasured())}</h3>
    ${present(data.faction) ? html`<span class="ncou-faction">${data.faction}</span>` : ""}
  </div>`;
  const note = stateName === "no_council" && present(data.note)
    ? html`<p class="ncou-note">${data.note}</p>` : "";
  const quiet = stateName === "quiet" && present(data.quiet)
    ? html`<p class="ncou-note">${data.quiet}</p>` : "";
  const memberLine = members
    ? html`<p class="ncou-meta">${members.length ? members.join(", ") : "No members named."}</p>`
    : html`<p class="ncou-meta">Members ${notMeasured()}.</p>`;
  const transcript = lines && lines.length
    ? html`<ul class="ncou-items" id="ncou-list">${lines.map((row) => thoughtRow(row, nowMs))}</ul>
      ${spoke.length ? html`<p class="ncou-meta">Spoke: ${spoke.join(", ")}</p>` : ""}`
    : (stateName === "sitting" ? html`<p class="ncou-note">Sitting lines ${notMeasured()}.</p>` : "");
  const undecided = present(data.undecided) ? html`<p class="ncou-meta">${data.undecided}</p>` : "";
  return html`${head}${note}${quiet}${memberLine}${transcript}${consensusBlock(data.consensus)}${undecided}`;
}

function summaryFor(wait, payload) {
  if (wait) return "Loading the council sitting...";
  if (!payload) return html`Council ${notMeasured()}.`;
  const data = payload.data || {};
  const sitting = data.sitting && typeof data.sitting === "object" ? data.sitting : {};
  const lines = Array.isArray(sitting.lines) ? sitting.lines : null;
  if (!Array.isArray(data.families)) return html`Council ${notMeasured()}.`;
  if (!lines || !lines.length) return "One family council, beside the current chronicle.";
  return `${lines.length} ${lines.length === 1 ? "line" : "lines"} of one family sitting, beside the current chronicle.`;
}

export default {
  css: ["views/nextcouncil.css"],
  reads: readsFor,
  every: 30000,
  title: () => "Council preview",
  render(ctx) {
    const read = ctx.get(readsFor(ctx)[0]);
    const wait = pendingRead(read, 3);
    const payload = wait ? null : answer(read);
    const nowMs = typeof ctx.now === "number" ? ctx.now : Date.now();
    const head = pageHead("Council preview", summaryFor(wait, payload));
    const selector = familySelector(ctx, familyOf(ctx && ctx.query));
    if (wait) return html`<div class="nextcouncil">${head}${selector}${wait}</div>`;
    if (!payload) return html`<div class="nextcouncil">${head}${selector}${refused()}</div>`;
    return html`<div class="nextcouncil">${head}${selector}${notices(read, payload, nowMs)}${councilBody(payload, nowMs)}</div>`;
  },
};
