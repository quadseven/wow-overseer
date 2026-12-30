// Shared primitives. Every view builds markup with `html`, which escapes
// every interpolated value unless it is itself markup built here, so text
// from the realm (names, chat, item names) can never become markup.

export class Safe {
  constructor(s) { this.s = s; }
  toString() { return this.s; }
}

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

export function esc(v) { return String(v).replace(/[&<>"']/g, (c) => ESC[c]); }

function part(v) {
  if (v === null || v === undefined || v === false) return "";
  if (v instanceof Safe) return v.s;
  if (Array.isArray(v)) return v.map(part).join("");
  return esc(v);
}

export function html(strings, ...vals) {
  let out = strings[0];
  for (let i = 0; i < vals.length; i++) out += part(vals[i]) + strings[i + 1];
  return new Safe(out);
}

export function raw(s) { return new Safe(String(s)); }

// The one test a server-supplied URL passes before it becomes a link to
// another site: a string that starts with https://. Anything else (a
// javascript: URL, a relative path, a missing field) is not a link to follow.
export function isHttps(url) { return typeof url === "string" && /^https:\/\//.test(url); }

// ---- words and numbers -------------------------------------------------

export function ago(seconds) {
  if (seconds === null || seconds === undefined || !isFinite(seconds)) return "not measured";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return s + "s ago";
  if (s < 3600) return Math.floor(s / 60) + "m ago";
  if (s < 86400) return Math.floor(s / 3600) + "h ago";
  return Math.floor(s / 86400) + "d ago";
}

export function duration(seconds) {
  if (seconds === null || seconds === undefined || !isFinite(seconds)) return null;
  const m = Math.max(0, Math.round(seconds / 60));
  if (m < 60) return m + "m";
  const h = Math.floor(m / 60);
  if (h < 48) return h + "h " + (m % 60) + "m";
  return Math.floor(h / 24) + "d " + (h % 24) + "h";
}

export function gold(copper) {
  if (copper === null || copper === undefined) return null;
  const g = Math.floor(copper / 10000), s = Math.floor(copper / 100) % 100, c = copper % 100;
  if (g) return g + "g " + String(s).padStart(2, "0") + "s";
  if (s) return s + "s " + String(c).padStart(2, "0") + "c";
  return c + "c";
}

export function plural(n, one, many) { return n + " " + (n === 1 ? one : (many || one + "s")); }

// The one way a missing number is said. Never 0, never a dash.
export function notMeasured(text) { return html`<span class="unmeasured">${text || "not measured"}</span>`; }

export function value(v, fmt) {
  if (v === null || v === undefined || (typeof v === "number" && !isFinite(v))) return notMeasured();
  return fmt ? fmt(v) : v;
}

// ---- status label --------------------------------------------------------

export const STATUS = {
  stuck: ["Stuck", "ph-fill ph-hand-palm", "var(--warn)"],
  stalled: ["Stalled", "ph-fill ph-pause-circle", "var(--warn)"],
  ghost: ["Ghost", "ph-fill ph-ghost", "var(--bad)"],
  live: ["Live", "ph-fill ph-broadcast", "var(--bad)"],
  online: ["Online", "ph-fill ph-circle", "var(--ok)"],
  offline: ["Offline", "ph ph-circle", "var(--color-neutral-500)"],
  upgrade: ["Upgrade", "ph-fill ph-arrow-circle-up", "var(--warn)"],
  best: ["At best", "ph-fill ph-check-circle", "var(--ok)"],
  near: ["Near best", "ph ph-check-circle", "var(--color-accent-300)"],
  inside: ["Inside", "ph-fill ph-door-open", "var(--color-accent-300)"],
  cleared: ["Cleared", "ph-fill ph-check-circle", "var(--ok)"],
  wiped: ["Wiped", "ph-fill ph-x-circle", "var(--bad)"],
  new: ["New", "ph-fill ph-sparkle", "var(--color-accent-300)"],
};

export function status(kind, label) {
  const s = STATUS[kind] || STATUS.offline;
  return html`<span class="status" style="color:${s[2]}"><i class="${s[1]}" aria-hidden="true"></i>${label || s[0]}</span>`;
}

export function statusColor(kind) { return (STATUS[kind] || STATUS.offline)[2]; }

// ---- members -------------------------------------------------------------

export function classVar(cls) {
  const k = String(cls || "").toLowerCase().replace(/\s+/g, "-");
  return k ? "var(--cls-" + k + ", var(--color-text))" : "var(--color-text)";
}

export function memberHref(name, tab) {
  return "#/m/" + encodeURIComponent(name) + (tab ? "/" + tab : "");
}

// A member's name in its class colour, linking to its profile, with a dot
// for its state when one is given.
export function member(m, opts) {
  const o = opts || {};
  const dot = m.state ? html`<span class="mdot" style="background:${statusColor(m.state)}" aria-hidden="true"></span>` : "";
  const title = m.state ? (STATUS[m.state] || STATUS.offline)[0] : "";
  return html`<a class="member" href="${memberHref(m.name, o.tab)}" style="color:${classVar(m.cls || m.class)}"${title ? raw(' title="' + esc(title) + '"') : ""}>${dot}${m.name}</a>`;
}

// ---- items ---------------------------------------------------------------

export const ICON_HOST = "https://wow.zamimg.com/images/wow/icons/large/";

export function iconUrl(icon) {
  if (!icon) return "";
  if (/^https:\/\//.test(icon)) return icon;
  return ICON_HOST + String(icon).toLowerCase().replace(/[^a-z0-9_-]/g, "") + ".jpg";
}

// The WotLK item page on Wowhead. Every item name links here; the tooltip
// draws its own lines from our tables and never loads Wowhead's script.
export function wowheadItemUrl(entry) {
  return "https://www.wowhead.com/wotlk/item=" + Number(entry || 0);
}

// An item: icon with a quality ring and the quality-coloured name. Hover or
// focus shows the tooltip on desktop, a tap opens the sheet on phone
// (tooltip.js listens for [data-item]). `mark` is the slot mark shown when the
// item has no icon.
export function item(it) {
  const q = Number.isFinite(Number(it.quality)) ? Number(it.quality) : 1;
  const entry = Number(it.entry || it.id || 0);
  const pic = it.icon
    ? html`<img src="${iconUrl(it.icon)}" alt="" width="18" height="18" loading="lazy" decoding="async">`
    : html`<span class="noicon" aria-hidden="true">${it.mark || ""}</span>`;
  return html`<a class="item q${q}" href="${wowheadItemUrl(entry)}" target="_blank" rel="noopener" data-item="${entry}"${it.name ? raw(' data-name="' + esc(it.name) + '"') : ""}>${pic}<span class="nm">${it.name || "Item " + entry}</span></a>`;
}

// ---- states --------------------------------------------------------------

const STATE_ICON = {
  empty: "ph ph-circle-dashed",
  stale: "ph ph-clock-countdown",
  error: "ph ph-warning-octagon",
  unmeasured: "ph ph-question",
};

export function state(kind, title, body) {
  const role = kind === "error" ? "alert" : "status";
  return html`<div class="state" data-kind="${kind}" role="${role}"><i class="${STATE_ICON[kind] || STATE_ICON.empty}" aria-hidden="true"></i><div><div class="t">${title}</div>${body ? html`<div class="b">${body}</div>` : ""}</div></div>`;
}

export function skeletons(n) {
  const cards = [];
  for (let i = 0; i < (n || 3); i++) cards.push(html`<div class="skeleton"></div>`);
  return html`<div class="skeletons" role="status" aria-busy="true" aria-label="Loading">${cards}</div>`;
}

// What a view draws for one read before it has data: the skeleton while the
// first answer is on its way, "The world did not answer" with Retry when it
// failed and nothing earlier exists. The read's state is readState's, below.
export function pendingRead(read, rows) {
  const st = readState(read);
  if (st === "ready" || st === "refused") return null;
  if (st === "failed") {
    return html`<div class="state" data-kind="error" role="alert"><i class="${STATE_ICON.error}" aria-hidden="true"></i><div><div class="t">The world did not answer</div><div class="b">Nothing has been read yet. <button type="button" class="btn btn-ghost" data-action="retry">Retry</button></div></div></div>`;
  }
  return skeletons(rows || 3);
}

// ---- page furniture ------------------------------------------------------

const PAGE_HEAD_TONES = new Set(["ok", "warn", "bad"]);

function pageHeadBack(back) {
  if (!back) return "";
  if (typeof back === "object" && !(back instanceof Safe) && !Array.isArray(back)) {
    const href = typeof back.href === "string" && (/^#/.test(back.href) || isHttps(back.href)) ? back.href : "";
    if (!href || !back.label) return "";
    return html`<a class="page-head-back" href="${href}"><i class="ph ph-arrow-left" aria-hidden="true"></i>${back.label}</a>`;
  }
  return html`<div class="page-head-back">${back}</div>`;
}

export function pageHead(title, summary, extra, cls) {
  let opts;
  if (title && typeof title === "object" && !(title instanceof Safe) && !Array.isArray(title)) {
    opts = title;
  } else {
    opts = { title, summary, extra, cls };
  }
  const heading = opts.title ?? "";
  const hasRow = Boolean(opts.aside || opts.actions);
  const titleBlock = hasRow
    ? html`<div class="page-head-row"><div class="page-head-title"><h1>${heading}</h1>${opts.aside ? html`<span class="page-head-aside">${opts.aside}</span>` : ""}</div>${opts.actions ? html`<div class="page-head-actions">${opts.actions}</div>` : ""}</div>`
    : html`<h1>${heading}</h1>`;
  const tone = typeof opts.tone === "string" && PAGE_HEAD_TONES.has(opts.tone) ? opts.tone : "";
  const summaryCls = tone ? "summary summary-" + tone : "summary";
  const summaryBlock = opts.summary
    ? (tone
      ? html`<p class="${summaryCls}" data-tone="${tone}">${opts.summary}</p>`
      : html`<p class="summary">${opts.summary}</p>`)
    : "";
  const headerCls = opts.cls ? "page-head " + opts.cls : "page-head";
  return html`<header class="${headerCls}">${pageHeadBack(opts.back)}${titleBlock}${summaryBlock}${opts.extra || ""}</header>`;
}

function clampHeading(level, fallback) {
  const n = Number(level);
  return Number.isFinite(n) ? Math.min(4, Math.max(2, Math.trunc(n))) : fallback;
}

export function sectionHead(idx, title, aside, opts) {
  const lvl = clampHeading(opts && opts.level, 2);
  const idAttr = opts && opts.id ? raw(' id="' + esc(opts.id) + '"') : "";
  return html`<div class="section-head">${idx ? html`<span class="idx">${idx}</span>` : ""}${raw("<h" + lvl)}${idAttr}>${title}${raw("</h" + lvl + ">")}${aside ? html`<span class="aside">${aside}</span>` : ""}</div>`;
}

// A section that arrived as null or as something other than an object is
// not a refusal. It is open, and its body says it was not measured.
export function unmeasuredSection(id, title) {
  return html`<section class="section" id="${id}">${sectionHead("", title)}<details class="fold sv-fold" open><summary><span class="sv-line">Not measured</span></summary><div class="sv-body">${state("unmeasured", "Not measured", "This section has no reading.")}</div></details></section>`;
}

export function cardHead(title, level, cls) {
  const lvl = clampHeading(level, 3);
  const c = cls ? "card-title " + cls : "card-title";
  return html`${raw("<h" + lvl)} class="${c}">${title}${raw("</h" + lvl + ">")}`;
}

export function contextLink(label, context, href, opts) {
  const o = opts || {};
  const cls = o.cls ? raw(' class="' + esc(o.cls) + '"') : "";
  const extra = o.attrs ? raw(Object.entries(o.attrs).map(([k, v]) => {
    const key = String(k).replace(/[^a-z0-9-]/gi, "");
    if (!key || v === false || v === null || v === undefined) return "";
    return v === true ? " " + key : " " + key + '="' + esc(v) + '"';
  }).join("")) : "";
  return html`<a href="${href}"${cls}${extra}>${label}${context ? html`<span class="sr-only"> ${context}</span>` : ""}</a>`;
}

export function responsiveTable(opts) {
  const o = opts || {};
  const cols = o.columns || [];
  const rows = o.rows || [];
  const rh = o.rowHeader === false ? -1 : (Number.isInteger(o.rowHeader) ? o.rowHeader : 0);
  const tCls = ["table", "rt-table", o.cls || ""].filter(Boolean).join(" ");
  const cCls = ["rt-cards", o.cardCls || ""].filter(Boolean).join(" ");
  const wCls = ["rt-wrap", o.wrapCls || ""].filter(Boolean).join(" ");
  const cap = o.caption ? html`<caption class="sr-only">${o.caption}</caption>` : "";
  const head = cols.map((c) => html`<th scope="col"${c.cls ? raw(' class="' + esc(c.cls) + '"') : ""}>${c.label}</th>`);
  const body = rows.map((r) => {
    const cells = Array.isArray(r) ? r : (r.cells || []);
    const rCls = !Array.isArray(r) && r.cls ? raw(' class="' + esc(r.cls) + '"') : "";
    const rAttrs = !Array.isArray(r) && r.attrs ? r.attrs : "";
    return html`<tr${rCls}${rAttrs}>${cells.map((cell, i) => {
      const c = cols[i] || {};
      const cc = c.cellCls || c.cls;
      const clsAttr = cc ? raw(' class="' + esc(cc) + '"') : "";
      return i === rh ? html`<th scope="row"${clsAttr}>${cell}</th>` : html`<td${clsAttr}>${cell}</td>`;
    })}</tr>`;
  });
  const cards = rows.map((r) => {
    const cells = Array.isArray(r) ? r : (r.cells || []);
    const rCls = !Array.isArray(r) && r.cardCls ? " " + r.cardCls : "";
    const rAttrs = !Array.isArray(r) && r.attrs ? r.attrs : "";
    const title = !Array.isArray(r) && r.cardTitle !== undefined ? r.cardTitle : (rh >= 0 ? cells[rh] : "");
    const meta = !Array.isArray(r) && r.cardMeta ? r.cardMeta : "";
    const items = [];
    cells.forEach((cell, i) => {
      const c = cols[i] || {};
      if (c.hideOnCard) return;
      if (!Array.isArray(r) && r.cardTitle === undefined && i === rh) return;
      if (cell === "" || cell === null || cell === undefined) return;
      items.push(html`<div class="rt-pair"><dt>${c.cardLabel || c.label}</dt><dd>${cell}</dd></div>`);
    });
    return html`<li class="card rt-card${rCls}"${rAttrs}>${(title || meta) ? html`<div class="rt-card-head"><span class="rt-card-title">${title}</span>${meta}</div>` : ""}<dl class="rt-dl">${items}</dl></li>`;
  });
  return html`<div class="${wCls}"><table class="${tCls}">${cap}<thead><tr>${head}</tr></thead><tbody>${body}</tbody></table><ul class="${cCls}">${cards}</ul></div>`;
}

// A tab row. `items` are {label, href, current}; the row sticks under the
// header and the phone swipe gesture moves along it.
export function tabs(label, items) {
  return html`<nav class="tabs" aria-label="${label}">${items.map((t) => html`<a href="${t.href}"${t.current ? raw(' aria-current="page"') : ""}>${t.label}</a>`)}</nav>`;
}

export function kpi(label, v, href) {
  const body = html`<span class="v">${v}</span><span class="k">${label}</span>`;
  return href ? html`<a class="kpi" href="${href}">${body}</a>` : html`<div class="kpi">${body}</div>`;
}

// High-contrast overlay control bar for live media tiles and 3D stages.
// `controls` are [{label, icon, title, pressed, cls, id, focus, data}].
export function mediaCtlBar(label, controls, cls) {
  const btns = (controls || []).map((c) => {
    const classes = ["btn", "btn-icon", c.cls || ""].filter(Boolean).join(" ");
    const idAttr = c.id ? raw(' id="' + esc(c.id) + '"') : "";
    const focusAttr = c.focus ? raw(' data-focus="' + esc(c.focus) + '"') : "";
    const pressedAttr = c.pressed !== undefined ? raw(' aria-pressed="' + esc(String(Boolean(c.pressed))) + '"') : "";
    const titleAttr = raw(' title="' + esc(c.title || c.label) + '"');
    const dataAttrs = c.data
      ? raw(Object.entries(c.data).map(([k, v]) => " data-" + String(k).replace(/[^a-z0-9-]/gi, "") + '="' + esc(v) + '"').join(""))
      : "";
    return html`<button type="button" class="${classes}"${idAttr}${focusAttr} aria-label="${c.label}"${titleAttr}${pressedAttr}${dataAttrs}><i class="${c.icon}" aria-hidden="true"></i></button>`;
  });
  return html`<div class="${cls ? "media-ctl-bar " + cls : "media-ctl-bar"}" role="group" aria-label="${label}">${btns}</div>`;
}

// ---- copy buttons --------------------------------------------------------

const COPY_ICON = '<svg class="copy-ic" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';

// A native <button type="button" class="copy-btn"> wrapping a monospace <code>
// preview. `aria-label` includes both the field name and the visible code text
// so keyboard, screen-reader, and voice-control users can target it reliably.
export function copyButton(opts) {
  const o = opts || {};
  const val = String(o.value ?? "");
  const preview = String(o.preview ?? val);
  const label = String(o.label ?? "value");
  const ariaLabel = "Copy " + label + " " + preview;
  const title = o.title || "Copy full " + label;
  return html`<span class="copy-wrap"><button type="button" class="copy-btn" data-copy="${val}" aria-label="${ariaLabel}" title="${title}"><code>${preview}</code>${raw(COPY_ICON)}</button><span class="copy-state" aria-hidden="true"></span></span>`;
}

export function bindCopyButtons(root, opts) {
  if (!root || !root.querySelectorAll) return;
  const o = opts || {};
  const announce = (msg) => {
    const live = o.live
      || (typeof document !== "undefined" && document.querySelector && document.querySelector('[data-slot="clipboard-status"]'))
      || (root.querySelector && root.querySelector('[data-slot="clipboard-status"]'));
    if (!live) return;
    live.textContent = "";
    live.textContent = msg;
  };
  const showState = (btn, ok, msg) => {
    btn.setAttribute("data-copy-state", ok ? "ok" : "error");
    const badge = btn.nextElementSibling;
    if (badge && badge.classList && badge.classList.contains("copy-state")) {
      badge.textContent = msg;
      badge.setAttribute("data-state", ok ? "ok" : "error");
    }
    if (btn._copyTimer && typeof clearTimeout === "function") clearTimeout(btn._copyTimer);
    if (typeof setTimeout === "function") {
      btn._copyTimer = setTimeout(() => {
        btn.removeAttribute("data-copy-state");
        if (badge && badge.classList && badge.classList.contains("copy-state")) {
          badge.textContent = "";
          badge.removeAttribute("data-state");
        }
        btn._copyTimer = 0;
      }, o.resetMs || 2000);
    }
  };
  root.querySelectorAll("button.copy-btn[data-copy]").forEach((btn) => {
    if (btn.getAttribute("data-copy-bound") === "1") return;
    btn.setAttribute("data-copy-bound", "1");
    btn.addEventListener("click", () => {
      const text = btn.getAttribute("data-copy") || "";
      const clip = o.clipboard || (typeof navigator !== "undefined" ? navigator.clipboard : null);
      if (!clip || typeof clip.writeText !== "function") {
        showState(btn, false, "Copy failed");
        announce("Copy failed");
        return;
      }
      Promise.resolve()
        .then(() => clip.writeText(text))
        .then(() => {
          showState(btn, true, "Copied");
          announce("Copied");
        })
        .catch(() => {
          showState(btn, false, "Copy failed");
          announce("Copy failed");
        });
    });
  });
}

// ---- charts --------------------------------------------------------------

// An area sparkline over `values` (numbers, nulls skipped). Width is the
// viewBox; the SVG scales to its container.
export function sparkline(values, opts) {
  const o = Object.assign({ w: 300, h: 56, fit: false, label: "" }, opts || {});
  const pts = (values || []).map((v, i) => [i, v]).filter((p) => p[1] !== null && p[1] !== undefined && isFinite(p[1]));
  if (pts.length < 2) return notMeasured();
  const ys = pts.map((p) => p[1]);
  const hi = Math.max(...ys, o.fit ? -Infinity : 1);
  const lo = o.fit ? Math.min(...ys) : Math.min(...ys, 0);
  const span = hi - lo || 1;
  const n = values.length - 1 || 1;
  const xy = pts.map(([i, v]) => [(i * o.w) / n, o.h - 4 - ((v - lo) / span) * (o.h - 8)]);
  const line = xy.map((p) => p[0].toFixed(1) + "," + p[1].toFixed(1)).join(" ");
  const area = "M" + xy[0][0].toFixed(1) + "," + o.h + " L" + line.replace(/ /g, " L") + " L" + xy[xy.length - 1][0].toFixed(1) + "," + o.h + " Z";
  return html`<svg class="spark" viewBox="0 0 ${o.w} ${o.h}" preserveAspectRatio="none" role="img" aria-label="${o.label}"><path class="area" d="${area}"></path><polyline class="line" points="${line}"></polyline></svg>`;
}

// Bars, one per bin: {label, n, href, median}. Heights scale to the tallest.
export function histogram(bins, opts) {
  const o = opts || {};
  if (!bins || !bins.length) return notMeasured();
  const top = Math.max(1, ...bins.map((b) => b.n || 0));
  const bars = bins.map((b) => {
    const h = Math.max(2, Math.round(((b.n || 0) / top) * 100));
    const cls = b.median ? "median" : "";
    const label = b.label + ": " + plural(b.n || 0, o.unit || "member");
    return b.href
      ? html`<a class="hit" href="${b.href}" aria-label="${label}" title="${label}"><span class="bar ${cls}" style="height:${h}%"></span></a>`
      : html`<span class="bar ${cls}" style="height:${h}%" aria-label="${label}" title="${label}"></span>`;
  });
  const first = bins[0].label, last = bins[bins.length - 1].label;
  const role = bins.some((b) => b.href) ? "group" : "img";
  return html`<div class="histo-scroll" data-no-swipe><div class="histo" role="${role}" aria-label="${o.label || "Distribution"}">${bars}</div></div><div class="histo-axis"><span>${first}</span><span class="histo-read" data-histo-read aria-live="polite"></span><span>${last}</span></div>`;
}

// Return the histogram bar whose horizontal center is nearest to `clientX`.
export function nearestHistoBar(bars, clientX) {
  let best = null;
  let bestDist = Infinity;
  for (const bar of bars || []) {
    const rect = bar.getBoundingClientRect();
    const mid = (rect.left + rect.right) / 2;
    const dist = Math.abs(clientX - mid);
    if (dist < bestDist) {
      bestDist = dist;
      best = bar;
    }
  }
  return best;
}

// On narrow touch charts, show the nearest bar's value on tap without widening
// strips into neighbors; a second tap on the active bar follows its link.
export function bindHistogram(root) {
  if (!root || !root.querySelectorAll) return;
  const isTouch = () => typeof window !== "undefined" && window.matchMedia && window.matchMedia("(pointer: coarse)").matches;
  root.querySelectorAll(".histo").forEach((el) => {
    const wrap = el.parentElement && el.parentElement.classList && el.parentElement.classList.contains("histo-scroll")
      ? el.parentElement
      : el;
    const axis = wrap.nextElementSibling;
    const read = axis && axis.querySelector ? axis.querySelector("[data-histo-read]") : null;
    if (!read) return;
    el.addEventListener("click", (e) => {
      const bars = [...el.querySelectorAll("a.hit, span.bar")];
      const bar = nearestHistoBar(bars, e.clientX);
      if (!bar) return;
      const label = bar.getAttribute("aria-label") || "";
      read.textContent = label;
      const touch = e.pointerType === "touch" || isTouch();
      if (touch && bar.tagName === "A" && bar.getAttribute("data-active") !== "true") {
        e.preventDefault();
        bars.forEach((b) => b.removeAttribute("data-active"));
        bar.setAttribute("data-active", "true");
      }
    });
  });
}

// ---- forms and filters ---------------------------------------------------

// A stacked filter input with a persistent visible <label for="..."> above the
// search box so narrow viewports do not crowd and the label stays visible while
// typing. `opts`: { id, label, value, placeholder, icon, cls, attrs }.
export function filterField(opts) {
  const o = opts || {};
  const id = o.id || "filter-field";
  const cls = ["filter-field", o.cls || ""].filter(Boolean).join(" ");
  const icon = o.icon ? html`<i class="${o.icon}" aria-hidden="true"></i>` : "";
  const extraAttrs = o.attrs
    ? raw(Object.entries(o.attrs).map(([k, v]) => {
      const key = String(k).replace(/[^a-z0-9-]/gi, "");
      if (!key || v === false || v === null || v === undefined) return "";
      if (v === true) return " " + key;
      return " " + key + '="' + esc(v) + '"';
    }).join(""))
    : "";
  const ph = o.placeholder ? raw(' placeholder="' + esc(o.placeholder) + '"') : "";
  const val = raw(' value="' + esc(o.value || "") + '"');
  return html`<div class="${cls}"><label class="field-label" for="${id}">${o.label}</label><span class="filter-field-wrap${o.icon ? " has-icon" : ""}">${icon}<input class="input" id="${id}" type="search"${ph}${val}${extraAttrs}></span></div>`;
}

// A form field with explicit <label for="...">, required semantics, deterministic
// hint/error IDs, aria-invalid on error, and aria-describedby linking error and
// hint text. `opts`: { id, label, required, hint, error, cls, control }.
export function formField(opts) {
  const o = opts || {};
  const id = o.id;
  const hintId = o.hint ? id + "-hint" : "";
  const errorId = id + "-error";
  const hasError = !!o.error;
  const describedBy = [hasError ? errorId : "", hintId].filter(Boolean).join(" ");
  const cls = ["form-field", o.cls || ""].filter(Boolean).join(" ");
  const reqMark = o.required ? html`<span class="field-req" aria-hidden="true">*</span>` : "";
  const ariaParts = [];
  if (o.required) ariaParts.push(' required aria-required="true"');
  if (hasError) ariaParts.push(' aria-invalid="true"');
  if (describedBy) ariaParts.push(' aria-describedby="' + esc(describedBy) + '"');
  if (hintId) ariaParts.push(' data-hint-id="' + esc(hintId) + '"');
  ariaParts.push(' data-error-id="' + esc(errorId) + '"');
  const controlHtml = typeof o.control === "function"
    ? o.control({ id, hintId, errorId, describedBy, attrs: raw(ariaParts.join("")) })
    : o.control;
  return html`<div class="${cls}"><label class="field-label" for="${id}">${o.label}${reqMark}</label>${controlHtml}<p class="field-error" id="${errorId}" data-field-error="${id}"${hasError ? raw(' role="alert"') : raw(" hidden")}>${o.error || ""}</p>${o.hint ? html`<span class="field-hint" id="${hintId}">${o.hint}</span>` : ""}</div>`;
}

// ---- the state of a read ---------------------------------------------------
// The one decision every view and read model takes about a read from api.js
// ({data, error, ...}), so pendingRead and the models never disagree.
//
//   loading   nothing has answered yet
//   failed    nothing has answered and the last ask failed
//   refused   the server answered, but with no payload or an error body
//   ready     a payload to draw (kept even while a later poll fails)

let statusTimer = null;
let statusRepeatTimer = null;

export function clearStatusAnnouncement() {
  if (statusTimer !== null) { clearTimeout(statusTimer); statusTimer = null; }
  if (statusRepeatTimer !== null) { clearTimeout(statusRepeatTimer); statusRepeatTimer = null; }
}

export function announceStatus(message, opts) {
  clearStatusAnnouncement();
  const text = String(message || "").trim();
  if (!text || typeof document === "undefined" || !document.querySelector) return;
  const emit = () => {
    statusTimer = null;
    const el = document.querySelector('[data-slot="live-status"]');
    if (!el) return;
    if (el.textContent === text) {
      el.textContent = "";
      statusRepeatTimer = setTimeout(() => {
        statusRepeatTimer = null;
        el.textContent = text;
      }, 20);
    } else {
      el.textContent = text;
    }
  };
  const delay = opts && opts.immediate ? 0 : (opts && Number.isFinite(opts.delay) ? opts.delay : 250);
  if (delay <= 0) emit();
  else statusTimer = setTimeout(emit, delay);
}

export function readState(read) {
  if (!read || read.data === undefined) return read && read.error ? "failed" : "loading";
  if (read.data === null || read.data.error) return "refused";
  return "ready";
}

export function ready(read) { return readState(read) === "ready"; }
