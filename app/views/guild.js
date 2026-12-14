// Guilds: one guild's progress, its runs and its chronicle.
//
//   #/guilds/<guild>                    Progress
//   #/guilds/<guild>/runs               Runs
//   #/guilds/<guild>/chronicle          Chronicle
//
// Reads: /api/v2/guild (header, tiles, class quests, deaths, the path),
// /api/v2/series (guild XP per hour), /api/guildruns, /api/v2/dungeonups, /api/runtimeline, and for the
// chronicle /api/v2/chronicle, /api/loot, /api/recap, /api/council and
// /api/guildchat, the announcer's /api/v2/achievements and /api/v2/journeys
// (epic journeys, ?who= keeps one character's). The one write is the Watch
// button on a live group (_spectate.js), which posts a run id to /api/spectate.

import {
  html, raw, pageHead, sectionHead, cardHead, tabs, kpi, sparkline, histogram, bindHistogram, notMeasured, ready, readState,
  state, pendingRead, item, member, memberHref, plural, duration, classVar, gold,
} from "../ui.js";
import { peek } from "../api.js";
import { runCard, bindRunCards, runHref, runState, seatChips } from "./_runs.js";
import { guilds, guildName, guildFamily } from "../families.js";
import { ageOf, since, toSeconds, fromClock } from "../models/time.js";
import { guild as guildModel } from "../models/guild.js";
import { roster as rosterModel } from "../models/roster.js";
import { reportFacts } from "./now/report.js";
import { items as achItems, notable } from "../models/achievements.js";
import { feedRow as achRow, CSS as ACH_CSS } from "./_achievements.js";
import { jumpToTarget, redrawWithFocus } from "../focus.js";
import { clipLink, clipLinks, shelf as clipShelf, bindShelf as bindClips, CSS as CLIPS_CSS, READ as CLIPS_READ } from "./_clips.js";
import { control as watchControl, stage as watchStage, bind as bindWatch, CSS as WATCH_CSS, READ as WATCH_READ, OPERATOR as WATCH_OPERATOR } from "./_spectate.js";
import { section as journeysSection, bind as bindJourneys, read as journeysRead, CSS as JOURNEYS_CSS } from "./_journeys.js";

const TABS = [["progress", "Progress"], ["runs", "Runs"], ["chronicle", "Chronicle"]];
const FEED_KINDS = [
  ["all", "All", null],
  ["levels", "Levels and runs", ["level", "clear", "run", "first_kill"]],
  ["loot", "Loot", ["loot"]],
  ["death", "Deaths", ["death"]],
  ["achievements", "Achievements", ["achievement"]],
];
const FEED_PAGE = 40;
const CQ_SHOWN = 8;
const CHAT_SHOWN = 10;

function key(ctx) { return ctx.params.guild; }
// The slug as a query value: before the realm list arrives, resolve()
// admits any slug, so one with "&" in it would split the query string.
function slug(ctx) { return encodeURIComponent(key(ctx)); }
function gname(ctx) { return guildName(key(ctx)); }
// The family that plays in this guild, as the realm reports it. The guild
// read says the family it found too; the view checks the two agree.
function family(ctx) { return guildFamily(key(ctx)); }
function base(ctx) { return "#/guilds/" + key(ctx); }
function model(ctx) { return guildModel(peek(P.guild(ctx))); }

const P = {
  guild: (ctx) => "/api/v2/guild?guild=" + slug(ctx),
  roster: () => "/api/v2/roster",
  stuck: () => "/api/v2/stuck",
  teams: (ctx) => "/api/v2/raidteams?guild=" + slug(ctx),
  bank: (ctx) => "/api/client/guildbank?name=" + encodeURIComponent(family(ctx)),
  series: (ctx) => "/api/v2/series?guild=" + slug(ctx),
  runs: () => "/api/guildruns",
  seats: () => "/api/guildseats",
  ups: (ctx) => "/api/v2/dungeonups?family=" + encodeURIComponent(family(ctx).toLowerCase()),
  timeline: () => "/api/runtimeline",
  chronicle: (ctx) => "/api/v2/chronicle?guild=" + slug(ctx),
  loot: () => "/api/loot",
  clips: () => CLIPS_READ,
  recap: () => "/api/recap",
  council: () => "/api/council",
  chat: (ctx) => "/api/guildchat?guild=" + encodeURIComponent(gname(ctx)),
  achievements: (ctx) => "/api/v2/achievements?guild=" + slug(ctx),
  journeys: (ctx) => journeysRead(key(ctx)),
  camera: () => WATCH_READ,
  operator: () => WATCH_OPERATOR,
};

const TAB_READS = {
  progress: ["guild", "series", "roster", "stuck", "teams", "bank"],
  runs: ["guild", "runs", "ups", "timeline", "seats"],
  chronicle: ["guild", "runs", "chronicle", "loot", "clips", "recap", "council", "chat", "achievements", "journeys", "camera", "operator"],
};

// Per-device view state that is not worth a URL: the feed's page length and
// which path rows are open. The feed filter is in the URL (?kind=).
const view = { kind: "all", shown: FEED_PAGE, open: new Set(), hash: "", cqBlocked: false };

function n(v) { return Number(v || 0).toLocaleString("en-US"); }

// ---- header -----------------------------------------------------------------

function guildStuckMembers(g, stRead) {
  if (!ready(stRead) || !Array.isArray(stRead.data.members)) return null;
  const guildNames = new Set((g && g.members || []).map((m) => m && m.name).filter(Boolean));
  if (!guildNames.size) return [];
  return stRead.data.members
    .filter((m) => m && guildNames.has(m.name))
    .slice()
    .sort((a, b) => {
      const an = a.since === null || a.since === undefined;
      const bn = b.since === null || b.since === undefined;
      if (an !== bn) return an ? 1 : -1;
      return (a.since || 0) - (b.since || 0) || String(a.name || "").localeCompare(String(b.name || ""));
    });
}

function stuckNoteText(note) {
  if (!note) return "";
  if (typeof note === "string") return note.trim();
  if (typeof note === "object") return String(note.last_refusal || note.text || "").trim();
  return "";
}

function joinParts(parts, sep) {
  const out = [];
  parts.forEach((p, i) => {
    if (i) out.push(sep);
    out.push(p);
  });
  return out;
}

function activeGroupsText(ctx, gr) {
  if (!ready(gr)) return null;
  const out = mine(ctx, gr.data.active);
  if (!out.length) return "no group out now";
  if (out.length === 1) {
    const r = out[0];
    const where = r.run_state === "queued" || r.state === "queued" ? "queued for " : "inside ";
    return "1 group " + where + (r.place || "a dungeon");
  }
  return plural(out.length, "group") + " out now";
}

function progressSummary(ctx, g) {
  const med = model(ctx).medianLevel();
  const st = guildStuckMembers(g, peek(P.stuck()));
  let stuck = null;
  if (st !== null) {
    stuck = st.length;
  } else {
    const roster = peek(P.roster(ctx));
    const mineRoster = rosterModel(roster).inGuild(g.guild);
    stuck = mineRoster ? mineRoster.filter((m) => m.stuck).length : null;
  }
  const blocked = g.class_quests && g.class_quests.blocked;
  const ghosts = (g.deaths && g.deaths.ghosts) || [];
  const parts = [
    html`median level ${med === null ? notMeasured() : med}`,
    g.gaining.length + " of " + g.count + " reached a new level in the last 24 hours",
    stuck === null ? html`stuck ${notMeasured()}` : stuck ? plural(stuck, "stuck member") : "no stuck members",
    blocked === null || blocked === undefined ? html`blocked class quests ${notMeasured()}` : blocked ? plural(blocked, "blocked class quest") : "no blocked class quests",
  ];
  if (ghosts.length) parts.push(plural(ghosts.length, "ghost") + " now");
  let tone = "";
  if (ghosts.length > 0) tone = "bad";
  else if ((stuck !== null && stuck > 0) || (blocked !== null && blocked !== undefined && blocked > 0)) tone = "warn";
  else if (stuck === 0 && blocked === 0) tone = "ok";
  return { summary: html`${g.guild}: ${joinParts(parts, ", ")}.`, tone };
}

function runsSummary(ctx, g) {
  const gr = peek(P.runs());
  const sr = peek(P.seats());
  const parts = [];
  const activeText = activeGroupsText(ctx, gr);
  if (activeText !== null) parts.push(activeText);
  else parts.push(html`runs ${notMeasured()}`);

  let shortDoors = null;
  if (ready(sr)) {
    const mineSeats = (sr.data.guilds || []).find((x) => x.guild === gname(ctx));
    if (!mineSeats || !Array.isArray(mineSeats.doors) || !mineSeats.doors.length) {
      parts.push(html`dungeon seats ${notMeasured()}`);
    } else {
      shortDoors = mineSeats.doors.filter((d) => !d.tanks || !d.healers).length;
      parts.push(shortDoors ? plural(shortDoors, "dungeon door") + " missing a tank or healer" : "no dungeon doors missing a tank or healer");
    }
  } else {
    parts.push(html`dungeon seats ${notMeasured()}`);
  }

  let wiped = null;
  if (ready(gr)) {
    const back = mine(ctx, gr.data.recent);
    if (!back.length) {
      wiped = 0;
      parts.push("no recent runs");
    } else {
      const cleared = back.filter((r) => runState(r).text === "cleared").length;
      wiped = back.filter((r) => runState(r).text === "wiped").length;
      const details = [];
      if (cleared) details.push(cleared + " cleared");
      if (wiped) details.push(wiped + " wiped");
      parts.push(plural(back.length, "recent run") + (details.length ? " (" + details.join(", ") + ")" : ""));
    }
  }
  let tone = "";
  if ((shortDoors !== null && shortDoors > 0) || (wiped !== null && wiped > 0)) tone = "warn";
  else if (shortDoors === 0 && wiped === 0) tone = "ok";
  return { summary: html`${g.guild}: ${joinParts(parts, ", ")}.`, tone };
}

function chronicleSummary(ctx, g) {
  const gr = peek(P.runs());
  const ch = peek(P.chronicle(ctx));
  const lt = peek(P.loot());
  const gc = peek(P.chat(ctx));
  const activeText = activeGroupsText(ctx, gr);
  let openAsks = null;
  const parts = [
    activeText !== null ? activeText : html`active groups ${notMeasured()}`,
    ready(ch) && Array.isArray(ch.data.items)
      ? plural(ch.data.items.length, "chronicle event")
      : html`chronicle events ${notMeasured()}`,
    ready(lt) && Array.isArray(lt.data.stories)
      ? plural(lt.data.stories.filter((s) => s.guild === gname(ctx)).length, "loot story", "loot stories")
      : html`loot ${notMeasured()}`,
    ready(gc) && Array.isArray(gc.data.asks)
      ? (() => {
        openAsks = gc.data.asks.filter((a) => a.state === "open").length;
        return openAsks ? plural(openAsks, "open chat ask") : "no open chat asks";
      })()
      : html`guild chat asks ${notMeasured()}`,
  ];
  let tone = "";
  if (openAsks !== null && openAsks > 0) tone = "warn";
  else if (openAsks === 0) tone = "ok";
  return { summary: html`${g.guild}: ${joinParts(parts, ", ")}.`, tone };
}

function guildSummary(ctx, gRead) {
  if (!ready(gRead)) {
    if (readState(gRead) === "loading") return { summary: "Reading guild status...", tone: "" };
    return { summary: html`Guild status is ${notMeasured()}: the world did not answer.`, tone: "bad" };
  }
  const g = gRead.data;
  if (ctx.params.tab === "runs") return runsSummary(ctx, g);
  if (ctx.params.tab === "chronicle") return chronicleSummary(ctx, g);
  return progressSummary(ctx, g);
}

function header(ctx, gRead) {
  const g = ready(gRead) ? gRead.data : null;
  const pick = html`<div class="seg g-pick" role="group" aria-label="Guild">${guilds().map((x) => html`<a href="${"#/guilds/" + x.slug + (ctx.params.tab === "progress" ? "" : "/" + ctx.params.tab)}"${x.slug === key(ctx) ? raw(' aria-current="page"') : ""}>${x.name}</a>`)}</div>`;
  const facts = g
    ? html`${plural(g.count, "member")} | ${g.online} online | ${g.faction || notMeasured("faction not measured")}`
    : "";
  const { summary, tone } = guildSummary(ctx, gRead);
  return html`${pageHead({ title: gname(ctx), aside: facts, actions: pick, summary, tone, cls: "g-head" })}
${tabs("Guild views", TABS.map(([k, label]) => ({ label, href: base(ctx) + (k === "progress" ? "" : "/" + k), current: k === ctx.params.tab })).concat([{ label: "Guild bank", href: "#/economy/bank?guild=" + key(ctx), current: false }]))}`;
}

// ---- progress -----------------------------------------------------------------

function kpis(ctx, g) {
  const q = "#/members?guild=" + key(ctx);
  const G = model(ctx);
  const ghosts = G.ghostsNow();
  const cq = g.class_quests;
  // Stuck is the roster's reading (the Members page's), counted for this guild.
  // The tiles lead with what is wrong right now, then the one all-time
  // problem (blocked class quests), then progress; every tile names the
  // window its number covers. The median lives in the header summary.
  const roster = peek(P.roster(ctx));
  const mine = rosterModel(roster).inGuild(g.guild);
  const stuck = mine ? mine.filter((m) => m.stuck).length : null;
  const stuckSub = mine ? "right now, of " + plural(g.count, "member") : roster.loading ? "reading the roster" : "the roster read did not answer";
  const tile = (label, v, sub, href, tone) => html`<a class="kpi g-kpi" href="${href}"><span class="k">${label}</span><span class="v"${tone ? raw(' data-gt="' + tone + '"') : ""}>${v}</span><span class="s">${sub}</span></a>`;
  return html`<div class="g-kpis">
${tile("Stuck", stuck === null ? notMeasured() : stuck, stuckSub, q + "&stuck=1", stuck ? "warn" : "")}
${tile("Ghosts now", ghosts, "right now", q + "&ghost=1", ghosts ? "bad" : "")}
${tile("Blocked class quests", n(cq.blocked), cq.open + " open | " + n(cq.done) + " done, all time", "#/guilds/" + key(ctx) + "?cq=blocked", cq.blocked ? "warn" : "")}
${tile("Gaining XP", g.gaining.length, "in the last 24h, of " + plural(g.count, "member"), q + "&sort=xp")}
</div>`;
}

function xpCard(ctx) {
  const s = peek(P.series(ctx));
  const head = cardHead("XP per hour, whole guild, last 24h", 2, "g-card-title");
  if (!s.data) return html`<div class="card g-card">${head}${s.error ? notMeasured("the series read did not answer") : html`<div class="skeleton g-skel"></div>`}</div>`;
  const pts = s.data.xp_per_hour || [];
  const vals = pts.map((p) => p[1]);
  const known = vals.filter((v) => v !== null);
  const now = known.length ? vals[vals.length - 1] : null;
  const aside = known.length
    ? html`now ${now === null ? notMeasured() : n(now)} | peak ${n(Math.max(...known))}`
    : "";
  return html`<div class="card g-card">
<div class="g-card-head">${head}<span class="muted">${aside}</span></div>
${known.length >= 2 ? html`<div class="g-spark">${sparkline(vals, { w: 300, h: 80, label: "Guild XP per hour over 24 hours" + (now !== null ? ", now " + n(now) : "") })}</div><div class="g-axis"><span>24h ago</span><span>12h</span><span>now</span></div>` : state("unmeasured", "XP per hour is not measured", "No member has a level change on record in the window, so there is no rate to draw.")}
<details class="fold g-note"><summary>${s.data.measured} of ${s.data.members} members measured. How this is worked out</summary><p>${s.data.basis}</p></details>
</div>`;
}

function spreadCard(ctx) {
  const spread = model(ctx).levelSpread();
  if (!spread) return html`<div class="card g-card">${cardHead("Level spread", 2, "g-card-title")}${notMeasured()}</div>`;
  const { lo, hi, median: med } = spread;
  const bins = spread.bins.map((b) => ({ label: b.from + "-" + b.to, n: b.n, median: b.median, href: "#/members?guild=" + key(ctx) + "&lvl=" + b.from + "-" + b.to }));
  return html`<div class="card g-card">
<div class="g-card-head">${cardHead("Level spread", 2, "g-card-title")}<span class="muted">median ${med} | ${lo} to ${hi}</span></div>
${histogram(bins, { label: "Members by level, two levels a bar", unit: "member" })}
</div>`;
}

function cqCard(ctx, g) {
  const cq = g.class_quests;
  const rows = view.cqBlocked ? cq.rows.filter((q) => q.state === "blocked") : cq.rows;
  const row = (q) => {
    const blocked = q.state === "blocked";
    return html`<a class="g-row g-cq" href="${memberHref(q.member, "quests")}">
<i class="${blocked ? "ph-fill ph-hand-palm" : "ph ph-circle-dashed"}" data-gt="${blocked ? "warn" : "accent"}" aria-hidden="true"></i>
<span class="g-cq-body"><span class="g-cq-line"><span><b style="color:${classVar(q.class)}">${q.member}</b> <span class="muted">${q.quest || (q.quest_id ? "quest " + q.quest_id : q.walk_to || notMeasured("quest not recorded on its step"))}</span></span><span class="g-cq-state" data-gt="${blocked ? "warn" : "accent"}">${q.state}</span></span>
${blocked ? html`<span class="muted">${q.note}${q.at ? " | " + since(q.at) : ""}</span>` : ""}</span></a>`;
  };
  const first = rows.slice(0, CQ_SHOWN), rest = rows.slice(CQ_SHOWN);
  return html`<div class="card g-list g-cq-card">
<div class="g-list-head">${cardHead("Class quests", 2, "g-card-title")}<span class="muted">${n(cq.done)} done | ${cq.blocked} blocked | ${cq.open} in progress</span></div>
<div class="g-cq-chips"><button type="button" class="chip" data-cq="blocked" aria-pressed="${view.cqBlocked ? "true" : "false"}">Blocked only (${cq.blocked})</button><button type="button" class="chip" data-cq="all" aria-pressed="${view.cqBlocked ? "false" : "true"}">All</button></div>
${rows.length ? first.map(row) : html`<div class="g-row muted">${view.cqBlocked ? "No class quest is blocked." : "No class quest is in anybody's log."}</div>`}
${rest.length ? html`<details class="fold g-more"><summary>${plural(rest.length, "more class quest")}</summary>${rest.map(row)}</details>` : ""}
</div>`;
}

function lastWord(d) {
  if (d.inside) return { text: "inside now", tone: "accent" };
  if (d.last_at) return { text: since(d.last_at), tone: "" };
  return { text: "never", tone: "dim" };
}

function dungeonCard(ctx, g) {
  const clears = g.dungeons.reduce((a, d) => a + d.cleared, 0);
  return html`<div class="card g-list">
<div class="g-list-head">${cardHead("Dungeons, level order", 2, "g-card-title")}<span class="muted">${plural(clears, "clear")}, all time</span></div>
${g.dungeons.map((d) => {
    const last = lastWord(d);
    return html`<div class="g-row g-dun"><span>${d.place}</span><span class="muted g-lv">${levelsOf(d)}</span><span class="num"${d.cleared ? "" : raw(' data-gt="dim"')}>${d.cleared}x</span><span class="g-last" data-gt="${last.tone}">${last.text}</span></div>`;
  })}
</div>`;
}

function levelsOf(d) { return d.floor ? d.floor + "-" + d.ceiling : "levels not measured"; }

function deathsCard(ctx, g) {
  const d = g.deaths;
  const ghosts = d.ghosts.map((x) => html`<div class="g-row g-death"><i class="ph-fill ph-ghost" aria-hidden="true"></i><span class="g-grow">${member({ name: x.name, cls: model(ctx).classOf(x.name) })} is a ghost${x.killer ? ": killed by " + x.killer : ""}${x.where ? " in " + x.where : ""}</span><span class="muted">${x.at ? since(x.at) : "now"}</span></div>`);
  const killers = d.killers.map((k) => html`<div class="g-row g-death"><i class="ph ph-skull" aria-hidden="true"></i><span class="g-grow">${k.killer || "The world"} killed ${plural(k.members, "member")}, ${plural(k.n, "time")} in 24h</span></div>`);
  return html`<div class="card g-list">
<div class="g-list-head">${cardHead("Deaths and ghosts", 2, "g-card-title")}<span class="muted">${n(d.total)} deaths in 24h | ${d.ghosts.length} ${d.ghosts.length === 1 ? "ghost" : "ghosts"} now</span></div>
${ghosts}${killers}
${!ghosts.length && !killers.length ? html`<div class="g-row muted">Nobody died in the last 24 hours.</div>` : ""}
</div>`;
}

// ---- readiness ----------------------------------------------------------------
// The strip the guild page never had: what the Raid page knows about this
// guild's Molten Core seats (/api/v2/raidteams), said once at the top of
// Progress. A seat the read leaves open stays open here too.

const ROLE_COUNT_WORD = { tank: "tanks", healer: "healers", dps: "damage" };
const GAP_WORD = [["tanks", "tank"], ["healers", "healer"], ["damage", "damage"]];

function readiness(ctx, g) {
  const head = html`<div class="g-card-head">${cardHead("Raid readiness", 2, "g-card-title")}<a class="g-ready-link" href="${"#/raid/mc/" + key(ctx)}">Full raid page</a></div>`;
  const t = peek(P.teams(ctx));
  if (!t.data) return html`<div class="card g-card g-ready">${head}${pendingRead(t, 1) || notMeasured("raid readiness is not measured")}</div>`;
  const groups = t.data.seats || [];
  const all = groups.flat();
  if (!all.length) return html`<div class="card g-card g-ready">${head}${notMeasured("raid readiness is not measured")}</div>`;
  const filled = all.filter((s) => s.name);
  const open = all.length - filled.length;
  const formed = groups.filter((grp) => grp.length && grp.every((s) => s.name)).length;
  const byRole = { tank: 0, healer: 0, dps: 0 };
  filled.forEach((s) => { if (s.seat in byRole) byRole[s.seat] += 1; });
  const roleLine = ["tank", "healer", "dps"].map((r) => ROLE_COUNT_WORD[r] + " " + byRole[r]).join(" | ");
  const gaps = t.data.gaps || {};
  const gapParts = GAP_WORD.filter(([k]) => gaps[k]).map(([k, w]) => gaps[k] + " " + w + (gaps[k] === 1 ? " seat" : " seats") + " open");
  const seatsLine = open
    ? html`${filled.length} of ${all.length} seats filled | ${roleLine}${gapParts.length ? html` | <span data-gt="bad">${gapParts.join(", ")}</span>` : ""}`
    : html`${all.length} seats, all filled | ${roleLine}`;
  const levels = model(ctx).levels();
  const atCap = levels.filter((l) => l >= 60).length;
  const members = t.data.members || {};
  let weakest = null;
  groups.forEach((grp, i) => {
    const lv = grp.filter((s) => s.name && members[s.name] && members[s.name].level != null).map((s) => members[s.name].level);
    if (!lv.length) return;
    const low = Math.min(...lv);
    if (!weakest || low < weakest.low) weakest = { group: i + 1, low };
  });
  return html`<div class="card g-card g-ready">${head}
<div class="g-ready-row"><span>At cap (level 60)</span><span class="num">${atCap} of ${g.count}</span></div>
<div class="g-ready-bar" aria-hidden="true"><span style="width:${g.count ? Math.round((100 * atCap) / g.count) : 0}%"></span></div>
<div class="g-ready-row"><span>Raid groups formed</span><span class="num">${formed} formed | ${plural(open, "seat")} open</span></div>
<div class="g-ticks" aria-hidden="true">${groups.map((grp) => grp.map((s) => html`<i${s.name ? raw(' class="on"') : ""}></i>`))}</div>
<div class="g-ready-line">${seatsLine}</div>
${weakest ? html`<div class="g-ready-row"><span>Weakest group</span><span${weakest.low < 60 ? raw(' data-gt="warn"') : ""}>Group ${weakest.group}, lowest member ${weakest.low}</span></div>` : ""}
</div>`;
}

// The vault, summed on the guild's own page: its gold, its fullest tab and
// its size, with the way into the bank carrying this guild in the URL.
function bankCard(ctx, g) {
  const head = html`<div class="g-list-head">${cardHead(html`Guild bank, ${g.guild} vault`, 2, "g-card-title")}</div>`;
  const link = html`<a href="${"#/economy/bank?guild=" + key(ctx)}">Open the guild bank</a>`;
  const b = peek(P.bank(ctx));
  if (!b.data) return html`<div class="card g-list g-bank">${head}${pendingRead(b, 1) || notMeasured("the guild bank is not measured")}</div>`;
  const bank = b.data;
  const tabs = (bank.tabs || []).filter(Boolean);
  if (!tabs.length) return html`<div class="card g-list g-bank">${head}<div class="g-row muted">${bank.note || "The guild has not bought a bank tab yet."}</div><div class="g-row">${link}</div></div>`;
  const stacks = tabs.reduce((n, t) => n + (t.used || 0), 0);
  const fullest = tabs.reduce((a, t) => ((t.used || 0) / (t.total || 1) > (a.used || 0) / (a.total || 1) ? t : a), tabs[0]);
  const copper = Number((bank.money || {}).gold || 0) * 10000 + Number((bank.money || {}).silver || 0) * 100 + Number((bank.money || {}).copper || 0);
  return html`<div class="card g-list g-bank">${head}
<div class="g-row"><span class="g-grow">${gold(copper)} | fullest tab: ${fullest.name}, ${fullest.used} of ${fullest.total} | ${plural(stacks, "stack")} in ${plural(tabs.length, "tab")}</span></div>
<div class="g-row">${link}</div></div>`;
}

function stuckCard(ctx, g) {
  const stRead = peek(P.stuck());
  const head = (aside) => html`<div class="g-list-head">${cardHead("Stuck and blockers", 2, "g-card-title")}${aside ? html`<span class="muted">${aside}</span>` : ""}</div>`;
  if (!ready(stRead) || !Array.isArray(stRead.data.members)) {
    const wait = pendingRead(stRead, 1);
    return html`<div class="card g-list g-stuck-card">${head("")}${wait || html`<div class="g-row muted">Stuck members ${notMeasured()}.</div>`}</div>`;
  }
  const mine = guildStuckMembers(g, stRead);
  if (!mine.length) {
    return html`<div class="card g-list g-stuck-card">${head("0 stuck now")}<div class="g-row muted">Nobody in ${g.guild} is stuck right now.</div></div>`;
  }
  const now = stRead.data.checked_at || g.now || undefined;
  const facts = reportFacts({ guild: g, stuck: stRead.data, now });
  const top = facts.topBlocker;
  const topText = top
    ? "Top blocker: " + top.reason + " (" + plural(top.members, "member") + (top.memberHours ? ", " + top.memberHours.toFixed(1) + "h" : "") + ")"
    : plural(mine.length, "member") + " stuck";
  const rm = rosterModel(peek(P.roster()));
  const rows = mine.map((m) => {
    const info = rm.ready ? rm.member(m.name) : null;
    const cls = model(ctx).classOf(m.name) || (info && info.class) || "";
    const zone = info && info.zone ? String(info.zone).trim() : "";
    const reason = String(m.blocker || m.step || "").trim() || "Reason not recorded";
    const note = stuckNoteText(m.note);
    const age = ageOf(m.since, now);
    const waited = age === null ? notMeasured() : duration(age);
    return html`<div class="g-row g-stuck"><i class="ph-fill ph-hand-palm" data-gt="warn" aria-hidden="true"></i><span class="g-stuck-body"><span class="g-stuck-line"><span>${member({ name: m.name, cls })}${zone ? html` <span class="muted">in ${zone}</span>` : ""}</span><span class="g-when" data-gt="${age === null ? "dim" : "warn"}">${waited}</span></span><span class="g-stuck-reason">${reason}</span>${note ? html`<span class="muted g-stuck-note">Note: ${note}</span>` : ""}</span></div>`;
  });
  return html`<div class="card g-list g-stuck-card">${head(topText)}${rows}</div>`;
}

function progress(ctx, g) {
  return html`${readiness(ctx, g)}${kpis(ctx, g)}
<div class="g-two">${stuckCard(ctx, g)}${deathsCard(ctx, g)}</div>
<div class="g-two">${cqCard(ctx, g)}${dungeonCard(ctx, g)}</div>
<div class="g-two">${xpCard(ctx)}${spreadCard(ctx)}</div>
${bankCard(ctx, g)}`;
}

// ---- runs ---------------------------------------------------------------------

function mine(ctx, list) { return (list || []).filter((r) => r.guild === gname(ctx)); }

function upsByMap(upsRead) {
  if (!Array.isArray(upsRead.data)) return null;
  const byMap = new Map();
  upsRead.data.forEach((x) => {
    let list = byMap.get(x.map_id);
    if (!list) {
      list = [];
      byMap.set(x.map_id, list);
    }
    list.push(x);
  });
  return byMap;
}

function upRow(x) {
  const at = x.now ? "" : " at " + x.req;
  return html`<div class="g-up">${item({ entry: x.item.entry, name: x.item.name, quality: x.item.quality, icon: x.item.icon })}<span class="muted">${x.boss}</span><a href="${memberHref(x.member, "upgrades")}" class="g-up-who">${x.member}, ${x.slot}${at}</a><span class="g-up-gain">+${x.gain} iLvl</span></div>`;
}

function pathRow(ctx, g, d, med, upsRead, byMap) {
  const ups = d.map_id !== null && byMap ? (byMap.get(d.map_id) || []) : null;
  const last = lastWord(d);
  const opens = med !== null && d.floor && med < d.floor;
  let upsText, upsTone = "dim";
  if (ups === null) upsText = upsRead.error ? "upgrades not measured" : "reading upgrades";
  else if (ups.length) {
    upsText = plural(ups.length, "upgrade") + " for the family: " + [...new Set(ups.map((x) => x.member))].join(", ");
    upsTone = "accent";
  } else upsText = opens ? "opens at median level " + d.floor : "no upgrades for the family";
  const shared = /\(/.test(d.place) ? html`<div class="g-up-note muted">Drops are read for the whole dungeon, every wing.</div>` : "";
  const cells = html`<span class="g-name">${d.place}</span><span class="muted g-lv">${levelsOf(d)}</span><span class="num"${d.cleared ? "" : raw(' data-gt="dim"')}>${d.cleared}x</span><span class="g-ups" data-gt="${upsTone}">${upsText}</span><span class="g-last" data-gt="${last.tone}">${last.text}</span>`;
  const hot = d.inside ? " g-hot" : "";
  if (!ups || !ups.length) return html`<div class="g-path-row${hot}"><span class="g-caret" aria-hidden="true"></span>${cells}</div>`;
  const id = "path-" + d.keyword;
  return html`<details class="g-path${hot}" data-path="${d.keyword}"${view.open.has(d.keyword) ? raw(" open") : ""}><summary class="g-path-row" id="${id}"><i class="ph ph-caret-right g-caret" aria-hidden="true"></i>${cells}</summary><div class="g-ups-list">${shared}${ups.map(upRow)}</div></details>`;
}

// A phone's way down a long tab: one row of buttons, each scrolling its
// section into view. Desktop keeps the whole tab on one screen and never
// sees the row (guild.css shows it under the phone breakpoint only).
const jumpRow = (items) => html`<nav class="g-jump" aria-label="Sections on this tab">${items.map(([id, label]) => html`<button type="button" class="chip" data-jump="${id}">${label}</button>`)}</nav>`;

function runsTab(ctx, g) {
  const gr = peek(P.runs());
  const upsRead = peek(P.ups(ctx));
  const tl = peek(P.timeline());
  const checked = gr.at ? "Checked " + since(fromClock(gr.at)) + "." : "";
  let now = pendingRead(gr, 1), done = now;
  if (gr.data) {
    const out = mine(ctx, gr.data.active);
    const back = mine(ctx, gr.data.recent);
    now = out.length ? html`<div class="g-cards">${out.map((r) => runCard(r))}</div>` : state("empty", "No group from " + gname(ctx) + " is out right now.", checked);
    done = back.length ? html`<div class="g-cards">${back.map((r) => runCard(r, { done: true }))}</div>` : state("empty", "No group from " + gname(ctx) + " has come back in the recent runs.", checked);
  }
  const learned = model(ctx).learned();
  const med = model(ctx).medianLevel();
  const byMap = upsByMap(upsRead);
  return html`
${jumpRow([["g-sec-out", "Out now"], ["g-sec-seats", "Seats"], ["g-sec-back", "Came back"], ["g-sec-learned", "Learned"], ["g-sec-path", "Path"], ["g-sec-timelines", "Timelines"]])}
<section class="section" id="g-sec-out">${sectionHead("01", "Groups out now")}${now}</section>
<section class="section" id="g-sec-seats">${sectionHead("02", "Tanks and healers ready, by dungeon")}${seatsSection(ctx)}</section>
<section class="section" id="g-sec-back">${sectionHead("03", "How they came back")}${done}</section>
<section class="section" id="g-sec-learned">${sectionHead("04", "What the guild has learned")}
${learned.length ? html`<div class="card g-list g-narrow">${learned.map((d) => html`<div class="g-row g-learn"><span class="g-learn-what"><span class="g-name">${d.place}</span><span class="muted">${lesson(d)}</span></span><span class="muted">${tally(d)}</span><span class="muted g-best">${d.best_seconds ? "best " + duration(d.best_seconds) : "no clear yet"}</span></div>`)}</div>` : state("empty", "Nothing learned yet: no run of " + gname(ctx) + " has gone in.")}
</section>
<section class="section" id="g-sec-path">${sectionHead("05", "The path, in level order")}
<p class="muted g-lede">Run in this order: each dungeon opens when the median level of the guild reaches its floor. Open a row to see each drop that beats what ${family(ctx)}'s family wears, who it is for and from which boss.</p>
${g.family && g.family !== family(ctx) ? state("stale", "This guild's family reads as " + g.family + "'s here", "The upgrades below are for " + family(ctx) + "'s family.") : ""}
<div class="card g-list g-pathlist">${g.dungeons.map((d) => pathRow(ctx, g, d, med, upsRead, byMap))}</div>
</section>
<section class="section" id="g-sec-timelines">${sectionHead("06", "Run timelines", tl.data ? tl.data.line : "")}${timelines(ctx, tl)}</section>`;
}

// Carry-ready tanks and healers per door (seatmeter.bench, #784): a door seats
// a group only while both counts are above zero.
function seatsSection(ctx) {
  const r = peek(P.seats());
  if (!r.data) return r.error ? state("stale", "The seat read did not answer", "") : pendingRead(r, 1);
  const mineSeats = (r.data.guilds || []).find((x) => x.guild === gname(ctx));
  if (!mineSeats || !mineSeats.doors.length) return state("empty", "No seat count for " + gname(ctx) + " yet.");
  return html`<div class="card g-list">
<div class="g-list-head">${cardHead("Ready to carry, by dungeon", 3, "g-card-title")}<span class="muted">tank | healer</span></div>
${mineSeats.doors.map((d) => html`<div class="g-row g-dun"><span>${d.place}</span><span class="muted g-lv">${d.floor}-${d.ceiling}, carry at ${d.carry_floor}</span><span class="num"${d.tanks ? "" : raw(' data-gt="bad"')}>${plural(d.tanks, "tank")}</span><span class="num"${d.healers ? "" : raw(' data-gt="bad"')}>${plural(d.healers, "healer")}</span></div>`)}
</div>`;
}

function tally(d) {
  return d.cleared + (d.cleared === 1 ? " clear" : " clears") + " of " + plural(d.runs, "run") + (d.wiped ? ", " + plural(d.wiped, "wipe") : "");
}

function lesson(d) {
  if (!d.lesson) return "nothing went wrong often enough to learn from";
  return d.lesson.outcome + " " + d.lesson.n + "x" + (d.lesson.why ? ": " + d.lesson.why : "");
}

// The post-run report (mod-overseer#152): the same lines the bridge posted to
// Discord for this run id, from the same read, so the two cannot disagree.
function runReport(rep) {
  if (!rep || !rep.lines || !rep.lines.length) return "";
  return html`<div class="g-steps g-tl-report" aria-label="${"Run report " + rep.run_id}">${rep.lines.map((l, i) => html`<div class="g-step" data-gt="${i === 0 && rep.wipe ? "bad" : ""}"><span>${l}</span></div>`)}</div>`;
}

function timelines(ctx, tl) {
  const wait = pendingRead(tl, 2);
  if (wait) return wait;
  const fam = (tl.data.families || []).find((f) => f.title === family(ctx));
  if (!fam || !(fam.runs || []).length) return state("empty", "No run of " + family(ctx) + "'s family in the last 14 days.");
  return html`<p class="muted g-lede">${family(ctx)}'s family. ${fam.line || ""}</p><div class="g-timelines">${fam.runs.map((r) => html`<div class="card g-timeline"><span class="g-name">${r.title}</span><span class="muted">${r.line}</span>${r.cause ? html`<span class="g-tl-cause">${r.cause}</span>` : ""}${runReport(r.report)}${clipLink(r)}${clipLinks(r)}<div class="g-steps">${(r.events || []).map((e) => html`<div class="g-step" data-gt="${e.tone || ""}"><span class="g-step-t">${e.at}</span><span>${e.line}</span></div>`)}</div></div>`)}</div>`;
}

// ---- chronicle ----------------------------------------------------------------

// Run outcomes that do not read after "The run".
const RUN_SAID = { "not entered": "never went in", refused: "was refused", lost: "was lost" };

function feedItems(ctx) {
  const c = peek(P.chronicle(ctx));
  const loot = peek(P.loot());
  const items = c.data ? c.data.items.slice() : [];
  if (loot.data) {
    (loot.data.stories || []).filter((s) => s.guild === gname(ctx)).forEach((s) => {
      items.push({ kind: "loot", at: toSeconds(s.at), text: s.line, item: s.item, clip: s.clip, clip_note: s.clip_note });
    });
  }
  achItems(peek(P.achievements(ctx))).forEach((a) => {
    items.push({ kind: "achievement", at: a.earned_at, text: a.title, ach: a, notable: notable(a) });
  });
  items.sort((a, b) => (b.at || 0) - (a.at || 0));
  return items;
}

// All shows every kind, but of the announcer's achievements only the notable
// ones (gold, and a guild's firsts): the rest are under Achievements.
function inAll(x) { return x.kind !== "achievement" || x.notable; }

const FEED_ICON = {
  level: ["ph-fill ph-arrow-fat-up", "gold"], first_kill: ["ph-fill ph-crown-simple", "gold"], clear: ["ph-fill ph-trophy", "gold"],
  run: ["ph ph-door-open", "warn"], loot: ["ph-fill ph-sword", "accent"], death: ["ph ph-skull", "bad"],
};

// A loot sentence from the server, with the item link drawn where the sentence
// names the item. The search starts after the subject so that a character whose
// name holds the item's name cannot take the link.
function lootLine(line, it) {
  const at = it.name ? line.indexOf(it.name, line.indexOf(" ")) : -1;
  if (at < 0) return html`${item(it)} <span>${line}</span>`;
  return html`${line.slice(0, at)}${item(it)}${line.slice(at + it.name.length)}`;
}

function feedRow(ctx, x) {
  const seen = fromClock(ctx.previousVisit);
  const fresh = seen && x.at && x.at > seen;
  if (x.kind === "achievement") return achRow(x.ach, { fresh, cls: (n) => model(ctx).classOf(n) });
  const [icon, tone] = FEED_ICON[x.kind] || ["ph ph-circle", ""];
  const body = x.kind === "loot" && x.item
    ? lootLine(x.text, x.item)
    : x.run ? html`<a href="${runHref({ id: x.run })}" class="g-feed-link">${x.text}</a>` : x.text;
  return html`<div class="g-row g-feed"><i class="${icon}" data-gt="${tone}" aria-hidden="true"></i><span class="g-grow">${body}${clipLink(x)}${clipLinks(x)}</span>${fresh ? html`<span class="tag tag-accent">New</span>` : ""}<span class="muted g-when">${since(x.at)}</span></div>`;
}

// An empty filter: the achievements read may still be on its way, or have
// failed, which is not the same as nothing earned.
function emptyFeed(ctx, days) {
  const a = peek(P.achievements(ctx));
  if (view.kind === "achievements") {
    const wait = pendingRead(a, 1);
    if (wait) return wait;
    return html`<div class="g-row muted">Nothing earned in the windows the announcer reads. ${a.data.basis}</div>`;
  }
  return html`<div class="g-row muted">Nothing of this kind in the last ${days} days.</div>`;
}

function feed(ctx) {
  const c = peek(P.chronicle(ctx));
  const wait = pendingRead(c, 2);
  if (wait) return wait;
  const all = feedItems(ctx);
  const kinds = FEED_KINDS.find((k) => k[0] === view.kind) || FEED_KINDS[0];
  const pick = (ks) => (ks ? all.filter((x) => ks.includes(x.kind)) : all.filter(inAll));
  const list = pick(kinds[2]);
  const chips = FEED_KINDS.map(([k, label, ks]) => html`<button type="button" class="chip g-filter" data-kind="${k}" aria-pressed="${k === view.kind ? "true" : "false"}">${label} <span class="muted">${pick(ks).length}</span></button>`);
  const shown = list.slice(0, view.shown);
  return html`<div class="row g-filters" role="group" aria-label="Show">${chips}</div>
<div class="card g-list" id="g-feed">${shown.map((x) => feedRow(ctx, x))}
${list.length ? "" : emptyFeed(ctx, c.data.days)}
${list.length > shown.length ? html`<div class="g-row"><button type="button" class="btn btn-ghost" data-more="feed">Show ${Math.min(FEED_PAGE, list.length - shown.length)} more of ${list.length - shown.length}</button></div>` : ""}
</div>`;
}

function rightNow(ctx) {
  const gr = peek(P.runs());
  const rc = peek(P.recap());
  const sp = peek(P.camera());
  const op = peek(P.operator());
  const out = gr.data ? mine(ctx, gr.data.active) : [];
  const cards = out.map((r) => html`<div class="card g-now stretch-card"><a class="g-name stretch-link" href="${runHref(r)}" data-run="${r.id}">${gname(ctx)} ${r.state === "queued" ? "is queued for" : "is in"} ${r.place}: ${r.bosses_total ? r.bosses_done + " of " + r.bosses_total + " bosses down" : "bosses not measured"}, ${plural(r.deaths || 0, "death")}${r.seconds_inside ? ", " + duration(r.seconds_inside) + " inside" : ""}.</a>${seatChips(r)}${r.state === "queued" ? "" : watchControl(r, sp, op)}</div>`);
  const live = rc.data && rc.data.live && rc.data.family === family(ctx) ? recapCard(ctx, rc.data) : "";
  const camera = watchStage(sp, gr.data ? gr.data.active : []);
  if (!cards.length && !live) {
    if (!gr.data) return pendingRead(gr, 1);
    return html`${camera}${state("empty", "Nobody from " + gname(ctx) + " is inside a dungeon right now.", gr.at ? "Checked " + since(fromClock(gr.at)) + "." : "")}`;
  }
  return html`${camera}${live}${cards}`;
}

function recapCard(ctx, r) {
  const p = r.progress || {};
  const down = new Set(p.down || []);
  const bosses = (r.board && r.board.bosses) || [];
  const next = bosses.find((b) => !down.has(b.name));
  const wanted = [];
  bosses.forEach((b) => (b.drops || []).forEach((d) => { if ((d.wanted_by || []).length) wanted.push(d); }));
  return html`<div class="card g-recap">
<span class="g-name">${family(ctx)}'s family: ${r.headline}</span>
<span class="muted">${[r.party_line, p.line, r.deaths_line].filter(Boolean).join(" | ")}</span>
${bosses.length ? html`<div class="g-bosses">${bosses.map((b) => {
    const st = down.has(b.name) ? "down" : b === next ? "next" : "alive";
    const icon = st === "down" ? "ph-fill ph-check-circle" : st === "next" ? "ph ph-arrow-circle-right" : "ph ph-circle";
    return html`<span class="g-boss" data-state="${st}"><i class="${icon}" aria-hidden="true"></i>${b.name}</span>`;
  })}</div>` : ""}
${wanted.length ? html`<details class="fold"><summary>What could drop in here, and who it would suit</summary>${wanted.map((d) => html`<div class="g-row g-drop">${item(d)}<span class="muted">${d.verdict_line || ""}</span></div>`)}</details>` : ""}
</div>`;
}

function lootSection(ctx) {
  const l = peek(P.loot());
  const wait = pendingRead(l, 2);
  if (wait) return { loot: wait, council: wait };
  const stories = (l.data.stories || []).filter((s) => s.guild === gname(ctx)).slice(0, 12);
  const loot = html`<div class="card g-list">${stories.length ? stories.map((s) => html`<div class="g-row g-loot"><span class="g-loot-top"><span>${lootLine(s.line, s.item)}</span><span class="muted g-when">${since(s.at)}</span></span>${clipLink(s)}</div>`) : html`<div class="g-row muted">${l.data.empty || "No notable loot yet."}</div>`}</div>
<details class="fold"><summary>How this is worked out</summary><p class="muted g-basis">${l.data.basis || ""}</p></details>`;
  const c = l.data.council || {};
  const awards = (c.awards || []).filter((a) => a.family === family(ctx)).slice(0, 12);
  const council = html`<div class="card g-list">${awards.length ? awards.map((a) => html`<div class="g-row g-loot"><span class="g-loot-top"><span>${item({ entry: a.item_entry, name: a.item_name, quality: a.quality })} <span class="muted">to</span> ${a.to ? member({ name: a.to }) : "nobody"}</span><span class="muted g-when">${since(a.at)}</span></span><span class="muted">${a.reason || a.outcome || ""}</span></div>`) : html`<div class="g-row muted">${c.empty || "The loot council has not handed anything out."}</div>`}</div>`;
  return { loot, council };
}

function sittings(ctx) {
  const c = peek(P.council());
  const wait = pendingRead(c, 1);
  if (wait) return wait;
  const f = (c.data.families || []).find((x) => x.family === family(ctx));
  if (!f) return state("unmeasured", family(ctx) + "'s family has no council on record.");
  const k = f.consensus;
  if (!k) return state("empty", f.note || f.quiet || f.undecided || "No sitting on record.");
  return html`<div class="card g-sitting">
<div class="g-card-head"><span class="g-name">${f.title}</span><span class="muted">sat ${since(k.at)}</span></div>
<span class="tag tag-outline g-label">${k.label}</span>
<span>${k.decision}</span>
${k.who_line ? html`<span class="muted">${k.who_line}</span>` : ""}
${(k.older || []).length ? html`<ul class="g-carried">${k.older.map((x) => html`<li>${x}</li>`)}</ul>` : ""}
<span><span class="muted">Next:</span> ${k.next_line || notMeasured()}</span>
</div>`;
}

// Chat lines carry the game's item links: |cffxxxxxx|Hitem:N:...|h[Name]|h|r.
function said(text) {
  const re = /\|c[0-9a-fA-F]{8}\|Hitem:(\d+)[^|]*\|h\[([^\]]*)\]\|h\|r/g;
  const t = String(text || "");
  const out = [];
  let at = 0, m;
  while ((m = re.exec(t)) !== null) {
    if (m.index > at) out.push(t.slice(at, m.index));
    out.push(item({ entry: Number(m[1]), name: m[2] }));
    at = m.index + m[0].length;
  }
  if (at < t.length) out.push(t.slice(at));
  return out;
}

// The ask's state (open, filled, ran, expired, cancelled) as a tag on every
// ask, answered or not (#570): the answers line alone hid it once anyone replied.
const ASK_TONE = { open: "accent", filled: "ok", ran: "ok", expired: "warn", cancelled: "bad" };
function askBadge(st) {
  return st ? html`<span class="tag g-run-tag g-ask-state" data-gt="${ASK_TONE[st] || "dim"}">${st}</span>` : "";
}

function chat(ctx) {
  const c = peek(P.chat(ctx));
  const wait = pendingRead(c, 2);
  if (wait) return wait;
  const asks = c.data.asks || [];
  if (!asks.length) return state("empty", "Nobody in " + gname(ctx) + " has asked for anything yet.");
  const row = (a) => {
    const answers = a.answers || [];
    const out = a.run ? html`<a href="${runHref(a.run)}">${a.run.outcome ? "The run " + (RUN_SAID[a.run.outcome] || runState({ ...a.run, run_state: a.run.outcome }).text) : "The run is " + (a.run.state || "on")}${a.run.bosses_total ? ", " + a.run.bosses_done + " of " + a.run.bosses_total + " bosses" : ""}</a>` : "";
    return html`<div class="g-chat">
<div class="g-chat-top"><span>${member({ name: a.asker })} <span class="g-said">${said(a.said)}</span></span><span class="g-chat-meta">${askBadge(a.state)}<span class="muted g-when">${since(a.created_at)}</span></span></div>
<div class="g-answers">${answers.length ? answers.map((x) => html`<span>${member({ name: x.member })}: ${said(x.said)}</span>`) : html`<span data-gt="warn">${a.state === "open" ? "No answer yet." : "No answer: the ask " + a.state + "."}</span>`}${out}</div>
</div>`;
  };
  const first = asks.slice(0, CHAT_SHOWN), rest = asks.slice(CHAT_SHOWN);
  return html`<div class="card g-list g-narrow">${first.map(row)}${rest.length ? html`<details class="fold g-more"><summary>${plural(rest.length, "older ask")}</summary>${rest.map(row)}</details>` : ""}</div>`;
}

function chronicleTab(ctx) {
  const ls = lootSection(ctx);
  return html`
${jumpRow([["g-sec-now", "Now"], ["g-sec-done", "Done"], ["g-sec-loot", "Loot"], ["g-sec-council", "Council"], ["g-sec-sittings", "Sittings"], ["g-sec-chat", "Chat"], ["g-sec-clips", "Clips"], ["g-sec-journeys", "Journeys"]])}
<section class="section" id="g-sec-now">${sectionHead("01", "What is happening right now")}${rightNow(ctx)}</section>
<section class="section" id="g-sec-done">${sectionHead("02", "What they have done", "New since your last visit is tagged")}${feed(ctx)}</section>
<div class="g-two g-two-wide">
<section class="section" id="g-sec-loot">${sectionHead("03", "Notable loot, and where it went")}${ls.loot}</section>
<section class="section" id="g-sec-council">${sectionHead("04", "The loot council: who got what, and why")}${ls.council}</section>
</div>
<section class="section" id="g-sec-sittings">${sectionHead("05", "The council: last sitting, what it carried, where next")}${sittings(ctx)}</section>
<section class="section" id="g-sec-chat">${sectionHead("06", "Guild chat: asks and answers")}${chat(ctx)}</section>
<section class="section" id="g-sec-clips">${sectionHead("07", "Clips", "Saved moments, newest first")}${clipShelf(peek(P.clips()))}</section>
<section class="section" id="g-sec-journeys">${sectionHead("08", "Epic journeys", "Each epic copy: drop, roll, council, hand-overs, ending")}${journeysSection(peek(P.journeys(ctx)), ctx.query.who || "")}</section>`;
}

// ---- the view -------------------------------------------------------------------

export default {
  css: ["views/guild.css", ACH_CSS, CLIPS_CSS, JOURNEYS_CSS, WATCH_CSS],
  every: 30000,
  reads: (ctx) => (TAB_READS[ctx.params.tab] || TAB_READS.progress).map((k) => P[k](ctx)),
  title: (ctx) => gname(ctx) + (ctx.params.tab === "progress" ? "" : " " + ctx.params.tab),
  render(ctx) {
    const hashPath = ctx.hash.split("?")[0];
    if (view.hash !== hashPath) {
      view.hash = hashPath;
      view.shown = FEED_PAGE;
      view.kind = FEED_KINDS.some((k) => k[0] === ctx.query.kind) ? ctx.query.kind : "all";
      view.cqBlocked = ctx.query.cq === "blocked";
    } else if (ctx.query.cq !== undefined) {
      // The blocked tile links here from this same page: the path does not
      // change, but the filter in the URL does.
      view.cqBlocked = ctx.query.cq === "blocked";
    }
    const g = peek(P.guild(ctx));
    const wait = pendingRead(g, 3);
    if (wait) return html`${header(ctx, g)}${wait}`;
    const body = ctx.params.tab === "runs" ? runsTab(ctx, g.data) : ctx.params.tab === "chronicle" ? chronicleTab(ctx) : progress(ctx, g.data);
    return html`${header(ctx, g)}${body}`;
  },
  after(main, ctx) {
    bindRunCards(main, () => window.matchMedia("(max-width: 759.98px)").matches);
    bindClips(main);
    bindWatch(main);
    bindJourneys(main);
    bindHistogram(main);
    main.querySelectorAll("[data-jump]").forEach((b) => b.addEventListener("click", () => {
      const el = main.querySelector("#" + b.getAttribute("data-jump"));
      if (el) jumpToTarget(el);
    }));
    const redrawCq = () => {
      const card = main.querySelector(".g-cq-card");
      const g = peek(P.guild(ctx));
      if (!card || !g.data) return;
      const holder = document.createElement("div");
      // nosemgrep: elder-js-unescaped-html-sink - cqCard builds with the html tag (app/ui.js), which escapes every value not already Safe
      holder.innerHTML = cqCard(ctx, g.data).s;
      card.replaceWith(holder.firstElementChild);
      bindCq();
    };
    const bindCq = () => {
      main.querySelectorAll("[data-cq]").forEach((b) => b.addEventListener("click", () => {
        view.cqBlocked = b.getAttribute("data-cq") === "blocked";
        history.replaceState(null, "", view.hash + (view.cqBlocked ? "?cq=blocked" : ""));
        redrawCq();
        const now = main.querySelector('[data-cq="' + (view.cqBlocked ? "blocked" : "all") + '"]');
        if (now) now.focus({ preventScroll: true });
      }));
    };
    bindCq();
    main.querySelectorAll("details[data-path]").forEach((d) => {
      d.addEventListener("toggle", () => {
        if (d.open) view.open.add(d.getAttribute("data-path"));
        else view.open.delete(d.getAttribute("data-path"));
      });
    });
    const redrawFeed = () => {
      const box = main.querySelector("#g-feed");
      if (!box) return;
      const wrap = box.parentElement;
      const holder = document.createElement("div");
      holder.innerHTML = feed(ctx).s;
      wrap.querySelector(".g-filters").replaceWith(holder.querySelector(".g-filters"));
      box.replaceWith(holder.querySelector("#g-feed"));
      bindFeed();
    };
    const bindFeed = () => {
      main.querySelectorAll(".g-filter").forEach((b) => b.addEventListener("click", () => {
        const box = main.querySelector("#g-feed");
        const wrap = box && box.parentElement;
        view.kind = b.getAttribute("data-kind");
        view.shown = FEED_PAGE;
        const q = view.kind === "all" ? "" : "?kind=" + view.kind;
        history.replaceState(null, "", view.hash + q);
        redrawWithFocus(wrap || main, redrawFeed);
      }));
      const more = main.querySelector('[data-more="feed"]');
      if (more) more.addEventListener("click", () => {
        const box = main.querySelector("#g-feed");
        const wrap = box && box.parentElement;
        const prevShown = view.shown;
        view.shown += FEED_PAGE;
        redrawWithFocus(wrap || main, redrawFeed, {
          target: () => {
            const rows = main.querySelectorAll("#g-feed > .g-row");
            const row = rows[prevShown];
            return (row && (row.querySelector("a, button") || row)) || main.querySelector('[data-more="feed"]') || main.querySelector("#g-feed");
          },
        });
      });
    };
    bindFeed();
  },
  thumb(ctx) {
    return {
      label: "Guild",
      items: guilds().map((g) => ({ label: g.name, href: "#/guilds/" + g.slug + (ctx.params.tab === "progress" ? "" : "/" + ctx.params.tab), current: g.slug === key(ctx) })),
    };
  },
};

