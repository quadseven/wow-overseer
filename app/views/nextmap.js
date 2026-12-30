// The Map preview: one v3 map read, beside the current Map page.
//
// Continent scope re-reads /api/v3/map?continent=<id> with no second map
// query. Every placement kind is distinct and legended, instance and other
// continent members are explicit, and unplaced members are named with their
// recorded facts and no dot. Null members say not measured, never an empty
// world, and ages advance against the render clock.

import { html, duration, notMeasured, pageHead, pendingRead, readState, state } from "../ui.js";
import { build } from "../router.js";

const PLACEMENT_META = {
  measured: { cls: "nm-dot--measured", label: "Measured inside region" },
  clamped: { cls: "nm-dot--clamped", label: "Clamped to region edge" },
  instance_entrance: { cls: "nm-dot--instance", label: "Instance entrance" },
  instance_entrance_clamped: { cls: "nm-dot--instance-clamped", label: "Clamped instance entrance" },
};

const present = (v) => v !== null && v !== undefined && v !== "";
const rows = (v) => (Array.isArray(v) ? v : null);
const num = (v) => (present(v) ? String(v) : notMeasured());

function scopeOf(query) {
  const raw = String((query && query.continent) || "").trim();
  return /^[a-z0-9_-]{1,32}$/i.test(raw) ? raw : "";
}

function mapPath(ctx) {
  const scope = scopeOf(ctx.query);
  return scope ? "/api/v3/map?continent=" + encodeURIComponent(scope) : "/api/v3/map";
}

const readsFor = (ctx) => [mapPath(ctx)];

function liveAgeSeconds(baseSeconds, generatedAt) {
  if (typeof baseSeconds !== "number" || !Number.isFinite(baseSeconds)) return null;
  const nowSec = Math.floor(Date.now() / 1000);
  const drift = typeof generatedAt === "number" && Number.isFinite(generatedAt)
    ? Math.max(0, nowSec - generatedAt)
    : 0;
  return Math.max(0, Math.floor(baseSeconds) + drift);
}

function ageText(baseSeconds, generatedAt) {
  const sec = liveAgeSeconds(baseSeconds, generatedAt);
  if (sec === null) return notMeasured();
  return sec < 60 ? sec + "s" : duration(sec);
}

function notices(read, payload) {
  const out = [];
  if (read.saved) {
    out.push(html`<p class="nm-notice"><strong>Saved copy.</strong> This map is stale until the world answers again.</p>`);
  } else if (read.error) {
    out.push(html`<p class="nm-notice"><strong>Latest read failed.</strong> Showing the last map that answered.</p>`);
  }
  if (payload.partial) {
    const down = Object.entries(payload.sources || {})
      .filter(([, s]) => ["failed", "partial"].includes((s || {}).state))
      .map(([name]) => name);
    const unknowns = Array.isArray(payload.unknowns) ? payload.unknowns.filter(Boolean) : [];
    const detail = [
      down.length ? "Did not fully answer: " + down.join(", ") : "",
      unknowns.length ? "Unknown: " + unknowns.join(", ") : "",
    ].filter(Boolean).join(". ");
    out.push(html`<p class="nm-notice"><strong>Some data is missing.</strong> ${detail ? detail + "." : ""}</p>`);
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
    html`The latest map read carried no data. Nothing is drawn as an empty world. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`);
}

function scopeControls(data) {
  const list = rows(data.continents);
  if (!list) return html`<p class="nm-note">Continents ${notMeasured()}.</p>`;
  const active = data.continent;
  return html`<nav class="nm-controls" aria-label="Continent scope">
    <a class="nm-scope" href="#/next/map" aria-current="${active === null || active === undefined ? "page" : "false"}">All continents</a>
    ${list.map((c) => html`<a class="nm-scope" href="${build(["next", "map"], { continent: c.id })}" aria-current="${active === c.id ? "page" : "false"}">${c.name || c.id} (${num(c.placed)})</a>`)}
  </nav>`;
}

function legend() {
  return html`<section class="nm-card" aria-label="Placement legend">
    <h2>Placement legend</h2>
    <ul class="nm-legend">
      ${Object.values(PLACEMENT_META).map((m) => html`<li><span class="nm-dot ${m.cls}" aria-hidden="true"></span>${m.label}</li>`)}
    </ul>
  </section>`;
}

function placedRow(m, generatedAt) {
  const meta = PLACEMENT_META[m.placement] || { cls: "nm-dot--clamped", label: "Unknown placement" };
  const coords = typeof m.u === "number" && typeof m.v === "number"
    ? `u ${m.u.toFixed(2)}, v ${m.v.toFixed(2)}`
    : notMeasured();
  return html`<li class="nm-row">
    <span class="nm-dot ${meta.cls}" aria-hidden="true"></span><strong>${m.name || "Unnamed member"}</strong>
    <p class="nm-meta">Level ${num(m.level)}; ${m.zone || "zone not measured"}; ${meta.label}; ${coords}; age ${ageText(m.age_seconds, generatedAt)}</p>
  </li>`;
}

function unplacedRow(m, generatedAt) {
  return html`<li class="nm-row">
    <strong>${m.name || "Unnamed member"}</strong>
    <p class="nm-meta">Level ${num(m.level)}; map ${num(m.map_id)}; ${m.zone || "zone not measured"}; ${m.faction || "faction not measured"}; no dot placed; age ${ageText(m.age_seconds, generatedAt)}</p>
  </li>`;
}

function body(payload) {
  const data = payload.data;
  const generatedAt = payload.generated_at;
  const members = rows(data.members);
  const unplaced = rows(data.unplaced_members);
  const instanced = rows(data.instance_members);
  const others = rows(data.other_continents);
  const clock = html`<p class="nm-meta">Freshest snapshot age: ${ageText(data.freshest_seconds, generatedAt)}.</p>`;
  const drawn = !members
    ? html`<p class="nm-note">Members ${notMeasured()}.</p>`
    : members.length
      ? html`<ul class="nm-list">${members.map((m) => placedRow(m, generatedAt))}</ul>`
      : (unplaced && unplaced.length
        ? html`<p class="nm-note">No placed members in this scope.</p>`
        : state("empty", "No fresh members in this read", "The map read answered and reported no fresh members."));
  const instSection = !instanced
    ? html`<p class="nm-note">Instance members ${notMeasured()}.</p>`
    : instanced.length
      ? html`<section class="nm-card"><h2>Instance members (${instanced.length})</h2><p>${instanced.join(", ")}</p></section>`
      : "";
  const otherSection = !others
    ? html`<p class="nm-note">Other continents ${notMeasured()}.</p>`
    : others.length
      ? html`<section class="nm-card"><h2>Other continents</h2><ul class="nm-list">${others.map((c) => html`<li class="nm-row"><strong>${c.name || c.id}</strong><p class="nm-meta">${Array.isArray(c.members) && c.members.length ? c.members.join(", ") : "No placed members"}</p></li>`)}</ul></section>`
      : "";
  const unplacedSection = !unplaced
    ? html`<p class="nm-note">Unplaced members ${notMeasured()}.</p>`
    : unplaced.length
      ? html`<section class="nm-card"><h2>Unplaced members (${unplaced.length})</h2><ul class="nm-list">${unplaced.map((m) => unplacedRow(m, generatedAt))}</ul></section>`
      : "";
  return html`${scopeControls(data)}${clock}${legend()}${drawn}${instSection}${otherSection}${unplacedSection}`;
}

function summaryFor(wait, payload) {
  if (wait) return "Loading v3 map read...";
  if (!payload) return html`Map positions ${notMeasured()}.`;
  const data = payload.data;
  const members = rows(data.members);
  const unplaced = rows(data.unplaced_members);
  if (!members) return html`Map members ${notMeasured()}.`;
  const scopeLabel = data.continent ? "continent " + data.continent : "all continents";
  const unplacedCount = unplaced ? unplaced.length : 0;
  return `${members.length} placed on ${scopeLabel}, ${unplacedCount} unplaced, beside the current Map page.`;
}

export default {
  css: ["views/nextmap.css"],
  reads: readsFor,
  every: 10000,
  title: () => "Map preview",
  render(ctx) {
    const read = ctx.get(readsFor(ctx)[0]);
    const wait = pendingRead(read, 3);
    const payload = wait ? null : answer(read);
    const head = pageHead("Map preview", summaryFor(wait, payload));
    if (wait) return html`<div class="nextmap">${head}${wait}</div>`;
    if (!payload) return html`<div class="nextmap">${head}${refused()}</div>`;
    return html`<div class="nextmap">${head}${notices(read, payload)}${body(payload)}</div>`;
  },
};
