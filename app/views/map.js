// The world map: Kalimdor or the Eastern Kingdoms, drawn from shapes.json,
// with both families and their guildmates placed from /api/map. Drag, arrow
// keys, or pan buttons pan; pinch, wheel, or buttons zoom; dots open members.

import { html, raw, plural, state, classVar, notMeasured, pageHead } from "../ui.js";
import * as D from "./now/data.js";
import * as wm from "./now/worldmap.js";
import { stopPicture } from "./_spectate.js";
import { roster as rosterModel, stuckFor } from "../models/roster.js";
import { wall as wallModel } from "../models/wall.js";

const READS = ["/api/map", "/api/wall", "/api/v2/roster"];
const ONCE = ["/shapes.json"];
const PICK = [["kal", "Kalimdor"], ["ek", "Eastern Kingdoms"]];
const SEP = " \u00b7 ";

const pickOf = (ctx) => (ctx.params.continent === "ek" ? "ek" : "kal");

// Roster membership comes from the roster. The wall supplies decoration for
// streamed family members and an observer overlay, which is outside the roster.
function people(roster, gear, wall) {
  const out = new Map();
  const ghosts = roster.ghostNames();
  const stuck = roster.stuckNames();
  if (roster.ready) {
    roster.members.forEach((m) => {
      const cls = classVar(m["class"]);
      out.set(m.name, {
        family: !!m.family,
        color: m.family ? cls : wm.MATE,
        ghost: ghosts.has(m.name),
        stuck: stuck.has(m.name),
        stuckFor: stuckFor(m, roster.checkedAt),
        head: !!m.lead,
        cls,
      });
    });
  } else if (D.ok(gear)) {
    (gear.data.guilds || []).forEach((g) => (g.members || []).forEach((m) => {
      out.set(m.name, { family: false, color: wm.MATE, ghost: false, stuck: false, stuckFor: null, head: false, cls: classVar(m["class"]) });
    }));
  }
  wall.members.forEach((m) => {
    if (!m.family || (roster.ready && !out.has(m.name))) return;
    const prev = out.get(m.name);
    const head = m.role === "father" || m.role === "chief" || m.leader === true || !!prev?.head;
    out.set(m.name, {
      family: true,
      color: m.class_colour || wm.MATE,
      ghost: ghosts.has(m.name),
      stuck: !!prev?.stuck,
      stuckFor: prev?.stuckFor || null,
      head,
      cls: classVar(m["class"]),
    });
  });
  return out;
}

let cachedModel = null;

function model(ctx) {
  const pick = pickOf(ctx);
  const shapes = ctx.get("/shapes.json"), map = ctx.get("/api/map"), wallRead = ctx.get("/api/wall");
  if (!D.ok(shapes) || !D.ok(map)) return null;
  const gear = ctx.get("/api/guildgear"), roster = ctx.get("/api/v2/roster");
  if (
    cachedModel &&
    cachedModel.pick === pick &&
    cachedModel.shapesData === shapes.data &&
    cachedModel.mapData === map.data &&
    cachedModel.wallData === wallRead.data &&
    cachedModel.gearData === gear.data &&
    cachedModel.rosterData === roster.data
  ) {
    return cachedModel.value;
  }
  const wall = wallModel(wallRead);
  const cont = wm.CONTINENT[pick];
  const shape = shapes.data[cont];
  // A shapes file without this continent cannot be drawn on; say so.
  const value = !shape ? { missing: true } : (() => {
    const rosterRead = rosterModel(roster);
    const who = people(rosterRead, gear, wall);
    const dots = wm.dotsFor(shape, cont, map.data.dots, who);
    const mapDots = map.data.dots || [];
    const placed = new Set(mapDots.map((d) => d.name));
    const family = wall.members.filter((m) => m.family && who.has(m.name));
    const drawable = new Set(Object.values(wm.CONTINENT));
    const fallbackByName = new Map();
    for (const continent of drawable) {
      const candidate = shapes.data[continent];
      if (!candidate) continue;
      for (const dot of wm.fallbackDots(candidate, placed, family)) {
        const p = who.get(dot.name);
        if (p) {
          dot.stuck = !!p.stuck;
          dot.stuckFor = p.stuckFor || null;
          dot.ghost = !!p.ghost;
          if (p.ghost) dot.color = wm.GHOST;
        }
        // A zone name found on both maps does not locate the member.
        fallbackByName.set(dot.name, fallbackByName.has(dot.name) ? null : { continent, dot });
      }
    }
    const fallback = [...fallbackByName.values()].filter((entry) => entry?.continent === cont).map((entry) => entry.dot);
    const all = dots.concat(fallback);
    const unread = [...who.keys()].filter((name) => !placed.has(name) && !fallbackByName.get(name));
    const observerNames = new Set(wall.members.filter((m) => m.role === "observer" && !who.has(m.name)).map((m) => m.name));
    const observers = mapDots.filter((d) => d.continent === cont && observerNames.has(d.name)).map((d) => ({ name: d.name, ...wm.place(shape, d) }));
    // The count splits honestly: a fallback dot is a position not read,
    // and a member inside an instance is not standing in the open world.
    const counts = {
      placed: all.filter((d) => !d.fallback && !d.instance).length,
      instanced: all.filter((d) => !d.fallback && d.instance).length,
      unread: all.filter((d) => d.fallback).length,
    };
    // Ours on a continent this map cannot draw (its id is neither of
    // the two drawn ones): named on the page, never silently absent.
    const offMap = mapDots
      .filter((d) => !drawable.has(String(d.continent)) && who.has(d.name))
      .map((d) => ({ name: d.name, continent: String(d.continent) }));
    return { shape, shapes: shapes.data, cont, who, dots: all, map: map.data, wall, counts, offMap,
      unread, observers, rosterReady: rosterRead.ready };
  })();
  cachedModel = {
    pick, shapesData: shapes.data, mapData: map.data,
    wallData: wallRead.data, gearData: gear.data, rosterData: roster.data,
    value,
  };
  return value;
}

// The continents /api/map reports that this page cannot draw, named the
// way a reader names them.
const OFF_CONTINENT = { quelthalas: "Quel'Thalas", azuremyst: "Azuremyst Isles", "530": "Outland" };

function offMapText(offMap) {
  const by = new Map();
  offMap.forEach((d) => {
    if (!by.has(d.continent)) by.set(d.continent, []);
    by.get(d.continent).push(d.name);
  });
  return [...by.entries()]
    .map(([c, names]) => names.join(", ") + " (" + (OFF_CONTINENT[c] || c) + ")")
    .join("; ");
}

// One chip per family: where its head is, how many of them are on this
// continent, and a tap centres the map on them.
function familyChips(m) {
  const here = new Set(m.dots.map((d) => d.name));
  const chips = D.familyKeys().map((f) => {
    const head = m.wall.head(f);
    const mine = (m.wall.families().get(f) || []).filter((x) => here.has(x.name)).length;
    const dot = head && (m.map.dots || []).find((d) => d.name === head.name);
    let where;
    if (!dot) where = "not placed";
    else if (dot.instance) where = "inside " + dot.zone;
    else {
      const there = m.shapes[dot.continent];
      where = !there ? "off these maps" : wm.zoneLabel(there, dot.zone) + (dot.continent === m.cont ? "" : " (" + there.name + ")");
    }
    return html`<button type="button" class="wm-chip" data-fam="${f}"${mine ? "" : raw(" disabled")}>${f}'s family${SEP}${where}${SEP}${mine} here</button>`;
  });
  return html`<div class="wm-chips">${chips}</div>`;
}

// Where cards opened in full, by zone label; a card shows 8 names until
// its show-all is tapped.
const shownZones = new Set();

// Whether the operator opened the attention disclosure above the map, kept
// across periodic redraws.
let warnOpen = false;

function mapSummary(ctx, m) {
  if (!m) {
    const failed = ctx.get("/api/map").error || ctx.get("/shapes.json").error;
    if (failed) return { summary: html`World map positions are ${notMeasured()}: the map read did not answer.`, tone: "bad" };
    return { summary: "Reading world map positions...", tone: "" };
  }
  if (m.missing) {
    return { summary: html`This continent is ${notMeasured()}: shapes.json has no map shape for it.`, tone: "warn" };
  }
  const roster = m.rosterReady ? html`Roster total: ${m.who.size}.` : html`Roster: ${notMeasured()}.`;
  const hasAttention = !m.rosterReady || m.offMap.length > 0 || m.unread.length > 0 || m.map.unplaced > 0;
  return {
    summary: html`
Of ours on this continent: ${m.counts.placed} placed, ${m.counts.instanced} in an instance, ${m.counts.unread} position not read.
${roster}`,
    tone: hasAttention ? "warn" : "ok",
  };
}

function warningBar(m) {
  const tags = [];
  const items = [];
  if (!m.rosterReady) {
    tags.push("roster unavailable");
    items.push("The roster did not answer. Counts cover the members the map knows about.");
  }
  if (m.offMap.length) {
    tags.push(m.offMap.length + " off-map");
    items.push("Not on a map this page draws: " + offMapText(m.offMap) + ".");
  }
  if (m.unread.length) {
    tags.push(plural(m.unread.length, "unread position"));
    items.push("Position not read on either map (" + m.unread.length + "): " + m.unread.join(", ") + ".");
  }
  if (m.map.unplaced > 0) {
    tags.push(m.map.unplaced + " unplaced in world");
    items.push(plural(m.map.unplaced, "character") + " in the world could not be placed on any map.");
  }
  if (!items.length) return "";
  const headline = plural(items.length, "item") + (items.length === 1 ? " needs" : " need") + " attention: " + tags.join(", ");
  return html`<details class="wm-warn" data-map-warn${warnOpen ? raw(" open") : ""}>
<summary><i class="ph ph-caret-right wm-warn-caret" aria-hidden="true"></i><span class="wm-warn-title num">${headline}</span></summary>
<div class="wm-warn-body">
${items.map((text) => html`<p class="wm-warn-item">${text}</p>\n`)}</div>
</details>`;
}

function whereList(m) {
  const byZone = new Map();
  m.dots.forEach((d) => {
    const label = wm.zoneLabel(m.shape, d.zone);
    if (!byZone.has(label)) byZone.set(label, []);
    byZone.get(label).push(d);
  });
  const zones = [...byZone.entries()].sort((a, b) => b[1].length - a[1].length);
  if (!zones.length) return state("empty", "None of ours is on this continent right now.");
  return html`<div class="where">${zones.map(([zone, ds]) => {
    const sorted = ds.sort((a, b) => (Number(!!b.stuck) - Number(!!a.stuck)) || (Number(b.family) - Number(a.family)));
    const open = shownZones.has(zone);
    const shown = open ? sorted : sorted.slice(0, 8);
    return html`<div class="card where-card"><span class="b">${zone}</span><span class="dim small">${ds.length} here</span><span class="where-who">${shown.map((d) => {
      const p = m.who.get(d.name) || {};
      const stuckTag = d.stuck ? html` <span class="where-stuck">${d.stuckFor ? "(stuck " + d.stuckFor + ")" : "(stuck)"}</span>` : "";
      return html`<span class="where-one"><a href="#/m/${encodeURIComponent(d.name)}" style="color:${p.cls || "var(--color-text)"}"${d.family ? raw(' class="b"') : ""}>${d.name}${stuckTag}${d.ghost ? " (ghost)" : ""}${d.fallback ? " (zone centre, position not read)" : ""}</a></span>`;
    })}</span>${!open && sorted.length > 8 ? html`<button type="button" class="btn btn-secondary where-more" data-showall="${zone}">Show all ${sorted.length}</button>` : ""}</div>`;
  })}</div>`;
}

export default {
  css: ["views/now.css", "views/map.css"],
  reads: (ctx) => (ctx && ctx.get("/api/v2/roster").error ? READS.concat("/api/guildgear") : READS),
  once: ONCE,
  every: 15000,
  title: () => "World map",
  render(ctx) {
    const pick = pickOf(ctx);
    const m = model(ctx);
    const seg = html`<nav class="seg" aria-label="Continent">${PICK.map(([k, label]) => html`<a href="#/now/map?c=${k}"${k === pick ? raw(' aria-current="page"') : ""}>${label}</a>`)}</nav>`;
    const { summary, tone } = mapSummary(ctx, m);
    const head = pageHead({
      title: "World map",
      back: { href: "#/now", label: "Now" },
      actions: seg,
      summary,
      tone,
    });
    if (!m) {
      const failed = ctx.get("/api/map").error || ctx.get("/shapes.json").error;
      return html`${head}${failed ? state("error", "The world did not answer", "Positions come from /api/map, which did not answer, so no dot is drawn.") : html`<div class="wm"><div class="wm-wait">Unrolling the map...</div></div>`}`;
    }
    if (m.missing) return html`${head}${state("unmeasured", "This continent is not drawn", "shapes.json has no shape for it, so no position can be placed on it.")}`;
    return html`${head}
${warningBar(m)}
${familyChips(m)}
<div class="wm" data-map-box="full"></div>
<p class="dim small wm-hint">Drag, use the arrow keys, or use the pan buttons to pan. Pinch or use the buttons to zoom. Select a dot for the member, a cluster to zoom in, or a zone to see who is in it.</p>
${whereList(m)}`;
  },
  after(main, ctx) {
    stopPicture();
    const m = model(ctx);
    if (!m || m.missing) return;
    main.querySelectorAll("[data-map-warn]").forEach((el) => el.addEventListener("toggle", () => {
      warnOpen = !!el.open;
    }));
    main.querySelectorAll("[data-showall]").forEach((b) => b.addEventListener("click", () => {
      shownZones.add(b.getAttribute("data-showall"));
      window.dispatchEvent(new Event("overseer:redraw"));
    }));
    const box = main.querySelector('[data-map-box="full"]');
    if (!box) return;
    const counts = new Map();
    m.dots.forEach((d) => {
      let list = counts.get(d.zone);
      if (!list) {
        list = [];
        counts.set(d.zone, list);
      }
      list.push(d);
    });
    const whoText = (list) => list
      .slice()
      .sort((a, b) => Number(!!b.stuck) - Number(!!a.stuck))
      .map((d) => d.name + (d.stuck ? (d.stuckFor ? " (stuck " + d.stuckFor + ")" : " (stuck)") : ""))
      .join(", ");
    const summary = "Of ours here: " + m.counts.placed + " placed, " + m.counts.instanced + " in an instance, " + m.counts.unread + " position not read";
    const key = "full-" + m.cont;
    const paint = () => wm.draw(box, {
      key, shape: m.shape, dots: m.dots, observers: m.observers, compact: false, focus: null, summary,
      whoIn: (zone) => wm.zoneLabel(m.shape, zone) + (counts.get(zone) ? ": " + whoText(counts.get(zone)) : ""),
    });
    main.querySelectorAll("[data-fam]").forEach((b) => b.addEventListener("click", () => {
      const names = new Set((m.wall.families().get(b.getAttribute("data-fam")) || []).map((x) => x.name));
      const pts = m.dots.filter((d) => names.has(d.name));
      const vb = pts.length && wm.around(m.shape, pts, false);
      if (!vb) return;
      wm.setView(key, m.shape, vb);
      paint();
    }));
    paint();
  },
};
