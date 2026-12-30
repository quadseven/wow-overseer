// The Economy preview: v3 reads only, beside the current Economy page.
//
// Totals are one screen and one read. A guild bank is a lazy second screen
// with its own one capped read, so opening totals never pays for a bank: one
// tab at a time, drawn as its slots, or a search over every tab.
// The server decides every total; a null says not measured, never zero,
// and completed auction sales stay not measured because the core does not
// record them. The shared read cache owns visible-only polling, saved
// copies and last-good answers.

import { html, gold, iconUrl, item, kpi, notMeasured, pageHead, pendingRead, plural, readState, state, tabs, wowheadItemUrl } from "../ui.js";
import { build } from "../router.js";

const present = (v) => v !== null && v !== undefined && v !== "";
const rows = (v) => (Array.isArray(v) ? v.filter((r) => r && typeof r === "object") : null);
const num = (v) => (present(v) ? String(v) : notMeasured());
const money = (v) => (present(v) && gold(v) !== null ? gold(v) : notMeasured());

function filters(query) {
  const q = query || {};
  const text = String(q.q || "").slice(0, 64);
  const cursor = /^[A-Za-z0-9_-]{1,200}$/.test(String(q.cursor || "")) ? String(q.cursor) : "";
  const tab = /^[0-9]$/.test(String(q.tab || "")) ? Number(q.tab) : 0;
  return { text, cursor, tab };
}

function bankPath(ctx) {
  const f = filters(ctx.query);
  let path = "/api/v3/guildbank?guild=" + encodeURIComponent(ctx.params.guild);
  // One tab's 98 slots fit one page; a search runs over every tab.
  path += f.text ? "&limit=50&q=" + encodeURIComponent(f.text) : "&tab=" + f.tab + "&limit=100";
  if (f.cursor) path += "&cursor=" + encodeURIComponent(f.cursor);
  return path;
}

const readsFor = (ctx) => (ctx.params && ctx.params.guild ? [bankPath(ctx)] : ["/api/v3/economy"]);

// A share of a whole as a bar, with its words beside it for every reader.
function bar(part, whole) {
  const known = Number.isFinite(Number(part)) && present(part) && Number(whole) > 0;
  const pct = known ? Math.max(0, Math.min(100, Math.round((Number(part) / Number(whole)) * 100))) : 0;
  return html`<span class="ne-bar" aria-hidden="true">${known ? html`<span style="width:${pct}%"></span>` : ""}</span>`;
}

function panelHead(title, aside) {
  return html`<div class="ne-head"><h3>${title}</h3>${aside ? html`<span class="ne-num">${aside}</span>` : ""}</div>`;
}

function trades(section, cap) {
  if (!section || typeof section !== "object") return html`<p class="ne-note">Trades ${notMeasured()}.</p>`;
  const list = rows(section.professions);
  if (!list) return html`<p class="ne-note">Professions ${notMeasured()}.</p>`;
  if (!list.length) return html`<p class="ne-note">No trades in this read.</p>`;
  return html`<ul class="ne-skills" aria-label="Best skill in each profession">${[...list].sort((a, b) => (Number(b.best_skill) || 0) - (Number(a.best_skill) || 0)).map((r) => html`<li>
    <span class="ne-skill">${r.name || "Unnamed trade"} <span class="ne-meta">${present(r.holders) ? plural(r.holders, "member") : notMeasured()}</span></span>
    ${bar(r.best_skill, cap)}
    <span class="ne-num">${num(r.best_skill)}${present(cap) ? html`<span class="ne-meta"> / ${cap}</span>` : ""}</span></li>`)}</ul>`;
}

function auctions(section) {
  if (!section || typeof section !== "object") return "";
  return html`<p class="ne-note">Auctions: ${num(section.listings_with_bid)} with a bid; ${num(section.live_bids)} live bids; completed sales ${present(section.completed_sales) ? section.completed_sales : notMeasured()}.</p>`;
}

function guildCard(g, cap) {
  const name = g.name || "Unnamed guild";
  const bank = g.bank && typeof g.bank === "object" ? g.bank : {};
  const listings = g.auctions && typeof g.auctions === "object" ? g.auctions.live_listings : null;
  return html`<article class="ne-panel">
    ${panelHead(name, html`${num(g.members)} members`)}
    <div class="ne-kpis">
      ${kpi("Members' gold", money(g.purse_copper))}
      ${kpi("Bank gold", money(g.bank_money_copper))}
      ${kpi(html`Bank stacks in ${present(bank.tabs) ? plural(bank.tabs, "tab") : notMeasured()}`, num(bank.stacks))}
      ${kpi("Live auctions", num(listings))}
    </div>
    ${trades(g.trades, cap)}
    ${auctions(g.auctions)}
    ${g.name ? html`<a class="btn btn-primary ne-open" href="${"#/next/economy/" + encodeURIComponent(String(g.name).toLowerCase())}">Open the ${name} bank</a>` : ""}
  </article>`;
}

function notices(read, payload, what) {
  const out = [];
  if (read.saved) {
    out.push(html`<p class="ne-notice"><strong>Saved copy.</strong> This ${what} is stale until the world answers again.</p>`);
  } else if (read.error) {
    out.push(html`<p class="ne-notice"><strong>Latest read failed.</strong> Showing the last ${what} that answered.</p>`);
  }
  if (payload.partial) {
    const down = Object.entries(payload.sources || {})
      .filter(([, s]) => ["failed", "partial"].includes((s || {}).state))
      .map(([name]) => name);
    out.push(html`<p class="ne-notice"><strong>Some data is missing.</strong> ${down.length ? "Did not fully answer: " + down.join(", ") + "." : ""}</p>`);
  }
  return out;
}

function answer(read) {
  const payload = read && read.data;
  return readState(read) !== "refused" && payload && typeof payload === "object" &&
    payload.data && typeof payload.data === "object" ? payload : null;
}

function refused(what) {
  return state("error", "The preview did not answer",
    html`The latest read carried no ${what}. Nothing is drawn as zero. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`);
}

function totalsBody(data) {
  const guilds = rows(data.guilds);
  if (!guilds) return html`<p class="ne-note">Guild totals ${notMeasured()}.</p>`;
  if (!guilds.length) return state("empty", "No guilds in this read", "The economy read answered and named none.");
  const basis = data.basis && typeof data.basis === "object" ? Object.values(data.basis).filter(Boolean) : [];
  return html`<div class="ne-grid">${guilds.map((g) => guildCard(g, data.skill_cap))}</div>
    ${basis.length ? html`<p class="ne-meta">${basis.join("; ")}.</p>` : ""}`;
}

const known = (r) => present(r.quality) && r.quality_name;
const qualityWord = (r) => (known(r) ? r.quality_name : html`quality ${notMeasured()}`);
const ring = (r) => (known(r) ? "q" + Number(r.quality) : "ne-noq");

// A tab as the game draws it. The same items follow as words and links, so
// the picture stays out of the reading order.
function slotGrid(items, total) {
  const held = new Map(items.map((r) => [Number(r.slot), r]));
  const cells = Array.from({ length: Math.max(0, Math.min(200, Number(total) || 0)) }, (_, i) => {
    const r = held.get(i);
    if (!r) return html`<span class="ne-slot ne-free"></span>`;
    const name = r.name || "Unnamed item";
    return html`<a class="ne-slot ${ring(r)}" tabindex="-1" href="${wowheadItemUrl(r.entry)}" target="_blank" rel="noopener" data-item="${Number(r.entry || 0)}" data-name="${name}">${r.icon
      ? html`<img src="${iconUrl(r.icon)}" alt="" loading="lazy" decoding="async">`
      : html`<span class="ne-letter">${String(name).slice(0, 1)}</span>`}${Number(r.count) > 1 ? html`<span class="ne-count">${r.count}</span>` : ""}</a>`;
  });
  return html`<div class="ne-slots" aria-hidden="true">${cells}</div>`;
}

// One line for each kind of item: its stacks are added up, and one stack
// without a count leaves the sum not measured.
function groups(items) {
  const byKind = new Map();
  items.forEach((r) => {
    const kind = r.category || "";
    const lines = byKind.get(kind) || new Map();
    const line = lines.get(r.entry) || { row: r, count: 0 };
    line.count = present(r.count) && line.count !== null ? line.count + Number(r.count) : null;
    byKind.set(kind, lines.set(r.entry, line));
  });
  return [...byKind].sort(([a], [b]) => a.localeCompare(b)).map(([kind, lines]) => html`<div class="ne-group">
    <h4>${kind || html`Kind ${notMeasured()}`}</h4>
    <ul class="ne-items">${[...lines.values()]
    .sort((a, b) => (Number(b.row.quality) || 0) - (Number(a.row.quality) || 0) || String(a.row.name).localeCompare(String(b.row.name)))
    .map((l) => html`<li class="ne-row ${ring(l.row)}">${item(l.row)}<span class="ne-meta">${qualityWord(l.row)}</span><span class="ne-num">x${l.count === null ? notMeasured() : l.count}</span></li>`)}</ul></div>`);
}

function foundRow(r) {
  return html`<li class="ne-row ${ring(r)}">${item(r)}<span class="ne-meta">${qualityWord(r)}; ${r.tab_name || "tab not measured"}, slot ${present(r.slot) ? Number(r.slot) + 1 : notMeasured()}</span><span class="ne-num">x${num(r.count)}</span></li>`;
}

function tabName(t) { return t.name || "Tab " + (Number(t.tab) + 1); }

function bankSummary(data, list) {
  const total = present(data.item_total) ? data.item_total + " stacks" : html`total ${notMeasured()}`;
  return html`<section class="ne-panel ne-side">${panelHead("Bank summary", total)}
    ${list ? html`<ul class="ne-skills" aria-label="Slots used in each tab">${list.map((t) => html`<li>
      <span class="ne-skill">${tabName(t)}</span>${bar(t.used_in_read, t.total)}
      <span class="ne-num">${num(t.used_in_read)}<span class="ne-meta"> / ${num(t.total)}</span></span></li>`)}</ul>` : html`<p class="ne-note">Bank tabs ${notMeasured()}.</p>`}
  </section>`;
}

function tabScreen(data, list, items, at) {
  const t = (list || []).find((x) => Number(x.tab) === at);
  if (!t) return html`<section class="ne-panel">${panelHead("Bank tab")}${list ? state("empty", "No such tab", "The bank read answered and has no tab here.") : html`<p class="ne-note">Bank tabs ${notMeasured()}.</p>`}</section>`;
  const free = !data.truncated && present(t.total) && present(t.used_in_read) ? Number(t.total) - Number(t.used_in_read) : null;
  const used = html`${num(t.used_in_read)} of ${num(t.total)} slots used${free === null ? "" : ", " + free + " free"}`;
  return html`<section class="ne-panel">${panelHead(tabName(t), used)}
      ${t.holds ? html`<p class="ne-note">For ${t.holds}.</p>` : ""}
      ${data.truncated ? "" : slotGrid(items, t.total)}
      ${items.length ? "" : state("empty", "No items in this tab", "The bank read answered and named none here.")}</section>
    ${items.length ? html`<section class="ne-panel">${panelHead("What is stored here", plural(items.length, "stack"))}<div class="ne-groups">${groups(items)}</div></section>` : ""}`;
}

function searchScreen(data, items) {
  return html`<section class="ne-panel">${panelHead("Search in every tab", html`${num(data.matched_in_read)} matched`)}
    ${items.length ? html`<ul class="ne-items">${items.map(foundRow)}</ul>` : state("empty", "No items match", "The bank read answered and no item name fits the search.")}</section>`;
}

function bankBody(ctx, data) {
  const f = filters(ctx.query);
  const guild = ctx.params.guild;
  const items = rows(data.items);
  const list = rows(data.tabs);
  const here = f.text ? {} : { tab: f.tab };
  return html`${list && list.length ? tabs("Bank tabs", list.map((t) => ({
      label: tabName(t), current: !f.text && Number(t.tab) === f.tab,
      href: build(["next", "economy", guild], { tab: t.tab }) }))) : ""}
    <div class="ne-controls">
      <label><span class="sr-only">Search the bank by item name</span><input class="input" id="ne-search" type="search" maxlength="64" placeholder="Search every tab" value="${f.text}" aria-label="Search the bank by item name" autocomplete="off"></label>
      <button type="button" class="btn" id="ne-go">Search</button>
      ${f.text ? html`<a class="ne-link" href="${build(["next", "economy", guild], {})}">Clear</a>` : ""}
    </div>
    ${data.truncated ? html`<p class="ne-notice">${num(data.matched_in_read)} matched, ${num(data.items_in_read)} in this read; items beyond the read cap are ${notMeasured()}, so there is no bank total here.</p>` : ""}
    <div class="ne-cols"><div class="ne-main">
      ${!items ? html`<p class="ne-note">Bank items ${notMeasured()}.</p>` : f.text ? searchScreen(data, items) : tabScreen(data, list, items, f.tab)}
      ${data.next_cursor ? html`<p><a class="ne-link" href="${build(["next", "economy", guild], { ...here, q: f.text, cursor: data.next_cursor })}">Next page</a></p>` : ""}
    </div>${bankSummary(data, list)}</div>`;
}

function summaryFor(ctx, wait, payload, bankScreen) {
  if (wait) return bankScreen ? "Loading guild bank..." : "Loading server economy totals...";
  if (!payload) return bankScreen ? html`Guild bank ${notMeasured()}.` : html`Server totals ${notMeasured()}.`;
  const data = payload.data;
  if (bankScreen) {
    const label = data.guild || ctx.params.guild;
    const f = filters(ctx.query);
    if (!f.text && present(data.item_total)) return `${label} bank: ${data.item_total} stacks in all tabs.`;
    return present(data.matched_in_read)
      ? `${label} bank: ${data.matched_in_read} matched in this read.`
      : html`${label} bank ${notMeasured()}.`;
  }
  const guilds = rows(data.guilds);
  if (!guilds) return html`Guild totals ${notMeasured()}.`;
  return `${guilds.length} ${guilds.length === 1 ? "guild" : "guilds"} in this read, beside the current Economy page.`;
}

export default {
  css: ["views/nexteconomy.css"],
  reads: readsFor,
  every: 30000,
  title: () => "Economy preview",
  render(ctx) {
    const read = ctx.get(readsFor(ctx)[0]);
    const wait = pendingRead(read, 3);
    const payload = wait ? null : answer(read);
    const bankScreen = !!(ctx.params && ctx.params.guild);
    const summary = summaryFor(ctx, wait, payload, bankScreen);
    const guild = bankScreen ? (payload && payload.data.guild) || ctx.params.guild : "";
    const head = bankScreen
      ? pageHead({ title: guild + " bank", summary, back: { href: "#/next/economy", label: "All guild totals" } })
      : pageHead("Economy preview", summary);
    if (wait) return html`<div class="nexteconomy">${head}${wait}</div>`;
    if (!payload) return html`<div class="nexteconomy">${head}${refused(bankScreen ? "bank" : "totals")}</div>`;
    return bankScreen
      ? html`<div class="nexteconomy">${head}${notices(read, payload, "bank")}${bankBody(ctx, payload.data)}</div>`
      : html`<div class="nexteconomy">${head}${notices(read, payload, "totals")}${totalsBody(payload.data)}</div>`;
  },
  after(main, ctx) {
    const input = main.querySelector("#ne-search");
    const go = main.querySelector("#ne-go");
    if (!input || !go || !ctx.params || !ctx.params.guild) return;
    const search = () => {
      location.hash = build(["next", "economy", ctx.params.guild],
        { q: String(input.value || "").trim().slice(0, 64) });
    };
    go.addEventListener("click", search);
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") search(); });
  },
};
