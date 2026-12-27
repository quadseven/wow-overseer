// One member: #/m/<name>[/overview|/gear|/upgrades|/quests|/bags|/bank|/activity].
//
// The header comes from /api/v2/roster (level, class, guild, zone, state), and
// each tab reads only what it draws:
//   Overview   stuck card or current step, XP per hour, item level, gold,
//              bags, the level line of the last week and the latest commands
//              (/api/v2/activity, /api/armory/member, /api/client/bags,
//              /api/v2/series for XP per hour), and the achievements the
//              announcer has handed out (/api/v2/achievements); and the
//              member's own Molten Core readiness (/api/v2/raidteams of
//              its guild and its class quest chains, /api/v2/classchain)
//   Gear       the Character page (_character.js): the worn gear around the
//              turntable (/api/armory/member), the Molten Core readiness, the
//              live run (/api/v3/now), then Standing (/api/v2/training);
//              Upgrades is /api/v2/upgrades
//   Quests     the class quest chains (/api/v2/classchain) and the quest log
//              (/api/client/quests)
//   Inventory  the Bags and Bank pages (_inventory.js): 44px cells, the items
//              by kind (/api/client/bags, /api/client/bank) and the live run
//   Activity   every command and the realm's answer (/api/v2/activity)

import { html, raw, pageHead, readState, notMeasured, ready, pendingRead, state, classVar, iconUrl, sparkline, gold, plural, status, filterField, announceStatus } from "../ui.js";
import {
  liveQuery, setQuery, stateLabel, seg, paperdoll, bindTrees, cell, emptyCell,
  upgradesHead, upgradesControls, upgradesBody, upgradesFoot, bindUpgrades, coins,
} from "./_members.js";
import { mountModels } from "./_model.js";
import { charButton, notice as watchNotice, bind as bindWatch, CSS as WATCH_CSS, READ as WATCH_READ, OPERATOR as WATCH_OPERATOR } from "./_spectate.js";
import { byName, stuckFor } from "../models/roster.js";
import { nowSeconds } from "../models/time.js";
import { handoffFocus } from "../focus.js";
import { guildSlug } from "../families.js";
import { badgesCard, CSS as ACH_CSS } from "./_achievements.js";
import { characterGrid, runOf } from "./_character.js";
import { inventoryPage } from "./_inventory.js";
import { questPage } from "./_questpage.js";
import { changesPath, pageKey } from "../models/gearchanges.js";
import { bindMarkSeen, renderFeed } from "./gearchanges.js";
import { spellName, wowheadSpellUrl } from "../models/spelllookup.js";
import { CORE_LEVEL, coreReady } from "../models/core.js";

const TABS = [["overview", "Overview"], ["gear", "Character"], ["quests", "Quests"], ["bags", "Inventory"], ["activity", "Activity"]];
const NOW_READ = "/api/v3/now";
const TAB_OF = { upgrades: "gear", bank: "bags" };

// The raid lineup of a member's guild, or "" for a guild that raises none.
function teamsPath(roster, guild) {
  return (roster.raid_guilds || []).includes(guild) ? "/api/v2/raidteams?guild=" + encodeURIComponent(guild.toLowerCase()) : "";
}

function q(name) { return "?name=" + encodeURIComponent(name); }

// The reads and tabs below are also the Now tiles' panels (now/panel.js).
export function readsFor(name, tab) {
  const n = q(name);
  switch (tab) {
    case "gear": return ["/api/armory/member" + n, "/api/v2/training" + n, changesPath(pageKey(name), name)];
    case "upgrades": return ["/api/v2/upgrades" + n];
    case "quests": return ["/api/v2/classchain" + n, "/api/client/quests" + n];
    case "bags": return ["/api/client/bags" + n];
    case "bank": return ["/api/client/bank" + n];
    case "activity": return ["/api/v2/activity" + n];
    default: return ["/api/v2/activity" + n, "/api/armory/member" + n, "/api/client/bags" + n, "/api/v2/series" + n, "/api/v2/achievements" + n, "/api/v2/classchain" + n];
  }
}

function href(name, tab) { return "#/m/" + encodeURIComponent(name) + (tab && tab !== "overview" ? "/" + tab : ""); }

function raceIcon(m) {
  if (!m.race) return "";
  return "achievement_character_" + m.race.toLowerCase().replace(/[^a-z]/g, "") + "_" + (m.gender === "female" ? "female" : "male");
}

function joinParts(parts, sep) {
  const out = [];
  parts.forEach((p, i) => {
    if (i) out.push(sep);
    out.push(p);
  });
  return out;
}

function headerStatus(m) {
  if (m.stuck) {
    const step = m.step || notMeasured("step not measured");
    const blocker = m.blocker || notMeasured("blocker not measured");
    return { summary: html`Stuck on ${step}: ${blocker}`, tone: "warn" };
  }
  const step = m.step || notMeasured();
  const tone = m.life === "dead" || m.life === "ghost" ? "bad" : m.online ? "ok" : "";
  return { summary: html`Current step: ${step}${m.blocker ? " | " + m.blocker : ""}`, tone };
}

function header(m, checkedAt, cam) {
  const icon = raceIcon(m);
  const { summary, tone } = headerStatus(m);
  const title = html`${icon ? html`<img class="pf-race" src="${iconUrl(icon)}" alt="${m.race}" width="48" height="48">` : ""}<span style="color:${classVar(m.class)}">${m.name}</span>`;
  const aside = html`<span class="pf-line">L${m.level} ${m.race} ${m.class} | ${m.guild || "no guild"} | ${m.zone || "zone not measured"}</span>${stateLabel(m, checkedAt)}`;
  return pageHead({
    back: { href: "#/members", label: "Members" },
    title,
    aside,
    actions: cam ? charButton(m.name, cam.sp, cam.op) : "",
    summary,
    tone,
    extra: cam ? watchNotice() : "",
    cls: "pf-page-head",
  });
}

function tabRow(name, tab) {
  const cur = TAB_OF[tab] || tab;
  return html`<nav class="tabs pf-tabs" aria-label="Profile">${TABS.map(([k, label]) => html`<a href="${href(name, k)}"${k === cur ? html` aria-current="page"` : ""}>${label}</a>`)}</nav>`;
}

function read(ctx, path) { return ctx.get(path); }

// ---- Overview ----------------------------------------------------------------------

function stepCard(m, at) {
  if (m.stuck) {
    const d = stuckFor(m, at);
    return html`<div class="pf-stuck"><span class="warn mb-s row"><i class="ph ph-hand-palm" aria-hidden="true"></i>${d ? "Stuck " + d : "Stuck, since not measured"}</span><span class="mb-b">${m.step}</span><span class="muted">${m.blocker}</span></div>`;
  }
  return html`<div class="card"><span class="dim mb-s">Current step</span><span class="mb-b">${m.step || notMeasured()}</span>${m.line && m.line !== m.step ? html`<span class="muted mb-s">${m.line}</span>` : ""}${m.job && m.job !== m.step ? html`<span class="muted mb-s">${m.job}${m.job_answer ? ": " + m.job_answer : ""}</span>` : ""}</div>`;
}

// XP per hour over the last 24 hours, from /api/v2/series: the mean of the
// hours it could measure, or null when it measured none (or did not answer).
function xpRate(ser) {
  const v = ser && ser.xp_per_hour_24h;
  return v === null || v === undefined ? null : v.toLocaleString("en-US");
}

function xpLine(ser) {
  const rate = xpRate(ser);
  if (rate === null) return notMeasured();
  const k = ser.xp_hours_measured;
  return k && k < 24 ? rate + ", over the " + plural(k, "hour") + " measured" : rate;
}

function numbers(arm, bags, ser) {
  const g = arm && arm.member && arm.member.gear;
  const ilvl = g && g.average_item_level !== undefined ? g.average_item_level : null;
  const money = bags && bags.money ? bags.money.gold * 10000 + bags.money.silver * 100 + bags.money.copper : null;
  const fill = bags && bags.total ? Math.round((100 * bags.used) / bags.total) + "% full" : null;
  const cellOf = (k, v) => html`<div class="pf-num"><span class="dim mb-s">${k}</span><span class="mb-b num">${v === null || v === undefined ? notMeasured() : v}</span></div>`;
  return html`<div class="card pf-nums">${cellOf("XP per hour", xpRate(ser))}${cellOf("Item level", ilvl)}${cellOf("Gold", money === null ? null : gold(money))}${cellOf("Bags", fill)}</div>`;
}

// How far this member is from Molten Core, by the four things the goal asks:
// level 60, the class quests done, the attunement done, and the fire
// resistance measured. `team` is the member's row of its guild's lineup, null
// without a seat and undefined when the lineup was not read; `chains` its class
// quest chains, null when not read.
export function coreCard(m, team, chains) {
  const done = chains ? chains.filter((c) => c.done).length : 0;
  const quests = chains ? done === chains.length : null;
  const attuned = team && typeof team.attuned === "boolean" ? team.attuned : null;
  const fire = team && team.fire_resistance !== undefined ? team.fire_resistance : null;
  const ready = coreReady({ level: m.level, class_quests: quests, attuned, fire_resistance: fire });
  const fact = (k, v, ok) => html`<div class="pf-num"><span class="dim mb-s">${k}</span><span class="${"mb-b num" + (ok ? " ok" : "")}">${v}</span></div>`;
  const tag = !team ? html`<span class="tag tag-neutral">${team === undefined ? "raid seat not measured" : "no raid seat"}</span>`
    : ready ? html`<span class="tag tag-accent">ready</span>` : html`<span class="tag tag-warn">not ready yet</span>`;
  return html`<section class="card pf-core" aria-labelledby="pf-core-h"><div class="row mb-between"><h2 id="pf-core-h" class="pf-h">Molten Core</h2>${tag}</div><div class="pf-nums">${fact("Level", m.level + " of " + CORE_LEVEL, m.level >= CORE_LEVEL)}${fact("Class quests", chains === null ? notMeasured() : chains.length ? done + " of " + chains.length + " done" : "none to do", quests)}${fact("Attunement", attuned === null ? notMeasured() : attuned ? "done" : "not yet", attuned)}${fact("Fire resistance", fire === null ? notMeasured() : fire)}</div></section>`;
}

function coreOf(ctx, m, roster) {
  const chain = read(ctx, "/api/v2/classchain" + q(m.name)).data;
  const lineup = teamsPath(roster, m.guild) ? read(ctx, teamsPath(roster, m.guild)).data : {};
  const team = lineup ? (lineup.members && lineup.members[m.name]) || null : undefined;
  return coreCard(m, team, chain ? chain.chains || [] : null);
}

// A member at the level cap for the whole window has no line to draw.
function levelled(m, act) {
  return m.level >= CORE_LEVEL && !!act && act.start_level === act.level;
}

function levelLine(act, ser) {
  if (!act) return pendingRead({ data: undefined }, 1);
  const start = act.start_level ?? act.level;
  // One value per hour over the window, so the line's x axis is time.
  const end = act.checked_at || Math.floor(nowSeconds());
  const ups = act.levels || [];
  const values = [];
  for (let h = act.days * 24; h >= 0; h--) {
    const t = end - h * 3600;
    let lv = start;
    ups.forEach((p) => { if (p[0] <= t) lv = p[1]; });
    values.push(lv);
  }
  const gained = (act.level ?? 0) - (start ?? 0);
  const label = gained > 0 ? "Level rose from " + start + " to " + act.level + " over " + act.days + " days" : "No level gained in " + act.days + " days";
  return html`<div class="card"><div class="row mb-between"><span class="dim mb-s">Level, last ${act.days} days</span><span class="muted mb-s">${gained > 0 ? "+" + plural(gained, "level") : "no change"}</span></div>${sparkline(values, { h: 64, fit: true, label })}<div class="row mb-between dim mb-s"><span>${act.days}d ago, L${start ?? "?"}</span><span>now, L${act.level ?? "?"}</span></div><span class="dim mb-s">XP per hour, 24h: ${xpLine(ser)}</span></div>`;
}

function commandRow(c, attrs) {
  return html`<div class="pf-cmd"${attrs || ""}><span class="dim mb-s">${c.at ? new Date(c.at * 1000).toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "time not measured"} | ${c.kind} | ${c.source}</span><span class="pf-cmdtext">${c.said || c.command}</span><span class="${c.status === "error" ? "warn mb-s" : "muted mb-s"}">${c.answer}</span></div>`;
}

function commandRows(list) {
  return list.map((c) => commandRow(c));
}

function family(m, roster) {
  const all = roster.members || [];
  const mine = m.family ? all.filter((x) => x.family === m.family && x.name !== m.name) : all.filter((x) => x.guild === m.guild && x.name !== m.name && x.family).slice(0, 10);
  const title = m.family ? m.family + "'s family" : "The families in " + (m.guild || "the guild");
  const g = all.filter((x) => x.guild === m.guild);
  const online = g.filter((x) => x.online).length;
  const guildHref = guildSlug(m.guild) ? "#/guilds/" + guildSlug(m.guild) : "";
  return html`<div class="pf-grid"><div class="card pf-list"><span class="dim mb-s">${title}</span>${mine.length ? mine.map((x) => html`<a class="pf-row" href="${href(x.name)}"><span class="mb-b" style="color:${classVar(x.class)}">${x.name}</span><span class="dim mb-s">L${x.level} ${x.class}</span></a>`) : notMeasured("no one else")}</div><div class="card"><span class="dim mb-s">Guild</span><span class="mb-b">${m.guild || notMeasured("no guild")}</span><span class="muted">${plural(g.length, "member")}, ${online} online</span>${guildHref ? html`<a href="${guildHref}">Open ${m.guild}</a>` : ""}</div></div>`;
}

function overview(ctx, m, roster) {
  const n = q(m.name);
  const act = read(ctx, "/api/v2/activity" + n);
  const arm = read(ctx, "/api/armory/member" + n);
  const bags = read(ctx, "/api/client/bags" + n);
  const ser = read(ctx, "/api/v2/series" + n).data;
  const cmds = act.data ? (act.data.commands || []).slice(0, 3) : [];
  return html`<div class="pf-grid pf-over"><div class="pf-col">${stepCard(m, roster.checked_at)}${numbers(arm.data, bags.data, ser)}${levelled(m, act.data) ? "" : levelLine(act.data, ser)}${family(m, roster)}</div><div class="pf-col">${coreOf(ctx, m, roster)}<div class="card"><span class="dim mb-s">Recent commands and answers</span>${act.data ? (cmds.length ? commandRows(cmds) : notMeasured("no commands recorded")) : pendingRead(act, 1)}<a href="${href(m.name, "activity")}">All activity</a></div></div></div>${badgesCard(read(ctx, "/api/v2/achievements" + n), m.name)}`;
}

// ---- Gear and Standing --------------------------------------------------------------------

function spellChip(s, tone) {
  return html`<a class="${"st-spell " + tone}" href="${wowheadSpellUrl(s.spell)}" target="_blank" rel="noopener" title="Spell ${s.spell}"><i class="${tone === "warn" ? "ph ph-coins" : "ph ph-circle"}" aria-hidden="true"></i>${spellName(s.spell)} <span class="dim mb-s">L${s.level}${s.cost ? " | " + gold(s.cost) : ""}</span></a>`;
}

function tradeLine(t) {
  const n = t.next;
  const words = {
    learned: "top rank held",
    trainable: n ? "next rank (" + n.cap + ") trainable now, " + gold(n.cost) : "trainable now",
    above: n ? "next rank (" + n.cap + ") at level " + n.level : "above level",
    skill: n ? "buys the next rank (" + n.cap + ") at skill " + (n.buys_at ?? n.needs) + ", it asks " + n.needs : "needs more skill",
  }[t.state] || t.state;
  const tone = t.state === "trainable" ? "warn" : t.state === "learned" ? "" : "dim";
  return html`<div class="st-trade"><span class="mb-b">${t.name}</span><span class="num">${t.value} / ${t.max}</span><span class="${tone}">${words}</span></div>`;
}

function standing(tr, name) {
  if (!tr) return "";
  const s = tr.spells || {};
  const tradeRows = (tr.trades || []).map(tradeLine);
  return html`<div class="card st-card"><div class="row mb-between"><span class="mb-b">Standing: what ${name} has learned, and has not</span><span class="muted mb-s">${tr.line}</span></div>
<div class="st-groups"><div class="st-group"><span class="mb-kick ok">Learned</span><span>${plural((s.learned || []).length, "class spell")} from the trainer</span>${(s.learned || []).length ? html`<div class="st-spells">${s.learned.map((x) => spellChip(x, ""))}</div>` : ""}</div>
<div class="st-group"><span class="mb-kick warn">Trainable now</span>${(s.trainable || []).length ? html`<span class="muted mb-s">${plural(s.trainable.length, "spell")}, ${gold(s.trainable_cost || 0)} at a class trainer</span><div class="st-spells">${s.trainable.map((x) => spellChip(x, "warn"))}</div>` : html`<span class="muted">nothing waiting at the trainer</span>`}${(s.needs || []).length ? html`<span class="dim mb-s">${plural(s.needs.length, "spell")} at this level need another spell or talent first</span>` : ""}</div>
<div class="st-group"><span class="mb-kick">Above level</span>${(s.above || []).length ? html`<span class="muted mb-s">${plural(s.above.length, "spell")} up to level ${tr.cap}, the next at level ${s.next_level}</span><div class="st-spells">${s.above.map((x) => spellChip(x, "dim"))}</div>` : html`<span class="muted">nothing more up to level ${tr.cap}</span>`}</div></div>
${tradeRows.length ? html`<div class="st-trades"><span class="mb-kick">Trades</span>${tradeRows}</div>` : ""}<span class="dim mb-s">${tr.basis}</span></div>`;
}

function gearSummary(arm, tr) {
  const parts = [];
  if (ready(arm) && arm.data.member && arm.data.member.present !== false) {
    const mem = arm.data.member;
    const g = mem.gear || {};
    const ilvl = g.average_item_level;
    parts.push(ilvl !== undefined && ilvl !== null ? "Average item level " + ilvl : html`Average item level ${notMeasured()}`);
    if (mem.weakest && mem.weakest.flagged && mem.weakest.said) {
      parts.push("weakest slot " + mem.weakest.said);
    }
  } else {
    parts.push(html`Average item level ${notMeasured()}`);
  }
  if (ready(tr) && tr.data.spells && Array.isArray(tr.data.spells.trainable)) {
    const count = tr.data.spells.trainable.length;
    parts.push(count ? plural(count, "trainable spell") : "no trainable spells");
  } else {
    parts.push(html`trainable spells ${notMeasured()}`);
  }
  return html`<p class="muted pf-gear-summary">${joinParts(parts, " | ")}</p>`;
}

// With the roster it is the Character page; without it, the compact card of
// Now's panel, which reads only readsFor's paths.
export function gearTab(ctx, m, roster) {
  const n = q(m.name);
  const arm = read(ctx, "/api/armory/member" + n);
  const tr = read(ctx, "/api/v2/training" + n);
  const key = pageKey(m.name);
  const changes = read(ctx, changesPath(key, m.name));
  const wait = pendingRead(arm, 3);
  const data = arm.data || {};
  const whole = !wait && roster && data.member && data.member.present;
  const card = wait || (whole
    ? characterGrid({ m, d: data, roster, run: runOf(read(ctx, NOW_READ).data, m.name), progress: coreOf(ctx, m, roster), step: stepCard(m, roster.checked_at) })
    : paperdoll(data.member, data.doll, { bare: true }));
  return html`${seg("Gear views", [{ label: "Paperdoll", href: href(m.name, "gear"), current: true }, { label: "Upgrades", href: href(m.name, "upgrades") }])}${gearSummary(arm, tr)}<div class="${whole ? "pf-gear ch-page" : "pf-gear"}">${card}</div><div class="pf-gear">${tr.data ? standing(tr.data, m.name) : pendingRead(tr, 1)}</div><section><h2>Gear since your last visit</h2>${changes.data ? renderFeed(changes.data, key, m.name) : pendingRead(changes, 1)}</section>`;
}

function upgradesTab(ctx, m) {
  const up = read(ctx, "/api/v2/upgrades" + q(m.name));
  const s = seg("Gear views", [{ label: "Paperdoll", href: href(m.name, "gear") }, { label: "Upgrades", href: href(m.name, "upgrades"), current: true }]);
  if (up.data === undefined && up.error && /404/.test(String(up.error))) return html`${s}${state("empty", "No upgrade list for " + m.name, "The upgrade tracker answers for members present in the world's save.")}`;
  const wait = pendingRead(up, 4);
  if (wait) return html`${s}${wait}`;
  const lq = liveQuery();
  // On a phone the tab opens on Upgrade now (#3372), so the first card is
  // always one the operator can act on; a filter named in the URL wins.
  const filter = lq.filter || (ctx.isPhone ? "now" : "all"), sort = lq.usort || "slot";
  return html`${s}<div class="up-panel">${upgradesHead(up.data, "")}${upgradesControls(filter, sort, (up.data.slots || []).length)}<div data-region="upslots">${upgradesBody(up.data, filter, sort)}</div>${upgradesFoot(up.data)}</div>`;
}

// ---- Quests -------------------------------------------------------------------------------

const STEP = {
  done: ["var(--ok)", "ph-fill ph-check-circle", "Turned in."],
  ready: ["var(--ok)", "ph ph-check-circle", "Complete, waiting to be handed in."],
  "in progress": ["var(--color-accent-300)", "ph ph-circle-dashed", "In the quest log."],
  failed: ["var(--warn)", "ph-fill ph-x-circle", "Failed in the quest log: dropped and taken again."],
  blocked: ["var(--warn)", "ph-fill ph-hand-palm", ""],
  open: ["var(--color-neutral-400)", "ph ph-circle", "Open at this level, not taken."],
  locked: ["var(--color-neutral-500)", "ph ph-lock-simple", ""],
};

function chainCard(c, m) {
  return html`<div class="card qs-chain"><span class="row mb-between"><span class="dim mb-s">${m.class} class quest chain: ${c.title}</span>${c.done ? status("best", "Done") : ""}</span>${c.steps.map((s) => {
    const st = STEP[s.state] || STEP.open;
    const note = s.state === "blocked" ? (m.blocker || "blocked, reason not measured") : s.state === "locked" ? "Opens at level " + s.level + "." : st[2];
    return html`<div class="qs-step"><i class="${st[1]}" style="color:${st[0]}" aria-hidden="true"></i><div class="qs-body"><span class="row mb-between"><span class="mb-b">${s.title}</span><span class="mb-s" style="color:${st[0]}">${s.state}</span></span><span class="muted mb-s">${note}</span></div></div>`;
  })}</div>`;
}

function questLog(cq) {
  const mem = cq && cq.member;
  if (!mem) return state("unmeasured", "No quest log", "The quest log was not read for this member.");
  const qs = mem.quests || [];
  return html`<div class="card qs-log"><span class="row mb-between"><span class="dim mb-s">Quest log</span><span class="muted mb-s">${mem.used} of ${mem.slots} slots</span></span>${qs.length ? qs.map((x) => html`<div class="qs-q"><span class="${x.failed ? "bad" : x.ready ? "ok" : ""}">${x.title} <span class="dim mb-s">L${x.level}</span></span><span class="muted mb-s">${x.ready ? "ready to hand in" : x.failed ? "failed" : (x.objectives || []).map((o) => o.have + "/" + o.need + " " + o.what).join(", ") || x.status}</span></div>`) : notMeasured("the log is empty")}</div>`;
}

// One line over the two columns (#3372): how full the log is, how much of
// it is ready to hand in, and where the class chain is stuck, each part
// only when its read measured it.
function questSummary(chain, cq) {
  const parts = [];
  const mem = cq && cq.member;
  if (mem) {
    parts.push("Quest log " + (mem.used ?? "?") + " of " + (mem.slots ?? "?"));
    const ready = (mem.quests || []).filter((x) => x.ready).length;
    if (ready) parts.push(ready + " ready to hand in");
  }
  for (const c of (chain && chain.chains) || []) {
    const steps = c.steps || [];
    const at = steps.findIndex((s) => s.state === "blocked");
    if (at >= 0) {
      parts.push("chain step " + (at + 1) + " of " + steps.length + " blocked");
      break;
    }
  }
  return parts.length ? html`<p class="muted qs-summary">${parts.join(" | ")}</p>` : "";
}

// With the roster it is the Quests page (_questpage.js); without it, the two
// columns of Now's panel.
export function questsTab(ctx, m, roster) {
  const n = q(m.name);
  const chain = read(ctx, "/api/v2/classchain" + n);
  const cq = read(ctx, "/api/client/quests" + n);
  const chains = chain.data ? ((chain.data.chains || []).length ? html`<span class="muted mb-s">${chain.data.line}</span>${chain.data.chains.map((c) => chainCard(c, m))}` : state("empty", "No class quest chain", "The class quest book has no reward chain for this class and race.")) : pendingRead(chain, 2);
  if (roster && cq.data) return html`${questSummary(chain.data, cq.data)}${questPage({ m, mem: cq.data.member, chains: chain.data ? chain.data.chains || [] : null, chainCards: chains, progress: coreOf(ctx, m, roster), roster, run: runOf(read(ctx, NOW_READ).data, m.name) })}`;
  return html`${questSummary(chain.data, cq.data)}<div class="pf-grid"><div class="pf-col qs-chains">${chains}</div><div class="pf-col qs-logcol">${cq.data ? questLog(cq.data) : pendingRead(cq, 2)}</div></div>`;
}

// ---- Inventory -------------------------------------------------------------------------------

function invCells(cells) {
  return (cells || []).map((x) => (x
    ? cell({ entry: x.entry, name: x.name, quality: x.quality, icon: x.icon, corner: x.count > 1 ? String(x.count) : "", title: x.name + (x.count > 1 ? " x" + x.count : ""), size: "c44" })
    : emptyCell("", "slot", "Empty slot", "c44")));
}

// Each bag its own small grid under its name and how full it is, as the game
// opens them, so a long inventory reads bag by bag. Every bag the read
// carries is drawn (#3372): a bag whose slots were not read used to be
// filtered out here while the header still counted the bags beside it.
function invBags(frame) {
  const bags = frame.containers || [];
  return html`<div class="inv-bags">${bags.map((c) => {
    const cells = c.cells || [];
    const used = cells.filter(Boolean).length;
    return html`<section class="inv-bag" aria-label="${c.name}"><h3 class="inv-bag-head"><span>${c.name}</span><span class="num">${used} of ${cells.length}</span></h3><div class="inv-grid">${cells.length ? invCells(cells) : html`<span class="dim mb-s">Slots not measured.</span>`}</div></section>`;
  })}</div>`;
}

// Whether the primary pointer is a finger, asked of the window the app
// runs in; a harness without one answers no.
function coarsePointer() {
  return typeof window !== "undefined" && !!window.matchMedia && !!window.matchMedia("(pointer: coarse)").matches;
}

// With the roster it is the Bags or Bank page (_inventory.js); without it, the
// plain grids of Now's panels.
export function inventoryTab(ctx, m, tab, roster) {
  const bank = tab === "bank";
  const r = read(ctx, (bank ? "/api/client/bank" : "/api/client/bags") + q(m.name));
  const s = seg("Inventory", [{ label: "Bags", href: href(m.name, "bags"), current: !bank }, { label: "Bank", href: href(m.name, "bank"), current: bank }]);
  const wait = pendingRead(r, 2);
  if (wait) return html`${s}${wait}`;
  const f = r.data;
  const lq = liveQuery();
  // Two short lines (#3372): the slots on their own line, then how to read
  // the cells and the money. The hint follows the pointer, not the width:
  // a touch screen is not told to hover, whatever size it is.
  const hint = coarsePointer() ? "tap an item" : "hover or tap an item";
  return html`${s}<div class="inv-head"><h2 class="inv-title mb-b">${bank ? "Bank" : "Bags"}: ${f.used ?? "?"} of ${f.total ?? "?"} slots used</h2><span class="muted mb-s">${hint}${!bank && f.money ? " | " + coins(f.money.gold * 10000 + f.money.silver * 100 + f.money.copper) : ""}</span></div><div class="row inv-filter-row">${filterField({ id: "inv-bag-filter", label: "Filter items", value: lq.bagq || "", placeholder: "Filter items by name", icon: "ph ph-magnifying-glass", cls: "ro-filter inv-filter", attrs: { "data-bag-filter": true, "data-focus": "bag-filter" } })}<span class="dim mb-s inv-count" data-bag-count></span></div>${f.note ? html`<span class="dim mb-s">${f.note}</span>` : ""}${roster ? inventoryPage({ m, f, bank, roster, grid: invCells, run: runOf(read(ctx, NOW_READ).data, m.name) }) : invBags(f)}`;
}

// The bag name filter (#3372): what does not match dims in place, and the
// text rides in the URL query so a poll's redraw keeps it, the way the
// upgrades filter keeps its choice. Cells carry their item's name in
// data-name; an empty slot has none and dims with the rest.
function bindBagFilter(root) {
  const input = root.querySelector("[data-bag-filter]");
  if (!input) return;
  const countEl = root.querySelector("[data-bag-count]");
  const apply = (announce) => {
    const rawVal = input.value.trim();
    const needle = rawVal.toLowerCase();
    let total = 0;
    let matched = 0;
    root.querySelectorAll(".inv-grid .icell").forEach((c) => {
      const name = (c.getAttribute("data-name") || "").toLowerCase();
      if (name) total += 1;
      const hit = !needle || name.includes(needle);
      if (name && hit) matched += 1;
      c.classList.toggle("inv-dim", !!needle && !name.includes(needle));
    });
    root.querySelectorAll("[data-item-row]").forEach((r) => {
      r.classList.toggle("inv-dim", !!needle && !(r.getAttribute("data-item-row") || "").toLowerCase().includes(needle));
    });
    if (countEl) countEl.textContent = needle ? matched + " of " + total + " items match" : "";
    if (announce) {
      announceStatus(
        needle
          ? (matched ? "Showing " + plural(matched, "matching item") + " of " + total : 'No items match "' + rawVal + '"')
          : "Showing all " + plural(total, "item"),
      );
    }
  };
  input.addEventListener("input", () => {
    setQuery({ bagq: input.value || "" });
    apply(true);
  });
  apply(false);
}

// ---- Activity ---------------------------------------------------------------------------------

const ACTIVITY_CAP = 25;

// The activity rows (#3372): a heading for each day, the first draw capped
// at ACTIVITY_CAP with the rest kept in the page for the show more button,
// and each error marked so the filter can keep only the errors.
function activityRows(cmds, showAll, errorsOnly) {
  const out = [];
  let day = null, shown = 0;
  for (const c of cmds) {
    if (errorsOnly && c.status !== "error") continue;
    const d = c.at ? new Date(c.at * 1000).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" }) : "Time not measured";
    shown += 1;
    const capped = !showAll && shown > ACTIVITY_CAP;
    // The heading is drawn with the day's first visible row, so a day
    // whose rows all sit past the cap never opens with an orphan heading.
    if (!capped && d !== day) {
      day = d;
      out.push(html`<div class="pf-day" data-act-day>${d}</div>`);
    }
    let attrs = " data-act-row";
    if (c.status === "error") attrs += ' data-error="1"';
    if (capped) attrs += ' data-capped="1" hidden';
    out.push(commandRow(c, raw(attrs)));
  }
  return out;
}

function activityTab(ctx, m) {
  const act = read(ctx, "/api/v2/activity" + q(m.name));
  const wait = pendingRead(act, 3);
  if (wait) return wait;
  const cmds = act.data.commands || [];
  const lq = liveQuery();
  const errorsOnly = lq.aerr === "1", showAll = lq.amore === "1";
  const errors = cmds.filter((c) => c.status === "error").length;
  const capped = !showAll && (errorsOnly ? errors : cmds.length) > ACTIVITY_CAP;
  const tools = cmds.length ? html`<div class="row pf-act-tools"><span class="mb-b">${plural(cmds.length, "command")}, ${plural(errors, "error")}</span><div class="seg" role="group" aria-label="Filter commands"><button type="button" data-act-filter="all" aria-pressed="${errorsOnly ? "false" : "true"}">All</button><button type="button" data-act-filter="errors" aria-pressed="${errorsOnly ? "true" : "false"}">Errors only (${errors})</button></div>${capped ? html`<button type="button" class="btn btn-secondary" data-act-more>Show more commands</button>` : ""}</div>` : "";
  const drawn = cmds.length ? activityRows(cmds, showAll, errorsOnly) : "";
  const card = !cmds.length ? notMeasured("no commands recorded") : drawn.length ? drawn : notMeasured("no errors recorded");
  return html`<p class="dim mb-s">The newest ${cmds.length} commands the bridge gave ${m.name}, with the realm's answer. Aura reads are left out.</p>${tools}<div class="card pf-activity">${card}</div>`;
}

// The activity tools (#3372): errors only keeps the rows the realm refused,
// show more uncaps the draw. Both choices ride in the URL query so a poll's
// redraw keeps them, and both are applied to the rows already on the page;
// a day heading hides when every row under it does.
function bindActivity(root) {
  const rows = () => Array.from(root.querySelectorAll("[data-act-row]"));
  const fixDays = () => {
    root.querySelectorAll("[data-act-day]").forEach((h) => {
      let n = h.nextElementSibling, any = false;
      while (n && !n.hasAttribute("data-act-day")) {
        if (n.hasAttribute("data-act-row") && !n.hidden) any = true;
        n = n.nextElementSibling;
      }
      h.hidden = !any;
    });
  };
  root.querySelectorAll("[data-act-filter]").forEach((b) => b.addEventListener("click", () => {
    const errorsOnly = b.getAttribute("data-act-filter") === "errors";
    setQuery({ aerr: errorsOnly ? "1" : "" });
    root.querySelectorAll("[data-act-filter]").forEach((x) => x.setAttribute("aria-pressed", String((x.getAttribute("data-act-filter") === "errors") === errorsOnly)));
    rows().forEach((r) => {
      r.hidden = (errorsOnly && !r.hasAttribute("data-error")) || r.hasAttribute("data-capped");
    });
    fixDays();
  }));
  const more = root.querySelector("[data-act-more]");
  if (more) more.addEventListener("click", () => {
    setQuery({ amore: "1" });
    const errorsOnly = !!root.querySelector("[data-act-filter='errors'][aria-pressed='true']");
    const list = rows();
    const firstNew = list.find((r) => r.hasAttribute("data-capped") && (!errorsOnly || r.hasAttribute("data-error"))) || null;
    list.forEach((r) => {
      r.removeAttribute("data-capped");
      r.hidden = errorsOnly && !r.hasAttribute("data-error");
    });
    more.hidden = true;
    fixDays();
    handoffFocus(
      firstNew,
      () => root.querySelector("[data-act-row]:not([hidden])") || root.querySelector("[data-act-filter]") || root,
    );
  });
}

// ---- the view --------------------------------------------------------------------------------

function body(ctx, m, roster) {
  const tab = ctx.params.tab;
  if (tab === "gear") return gearTab(ctx, m, roster);
  if (tab === "upgrades") return upgradesTab(ctx, m);
  if (tab === "quests") return questsTab(ctx, m, roster);
  if (tab === "bags" || tab === "bank") return inventoryTab(ctx, m, tab, roster);
  if (tab === "activity") return activityTab(ctx, m);
  return overview(ctx, m, roster);
}

export default {
  css: ["views/members.css", "views/character.css", "views/inventory.css", "views/questpage.css", "views/gearchanges.css", ACH_CSS, WATCH_CSS],
  // The roster first: a name it does not hold is not a guild member, and that
  // member's own reads would only be refused. Once the roster is in and holds
  // the name, main.js widens the reads to the tab's.
  reads: (ctx) => {
    const roster = ctx.get("/api/v2/roster").data;
    if (!roster || !byName(roster.members).has(ctx.params.name)) return ["/api/v2/roster"];
    const tab = ctx.params.tab || "overview";
    const teams = tab === "overview" || tab === "gear" || tab === "quests" ? teamsPath(roster, byName(roster.members).get(ctx.params.name).guild) : "";
    const page = tab === "gear" ? [NOW_READ, "/api/v2/classchain" + q(ctx.params.name)] : tab === "bags" || tab === "bank" || tab === "quests" ? [NOW_READ] : [];
    return ["/api/v2/roster", WATCH_READ, WATCH_OPERATOR].concat(readsFor(ctx.params.name, ctx.params.tab), page, teams || []);
  },
  every: 30000,
  title: (ctx) => ctx.params.name,
  render(ctx) {
    const roster = ctx.get("/api/v2/roster");
    const wait = pendingRead(roster, 3);
    if (wait) {
      const loading = readState(roster) === "loading";
      const head = pageHead({
        back: { href: "#/members", label: "Members" },
        title: ctx.params.name,
        summary: loading ? "Reading member status..." : html`Member status is ${notMeasured()}: the world did not answer.`,
        tone: loading ? "" : "bad",
      });
      return html`${head}${wait}`;
    }
    const m = byName(roster.data.members).get(ctx.params.name);
    if (!m) {
      const head = pageHead({
        back: { href: "#/members", label: "Members" },
        title: ctx.params.name,
        summary: "No member named " + ctx.params.name + " was found in the roster.",
        tone: "warn",
      });
      return html`${head}${state("empty", "No member is called " + ctx.params.name, "Names come from the roster the server reports: the families and the guilds they are in.")}`;
    }
    return html`${header(m, roster.data.checked_at, { sp: ctx.get(WATCH_READ), op: ctx.get(WATCH_OPERATOR) })}${tabRow(m.name, ctx.params.tab)}${body(ctx, m, roster.data)}`;
  },
  after(main, ctx) {
    bindWatch(main);
    bindTrees(main);
    mountModels(main);
    bindMarkSeen(main);
    if (ctx.params.tab === "upgrades") {
      const up = ctx.get("/api/v2/upgrades" + q(ctx.params.name)).data;
      if (up) bindUpgrades(main, up);
    }
    if (ctx.params.tab === "bags" || ctx.params.tab === "bank") bindBagFilter(main);
    if (ctx.params.tab === "activity") bindActivity(main);
  },
};

