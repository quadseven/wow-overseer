// The Map preview: one continent at a time from /api/v3/map, drawn on the
// continent's own shapes.json picture, beside the current Map page.
//
// Defaults to Eastern Kingdoms ("0"). Continent scope re-reads
// /api/v3/map?continent=<id> with no second live map query. Every placement
// kind has its own dot shape and legend entry, the member list below is
// capped at 50 rows with "N more", instance and other-continent names sit
// behind a tap with counts shown, and unplaced members stay named with no
// dot. Null members say not measured, never an empty world, and ages advance
// against the render clock.

import { html, duration, notMeasured, pageHead, pendingRead, readState, state } from "../ui.js";
import { build } from "../router.js";

const DEFAULT_CONTINENT = "0";
const MAX_LIST_ROWS = 50;
const SVG_WIDTH = 1000;

const PLACEMENT_META = {
  measured: { cls: "nm-dot--measured", svg: "nm-svg-dot--measured", shape: "circle", label: "Measured inside region" },
  clamped: { cls: "nm-dot--clamped", svg: "nm-svg-dot--clamped", shape: "rect", label: "Clamped to region edge" },
  instance_entrance: { cls: "nm-dot--instance", svg: "nm-svg-dot--instance", shape: "circle", label: "Instance entrance" },
  instance_entrance_clamped: { cls: "nm-dot--instance-clamped", svg: "nm-svg-dot--instance-clamped", shape: "rect", label: "Clamped instance entrance" },
};

const present = (v) => v !== null && v !== undefined && v !== "";
const rows = (v) => (Array.isArray(v) ? v : null);
const num = (v) => (present(v) ? String(v) : notMeasured());

function scopeOf(query) {
  const raw = String((query && query.continent) || "").trim();
  return /^[a-z0-9_-]{1,32}$/i.test(raw) ? raw : DEFAULT_CONTINENT;
}

function mapPath(ctx) {
  return "/api/v3/map?continent=" + encodeURIComponent(scopeOf(ctx.query));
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

function scopeControls(data, scope) {
  const list = rows(data.continents);
  if (!list) return html`<p class="nm-note">Continents ${notMeasured()}.</p>`;
  const active = data.continent || scope;
  return html`<nav class="nm-controls" aria-label="Continent scope">
    ${list.map((c) => html`<a class="nm-scope" href="${build(["next", "map"], { continent: c.id })}" aria-current="${active === c.id ? "page" : "false"}">${c.name || c.id} (${num(c.placed)})</a>`)}
  </nav>`;
}

function dotSvg(m, aspect) {
  const meta = PLACEMENT_META[m.placement] || PLACEMENT_META.clamped;
  const x = (Number(m.u) || 0) * SVG_WIDTH;
  const y = (Number(m.v) || 0) * SVG_WIDTH * aspect;
  const label = `${m.name || "Unnamed"} (${m.zone || "zone not measured"}, ${meta.label})`;
  if (meta.shape === "rect") {
    return html`<rect class="${meta.svg}" x="${(x - 6).toFixed(1)}" y="${(y - 6).toFixed(1)}" width="12" height="12"><title>${label}</title></rect>`;
  }
  return html`<circle class="${meta.svg}" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="6"><title>${label}</title></circle>`;
}

function continentPicture(shapesRead, scope, members) {
  const all = shapesRead && shapesRead.data;
  const shape = all && typeof all === "object" ? all[scope] : null;
  if (!shape || typeof shape !== "object") {
    return html`<p class="nm-note">Continent picture ${notMeasured()}.</p>`;
  }
  const aspect = Number(shape.aspect) > 0 ? Number(shape.aspect) : 1;
  const height = Math.round(SVG_WIDTH * aspect);
  const coast = Array.isArray(shape.coast) ? shape.coast : [];
  const zones = Array.isArray(shape.zones) ? shape.zones : [];
  const dots = Array.isArray(members) ? members : [];
  const title = `${shape.name || scope} map with ${dots.length} placed members`;
  return html`<figure class="nm-canvas">
    <svg class="nm-svg" viewBox="0 0 ${SVG_WIDTH} ${height}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="${title}">
      ${coast.map((d) => html`<path class="nm-coast" d="${d}"></path>`)}
      ${zones.map((z) => html`<path class="nm-zone" d="${z.d || ""}"></path>`)}
      ${dots.map((m) => dotSvg(m, aspect))}
    </svg>
  </figure>`;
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
  return html`<li class="nm-row">
    <span class="nm-dot ${meta.cls}" aria-hidden="true"></span><strong>${m.name || "Unnamed member"}</strong>
    <p class="nm-meta">Level ${num(m.level)}; ${m.zone || "zone not measured"}; ${meta.label}; age ${ageText(m.age_seconds, generatedAt)}</p>
  </li>`;
}

function unplacedRow(m, generatedAt) {
  return html`<li class="nm-row">
    <strong>${m.name || "Unnamed member"}</strong>
    <p class="nm-meta">Level ${num(m.level)}; map ${num(m.map_id)}; ${m.zone || "zone not measured"}; ${m.faction || "faction not measured"}; no dot placed; age ${ageText(m.age_seconds, generatedAt)}</p>
  </li>`;
}

function membersList(members, unplaced, generatedAt) {
  if (!members) return html`<p class="nm-note">Members ${notMeasured()}.</p>`;
  if (!members.length) {
    return unplaced && unplaced.length
      ? html`<p class="nm-note">No placed members in this scope.</p>`
      : state("empty", "No fresh members in this read", "The map read answered and reported no fresh members.");
  }
  const shown = members.slice(0, MAX_LIST_ROWS);
  const more = members.length - shown.length;
  return html`<section class="nm-card">
    <h2>Placed members (${members.length})</h2>
    <ul class="nm-list">${shown.map((m) => placedRow(m, generatedAt))}</ul>
    ${more > 0 ? html`<p class="nm-meta">Showing ${shown.length} of ${members.length} (${more} more).</p>` : ""}
  </section>`;
}

function instanceSection(instanced) {
  if (!instanced) return html`<p class="nm-note">Instance members ${notMeasured()}.</p>`;
  if (!instanced.length) return "";
  return html`<details class="nm-card">
    <summary class="nm-toggle">Instance members (${instanced.length})</summary>
    <p class="nm-meta">${instanced.join(", ")}</p>
  </details>`;
}

function otherContinentsSection(others) {
  if (!others) return html`<p class="nm-note">Other continents ${notMeasured()}.</p>`;
  const total = others.reduce((n, c) => n + (Array.isArray(c.members) ? c.members.length : 0), 0);
  if (!others.length) return "";
  return html`<details class="nm-card">
    <summary class="nm-toggle">Other continents (${total})</summary>
    <ul class="nm-list">${others.map((c) => {
      const list = Array.isArray(c.members) ? c.members : [];
      return html`<li class="nm-row">
        <details>
          <summary class="nm-toggle">${c.name || c.id} (${list.length})</summary>
          <p class="nm-meta">${list.length ? list.join(", ") : "No placed members"}</p>
        </details>
      </li>`;
    })}</ul>
  </details>`;
}

function body(payload, shapesRead, scope) {
  const data = payload.data;
  const generatedAt = payload.generated_at;
  const activeScope = data.continent || scope;
  const members = rows(data.members);
  const unplaced = rows(data.unplaced_members);
  const instanced = rows(data.instance_members);
  const others = rows(data.other_continents);
  const clock = html`<p class="nm-meta">Freshest snapshot age: ${ageText(data.freshest_seconds, generatedAt)}.</p>`;
  const picture = members ? continentPicture(shapesRead, activeScope, members) : "";
  const unplacedSection = !unplaced
    ? html`<p class="nm-note">Unplaced members ${notMeasured()}.</p>`
    : unplaced.length
      ? html`<section class="nm-card"><h2>Unplaced members (${unplaced.length})</h2><ul class="nm-list">${unplaced.map((m) => unplacedRow(m, generatedAt))}</ul></section>`
      : "";
  return html`${scopeControls(data, activeScope)}${clock}${picture}${legend()}${membersList(members, unplaced, generatedAt)}${instanceSection(instanced)}${otherContinentsSection(others)}${unplacedSection}`;
}

function summaryFor(wait, payload, scope) {
  if (wait) return "Loading v3 map read...";
  if (!payload) return html`Map positions ${notMeasured()}.`;
  const data = payload.data;
  const members = rows(data.members);
  const unplaced = rows(data.unplaced_members);
  if (!members) return html`Map members ${notMeasured()}.`;
  const active = data.continent || scope;
  const label = (rows(data.continents) || []).find((c) => c.id === active)?.name || ("continent " + active);
  const unplacedCount = unplaced ? unplaced.length : 0;
  return `${members.length} placed on ${label}, ${unplacedCount} unplaced, beside the current Map page.`;
}

export default {
  css: ["views/nextmap.css"],
  once: ["/shapes.json"],
  reads: readsFor,
  every: 10000,
  title: () => "Map preview",
  render(ctx) {
    const scope = scopeOf(ctx.query);
    const read = ctx.get(readsFor(ctx)[0]);
    const wait = pendingRead(read, 3);
    const payload = wait ? null : answer(read);
    const head = pageHead("Map preview", summaryFor(wait, payload, scope));
    if (wait) return html`<div class="nextmap">${head}${wait}</div>`;
    if (!payload) return html`<div class="nextmap">${head}${refused()}</div>`;
    return html`<div class="nextmap">${head}${notices(read, payload)}${body(payload, ctx.get("/shapes.json"), scope)}</div>`;
  },
};
