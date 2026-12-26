// Now: the realm in one line, what needs the operator, then the families
// (the featured family's player, info bar, agenda and map, with the other
// families on a rail), the watcher line, the live runs and each guild's
// progress toward the raid. The page's one primary read is /api/v3/now;
// the wall still carries the stream tiles and the map the positions, and
// each family's agenda card still reads its own agenda. Read-only: the
// live tiles watch broadcasts that are already running and start nothing.

import { html, raw, ago, plural, notMeasured, pageHead, state, skeletons, readState, classVar, memberHref, duration } from "../ui.js";
import * as D from "./now/data.js";
import { buildSummary, summaryTone } from "./now/summary.js";
import { ageOf } from "../models/time.js";
import { wall as wallModel, headOf } from "../models/wall.js";
import * as streams from "./now/streams.js";
import { openPanel, pressed } from "./now/panel.js";
import * as wm from "./now/worldmap.js";
import { firstFamily, firstGuild } from "../families.js";
import * as stage from "./now/stage.js";
import { pickStaged, connectPlan } from "./now/stagechoice.js";
import { swapKeeping } from "./now/keepslots.js";
import { savedStage, saveStage, savedTheater, saveTheater } from "../store.js";
import { section as liveSection } from "./now/live.js";

export const NOW_READ = "/api/v3/now";
const READS = [NOW_READ, "/api/wall", "/api/map"];
const ONCE = ["/shapes.json"];
// The v3 payload is the cheap read (one composed answer), so it is asked
// for every 5s while the wall and the map keep the view's 30s cadence.
const QUICK = { reads: [NOW_READ], every: 5000 };

function model(ctx) {
  return D.nowModel(ctx.get(NOW_READ));
}

// ---- status chips -----------------------------------------------------------
// `n` is the count the chip says (0 draws it quiet: nothing needs the
// operator there), or null when it is not measured.
function chip(kind, label, href, n) {
  const quiet = n === 0;
  return html`<a class="nchip" href="${href}" data-tone="${kind}"${quiet ? html` data-quiet=""` : ""}>${kind === "stalled" && n ? html`<span class="nchip-dot" aria-hidden="true"></span>` : ""}${label}</a>`;
}

function chips(m, c) {
  const runsHref = "#/guilds/" + firstGuild() + "/runs";
  if (!m) {
    return html`<div class="nchips" role="group" aria-label="What needs you">${[
      chip("stalled", "Stalled families not measured", "#/now/family/" + firstFamily(), null),
      chip("stuck", "Stuck not measured", "#/members?stuck=1", null),
      chip("ghost", "Ghosts not measured", "#/members?ghost=1", null),
      chip("inside", "Runs inside not measured", runsHref, null),
    ]}</div>`;
  }
  const stalledFam = m.families.find((f) => f && f.stalled);
  const live = (m.runs || []).find((r) => r && r.live);
  const list = [
    c.stalled === null
      ? chip("stalled", "Stalled families not measured", "#/now/family/" + firstFamily(), null)
      : chip("stalled", "Families stalled " + c.stalled, "#/now/family/" + (stalledFam ? stalledFam.key.toLowerCase() : firstFamily()), c.stalled),
    c.stuck === null
      ? chip("stuck", "Stuck not measured", "#/members?stuck=1", null)
      : chip("stuck", "Stuck " + c.stuck, "#/members?stuck=1", c.stuck),
    c.ghosts === null
      ? chip("ghost", "Ghosts not measured", "#/members?ghost=1", null)
      : chip("ghost", "Ghosts " + c.ghosts, "#/members?ghost=1", c.ghosts),
    c.inside === null
      ? chip("inside", "Runs inside not measured", runsHref, null)
      : chip("inside", "Runs inside " + c.inside, live && live.id !== null && live.id !== undefined ? "#/runs/" + live.id : runsHref, c.inside),
  ];
  return html`<div class="nchips" role="group" aria-label="What needs you">${list}</div>`;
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
  const row = (k, v, cls) => (v ? html`<span class="ag-row"><span class="ag-k">${k}</span><span class="${"ag-v" + (cls ? " " + cls : "")}">${v}</span></span>` : "");
  return html`<a class="agenda${a.stalled ? " is-stalled" : ""}" href="${href}" aria-label="${fam + "'s family agenda"}">
<span class="ncard-top"><span class="ncard-t">Agenda</span>${a.stalled ? html`<span class="nbadge nbadge-stall">STALLED</span>` : ""}<span class="ncard-aside">Last moved ${moved}</span></span>
<span class="agenda-head">${a.headline || "No headline reported"}</span>
<span class="ag-rows">${row("Next", a.queue && a.queue.line)}${row("Also", detail.join(" "))}${row("Top blocker", a.stalled ? D.stallText(a) : "", "warn")}${row("Last moved", moved, "num")}</span>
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
  return html`<a class="minimap" data-minimap="${fam}" href="#/now/map" aria-label="${"Where " + fam + "'s family is"}"><span class="ncard-top"><span class="ncard-t">Minimap</span><span class="ncard-aside" data-map-where></span></span><div class="wm wm-compact" data-map-box="${fam}"><div class="wm-wait">Unrolling the map...</div></div></a>`;
}

// Party and raid chat read aloud over the heard stream, in each speaker's voice.
const ALOUD_ICON = { true: "ph-fill ph-chat-circle-text", false: "ph ph-chat-circle" };
const ALOUD_WORD = { true: "Reading chat aloud", false: "Read chat aloud" };

function readAloudButton(on) {
  return html`<button type="button" class="st-hear ib-icon" title="${ALOUD_WORD[on]}" data-read-aloud data-focus="read-chat-aloud" aria-pressed="${String(on)}"><i class="${ALOUD_ICON[on]}" aria-hidden="true"></i><span>${ALOUD_WORD[on]}</span></button>`;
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
  return html`<button type="button" class="st-hear ib-icon" title="${PAUSE_ALL_WORD[on]}" data-pause-all data-focus="pause-all-streams" aria-pressed="${String(on)}"><i class="${PAUSE_ALL_ICON[on]}" aria-hidden="true"></i><span>${PAUSE_ALL_WORD[on]}</span></button>`;
}

function showPauseAll(b, on) {
  b.setAttribute("aria-pressed", String(on));
  const icon = b.querySelector("i");
  if (icon) icon.className = PAUSE_ALL_ICON[on];
  const word = b.querySelector("span");
  if (word) word.textContent = PAUSE_ALL_WORD[on];
}

// Theater: the featured player full width, the rail under it as a row.
// A layout state only; it changes no read and no stream.
const THEATER_ICON = { true: "ph ph-corners-in", false: "ph ph-corners-out" };

function theaterButton(on) {
  return html`<button type="button" class="st-hear" data-theater-toggle data-focus="theater" aria-pressed="${String(on)}"><i class="${THEATER_ICON[on]}" aria-hidden="true"></i><span>${on ? "Default view" : "Theater"}</span></button>`;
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

function v3Family(m, fam) {
  return m ? (m.families || []).find((f) => f && f.key === fam) || null : null;
}

function v3Head(family) {
  if (!family || !family.members || !family.members.length) return null;
  return family.members.find((x) => x && x.lead) || family.members.find((x) => x && x.name === family.leader) || family.members[0];
}

// The ported screens colour names with the Stitch class tokens; the
// rest of the site keeps the --cls-* ramp the shared components use. A
// class the Stitch set does not carry falls back to the shared ramp.
const STITCH_CLASSES = new Set(["warrior", "priest", "mage", "warlock", "hunter", "druid", "shaman", "paladin", "rogue"]);

function stitchClassVar(cls) {
  const k = String(cls || "").toLowerCase().replace(/\s+/g, "-");
  return STITCH_CLASSES.has(k) ? "var(--class-" + k + ")" : classVar(cls);
}

// The featured family's nameplates, over the foot of the picture: the name in
// its class colour, its health, and its state when it is not alive and well.
function nameplates(family, w, fam) {
  if (!family) return "";
  const seen = new Map(((w && w.ready && w.families().get(fam)) || []).map((x) => [x.name, x]));
  const plates = (family.members || []).map((x) => {
    if (!x) return "";
    const marks = [];
    if (x.life && x.life !== "alive") marks.push(x.life);
    if (x.online === false) marks.push("offline");
    const hp = seen.get(x.name) && typeof seen.get(x.name).health_pct === "number" ? Math.max(0, Math.min(100, Math.round(seen.get(x.name).health_pct))) : null;
    const color = stitchClassVar(x["class"]);
    const said = x.name + ", " + (marks.length ? marks.join(", ") : hp === null ? "health not measured" : hp + "% health") + (x.stuck ? ", stuck" : "");
    return html`<a class="${"plate" + (x.stuck ? " is-stuck" : "")}" href="${memberHref(x.name)}" aria-label="${said}"><span class="plate-row"><span class="plate-name" style="color:${color}">${x.name}</span><span class="plate-hp">${marks.length ? marks[0] : hp !== null ? hp + "%" : x.stuck ? "stuck" : typeof x.level === "number" ? x.level : ""}</span></span>${hp === null || marks.length ? "" : html`<span class="plate-bar" aria-hidden="true"><span style="${"width:" + hp + "%;background:" + color}"></span></span>`}</a>`;
  });
  return html`<div class="plates" role="group" aria-label="${family.key + "'s family"}">${plates}</div>`;
}

// The info bar under the featured player: who the head is, and what they
// are doing and waiting for, from the v3 family's own roster entry.
function infoBar(fam, m, foot) {
  const family = v3Family(m, fam);
  const head = v3Head(family);
  if (!head) {
    return html`<div class="infobar"><span class="muted">${fam}'s family: ${notMeasured("the roster read did not answer")}</span>${foot || ""}</div>`;
  }
  const dw = D.doingWaiting(head);
  const initials = String(head.name || "?").slice(0, 2).toUpperCase();
  const sub = [fam + " family", family.guild || "", (head["class"] || "") + (typeof head.level === "number" ? " level " + head.level : "")].filter(Boolean).join(", ");
  return html`<div class="infobar">
<div class="ib-who"><span class="ib-avatar" style="background:${stitchClassVar(head["class"])}" aria-hidden="true">${initials}</span>
<div class="ib-main">
<div class="ib-name"><a href="${memberHref(head.name)}">${head.name}</a><span class="ib-sub">${sub}</span></div>
<div class="ib-lines">${dw && dw.doing ? html`<div class="ib-line"><span class="dim">Doing:</span> ${dw.doing}</div>` : html`<div class="ib-line"><span class="dim">Doing:</span> ${notMeasured()}</div>`}
${dw && dw.waiting ? html`<div class="ib-line"><span class="dim">Waiting for:</span> ${dw.waiting}</div>` : ""}</div>
</div></div>
${foot || ""}
</div>`;
}

// A phone's staged family unit: no video slot (the picture is on the
// stage), then the nameplates and the info bar with its buttons.
function narrowFam(f, w, staged, m, tools, waiting) {
  const head = w.ready ? w.head(f) : null;
  // The buttons' rows are held while the wall loads, so nothing below jumps.
  const acts = head ? streams.playerActs(head.name) : waiting ? html`<div class="ib-wait skeleton" aria-hidden="true"></div>` : "";
  return html`<div class="fam fam-featured" data-family="${f}"${f === staged ? raw(" data-staged") : ""}>${nameplates(v3Family(m, f), w, f)}${infoBar(f, m, html`<div class="ib-acts">${acts}${tools}</div>`)}</div>`;
}

// A phone's rail card for a family not on the stage: compact, no thumb
// (only the staged family's stream is connected on a phone).
function phoneRailCard(f, i, agendas) {
  const read = agendas[i];
  let body;
  if (!D.ok(read)) {
    body = readState(read) === "loading" ? skeletons(1) : html`<span class="muted">agenda not measured</span>`;
  } else {
    const a = read.data;
    body = html`<span class="rail-head">${a.headline || "No headline reported"}</span><span class="rail-foot">last moved ${a.moved_seconds === null || a.moved_seconds === undefined ? "not measured" : ago(a.moved_seconds)}</span>`;
  }
  const stalled = D.ok(read) && read.data.stalled;
  return html`<article class="fam fam-rail-card fam-rail-mini${stalled ? " is-stalled" : ""}" data-family="${f}"><div class="rail-meta"><div class="rail-top"><span class="rail-fam">${f} family</span>${stalled ? html`<span class="nbadge nbadge-stall">STALLED</span>` : ""}<button type="button" class="rail-stage-btn" data-stage-fam="${f}" data-focus="${"stage-fam-" + f}" aria-label="Put ${f}'s family on the main player">Watch on main player</button></div>${body}</div></article>`;
}

// "4 feeds, 3 moving, 1 stalled", leaving out what was not measured.
function movingLine(w, keys, m, hs) {
  const parts = [];
  if (hs) parts.push(plural(hs.filter((x) => (w.tile(x.name) || {}).url || x.broadcast_url).length, "feed"));
  if (m) {
    const stalled = m.families.filter((f) => f && f.stalled).length;
    parts.push(keys.length - stalled + " moving", stalled + " stalled");
  }
  return parts.join(" \u00b7 ");
}

function narrowFamilies(ctx, agendas, aloud, pauseAll, m) {
  const wall = ctx.get("/api/wall");
  const w = wallModel(wall);
  const keys = D.familyKeys();
  const saved = savedStage();
  const staged = pickStaged(stageOptions(ctx), saved) || (keys.includes(saved) ? saved : keys[0]);
  const at = keys.indexOf(staged);
  const unit = at >= 0 ? narrowFam(staged, w, staged, m, html`${aloud}${pauseAll}`, !w.ready && readState(wall) === "loading") : "";
  const rail = keys.map((f, i) => (f === staged ? null : phoneRailCard(f, i, agendas))).filter(Boolean);
  const under = at >= 0 ? html`<div class="fam-under">${agendaCard(staged, agendas[at])}${miniMap(staged)}</div>` : "";
  return html`<section class="fams" aria-labelledby="fams-title"><div class="sec-row"><h2 class="sec-h" id="fams-title">Families, live</h2><span class="sec-aside">${movingLine(w, keys, m, heads(ctx))}</span></div><div class="families" data-wall="stacked">${unit}${rail.length ? html`<div class="fam-rail fam-rail-row">${rail}</div>` : ""}${under}</div></section>`;
}

// The featured family's player when it has no head on the wall: a designed
// offline block at 16:9, saying the same words the wall state says.
function offlineFeatured(fam) {
  return html`<div class="st st-offline"><div class="st-slot-off"><i class="ph ph-video-camera-slash" aria-hidden="true"></i><span class="st-off-t">Not streaming</span><span class="st-off-b">${fam}'s family is not on the wall. No member of this family has a stream tile.</span></div></div>`;
}

function featuredLive(fam, w, wall) {
  if (!w.ready) return familyLive(fam, w, wall);
  const m = w.head(fam);
  return m ? html`<div class="st"><div class="st-slot" data-stream="${m.name}"></div></div><span class="player-age" data-frame-age="${m.name}">no frame</span>` : offlineFeatured(fam);
}

function featuredFam(fam, i, agendas, w, wall, m, tools) {
  const family = v3Family(m, fam);
  const head = w.ready ? w.head(fam) : null;
  return html`<div class="fam fam-featured" data-family="${fam}"><div class="player">${featuredLive(fam, w, wall)}${nameplates(family, w, fam)}</div>${infoBar(fam, m, html`<div class="ib-acts">${head ? streams.playerActs(head.name) : ""}${tools}</div>`)}<div class="fam-under">${agendaCard(fam, agendas[i])}${miniMap(fam)}</div></div>`;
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
    meta = html`<div class="rail-top"><span class="rail-fam">${fam} family</span>${stageBtn}</div>${body}`;
  } else {
    const a = read.data;
    const moved = a.moved_seconds === null || a.moved_seconds === undefined ? "not measured" : ago(a.moved_seconds);
    meta = html`<div class="rail-top"><span class="rail-fam">${fam} family</span>${stageBtn}<span class="rail-foot">${moved}</span></div><span class="rail-head">${a.headline || "No headline reported"}</span>${a.stalled ? html`<span class="rail-stall warn">${D.stallText(a)}</span>` : ""}`;
  }
  const stalledCls = D.ok(read) && read.data.stalled ? " is-stalled" : "";
  return html`<article class="fam fam-rail-card${stalledCls}" data-family="${fam}"><div class="rail-thumb">${thumb}${stalledCls ? html`<span class="nbadge nbadge-stall rail-flag">STALLED</span>` : ""}</div><div class="rail-meta">${meta}</div></article>`;
}

function familiesSection(ctx, agendas, m) {
  const wall = ctx.get("/api/wall");
  const w = wallModel(wall);
  const hs = heads(ctx);
  const aloud = streams.canReadAloud() ? readAloudButton(streams.readingAloud()) : "";
  const pauseAll = pauseAllButton(streams.isAllPaused());
  if (stage.isNarrow()) return narrowFamilies(ctx, agendas, aloud, pauseAll, m);
  const keys = D.familyKeys();
  const saved = savedStage();
  const featured = pickStaged(stageOptions(ctx), saved) || (keys.includes(saved) ? saved : keys[0]);
  const theater = savedTheater();
  const rail = keys.map((f, i) => (f === featured ? null : railCard(f, i, agendas, w, wall))).filter(Boolean);
  const aside = movingLine(w, keys, m, hs);
  const tools = html`${aloud}${pauseAll}${theaterButton(theater)}`;
  return html`<section class="fams" aria-labelledby="fams-title"><div class="sec-row"><h2 class="sec-h" id="fams-title">Families, live</h2><span class="sec-aside">${aside}</span></div>
<div class="families" data-wall="player" data-theater="${theater ? "1" : "0"}">${featured ? featuredFam(featured, keys.indexOf(featured), agendas, w, wall, m, tools) : ""}<div class="fam-rail">${rail}</div></div>
</section>`;
}

// ---- the watcher line ---------------------------------------------------------
function watcherSection(m) {
  const line = D.watcherLine(m);
  if (!line) {
    return html`<section class="watcher-line" aria-label="Watcher"><span class="wl-label">Watcher</span><span class="muted">not measured: the attention read did not answer.</span></section>`;
  }
  const more = line.total > 1 ? html`<span class="muted">(${line.total} need attention)</span>` : "";
  const body = line.href ? html`<a href="${line.href}">${line.text}</a>` : html`<span>${line.text}</span>`;
  return html`<section class="watcher-line" aria-label="Watcher"><span class="wl-label">Watcher</span>${body}${more}</section>`;
}

// ---- the guild progress foot ----------------------------------------------------
// The counts are seats at level 60 and fire resistance, worded as exactly
// that. "Ready" is never the word for them: a guild is ready only when
// every milestone is met, which is the raid page's call, not this foot's.
function guildFoot(m) {
  if (!m) return "";
  const rows = D.guildProgress(m).filter((r) => r.state !== "none");
  if (!rows.length) return "";
  const body = rows.map((r) => {
    if (r.state !== "ok") return html`<div class="gf-row"><span class="b">${r.name}</span><span class="muted">progress not measured</span></div>`;
    const seats = r.seats_at_60 ? r.seats_at_60.have + " of " + r.seats_at_60.want + " seats at level 60" : "seats at level 60 not measured";
    const fire = r.fire ? "fire resistance and supplies " + r.fire.have + " of " + r.fire.want : "fire resistance and supplies not measured";
    const blocker = r.blocker ? html` <span class="muted">Top blocker: ${r.blocker}</span>` : "";
    return html`<div class="gf-row"><span class="b">${r.name}</span><span>${seats}</span><span class="muted">${fire}</span>${blocker}</div>`;
  });
  return html`<section class="guildfoot" aria-label="Guild progress"><h2 class="kicker">Guild progress</h2>${body}</section>`;
}

const CLASS_HEX = { warrior: "#C79C6E", priest: "#FFFFFF", mage: "#3FC7EB", warlock: "#8788EE", hunter: "#AAD372", druid: "#FF7C0A", shaman: "#0070DD", paladin: "#F48CBA", rogue: "#FFF468", "death knight": "#C41F3B" };
const classHex = (cls) => CLASS_HEX[String(cls || "").toLowerCase()] || "#B4BCD0";

// ---- mini maps ---------------------------------------------------------------------
function drawMiniMaps(main, ctx) {
  const shapes = ctx.get("/shapes.json"), map = ctx.get("/api/map"), wall = ctx.get("/api/wall");
  if (!D.ok(shapes) || !D.ok(map) || !D.ok(wall)) {
    if ((shapes.error || map.error || wall.error)) main.querySelectorAll("[data-map-box] .wm-wait").forEach((n) => { n.textContent = "Positions not measured: the map read did not answer."; });
    return;
  }
  const fams = wallModel(wall).families();
  const m = model(ctx);
  D.familyKeys().forEach((f) => {
    const box = main.querySelector('[data-map-box="' + f + '"]');
    const link = main.querySelector('[data-minimap="' + f + '"]');
    // The wall names the streamed heads only; the roster has the whole family.
    const seen = new Map((fams.get(f) || []).map((x) => [x.name, x]));
    const roster = ((v3Family(m, f) || {}).members || []).map((x) => ({ name: x.name, leader: !!x.lead, class_colour: classHex(x["class"]), ...(seen.get(x.name) || {}) }));
    if (box) drawFamilyMap(box, link, f, roster.length ? roster : fams.get(f) || [], map.data, shapes.data, m);
  });
}

function drawFamilyMap(box, link, fam, members, map, shapes, m) {
  const names = new Map(members.map((x) => [x.name, x]));
  const mine = (map.dots || []).filter((d) => names.has(d.name));
  const head = headOf(members, fam);
  const at = mine.find((d) => head && d.name === head.name) || mine[0];
  if (!at || !shapes[at.continent]) {
    box.innerHTML = html`<div class="wm-wait">${fam}'s family is not on a continent map right now${mine.length ? "" : " (no position read)"}.</div>`.s;
    return;
  }
  const shape = shapes[at.continent];
  const family = v3Family(m, fam);
  const byName = new Map(((family && family.members) || []).map((x) => [x.name, x]));
  const people = new Map(members.map((x) => {
    const v = byName.get(x.name);
    const age = v && v.stuck ? ageOf(v.since, m ? m.generatedAt : null) : null;
    return [x.name, {
      family: true,
      color: x.class_colour,
      ghost: v ? v.life === "ghost" : false,
      stuck: v ? !!v.stuck : false,
      stuckFor: age === null ? null : duration(age),
      head: x.leader,
    }];
  }));
  const dots = wm.dotsFor(shape, at.continent, mine, people);
  const c = at.continent === "1" ? "kal" : at.continent === "0" ? "ek" : "";
  if (link) link.setAttribute("href", "#/now/map" + (c ? "?c=" + c : ""));
  const zone = wm.zoneLabel(shape, at.zone);
  const stuckCount = members.filter((x) => { const v = byName.get(x.name); return v && v.stuck; }).length;
  const summary = dots.length + " of " + members.length + " here; " + (head ? head.name : fam) + " in " + zone + (stuckCount ? "; " + stuckCount + " stuck" : "");
  const where = link && link.querySelector("[data-map-where]");
  if (where) where.textContent = zone;
  wm.draw(box, { key: "mini-" + fam, shape, dots, compact: true, focus: wm.around(shape, dots, true), summary });
}

// Cheap stamps for after()'s inputs so 5s quick polls do not
// JSON.stringify ~170KB of map dots or wall members on every tick: the
// map, wall and shapes payloads sign by object identity, and the v3
// payload signs by a content signature cached on the payload itself.
const refIds = new WeakMap();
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

// The v3 payload is rebuilt on every poll, so its build stamp changes
// even when nothing on the page would. This signature covers what the
// page actually draws from it: the ghost set, who is stuck and for how
// long (in the same buckets the page prints), who is offline, every
// attention row's kind, subject and problem (with the stuck rows' ages),
// each member's Doing/Waiting line and level, each family's state, each
// guild's counts and the live runs. It is cached on the payload object,
// so a repeat stamp of one fetch is free and a fresh payload with the
// same content signs the same.
const sigCache = new WeakMap();

function v3Sig(read) {
  const env = read && read.data;
  if (!env || !env.data) return null;
  let sig = sigCache.get(env);
  if (sig !== undefined) return sig;
  const m = D.nowModel(read);
  if (!m) {
    sig = null;
  } else {
    const bits = [];
    for (const f of m.families) {
      if (!f) continue;
      bits.push("F" + f.key + ":" + (f.online || 0) + (f.stalled ? "!" : ""));
      for (const mb of f.members || []) {
        if (!mb) continue;
        if (mb.life === "ghost" || mb.life === "dead") bits.push("g:" + mb.name);
        else if (mb.stuck) {
          const age = ageOf(mb.since, m.generatedAt);
          bits.push("s:" + mb.name + ":" + (age === null ? "" : duration(age)));
        }
        if (mb.online === false) bits.push("o:" + mb.name);
        const dw = D.doingWaiting(mb);
        bits.push("m:" + mb.name + ":" + (mb.level ?? "") + ":" + (dw ? (dw.doing || "") + ">" + (dw.waiting || "") : ""));
      }
    }
    bits.push("a:" + (m.attentionTotal === null ? "x" : m.attentionTotal));
    for (const r of m.attention || []) {
      if (!r) continue;
      let bit = "r:" + (r.kind || "") + ":" + (r.subject || "") + ":" + (r.problem || "");
      if (r.kind === "stuck" || r.kind === "stalled_family") {
        const age = ageOf(r.since, m.generatedAt);
        bit += ":" + (age === null ? "" : duration(age));
      }
      bits.push(bit);
    }
    for (const g of m.guilds) {
      if (g) bits.push("G" + g.name + ":" + g.at_60 + ":" + g.stuck + ":" + g.ghosts + ":" + (g.readiness ? g.readiness.total_percent : "x"));
    }
    for (const r of m.runs || []) if (r) bits.push("R" + (r.id ?? "") + ":" + (r.live ? 1 : 0));
    sig = bits.join("|");
  }
  sigCache.set(env, sig);
  return sig;
}

export default {
  // The tile panels draw the profile's and the guild bank's frames, in their styles.
  css: ["views/now.css", "views/members.css", "views/economy.css", "views/spectate.css"],
  reads: () => READS.concat(D.familyKeys().map(D.agendaPath)),
  once: ONCE,
  every: 30000,
  quick: QUICK,
  title: () => "Now",
  render(ctx) {
    const agendas = D.familyKeys().map((f) => ctx.get(D.agendaPath(f)));
    const m = model(ctx);
    const c = D.needsCounts(m);
    // The bar shows the title, so the page's own is for screen readers; the
    // chips are drawn above the sentence (now.css).
    const head = html`<div class="now-top">${pageHead({ title: "Now", summary: buildSummary(m, c), tone: summaryTone(m, c), cls: "now-head" })}${chips(m, c)}</div>`;
    const fams = familiesSection(ctx, agendas, m);
    const rest = html`<div class="nowfoot">${watcherSection(m)}${liveSection(m, readState(ctx.get(NOW_READ)) === "error")}${guildFoot(m)}</div>`;
    return html`${head}${fams}${rest}`;
  },
  // What the markup does not say but after() draws from: the map's dots,
  // the wall's members, the v3 payload's content, and whether a stream
  // is due a retry. A redraw whose markup and stamp both match the last
  // one is skipped.
  stamp(ctx) {
    const map = ctx.get("/api/map");
    const wall = ctx.get("/api/wall");
    const shapes = ctx.get("/shapes.json");
    return JSON.stringify([
      stage.isNarrow(), savedStage(), savedTheater(), streams.retryDue(),
      v3Sig(ctx.get(NOW_READ)),
      // The mini maps draw from the shapes, which can arrive after the markup.
      refId(shapes && shapes.data),
      refId(map && map.data && map.data.dots),
      refId(wall && wall.data && wall.data.members),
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
    pressed();
    main.querySelectorAll("button[data-read-aloud]").forEach((b) => b.addEventListener("click", () => {
      showReadAloud(b, streams.toggleReadAloud());
    }));
    main.querySelectorAll("button[data-pause-all]").forEach((b) => b.addEventListener("click", () => {
      showPauseAll(b, streams.togglePauseAll());
    }));
    main.querySelectorAll("button[data-theater-toggle]").forEach((b) => b.addEventListener("click", () => {
      saveTheater(!savedTheater());
      window.dispatchEvent(new Event("overseer:redraw"));
    }));
    drawMiniMaps(main, ctx);
    main.querySelectorAll("button[data-stage-fam]").forEach((b) => b.addEventListener("click", () => {
      saveStage(b.getAttribute("data-stage-fam"));
      window.dispatchEvent(new Event("overseer:redraw"));
    }));
  },
};
