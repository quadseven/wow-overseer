// Unified plain-language status summary for Now (#/now).
// Pure builder over already-cached reads: outputs one ASCII sentence in
// priority order (worldserver not answering, stalled families, ghosts with
// names, stuck members with longest wait and stalled-leader note, realm up
// with online count, active dungeon runs inside), and explicitly names any
// unread or missing source as "not measured".

import { duration, plural } from "../../ui.js";
import { roster as rosterModel } from "../../models/roster.js";
import * as D from "./data.js";

const SINGULAR_UNMEASURED = new Set(["worldserver", "online count"]);

function joinList(items) {
  if (items.length <= 1) return items[0] || "";
  if (items.length === 2) return items[0] + " and " + items[1];
  return items.slice(0, -1).join(", ") + ", and " + items[items.length - 1];
}

function cap(s) {
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : "";
}

function unmeasuredClause(items) {
  if (!items.length) return "";
  const verb = items.length === 1 && SINGULAR_UNMEASURED.has(items[0]) ? " is not measured" : " are not measured";
  return joinList(items) + verb;
}

function healthyChecksText(stalledZero, ghostsZero, stuckZero) {
  const parts = [];
  if (stalledZero) parts.push("families stalled");
  if (ghostsZero) parts.push("ghosts");
  if (stuckZero) parts.push("members stuck");
  if (!parts.length) return "";
  if (parts.length === 1) return "no " + parts[0];
  if (parts.length === 2) return "no " + parts[0] + " or " + parts[1];
  return "no " + parts.slice(0, -1).join(", ") + ", or " + parts[parts.length - 1];
}

function longestStuckText(st, roster) {
  if (st.longest === null || st.longest === undefined) return "longest wait not measured";
  const m = st.longestMember;
  const wait = duration(st.longest);
  if (!m || !m.name) return "longest " + wait;
  const rm = roster ? rosterModel(roster) : null;
  const info = rm && rm.ready ? rm.member(m.name) : null;
  const zone = info && info.zone ? String(info.zone).trim() : "";
  const who = zone ? m.name + " in " + zone : m.name;
  const blocker = String(m.blocker || m.step || "").trim().replace(/\.+$/, "");
  const parts = ["longest " + who, wait];
  if (blocker) parts.push(blocker);
  return parts.join(", ");
}

export function buildSummary({ eye, agendas, need, runs, roster }) {
  const eyeOk = D.ok(eye);
  const tier = eyeOk ? (eye.data.tiers || []).find((t) => t.tier === "REALM") : null;
  const inWorld = eyeOk ? (eye.data.strip || []).find((s) => s.label === "IN WORLD") : null;
  const wsUp = tier ? tier.state === "ON" : null;
  const online = inWorld && inWorld.value !== null && inWorld.value !== undefined && String(inWorld.value).trim() !== ""
    ? String(inWorld.value).trim()
    : null;

  const issues = [];
  const unmeasured = [];

  // 1. Worldserver state (down is highest priority).
  if (wsUp === false) {
    issues.push("worldserver is not answering");
  } else if (wsUp === null) {
    unmeasured.push("worldserver");
  } else if (online === null) {
    unmeasured.push("online count");
  }

  // 2. Stalled families.
  let stalledCount = null;
  if (Array.isArray(agendas) && agendas.length && agendas.every(D.ok)) {
    stalledCount = agendas.filter((a) => a.data.stalled).length;
    if (stalledCount > 0) issues.push(plural(stalledCount, "family", "families") + " stalled");
  } else {
    unmeasured.push("stalled families");
  }

  // 3. Ghosts with names.
  const gh = need ? need.ghosts : null;
  if (gh === null || gh === undefined) {
    unmeasured.push("ghosts");
  } else if (gh.length > 0) {
    const names = gh.map((g) => g && g.name).filter(Boolean);
    issues.push(plural(gh.length, "ghost") + (names.length ? " (" + names.join(", ") + ")" : ""));
  }

  // 4. Stuck members with longest wait, bot details, and stalled-leader note.
  const st = need ? need.stuck : null;
  if (!st) {
    unmeasured.push("stuck members");
  } else if (st.list.length > 0) {
    const longest = longestStuckText(st, roster);
    const stalls = st.stalls
      ? ", " + (st.stalls === 1 ? "1 leads a stalled family" : st.stalls + " lead stalled families")
      : "";
    issues.push(st.list.length + " stuck (" + longest + stalls + ")");
  }

  // 5. Active dungeon runs inside.
  let runsText = null;
  if (runs === null || runs === undefined) {
    unmeasured.push("runs inside");
  } else {
    runsText = plural(runs.length, "run") + " inside";
  }

  const realmText = wsUp === true
    ? (online !== null ? "realm is up with " + online + " online" : "realm is up")
    : null;

  const clauses = [];

  if (issues.length > 0) {
    clauses.push(joinList(issues));
    const context = [];
    if (realmText) context.push(realmText);
    if (runsText) context.push(runsText);
    if (context.length) clauses.push(joinList(context));
  } else {
    const calm = [];
    if (realmText) calm.push(realmText);
    if (runsText) calm.push(runsText);
    const healthy = healthyChecksText(
      stalledCount === 0,
      Array.isArray(gh) && gh.length === 0,
      Boolean(st && st.list.length === 0),
    );
    if (healthy) calm.push(healthy);
    if (calm.length) clauses.push(joinList(calm));
  }

  if (unmeasured.length > 0) {
    clauses.push(unmeasuredClause(unmeasured));
  }

  return cap(clauses.join("; ")) + ".";
}

export function summaryTone({ eye, agendas, need }) {
  const eyeOk = D.ok(eye);
  const tier = eyeOk ? (eye.data.tiers || []).find((t) => t.tier === "REALM") : null;
  const wsUp = tier ? tier.state === "ON" : null;
  const gh = need ? need.ghosts : null;
  const st = need ? need.stuck : null;
  const agendasOk = Array.isArray(agendas) && agendas.length > 0 && agendas.every(D.ok);
  const stalledCount = agendasOk ? agendas.filter((a) => a.data.stalled).length : null;

  if (wsUp === false || (Array.isArray(gh) && gh.length > 0)) return "bad";
  if ((stalledCount !== null && stalledCount > 0) || (st && st.list.length > 0)) return "warn";
  if (wsUp === true && stalledCount === 0 && Array.isArray(gh) && gh.length === 0 && st && st.list.length === 0) {
    return "ok";
  }
  return "";
}

