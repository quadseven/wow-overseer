// Badges on the section nav: Members carries the stuck count, Guilds the
// chronicle items new since this device's last visit. Each provider is
//   { section, reads: [paths] | (ctx) -> [paths], compute(get, ctx) -> {n, tone, label, href} | null }
// and is refreshed on its own clock, whatever view is on screen. Sections add
// their provider here.

import { toSeconds, fromClock } from "./models/time.js";
import { roster as rosterModel } from "./models/roster.js";

// Guilds: what /api/v2/chronicle (levels, runs, dungeon deaths) and /api/loot
// (notable loot) hold that is newer than the last visit, as the Chronicle tab
// tags it New. No badge on a first visit: everything would be new, so first-
// visit tabs skip both reads entirely.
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

function usesRoster(ctx) {
  return Boolean(ctx && Array.isArray(ctx.viewReads) && ctx.viewReads.includes("/api/v2/roster"));
}

// Members: a warn badge with the stuck count, reusing /api/v2/roster when the
// active view already polls it and falling back to /api/v2/stuck otherwise.
const members = {
  section: "members",
  reads: (ctx) => (usesRoster(ctx) ? [] : ["/api/v2/stuck"]),
  compute(get, ctx) {
    let n = 0;
    if (usesRoster(ctx)) {
      const stuck = rosterModel(get("/api/v2/roster")).stuck();
      n = stuck ? stuck.length : 0;
    } else {
      const s = get("/api/v2/stuck");
      n = s.data && Array.isArray(s.data.members) ? s.data.members.length : 0;
    }
    return n ? { n, tone: "warn", label: n + " stuck", href: "#/members?stuck=1" } : null;
  },
};

export default [guilds, members];
