// The Chat preview: one capped raw scan of a closed chat scope at a time,
// beside the current chronicle (#4126).
//
// Lines come from GET /api/v3/chat with recorded line id identity and a raw
// line cursor. The scope is one of the seam's own closed channels (party,
// raid, say, guild) and the guild or family that channel belongs to; no
// channel is widened and the server validates every parameter. Loaded pages
// stay in view state across 30 s refreshes, with newer lines merged on top by
// id. Load more calls u(path) and follows next_cursor verbatim, stopping when
// it is null; a page that answers after the channel or scope changed is
// dropped, never drawn over the new scope. Null lines say not measured (never an empty channel); the raw
// scanned and addon dropped counts are shown so a truncated window is honest.

import { ago, html, notMeasured, pageHead, pendingRead, raw, readState, state } from "../ui.js";
import { u } from "../api.js";
import { build } from "../router.js";
import { familyKeys, firstFamily, firstGuild, guildName, guildSlugs, isFamily, isGuild } from "../families.js";

const PAGE_LIMIT = 50;
const HOURS = 24;
// Mirrors apiv2/chat.py CHANNELS and FAMILY_CHANNELS exactly: no channel is
// widened here, and the v3 read refuses any channel outside this set.
const CHANNELS = ["party", "raid", "say", "guild"];
const FAMILY_CHANNELS = ["party", "raid", "say"];
const CURSOR_RE = /^[A-Za-z0-9_-]{1,512}$/;

const present = (v) => v !== null && v !== undefined && v !== "";
const lineList = (v) => (Array.isArray(v) ? v.filter((r) => r && typeof r === "object") : null);

let pagerState = { baseKey: "", held: [], extras: [], nextCursor: undefined };

export function resetPager() {
  pagerState = { baseKey: "", held: [], extras: [], nextCursor: undefined };
}

function syncPager(list) {
  if (!list) return null;
  if (!pagerState.extras.length) {
    pagerState.held = list.slice();
    return pagerState.held;
  }
  if (!pagerState.held.length) {
    pagerState.held = list.slice();
    return mergeLines(pagerState.held, pagerState.extras);
  }
  const heldKeys = new Set(pagerState.held.map(lineKey).filter(Boolean));
  const sharesKey = list.some((row) => heldKeys.has(lineKey(row)));
  if (!sharesKey) {
    pagerState.held = list.slice();
    pagerState.extras = [];
    pagerState.nextCursor = undefined;
    return pagerState.held;
  }
  pagerState.held = mergeLines(list, pagerState.held);
  return mergeLines(pagerState.held, pagerState.extras);
}

export function lineKey(line) {
  if (!line || typeof line !== "object") return "";
  const id = Number(line.id);
  return Number.isInteger(id) && id >= 1 ? String(id) : "";
}

export function mergeLines(existing, incoming) {
  const seen = new Set();
  const out = [];
  for (const list of [existing || [], incoming || []]) {
    for (const row of list) {
      const key = lineKey(row);
      if (!key || seen.has(key)) continue;
      seen.add(key);
      out.push(row);
    }
  }
  return out;
}

function cleanCursor(cursor) {
  const s = String(cursor || "");
  return CURSOR_RE.test(s) ? s : "";
}

function scopeOf(query) {
  const q = query || {};
  const askedChannel = String(q.channel || "").toLowerCase();
  const channel = CHANNELS.includes(askedChannel) ? askedChannel : "guild";
  const kind = FAMILY_CHANNELS.includes(channel) ? "family" : "guild";
  const asked = String(q[kind] || "").toLowerCase();
  const valid = kind === "family" ? isFamily(asked) : isGuild(asked);
  const fallback = kind === "family" ? firstFamily() : firstGuild();
  const name = asked && valid ? asked : fallback;
  return { channel, kind, name };
}

function scopePath(ctx) {
  const s = scopeOf(ctx && ctx.query);
  if (!s.name) return "";
  return "/api/v3/chat?channel=" + encodeURIComponent(s.channel) +
    "&" + s.kind + "=" + encodeURIComponent(s.name) +
    "&limit=" + PAGE_LIMIT + "&hours=" + HOURS;
}

function chatPath(ctx) {
  const base = scopePath(ctx);
  if (!base) return "";
  const c = cleanCursor(ctx && ctx.query && ctx.query.cursor);
  return c ? base + "&cursor=" + encodeURIComponent(c) : base;
}

const readsFor = (ctx) => {
  const p = chatPath(ctx);
  return p ? [p] : [];
};

function ageFrom(atMs, nowMs) {
  if (typeof atMs !== "number" || !Number.isFinite(atMs) || atMs <= 0) return "";
  return ago(Math.max(0, Math.floor((nowMs - atMs) / 1000)));
}

export function parseUtcMs(rawText) {
  if (typeof rawText !== "string" || !rawText) return NaN;
  const iso = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}$/.test(rawText)
    ? rawText.replace(" ", "T") + "Z"
    : rawText;
  return Date.parse(iso);
}

function formatWhen(rawText, nowMs) {
  if (!present(rawText)) return "";
  const text = String(rawText);
  const ms = parseUtcMs(text);
  const label = Number.isFinite(ms) ? ageFrom(ms, nowMs) : text;
  return html`<time datetime="${text}" title="${text}">${label}</time>`;
}

function notices(read, payload, nowMs) {
  const out = [];
  if (read.saved) {
    const age = ageFrom(read.at, nowMs);
    out.push(html`<p class="nch-notice"><strong>Saved copy${age ? " (" + age + ")" : ""}.</strong> Showing saved lines until the world answers again.</p>`);
  } else if (read.error) {
    const age = ageFrom(read.at, nowMs);
    out.push(html`<p class="nch-notice"><strong>Latest read failed${age ? " (" + age + ")" : ""}.</strong> Showing the last lines that answered.</p>`);
  }
  if (payload.partial) {
    out.push(html`<p class="nch-notice"><strong>Some data is missing.</strong> The scan did not fully answer.</p>`);
  }
  return out;
}

function scanLine(page) {
  const scanned = present(page.raw_scanned) ? page.raw_scanned : null;
  const dropped = present(page.addon_dropped) ? page.addon_dropped : null;
  if (scanned === null && dropped === null) return "";
  return html`<p class="nch-meta nch-scan">${scanned !== null ? scanned : notMeasured()} raw lines scanned, ${dropped !== null ? dropped : notMeasured()} addon lines dropped.</p>`;
}

function answer(read) {
  const payload = read && read.data;
  return readState(read) !== "refused" && payload && typeof payload === "object" &&
    payload.data && typeof payload.data === "object" ? payload : null;
}

function refused() {
  return state("error", "The preview did not answer",
    html`The latest chat scan carried no lines. Nothing is drawn as empty. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`);
}

function noScope() {
  return state("empty", "No guild or family yet",
    html`The realm has not said which guilds and families there are. Once it does, this preview reads one closed channel.`);
}

export function lineRow(line, nowMs) {
  const key = lineKey(line);
  const speaker = present(line.speaker) ? line.speaker : notMeasured();
  const text = present(line.text) ? line.text : notMeasured();
  const when = formatWhen(line.at, nowMs);
  const channel = present(line.channel) ? String(line.channel) : "";
  return html`<li class="nch-row" data-line-key="${key}">
    <span class="nch-who">${speaker}</span>
    <span class="nch-text">${text}</span>
    <span class="nch-meta">${channel}${when ? html`${channel ? " | " : ""}${when}` : ""}</span>
  </li>`;
}

function pagerMarkup(ctx, nextCursor) {
  const cursor = cleanCursor(nextCursor);
  if (!cursor) return "";
  const s = scopeOf(ctx && ctx.query);
  const q = { channel: s.channel, cursor };
  q[s.kind] = s.name;
  return html`<div class="nch-controls" id="nch-pager">
    <button type="button" class="btn nch-more" id="nch-more" data-cursor="${cursor}">Load more</button>
    <a class="nch-link" href="${build(["next", "chat"], q)}">Next page link</a>
  </div>`;
}

function scopeSelector(ctx, s) {
  const channelChips = CHANNELS.map((ch) => {
    const on = ch === s.channel;
    return html`<a class="nch-chip${on ? " nch-chip--on" : ""}" href="${build(["next", "chat"], { channel: ch })}"${on ? raw(' aria-current="true"') : ""}>${ch}</a>`;
  });
  const names = s.kind === "family" ? familyKeys() : guildSlugs();
  const scopeChips = names.map((slug) => {
    const key = String(slug).toLowerCase();
    const on = key === s.name;
    const q = { channel: s.channel };
    q[s.kind] = key;
    const label = s.kind === "family" ? slug : (guildName(key) || slug);
    return html`<a class="nch-chip${on ? " nch-chip--on" : ""}" href="${build(["next", "chat"], q)}"${on ? raw(' aria-current="true"') : ""}>${label}</a>`;
  });
  return html`<div class="nch-scope" role="group" aria-label="Chat channel and scope">
    <div class="nch-chips">${channelChips}</div>
    ${scopeChips.length ? html`<div class="nch-chips">${scopeChips}</div>` : ""}
  </div>`;
}

function linesBody(ctx, payload, combined, nowMs) {
  const data = payload.data || {};
  const page = data.page && typeof data.page === "object" ? data.page : {};
  const scan = scanLine(page);
  if (!combined) {
    return html`<p class="nch-note">Chat lines ${notMeasured()}.</p>${scan}`;
  }
  if (!combined.length) {
    return html`${state("empty", "No lines in this channel", "No spoken lines in this window.")}${scan}`;
  }
  const nextCursor = pagerState.nextCursor !== undefined
    ? pagerState.nextCursor
    : cleanCursor(page.next_cursor);
  return html`<ul class="nch-items" id="nch-list">${combined.map((row) => lineRow(row, nowMs))}</ul>
    ${pagerMarkup(ctx, nextCursor)}
    ${scan}
    <p class="nch-meta">Who was in the channel at each line's time is ${notMeasured()}.</p>`;
}

function summaryFor(wait, payload, combined) {
  if (wait) return "Loading chat lines...";
  if (!payload || !combined) return html`Chat lines ${notMeasured()}.`;
  if (!combined.length) return "0 lines in this channel, beside the current chronicle.";
  const count = combined.length;
  return `${count} ${count === 1 ? "line" : "lines"} shown, beside the current chronicle.`;
}

export async function loadNextPage(basePath, cursor, fetchFn = fetch) {
  const clean = cleanCursor(cursor);
  if (!clean || !basePath) return null;
  // The pager is keyed by scope: render resets it when the channel or scope
  // changes. Remember the scope this page was asked for, so a page that
  // answers after the reader moved on is dropped, not merged into the new
  // channel's state.
  const keyAtCall = pagerState.baseKey;
  const resp = await fetchFn(u(basePath + "&cursor=" + encodeURIComponent(clean)));
  if (!resp.ok) throw new Error("status " + resp.status);
  const body = await resp.json();
  if (pagerState.baseKey !== keyAtCall) return null;
  const data = body && body.data && typeof body.data === "object" ? body.data : null;
  const incoming = data ? lineList(data.lines) : null;
  if (!incoming) throw new Error("missing lines");
  pagerState.extras = mergeLines(pagerState.extras, incoming);
  const next = data.page && cleanCursor(data.page.next_cursor);
  pagerState.nextCursor = next || null;
  return { count: incoming.length, nextCursor: pagerState.nextCursor };
}

export default {
  css: ["views/nextchat.css"],
  reads: readsFor,
  every: 30000,
  title: () => "Chat preview",
  render(ctx) {
    const s = scopeOf(ctx && ctx.query);
    const base = scopePath(ctx);
    const baseCursor = cleanCursor(ctx && ctx.query && ctx.query.cursor);
    const baseKey = base + "|" + baseCursor;
    if (baseKey !== pagerState.baseKey) {
      pagerState = { baseKey, held: [], extras: [], nextCursor: undefined };
    }
    const nowMs = typeof ctx.now === "number" ? ctx.now : Date.now();
    const head = pageHead("Chat preview", summaryFor(false, null, null));
    if (!base) return html`<div class="nextchat">${head}${noScope()}</div>`;
    const read = ctx.get(chatPath(ctx));
    const wait = pendingRead(read, 3);
    const payload = wait ? null : answer(read);
    const combined = payload ? syncPager(lineList((payload.data || {}).lines)) : null;
    const summary = pageHead("Chat preview", summaryFor(wait, payload, combined));
    const selector = scopeSelector(ctx, s);
    if (wait) return html`<div class="nextchat">${summary}${selector}${wait}</div>`;
    if (!payload) return html`<div class="nextchat">${summary}${selector}${refused()}</div>`;
    return html`<div class="nextchat">${summary}${selector}${notices(read, payload, nowMs)}${linesBody(ctx, payload, combined, nowMs)}</div>`;
  },
  after(main, ctx) {
    const btn = main.querySelector("#nch-more");
    if (!btn) return;
    let busy = false;
    btn.addEventListener("click", async () => {
      const cursor = cleanCursor(btn.getAttribute("data-cursor"));
      if (!cursor || busy) return;
      const base = scopePath(ctx);
      if (typeof fetch !== "function") {
        const s = scopeOf(ctx && ctx.query);
        const q = { channel: s.channel, cursor };
        q[s.kind] = s.name;
        location.hash = build(["next", "chat"], q);
        return;
      }
      busy = true;
      btn.disabled = true;
      btn.textContent = "Loading...";
      try {
        const res = await loadNextPage(base, cursor, fetch);
        // A null result means the scope changed while the page was in flight;
        // a changed hash means the reader left for another page. Either way
        // the new page owns the screen now, so this old page is not drawn.
        if (!res || location.hash !== ctx.hash) return;
        const nextTree = new DOMParser().parseFromString(String(this.render(ctx)), "text/html").body.firstElementChild;
        if (nextTree) main.replaceChildren(nextTree);
        this.after(main, ctx);
      } catch (_err) {
        btn.disabled = false;
        btn.textContent = "Load more failed - retry";
      } finally {
        busy = false;
      }
    });
  },
};
