// Now: the realm in one line, what needs the operator, then each family as
// one unit (its status card, its live picture and where it is on the map),
// then (folded on phone) runs, attention, campaigns and the last roll, and
// at the foot each guild's dungeon ladder. Read-only: the live tiles watch
// broadcasts that are already running and start nothing.

import { html, raw, ago, duration, plural, notMeasured, pageHead, state, skeletons, STATUS, readState } from "../ui.js";
import * as D from "./now/data.js";
import { buildSummary, summaryTone } from "./now/summary.js";
import { fromClock } from "../models/time.js";
import { roster as rosterModel, stuckFor } from "../models/roster.js";
import { guildRuns } from "../models/guildruns.js";
import { wall as wallModel, headOf } from "../models/wall.js";
import * as streams from "./now/streams.js";
import { openPanel, pressed } from "./now/panel.js";
import * as wm from "./now/worldmap.js";
import { firstFamily, firstGuild, guilds as allGuilds } from "../families.js";
import { announce, CSS as ACH_CSS } from "./_achievements.js";
import { reportSection } from "./now/report.js";
import * as stage from "./now/stage.js";
import { pickStaged, connectPlan } from "./now/stagechoice.js";
import { swapKeeping } from "./now/keepslots.js";
import { savedStage, saveStage } from "../store.js";
import { stage as watchStage, bind as bindWatch, CSS as WATCH_CSS, READ as WATCH_READ, OPERATOR as WATCH_OPERATOR } from "./_spectate.js";
import { section as liveSection, READ as LIVE_READ } from "./now/live.js";

const READS = ["/api/eye", "/api/v2/roll", "/api/wall", "/api/guildruns", "/api/v2/stuck", "/api/v2/roster", "/api/map", "/shapes.json", "/api/v2/achievements", LIVE_READ, WATCH_READ, WATCH_OPERATOR];
// The realm strip's two reads are the cheap ones, so they are asked for every
// 5s while the rest keep 15s. Measured on the dev realm: /api/eye runs 9 SQL
// statements in about 1KB, /api/v2/roll 5 in under 0.5KB, against 16 to 18
// for the wall, the roster, stuck and each agenda. /api/map is cheap to build
// (3 statements) but about 170KB a read, so it stays at 15s for a phone's sake.
const QUICK = { reads: ["/api/eye", "/api/v2/roll"], every: 5000 };
let foldOpen = null; // null: the default (open on desktop, closed on phone)

// ---- status chips -----------------------------------------------------------
// `n` is the count the chip says (0 draws it quiet: nothing needs the
// operator there), or null when it is not measured.
function chip(kind, label, href, n) {
  const s = STATUS[kind];
  const quiet = n === 0;
  return html`<a class="nchip" href="${href}" data-tone="${kind}"${quiet ? html` data-quiet=""` : ""}><i class="${s[1]}" style="${quiet ? "" : "color:" + s[2]}" aria-hidden="true"></i>${label}</a>`;
}

function stalledChip(agendas) {
  if (!agendas.every(D.ok)) return chip("stalled", "Stalled families not measured", "#/now/family/" + firstFamily(), null);
  const stalled = agendas.filter((a) => a.data.stalled);
  const href = "#/now/family/" + (stalled.length ? String(stalled[0].data.family).toLowerCase() : firstFamily());
  return chip("stalled", plural(stalled.length, "family", "families") + " stalled", href, stalled.length);
}

function stuckChip(st) {
  if (!st) return chip("stuck", "Stuck not measured", "#/members?stuck=1", null);
  return chip("stuck", st.list.length + " stuck", "#/members?stuck=1", st.list.length);
}

function ghostChip(gh) {
  return chip("ghost", gh ? plural(gh.length, "ghost") : "Ghosts not measured", "#/members?ghost=1", gh ? gh.length : null);
}

// What needs the operator, read once per draw: shared by the summary and
// the status chips under the page head.
function needs(ctx) {
  return {
    stuck: D.stuck(ctx.get("/api/v2/stuck")),
    ghosts: rosterModel(ctx.get("/api/v2/roster")).ghosts(),
  };
}

function chips(ctx, agendas, need, gr, runs) {
  const runsHref = "#/guilds/" + firstGuild() + "/runs";
  const fresh = gr.newSince(fromClock(ctx.previousVisit));
  const list = [
    stalledChip(agendas),
    stuckChip(need.stuck),
    ghostChip(need.ghosts),
    runs ? chip("inside", plural(runs.length, "run") + " inside", runs.length ? "#/runs/" + runs[0].id : runsHref, runs.length)
      : chip("inside", "Runs inside not measured", runsHref, null),
  ];
  if (fresh) list.push(chip("new", plural(fresh, "run") + " new since your last visit", runsHref, fresh));
  return html`<div class="nchips" role="group" aria-label="What needs you">${list}</div>`;
}

// ---- the realm, one line in the page head ------------------------------------------
function realmLine(ctx) {
  const eye = ctx.get("/api/eye");
  const roll = ctx.get("/api/v2/roll");
  const tier = D.ok(eye) ? (eye.data.tiers || []).find((t) => t.tier === "REALM") : null;
  const inWorld = D.ok(eye) ? (eye.data.strip || []).find((s) => s.label === "IN WORLD") : null;
  const up = tier ? tier.state === "ON" : null;
  const ws = tier
    ? html`<span class="rv${up ? "" : " bad"}"><span class="rdot" style="background:${up ? "var(--ok)" : "var(--bad)"}" aria-hidden="true"></span>${up ? "Up" : "Not answering"}</span>`
    : html`<span class="rv">${notMeasured()}</span>`;
  const cell = (k, v, cls) => html`<span class="${"rcell" + (cls ? " " + cls : "")}"><span class="rk">${k}</span>${v}</span>`;
  const r = D.ok(roll) ? roll.data : {};
  return html`<a class="realm" href="#/now/server" title="The server's tiers">
${cell("Worldserver", ws)}
${cell("Online", html`<span class="rv num">${inWorld ? inWorld.value : notMeasured()}</span>`)}
${cell("Uptime", html`<span class="rv num">${r.uptime_seconds === undefined || r.uptime_seconds === null ? notMeasured() : duration(r.uptime_seconds)}</span>`)}
${cell("Build", html`<span class="rv num">${r.build || notMeasured()}</span>`, "rcell-build")}
</a>`;
}

// ---- family agendas -------------------------------------------------------------
function agendaCard(fam, read) {
  const href = "#/now/family/" + fam.toLowerCase();
  if (!D.ok(read)) {
    const body = readState(read) === "loading" ? skeletons(1) : state("unmeasured", fam + "'s family: agenda not measured", "The agenda read did not answer.");
    return html`<div class="agenda-wait">${body}</div>`;
  }
  const a = read.data;
  const detail = D.detailLines(a);
  const moved = a.moved_seconds === null || a.moved_seconds === undefined ? "not measured" : ago(a.moved_seconds);
  return html`<a class="agenda${a.stalled ? " is-stalled" : ""}" href="${href}">
<span class="agenda-label"><span class="agenda-fam">${fam}'s family</span>${a.stalled ? html`<span class="tag tag-warn agenda-tag">STALLED</span>` : ""}</span>
<span class="agenda-head">${a.headline || "No headline reported"}</span>
${a.queue && a.queue.line ? html`<span class="agenda-line">${a.queue.line}</span>` : ""}
${detail.length ? html`<span class="agenda-line">${detail.join(" ")}</span>` : ""}
<span class="agenda-foot">${a.stalled ? html`<span class="warn">${D.stallText(a)}</span>` : ""}<span class="muted">last moved ${moved}</span></span>
</a>`;
}

// ---- the families: status, live picture and map, one unit each -------------------
function heads(ctx) {
  return wallModel(ctx.get("/api/wall")).heads(D.familyKeys());
}

function familyLive(fam, w, wall) {
  if (!w.ready) {
    return readState(wall) === "loading" ? html`<div class="st-wait skeleton" role="status" aria-busy="true" aria-label="Loading"></div>` : state("error", "The stream did not answer", "The wall read failed, so no tile can be drawn.");
  }
  const m = w.head(fam);
  return m ? streams.tileHtml(m, w.tile(m.name)) : state("unmeasured", fam + "'s family is not on the wall", "No member of this family has a stream tile.");
}

function miniMap(fam) {
  return html`<a class="minimap" data-minimap="${fam}" href="#/now/map"><span class="minimap-l">Where ${fam}'s family is</span><div class="wm wm-compact" data-map-box="${fam}"><div class="wm-wait">Unrolling the map...</div></div></a>`;
}

// Party and raid chat read aloud over the heard stream, in each speaker's voice.
const ALOUD_ICON = { true: "ph-fill ph-chat-circle-text", false: "ph ph-chat-circle" };
const ALOUD_WORD = { true: "Reading chat aloud", false: "Read chat aloud" };

function readAloudButton(on) {
  return html`<button type="button" class="st-hear" data-read-aloud data-focus="read-chat-aloud" aria-pressed="${String(on)}"><i class="${ALOUD_ICON[on]}" aria-hidden="true"></i><span>${ALOUD_WORD[on]}</span></button>`;
}

function showReadAloud(b, on) {
  b.setAttribute("aria-pressed", String(on));
  b.querySelector("i").className = ALOUD_ICON[on];
  b.querySelector("span").textContent = ALOUD_WORD[on];
}

// Global pause toggle for every live stream tile on Now.
const PAUSE_ALL_ICON = { true: "ph-fill ph-play-circle", false: "ph-fill ph-pause-circle" };
const PAUSE_ALL_WORD = { true: "Resume all streams", false: "Pause all streams" };

function pauseAllButton(on) {
  return html`<button type="button" class="st-hear" data-pause-all data-focus="pause-all-streams" aria-pressed="${String(on)}"><i class="${PAUSE_ALL_ICON[on]}" aria-hidden="true"></i><span>${PAUSE_ALL_WORD[on]}</span></button>`;
}

function showPauseAll(b, on) {
  b.setAttribute("aria-pressed", String(on));
  const icon = b.querySelector("i");
  if (icon) icon.className = PAUSE_ALL_ICON[on];
  const word = b.querySelector("span");
  if (word) word.textContent = PAUSE_ALL_WORD[on];
}

// The families that have a head on the wall, with the stream each plays:
// [{fam, name, url}] ("" url: not streamed). Empty until the wall is read.
function stageOptions(ctx) {
  const w = wallModel(ctx.get("/api/wall"));
  if (!w.ready) return [];
  return D.familyKeys().map((fam) => {
    const m = w.head(fam);
    if (!m) return null;
    const t = w.tile(m.name);
    return { fam, name: m.name, url: (t && t.playable !== false && t.url) || m.broadcast_url || "", client: m.client || null };
  }).filter(Boolean);
}

// A phone's family unit: no video slot (the picture is on the stage), the
// name and Doing line, Hear for the staged family only, then the agenda card,
// the frame buttons and the map.
function narrowFam(f, i, agendas, w, staged, wallLoading) {
  const m = w.ready ? w.head(f) : null;
  const t = m ? w.tile(m.name) : null;
  const on = f === staged;
  const wait = !w.ready && wallLoading;
  const top = m ? streams.captionTop(m, t, on) : (wait ? html`<div class="st-cap st-cap-top st-cap-wait skeleton" aria-hidden="true"></div>` : "");
  const acts = m ? streams.captionActs(m) : (wait ? html`<div class="st-cap st-cap-acts st-acts-wait skeleton" aria-hidden="true"></div>` : "");
  return html`<div class="fam" data-family="${f}"${on ? raw(" data-staged") : ""}>${top}${agendaCard(f, agendas[i])}${acts}${miniMap(f)}</div>`;
}

function narrowFamilies(ctx, agendas, aloud, pauseAll) {
  const wall = ctx.get("/api/wall");
  const w = wallModel(wall);
  const keys = D.familyKeys();
  const saved = savedStage();
  const staged = pickStaged(stageOptions(ctx), saved) || (keys.includes(saved) ? saved : keys[0]);
  const order = keys.map((f, i) => i).sort((a, b) => (keys[b] === staged) - (keys[a] === staged) || a - b);
  const wallLoading = readState(wall) === "loading";
  const units = order.map((i) => narrowFam(keys[i], i, agendas, w, staged, wallLoading));
  const row = html`<div class="sec-row"><h2 class="kicker" id="fams-title">Families, live</h2>${aloud}${pauseAll}</div>`;
  return html`<section class="fams" aria-labelledby="fams-title"><div class="families" data-wall="stacked">${units[0] || ""}${row}${units.slice(1)}</div></section>`;
}

// The featured family's player when it has no head on the wall: a designed
// offline block at 16:9, saying the same words the wall state says.
function offlineFeatured(fam) {
  return html`<div class="st st-offline"><div class="st-slot-off"><i class="ph ph-video-camera-slash" aria-hidden="true"></i><span class="st-off-t">Not streaming</span><span class="st-off-b">${fam}'s family is not on the wall. No member of this family has a stream tile.</span></div></div>`;
}

function featuredLive(fam, w, wall) {
  if (!w.ready) return familyLive(fam, w, wall);
  const m = w.head(fam);
  return m ? streams.tileHtml(m, w.tile(m.name)) : offlineFeatured(fam);
}

function featuredFam(fam, i, agendas, w, wall) {
  return html`<div class="fam fam-featured" data-family="${fam}">${featuredLive(fam, w, wall)}<div class="fam-under">${agendaCard(fam, agendas[i])}${miniMap(fam)}</div></div>`;
}

// One semantic rail card per family not on the player. The thumbnail is a
// sibling of `.rail-meta` (so stream controls never nest inside a button), and
// the dedicated `.rail-stage-btn` in the header stretches its hit area over
// `.rail-meta` while exposing every status line to assistive technology.
function railCard(fam, i, agendas, w, wall) {
  const m = w.ready ? w.head(fam) : null;
  // A wall still loading has not said whether this family has a head, so
  // its thumb waits rather than claiming the family is not streaming.
  const thumb = m
    ? html`<div class="st-slot" data-stream="${m.name}"></div>`
    : !w.ready && readState(wall) === "loading"
      ? html`<div class="st-slot skeleton" aria-hidden="true"></div>`
      : html`<span class="rail-off"><i class="ph ph-video-camera-slash" aria-hidden="true"></i>Not streaming</span>`;
  const stageBtn = html`<button type="button" class="rail-stage-btn" data-stage-fam="${fam}" data-focus="${"stage-fam-" + fam}" aria-label="Put ${fam}'s family on the main player">Watch on main player</button>`;
  const read = agendas[i];
  let meta;
  if (!D.ok(read)) {
    const body = readState(read) === "loading" ? skeletons(1) : state("unmeasured", fam + "'s family: agenda not measured", "The agenda read did not answer.");
    meta = html`<div class="rail-top"><span class="rail-fam">${fam}'s family</span>${stageBtn}</div>${body}`;
  } else {
    const a = read.data;
    const detail = D.detailLines(a);
    const moved = a.moved_seconds === null || a.moved_seconds === undefined ? "not measured" : ago(a.moved_seconds);
    meta = html`<div class="rail-top"><span class="rail-fam">${fam}'s family</span>${a.stalled ? html`<span class="tag tag-warn">STALLED</span>` : ""}${stageBtn}</div><span class="rail-head">${a.headline || "No headline reported"}</span>${a.queue && a.queue.line ? html`<span class="rail-line">${a.queue.line}</span>` : ""}${detail.length ? html`<span class="rail-line">${detail.join(" ")}</span>` : ""}${a.stalled ? html`<span class="rail-stall warn">${D.stallText(a)}</span>` : ""}<span class="rail-foot">last moved ${moved}</span>`;
  }
  const stalledCls = D.ok(read) && read.data.stalled ? " is-stalled" : "";
  return html`<article class="fam fam-rail-card${stalledCls}" data-family="${fam}"><div class="rail-thumb">${thumb}</div><div class="rail-meta">${meta}</div></article>`;
}

function familiesSection(ctx, agendas) {
  const wall = ctx.get("/api/wall");
  const w = wallModel(wall);
  const hs = heads(ctx);
  const aloud = streams.canReadAloud() ? readAloudButton(streams.readingAloud()) : "";
  const pauseAll = pauseAllButton(streams.isAllPaused());
  if (stage.isNarrow()) return narrowFamilies(ctx, agendas, aloud, pauseAll);
  const keys = D.familyKeys();
  const saved = savedStage();
  const featured = pickStaged(stageOptions(ctx), saved) || (keys.includes(saved) ? saved : keys[0]);
  const streamed = hs ? hs.filter((m) => (w.tile(m.name) || {}).url || m.broadcast_url).length : null;
  const rail = keys.map((f, i) => (f === featured ? null : railCard(f, i, agendas, w, wall))).filter(Boolean);
  return html`<section class="fams" aria-labelledby="fams-title"><div class="sec-row"><h2 class="kicker" id="fams-title">Families, live</h2><span class="dim small">${streamed === null ? "" : streamed + " of " + hs.length + " streamed"}</span>${aloud}${pauseAll}</div>
<div class="families" data-wall="player">${featured ? featuredFam(featured, keys.indexOf(featured), agendas, w, wall) : ""}<div class="fam-rail">${rail}</div></div>
</section>`;
}

// ---- mini maps ---------------------------------------------------------------------
function drawMiniMaps(main, ctx) {
  const shapes = ctx.get("/shapes.json"), map = ctx.get("/api/map"), wall = ctx.get("/api/wall");
  if (!D.ok(shapes) || !D.ok(map) || !D.ok(wall)) {
    if ((shapes.error || map.error || wall.error)) main.querySelectorAll("[data-map-box] .wm-wait").forEach((n) => { n.textContent = "Positions not measured: the map read did not answer."; });
    return;
  }
  const fams = wallModel(wall).families();
  const roster = rosterModel(ctx.get("/api/v2/roster"));
  D.familyKeys().forEach((f) => {
    const box = main.querySelector('[data-map-box="' + f + '"]');
    const link = main.querySelector('[data-minimap="' + f + '"]');
    if (box) drawFamilyMap(box, link, f, fams.get(f) || [], map.data, shapes.data, roster);
  });
}

function drawFamilyMap(box, link, fam, members, map, shapes, roster) {
  const names = new Map(members.map((m) => [m.name, m]));
  const mine = (map.dots || []).filter((d) => names.has(d.name));
  const head = headOf(members, fam);
  const at = mine.find((d) => head && d.name === head.name) || mine[0];
  if (!at || !shapes[at.continent]) {
    box.innerHTML = html`<div class="wm-wait">${fam}'s family is not on a continent map right now${mine.length ? "" : " (no position read)"}.</div>`.s;
    return;
  }
  const shape = shapes[at.continent];
  const ghostNames = roster.ghostNames();
  const stuckNames = roster.stuckNames();
  const people = new Map(members.map((m) => {
    const rm = roster.member(m.name);
    return [m.name, {
      family: true,
      color: m.class_colour,
      ghost: ghostNames.has(m.name),
      stuck: stuckNames.has(m.name),
      stuckFor: stuckFor(rm, roster.checkedAt),
      head: m.leader,
    }];
  }));
  const dots = wm.dotsFor(shape, at.continent, mine, people);
  const c = at.continent === "1" ? "kal" : at.continent === "0" ? "ek" : "";
  if (link) link.setAttribute("href", "#/now/map" + (c ? "?c=" + c : ""));
  const zone = wm.zoneLabel(shape, at.zone);
  const stuckCount = members.filter((m) => stuckNames.has(m.name)).length;
  const summary = dots.length + " of " + members.length + " here; " + (head ? head.name : fam) + " in " + zone + (stuckCount ? "; " + stuckCount + " stuck" : "");
  wm.draw(box, { key: "mini-" + fam, shape, dots, compact: true, focus: wm.around(shape, dots, true), summary });
}

// ---- the fold (detail only: compact campaigns, last roll as one line) -------
function campaigns(agendas) {
  const keys = D.familyKeys();
  const active = [];
  const idle = [];
  const unmeasured = [];
  keys.forEach((f, i) => {
    const read = agendas[i];
    if (!D.ok(read)) { unmeasured.push(f); return; }
    const c = D.campaign(read.data);
    if (!c) { idle.push(f); return; }
    active.push(html`<div class="crow"><div class="crow-top"><span class="b">${f}'s family: ${c.name}</span><span class="dim small nowrap">${c.step ? c.step : html`Progress ${notMeasured()}`}</span></div><span class="muted">Next: ${c.next || "nothing queued after it"}</span></div>`);
  });
  if (!active.length) {
    const text = unmeasured.length === keys.length
      ? html`Campaigns ${notMeasured()}`
      : unmeasured.length
        ? "No campaigns queued (" + plural(unmeasured.length, "family", "families") + " not measured)."
        : "No campaigns queued.";
    return html`<h2 class="kicker">Campaigns</h2><div class="card rows"><div class="crow"><span class="muted">${text}</span></div></div>`;
  }
  const rest = [];
  if (idle.length) rest.push(idle.join(", ") + ": no campaign queued");
  if (unmeasured.length) rest.push(unmeasured.join(", ") + ": not measured");
  const rows = rest.length
    ? active.concat(html`<div class="crow"><span class="muted">${rest.join("; ")}.</span></div>`)
    : active;
  return html`<h2 class="kicker">Campaigns</h2><div class="card rows">${rows}</div>`;
}

function lastRoll(ctx) {
  const read = ctx.get("/api/v2/roll");
  let card;
  if (!D.ok(read)) {
    card = readState(read) === "loading" ? skeletons(1) : state("unmeasured", "Last roll not measured", "The roll read did not answer.");
  } else {
    const r = read.data;
    const when = r.when_seconds === null || r.when_seconds === undefined ? notMeasured() : ago(r.when_seconds);
    card = html`<div class="card roll-line"><span class="b num">${r.build || notMeasured()}</span><span class="muted small">Running since ${when}${r.channel ? " | " + r.channel : ""}</span></div>`;
  }
  return html`<div class="fold-col"><h2 class="kicker">Last roll</h2>${card}<div class="fold-btns"><a href="#/now/map" class="btn btn-secondary"><i class="ph ph-map-trifold" aria-hidden="true"></i>World map</a><a href="#/now/server" class="btn btn-secondary"><i class="ph ph-gauge" aria-hidden="true"></i>Server</a></div></div>`;
}

function fold(ctx, agendas) {
  const open = foldOpen === null ? !ctx.isPhone : foldOpen;
  return html`<details class="nfold"${open ? raw(" open") : ""}><summary><i class="ph ph-caret-down" aria-hidden="true"></i>Campaigns and last roll</summary>
<div class="fold-grid"><div class="fold-col">${campaigns(agendas)}</div>${lastRoll(ctx)}</div>
</details>`;
}

// Cheap object-identity stamps for after()'s inputs so 5s quick polls do not
// JSON.stringify ~170KB of map dots, wall members, or achievements on every tick.
const refIds = new WeakMap();
const rosterStamps = new WeakMap();
let nextRefId = 1;

function refId(value) {
  if (!value || typeof value !== "object") return value ?? null;
  let id = refIds.get(value);
  if (id === undefined) {
    id = nextRefId++;
    refIds.set(value, id);
  }
  return id;
}

function rosterStamp(rosterRead) {
  const data = rosterRead && rosterRead.data;
  if (!data || typeof data !== "object") return "";
  let cached = rosterStamps.get(data);
  if (cached === undefined) {
    const r = rosterModel(rosterRead);
    const ghosts = [...r.ghostNames()].join(",");
    const stuck = (r.stuck() || []).map((m) => m.name + ":" + (stuckFor(m, r.checkedAt) || "")).join(",");
    cached = ghosts + "|" + stuck;
    rosterStamps.set(data, cached);
  }
  return cached;
}

export default {
  // The tile panels draw the profile's and the guild bank's frames, in their styles.
  css: ["views/now.css", "views/members.css", "views/economy.css", ACH_CSS, WATCH_CSS],
  reads: () => READS.concat(D.familyKeys().map(D.agendaPath), allGuilds().map((g) => "/api/v2/guild?guild=" + g.slug), allGuilds().map((g) => "/api/v2/series?guild=" + g.slug)),
  every: 30000,
  quick: QUICK,
  title: () => "Now",
  render(ctx) {
    const agendas = D.familyKeys().map((f) => ctx.get(D.agendaPath(f)));
    const need = needs(ctx);
    const runsRead = ctx.get("/api/guildruns");
    const gr = guildRuns(runsRead);
    const runs = gr.insideNow();
    const eye = ctx.get("/api/eye");
    const summary = buildSummary({ eye, agendas, need, runs, roster: ctx.get("/api/v2/roster") });
    const tone = summaryTone({ eye, agendas, need });
    const head = html`${pageHead({ title: "Now", summary, tone, extra: realmLine(ctx), cls: "now-head" })}
${chips(ctx, agendas, need, gr, runs)}`;
    const fams = familiesSection(ctx, agendas);
    const liveRead = ctx.get(LIVE_READ);
    const spRead = ctx.get(WATCH_READ);
    const opRead = ctx.get(WATCH_OPERATOR);
    const watcher = html`<section class="watcher-sec" aria-label="Watcher"><div class="sec-row"><h2 class="kicker">Watcher</h2></div>${watchStage(spRead, (runsRead.data || {}).active || [], opRead, true, liveRead)}</section>`;
    const live = liveSection(liveRead, spRead, opRead, runsRead);
    const rest = html`${watcher}${live}${fold(ctx, agendas)}
${reportSection(ctx, allGuilds())}`;
    return html`${head}${fams}${rest}`;
  },
  // What the markup does not say but after() draws from: the map's dots, who
  // is a ghost, the achievements, and whether a stream is due a retry. A
  // redraw whose markup and stamp both match the last one is skipped.
  stamp(ctx) {
    const map = ctx.get("/api/map");
    const wall = ctx.get("/api/wall");
    const shapes = ctx.get("/shapes.json");
    const achievements = ctx.get("/api/v2/achievements");
    return JSON.stringify([
      stage.isNarrow(), savedStage(), streams.retryDue(),
      // The mini maps draw from the shapes, which can arrive after the markup.
      refId(shapes && shapes.data),
      refId(map && map.data && map.data.dots),
      refId(wall && wall.data && wall.data.members),
      rosterStamp(ctx.get("/api/v2/roster")),
      refId(achievements && achievements.data),
    ]);
  },
  // The wall's slots stay in the page, so a redraw does not take a playing
  // picture out of the document and put it back (keepslots.js). A phone's
  // body has no slot: its picture is on the stage.
  swap(main, body) {
    return swapKeeping(main, body);
  },
  after(main, ctx) {
    // A phone connects the staged stream only; the wall connects every head.
    const options = stageOptions(ctx);
    const narrow = stage.isNarrow();
    const staged = pickStaged(options, savedStage());
    const plan = connectPlan(options, staged, narrow);
    plan.connect.forEach((c) => streams.connect(c.name, c.url));
    plan.release.forEach((name) => streams.disconnect(name));
    // A live picture of a head whose client is out of the world says so.
    options.forEach((o) => streams.setClient(o.name, o.client));
    // A head that left the wall has no slot to play in: its picture is let go.
    // Only a wall that answered says who left; a failed read says nothing.
    if (wallModel(ctx.get("/api/wall")).ready) streams.keepOnly(options.map((o) => o.name));
    stage.sync(options, staged, narrow);
    streams.mount(main);
    streams.bind(main, openPanel);
    bindWatch(main);
    pressed();
    main.querySelectorAll("button[data-read-aloud]").forEach((b) => b.addEventListener("click", () => {
      showReadAloud(b, streams.toggleReadAloud());
    }));
    main.querySelectorAll("button[data-pause-all]").forEach((b) => b.addEventListener("click", () => {
      showPauseAll(b, streams.togglePauseAll());
    }));
    drawMiniMaps(main, ctx);
    // A new achievement since the last visit: a brief toast, once per device.
    announce(ctx.get("/api/v2/achievements"), ctx.previousVisit);
    main.querySelectorAll("button[data-stage-fam]").forEach((b) => b.addEventListener("click", () => {
      saveStage(b.getAttribute("data-stage-fam"));
      window.dispatchEvent(new Event("overseer:redraw"));
    }));
    const det = main.querySelector(".nfold");
    if (det) det.addEventListener("toggle", () => { foldOpen = det.open; });
  },
};

