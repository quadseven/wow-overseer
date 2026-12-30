// The Server preview: one v3 verdict read, beside the current Server page.
//
// The server decides the verdict, the tier order and which sections are
// abnormal. This view draws that answer and nothing else: a null says not
// measured, never zero or green, a stale eye is labeled stale, and what is
// live and upstream stay collapsed unless the server expanded them. The
// shared read cache owns visible-only polling, saved copies and last-good
// answers, so a failed refresh never blanks the screen.

import { html, raw, isHttps, notMeasured, pageHead, pendingRead, readState, sectionHead, state } from "../ui.js";
import { clock, since, toSeconds } from "../models/time.js";

const READ = "/api/v3/server";
const TONES = ["ok", "warn", "bad", "unknown", "neutral"];
const STATES = { ON: "on", PARTIAL: "partial", OFF: "off", UNKNOWN: "not measured" };
const present = (v) => v !== null && v !== undefined && v !== "";
const record = (v) => Boolean(v) && typeof v === "object" && !Array.isArray(v);
const rows = (v) => (Array.isArray(v) ? v.filter(record) : null);
const tone = (v) => (TONES.includes(v) ? v : "unknown");
const num = (v) => (present(v) ? String(v) : notMeasured());

// A null or non object row cannot be drawn, but it is named as missing,
// never silently filtered: a dropped tier is not a healthy tier.
const dropped = (v) => (Array.isArray(v) ? v.filter((r) => !record(r)).length : 0);
function missingNote(label, v) {
  const n = dropped(v);
  return n ? html`<p class="ns-note">Missing ${label} rows: ${n}, ${notMeasured()}.</p>` : "";
}

function checked(at, now) {
  return present(at) ? "checked " + since(at, now) : html`checked ${notMeasured()}`;
}

function verdict(v, staleCopy) {
  const label = v && String(v.label || "").trim() ? v.label : "";
  const tiers = v && present(v.tiers_on) && present(v.tiers_total)
    ? v.tiers_on + " of " + v.tiers_total + " tiers on"
    : html`Tiers ${notMeasured()}`;
  const shown = label ? tone(v.tone) : "unknown";
  return html`<div class="ns-verdict" data-tone="${staleCopy && shown === "ok" ? "unknown" : shown}">
    <strong>${label || "Realm not measured"}</strong>
    <span>${tiers}${v && v.stale ? "; stale eye" : ""}</span>
  </div>`;
}

function tierTone(row, stale) {
  if (row.state === "OFF") return "bad";
  if (row.state === "PARTIAL") return "warn";
  if (row.state === "ON" && !stale) return "ok";
  return "unknown";
}

function tier(row, stale) {
  const word = Object.prototype.hasOwnProperty.call(STATES, row.state) ? STATES[row.state] : "not measured";
  const detail = [row.value, row.switch].filter(present);
  return html`<details class="ns-row"${row.expanded ? raw(" open") : ""}>
    <summary><span class="ns-name">${row.tier || "Unnamed tier"}</span>
      <span class="ns-state" data-tone="${tierTone(row, stale)}">${word}</span></summary>
    <p>${row.headline || notMeasured("Headline not measured")}</p>
    ${detail.length ? html`<p class="ns-meta">${detail.join("; ")}</p>` : ""}
  </details>`;
}

function eyeBody(eye, now, staleCopy) {
  if (!record(eye)) {
    return html`<p class="ns-note">Eye ${notMeasured()}. No tier is called healthy.</p>`;
  }
  const tiers = rows(eye.tiers);
  const strip = rows(eye.strip) || [];
  return html`<p class="ns-meta">Eye ${checked(eye.checked_at, now)}${eye.stale ? "; stale, so this is not a live verdict" : ""}.</p>
    ${strip.length ? html`<ul class="ns-strip">${strip.map((r) => html`<li><span>${r.label || ""}</span> <strong>${present(r.value) ? r.value : notMeasured()}</strong></li>`)}</ul>` : ""}
    ${missingNote("strip", eye.strip)}
    ${tiers && tiers.length ? html`<div class="ns-list">${tiers.map((r) => tier(r, eye.stale || staleCopy))}</div>` : html`<p class="ns-note">Tiers ${notMeasured()}.</p>`}
    ${missingNote("tier", eye.tiers)}`;
}

function pull(row, now) {
  const title = row.title || "Untitled change";
  const head = isHttps(row.url)
    ? html`<a class="ns-link" href="${row.url}" target="_blank" rel="noopener">${title}</a>`
    : title;
  return html`<li class="ns-item"><div>${head}</div>
    <p class="ns-meta">${row.component || "component not measured"}; ${present(row.number) ? "#" + row.number : notMeasured()}; ${row.state || notMeasured()}; ${present(row.merged_at) ? "merged " + since(row.merged_at, now) : html`merged ${notMeasured()}`}</p></li>`;
}

function liveBody(live, now) {
  if (!record(live)) return html`<p class="ns-note">What is live ${notMeasured()}.</p>`;
  const bridge = live.bridge || {};
  const realm = live.realm || {};
  const prs = rows(live.prs);
  const missing = (Array.isArray(live.unmeasured) ? live.unmeasured : []).filter(Boolean);
  return html`<p class="ns-meta">${checked(live.checked_at, now)}.</p>
    <p>Site and bridge ${present(bridge.short) ? bridge.short : notMeasured()}; deployed ${present(bridge.deployed_at) ? since(bridge.deployed_at, now) : notMeasured()}; ship ${present(bridge.ship_pr) ? "#" + bridge.ship_pr : notMeasured()}.</p>
    <p>Worldserver ${present(realm.state) ? realm.state : notMeasured()}; roll ${present(realm.roll) ? realm.roll : notMeasured()}; module ${present(realm.module_short) ? realm.module_short : notMeasured()}; started ${present(realm.started_at) ? since(realm.started_at, now) : notMeasured()}.</p>
    ${missing.length ? html`<p class="ns-note">Not measured: ${missing.join(", ")}.</p>` : ""}
    <p class="ns-meta">Recent changes ${present(live.prs_state) ? live.prs_state : notMeasured()}; ${checked(live.prs_checked_at, now)}${present(live.window_hours) ? "; last " + live.window_hours + " hours" : ""}.</p>
    ${prs ? (prs.length ? html`<ul class="ns-items">${prs.map((r) => pull(r, now))}</ul>` : dropped(live.prs) ? html`<p class="ns-note">Recent changes ${notMeasured()}.</p>` : html`<p class="ns-note">No recent changes in this read.</p>`) : html`<p class="ns-note">Recent changes ${notMeasured()}.</p>`}
    ${missingNote("recent change", live.prs)}`;
}

function upstreamRow(row, now) {
  const head = isHttps(row.url)
    ? html`<a class="ns-link" href="${row.url}" target="_blank" rel="noopener">${row.label || row.name || "Unnamed"}</a>`
    : (row.label || row.name || "Unnamed");
  return html`<li class="ns-item"><div>${head}</div>
    <p class="ns-meta">${present(row.status) ? row.status : notMeasured()}; pinned ${present(row.pinned) ? row.pinned : notMeasured()}; behind ${num(row.behind)}; carried ${num(row.carried)}; ${checked(row.checked_at, now)}${row.stale ? "; stale" : ""}${row.reason ? "; " + row.reason : ""}</p></li>`;
}

function upstreamBody(board, now) {
  if (!record(board)) return html`<p class="ns-note">Upstream ${notMeasured()}.</p>`;
  const list = rows(board.rows);
  return html`<p class="ns-meta">Board ${present(board.state) ? board.state : notMeasured()}; ${checked(board.checked_at, now)}${present(board.limited_until) ? "; limited until " + clock(board.limited_until) : ""}.</p>
    ${list ? (list.length ? html`<ul class="ns-items">${list.map((r) => upstreamRow(r, now))}</ul>` : dropped(board.rows) ? html`<p class="ns-note">Upstream rows ${notMeasured()}.</p>` : html`<p class="ns-note">No upstream rows in this read.</p>`) : html`<p class="ns-note">Upstream rows ${notMeasured()}.</p>`}
    ${missingNote("upstream", board.rows)}`;
}

// A section the server expanded, or one that did not answer at all, is
// open; a healthy section stays one tap away. A malformed section (a
// string, a number, an array) did not answer either, so it is open with
// its not measured body, exactly like a null section.
function fold(title, section, body) {
  const open = !record(section) || section.expanded;
  return html`<details class="ns-fold"${open ? raw(" open") : ""}>
    <summary>${title}</summary><div class="ns-foldbody">${body}</div></details>`;
}

// A saved copy, or a copy whose latest poll failed, says so with the
// envelope age, in the same words as the other previews. Its ages read
// against the render clock (see render), never frozen at generated_at,
// and it carries no ok tone: an old on is not a live on. A missing clock
// is not measured, never invented.
function staleNotice(read, payload) {
  const failed = Boolean(read.failures || read.error);
  if (!read.saved && !failed) return "";
  const age = toSeconds(payload.generated_at) > 0
    ? "Server data generated " + since(payload.generated_at) + "."
    : html`Server data age ${notMeasured()}.`;
  if (failed) {
    return html`<p class="ns-notice"><strong>${read.saved ? "Stale saved copy." : "Stale data."}</strong> ${age} The latest read did not answer.</p>`;
  }
  return html`<p class="ns-notice"><strong>Saved copy.</strong> ${age} Reading the world for fresh data.</p>`;
}

function notices(read, payload) {
  const out = [staleNotice(read, payload)];
  if (payload.partial) {
    const down = Object.entries(payload.sources || {})
      .filter(([, s]) => ["failed", "partial"].includes((s || {}).state))
      .map(([name]) => name);
    out.push(html`<p class="ns-notice"><strong>Some data is missing.</strong> ${down.length ? "Did not fully answer: " + down.join(", ") + "." : ""}</p>`);
  }
  return out;
}

function answer(read) {
  const payload = read && read.data;
  return readState(read) !== "refused" && payload && typeof payload === "object" &&
    payload.data && typeof payload.data === "object" ? payload : null;
}

// The page summary is the verdict itself. A read still in flight and a
// read that did not answer each say so in their own words, so a healthy
// answer cannot look like either fallback (#748).
function headFor(read, payload, staleCopy) {
  const title = "Server preview";
  const st = readState(read);
  if (st === "loading") {
    return pageHead({ title, summary: "Reading the server verdict..." });
  }
  if (st !== "ready" || !payload) {
    return pageHead({
      title,
      summary: html`The server verdict is ${notMeasured()}: the preview did not answer.`,
      tone: "bad",
    });
  }
  const v = record(payload.data) ? payload.data.verdict : null;
  const label = v && String(v.label || "").trim();
  if (!label) {
    return pageHead({
      title,
      summary: html`The server verdict is ${notMeasured()}. Nothing is called healthy.`,
      tone: "bad",
    });
  }
  const tiers = present(v.tiers_on) && present(v.tiers_total)
    ? v.tiers_on + " of " + v.tiers_total + " tiers on."
    : "Tier counts were not measured.";
  const stale = Boolean(v.stale || staleCopy);
  const note = stale ? " The eye is stale, so this is not a live verdict." : "";
  let shown = tone(v.tone);
  if (stale && shown === "ok") shown = "unknown";
  const pageTone = shown === "ok" || shown === "warn" || shown === "bad" ? shown : "";
  return pageHead({ title, summary: label + ". " + tiers + note, tone: pageTone });
}

export default {
  css: ["views/nextserver.css"],
  reads: () => [READ],
  every: 30000,
  title: () => "Server preview",
  render(ctx) {
    const read = ctx.get(READ);
    const wait = pendingRead(read, 3);
    if (wait) return html`<div class="nextserver">${headFor(read, null, false)}${wait}</div>`;
    const payload = answer(read);
    if (!payload) {
      return html`<div class="nextserver">${headFor(read, null, false)}${state("error", "The preview did not answer", html`The latest read carried no verdict. Nothing is called healthy. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`)}</div>`;
    }
    const staleCopy = Boolean(read.saved || read.failures || read.error);
    // A fresh answer ages against its own generated_at, so clock skew
    // cannot invent an age; a saved or failed copy ages against the
    // render clock, or it would say checked 5s ago forever.
    const now = !staleCopy && present(payload.generated_at) ? payload.generated_at : undefined;
    const data = payload.data;
    return html`<div class="nextserver">${headFor(read, payload, staleCopy)}${notices(read, payload)}
      ${verdict(data.verdict, staleCopy)}
      <section class="section">${sectionHead("01", "Tiers, abnormal first")}${eyeBody(data.eye, now, staleCopy)}</section>
      <section class="section">${sectionHead("02", "Depth")}
        ${fold("What is live", data.whats_live, liveBody(data.whats_live, now))}
        ${fold("Upstream", data.upstream, upstreamBody(data.upstream, now))}
      </section>
    </div>`;
  },
};
