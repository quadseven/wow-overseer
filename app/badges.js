// Section nav badges: Members (stuck count) and Guilds (new chronicle items).
// Provider: { section, reads: [paths] | (ctx) -> [paths], compute(get, ctx) }
import { toSeconds, fromClock } from "./models/time.js";

const guilds = {
  section: "guilds",
  reads: (ctx) => (ctx && ctx.previousVisit ? ["/api/v2/chronicle", "/api/loot"] : []),
  compute(get, ctx) {
    if (!ctx || !ctx.previousVisit) return null;
    const c = get("/api/v2/chronicle").data;
    if (!c) return null;
    const after = fromClock(ctx.previousVisit);
    const per = {};
    c.items.forEach((i) => { if (i.at > after) per[i.guild] = (per[i.guild] || 0) + 1; });
    const loot = get("/api/loot").data;
    ((loot && loot.stories) || []).forEach((s) => {
      if (c.guilds.includes(s.guild) && toSeconds(s.at) > after) per[s.guild] = (per[s.guild] || 0) + 1;
    });
    const n = Object.values(per).reduce((a, b) => a + b, 0);
    if (!n) return null;
    const top = Object.keys(per).sort((a, b) => per[b] - per[a])[0];
    return { n, tone: "accent", label: n + " new in the chronicle since your last visit", href: "#/guilds/" + top.toLowerCase() + "/chronicle" };
  },
};

const usesRoster = (ctx) => Boolean(ctx && Array.isArray(ctx.viewReads) && ctx.viewReads.includes("/api/v2/roster"));

const members = {
  section: "members",
  reads: (ctx) => (usesRoster(ctx) ? [] : ["/api/v2/stuck"]),
  compute(get, ctx) {
    let n = 0;
    if (usesRoster(ctx)) {
      const r = get("/api/v2/roster");
      n = r && r.data && !r.error && Array.isArray(r.data.members) ? r.data.members.filter((m) => m && m.stuck).length : 0;
    } else {
      const s = get("/api/v2/stuck");
      n = s.data && Array.isArray(s.data.members) ? s.data.members.length : 0;
    }
    return n ? { n, tone: "warn", label: n + " stuck", href: "#/members?stuck=1" } : null;
  },
};

export default [guilds, members];
