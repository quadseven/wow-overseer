// Economy: bags and gold, the auction house, trades, skill levels and the
// guild bank. Every number is the server's: /api/wealth for purses, bags and
// auctions, /api/trades for professions (and ?skill= for one trade's crafts),
// /api/client/guildbank for the vaults. Which family, character, trade and
// guild is shown lives in the URL query, so every state can be linked.

import { html, raw, isHttps, pageHead, sectionHead, cardHead, contextLink, tabs, item, notMeasured, gold, plural, duration, pendingRead, readState, state, classVar, memberHref, member, filterField, announceStatus } from "../ui.js";
import { build } from "../router.js";
import { familyKeys } from "../families.js";
import { since, fromClock } from "../models/time.js";
import { jumpToTarget } from "../focus.js";

const TABS = [
  ["gold", "Bags and gold"],
  ["auction", "Auction house"],
  ["trades", "Trades"],
  ["professions", "Skill levels"],
  ["bank", "Guild bank"],
];
const WEALTH = "/api/wealth";
const TRADES = "/api/trades";
const ROWS_SHOWN = 40;
const DUNGEONS_SHOWN = 12;
// <details> the reader opened or shut, kept across redraws: key -> open.
const folds = new Map();

const cap = (s) => String(s || "").charAt(0).toUpperCase() + String(s || "").slice(1);
// The server writes clauses; the page shows them as sentences.
const sentence = (t) => { const x = cap(String(t || "").trim()); return !x || /[.!?]$/.test(x) ? x : x + "."; };
const isNum = (v) => v !== null && v !== undefined && v !== "" && Number.isFinite(Number(v));
const pct = (n) => Math.max(0, Math.min(100, Math.round(Number(n) || 0)));
const ecoHref = (tab, query) => build(tab === "gold" ? ["economy"] : ["economy", tab], query || {});
const skillPath = (skill, family) => TRADES + "?skill=" + encodeURIComponent(skill) + "&family=" + encodeURIComponent(family);
const bankPath = (name) => "/api/client/guildbank?name=" + encodeURIComponent(name);

function money(m) {
  return m && m.total !== undefined && m.total !== null ? html`<span class="eco-gold">${gold(m.total)}</span>` : notMeasured();
}

function bar(percent, tone) {
  return html`<span class="eco-bar${tone ? " " + tone : ""}" aria-hidden="true"><span style="width:${pct(percent)}%"></span></span>`;
}

function chipLink(label, href, on) {
  return html`<a class="chip eco-pick" href="${href}"${on ? raw(' aria-current="true"') : ""}>${label}</a>`;
}

function fold(key, summary, body, openByDefault) {
  const open = folds.has(key) ? folds.get(key) : !!openByDefault;
  return html`<details class="eco-fold" data-fold="${key}"${open ? raw(" open") : ""}><summary>${summary}</summary>${body}</details>`;
}

function itemOf(it) {
  return item({ entry: it.entry, name: it.name, quality: it.quality, icon: it.icon });
}

// ---- bags and gold ------------------------------------------------------------

function greys(m) {
  let copper = 0;
  (m.containers || []).forEach((c) => (c.items || []).forEach((it) => { if (it.quality === 0) copper += Number(it.value_copper) || 0; }));
  return copper;
}

function bagsWorn(m) {
  const counts = new Map();
  (m.containers || []).filter((c) => c.key !== "backpack").forEach((c) => counts.set(c.name, (counts.get(c.name) || 0) + 1));
  if (!counts.size) return "no bags worn";
  return Array.from(counts, ([name, n]) => (n > 1 ? n + " " + name : name)).join(", ");
}

function bagCard(m) {
  if (!m.present) {
    return html`<div class="card eco-bag"><span class="eco-name" style="color:${classVar(m.class)}">${m.name}</span><span class="muted">${m.absent_note || "Not read this time."}</span></div>`;
  }
  const r = m.room || {};
  const tone = r.tone ? "warn" : "";
  const grey = greys(m);
  return html`<a class="card eco-bag" href="${memberHref(m.name, "bags")}">
<div class="eco-line"><span class="eco-name" style="color:${classVar(m.class)}">${m.name}</span>${money(m.money)}</div>
<div class="eco-fill">${bar(r.percent, tone)}<span class="${tone}">${pct(r.percent)}% full</span></div>
<span class="eco-meta">${m.capacity ? m.capacity.used + " of " + m.capacity.slots + " slots" : notMeasured()} | ${grey ? "greys worth " + gold(grey) : "no greys"} | ${bagsWorn(m)}</span></a>`;
}

// The junk each member is carrying for a vendor. Titled by the junk, not a
// route: which town the next vendor trip stops in is not measured, and the
// note inside says so.
function vendorRoute(members) {
  const rows = [];
  members.forEach((m) => {
    const pile = ((m.fates && m.fates.piles) || []).find((p) => p.key === "junk");
    if (pile) rows.push({ m, pile });
  });
  const body = rows.length
    ? rows.map(({ m, pile }) => html`<div class="eco-route"><span>${member({ name: m.name, cls: m.class })}</span><span>${pile.count} of junk</span><span class="muted">${sentence(pile.route)}${pile.blocker ? html` <span class="warn">${sentence("held: " + pile.blocker)}</span>` : ""}</span></div>`)
    : html`<div class="eco-route-empty muted">Nobody is carrying junk for a vendor right now.</div>`;
  return html`<div class="card eco-list"><h2 class="eco-list-title">Junk waiting for a vendor</h2>${body}<div class="eco-note">Which town the next vendor trip stops in is not measured.</div></div>`;
}

// The bags that need a vendor first: at least 85 per cent full, worst first.
// The full grid sits behind a fold below; this list is the tab's answer.
const ATTENTION_PCT = 85;

function attentionList(members) {
  const rows = members
    .filter((m) => m.present && m.room && pct(m.room.percent) >= ATTENTION_PCT)
    .slice()
    .sort((a, b) => pct(b.room.percent) - pct(a.room.percent));
  if (!rows.length) return "";
  return html`<div class="card eco-list"><h2 class="eco-list-title">Bags needing attention</h2>${rows.map((m) => html`<a class="eco-rich" href="${memberHref(m.name, "bags")}"><span class="eco-name" style="color:${classVar(m.class)}">${m.name}</span>${bar(m.room.percent, "warn")}<span class="num">${pct(m.room.percent)}% full</span></a>`)}</div>`;
}

function sideTotal(p, side) {
  let copper = 0;
  let seen = 0;
  p.members.filter((m) => side.names.includes(m.name) && m.money).forEach((m) => { copper += m.money.total; seen += 1; });
  return { label: side.guild + ", " + side.family + "'s family", value: seen ? html`<span class="eco-gold">${gold(copper)}</span>` : notMeasured(), sub: plural(seen, "purse") };
}

function totals(p) {
  const fam = p.family || {};
  const cards = (p.sides || []).map((s) => sideTotal(p, s));
  cards.push({ label: "Both families", value: money(fam.money), sub: "across " + plural(fam.present || 0, "purse") });
  cards.push({ label: "Carried goods", value: money(fam.vendor), sub: "what a vendor would pay" });
  return html`<div class="eco-totals">${cards.map((c) => html`<div class="card"><span class="eco-k">${c.label}</span><span class="eco-v">${c.value}</span><span class="eco-meta">${c.sub}</span></div>`)}</div>`;
}

const RICH_SHOWN = 5;

function richList(members) {
  const withMoney = members.filter((m) => m.money);
  const top = Math.max(1, ...withMoney.map((m) => m.money.total));
  const rows = withMoney.slice().sort((a, b) => b.money.total - a.money.total);
  const row = (m) => html`<a class="eco-rich" href="${memberHref(m.name)}"><span><span class="eco-name" style="color:${classVar(m.class)}">${m.name}</span> <span class="muted">${m.guild || ""}</span></span>${bar((100 * m.money.total) / top, "gold")}<span class="num">${gold(m.money.total)}</span></a>`;
  const rest = rows.length > RICH_SHOWN
    ? fold("rich|more", plural(rows.length - RICH_SHOWN, "more purse"), html`${rows.slice(RICH_SHOWN).map(row)}`)
    : "";
  return html`<div class="card eco-list"><h2 class="eco-list-title">Purses, richest first</h2>${rows.slice(0, RICH_SHOWN).map(row)}${rest}</div>`;
}

// Totals first, then the bags that need attention, then the junk, and only
// then the full grid of bags, behind a fold: the tab answers its question
// before it inventories.
function goldTab(p) {
  const order = [];
  (p.sides || []).forEach((s) => s.names.forEach((n) => order.push(n)));
  const byName = new Map(p.members.map((m) => [m.name, m]));
  const members = order.map((n) => byName.get(n)).filter(Boolean).concat(p.members.filter((m) => !order.includes(m.name)));
  return html`${totals(p)}${attentionList(members)}${vendorRoute(members)}${fold("bags|all", "All bags", html`<div class="eco-bags">${members.map(bagCard)}</div>`)}${richList(members)}
<p class="eco-note">${p.saved_note || ""}</p>`;
}

// ---- auction house ------------------------------------------------------------

function left(at) {
  if (!at) return notMeasured();
  const secs = Number(at) - Date.now() / 1000;
  return secs <= 0 ? "ended" : duration(secs);
}

function bidOf(r) { return r.has_bid ? gold(r.bid.total) : html`${gold(r.start.total)} <span class="muted">start</span>`; }
function buyoutOf(r) { return r.buyout_label ? gold(r.buyout.total) : html`<span class="muted">none</span>`; }

function ticketSentence(s) {
  if (!s) return "";
  const t = s.ticket || {};
  if (!isHttps(t.url)) return html`${s.before}${t.label}${s.after}`;
  return html`${s.before}<a href="${t.url}" target="_blank" rel="noopener">${t.label}</a>${s.after}`;
}

// The time left on a phone card, as a tag: it warns under an hour, when a
// listing can still be acted on, and says ended once it has.
function leftTag(r) {
  if (!r.expires_at) return notMeasured();
  const secs = Number(r.expires_at) - Date.now() / 1000;
  if (secs <= 0) return html`<span class="tag eco-auc-left">ended</span>`;
  return html`<span class="tag eco-auc-left" data-gt="${secs < 3600 ? "warn" : "dim"}">${duration(secs)} left</span>`;
}

function auctionTab(a) {
  const rows = a.listings || [];
  const foot = html`<p class="eco-note">Listings by family characters only. Market prices from the auction bot are not shown as ours.${a.tracked ? "" : " " + a.caveat}</p>`;
  if (!rows.length) {
    const e = a.empty || {};
    const lead = a.any ? "Nothing listed by the family right now." : e.lead || "Nothing listed.";
    return html`${state("empty", lead, html`${a.any ? "" : e.body || ""} ${ticketSentence(e.why)}`)}${foot}`;
  }
  const seller = (r) => (r.owner ? html`<a href="${memberHref(r.owner)}">${r.owner}</a>` : notMeasured("unknown"));
  return html`<div class="card eco-auc-table"><table class="table"><thead><tr><th>Item</th><th>Qty</th><th>Seller</th><th>Bid</th><th>Buyout</th><th>Left</th></tr></thead><tbody>
${rows.map((r) => html`<tr><td>${itemOf(r.item)}</td><td class="num">${r.item.count || 1}</td><td>${seller(r)}</td><td>${bidOf(r)}</td><td>${buyoutOf(r)}</td><td class="muted">${left(r.expires_at)}</td></tr>`)}</tbody></table></div>
<div class="eco-auc-cards">${rows.map((r) => html`<div class="card eco-auc-card"><div class="eco-line">${itemOf(r.item)}<span class="muted">x${r.item.count || 1}</span>${r.buyout_label ? html`<span class="eco-gold eco-auc-buy">${gold(r.buyout.total)}</span>` : html`<span class="muted">no buyout</span>`}</div><div class="eco-line"><span class="eco-meta">Bid ${bidOf(r)}</span>${leftTag(r)}</div><div class="eco-line"><span class="eco-meta">Seller</span>${seller(r)}</div></div>`)}</div>${foot}`;
}

// ---- trades -----------------------------------------------------------------

function chosenFamily(p, q) {
  const fams = p.families && p.families.length ? p.families : [p];
  return fams.find((f) => String(f.family).toLowerCase() === (q.family || "").toLowerCase()) || fams[0];
}

function craftRow(c, groupState) {
  const who = groupState === "k" ? ["Knows", c.known_by, c.known_more] : ["Can learn", c.can_learn, c.can_learn_more];
  const names = who[1] || [];
  return html`<div class="eco-craft"><span>${c.name} <span class="muted">asks ${c.rank}</span></span>${names.length ? html`<span class="eco-who">${who[0]}${names.map((n) => html`<a class="eco-namechip" href="${memberHref(n)}"><span>${n}</span></a>`)}${who[2] ? html`<span>+${who[2]}</span>` : ""}</span>` : ""}</div>`;
}

function craftGroup(key, list, idx, g) {
  const color = g.state === "k" ? "ok" : g.state === "l" ? "accent" : "muted";
  const head = html`<span>${g.label}</span><span class="${color} num">${g.count}</span>`;
  if (!g.count) return html`<div class="eco-group-empty">${head}</div>`;
  const crafts = list.crafts.filter((c) => c.states.charAt(idx) === g.state);
  const shown = crafts.slice(0, ROWS_SHOWN).map((c) => craftRow(c, g.state));
  const rest = crafts.length > ROWS_SHOWN
    ? fold(key + "|more", html`${plural(crafts.length - ROWS_SHOWN, "more craft")}`, html`${crafts.slice(ROWS_SHOWN).map((c) => craftRow(c, g.state))}`)
    : "";
  return fold(key, head, html`<div class="eco-crafts">${shown}${rest}</div>`, g.state === "l");
}

function groupLinks(prof, hrefOpen) {
  const c = prof.counts || {};
  const name = cap(prof.name);
  const rows = [["Known", c.known, "ok"], ["Ready to learn now", c.learnable, "accent"], ["Needs more skill", c.skill, "muted"]];
  return rows.map(([label, n, color]) => contextLink(
    html`<span>${label}</span><span class="${color} num">${n === undefined ? notMeasured() : n}</span>`,
    "in " + name,
    hrefOpen,
    { cls: "eco-group-link" },
  ));
}

function profCard(fam, prof, ctx, get) {
  const q = ctx.query;
  const isOpen = !!q.family && String(q.open || "") === String(prof.skill);
  const read = isOpen ? get(skillPath(prof.skill, fam.family)) : null;
  const list = read && read.data && (read.data.views || []).length ? read.data : null;
  const at = list ? list.views.findIndex((v) => v.key === (q.who || "")) : -1;
  const idx = at < 0 ? 0 : at;
  const view = list ? list.views[idx] : null;
  const percent = view ? view.percent : prof.percent;
  const brief = view ? view.brief : prof.brief;
  const ready = view ? (view.counts || {}).l : (prof.counts || {}).learnable;
  const base = { family: fam.family.toLowerCase(), who: q.who || "" };
  const hrefOpen = ecoHref("trades", Object.assign({}, base, { open: prof.skill }));
  const hrefShut = ecoHref("trades", base);
  let body;
  if (!isOpen) body = html`<div class="eco-groups">${groupLinks(prof, hrefOpen)}</div>`;
  else if (!list) body = html`<div class="eco-groups">${pendingRead(read, 1) || state("unmeasured", "The crafts for this trade are not measured.")}</div>`;
  else body = html`<div class="eco-groups">${(view.groups || []).map((g) => craftGroup(fam.family + "|" + prof.skill + "|" + g.state, list, idx, g))}</div><span class="eco-meta">${list.reagents_line}</span>`;
  const name = cap(prof.name);
  return html`<div class="card eco-prof${ready ? " ready" : ""}" id="trade-${prof.skill}">
<div class="eco-line">${cardHead(name, 3, "eco-trade")}<span class="num${percent >= 75 ? " ok" : ""}">${percent}%</span></div>
<span class="eco-sub">${sentence(brief)}</span>${bar(percent, "accent")}${body}
${isOpen ? contextLink("Hide the crafts", "for " + name, hrefShut, { cls: "eco-shut" }) : contextLink("Show the crafts", "for " + name, hrefOpen, { cls: "eco-shut" })}</div>`;
}

function hundred(fam, ctx, get) {
  const g = fam.goal;
  if (!g) return state("unmeasured", "The hundred per cent is not measured on this server.");
  const q = ctx.query;
  const who = (g.people || []).map((p) => chipLink(p.label, ecoHref("trades", { family: fam.family.toLowerCase(), who: p.key, open: q.open || "" }), (q.who || "") === p.key));
  return html`<section class="section" id="trades-01">${sectionHead("01", "The hundred per cent")}
<p class="eco-sub">${sentence(g.empty_note || g.line)}</p>
<div class="eco-chips" role="group" aria-label="Whose crafts">${who}</div>
<div class="eco-profs">${(g.professions || []).map((prof) => profCard(fam, prof, ctx, get))}</div></section>`;
}

function branchesBody(g) {
  const rows = (g && g.specs) || [];
  if (!rows.length) return state("empty", "No branch is planned for this family.");
  return html`<div class="card eco-list">${rows.map((s) => html`<div class="eco-pair"><span class="eco-trade-s">${s.label}<span class="muted">${s.profession}</span></span><div class="eco-pair-body">${s.holder ? html`<span>${member({ name: s.holder })} takes it.</span>` : ""}<span>${sentence(s.line)}</span>${s.why ? fold("spec|" + s.spec, "Why", html`<p class="eco-why">${s.why}</p>`) : ""}</div></div>`)}</div>`;
}

function ladderBody(g) {
  const rows = (g && g.hierarchy) || [];
  return html`<p class="eco-sub muted">Who takes which specialization first: the family at the top, then the slots nobody fills.</p>
<div class="card eco-list">${rows.map((r) => html`<div class="eco-rung"><span class="muted num">${r.rank}</span><span class="eco-trade-s">${r.label}<span class="muted">${r.profession}</span></span><span>${r.holder ? member({ name: r.holder }) : html`<span class="muted">open slot</span>`}</span><span class="num">${plural(r.unlocks || 0, "craft")}</span></div>`)}</div>
${g ? fold("ladder|how", "How this is ordered, and what cannot be asked", html`<p class="eco-why">${sentence(g.order)}</p><p class="eco-why warn">${sentence(g.limit_line)}</p><p class="eco-why">${sentence(g.grant_line)}</p>`) : ""}`;
}

function nobodyBody(fam) {
  const gaps = fam.gaps || [];
  const lines = Array.from(new Set(gaps.map((x) => String(x.line || "").replace(/^[^:]+:\s*/, "")).filter(Boolean)));
  return gaps.length
    ? html`<div class="eco-chips">${gaps.map((x) => html`<span class="tag tag-warn eco-gap">${cap(x.name)}</span>`)}<span class="eco-sub muted">Nobody in the guild holds these, so nothing they make can come from inside it.</span></div>${lines.map((l) => html`<p class="eco-why">${sentence(l)}</p>`)}`
    : html`<p class="eco-sub">Every trade has somebody in the guild who holds it.</p>`;
}

function missingRecipe(r) {
  const src = (r.sources || [])[0];
  return html`<div class="eco-recipe">${itemOf(r)}<span class="eco-meta">${sentence(r.reach_line)}${src ? " " + sentence(src.line) : ""}</span></div>`;
}

function crafterHierarchy(t) {
  const holders = (t.holders || []).slice().sort((a, b) => (b.value || 0) - (a.value || 0));
  if (!holders.length) return "";
  const assigned = new Set(t.assigned || []);
  const masters = holders.filter((h) => assigned.has(h.who));
  const others = holders.filter((h) => !assigned.has(h.who));
  const ordered = masters.concat(others);
  const chip = (h, isMaster) => html`<span class="eco-hier-chip">${member({ name: h.who })}${isMaster ? html` <span class="tag tag-accent">Master</span>` : ""}<span class="muted num">${h.value || 0}</span></span>`;
  return html`<div class="eco-hierarchy"><span class="eco-meta">New recipes go to:</span> ${ordered.map((h) => chip(h, assigned.has(h.who)))}<span class="eco-meta muted">- first copy to the master, duplicates fan out.</span></div>`;
}

function needsBody(fam) {
  const rows = (fam.trades || []).filter((t) => t.held);
  return html`<div class="card eco-list">${rows.map((t) => html`<div class="eco-pair"><span class="eco-trade-s">${cap(t.name)}</span><div class="eco-pair-body">${crafterHierarchy(t)}<span>${t.missing_count ? sentence(t.missing_head) : "Everything the recipe items list is known."}</span><span class="eco-meta">${sentence(t.trainer_line)}</span>${(t.missing || []).length ? fold("need|" + fam.family + "|" + t.skill, plural(t.missing.length, "recipe") + " to find", html`${t.missing.map(missingRecipe)}`) : ""}</div></div>`)}</div>`;
}

function dungeonCard(d) {
  return html`<div class="card eco-dungeon"><span class="eco-trade">${d.name}</span><span class="eco-meta">${sentence(d.level_line)}</span><span class="eco-sub">${sentence(d.line)}</span>
${(d.recipes || []).map((r) => html`<div class="eco-recipe">${itemOf(r)}<span class="eco-meta">${(r.chips || []).map((c) => c.text).join(" | ")}</span></div>`)}</div>`;
}

function rareBody(fam) {
  const d = fam.dungeons;
  if (!d) return state("unmeasured", "Dungeon recipes are not measured on this server.");
  const list = d.dungeons || [];
  const rest = list.length > DUNGEONS_SHOWN
    ? fold("dungeons|" + fam.family, plural(list.length - DUNGEONS_SHOWN, "more dungeon"), html`<div class="eco-dungeons">${list.slice(DUNGEONS_SHOWN).map(dungeonCard)}</div>`)
    : "";
  return html`<p class="eco-sub">${sentence(d.line)}</p>
<div class="eco-dungeons">${list.slice(0, DUNGEONS_SHOWN).map(dungeonCard)}</div>${rest}`;
}

// The six trades sections: a sticky anchor row jumps to each, and sections
// 02 to 06 start folded on a phone (open on a wide screen), so the tab is
// one screen of choices before it is six screens of scroll. A fold the
// reader opened or shut keeps its state across redraws, like every fold.
const TRADE_SECTIONS = [
  ["01", "The hundred per cent"],
  ["02", "Who takes which branch"],
  ["03", "The order of crafters"],
  ["04", "What nobody holds"],
  ["05", "What each trade still needs"],
  ["06", "Rare recipes by dungeon"],
];

function anchors() {
  return html`<nav class="eco-anchors" aria-label="Trades sections">${TRADE_SECTIONS.map(([n, label]) => html`<button type="button" class="chip eco-jump" data-jump="trades-${n}">${label}</button>`)}</nav>`;
}

function sectionFold(num, title, body, isPhone) {
  const key = "trades|" + num;
  const open = folds.has(key) ? folds.get(key) : !isPhone;
  return html`<details class="eco-fold eco-secfold" data-fold="${key}" id="trades-${num}"${open ? raw(" open") : ""}><summary><span class="eco-sectitle"><span class="idx">${num}</span>${title}</span></summary><div class="eco-secbody">${body}</div></details>`;
}

function tradesTab(p, ctx, get) {
  const fam = chosenFamily(p, ctx.query);
  const fams = p.families && p.families.length ? p.families : [p];
  const pick = fams.length > 1
    ? html`<div class="eco-chips" role="group" aria-label="Family">${fams.map((f) => chipLink(f.heading || f.family, ecoHref("trades", { family: String(f.family).toLowerCase() }), f === fam))}</div>`
    : "";
  return html`<div class="eco-head"><span class="eco-headline">${sentence(fam.line)}</span>${pick}<span class="eco-sub">${sentence(fam.guild_line)}</span><span class="eco-meta">${fam.coverage}</span></div>
${anchors()}${hundred(fam, ctx, get)}${sectionFold("02", "Who takes which branch", branchesBody(fam.goal), ctx.isPhone)}${sectionFold("03", "The order of crafters", ladderBody(fam.goal), ctx.isPhone)}${sectionFold("04", "What nobody holds", nobodyBody(fam), ctx.isPhone)}${sectionFold("05", "What each trade still needs", needsBody(fam), ctx.isPhone)}${sectionFold("06", "Rare recipes by dungeon", rareBody(fam), ctx.isPhone)}`;
}

// ---- skill levels -------------------------------------------------------------

function professionsTab(p) {
  const fams = p.families && p.families.length ? p.families : [p];
  const byTrade = new Map();
  fams.forEach((f) => (f.trades || []).forEach((t) => {
    const list = byTrade.get(t.name) || [];
    (t.holders || []).forEach((h) => list.push(Object.assign({ guild: f.family }, h)));
    byTrade.set(t.name, list);
  }));
  const cards = Array.from(byTrade, ([name, list]) => ({ name, list: list.sort((a, b) => b.value - a.value) }))
    .filter((c) => c.list.length).sort((a, b) => b.list.length - a.list.length || a.name.localeCompare(b.name));
  const row = (h) => html`<div class="eco-skill"><span>${member({ name: h.who })}</span>${bar((100 * h.value) / (h.max || 1), "accent")}<span class="num" title="${h.value + " of " + h.max}">${h.value}<span class="muted">/${h.max}</span></span></div>`;
  return html`<div class="eco-skills">${cards.map((c) => html`<div class="card"><div class="eco-line">${cardHead(cap(c.name), 2, "eco-trade")}<span class="eco-meta">${plural(c.list.length, "crafter")}</span></div>
${c.list.slice(0, 6).map(row)}${c.list.length > 6 ? fold("skill|" + c.name, plural(c.list.length - 6, "more crafter"), html`${c.list.slice(6).map(row)}`) : ""}</div>`)}</div>
<p class="eco-note">The bar is each crafter's skill against the cap of the training they hold.</p>`;
}

// ---- guild bank ---------------------------------------------------------------

// The bank page's own view state: which way the tab is drawn and the name
// filter, kept across the view's redraws like the folds above.
const bankUI = { mode: "grid", q: "" };

// The guild the reader last looked at, so the bank opens on it when the
// URL does not say. Guarded the way store.js guards: storage can refuse.
const BANK_GUILD_KEY = "overseer.bank-guild";
let bankGuildMem = "";
function savedBankGuild() {
  try { return (typeof window !== "undefined" && window.localStorage && window.localStorage.getItem(BANK_GUILD_KEY)) || bankGuildMem; } catch { return bankGuildMem; }
}
function saveBankGuild(g) {
  bankGuildMem = g;
  try { if (typeof window !== "undefined" && window.localStorage) window.localStorage.setItem(BANK_GUILD_KEY, g); } catch { /* storage refused */ }
}

const SMALL_WORD = new Set(["of", "the", "a", "an"]);

// The two letters an icon-less stack shows. The server's letters are the
// first two words' initials, so every Libram reads "LO"; where distinct
// items in one tab share a mark, the mark is rebuilt from the item's own
// first and last full words (Libram of Rumination -> LR).
export function bankMarks(cells) {
  const entries = new Map();
  cells.forEach((c) => {
    if (!entries.has(c.letters)) entries.set(c.letters, new Set());
    entries.get(c.letters).add(c.entry);
  });
  const marks = new Map();
  cells.forEach((c) => {
    if (marks.has(c.entry)) return;
    let mark = c.letters;
    if (entries.get(c.letters).size > 1) {
      const words = String(c.name || "").split(/\s+/).filter((w) => /[a-z]/i.test(w) && !SMALL_WORD.has(w.toLowerCase()));
      if (words.length >= 2) mark = (words[0][0] + words[words.length - 1][0]).toUpperCase();
    }
    marks.set(c.entry, mark);
  });
  return marks;
}

// The list view's rows: one per distinct item, its stacks summed.
export function bankListRows(cells) {
  const byEntry = new Map();
  cells.forEach((c) => {
    if (!byEntry.has(c.entry)) byEntry.set(c.entry, { cell: c, count: 0 });
    byEntry.get(c.entry).count += c.count || 1;
  });
  return [...byEntry.values()];
}

function bankCell(c, mark) {
  return html`<span class="eco-cell" data-bank-cell>${item({ entry: c.entry, name: c.name, quality: c.quality, icon: c.icon, mark: mark || c.letters })}${c.count > 1 ? html`<span class="ct" aria-hidden="true">${c.count}</span>` : ""}</span>`;
}

// A tab's stacks under small headers by kind (cloth, herbs, recipes...),
// when the guild bank read says each stack's category; the slot order holds
// inside each. One block, as the game draws it, when it does not.
export function bankGroups(cells) {
  if (!cells.some((c) => c.category)) return [{ label: "", cells }];
  const groups = new Map();
  cells.forEach((c) => {
    const label = c.category || "Other";
    if (!groups.has(label)) groups.set(label, { label, rank: Number.isFinite(c.category_rank) ? c.category_rank : 99, cells: [] });
    groups.get(label).cells.push(c);
  });
  return Array.from(groups.values()).sort((a, b) => a.rank - b.rank);
}

// The tab's empty slots, drawn as the game draws them, capped: a wall of
// 98 blanks says nothing after the first row, so past seven the rest are
// one counted cell.
const EMPTY_DRAWN = 7;
function emptyCells(empties) {
  if (!empties) return "";
  const plain = empties <= EMPTY_DRAWN ? empties : EMPTY_DRAWN - 1;
  const cells = [];
  for (let i = 0; i < plain; i += 1) cells.push(html`<span class="eco-cell eco-empty" aria-hidden="true"></span>`);
  if (empties > EMPTY_DRAWN) cells.push(html`<span class="eco-cell eco-empty eco-more" aria-hidden="true">+${empties - plain} empty</span>`);
  return html`${cells}`;
}

function bankGrid(cells, marks, empties) {
  const tail = emptyCells(empties || 0);
  const groups = bankGroups(cells);
  if (groups.length < 2) return html`<div class="eco-grid">${cells.map((c) => bankCell(c, marks.get(c.entry)))}${tail}</div>`;
  return html`<div class="eco-cats">${groups.map((g) => html`<section class="eco-cat" aria-label="${g.label}"><h3 class="eco-cat-head"><span>${g.label}</span><span class="num">${g.cells.length}</span></h3><div class="eco-grid">${g.cells.map((c) => bankCell(c, marks.get(c.entry)))}</div></section>`)}${tail ? html`<div class="eco-grid">${tail}</div>` : ""}</div>`;
}

function bankList(cells, marks) {
  return html`<div class="eco-banklist">${bankListRows(cells).map((r) => html`<div class="eco-brow" data-bank-row>${item({ entry: r.cell.entry, name: r.cell.name, quality: r.cell.quality, icon: r.cell.icon, mark: marks.get(r.cell.entry) })}${r.cell.category ? html`<span class="eco-meta">${r.cell.category}</span>` : ""}<span class="num">${r.count}</span></div>`)}</div>`;
}

function selectBankRead(ctx, get) {
  const reads = familyKeys().map((n) => get(bankPath(n)));
  const readyReads = reads.filter((r) => r && r.data && r.data.guild);
  const onPage = !!ctx.params && ctx.params.tab === "bank";
  const wanted = (ctx.query.guild || (onPage ? savedBankGuild() : "") || "").toLowerCase();
  const chosen = readyReads.find((r) => r.data.guild.toLowerCase() === wanted) || readyReads[0] || null;
  return { reads, ready: readyReads, onPage, chosen };
}

// Also the Now tiles' Guild bank panel (now/panel.js). The panel host
// passes its own ctx (params.tab "guildbank"): it gets the grid as it
// always has, without the page's tools, and it neither reads nor writes
// the last-viewed guild.
export function bankTab(ctx, get) {
  const { reads, ready, onPage, chosen } = selectBankRead(ctx, get);
  if (!reads.length) return state("unmeasured", "Which families the realm has is not measured yet.");
  if (!ready.length) return pendingRead(reads[0], 3) || state("empty", "Neither family is in a guild.");
  const bank = chosen.data;
  const g = bank.guild.toLowerCase();
  if (onPage) saveBankGuild(g);
  const pick = html`<div class="eco-chips" role="group" aria-label="Guild">${ready.map((r) => chipLink(r.data.guild, ecoHref("bank", { guild: r.data.guild.toLowerCase() }), r.data === bank))}</div>`;
  const head = html`<div class="eco-line eco-vault"><span>${bank.guild} vault holds ${money(bank.money ? { total: Number(bank.money.gold || 0) * 10000 + Number(bank.money.silver || 0) * 100 + Number(bank.money.copper || 0) } : null)}</span></div>`;
  const tabs = (bank.tabs || []).filter(Boolean);
  if (!tabs.length) return html`${pick}${head}${state("empty", bank.note || "The guild has not bought a bank tab yet.")}`;
  const stacks = tabs.reduce((n, t) => n + (t.used || 0), 0);
  const stamp = chosen.at ? html`<div class="eco-meta">${bank.guild} vault | read ${since(fromClock(chosen.at))} | ${plural(stacks, "stack")} in ${plural(tabs.length, "tab")}</div>` : "";
  const at = tabs.find((t) => String(t.tab) === String(ctx.query.tab)) || tabs[0];
  const rail = html`<div class="eco-chips" role="group" aria-label="Bank tab">${tabs.map((t) => chipLink(t.name + " | " + t.used + "/" + t.total, ecoHref("bank", { guild: g, tab: t.tab }), t === at))}</div>`;
  const pctFull = Math.round((100 * (at.used || 0)) / (at.total || 1));
  const full = html`<div class="eco-full">${bar(pctFull, pctFull >= 85 ? "warn" : "accent")}<span class="eco-meta">${at.name} is ${pctFull} percent full</span></div>${at.holds ? html`<span class="eco-meta">${sentence(at.holds)}</span>` : ""}`;
  const rawCells = at.cells || [];
  const cells = rawCells.filter(Boolean);
  const empties = Math.max(0, (at.total || rawCells.length) - cells.length);
  const marks = bankMarks(cells);
  const tools = onPage && cells.length ? html`<div class="eco-bank-tools"><div class="seg" role="group" aria-label="Bank view"><button type="button" data-bank-mode="grid" aria-pressed="${bankUI.mode === "grid" ? "true" : "false"}">Grid</button><button type="button" data-bank-mode="list" aria-pressed="${bankUI.mode === "list" ? "true" : "false"}">List</button></div>${filterField({ id: "eco-bank-filter", label: "Filter items", value: bankUI.q, placeholder: "Filter by item name", icon: "ph ph-funnel", cls: "eco-bank-filter", attrs: { "data-bank-q": true } })}</div>` : "";
  const drawn = !cells.length
    ? state("empty", "This tab is empty.")
    : onPage
      ? html`<div data-bank-grid${bankUI.mode === "list" ? raw(" hidden") : ""}>${bankGrid(cells, marks, empties)}</div><div data-bank-list${bankUI.mode === "grid" ? raw(" hidden") : ""}>${bankList(cells, marks)}</div><p class="eco-note" data-bank-none hidden>No item in this tab matches the filter.</p>`
      : bankGrid(cells, marks, empties);
  return html`${pick}${head}${stamp}${rail}${full}
<div class="section eco-bank" data-bank>${sectionHead("", at.name, plural(cells.length, "stack") + (empties ? " | " + empties + " empty" : ""))}${tools}${drawn}</div>
<p class="eco-note">Read only. The bank changes in game.</p>`;
}

// ---- the view -----------------------------------------------------------------

export function readsFor(ctx) {
  const t = ctx.params.tab;
  if (t === "gold" || t === "auction") return [WEALTH];
  if (t === "bank") return familyKeys().map(bankPath);
  const q = ctx.query;
  if (t === "trades" && q.open && q.family) return [TRADES, skillPath(q.open, cap(q.family))];
  return [TRADES];
}

function body(ctx) {
  const t = ctx.params.tab;
  if (t === "bank") return bankTab(ctx, ctx.get);
  const main = ctx.get(readsFor(ctx)[0]);
  const wait = pendingRead(main, 4);
  if (wait) return wait;
  if (t === "gold") return goldTab(main.data);
  if (t === "auction") return auctionTab(main.data.auctions || {});
  if (t === "trades") return tradesTab(main.data, ctx, ctx.get);
  return professionsTab(main.data);
}

function warnText(text) {
  return html`<span class="eco-summary-warn">${text}</span>`;
}

function goldSummary(read) {
  const st = readState(read);
  if (st === "loading") return { summary: "Reading purses and bags.", tone: "" };
  if (st !== "ready") return { summary: html`Bag room is ${notMeasured()}.`, tone: "bad" };
  const f = read.data && read.data.family && read.data.family.finding;
  if (!f || (!f.lead && !f.detail)) return { summary: html`Bag room is ${notMeasured()}.`, tone: "" };
  const lead = f.lead ? sentence(f.lead) : "";
  const detail = f.detail ? sentence(f.detail) : "";
  const warn = f.tone === "alarm" || f.tone === "caution";
  const tone = f.tone === "alarm" ? "bad" : f.tone === "caution" ? "warn" : "ok";
  if (lead && detail) return { summary: html`${warn ? warnText(lead) : lead} ${detail}`, tone };
  const only = lead || detail;
  return { summary: warn ? warnText(only) : only, tone };
}

function auctionSummary(read) {
  const st = readState(read);
  if (st === "loading") return { summary: "Reading auction listings.", tone: "" };
  const a = st === "ready" && read.data && read.data.auctions;
  if (!a || !Array.isArray(a.listings)) {
    return { summary: html`Auction listings are ${notMeasured()}.`, tone: st === "ready" ? "" : "bad" };
  }
  const rows = a.listings;
  if (!rows.length) {
    return {
      summary: a.any
        ? "Nothing listed by the family right now."
        : sentence((a.empty && a.empty.lead) || "No active family listings."),
      tone: "",
    };
  }
  const withBid = rows.filter((r) => r && r.has_bid).length;
  const bidClause = withBid ? ", " + (withBid === 1 ? "1 with a bid" : withBid + " with bids") : "";
  const head = plural(rows.length, "active family listing") + bidClause + ".";
  const nowSec = Date.now() / 1000;
  const expiring = rows
    .map((r) => (r && isNum(r.expires_at) ? Number(r.expires_at) - nowSec : null))
    .filter((secs) => secs !== null && secs > 0 && secs < 3600);
  if (!expiring.length) return { summary: head, tone: "ok" };
  const soon = expiring.length === 1
    ? "1 listing expires in " + duration(Math.min(...expiring)) + "."
    : plural(expiring.length, "listing") + " expire under 1h.";
  return { summary: html`${head} ${warnText(soon)}`, tone: "warn" };
}

function tradesSummary(read, query) {
  const st = readState(read);
  if (st === "loading") return { summary: "Reading family trades.", tone: "" };
  if (st !== "ready" || !read.data) return { summary: html`Family trades are ${notMeasured()}.`, tone: "bad" };
  const fam = chosenFamily(read.data, query || {});
  if (!fam) return { summary: html`Family trades are ${notMeasured()}.`, tone: "" };
  const famName = fam.heading || fam.family || "Selected family";
  const hasTrades = Array.isArray(fam.trades);
  const hasGaps = Array.isArray(fam.gaps);
  const profs = fam.goal && Array.isArray(fam.goal.professions) ? fam.goal.professions : null;
  if (!hasTrades && !hasGaps && !profs) return { summary: html`${famName}: trade status is ${notMeasured()}.`, tone: "" };
  if (hasTrades && !fam.trades.length && (!hasGaps || !fam.gaps.length)) {
    return {
      summary: fam.empty_note ? sentence(fam.empty_note) : "No trades recorded for " + famName + ".",
      tone: "",
    };
  }
  const gaps = hasGaps ? fam.gaps.length : null;
  let learnable = null;
  if (profs) {
    const measured = profs.filter((pr) => pr && pr.counts && isNum(pr.counts.learnable));
    if (measured.length || !profs.length) {
      learnable = measured.reduce((n, pr) => n + Number(pr.counts.learnable), 0);
    }
  }
  let missing = null;
  if (hasTrades) {
    const measured = fam.trades.filter((t) => t && isNum(t.missing_count));
    if (measured.length) missing = measured.reduce((n, t) => n + Number(t.missing_count), 0);
  }
  if (gaps === null && learnable === null && missing === null) {
    return { summary: html`${famName}: trade status is ${notMeasured()}.`, tone: "" };
  }
  const attention = [];
  if (gaps) attention.push(plural(gaps, "unheld trade"));
  if (learnable) attention.push(plural(learnable, "craft") + " ready to learn now");
  const tail = [];
  if (gaps === 0 && !attention.length) tail.push("all trades held");
  if (missing !== null) {
    tail.push(missing ? plural(missing, "missing recipe") : "all listed recipes known");
  }
  if (attention.length) {
    const warnPart = warnText(attention.join(", ") + ".");
    return {
      summary: tail.length ? html`${famName}: ${warnPart} ${sentence(tail.join(", "))}` : html`${famName}: ${warnPart}`,
      tone: "warn",
    };
  }
  return { summary: famName + ": " + tail.join(", ") + ".", tone: gaps === 0 ? "ok" : "" };
}

function professionsSummary(read) {
  const st = readState(read);
  if (st === "loading") return { summary: "Reading crafter skill levels.", tone: "" };
  if (st !== "ready" || !read.data) return { summary: html`Crafter skill levels are ${notMeasured()}.`, tone: "bad" };
  const fams = read.data.families && read.data.families.length ? read.data.families : [read.data];
  if (!fams.some((f) => f && Array.isArray(f.trades))) {
    return { summary: html`Crafter skill levels are ${notMeasured()}.`, tone: "" };
  }
  const byTrade = new Map();
  fams.forEach((f) => (f && Array.isArray(f.trades) ? f.trades : []).forEach((t) => {
    if (!t || !t.name) return;
    const list = byTrade.get(t.name) || [];
    (t.holders || []).forEach((h) => list.push(h));
    byTrade.set(t.name, list);
  }));
  if (!byTrade.size) return { summary: "No crafters recorded across guilds.", tone: "" };
  let active = 0;
  let heldTrades = 0;
  let unheldTrades = 0;
  let capped = 0;
  byTrade.forEach((list) => {
    if (!list.length) {
      unheldTrades += 1;
      return;
    }
    heldTrades += 1;
    active += list.length;
    list.forEach((h) => {
      if (h && isNum(h.value) && isNum(h.max) && Number(h.max) > 0 && Number(h.value) >= Number(h.max)) {
        capped += 1;
      }
    });
  });
  const attention = [];
  if (capped) attention.push(plural(capped, "crafter") + " capped at current training max");
  if (unheldTrades) attention.push(plural(unheldTrades, "unheld trade"));
  if (!active) {
    return attention.length
      ? { summary: html`No active crafters. ${warnText(sentence(attention.join(", ")))}`, tone: "warn" }
      : { summary: "No active crafters recorded.", tone: "" };
  }
  const head = plural(active, "active crafter") + " across " + plural(heldTrades, "trade") + ".";
  return attention.length
    ? { summary: html`${head} ${warnText(sentence(attention.join(", ")))}`, tone: "warn" }
    : { summary: head, tone: "ok" };
}

function bankSummary(ctx) {
  const { reads, ready, chosen } = selectBankRead(ctx, ctx.get);
  if (!reads.length) return { summary: html`Guild bank status is ${notMeasured()}.`, tone: "" };
  if (!ready.length) {
    if (reads.some((r) => readState(r) === "loading")) return { summary: "Reading guild bank.", tone: "" };
    if (reads.every((r) => { const s = readState(r); return s === "failed" || s === "refused"; })) {
      return { summary: html`Guild bank status is ${notMeasured()}.`, tone: "bad" };
    }
    return { summary: "Neither family is in a guild.", tone: "" };
  }
  const bank = chosen.data;
  if (!Array.isArray(bank.tabs)) return { summary: html`${bank.guild} vault status is ${notMeasured()}.`, tone: "" };
  const bankTabs = bank.tabs.filter(Boolean);
  if (!bankTabs.length) {
    return {
      summary: bank.note
        ? bank.guild + ": " + String(bank.note).trim().replace(/\.?$/, ".")
        : bank.guild + " has not bought a bank tab yet.",
      tone: "",
    };
  }
  const hasUsed = bankTabs.every((t) => isNum(t.used));
  if (!hasUsed) return { summary: html`${bank.guild} vault has ${plural(bankTabs.length, "tab")}; stack counts are ${notMeasured()}.`, tone: "" };
  const stacks = bankTabs.reduce((n, t) => n + Number(t.used), 0);
  const head = bank.guild + " vault: " + plural(stacks, "stack") + " across " + plural(bankTabs.length, "tab") + ".";
  const nearFull = bankTabs.filter((t) => isNum(t.total) && Number(t.total) > 0 && Math.round((100 * Number(t.used)) / Number(t.total)) >= ATTENTION_PCT);
  if (!nearFull.length) return { summary: head, tone: "ok" };
  if (nearFull.length === 1) {
    const fullTab = nearFull[0];
    const p = Math.round((100 * Number(fullTab.used)) / Number(fullTab.total));
    return { summary: html`${head} ${warnText(fullTab.name + " is " + p + "% full.")}`, tone: "warn" };
  }
  return { summary: html`${head} ${warnText(plural(nearFull.length, "tab") + " at or above " + ATTENTION_PCT + "% full.")}`, tone: "warn" };
}

function summary(ctx) {
  const t = ctx.params.tab;
  if (t === "gold") return goldSummary(ctx.get(WEALTH));
  if (t === "auction") return auctionSummary(ctx.get(WEALTH));
  if (t === "trades") return tradesSummary(ctx.get(TRADES), ctx.query);
  if (t === "professions") return professionsSummary(ctx.get(TRADES));
  if (t === "bank") return bankSummary(ctx);
  return { summary: html`Economy status is ${notMeasured()}.`, tone: "" };
}

export default {
  css: ["views/economy.css"],
  reads: readsFor,
  every: 60000,
  title: (ctx) => (TABS.find((x) => x[0] === ctx.params.tab) || TABS[0])[1],
  render(ctx) {
    const row = tabs("Economy views", TABS.map(([k, label]) => ({ label, href: ecoHref(k), current: k === ctx.params.tab })));
    return html`${pageHead({ title: "Economy", ...summary(ctx) })}${row}<div class="eco">${body(ctx)}</div>`;
  },
  after(main) {
    main.querySelectorAll("details[data-fold]").forEach((d) => {
      d.addEventListener("toggle", () => folds.set(d.getAttribute("data-fold"), d.open));
    });
    main.querySelectorAll("[data-jump]").forEach((b) => {
      b.addEventListener("click", () => {
        const t = main.querySelector("#" + b.getAttribute("data-jump"));
        if (!t) return;
        if (t.tagName === "DETAILS" && !t.open) {
          t.open = true;
          folds.set(t.getAttribute("data-fold"), true);
        }
        jumpToTarget(t);
      });
    });
    const box = main.querySelector("[data-bank]");
    if (!box) return;
    // The filter works on what is already drawn: it hides cells and rows
    // in place, so typing never loses the input to a redraw.
    const applyBank = (announce) => {
      const query = bankUI.q.trim().toLowerCase();
      let hits = 0;
      box.querySelectorAll("[data-bank-cell], [data-bank-row]").forEach((el) => {
        const anchor = el.querySelector("[data-name]");
        const hit = !query || (anchor && (anchor.getAttribute("data-name") || "").toLowerCase().includes(query));
        el.classList.toggle("eco-hide", !hit);
        if (hit) hits += 1;
      });
      box.querySelectorAll(".eco-empty").forEach((el) => el.classList.toggle("eco-hide", !!query));
      const none = box.querySelector("[data-bank-none]");
      if (none) none.hidden = !(query && hits === 0);
      const grid = box.querySelector("[data-bank-grid]");
      const list = box.querySelector("[data-bank-list]");
      if (grid) grid.hidden = bankUI.mode !== "grid";
      if (list) list.hidden = bankUI.mode !== "list";
      box.querySelectorAll("[data-bank-mode]").forEach((b) => b.setAttribute("aria-pressed", String(b.getAttribute("data-bank-mode") === bankUI.mode)));
      if (announce) {
        const activeSel = bankUI.mode === "list" ? "[data-bank-row]" : "[data-bank-cell]";
        const activeEls = Array.from(box.querySelectorAll(activeSel));
        const activeHits = activeEls.filter((el) => !el.classList.contains("eco-hide")).length;
        announceStatus(
          query
            ? (activeHits ? "Showing " + plural(activeHits, "matching item") + " of " + activeEls.length : 'No bank items match "' + bankUI.q.trim() + '"')
            : "Showing all " + plural(activeEls.length, "bank item"),
        );
      }
    };
    box.querySelectorAll("[data-bank-mode]").forEach((b) => b.addEventListener("click", () => { bankUI.mode = b.getAttribute("data-bank-mode"); applyBank(false); }));
    const input = box.querySelector("[data-bank-q]");
    if (input) input.addEventListener("input", () => { bankUI.q = input.value; applyBank(true); });
    applyBank(false);
  },
};
