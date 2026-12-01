import {
  html, pageHead, sectionHead, notMeasured, value, item, state, pendingRead,
  readState, plural,
} from "../ui.js";
import { familyKeys } from "../families.js";
import { toSeconds } from "../models/time.js";
import * as G from "../models/gaming.js";

const REALM = "/api/realm";
const ROSTER = "/api/v2/roster";
const LOOT = "/api/loot";
const CHRONICLE = "/api/v2/chronicle";
const RECAP = "/api/recap";
const familyPath = (key) => "/api/family?family=" + encodeURIComponent(key);

function paths() {
  return [REALM, ROSTER, LOOT, CHRONICLE, RECAP, ...familyKeys().map(familyPath)];
}

function stamp(value) {
  const seconds = toSeconds(value);
  return seconds === null ? notMeasured("source time not measured") : new Date(seconds * 1000).toISOString();
}

function syncLine(sync) {
  if (sync.lastSync === null) {
    if (!sync.failed) return "Last sync not yet completed";
    return sync.stale
      ? "Last sync not yet completed (stale: showing available data after a failed read)"
      : "Last sync not yet completed (the world did not answer for every read)";
  }
  let line = "Last sync " + new Date(sync.lastSync).toISOString();
  if (sync.stale) {
    line += sync.failed
      ? " (stale: showing the last good data because a daily refresh failed)"
      : " (stale: the daily refresh is overdue)";
  } else if (sync.saved) line += " (showing the copy saved on this device while it refreshes)";
  return line;
}

function familySection(reads, families) {
  const cards = families.map((f) => html`<article class="card"><div class="row"><span class="card-title">${f.family}</span>${f.href ? html`<a href="${f.href}">Family board</a>` : ""}</div>${f.members.map((m) => html`<div class="row"><span class="b">${m.name}</span><span>${value(m.level, (n) => "L" + n)} ${m.class}</span><span class="muted">${m.activity}</span></div>`)}</article>`);
  const waiting = reads.filter((r) => readState(r) !== "ready").map((r) => pendingRead(r, 1));
  if (!cards.length && !waiting.length) return state("empty", "No families reported", "The realm read returned an empty family list.");
  return html`<div class="grid">${cards}</div>${waiting}`;
}

function guildSection(realm, guilds) {
  const wait = pendingRead(realm, 2);
  if (wait) return wait;
  if (!guilds.length) return state("empty", "No guilds reported", "The realm read returned an empty guild list.");
  return html`<div class="grid">${guilds.map((g) => html`<article class="card"><div class="row"><a class="card-title" href="${g.href}">${g.name}</a>${g.family ? html`<span class="tag tag-neutral">${g.family}</span>` : ""}</div><span>${g.headline}</span><span class="muted">${value(g.size, (n) => plural(n, "member"))}${g.needed === null ? "" : ", " + g.needed + " needed"}</span></article>`)}</div>`;
}

function momentSection(loot, chronicle, moments) {
  const waiting = [pendingRead(loot, 2), pendingRead(chronicle, 2)].filter(Boolean);
  if (!moments.length && waiting.length) return html`${waiting}`;
  if (!moments.length) return state("empty", "No major moments", "The current window has no epic or legendary loot, first kills, dungeon clears, or level milestones.");
  const labels = { first_kill: "First kill", clear: "Dungeon clear", level: "Level milestone" };
  return html`<div class="grid">${moments.map((m) => html`<article class="card"><div class="row">${m.item ? item(m.item) : ""}<span class="tag tag-neutral">${m.qualityName || labels[m.kind] || "Major moment"}</span></div>${m.href ? html`<a href="${m.href}">${m.line}</a>` : html`<span>${m.line}</span>`}<span class="muted">${m.guild} Chronicle ${stamp(m.at)}</span></article>`)}</div>${waiting}`;
}

function recapSection(read, recap) {
  const wait = pendingRead(read, 1);
  if (wait) return wait;
  if (!recap) return state("empty", "No run recap", "The recap read has no live or last run to show.");
  return html`<article class="card"><div class="row"><span class="card-title">${recap.headline}</span>${recap.live ? html`<span class="tag tag-accent">Live</span>` : ""}</div><span class="muted">${[recap.partyLine, recap.progressLine].filter(Boolean).join(" | ")}</span><div class="row"><span>${recap.dungeon}</span><span class="muted">${stamp(recap.at)}</span>${recap.href ? html`<a href="${recap.href}">Open the overseer story</a>` : ""}</div></article>`;
}

export default {
  reads: () => paths(),
  every: G.REFRESH_MS,
  title: () => "Gaming",
  render(ctx) {
    const familyReads = familyKeys().map((key) => ctx.get(familyPath(key)));
    const realm = ctx.get(REALM);
    const roster = ctx.get(ROSTER);
    const loot = ctx.get(LOOT);
    const chronicle = ctx.get(CHRONICLE);
    const recap = ctx.get(RECAP);
    const reads = paths().map((path) => ctx.get(path));
    const data = {
      families: G.families(familyReads, roster),
      guilds: G.guilds(realm, roster),
      moments: G.moments(loot, chronicle),
      recap: G.recap(recap, realm),
    };
    return html`${pageHead("Gaming", "Both families, both guilds, and the major moments, from the overseer reads.")}<p class="muted">${syncLine(G.syncState(reads))}</p>${sectionHead("1", "Families")}${familySection(familyReads, data.families)}${sectionHead("2", "Guilds")}${guildSection(realm, data.guilds)}${sectionHead("3", "Latest run")}${recapSection(recap, data.recap)}${sectionHead("4", "Major Moments")}${momentSection(loot, chronicle, data.moments)}`;
  },
};
