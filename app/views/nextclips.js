// The Clips preview: one capped v3 page at a time, beside the current
// clip shelf (#4126).
//
// Cards come from GET /api/v3/clips with recorded id identity and cursor
// paging. Loaded pages stay in view state across 30 s refreshes, with newer
// clips merged on top by id. Load more calls u(path) and follows next_cursor
// verbatim, stopping when it is null. Null clips say not measured (never an
// empty shelf); measured empty windows use the read's own empty text; the
// source cap is a quiet line under the list; play buttons use _clips.js so
// the shelf's own video handling is shared, never copied.
//
// Each card is a framed panel: the subject, the character, kind and view
// owner, the play button and the age. The tiles above count only the cards
// in view, by kind and by character, and say so.

import { ago, html, notMeasured, pageHead, pendingRead, readState, state } from "../ui.js";
import { u } from "../api.js";
import { build } from "../router.js";
import { CSS as CLIP_CSS, bindShelf, clipLink } from "./_clips.js";

const PAGE_LIMIT = 30;
const CURSOR_RE = /^[A-Za-z0-9_-]{1,512}$/;

const present = (v) => v !== null && v !== undefined && v !== "";
const cardList = (v) => (Array.isArray(v) ? v.filter((r) => r && typeof r === "object") : null);

let pagerState = { baseCursor: "", held: [], extras: [], nextCursor: undefined };

export function resetPager() {
  pagerState = { baseCursor: "", held: [], extras: [], nextCursor: undefined };
}

function syncPager(list) {
  if (!list) return null;
  if (!pagerState.extras.length) {
    pagerState.held = list.slice();
    return pagerState.held;
  }
  if (!pagerState.held.length) {
    pagerState.held = list.slice();
    return mergeClips(pagerState.held, pagerState.extras);
  }
  const heldKeys = new Set(pagerState.held.map(clipKey).filter(Boolean));
  const sharesKey = list.some((row) => heldKeys.has(clipKey(row)));
  if (!sharesKey) {
    pagerState.held = list.slice();
    pagerState.extras = [];
    pagerState.nextCursor = undefined;
    return pagerState.held;
  }
  pagerState.held = mergeClips(list, pagerState.held);
  return mergeClips(pagerState.held, pagerState.extras);
}

export function clipKey(card) {
  if (!card || typeof card !== "object") return "";
  const id = Number(card.id);
  return Number.isInteger(id) && id >= 1 ? String(id) : "";
}

export function mergeClips(existing, incoming) {
  const seen = new Set();
  const out = [];
  for (const list of [existing || [], incoming || []]) {
    for (const row of list) {
      const key = clipKey(row);
      if (!key || seen.has(key)) continue;
      seen.add(key);
      out.push(row);
    }
  }
  return out;
}

function cleanCursor(raw) {
  const s = String(raw || "");
  return CURSOR_RE.test(s) ? s : "";
}

export function clipsPath(cursor) {
  const c = cleanCursor(cursor);
  let path = "/api/v3/clips?limit=" + PAGE_LIMIT;
  if (c) path += "&cursor=" + encodeURIComponent(c);
  return path;
}

const readsFor = (ctx) => [clipsPath(ctx && ctx.query && ctx.query.cursor)];

function ageFrom(atMs, nowMs) {
  if (typeof atMs !== "number" || !Number.isFinite(atMs) || atMs <= 0) return "";
  const secs = Math.max(0, Math.floor((nowMs - atMs) / 1000));
  return ago(secs);
}

export function parseUtcMs(raw) {
  if (typeof raw !== "string" || !raw) return NaN;
  const iso = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}$/.test(raw)
    ? raw.replace(" ", "T") + "Z"
    : raw;
  return Date.parse(iso);
}

function formatWhen(raw, nowMs) {
  if (!present(raw)) return "";
  const text = String(raw);
  const ms = parseUtcMs(text);
  const label = Number.isFinite(ms) ? ageFrom(ms, nowMs) : text;
  return html`<time datetime="${text}" title="${text}">${label}</time>`;
}

function notices(read, payload, nowMs) {
  const out = [];
  const unknowns = Array.isArray(payload.unknowns) ? payload.unknowns.map(String) : [];

  if (read.saved) {
    const age = ageFrom(read.at, nowMs);
    out.push(html`<p class="nc-notice"><strong>Saved copy${age ? " (" + age + ")" : ""}.</strong> Showing saved clips until the world answers again.</p>`);
  } else if (read.error) {
    const age = ageFrom(read.at, nowMs);
    out.push(html`<p class="nc-notice"><strong>Latest read failed${age ? " (" + age + ")" : ""}.</strong> Showing the last clips that answered.</p>`);
  }

  if (payload.partial || unknowns.includes("clips.unreadable_clips")) {
    const extra = unknowns.includes("clips.unreadable_clips")
      ? " Some unreadable clips were skipped."
      : "";
    out.push(html`<p class="nc-notice"><strong>Some data is missing.</strong>${extra}</p>`);
  }

  return out;
}

function capLine(payload) {
  const data = payload.data || {};
  const page = data.page && typeof data.page === "object" ? data.page : {};
  const unknowns = Array.isArray(payload.unknowns) ? payload.unknowns.map(String) : [];
  if (page.source_at_limit !== true && !unknowns.includes("clips.older_clips")) return "";
  const detail = present(page.source_clips) && present(page.source_limit)
    ? ` (${page.source_clips} of ${page.source_limit} source clips read)`
    : "";
  return html`<p class="nc-meta nc-cap">Older clips are ${notMeasured()}: the shelf reached its clip cap${detail}.</p>`;
}

function answer(read) {
  const payload = read && read.data;
  return readState(read) !== "refused" && payload && typeof payload === "object" &&
    payload.data && typeof payload.data === "object" ? payload : null;
}

function refused() {
  return state("error", "The preview did not answer",
    html`The latest clips read carried no cards. Nothing is drawn as empty. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`);
}

function countBy(list, pick) {
  const out = new Map();
  for (const row of list) {
    const name = pick(row);
    if (present(name)) out.set(String(name), (out.get(String(name)) || 0) + 1);
  }
  return [...out.entries()].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1));
}

function tiles(list) {
  const cells = [
    ...countBy(list, (r) => r.kind),
    ...countBy(list, (r) => r.character),
  ];
  if (!cells.length) return "";
  return html`<div class="nc-kpis" role="group" aria-label="The clips in view">
    ${cells.map(([name, n]) => html`<div class="kpi"><span class="v">${n}</span><span class="k">${name[0].toUpperCase() + name.slice(1)}, in view</span></div>`)}
  </div>`;
}

export function clipRow(card, nowMs) {
  const key = clipKey(card);
  const subject = present(card.subject) ? card.subject : notMeasured();
  const meta = [card.character, card.kind, card.view_owner].filter(present).map(String).join(", ");
  const when = formatWhen(card.at, nowMs);
  const play = present(card.url) ? clipLink({ clip: { url: String(card.url) } }) : "";
  return html`<li class="nc-row" data-clip-key="${key}">
    <div class="nc-subject">${subject}</div>
    <p class="nc-meta">${meta || notMeasured()}${when ? html` | ${when}` : ""}</p>
    ${play ? html`<p class="nc-clip">${play}</p>` : ""}
  </li>`;
}

function pagerMarkup(nextCursor) {
  const cursor = cleanCursor(nextCursor);
  if (!cursor) return "";
  return html`<div class="nc-controls" id="nc-pager">
    <button type="button" class="btn nc-more" id="nc-more" data-cursor="${cursor}">Load more</button>
    <a class="nc-link" href="${build(["next", "clips"], { cursor })}">Next page link</a>
  </div>`;
}

function clipsBody(payload, combined, nowMs) {
  const data = payload.data || {};
  const page = data.page && typeof data.page === "object" ? data.page : {};
  const cap = capLine(payload);
  if (!combined) {
    return html`<p class="nc-note">Clips ${notMeasured()}.</p>${cap}`;
  }
  if (!combined.length) {
    const emptyText = present(data.empty)
      ? data.empty
      : html`No clips in this read (empty text ${notMeasured()}).`;
    return html`${state("empty", "No clips", emptyText)}${cap}`;
  }
  const nextCursor = pagerState.nextCursor !== undefined
    ? pagerState.nextCursor
    : cleanCursor(page.next_cursor);
  return html`${tiles(combined)}<ul class="nc-items" id="nc-list">${combined.map((row) => clipRow(row, nowMs))}</ul>
    ${pagerMarkup(nextCursor)}
    ${cap}`;
}

function summaryFor(wait, payload, combined) {
  if (wait) return "Loading saved clips...";
  if (!payload || !combined) return html`Clips ${notMeasured()}.`;
  if (!combined.length) return "0 clips in this read, beside the current clip shelf.";
  const count = combined.length;
  return `${count} ${count === 1 ? "clip" : "clips"} shown, beside the current clip shelf.`;
}

export async function loadNextPage(cursor, fetchFn = fetch) {
  const clean = cleanCursor(cursor);
  if (!clean) return null;
  const resp = await fetchFn(u(clipsPath(clean)));
  if (!resp.ok) throw new Error("status " + resp.status);
  const body = await resp.json();
  const data = body && body.data && typeof body.data === "object" ? body.data : null;
  const incoming = data ? cardList(data.clips) : null;
  if (!incoming) throw new Error("missing clips");
  pagerState.extras = mergeClips(pagerState.extras, incoming);
  const next = data.page && cleanCursor(data.page.next_cursor);
  pagerState.nextCursor = next || null;
  return { count: incoming.length, nextCursor: pagerState.nextCursor };
}

export default {
  css: ["views/nextclips.css", CLIP_CSS],
  reads: readsFor,
  every: 30000,
  title: () => "Clips preview",
  render(ctx) {
    const baseCursor = cleanCursor(ctx && ctx.query && ctx.query.cursor);
    if (baseCursor !== pagerState.baseCursor) {
      pagerState = { baseCursor, held: [], extras: [], nextCursor: undefined };
    }
    const read = ctx.get(readsFor(ctx)[0]);
    const wait = pendingRead(read, 3);
    const payload = wait ? null : answer(read);
    const combined = payload ? syncPager(cardList((payload.data || {}).clips)) : null;
    const nowMs = typeof ctx.now === "number" ? ctx.now : Date.now();
    const head = pageHead("Clips preview", summaryFor(wait, payload, combined));
    if (wait) return html`<div class="nextclips">${head}${wait}</div>`;
    if (!payload) return html`<div class="nextclips">${head}${refused()}</div>`;
    return html`<div class="nextclips">${head}${notices(read, payload, nowMs)}${clipsBody(payload, combined, nowMs)}</div>`;
  },
  after(main, ctx) {
    bindShelf(main);
    const btn = main.querySelector("#nc-more");
    if (!btn) return;
    let busy = false;
    btn.addEventListener("click", async () => {
      const cursor = cleanCursor(btn.getAttribute("data-cursor"));
      if (!cursor || busy) return;
      if (typeof fetch !== "function") {
        location.hash = build(["next", "clips"], { cursor });
        return;
      }
      busy = true;
      btn.disabled = true;
      btn.textContent = "Loading...";
      try {
        await loadNextPage(cursor, fetch);
        // The reader may have left for another page while this page was in
        // flight; the new page owns the screen now, so this one is not drawn.
        if (location.hash !== ctx.hash) return;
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
