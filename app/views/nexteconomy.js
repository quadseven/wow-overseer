// The Economy preview: v3 reads only, beside the current Economy page.
//
// Totals are one screen and one read. A guild bank is a lazy second screen
// with its own one capped read, so opening totals never pays for a bank.
// The server decides every total; a null says not measured, never zero,
// and completed auction sales stay not measured because the core does not
// record them. The shared read cache owns visible-only polling, saved
// copies and last-good answers.

import { html, gold, notMeasured, pageHead, pendingRead, readState, state } from "../ui.js";
import { build } from "../router.js";

const present = (v) => v !== null && v !== undefined && v !== "";
const rows = (v) => (Array.isArray(v) ? v.filter((r) => r && typeof r === "object") : null);
const num = (v) => (present(v) ? String(v) : notMeasured());
const money = (v) => (present(v) && gold(v) !== null ? gold(v) : notMeasured());

function filters(query) {
  const q = query || {};
  const text = String(q.q || "").slice(0, 64);
  const cursor = /^[A-Za-z0-9_-]{1,200}$/.test(String(q.cursor || "")) ? String(q.cursor) : "";
  return { text, cursor };
}

function bankPath(ctx) {
  const f = filters(ctx.query);
  let path = "/api/v3/guildbank?guild=" + encodeURIComponent(ctx.params.guild) + "&limit=50";
  if (f.text) path += "&q=" + encodeURIComponent(f.text);
  if (f.cursor) path += "&cursor=" + encodeURIComponent(f.cursor);
  return path;
}

const readsFor = (ctx) => (ctx.params && ctx.params.guild ? [bankPath(ctx)] : ["/api/v3/economy"]);

function trades(section) {
  if (!section || typeof section !== "object") return html`<p class="ne-note">Trades ${notMeasured()}.</p>`;
  const list = rows(section.professions);
  return html`<p>${num(section.trades_held)} trades held; ${num(section.holdings)} holdings.</p>
    ${list ? (list.length ? html`<ul class="ne-items">${list.map((r) => html`<li><strong>${r.name || "Unnamed trade"}</strong> <span class="ne-meta">${num(r.holders)} holders; best ${num(r.best_skill)}; ${num(r.capped_holders)} capped</span></li>`)}</ul>` : html`<p class="ne-note">No trades in this read.</p>`) : html`<p class="ne-note">Professions ${notMeasured()}.</p>`}`;
}

function auctions(section) {
  if (!section || typeof section !== "object") return html`<p class="ne-note">Auctions ${notMeasured()}.</p>`;
  return html`<p>${num(section.live_listings)} live listings; ${num(section.listings_with_bid)} with a bid; ${num(section.live_bids)} live bids; completed sales ${present(section.completed_sales) ? section.completed_sales : notMeasured()}.</p>`;
}

function guildCard(g) {
  const name = g.name || "Unnamed guild";
  const bank = g.bank && typeof g.bank === "object" ? g.bank : null;
  return html`<article class="ne-card">
    <h3>${name}</h3>
    <p>${num(g.members)} members; purse ${money(g.purse_copper)}; bank money ${money(g.bank_money_copper)}.</p>
    ${bank ? html`<p>${num(bank.tabs)} bank tabs; ${num(bank.stacks)} stacks.</p>` : html`<p class="ne-note">Bank totals ${notMeasured()}.</p>`}
    ${auctions(g.auctions)}
    ${trades(g.trades)}
    ${g.name ? html`<p><a class="ne-link" href="${"#/next/economy/" + encodeURIComponent(String(g.name).toLowerCase())}">Search the ${name} bank</a></p>` : ""}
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
  return html`<div class="ne-grid">${guilds.map(guildCard)}</div>
    ${basis.length ? html`<p class="ne-meta">${basis.join("; ")}.</p>` : ""}`;
}

function itemRow(r) {
  const quality = present(r.quality) && r.quality_name
    ? r.quality_name
    : html`quality ${notMeasured()}`;
  return html`<li class="ne-row"><strong>${r.name || "Unnamed item"}</strong>
    <p class="ne-meta">${num(r.count)} in the stack; ${quality}; ${r.tab_name || "tab not measured"}; slot ${num(r.slot)}${r.category ? "; " + r.category : ""}</p></li>`;
}

function bankBody(ctx, data) {
  const f = filters(ctx.query);
  const guild = ctx.params.guild;
  const items = rows(data.items);
  const tabs = rows(data.tabs);
  const count = data.truncated
    ? html`<p class="ne-note">${num(data.matched_in_read)} matched, ${num(data.items_in_read)} in this read; items beyond the read cap are ${notMeasured()}, so there is no bank total here.</p>`
    : html`<p class="ne-meta">${num(data.matched_in_read)} matched; ${present(data.item_total) ? data.item_total + " items in the bank" : html`bank total ${notMeasured()}`}.</p>`;
  const list = !items
    ? html`<p class="ne-note">Bank items ${notMeasured()}.</p>`
    : items.length
      ? html`<ul class="ne-items">${items.map(itemRow)}</ul>`
      : state("empty", f.text ? "No items match" : "No items in this read",
          f.text ? "The bank read answered and no item name fits the search." : "The bank read answered and named none.");
  return html`<p><a class="ne-link" href="#/next/economy">All guild totals</a></p>
    <h2>${data.guild || guild} bank</h2>
    <div class="ne-controls">
      <label><span class="sr-only">Search the bank by item name</span><input class="input" id="ne-search" type="search" maxlength="64" placeholder="Search item name" value="${f.text}" aria-label="Search the bank by item name" autocomplete="off"></label>
      <button type="button" class="btn" id="ne-go">Search</button>
      ${f.text ? html`<a class="ne-link" href="${build(["next", "economy", guild], {})}">Clear</a>` : ""}
    </div>
    ${tabs && tabs.length ? html`<p class="ne-meta">${tabs.map((t) => (t.name || "Tab") + " " + (present(t.used_in_read) ? t.used_in_read : "not measured") + " of " + (present(t.total) ? t.total : "not measured")).join("; ")}.</p>` : ""}
    ${items ? count : ""}
    ${list}
    ${data.next_cursor ? html`<p><a class="ne-link" href="${build(["next", "economy", guild], { q: f.text, cursor: data.next_cursor })}">Next page</a></p>` : ""}`;
}

function summaryFor(ctx, wait, payload, bankScreen) {
  if (wait) return bankScreen ? "Loading guild bank..." : "Loading server economy totals...";
  if (!payload) return bankScreen ? html`Guild bank ${notMeasured()}.` : html`Server totals ${notMeasured()}.`;
  const data = payload.data;
  if (bankScreen) {
    const label = data.guild || ctx.params.guild;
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
    const head = pageHead("Economy preview", summaryFor(ctx, wait, payload, bankScreen));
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
