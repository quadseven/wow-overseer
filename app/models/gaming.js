import { ready } from "../ui.js";
import { toSeconds } from "./time.js";

export const MAJOR_QUALITY = 4;
export const REFRESH_MS = 86400000;

function hasData(read) {
  return !!read && read.data !== undefined && read.data !== null && !read.data.error;
}

function number(value) {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function rosterMembers(read) {
  return ready(read) && Array.isArray(read.data.members) ? read.data.members : [];
}

function memberActivity(m, rm) {
  if (m.present === false || (m.present == null && m.online === false)) return "offline";
  // The family read writes a zone's name without its spaces.
  const parts = [String(m.zone || "").replace(/([a-z])([A-Z])/g, "$1 $2")];
  if (rm && rm.doing) parts.push(rm.doing);
  else if (m.present) {
    parts.push(m.condition === "dead" ? "dead" : m.combat ? "in combat"
      : m.condition === "hurt" ? "hurt" : m.condition === "ok" ? "alive" : "");
  }
  return parts.filter(Boolean).join(", ") || "online";
}

export function families(reads, roster) {
  const members = rosterMembers(roster);
  const byName = new Map(members.filter((m) => m && m.name).map((m) => [m.name, m]));
  return (reads || []).filter(hasData).map((read) => {
    const p = read.data;
    const family = p.family || p.name || "";
    return {
      family,
      href: family ? "#/now/family/" + encodeURIComponent(family.toLowerCase()) : "",
      members: (Array.isArray(p.members) ? p.members : []).filter(Boolean).map((m) => {
        const rm = byName.get(m.name);
        return {
          name: m.name || "",
          level: number(m.level) ?? number(rm && rm.level),
          class: m.class || (rm && rm.class) || "",
          activity: memberActivity(m, rm),
        };
      }),
    };
  });
}

export function guilds(realm, roster) {
  if (!hasData(realm) || !Array.isArray(realm.data.guilds)) return [];
  const measured = ready(roster) && Array.isArray(roster.data.members);
  const members = measured ? roster.data.members : [];
  return realm.data.guilds.filter(Boolean).map((g) => {
    const name = g.name || "";
    const own = measured ? members.filter((m) => m && m.guild === name) : [];
    const at60 = measured ? own.filter((m) => (number(m.level) || 0) >= 60).length : null;
    const slug = name.toLowerCase();
    return {
      name,
      family: g.family || "",
      href: slug ? "#/guilds/" + encodeURIComponent(slug) : "",
      size: measured ? own.length : null,
      at60,
      // Level alone is not raid readiness: the Guilds page judges that.
      headline: measured ? at60 + " at level 60" : "levels not measured",
    };
  });
}

function chronicleHref(guild, kind) {
  const slug = String(guild || "").toLowerCase();
  return slug ? "#/guilds/" + encodeURIComponent(slug) + "/chronicle?kind=" + kind : "";
}

// Chronicle level rows are prose today; keep the milestone levels named in
// the Gaming brief without adding another read or copying character details.
function isLevelMilestone(text) {
  return /\breached level (?:55|58|60)\b/i.test(text) ||
    /\b[A-Za-z'-]+\s+(?:55|58|60)\b/.test(text);
}

function lootMoments(read) {
  if (!hasData(read) || !Array.isArray(read.data.stories)) return [];
  return read.data.stories
    .filter((s) => s && s.item && (number(s.item.quality) || 0) >= MAJOR_QUALITY)
    .map((s) => ({
      kind: "loot",
      item: s.item,
      quality: number(s.item.quality),
      qualityName: s.item.quality_name || "",
      guild: s.guild || "",
      line: s.line || "",
      at: s.at || "",
      href: chronicleHref(s.guild, "loot"),
    }));
}

function chronicleMoments(read) {
  if (!hasData(read) || !Array.isArray(read.data.items)) return [];
  return read.data.items
    .filter((entry) => entry && (entry.kind === "first_kill" || entry.kind === "clear" ||
      (entry.kind === "level" && isLevelMilestone(entry.text || ""))))
    .map((entry) => ({
      kind: entry.kind,
      guild: entry.guild || "",
      line: entry.text || "",
      at: entry.at || "",
      href: chronicleHref(entry.guild, "levels"),
    }));
}

export function moments(loot, chronicle) {
  return [...lootMoments(loot), ...chronicleMoments(chronicle)]
    .sort((a, b) => (toSeconds(b.at) || 0) - (toSeconds(a.at) || 0));
}

export function recap(read, realm) {
  if (!hasData(read)) return null;
  const data = read.data;
  const candidates = [data, ...(Array.isArray(data.families) ? data.families : [])];
  const chosen = candidates.find((r) => r && (r.run || r.last)) || data;
  const run = chosen.run || chosen.last || null;
  const family = chosen.family || data.family || "";
  const guilds = hasData(realm) && Array.isArray(realm.data.guilds) ? realm.data.guilds : [];
  const guild = guilds.find((g) => g && String(g.family).toLowerCase() === String(family).toLowerCase());
  const slug = guild ? String(guild.name).toLowerCase() : "";
  const id = run && number(run.id);
  return {
    family,
    live: !!chosen.live,
    headline: chosen.headline || chosen.last && chosen.last.line || "",
    dungeon: run && run.dungeon || "",
    leader: run && run.leader || "",
    at: run && (run.started_at || run.ended_at) || "",
    partyLine: chosen.party_line || "",
    progressLine: chosen.progress && chosen.progress.line || chosen.last && chosen.last.line || "",
    href: id ? "#/runs/" + id : slug ? "#/guilds/" + encodeURIComponent(slug) + "/chronicle" : "",
  };
}

export function syncState(reads, now = Date.now()) {
  const list = reads || [];
  const complete = list.length > 0 && list.every(hasData);
  const ats = list.filter(hasData).map((r) => r.at).filter((at) => Number.isFinite(at) && at > 0);
  const lastSync = complete && ats.length === list.length ? Math.min(...ats) : null;
  const failed = list.some((r) => r && (r.error || r.failures > 0));
  const had = list.some(hasData);
  const stale = (had && failed) || (lastSync !== null && now - lastSync >= REFRESH_MS);
  const saved = !stale && list.some((r) => hasData(r) && r.saved);
  const state = !had && failed ? "error" : stale ? "stale" : saved ? "saved"
    : !complete ? "loading" : "fresh";
  return { lastSync, stale, saved, failed, complete, state };
}
