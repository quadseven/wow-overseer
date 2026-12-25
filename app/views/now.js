// Now: the realm in one line, what needs the operator, then the families
// (the featured family's player, info bar, agenda and map, with the other
// families on a rail), the watcher line, the live runs and each guild's
// progress toward the raid. The page's one primary read is /api/v3/now;
// the wall still carries the stream tiles and the map the positions, and
// each family's agenda card still reads its own agenda. Read-only: the
// live tiles watch broadcasts that are already running and start nothing.

import { html, raw, ago, plural, notMeasured, pageHead, state, skeletons, STATUS, readState, classVar, memberHref, duration } from "../ui.js";
import * as D from "./now/data.js";
import { buildSummary, summaryTone } from "./now/summary.js";
import { ageOf, clock } from "../models/time.js";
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
import * as talk from "./now/talk.js";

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
  const s = STATUS[kind];
  const quiet = n === 0;
  return html`<a class="nchip" href="${href}" data-tone="${kind}"${quiet ? html` data-quiet=""` : ""}><i class="${s[1]}" style="${quiet ? "" : "color:" + s[2]}" aria-hidden="true"></i>${label}</a>`;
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
      : chip("stalled", plural(c.stalled, "family", "families") + " stalled", "#/now/family/" + (stalledFam ? stalledFam.key.toLowerCase() : firstFamily()), c.stalled),
    c.stuck === null
      ? chip("stuck", "Stuck not measured", "#/members?stuck=1", null)
      : chip("stuck", c.stuck + " stuck", "#/members?stuck=1", c.stuck),
    c.ghosts === null
      ? chip("ghost", "Ghosts not measured", "#/members?ghost=1", null)
      : chip("ghost", plural(c.ghosts, "ghost"), "#/members?ghost=1", c.ghosts),
    c.inside === null
      ? chip("inside", "Runs inside not measured", runsHref, null)
      : chip("inside", plural(c.inside, "run") + " inside", live && live.id !== null && live.id !== undefined ? "#/runs/" + live.id : runsHref, c.inside),
  ];
  return html`<div class="nchips" role="group" aria-label="What needs you">${list}</div>`;
}

// ---- the realm line in the page head --------------------------------------
function realmLine(m) {
  const cell = (k, v, cls) => html`<span class="${"rcell" + (cls ? " " + cls : "")}"><span class="rk">${k}</span>${v}</span>`;
  if (!m || !m.realm) {
    return html`<a class="realm" href="#/now/server" title="The server's tiers">${cell("Worldserver", html`<span class="rv">${notMeasured()}</span>`)}${cell("Online", html`<span class="rv num">${notMeasured()}</span>`)}${cell("Tiers", html`<span class="rv num">${notMeasured()}</span>`)}${cell("Data", html`<span class="rv num">${notMeasured()}</span>`)}</a>`;
  }
  const head = D.realmHead(m);
  const tiers = m.realm.tiers || [];
  const realmTier = tiers.find((t) => t && t.key === "REALM");
  const up = realmTier ? realmTier.state === "ON" : null;
  const ws = realmTier
    ? html`<span class="rv${up ? "" : " bad"}"><span class="rdot" style="background:${up ? "var(--ok)" : "var(--bad)"}" aria-hidden="true"></span>${up ? "Up" : realmTier.state === "PARTIAL" ? "Degraded" : "Not answering"}</span>`
    : html`<span class="rv">${notMeasured()}</span>`;
  return html`<a class="realm" href="#/now/server" title="The server's tiers">
${cell("Worldserver", ws)}
${cell("Online", html`<span class="rv num">${head.online !== null && head.online !== undefined ? head.online : notMeasured()}</span>`)}
${cell("Tiers on", html`<span class="rv num">${head.tiers || notMeasured()}</span>`)}
${cell("Data", html`<span class="rv num">${m.generatedAt ? clock(m.generatedAt) : notMeasured()}</span>`)}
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

// Theater: the featured player full width, the rail under it as a row.
// A layout state only; it changes no read and no stream.
const THEATER_ICON = { true: "ph ph-corners-in", false: "ph ph-corners-out" };

function theaterButton(on) {
  return html`<button type="button" class="st-hear" data-theater-toggle data-focus="theater" aria-pressed="${String(on)}"><i class="${THEATER_ICON[on]}" aria-hidden="true"></i><span>${on ? "Exit theater" : "Theater"}</span></button>`;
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

// The featured family's nameplates: one per member, the name in its class
// colour, its level, and its state when it is not simply alive and moving.
function nameplates(family) {
  if (!family) return "";
  const plates = (family.members || []).map((x) => {
    if (!x) return "";
    const marks = [];
    if (x.life === "ghost") marks.push("ghost");
    else if (x.life && x.life !== "alive") marks.push(x.life);
    if (x.stuck) marks.push("stuck");
    if (x.online === false) marks.push("offline");
    return html`<a class="plate" href="${memberHref(x.name)}"><span class="plate-name" style="color:${stitchClassVar(x["class"])}">${x.name}</span><span class="plate-lv">${typeof x.level === "number" ? x.level : ""}</span>${marks.length ? html`<span class="plate-state">${marks.join(", ")}</span>` : ""}</a>`;
  });
  return html`<div class="plates" role="group" aria-label="${family.key + "'s family"}">${plates}</div>`;
}

// The info bar under the featured player: who the head is, and what they
// are doing and waiting for, from the v3 family's own roster entry.
function infoBar(fam, m) {
  const family = v3Family(m, fam);
  const head = v3Head(family);
  if (!head) {
    return html`<div class="infobar"><span class="muted">${fam}'s family: ${notMeasured("the roster read did not answer")}</span></div>`;
  }
  const dw = D.doingWaiting(head);
  const initials = String(head.name || "?").slice(0, 2).toUpperCase();
  const sub = [fam + " family", family.guild || "", (head["class"] || "") + (typeof head.level === "number" ? " level " + head.level : "")].filter(Boolean).join(", ");
  return html`<div class="infobar">
<span class="ib-avatar" style="border-color:${stitchClassVar(head["class"])}" aria-hidden="true">${initials}</span>
<div class="ib-main">
<div class="ib-name"><a href="${memberHref(head.name)}" style="color:${stitchClassVar(head["class"])}">${head.name}</a><span class="ib-sub">${sub}</span></div>
${dw && dw.doing ? html`<div class="ib-line"><span class="dim">Doing:</span> ${dw.doing}</div>` : html`<div class="ib-line"><span class="dim">Doing:</span> ${notMeasured()}</div>`}
${dw && dw.waiting ? html`<div class="ib-line"><span class="dim">Waiting for:</span> ${dw.waiting}</div>` : ""}
</div>
</div>`;
}

// A phone's staged family unit: no video slot (the picture is on the
// stage), the name and Doing line, Hear for the staged family only, then
// the nameplates, the agenda card, the frame buttons and the map.
function narrowFam(f, i, agendas, w, staged, wallLoading, m) {
  const head = w.ready ? w.head(f) : null;
  const t = head ? w.tile(head.name) : null;
  const on = f === staged;
  const wait = !w.ready && wallLoading;
  const top = head ? streams.captionTop(head, t, on) : (wait ? html`<div class="st-cap st-cap-top st-cap-wait skeleton" aria-hidden="true"></div>` : "");
  const acts = head ? streams.captionActs(head) : (wait ? html`<div class="st-cap st-cap-acts st-acts-wait skeleton" aria-hidden="true"></div>` : "");
  return html`<div class="fam" data-family="${f}"${on ? raw(" data-staged") : ""}>${top}${nameplates(v3Family(m, f))}${agendaCard(f, agendas[i])}${acts}${miniMap(f)}</div>`;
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
  return html`<article class="fam fam-rail-card fam-rail-mini" data-family="${f}"><div class="rail-meta"><div class="rail-top"><span class="rail-fam">${f}'s family</span>${D.ok(read) && read.data.stalled ? html`<span class="tag tag-warn">STALLED</span>` : ""}<button type="button" class="rail-stage-btn" data-stage-fam="${f}" data-focus="${"stage-fam-" + f}" aria-label="Put ${f}'s family on the main player">Watch on main player</button></div>${body}</div></article>`;
}

function narrowFamilies(ctx, agendas, aloud, pauseAll, m) {
  const wall = ctx.get("/api/wall");
  const w = wallModel(wall);
  const keys = D.familyKeys();
  const saved = savedStage();
  const staged = pickStaged(stageOptions(ctx), saved) || (keys.includes(saved) ? saved : keys[0]);
  const wallLoading = readState(wall) === "loading";
  const unit = keys.includes(staged) ? narrowFam(staged, keys.indexOf(staged), agendas, w, staged, wallLoading, m) : "";
  const rail = keys.map((f, i) => (f === staged ? null : phoneRailCard(f, i, agendas))).filter(Boolean);
  const row = html`<div class="sec-row"><h2 class="kicker" id="fams-title">Families, live</h2>${aloud}${pauseAll}</div>`;
  return html`<section class="fams" aria-labelledby="fams-title"><div class="families" data-wall="stacked">${unit}${row}${rail.length ? html`<div class="fam-rail fam-rail-row">${rail}</div>` : ""}</div></section>`;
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

function featuredFam(fam, i, agendas, w, wall, m) {
  const family = v3Family(m, fam);
  return html`<div class="fam fam-featured" data-family="${fam}">${featuredLive(fam, w, wall)}${nameplates(family)}${infoBar(fam, m)}<div class="fam-under">${agendaCard(fam, agendas[i])}${miniMap(fam)}</div></div>`;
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
  const streamed = hs ? hs.filter((x) => (w.tile(x.name) || {}).url || x.broadcast_url).length : null;
  const theater = savedTheater();
  const rail = keys.map((f, i) => (f === featured ? null : railCard(f, i, agendas, w, wall))).filter(Boolean);
  return html`<section class="fams" aria-labelledby="fams-title"><div class="sec-row"><h2 class="kicker" id="fams-title">Families, live</h2><span class="dim small">${streamed === null ? "" : streamed + " of " + hs.length + " streamed"}</span>${theaterButton(theater)}${aloud}${pauseAll}</div>
<div class="families" data-wall="player" data-theater="${theater ? "1" : "0"}">${featured ? featuredFam(featured, keys.indexOf(featured), agendas, w, wall, m) : ""}<div class="fam-rail">${rail}</div></div>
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
    if (box) drawFamilyMap(box, link, f, fams.get(f) || [], map.data, shapes.data, m);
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
    const head = html`${pageHead({ title: "Now", summary: buildSummary(m, c), tone: summaryTone(m, c), extra: realmLine(m), cls: "now-head" })}
${chips(m, c)}
${talk.section()}`;
    const fams = familiesSection(ctx, agendas, m);
    const rest = html`${watcherSection(m)}${liveSection(m, readState(ctx.get(NOW_READ)) === "error")}${guildFoot(m)}`;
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
    talk.mount(main);
    main.querySelectorAll("button[data-stage-fam]").forEach((b) => b.addEventListener("click", () => {
      saveStage(b.getAttribute("data-stage-fam"));
      window.dispatchEvent(new Event("overseer:redraw"));
    }));
  },
};
