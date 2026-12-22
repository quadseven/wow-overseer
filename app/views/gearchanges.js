import { html, pageHead, readState, notMeasured, pendingRead, state, item, plural, memberHref } from "../ui.js";
import { load, peek } from "../api.js";
import { CHANGE_LIMIT, changeTime, changesPath, markSeen, observedMarker, pageKey, since, unreadChanges } from "../models/gearchanges.js";
import { toSeconds, since as timeSince } from "../models/time.js";
import { liveQuery, setQuery, sectionTabs } from "./_members.js";
import { redrawWithFocus } from "../focus.js";

const SEP = " \u00b7 ";

export function grouped(changes) {
  const rows = (changes || []).slice().sort((a, b) => {
    const rank = (x) => x.kind === "worn" && x.item_level_change > 0 ? 0 : x.kind === "worn" ? 1 : 2;
    return rank(a) - rank(b) || (changeTime(b.at) || 0) - (changeTime(a.at) || 0);
  });
  const groups = new Map();
  rows.forEach((row) => groups.set(row.character, [...(groups.get(row.character) || []), row]));
  return [...groups.entries()];
}

// One change as a rail row: the rail and the delta chip carry the verdict
// (ok for an upgrade, bad for a downgrade, neutral for loot and sidegrades),
// the meta line says what happened and how long ago, in that order. The
// replaced item keeps its tooltip link; the stat comparison still loads
// underneath for a worn change with both items recorded.
function itemRow(row) {
  const worn = row.kind === "worn";
  const change = worn ? row.item_level_change : null;
  const tone = change > 0 ? " ok" : change < 0 ? " bad" : "";
  const delta = !worn
    ? html`<span class="gc-delta dim">looted</span>`
    : change ? html`<span class="gc-delta${tone} num">${change > 0 ? "+" : ""}${change} iLvl</span>` : "";
  const replaced = row.replaced === "was empty"
    ? "slot was empty"
    : row.replaced === "not recorded"
      ? "previous item not recorded"
      : html`replaced ${item({ entry: row.prior_entry, name: row.replaced, quality: row.prior_quality })} (ilvl ${row.prior_item_level})`;
  const at = changeTime(row.at);
  const ago = timeSince(at === null ? null : at / 1000);
  const meta = worn ? html`Worn${SEP}${replaced}${SEP}${ago}${change < 0 ? html`${SEP}<span class="bad">a downgrade</span>` : ""}` : html`Not recorded as worn${SEP}${ago}`;
  const diff = worn && row.prior_entry && row.entry
    ? html`<span class="gc-diff" data-compare="${row.prior_entry},${row.entry}">Loading stat changes</span>` : "";
  return html`<div class="card gc-row"><span class="gc-rail${tone}"></span><div class="gc-main"><div class="gc-top"><strong>${item({ entry: row.entry, name: row.item, quality: row.quality })}</strong>${delta}</div><div class="gc-meta">${meta}</div>${diff}</div></div>`;
}

function number(v) { return Number.isFinite(Number(v)) ? Number(v) : 0; }

function statMap(lines) {
  const values = {};
  (lines || []).forEach((line) => {
    const match = String(line).match(/^([+-]?\d+)\s+(.+)$/);
    if (match) values[match[2]] = number(match[1]);
  });
  return values;
}

export function compareItems(prior, next) {
  const a = prior && prior.tooltip || {}, b = next && next.tooltip || {};
  const left = statMap(a.stats), right = statMap(b.stats);
  const names = new Set([...Object.keys(left), ...Object.keys(right)]);
  const changes = [...names].map((name) => [name, (right[name] || 0) - (left[name] || 0)]).filter(([, delta]) => delta);
  [["Armor", number(b.armor) - number(a.armor)], ["DPS", number(b.damage && b.damage.dps) - number(a.damage && a.damage.dps)], ["item level", number(b.item_level) - number(a.item_level)]].forEach(([name, delta]) => { if (delta) changes.push([name, delta]); });
  return changes.map(([name, delta]) => `${delta > 0 ? "+" : ""}${delta} ${name} ${delta > 0 ? "gain" : "loss"}`).join(", ") || "No stat changes";
}

function fillComparisons(main) {
  main.querySelectorAll("[data-compare]").forEach((node) => {
    const [prior, next] = node.getAttribute("data-compare").split(",").map(Number);
    Promise.all([load("/api/item?entry=" + prior), load("/api/item?entry=" + next)]).then(() => {
      const before = peek("/api/item?entry=" + prior).data;
      const after = peek("/api/item?entry=" + next).data;
      node.textContent = before && after ? compareItems(before, after) : "Stat changes unavailable";
    }).catch((err) => {
      // load() never rejects, but a malformed item answer can still throw in
      // compareItems; say so rather than leave "Loading stat changes" up.
      node.textContent = "Stat changes unavailable";
      console.warn("gear stat comparison failed", err);
    });
  });
}


// The head's one computed line: what the fetched feed holds, counted over
// every change in it, whichever filter is on. Equips are the worn changes,
// upgrades the worn ones that gained item level, downgrades the worn ones
// that lost item level, looted the rest.
export function summarize(changes) {
  const rows = changes || [];
  const out = { equips: 0, upgrades: 0, downgrades: 0, looted: 0, members: 0 };
  const seen = new Set();
  for (const row of rows) {
    seen.add(row.character);
    if (row.kind === "worn") {
      out.equips += 1;
      if (row.item_level_change > 0) out.upgrades += 1;
      else if (row.item_level_change < 0) out.downgrades += 1;
    } else {
      out.looted += 1;
    }
  }
  out.members = seen.size;
  return out;
}

// The marker as a person reads it: "Thu 13:20", never the raw ISO string.
function sinceLabel(iso) {
  const t = toSeconds(iso);
  if (t === null) return "your last visit";
  const d = new Date(t * 1000);
  return d.toLocaleDateString("en-US", { weekday: "short" }) + " " + d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

function summaryLine(data, key) {
  const counts = summarize(data && data.changes);
  const label = sinceLabel(since(key));
  const lead = counts.downgrades > 0
    ? html`<span class="bad">${plural(counts.downgrades, "downgrade")}</span> ${counts.downgrades === 1 ? "needs" : "need"} review since ${label}.`
    : `No downgrades since ${label}.`;
  const rest = `${plural(counts.equips, "equip")}, ${plural(counts.upgrades, "upgrade")}, ${counts.looted} looted across ${plural(counts.members, "member")}.`;
  return html`${lead} ${rest}`;
}

// A member's header over their changes: their name links to their page, and
// the aside carries the guild and how many changes the group holds.
function memberHead(name, rows) {
  const guild = rows[0] && rows[0].guild;
  const aside = (guild ? guild + SEP : "") + plural(rows.length, "change");
  return html`<div class="gc-member-head"><a class="gc-name" href="${memberHref(name)}">${name}</a><span class="dim">${aside}</span></div>`;
}

// The feed's filters, living in the URL query like the rest of the section:
// `kind` is worn (the default), upgrades, downgrades or looted, and `guild`
// narrows to one guild's changes. An unknown kind reads as the default, never
// as an empty feed.
const KINDS = [
  ["worn", "Worn"],
  ["upgrades", "Upgrades only"],
  ["downgrades", "Downgrades"],
  ["looted", "Looted"],
];

export function filterFromQuery(query) {
  const q = query || {};
  return {
    kind: KINDS.some(([kind]) => kind === q.kind) ? q.kind : "worn",
    guild: q.guild || "",
  };
}

export function visible(changes, filter) {
  const rows = changes || [];
  const byKind = filter.kind === "upgrades"
    ? rows.filter((row) => row.kind === "worn" && row.item_level_change > 0)
    : filter.kind === "downgrades"
      ? rows.filter((row) => row.kind === "worn" && row.item_level_change < 0)
      : rows.filter((row) => (filter.kind === "looted" ? row.kind !== "worn" : row.kind === "worn"));
  return filter.guild ? byKind.filter((row) => row.guild === filter.guild) : byKind;
}

function filterBar(data, filter) {
  const changes = (data && data.changes) || [];
  const guilds = [...new Set(changes.map((row) => row.guild).filter(Boolean))];
  const scoped = filter.guild ? changes.filter((row) => row.guild === filter.guild) : changes;
  const counts = summarize(scoped);
  const kindCount = {
    worn: counts.equips,
    upgrades: counts.upgrades,
    downgrades: counts.downgrades,
    looted: counts.looted,
  };
  return html`<div class="gc-bar"><div class="gc-chips" role="group" aria-label="Show">${KINDS.map(([kind, label]) => html`<button type="button" class="chip" data-gc-kind="${kind}" aria-pressed="${filter.kind === kind ? "true" : "false"}">${label}<span class="dim num" data-gc-count>${kindCount[kind]}</span></button>`)}${guilds.map((g) => html`<button type="button" class="chip" data-gc-guild="${g}" aria-pressed="${filter.guild === g ? "true" : "false"}">${g}</button>`)}</div></div>`;
}

const NO_MATCH = {
  worn: "No equips since then",
  upgrades: "No upgrades since then",
  downgrades: "No downgrades since then",
  looted: "No loot since then",
};

export function bindMarkSeen(main, redraw = () => window.dispatchEvent(new Event("overseer:redraw"))) {
  main.querySelectorAll("[data-mark-seen]").forEach((button) => button.addEventListener("click", () => {
    if (markSeen(button.getAttribute("data-mark-seen"), undefined, button.getAttribute("data-seen-marker"))) {
      redraw();
    }
  }));
}

export function renderFeed(data, key, member = "", filter = null) {
  const changes = unreadChanges(data, key);
  const all = grouped(changes);
  const groups = filter ? grouped(visible(changes, filter)) : all;
  const body = groups.length
    ? groups.map(([name, rows]) => html`<section class="gc-member">${memberHead(name, rows)}${rows.map(itemRow)}</section>`)
    : filter && all.length
      ? state("empty", NO_MATCH[filter.kind], "The feed has changes, but none match the filters on. The summary above counts everything in the feed.")
      : state("empty", "No gear changes since then", member ? "This character has no recorded loot or equips in this period." : "The guilds have no recorded loot or equips in this period.");
  const marker = changes.length ? observedMarker(data, key) : null;
  const limited = data?.limited === true;
  const notice = limited ? html`<p class="dim">${marker
    ? "More gear changes follow. Mark the complete part of this batch seen to continue."
    : `This batch cannot be marked seen. The read covers up to ${CHANGE_LIMIT} changes at one timestamp.`}</p>` : "";
  const action = marker ? html`<button type="button" class="btn btn-secondary" data-mark-seen="${key}" data-seen-marker="${marker}">${limited ? "Mark batch seen" : "Mark all seen"}</button>` : "";
  const unread = { changes };
  return html`<div class="gc-head"><p class="gc-summary">${summaryLine(unread, key)}</p>${action}</div>${notice}${filter ? filterBar(unread, filter) : ""}${body}`;
}

export default {
  css: ["views/members.css", "views/gearchanges.css"],
  reads: () => [changesPath(pageKey())],
  every: 30000,
  title: () => "Gear changes",
  render(ctx) {
    const key = pageKey();
    const read = ctx.get(changesPath(key));
    const wait = pendingRead(read, 1);
    if (wait) {
      const loading = readState(read) === "loading";
      const top = html`${pageHead({
        title: "Gear changes",
        aside: "worn gear and loot since your last visit",
        summary: loading ? "Reading gear changes..." : html`Gear changes are ${notMeasured()}: the world did not answer.`,
        tone: loading ? "" : "bad",
      })}${sectionTabs("gear")}`;
      return html`${top}${wait}`;
    }
    const unread = { changes: unreadChanges(read.data, key) };
    const counts = summarize(unread.changes);
    const top = html`${pageHead({
      title: "Gear changes",
      aside: "worn gear and loot since your last visit",
      summary: summaryLine(unread, key),
      tone: counts.downgrades > 0 ? "bad" : "ok",
    })}${sectionTabs("gear")}`;
    return html`${top}<div data-region="gc-feed">${renderFeed(read.data, key, "", filterFromQuery(liveQuery()))}</div>`;
  },
  after(main, ctx) {
    const region = main.querySelectorAll("[data-region=gc-feed]")[0] || null;
    const bind = () => {
      fillComparisons(main);
      bindMarkSeen(main);
    };
    bind();
    if (!region) return;
    region.addEventListener("click", (event) => {
      const chip = event.target && event.target.closest ? event.target.closest("[data-gc-kind], [data-gc-guild]") : null;
      if (!chip) return;
      const patch = chip.hasAttribute("data-gc-kind")
        ? { kind: chip.getAttribute("data-gc-kind") }
        : { guild: liveQuery().guild === chip.getAttribute("data-gc-guild") ? "" : chip.getAttribute("data-gc-guild") };
      const q = setQuery(patch);
      const key = pageKey();
      const read = ctx.get(changesPath(key));
      redrawWithFocus(region, () => {
        // nosemgrep: elder-js-unescaped-html-sink -- the ui.js html tag escapes every value renderFeed interpolates
        region.innerHTML = html`${renderFeed(read && read.data, key, "", filterFromQuery(q))}`.s;
        bind();
      });
    });
  },
};
