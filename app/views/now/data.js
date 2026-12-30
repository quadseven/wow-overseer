// What the Now views read and how they read it: the families, the stuck list
// and each family's agenda. The roster, the guild runs and the wall have
// read models of their own (app/models/), and every time is read by
// models/time.js, in unix seconds.

import { ready, memberHref } from "../../ui.js";
import { ageOf } from "../../models/time.js";

// familyKeys(): "Grug", "Zug", every family the realm reports, default first.
export { familyKeys } from "../../families.js";

export function agendaPath(fam) { return "/api/agenda?family=" + encodeURIComponent(fam); }

// A read that answered with data the server meant (not an error body).
export { ready as ok };

// /api/v2/stuck: {members: [{name, step, blocker, since, kind}]}; `since` is
// unix seconds, or null when the first sighting was not recorded. `longest`
// is how long the earliest of them has waited by `now` (unix seconds), and
// `longestMember` is that member entry (or null when no `since` is measured).
// `stalls` is how many of them are a stalled family's leader (kind "stall",
// #1257): they are stuck members like the rest, so the count the Now page
// says is the Members badge's and the stuck filter's, and the stalls are
// said beside it rather than left out of it.
function summarizeStuck(list, now, kindKey) {
  let longest = null;
  let longestMember = null;
  for (const m of list) {
    if (!m) continue;
    const age = ageOf(m.since, now);
    if (age !== null && (longest === null || age > longest)) {
      longest = age;
      longestMember = m;
    }
  }
  const stalls = list.filter((m) => m && m[kindKey] === "stall").length;
  return { list, longest, longestMember, stalls };
}

export function stuck(read, now) {
  if (!ready(read) || !Array.isArray(read.data.members)) return null;
  return summarizeStuck(read.data.members, now, "kind");
}

// Same stuck summary derived from a roster model (/api/v2/roster), using
// m.stuck, m.since, and m.stuck_kind. Returns null when the roster is unread.
export function stuckFromRoster(r, now) {
  const list = r && typeof r.stuck === "function" ? r.stuck() : null;
  if (!list) return null;
  return summarizeStuck(list, now, "stuck_kind");
}

// A stalled family's sentence under its STALLED tag. The agenda's stall_line
// opens with "STALLED:" itself, so beside the tag the card said it twice; the
// word is dropped here only when the line starts with it. The line ends with
// the hold that explains the stall (stall_blocker) when the bridge read the
// leader; a blocker the line does not carry is added after it.
export function stallText(agenda) {
  let line = String((agenda && agenda.stall_line) || "").trim();
  const lead = /^STALLED:\s*/.exec(line);
  if (lead) {
    line = line.slice(lead[0].length);
    line = line.charAt(0).toUpperCase() + line.slice(1);
  }
  const blocker = String((agenda && agenda.stall_blocker) || "").trim();
  if (blocker && !line.includes(blocker)) line = line ? line + " " + blocker : blocker;
  return line || "No progress since the walk began.";
}

// A family's campaign from its queue: the entry being worked and the next.
// A family can be mid campaign with nothing left in its queue, and then the
// agenda's own reading is the only one that knows: campaign_state says
// running, off the leader's counter, while the queue entries are empty.
// That reading is the fallback, so the block never reports a running
// campaign as nothing queued. With neither source showing a campaign there
// is none to draw, and the block says so about the queue only.
export function campaign(agenda) {
  const q = agenda && agenda.queue;
  const entries = (q && q.entries) || [];
  if (!entries.length) return runningCampaign(agenda);
  const i = Math.max(0, entries.findIndex((e) => e.status === "active"));
  const cur = entries[i];
  const next = entries[i + 1];
  return {
    name: cur.place,
    step: cur.status !== "active" ? "starting" : stepOf(q.done, cur.runs),
    next: next ? next.place + ", " + next.runs + " runs" : null,
    line: q.line || "",
  };
}

// A campaign's progress in words, or null when its count was not read.
function stepOf(done, runs) {
  if (done === null || done === undefined || runs === null || runs === undefined) return null;
  return done + " of " + runs + " done";
}

// The campaign the agenda's counter is counting, when the queue holds no
// entry for it: its progress is the counter's done of its wanted, and
// nothing is queued after it. The fallback takes both halves of the
// agenda's reading, the state word and the counter; either one missing,
// or a state other than running, is no campaign to show.
function runningCampaign(agenda) {
  if (!agenda || agenda.campaign_state !== "running" || !agenda.campaign) return null;
  const c = agenda.campaign;
  return {
    name: "Dungeon campaign",
    step: stepOf(c.done, c.wanted),
    next: null,
    line: "",
  };
}

export function detailLines(agenda) {
  const queue = agenda.queue && agenda.queue.line;
  return (agenda.detail || []).filter((d) => d && d !== queue);
}

// ---- /api/v3/now: the ported page's one primary read ------------------------
//
// The envelope the bridge serves: {generated_at, version, partial, sources,
// unknowns, data}. Each source says ok, failed or none; a count whose source
// did not answer is null here, and the page words it as not measured. A zero
// is only ever a measured zero.

function sourceState(model, key) {
  const s = model && model.sources && model.sources[key];
  return s && s.state ? s.state : "failed";
}

export function nowModel(read) {
  if (!ready(read) || !read.data || !read.data.data) return null;
  const p = read.data;
  const d = p.data;
  return {
    generatedAt: p.generated_at !== undefined ? p.generated_at : null,
    version: p.version || "",
    partial: !!p.partial,
    sources: p.sources || {},
    unknowns: p.unknowns || [],
    realm: d.realm || null,
    shell: d.shell || null,
    guilds: d.guilds || [],
    families: d.families || [],
    runs: Array.isArray(d.runs) ? d.runs : null,
    attention: Array.isArray(d.attention) ? d.attention : null,
    attentionTotal: d.attention_total !== undefined ? d.attention_total : null,
  };
}

// The realm head: the verdict line, how many are in the world, and how many
// of the five tiers are on. Each is null when the realm block is absent.
export function realmHead(model) {
  const r = model && model.realm;
  if (!r) return { label: null, tone: null, online: null, tiers: null };
  let online = null;
  for (const cell of r.strip || []) {
    if (cell && cell.label === "IN WORLD") online = cell.value;
  }
  const tiers = r.tiers || [];
  const on = tiers.filter((t) => t && t.state === "ON").length;
  return {
    label: r.verdict ? r.verdict.label : null,
    tone: r.verdict ? r.verdict.tone : null,
    online,
    tiers: tiers.length ? on + "/" + tiers.length : null,
  };
}

// The needs chips: families stalled, members stuck, ghosts, runs inside.
// Stuck and ghosts are summed over the guild rows; one unmeasured guild
// makes the sum unmeasured too.
export function needsCounts(model) {
  if (!model) return { stalled: null, stuck: null, ghosts: null, inside: null };
  const rosterOk = sourceState(model, "roster") === "ok";
  const runsOk = sourceState(model, "runs") === "ok";
  const sum = (key) => {
    let total = 0;
    for (const g of model.guilds) {
      if (!g || typeof g[key] !== "number") return null;
      total += g[key];
    }
    return total;
  };
  return {
    stalled: rosterOk ? model.families.filter((f) => f && f.stalled).length : null,
    stuck: rosterOk ? sum("stuck") : null,
    ghosts: rosterOk ? sum("ghosts") : null,
    inside: runsOk && model.runs ? model.runs.filter((r) => r && r.live).length : null,
  };
}

// A member's Doing and Waiting halves. The bridge composes them into the
// member's line ("Doing: .... Waiting for: ...."); the info bar shows them
// on their own lines, so they are split back apart here. Without a composed
// line the plain doing field is all there is.
export function doingWaiting(member) {
  if (!member) return null;
  const line = String(member.line || "").trim();
  if (!line) return { doing: member.doing || null, waiting: null };
  const mark = "Waiting for:";
  const at = line.indexOf(mark);
  let doing = line;
  let waiting = null;
  if (at >= 0) {
    doing = line.slice(0, at);
    waiting = line.slice(at + mark.length).trim().replace(/\.$/, "") || null;
  }
  doing = doing.replace(/^Doing:\s*/, "").trim().replace(/\.$/, "") || null;
  return { doing, waiting };
}

// The guild progress foot: one row per guild the readiness read covers.
// The seats count is the "at level 60" milestone and the supplies count is
// the fire resistance milestone; either is null when its milestone was not
// measured. A guild whose readiness source says none has no approved raid
// and gets no numbers at all.
export function guildProgress(model) {
  const read = (model && model.sources && model.sources.readiness) || {};
  const states = read.guilds || read;
  return (model ? model.guilds : []).filter(Boolean).map((g) => {
    const entry = states[g.name] || {};
    const state = entry.state || "none";
    const row = { name: g.name, state, seats_at_60: null, fire: null, blocker: null };
    if (state !== "ok" || !g.readiness) {
      if (state === "ok") row.state = "failed";
      return row;
    }
    const pick = (test) => {
      const m = (g.readiness.milestones || []).find((x) => x && test(x.label || ""));
      if (!m || m.measured === false || typeof m.have !== "number") return null;
      return { have: m.have, want: m.want };
    };
    row.seats_at_60 = pick((label) => label.includes("at level 60"));
    row.fire = pick((label) => label.toLowerCase().includes("fire resistance"));
    const top = g.readiness.top_blocker;
    row.blocker = top && typeof top === "object" ? top.text || top.label || top.reason || null : top || null;
    return row;
  });
}

// The page of what an attention row names: a run, a family or a member.
export function attentionHref(to) {
  if (!to || !to.id) return null;
  if (to.type === "run") return "#/runs/" + encodeURIComponent(to.id);
  if (to.type === "family") return "#/now/family/" + encodeURIComponent(String(to.id).toLowerCase());
  if (to.type === "member") return memberHref(to.id);
  return null;
}

// The watcher line: the single worst attention row, or null when the
// attention list itself is unknown (a source behind it did not answer).
export function watcherLine(model) {
  if (!model || !model.attention) return null;
  if (!model.attention.length) {
    return { text: "Nothing needs the operator right now.", href: null, total: 0 };
  }
  const top = model.attention[0];
  return {
    text: (top.subject || "") + " " + (top.problem || ""),
    href: attentionHref(top.to),
    total: model.attentionTotal !== null ? model.attentionTotal : model.attention.length,
  };
}
