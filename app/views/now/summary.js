// Unified plain-language status summary for Now (#/now).
// Pure builder over the one /api/v3/now payload, shaped by data.js:
// outputs one ASCII sentence in priority order (worldserver not answering,
// stalled families, ghosts with names, stuck members with longest wait and
// stalled-leader note, realm up with online count, active dungeon runs
// inside), and explicitly names any source the payload marks failed as
// "not measured". A count the payload did not measure is never a zero.

import { duration, plural } from "../../ui.js";
import { ageOf } from "../../models/time.js";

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

// The longest-waiting stuck member, from the payload's attention rows:
// the rows carry the member, their zone, how long they have waited and
// what blocks them. Only rows the payload ranks as stuck count here.
function longestStuckText(m) {
  const rows = (m.attention || []).filter((r) => r && (r.kind === "stuck" || r.kind === "stalled_family") && r.since !== null && r.since !== undefined);
  if (!rows.length) return "longest wait not measured";
  let best = null;
  let bestAge = null;
  for (const r of rows) {
    const age = ageOf(r.since, m.generatedAt);
    if (age !== null && (bestAge === null || age > bestAge)) { best = r; bestAge = age; }
  }
  if (!best) return "longest wait not measured";
  const who = best.zone ? best.subject + " in " + best.zone : best.subject;
  const blocker = String(best.problem || "").trim().replace(/\.+$/, "");
  const parts = ["longest " + who, duration(bestAge)];
  if (blocker) parts.push(blocker);
  return parts.join(", ");
}

// Ghost names ride the attention rows, but the rows are capped: the names
// are only said when the payload's list is complete, so a partial list
// never reads as everyone.
function ghostNames(m) {
  if (!m.attention || m.attentionTotal === null || m.attentionTotal === undefined) return [];
  if (m.attentionTotal !== m.attention.length) return [];
  return m.attention
    .filter((r) => r && (r.kind === "ghost" || r.kind === "dead"))
    .map((r) => r.subject)
    .filter(Boolean);
}

export function buildSummary(m, c) {
  const tiers = (m && m.realm && m.realm.tiers) || [];
  const realmTier = tiers.find((t) => t && (t.tier || t.key) === "REALM") || null;
  const wsState = !m || !realmTier ? null : realmTier.state;
  const wsUp = wsState === null ? null : wsState === "ON";
  let online = null;
  if (m && m.realm) {
    const cell = (m.realm.strip || []).find((s) => s && s.label === "IN WORLD");
    if (cell && cell.value !== null && cell.value !== undefined && String(cell.value).trim() !== "") online = String(cell.value).trim();
  }

  const issues = [];
  const unmeasured = [];

  // 1. Worldserver state (down is highest priority).
  if (wsState === "OFF") {
    issues.push("worldserver is not answering");
  } else if (wsState === "PARTIAL") {
    issues.push("worldserver is degraded");
  } else if (wsUp === null) {
    unmeasured.push("worldserver");
  } else if (online === null) {
    unmeasured.push("online count");
  }

  // 2. Stalled families.
  const stalledCount = c ? c.stalled : null;
  if (stalledCount === null || stalledCount === undefined) {
    unmeasured.push("stalled families");
  } else if (stalledCount > 0) {
    issues.push(plural(stalledCount, "family", "families") + " stalled");
  }

  // 3. Ghosts with names.
  const ghosts = c ? c.ghosts : null;
  if (ghosts === null || ghosts === undefined) {
    unmeasured.push("ghosts");
  } else if (ghosts > 0) {
    const names = ghostNames(m);
    issues.push(plural(ghosts, "ghost") + (names.length ? " (" + names.join(", ") + ")" : ""));
  }

  // 4. Stuck members with longest wait and the stalled-leader note. A
  // stalled family's leader is one of the stuck, so the note rides here.
  const stuck = c ? c.stuck : null;
  if (stuck === null || stuck === undefined) {
    unmeasured.push("stuck members");
  } else if (stuck > 0) {
    const stalls = stalledCount
      ? ", " + (stalledCount === 1 ? "1 leads a stalled family" : stalledCount + " lead stalled families")
      : "";
    issues.push(stuck + " stuck (" + longestStuckText(m) + stalls + ")");
  }

  // 5. Active dungeon runs inside.
  let runsText = null;
  const inside = c ? c.inside : null;
  if (inside === null || inside === undefined) {
    unmeasured.push("runs inside");
  } else {
    runsText = plural(inside, "run") + " inside";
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
      ghosts === 0,
      stuck === 0,
    );
    if (healthy) calm.push(healthy);
    if (calm.length) clauses.push(joinList(calm));
  }

  if (unmeasured.length > 0) {
    clauses.push(unmeasuredClause(unmeasured));
  }

  return cap(clauses.join("; ")) + ".";
}

export function summaryTone(m, c) {
  const tiers = (m && m.realm && m.realm.tiers) || [];
  const realmTier = tiers.find((t) => t && (t.tier || t.key) === "REALM") || null;
  const wsState = !m || !realmTier ? null : realmTier.state;
  if (wsState === "OFF" || (c && c.ghosts > 0)) return "bad";
  if (wsState === "PARTIAL" || (c && (c.stalled > 0 || c.stuck > 0))) return "warn";
  if (wsState === "ON" && c && c.stalled === 0 && c.ghosts === 0 && c.stuck === 0) return "ok";
  return "";
}
