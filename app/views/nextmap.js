// The Map preview: one continent at a time from /api/v3/map, drawn on the
// continent's own shapes.json picture, beside the current Map page.
//
// Defaults to Eastern Kingdoms ("0"). Continent scope re-reads
// /api/v3/map?continent=<id> with no second live map query. Every placement
// kind has its own dot shape and legend entry, and a dot takes the colour of
// its member's side. The members of the families are drawn last, larger and in
// the accent colour, from the names the header's own read carries. Beside the
// picture stand the count of each side, how many fight, where each family is
// and the busiest zones. The member list is capped at 50 rows with
// "N more" and sits behind a tap, as do instance and other-continent names,
// each with its count shown; unplaced members stay named with no dot. Null
// members say not measured, never an empty world, and ages advance against
// the render clock.

import { html, duration, notMeasured, pageHead, pendingRead, readState, state } from "../ui.js";
import { build } from "../router.js";

const DEFAULT_CONTINENT = "0";
const MAX_LIST_ROWS = 50;
const SVG_WIDTH = 1000;
const TOP_ZONES = 10;
const SIDES = { alliance: "Alliance", horde: "Horde" };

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

const NOW_PATH = "/api/v3/now";

// The families as [{key, names}], from the read the header makes on every page.
function familiesOf(read) {
  const shell = ((read && read.data && read.data.data) || {}).shell || {};
  return (rows(shell.families) || []).filter((f) => f && Array.isArray(f.names) && f.names.length);
}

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

const sideOf = (m) => (Object.hasOwn(SIDES, m.faction) ? m.faction : "none");

// The map data names a zone by its shape's key; its label is what a reader knows.
function zoneNames(shape) {
  const names = new Map();
  for (const z of (shape && Array.isArray(shape.zones) ? shape.zones : [])) {
    if (z && z.name && z.label) names.set(z.name, z.label);
  }
  return (zone) => names.get(zone) || zone || "zone not measured";
}

function shapeOf(shapesRead, scope) {
  const all = shapesRead && shapesRead.data;
  const shape = all && typeof all === "object" ? all[scope] : null;
  return shape && typeof shape === "object" ? shape : null;
}

function zoneLabel(z) {
  if (!z.label || !Number.isFinite(z.cx) || !Number.isFinite(z.cy)) return "";
  return html`<text class="nm-zonename" x="${z.cx}" y="${z.cy}">${z.label}</text>`;
}

function dotSvg(m, aspect, zoneOf, family = false) {
  const meta = PLACEMENT_META[m.placement] || PLACEMENT_META.clamped;
  const x = (Number(m.u) || 0) * SVG_WIDTH;
  const y = (Number(m.v) || 0) * SVG_WIDTH * aspect;
  const label = `${m.name || "Unnamed"} (${zoneOf(m.zone)}, ${meta.label})`;
  if (family && meta.shape === "rect") {
    return html`<rect class="${meta.svg}" data-side="${sideOf(m)}" x="${(x - 12).toFixed(1)}" y="${(y - 12).toFixed(1)}" width="24" height="24" data-family="yes"><title>${label}</title></rect>`;
  }
  if (family) {
    return html`<circle class="${meta.svg}" data-side="${sideOf(m)}" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="12" data-family="yes"><title>${label}</title></circle>`;
  }
  if (meta.shape === "rect") {
    return html`<rect class="${meta.svg}" data-side="${sideOf(m)}" x="${(x - 6).toFixed(1)}" y="${(y - 6).toFixed(1)}" width="12" height="12"><title>${label}</title></rect>`;
  }
  return html`<circle class="${meta.svg}" data-side="${sideOf(m)}" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="6"><title>${label}</title></circle>`;
}

function continentPicture(shape, scope, members, zoneOf, kin) {
  if (!shape) {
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
      ${dots.filter((m) => !kin.has(m.name)).map((m) => dotSvg(m, aspect, zoneOf))}
      ${dots.filter((m) => kin.has(m.name)).map((m) => dotSvg(m, aspect, zoneOf, true))}
      ${zones.map(zoneLabel)}
    </svg>
  </figure>`;
}

function legend(kin) {
  return html`<section class="nm-card" aria-label="Placement legend">
    <div class="nm-head"><h2>Placement legend</h2></div>
    <ul class="nm-legend">
      ${Object.values(PLACEMENT_META).map((m) => html`<li><span class="nm-dot ${m.cls}" aria-hidden="true"></span>${m.label}</li>`)}
      ${kin.size ? html`<li><span class="nm-dot nm-dot--family" aria-hidden="true"></span>Family member</li>` : ""}
    </ul>
  </section>`;
}

function familiesCard(families, members, zoneOf) {
  if (!families.length) return "";
  const placed = new Map(members.map((m) => [m.name, m]));
  return html`<section class="nm-card" aria-label="Families">
    <div class="nm-head"><h2>Families</h2><span class="nm-num">${families.length}</span></div>
    <ul class="nm-zones">${families.map((f) => {
      const here = f.names.filter((name) => placed.has(name));
      return html`<li class="nm-zonerow">
        <span class="nm-zonetop"><strong>${f.key}</strong><span class="nm-num">${here.length} of ${f.names.length} here</span></span>
        ${here.length ? html`<span class="nm-meta">${here.map((name) => name + " in " + zoneOf(placed.get(name).zone)).join(", ")}</span>` : ""}
      </li>`;
    })}</ul>
  </section>`;
}

function tiles(members, freshest) {
  const count = (side) => members.filter((m) => sideOf(m) === side).length;
  const unknown = count("none");
  const fighting = members.some((m) => typeof m.combat === "boolean")
    ? members.filter((m) => m.combat === true).length
    : null;
  return html`<div class="nm-kpis">
    ${Object.entries(SIDES).map(([side, name]) => html`<div class="kpi nm-side" data-side="${side}"><span class="v">${count(side)}</span><span class="k">${name}</span></div>`)}
    <div class="kpi"><span class="v">${num(fighting)}</span><span class="k">Fighting now</span></div>
    <div class="kpi"><span class="v">${freshest}</span><span class="k">Age of this read</span></div>
    ${unknown ? html`<p class="nm-meta">${unknown} with no side measured.</p>` : ""}
  </div>`;
}

function zoneRow(z) {
  const known = z.alliance + z.horde;
  return html`<li class="nm-zonerow">
    <span class="nm-zonetop"><strong>${z.name}</strong><span class="nm-num">${z.total}</span></span>
    ${known ? html`<svg class="nm-split" viewBox="0 0 100 4" preserveAspectRatio="none" aria-hidden="true">
      <rect data-side="alliance" x="0" y="0" width="${(100 * z.alliance / known).toFixed(1)}" height="4"></rect>
      <rect data-side="horde" x="${(100 * z.alliance / known).toFixed(1)}" y="0" width="${(100 * z.horde / known).toFixed(1)}" height="4"></rect>
    </svg>` : ""}
    <span class="nm-meta">${z.alliance} Alliance, ${z.horde} Horde</span>
  </li>`;
}

function busiestZones(members, zoneOf) {
  const byZone = new Map();
  for (const m of members) {
    const name = zoneOf(m.zone);
    const z = byZone.get(name) || { name, total: 0, alliance: 0, horde: 0, none: 0 };
    z.total += 1;
    z[sideOf(m)] += 1;
    byZone.set(name, z);
  }
  const all = [...byZone.values()].sort((a, b) => b.total - a.total || (a.name < b.name ? -1 : 1));
  if (!all.length) return "";
  const rest = all.slice(TOP_ZONES);
  return html`<section class="nm-card" aria-label="Busiest zones">
    <div class="nm-head"><h2>Busiest zones</h2><span class="nm-num">${all.length}</span></div>
    <ol class="nm-zones">${all.slice(0, TOP_ZONES).map(zoneRow)}</ol>
    ${rest.length ? html`<details><summary class="nm-toggle">Show ${rest.length} more</summary><ol class="nm-zones">${rest.map(zoneRow)}</ol></details>` : ""}
  </section>`;
}

function placedRow(m, generatedAt, zoneOf) {
  const meta = PLACEMENT_META[m.placement] || { cls: "nm-dot--clamped", label: "Unknown placement" };
  return html`<li class="nm-row">
    <span class="nm-dot ${meta.cls}" data-side="${sideOf(m)}" aria-hidden="true"></span><strong>${m.name || "Unnamed member"}</strong>
    <p class="nm-meta">Level ${num(m.level)}; ${zoneOf(m.zone)}; ${meta.label}; age ${ageText(m.age_seconds, generatedAt)}</p>
  </li>`;
}

function unplacedRow(m, generatedAt) {
  return html`<li class="nm-row">
    <strong>${m.name || "Unnamed member"}</strong>
    <p class="nm-meta">Level ${num(m.level)}; map ${num(m.map_id)}; ${m.zone || "zone not measured"}; ${m.faction || "faction not measured"}; no dot placed; age ${ageText(m.age_seconds, generatedAt)}</p>
  </li>`;
}

function membersList(members, unplaced, generatedAt, zoneOf) {
  if (!members) return html`<p class="nm-note">Members ${notMeasured()}.</p>`;
  if (!members.length) {
    return unplaced && unplaced.length
      ? html`<p class="nm-note">No placed members in this scope.</p>`
      : state("empty", "No fresh members in this read", "The map read answered and reported no fresh members.");
  }
  const shown = members.slice(0, MAX_LIST_ROWS);
  const more = members.length - shown.length;
  return html`<details class="nm-card">
    <summary class="nm-toggle">Placed members (${members.length})</summary>
    <ul class="nm-list">${shown.map((m) => placedRow(m, generatedAt, zoneOf))}</ul>
    ${more > 0 ? html`<p class="nm-meta">Showing ${shown.length} of ${members.length} (${more} more).</p>` : ""}
  </details>`;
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

function body(payload, shapesRead, scope, families) {
  const data = payload.data;
  const generatedAt = payload.generated_at;
  const activeScope = data.continent || scope;
  const members = rows(data.members);
  const unplaced = rows(data.unplaced_members);
  const instanced = rows(data.instance_members);
  const others = rows(data.other_continents);
  const freshest = ageText(data.freshest_seconds, generatedAt);
  const shape = shapeOf(shapesRead, activeScope);
  const zoneOf = zoneNames(shape);
  const kin = new Set(families.flatMap((f) => f.names));
  const unplacedSection = !unplaced
    ? html`<p class="nm-note">Unplaced members ${notMeasured()}.</p>`
    : unplaced.length
      ? html`<section class="nm-card"><div class="nm-head"><h2>Unplaced members (${unplaced.length})</h2></div><ul class="nm-list">${unplaced.map((m) => unplacedRow(m, generatedAt))}</ul></section>`
      : "";
  const main = members
    ? html`<div class="nm-cols">
        ${continentPicture(shape, activeScope, members, zoneOf, kin)}
        <div class="nm-side-col">${tiles(members, freshest)}${familiesCard(families, members, zoneOf)}${busiestZones(members, zoneOf)}${legend(kin)}</div>
      </div>`
    : html`<p class="nm-meta">Freshest snapshot age: ${freshest}.</p>${legend(kin)}`;
  return html`${scopeControls(data, activeScope)}${main}${membersList(members, unplaced, generatedAt, zoneOf)}${instanceSection(instanced)}${otherContinentsSection(others)}${unplacedSection}`;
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
  once: ["/shapes.json", NOW_PATH],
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
    return html`<div class="nextmap">${head}${notices(read, payload)}${body(payload, ctx.get("/shapes.json"), scope, familiesOf(ctx.get(NOW_PATH)))}</div>`;
  },
};
