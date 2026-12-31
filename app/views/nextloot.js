// The Loot preview: one capped v3 page at a time, beside the current
// Chronicle loot surface.
//
// Stories come from GET /api/v3/loot with recorded (id_kind, id) identity
// and cursor paging. Loaded pages stay in view state across 30 s refreshes,
// with newer stories merged on top by storyKey. Load more calls u(path) and
// follows next_cursor verbatim, stopping when it is null. Null stories say
// not measured (never an empty fortnight); measured empty windows use the
// read's own empty text; source cap is a quiet line under the list; clip
// links use _clips.js for /clips/ and https-only links for external URLs.
//
// Each story is a framed panel: the item with its quality ring and tooltip
// from ui.js, the guild, the line and the age. The tiles above count only the
// stories in view, by quality and by guild, and say so.

import { ago, html, isHttps, item as itemLink, notMeasured, pageHead, pendingRead, readState, state } from "../ui.js";
import { u } from "../api.js";
import { build } from "../router.js";
import { CSS as CLIP_CSS, bindShelf, clipLink } from "./_clips.js";

const PAGE_LIMIT = 30;
const CURSOR_RE = /^[A-Za-z0-9_-]{1,512}$/;

const present = (v) => v !== null && v !== undefined && v !== "";
const storyList = (v) => (Array.isArray(v) ? v.filter((r) => r && typeof r === "object") : null);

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
    return mergeStories(pagerState.held, pagerState.extras);
  }
  const heldKeys = new Set(pagerState.held.map(storyKey).filter(Boolean));
  const sharesKey = list.some((row) => heldKeys.has(storyKey(row)));
  if (!sharesKey) {
    pagerState.held = list.slice();
    pagerState.extras = [];
    pagerState.nextCursor = undefined;
    return pagerState.held;
  }
  pagerState.held = mergeStories(list, pagerState.held);
  return mergeStories(pagerState.held, pagerState.extras);
}

export function storyKey(story) {
  if (!story || typeof story !== "object") return "";
  const kind = present(story.id_kind) ? String(story.id_kind) : "";
  const id = present(story.id) ? String(story.id) : "";
  return kind && id ? kind + ":" + id : "";
}

export function mergeStories(existing, incoming) {
  const seen = new Set();
  const out = [];
  for (const list of [existing || [], incoming || []]) {
    for (const row of list) {
      const key = storyKey(row);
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

export function lootPath(cursor) {
  const c = cleanCursor(cursor);
  let path = "/api/v3/loot?limit=" + PAGE_LIMIT;
  if (c) path += "&cursor=" + encodeURIComponent(c);
  return path;
}

const readsFor = (ctx) => [lootPath(ctx && ctx.query && ctx.query.cursor)];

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

function renderClip(story) {
  const rawClip = story && story.clip;
  if (rawClip && typeof rawClip === "object" && typeof rawClip.url === "string") {
    const url = rawClip.url;
    if (url.startsWith("/clips/") && !url.startsWith("//")) {
      return html`<p class="nl-clip">${clipLink(story)}</p>`;
    }
    if (isHttps(url)) {
      const note = present(rawClip.view_note)
        ? html` <span class="nl-meta clip-note">${rawClip.view_note}</span>`
        : "";
      return html`<p class="nl-clip"><a class="nl-link" href="${url}" target="_blank" rel="noopener noreferrer">Watch clip</a>${note}</p>`;
    }
  }
  if (story && present(story.clip_note)) {
    return html`<p class="nl-clip">${clipLink({ clip_note: story.clip_note })}</p>`;
  }
  return "";
}

function notices(read, payload, nowMs) {
  const out = [];
  const unknowns = Array.isArray(payload.unknowns) ? payload.unknowns.map(String) : [];

  if (read.saved) {
    const age = ageFrom(read.at, nowMs);
    out.push(html`<p class="nl-notice"><strong>Saved copy${age ? " (" + age + ")" : ""}.</strong> Showing saved loot stories until the world answers again.</p>`);
  } else if (read.error) {
    const age = ageFrom(read.at, nowMs);
    out.push(html`<p class="nl-notice"><strong>Latest read failed${age ? " (" + age + ")" : ""}.</strong> Showing the last loot stories that answered.</p>`);
  }

  if (unknowns.some((uName) => uName.includes("council"))) {
    out.push(html`<p class="nl-notice"><strong>Council reasons are ${notMeasured()}.</strong> Council cap reached for this read.</p>`);
  }

  if (payload.partial || unknowns.includes("stories.unreadable_stories")) {
    const down = Object.entries(payload.sources || {})
      .filter(([, s]) => ["failed", "partial"].includes((s || {}).state))
      .map(([name]) => name);
    const extra = unknowns.includes("stories.unreadable_stories")
      ? " Some unreadable stories were skipped."
      : "";
    out.push(html`<p class="nl-notice"><strong>Some data is missing.</strong> ${down.length ? "Did not fully answer: " + down.join(", ") + "." : ""}${extra}</p>`);
  }

  return out;
}

function capLine(payload) {
  const data = payload.data || {};
  const page = data.page && typeof data.page === "object" ? data.page : {};
  const unknowns = Array.isArray(payload.unknowns) ? payload.unknowns.map(String) : [];
  if (page.source_at_limit !== true && !unknowns.includes("stories.older_stories")) return "";
  const detail = present(page.source_rows) && present(page.source_limit)
    ? ` (${page.source_rows} of ${page.source_limit} source rows read)`
    : "";
  return html`<p class="nl-meta nl-cap">Older stories are ${notMeasured()}: source reached its row cap${detail}.</p>`;
}

function answer(read) {
  const payload = read && read.data;
  return readState(read) !== "refused" && payload && typeof payload === "object" &&
    payload.data && typeof payload.data === "object" ? payload : null;
}

function refused() {
  return state("error", "The preview did not answer",
    html`The latest loot read carried no stories. Nothing is drawn as empty. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`);
}

// Two letters stand in for the picture of an item that carries no icon.
function markOf(name) {
  const words = String(name).split(/[^A-Za-z0-9]+/).filter((w) => w && !/^(of|the|and)$/i.test(w));
  return words.slice(0, 2).map((w) => w[0]).join("").toUpperCase();
}

function itemHead(it) {
  const name = present(it.name) ? String(it.name) : "Unnamed item";
  if (!(Number(it.entry) > 0)) return html`<strong class="nl-plain">${name}</strong>`;
  const known = Number.isInteger(it.quality) && it.quality >= 0 && it.quality <= 5;
  return itemLink({
    entry: it.entry, name, quality: known ? it.quality : 1, icon: it.icon, mark: markOf(name),
  });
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
    ...countBy(list, (r) => r.item && r.item.quality_name),
    ...countBy(list, (r) => r.guild),
  ];
  if (!cells.length) return "";
  return html`<div class="nl-kpis" role="group" aria-label="The stories in view">
    ${cells.map(([name, n]) => html`<div class="kpi"><span class="v">${n}</span><span class="k">${name[0].toUpperCase() + name.slice(1)}, in view</span></div>`)}
  </div>`;
}

export function storyRow(story, nowMs) {
  const key = storyKey(story);
  const item = story.item && typeof story.item === "object" ? story.item : {};
  const quality = present(item.quality_name) ? item.quality_name : "";
  const guild = present(story.guild) ? story.guild : "";
  const when = formatWhen(story.at, nowMs);
  return html`<li class="nl-row" data-story-key="${key}">
    <div class="nl-head">
      ${itemHead(item)}
      ${guild ? html`<span class="nl-guild">${guild}</span>` : ""}
    </div>
    <p class="nl-line">${present(story.line) ? story.line : notMeasured()}</p>
    <p class="nl-meta">${quality && when ? html`${quality}; ${when}` : (quality || when || notMeasured())}</p>
    ${renderClip(story)}
  </li>`;
}

function pagerMarkup(nextCursor) {
  const cursor = cleanCursor(nextCursor);
  if (!cursor) return "";
  return html`<div class="nl-controls" id="nl-pager">
    <button type="button" class="btn nl-more" id="nl-more" data-cursor="${cursor}">Load more</button>
    <a class="nl-link" href="${build(["next", "loot"], { cursor })}">Next page link</a>
  </div>`;
}

function storiesBody(payload, combined, nowMs) {
  const data = payload.data || {};
  const page = data.page && typeof data.page === "object" ? data.page : {};
  const basis = present(data.basis) ? html`<p class="nl-meta">${data.basis}</p>` : "";
  const cap = capLine(payload);
  if (!combined) {
    return html`<p class="nl-note">Loot stories ${notMeasured()}.</p>${cap}${basis}`;
  }
  if (!combined.length) {
    const emptyText = present(data.empty)
      ? data.empty
      : html`No notable loot stories in this read (empty text ${notMeasured()}).`;
    return html`${state("empty", "No notable loot stories", emptyText)}${cap}${basis}`;
  }
  const nextCursor = pagerState.nextCursor !== undefined
    ? pagerState.nextCursor
    : cleanCursor(page.next_cursor);
  return html`${tiles(combined)}<ul class="nl-items" id="nl-list">${combined.map((row) => storyRow(row, nowMs))}</ul>
    ${pagerMarkup(nextCursor)}
    ${cap}
    ${basis}`;
}

function summaryFor(wait, payload, combined) {
  if (wait) return "Loading notable loot stories...";
  if (!payload || !combined) return html`Loot stories ${notMeasured()}.`;
  if (!combined.length) return "0 notable loot stories in this read, beside the current Chronicle loot surface.";
  const count = combined.length;
  return `${count} notable loot ${count === 1 ? "story" : "stories"} shown, beside the current Chronicle loot surface.`;
}

export async function loadNextPage(cursor, fetchFn = fetch) {
  const clean = cleanCursor(cursor);
  if (!clean) return null;
  const resp = await fetchFn(u(lootPath(clean)));
  if (!resp.ok) throw new Error("status " + resp.status);
  const body = await resp.json();
  const data = body && body.data && typeof body.data === "object" ? body.data : null;
  const incoming = data ? storyList(data.stories) : null;
  if (!incoming) throw new Error("missing stories");
  pagerState.extras = mergeStories(pagerState.extras, incoming);
  const next = data.page && cleanCursor(data.page.next_cursor);
  pagerState.nextCursor = next || null;
  return { count: incoming.length, nextCursor: pagerState.nextCursor };
}

export default {
  css: ["views/nextloot.css", CLIP_CSS],
  reads: readsFor,
  every: 30000,
  title: () => "Loot preview",
  render(ctx) {
    const baseCursor = cleanCursor(ctx && ctx.query && ctx.query.cursor);
    if (baseCursor !== pagerState.baseCursor) {
      pagerState = { baseCursor, held: [], extras: [], nextCursor: undefined };
    }
    const read = ctx.get(readsFor(ctx)[0]);
    const wait = pendingRead(read, 3);
    const payload = wait ? null : answer(read);
    const combined = payload ? syncPager(storyList((payload.data || {}).stories)) : null;
    const nowMs = typeof ctx.now === "number" ? ctx.now : Date.now();
    const head = pageHead("Loot preview", summaryFor(wait, payload, combined));
    if (wait) return html`<div class="nextloot">${head}${wait}</div>`;
    if (!payload) return html`<div class="nextloot">${head}${refused()}</div>`;
    return html`<div class="nextloot">${head}${notices(read, payload, nowMs)}${storiesBody(payload, combined, nowMs)}</div>`;
  },
  after(main, ctx) {
    bindShelf(main);
    const btn = main.querySelector("#nl-more");
    if (!btn) return;
    let busy = false;
    btn.addEventListener("click", async () => {
      const cursor = cleanCursor(btn.getAttribute("data-cursor"));
      if (!cursor || busy) return;
      if (typeof fetch !== "function") {
        location.hash = build(["next", "loot"], { cursor });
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
