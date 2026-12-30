// The Loot preview: one capped v3 page at a time, beside the current
// Chronicle loot surface.
//
// Stories come from GET /api/v3/loot with recorded (id_kind, id) identity
// and cursor paging. Load more follows next_cursor verbatim and stops when
// it is null. Null stories say not measured (never an empty fortnight);
// measured empty windows use the read's own empty text; source and council
// caps are stated out loud; clip links require https://.

import { ago, html, isHttps, notMeasured, pageHead, pendingRead, readState, state } from "../ui.js";
import { build } from "../router.js";

const PAGE_LIMIT = 30;
const CURSOR_RE = /^[A-Za-z0-9_-]{1,512}$/;

const present = (v) => v !== null && v !== undefined && v !== "";
const storyList = (v) => (Array.isArray(v) ? v.filter((r) => r && typeof r === "object") : null);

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

function notices(read, payload, nowMs) {
  const out = [];
  const data = payload.data || {};
  const page = data.page && typeof data.page === "object" ? data.page : {};
  const unknowns = Array.isArray(payload.unknowns) ? payload.unknowns.map(String) : [];

  if (read.saved) {
    const age = ageFrom(read.at, nowMs);
    out.push(html`<p class="nl-notice"><strong>Saved copy${age ? " (" + age + ")" : ""}.</strong> Showing saved loot stories until the world answers again.</p>`);
  } else if (read.error) {
    const age = ageFrom(read.at, nowMs);
    out.push(html`<p class="nl-notice"><strong>Latest read failed${age ? " (" + age + ")" : ""}.</strong> Showing the last loot stories that answered.</p>`);
  }

  if (page.source_at_limit === true || unknowns.includes("stories.older_stories")) {
    const capDetail = present(page.source_rows) && present(page.source_limit)
      ? ` (${page.source_rows} of ${page.source_limit} source rows read)`
      : "";
    out.push(html`<p class="nl-notice"><strong>Older stories are ${notMeasured()}.</strong> Source reached its row cap${capDetail}.</p>`);
  }

  if (unknowns.some((u) => u.includes("council"))) {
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

function answer(read) {
  const payload = read && read.data;
  return readState(read) !== "refused" && payload && typeof payload === "object" &&
    payload.data && typeof payload.data === "object" ? payload : null;
}

function refused() {
  return state("error", "The preview did not answer",
    html`The latest loot read carried no stories. Nothing is drawn as empty. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button>`);
}

function safeClipUrl(raw) {
  const url = raw && typeof raw === "object" ? raw.url : raw;
  if (typeof url !== "string") return "";
  if (isHttps(url)) return url;
  if (url.startsWith("/clips/") && !url.startsWith("//")) return url;
  return "";
}

export function storyRow(story) {
  const key = storyKey(story);
  const item = story.item && typeof story.item === "object" ? story.item : {};
  const itemName = present(item.name) ? item.name : "Unnamed item";
  const quality = present(item.quality_name) ? item.quality_name : "";
  const guild = present(story.guild) ? story.guild : "";
  const when = present(story.at) ? story.at : "";
  const clip = safeClipUrl(story.clip);
  return html`<li class="nl-row" data-story-key="${key}">
    <div class="nl-head">
      <strong>${itemName}</strong>
      ${guild ? html`<span class="nl-meta">${guild}</span>` : ""}
    </div>
    <p class="nl-line">${present(story.line) ? story.line : notMeasured()}</p>
    <p class="nl-meta">${[quality, when].filter(Boolean).join("; ") || notMeasured()}</p>
    ${clip ? html`<p><a class="nl-link" href="${clip}" target="_blank" rel="noopener noreferrer">Watch clip</a></p>` : ""}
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

function storiesBody(data) {
  const list = storyList(data.stories);
  const page = data.page && typeof data.page === "object" ? data.page : {};
  const basis = present(data.basis) ? html`<p class="nl-meta">${data.basis}</p>` : "";
  if (!list) {
    return html`<p class="nl-note">Loot stories ${notMeasured()}.</p>${basis}`;
  }
  if (!list.length) {
    const emptyText = present(data.empty)
      ? data.empty
      : html`No notable loot stories in this read (empty text ${notMeasured()}).`;
    return html`${state("empty", "No notable loot stories", emptyText)}${basis}`;
  }
  const deduped = mergeStories([], list);
  return html`<ul class="nl-items" id="nl-list">${deduped.map(storyRow)}</ul>
    ${pagerMarkup(page.next_cursor)}
    ${basis}`;
}

function summaryFor(wait, payload) {
  if (wait) return "Loading notable loot stories...";
  if (!payload) return html`Loot stories ${notMeasured()}.`;
  const data = payload.data || {};
  const list = storyList(data.stories);
  if (!list) return html`Loot stories ${notMeasured()}.`;
  if (!list.length) return "0 notable loot stories in this read, beside the current Chronicle loot surface.";
  const page = data.page && typeof data.page === "object" ? data.page : {};
  const count = present(page.returned) ? page.returned : list.length;
  return `${count} notable loot ${count === 1 ? "story" : "stories"} in this page, beside the current Chronicle loot surface.`;
}

export default {
  css: ["views/nextloot.css"],
  reads: readsFor,
  every: 30000,
  title: () => "Loot preview",
  render(ctx) {
    const read = ctx.get(readsFor(ctx)[0]);
    const wait = pendingRead(read, 3);
    const payload = wait ? null : answer(read);
    const nowMs = typeof ctx.now === "number" ? ctx.now : Date.now();
    const head = pageHead("Loot preview", summaryFor(wait, payload));
    if (wait) return html`<div class="nextloot">${head}${wait}</div>`;
    if (!payload) return html`<div class="nextloot">${head}${refused()}</div>`;
    return html`<div class="nextloot">${head}${notices(read, payload, nowMs)}${storiesBody(payload.data)}</div>`;
  },
  after(main, ctx) {
    const btn = main.querySelector("#nl-more");
    const listEl = main.querySelector("#nl-list");
    if (!btn || !listEl) return;
    const seen = new Set(
      Array.from(listEl.querySelectorAll("[data-story-key]"))
        .map((el) => el.getAttribute("data-story-key"))
        .filter(Boolean)
    );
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
        const resp = await fetch(lootPath(cursor));
        if (!resp.ok) throw new Error("status " + resp.status);
        const body = await resp.json();
        const data = body && body.data && typeof body.data === "object" ? body.data : null;
        const incoming = data ? storyList(data.stories) : null;
        if (!incoming) throw new Error("missing stories");
        for (const row of incoming) {
          const key = storyKey(row);
          if (!key || seen.has(key)) continue;
          seen.add(key);
          listEl.insertAdjacentHTML("beforeend", String(storyRow(row)));
        }
        const next = data.page && cleanCursor(data.page.next_cursor);
        const pager = main.querySelector("#nl-pager");
        if (next) {
          btn.setAttribute("data-cursor", next);
          btn.disabled = false;
          btn.textContent = "Load more";
          const link = pager && pager.querySelector("a.nl-link");
          if (link) link.setAttribute("href", build(["next", "loot"], { cursor: next }));
        } else if (pager) {
          pager.remove();
        }
      } catch (_err) {
        btn.disabled = false;
        btn.textContent = "Load more failed - retry";
      } finally {
        busy = false;
      }
    });
  },
};
