// The world map, drawn as SVG from shapes.json (zone paths, coast, label
// anchors and `room`), with the characters placed from /api/map.
//
// Positions: the map server converts a character's world coordinates into
// fractions of its continent's bounds from zones.json (transform.py, the same
// conversion the classic page draws with), and sends them as `u` and `v`.
// shapes.json is drawn in a 1000-wide frame at the continent's true aspect,
// so a dot sits at (u * 1000, v * 1000 * aspect), exactly where the classic
// page's canvas puts it. A character is never placed at a zone's centre,
// except as a fallback that is labeled as one (see fallbackDots).

import { esc } from "../../ui.js";

export const CONTINENT = { kal: "1", ek: "0" };
const W = 1000;
const CITY_A = { "Stormwind City": 1, Ironforge: 1, Darnassus: 1 };
const CITY_H = { Orgrimmar: 1, Undercity: 1, "Thunder Bluff": 1 };
const CONTESTED = {
  "Stranglethorn Vale": 1, Tanaris: 1, "Thousand Needles": 1, "Hillsbrad Foothills": 1,
  "Arathi Highlands": 1, Desolace: 1, Ashenvale: 1, "Stonetalon Mountains": 1,
  "Dustwallow Marsh": 1, Feralas: 1, Badlands: 1, "Swamp Of Sorrows": 1,
  "Alterac Mountains": 1, Azshara: 1,
};
export const GHOST = "#9aa4b8";
export const MATE = "#d9c79c";
export const STUCK = "#f59e0b";
const MEMBER_LABEL_STROKE = 3;
const ZONE_LABEL_STROKE = 2.4;

const views = new Map(); // map key -> viewBox, kept across redraws
const clickGuards = new WeakMap(); // map element -> its current gesture's click guard
const mapStates = new WeakMap(); // map element -> { key, compact, pinned, clearPin }

function stateOf(boxEl, o) {
  let st = mapStates.get(boxEl);
  if (!st) {
    st = { key: o.key, compact: !!o.compact, pinned: null, clearPin: null };
    mapStates.set(boxEl, st);
  } else if (st.key !== o.key) {
    st.key = o.key;
    st.pinned = null;
  }
  return st;
}

function mix(hex, toward, t) {
  const a = parseInt(hex.slice(1), 16), b = parseInt(toward.slice(1), 16);
  const c = [16, 8, 0].map((sh) => Math.round(((a >> sh) & 255) * (1 - t) + ((b >> sh) & 255) * t));
  return "#" + c.map((v) => v.toString(16).padStart(2, "0")).join("");
}

function n(v) { return Number(v) || 0; }
function f1(v) { return v.toFixed(1); }

// The zone a /api/map zone name (compact, "BurningSteppes") is drawn as.
export function zoneIndex(shape) {
  const by = new Map();
  (shape ? shape.zones : []).forEach((z) => {
    by.set(z.name, z);
    by.set(String(z.label).replace(/[^a-z]/gi, "").toLowerCase(), z);
  });
  return (name) => by.get(name) || by.get(String(name || "").replace(/[^a-z]/gi, "").toLowerCase()) || null;
}

export function zoneLabel(shape, name) {
  const z = zoneIndex(shape)(name);
  return z ? z.label : name;
}

// /api/map dot -> SVG point on this continent.
export function place(shape, dot) {
  return { x: n(dot.u) * W, y: n(dot.v) * W * n(shape.aspect) };
}

// A viewBox around `points`, padded, inside the continent.
export function around(shape, points, compact) {
  const H = W * n(shape.aspect);
  if (!points.length) return null;
  const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2;
  const tall = compact ? (Math.max(...ys) - Math.min(...ys) + 160) / 0.7 : 0;
  const w = Math.max(compact ? 420 : 600, Math.max(...xs) - Math.min(...xs) + 160, tall);
  const h = w * (compact ? 0.7 : 1.1);
  return clamp([cx - w / 2, cy - h / 2, w, h], H);
}

function clamp(vb, H) {
  let [x, y, w, h] = vb;
  w = Math.min(W, w); h = Math.min(H, h);
  x = Math.min(Math.max(0, x), W - w);
  y = Math.min(Math.max(0, y), H - h);
  return [x, y, w, h];
}

function zoneRows(C, ppu, px) {
  return C.zones.map((z) => {
    const city = String(z.city) === "True" || z.city === true;
    const room = n(z.room) || 20;
    const tint = CITY_A[z.label] ? "#b8b49a" : CITY_H[z.label] ? "#c9a488" : mix(z.fill || "#c8b487", "#c9b184", 0.55);
    const fs = px(city ? 12 : Math.max(12, Math.min(13, room * ppu * 0.32)));
    const show = room * ppu >= (city ? 16 : 12);
    return { z, city, room, tint, fs, show, cx: n(z.cx), cy: n(z.cy) };
  });
}

function labelBox(cx, cy, fs, text, anchor, stroke) {
  const fontSize = Number(f1(fs));
  // The Georgia/serif stack can paint wide letters close to a full em.
  // Allow for letter spacing, the painted outline and SVG rounding too.
  const w = fontSize * 1.05 * text.length;
  const pad = Number(f1(stroke)) / 2 + 0.1;
  const x0 = anchor === "middle" ? cx - w / 2 : anchor === "end" ? cx - w : cx;
  return [x0 - pad, cy - fontSize * 0.9 - pad, x0 + w + pad, cy + fontSize * 0.3 + pad];
}

function overlaps(placed, b) {
  return placed.some((p) => b[0] < p[2] && b[2] > p[0] && b[1] < p[3] && b[3] > p[1]);
}

// Greedy label fitting: member labels first, then cities, then by room.
// Every label is fitted to the viewBox before it is placed: a zone label
// shifts until its box is inside, a member label that would run off the
// right edge flips to end anchored (it ends where it used to start), and
// a label that cannot fit is dropped. A missing label beats a clipped
// one, on this page and on the Now minimaps that share this code. The
// fitting is written onto the rows (anchor, tx, ty, labeled) for
// labelSvg to read; the return is the set of zone labels shown.
function fitLabels(zones, dots, vb, px) {
  const vx = vb[0], vy = vb[1], right = vx + vb[2], bottom = vy + vb[3];
  const placed = [];
  const memberStroke = px(MEMBER_LABEL_STROKE);
  dots.filter((d) => d.labeled).forEach((d) => {
    let b = labelBox(d.lx, d.ly, d.fs, d.label, "start", memberStroke);
    if (b[2] > right) {
      d.anchor = "end";
      b = labelBox(d.lx, d.ly, d.fs, d.label, "end", memberStroke);
    } else if (b[0] < vx) {
      const shift = vx - b[0];
      d.lx += shift;
      b = [vx, b[1], b[2] + shift, b[3]];
    }
    if (b[0] < vx || b[2] > right || b[1] < vy || b[3] > bottom) { d.labeled = false; return; }
    placed.push(b);
  });
  dots.forEach((d) => placed.push([d.x - d.r, d.y - d.r, d.x + d.r, d.y + d.r]));
  const order = zones.filter((z) => z.show).sort((a, b) => (Number(b.city) - Number(a.city)) || (b.room - a.room));
  const shown = new Set();
  const zoneStroke = px(ZONE_LABEL_STROKE);
  order.forEach((z) => {
    const b = labelBox(z.cx, z.cy, z.fs, z.z.label, "middle", zoneStroke);
    if (b[2] <= vx || b[0] >= right || b[3] <= vy || b[1] >= bottom) return;
    if (b[2] - b[0] > vb[2] || b[3] - b[1] > vb[3]) return;
    const dx = b[0] < vx ? vx - b[0] : b[2] > right ? right - b[2] : 0;
    const dy = b[1] < vy ? vy - b[1] : b[3] > bottom ? bottom - b[3] : 0;
    const shifted = [b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy];
    if (!overlaps(placed, shifted)) {
      z.tx = z.cx + dx;
      z.ty = z.cy + dy;
      placed.push(shifted);
      shown.add(z.z.label);
    }
  });
  return shown;
}

function stuckText(d) {
  if (!d.stuck) return "";
  return d.stuckFor ? " (stuck " + d.stuckFor + ")" : " (stuck)";
}

function dotRows(dots, ppu, px) {
  return dots.map((d) => {
    const r = px(d.family ? 5.5 : 3.2);
    const label = d.name + stuckText(d) + (d.ghost ? " (ghost)" : "") + (d.fallback ? " (zone centre, position not read)" : "");
    return Object.assign({}, d, {
      r, label, fs: px(12), lx: d.x - px(10), ly: d.y - r - px(5),
      labeled: d.head || d.stuck || d.fallback || (d.family && ppu > 0.9),
    });
  });
}

function dotSvg(d, px, linked) {
  const c = esc(d.color);
  const ring = d.fallback
    ? `<circle cx="${f1(d.x)}" cy="${f1(d.y)}" r="${f1(d.r)}" fill="none" stroke="${c}" stroke-width="${f1(px(2))}" stroke-dasharray="${f1(px(2))} ${f1(px(2))}"></circle>`
    : `<circle cx="${f1(d.x)}" cy="${f1(d.y)}" r="${f1(d.r * 2.2)}" fill="${c}" fill-opacity=".25"></circle><circle cx="${f1(d.x)}" cy="${f1(d.y)}" r="${f1(d.r)}" fill="${c}" stroke="#1a1208" stroke-width="${f1(px(1.5))}"></circle>`;
  const stuckRing = d.stuck
    ? `<circle class="wm-stuck-ring" cx="${f1(d.x)}" cy="${f1(d.y)}" r="${f1(d.r + px(4.5))}" fill="none" stroke="${STUCK}" stroke-width="${f1(px(2.5))}" stroke-opacity=".9"></circle>`
    : "";
  const hit = `<circle cx="${f1(d.x)}" cy="${f1(d.y)}" r="${f1(px(22))}" fill="transparent"></circle>`;
  const cls = d.stuck ? "wm-dot is-stuck" : "wm-dot";
  if (!linked) return `<g class="${cls}">${stuckRing}${ring}</g>`;
  return `<a class="${cls}" href="#/m/${encodeURIComponent(d.name)}" aria-label="${esc(d.label)}">${hit}${stuckRing}${ring}</a>`;
}

function labelSvg(zones, shown, dots, px) {
  const zl = zones.filter((z) => shown.has(z.z.label)).map((z) =>
    `<text x="${f1(z.tx === undefined ? z.cx : z.tx)}" y="${f1(z.ty === undefined ? z.cy : z.ty)}" text-anchor="middle" class="wm-zl${z.city ? " city" : ""}" font-size="${f1(z.fs)}" stroke-width="${f1(px(ZONE_LABEL_STROKE))}">${esc(z.z.label)}</text>`);
  const dl = dots.filter((d) => d.labeled).map((d) =>
    `<text x="${f1(d.lx)}" y="${f1(d.ly)}"${d.anchor === "end" ? ' text-anchor="end"' : ""} class="wm-dl" font-size="${f1(d.fs)}" stroke-width="${f1(px(MEMBER_LABEL_STROKE))}">${esc(d.label)}</text>`);
  return `<g class="wm-labels" aria-hidden="true">${zl.join("")}${dl.join("")}</g>`;
}

// A cluster of dots too close together to tap apart: one badge with the
// count, drawn at the members' centre. The badge's index is its place in
// the draw's cluster list, which the tap handler zooms to.
function clusterSvg(c, i, px) {
  const hasStuck = c.stuck > 0;
  const stroke = hasStuck ? STUCK : "#e8d9b0";
  const strokeWidth = hasStuck ? px(2.5) : px(1.5);
  const badge = `<circle cx="${f1(c.x)}" cy="${f1(c.y)}" r="${f1(px(13))}" fill="#2a1f0e" stroke="${stroke}" stroke-width="${f1(strokeWidth)}"></circle>`
    + `<text x="${f1(c.x)}" y="${f1(c.y)}" text-anchor="middle" dominant-baseline="central" class="wm-cluster-n" font-size="${f1(px(12))}">${c.names.length}</text>`;
  const stuckNote = hasStuck ? ` (${c.stuck} stuck)` : "";
  return `<g class="wm-cluster${hasStuck ? " is-stuck" : ""}" data-cluster="${i}" role="button" tabindex="0" aria-label="${c.names.length} characters here${stuckNote}: ${esc(c.names.join(", "))}"><circle cx="${f1(c.x)}" cy="${f1(c.y)}" r="${f1(px(22))}" fill="transparent"></circle>${badge}</g>`;
}

function observerSvg(observer, px) {
  const { name, x, y } = observer;
  const label = esc(name + " (observer)");
  const r = px(5);
  const points = [[x, y-r], [x+r, y], [x, y+r], [x-r, y]].map((p) => p.map(f1).join(",")).join(" ");
  return `<a class="wm-observer" href="#/m/${encodeURIComponent(name)}" aria-label="${label}"><title>${label}</title><polygon points="${points}" fill="#9fd0e0" stroke="#1a1208" stroke-width="${f1(px(1.5))}"></polygon></a>`;
}

function svgMarkup(o, vb, ppu, grouped, pinned) {
  const C = o.shape, id = o.key.replace(/[^a-z0-9]/gi, "");
  const px = (v) => v / ppu;
  const zones = zoneRows(C, ppu, px);
  const rows = dotRows(o.dots, ppu, px);
  // The full map clusters dots that sit within 44 screen px of each
  // other; a minimap is a family's own picture and keeps every dot. The
  // grouping is computed once per draw by the caller and passed in, so
  // the badges drawn and the tap handler's clusters cannot diverge.
  let dots = rows, clusters = [];
  if (!o.compact) {
    const g = grouped || clusterDots(rows, ppu);
    const singleNames = new Set(g.singles.map((d) => d.name));
    dots = rows.filter((r) => singleNames.has(r.name));
    clusters = g.clusters;
  }
  const shown = fitLabels(zones, dots, vb, px);
  const useFilters = !o.compact;
  const coast = (C.coast || []).map((d) => `<path d="${esc(d)}" fill="none" stroke="#9fd0e0" stroke-opacity=".22" stroke-width="18"${useFilters ? ` filter="url(#wmg${id})"` : ""}></path>`).join("")
    + (C.coast || []).map((d) => `<path d="${esc(d)}" fill="#b49c6c" stroke="#3b2c17" stroke-width="2.4"></path>`).join("");
  const zonePaths = zones.map((z) => {
    const interactive = o.compact
      ? ""
      : ` tabindex="0" role="button" aria-label="${esc(z.z.label)}" aria-pressed="${pinned === z.z.name ? "true" : "false"}"`;
    return `<path class="wm-zone" data-zone="${esc(z.z.name)}"${interactive} d="${esc(z.z.d)}" fill="${z.tint}"${CONTESTED[z.z.label] ? ' stroke-dasharray="5 4"' : ""}></path>`;
  }).join("");
  const defs = useFilters
    ? `<defs><filter id="wmt${id}" x="-5%" y="-5%" width="110%" height="110%"><feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="7" result="n"></feTurbulence><feColorMatrix in="n" type="saturate" values="0" result="g"></feColorMatrix><feComponentTransfer in="g" result="t"><feFuncA type="linear" slope="0.18"></feFuncA></feComponentTransfer><feComposite in="t" in2="SourceGraphic" operator="in" result="tex"></feComposite><feMerge><feMergeNode in="SourceGraphic"></feMergeNode><feMergeNode in="tex"></feMergeNode></feMerge></filter><filter id="wmg${id}"><feGaussianBlur stdDeviation="6"></feGaussianBlur></filter></defs>`
    : "";
  const zoneGroup = useFilters ? `<g filter="url(#wmt${id})">${zonePaths}</g>` : `<g>${zonePaths}</g>`;
  const svgTab = o.compact ? "" : ' tabindex="0"';
  return `<svg class="wm-svg"${svgTab} viewBox="${vb.map(f1).join(" ")}" preserveAspectRatio="xMidYMid meet" role="group" aria-label="${esc(C.name + " map with " + o.dots.length + " characters marked")}">`
    + defs + coast + zoneGroup + labelSvg(zones, shown, dots, px)
    + (o.observers || []).map((observer) => observerSvg(observer, px)).join("")
    + dots.map((d) => dotSvg(d, px, !o.compact)).join("")
    + clusters.map((c, i) => clusterSvg(c, i, px)).join("") + `</svg>`;
}

function chromeHead(o, statusText) {
  const live = o.compact ? "" : ' role="status" aria-live="polite" aria-atomic="true"';
  return `<div class="wm-title"><span class="wm-name">${esc(o.shape.name)}</span><span class="wm-hover" data-hover${live}>${esc(statusText)}</span></div>`;
}

function chromeControls() {
  return `<div class="wm-controls">`
    + `<div class="wm-zoom"><button type="button" class="wm-btn" data-zoom="in" aria-label="Zoom in"><i class="ph ph-plus" aria-hidden="true"></i></button><button type="button" class="wm-btn" data-zoom="out" aria-label="Zoom out"><i class="ph ph-minus" aria-hidden="true"></i></button><button type="button" class="wm-btn" data-zoom="reset" aria-label="Reset view"><i class="ph ph-arrows-in" aria-hidden="true"></i></button></div>`
    + `<div class="wm-pan" role="group" aria-label="Pan map"><button type="button" class="wm-btn wm-pan-up" data-pan="up" aria-label="Pan up"><i class="ph ph-caret-up" aria-hidden="true"></i></button><button type="button" class="wm-btn wm-pan-left" data-pan="left" aria-label="Pan left"><i class="ph ph-caret-left" aria-hidden="true"></i></button><button type="button" class="wm-btn wm-pan-right" data-pan="right" aria-label="Pan right"><i class="ph ph-caret-right" aria-hidden="true"></i></button><button type="button" class="wm-btn wm-pan-down" data-pan="down" aria-label="Pan down"><i class="ph ph-caret-down" aria-hidden="true"></i></button></div>`
    + `</div>`;
}

function chromeLegend() {
  return `<div class="wm-legend" aria-hidden="true"><span><span class="wm-key fam"></span>family</span><span><span class="wm-key mate"></span>guildmate</span><span><span class="wm-key stuck"></span>stuck</span><span><span class="wm-key fall"></span>position not read</span><span>dashed: contested</span></div>`;
}

function mountMarkup(o, svg, statusText) {
  const stage = `<div class="wm-stage" data-map-stage>${svg}</div>`;
  if (o.compact) return stage + chromeHead(o, statusText);
  // Controls precede the SVG stage in DOM order so keyboard users reach
  // zoom and pan buttons before stepping through SVG zones and markers.
  return chromeHead(o, statusText) + chromeControls() + stage + chromeLegend();
}

function mapSignature(o, vb, ppu) {
  const dots = (o.dots || []).map((d) => [d.name, f1(d.x), f1(d.y), d.color, d.ghost ? 1 : 0, d.fallback ? 1 : 0, d.stuck ? 1 : 0, d.stuckFor || ""]);
  const observers = (o.observers || []).map((d) => [d.name, f1(d.x), f1(d.y)]);
  return JSON.stringify([o.key, o.shape && o.shape.name, !!o.compact, vb.map(f1), f1(ppu), o.summary || "", dots, observers]);
}

function pixelsPerUnit(vb, width, height) {
  return Math.min(width / vb[2], height / vb[3]);
}

// Point a drawn map at a new viewBox: the next draw under this key uses
// it. The map page's family chips centre on a family this way.
export function setView(key, shape, vb) {
  views.set(key, clamp(vb, W * n(shape.aspect)));
}

// Draw (or redraw) the map into `boxEl`. `o`: {key, shape, dots, observers?, compact,
// focus: viewBox | null, summary, whoIn(zoneName) -> text}.
export function draw(boxEl, o) {
  const H = W * n(o.shape.aspect);
  const full = [0, 0, W, H];
  let vb = views.get(o.key) || o.focus || full;
  let clustersNow = [];
  const st = stateOf(boxEl, o);
  const statusText = () => (st.pinned ? (o.whoIn ? o.whoIn(st.pinned) : st.pinned) : (o.summary || ""));
  const paint = () => {
    const ppu = pixelsPerUnit(vb, boxEl.clientWidth || 600, boxEl.clientHeight || 500);
    // The grouping is refreshed even on a signature hit: draw() rebinds
    // the tap handler on every call, and it reads this list.
    const grouped = o.compact ? null : clusterDots(o.dots, ppu);
    clustersNow = grouped ? grouped.clusters : [];
    const sig = mapSignature(o, vb, ppu);
    if (typeof boxEl.getAttribute === "function" && boxEl.getAttribute("data-map-sig") === sig && boxEl.querySelector("svg")) {
      return;
    }
    if (typeof boxEl.setAttribute === "function") boxEl.setAttribute("data-map-sig", sig);
    const svg = svgMarkup(o, vb, ppu, grouped, st.pinned);
    const stage = typeof boxEl.querySelector === "function" ? boxEl.querySelector("[data-map-stage]") : null;
    if (stage && st.compact === !!o.compact) {
      // Keep chrome (controls and live status region) mounted across redraws
      // so keyboard focus stays on active buttons and assistive tech observes
      // live-region updates in place.
      // nosemgrep: elder-js-unescaped-html-sink -- svgMarkup escapes all dynamic values with esc()
      stage.innerHTML = svg;
      const nameEl = boxEl.querySelector(".wm-name");
      if (nameEl) nameEl.textContent = o.shape.name;
      const line = boxEl.querySelector("[data-hover]");
      if (line) line.textContent = statusText();
    } else {
      st.compact = !!o.compact;
      // nosemgrep: elder-js-unescaped-html-sink -- mountMarkup escapes all dynamic values with esc()
      boxEl.innerHTML = mountMarkup(o, svg, statusText());
    }
    bindHover(boxEl, o, st);
  };
  paint();
  if (o.compact) return;
  const set = (v, repaint) => {
    vb = clamp(v, H);
    views.set(o.key, vb);
    if (repaint) paint();
    else {
      const svg = boxEl.querySelector("svg");
      if (svg) svg.setAttribute("viewBox", vb.map(f1).join(" "));
    }
  };
  const zoomBy = (k) => {
    const [x, y, w, h] = vb;
    const nw = Math.min(W, Math.max(180, w * k)), nh = nw * (h / w);
    set([x + (w - nw) / 2, y + (h - nh) / 2, nw, nh], true);
  };
  const panBy = (dxFrac, dyFrac) => {
    const [x, y, w, h] = vb;
    set([x + w * dxFrac, y + h * dyFrac, w, h], false);
  };
  const focusAfterCluster = (names) => {
    const root = (typeof boxEl.querySelector === "function" && boxEl.querySelector("[data-map-stage]")) || boxEl;
    let target = null;
    if (typeof root.querySelectorAll === "function" && names && names.length) {
      const wanted = new Set(names.map((nm) => "#/m/" + encodeURIComponent(nm)));
      for (const dot of root.querySelectorAll(".wm-dot")) {
        if (wanted.has(dot.getAttribute && dot.getAttribute("href"))) {
          target = dot;
          break;
        }
      }
    }
    target = target
      || (typeof root.querySelector === "function" && (root.querySelector(".wm-dot") || root.querySelector(".wm-cluster") || root.querySelector(".wm-svg")));
    if (target && typeof target.focus === "function") target.focus();
  };
  const expandCluster = (cg, restoreFocus) => {
    const c = clustersNow[Number(cg.getAttribute("data-cluster"))];
    if (!c) return;
    const wasFocused = restoreFocus || (typeof document !== "undefined" && document.activeElement === cg);
    // Zoom to the members' bounds, with room around them.
    const span = Math.max(c.x1 - c.x0, (c.y1 - c.y0) * (vb[2] / vb[3]));
    const w = Math.min(vb[2], Math.max(220, span + 160));
    const h = w * (vb[3] / vb[2]);
    set([(c.x0 + c.x1) / 2 - w / 2, (c.y0 + c.y1) / 2 - h / 2, w, h], true);
    if (wasFocused) focusAfterCluster(c.names);
  };
  const PAN_DIRS = { up: [0, -0.2], down: [0, 0.2], left: [-0.2, 0], right: [0.2, 0] };
  boxEl.onclick = (e) => {
    const b = e.target.closest("[data-zoom]");
    if (b) {
      const z = b.getAttribute("data-zoom");
      if (z === "in") zoomBy(0.7); else if (z === "out") zoomBy(1.4); else set(full, true);
      return;
    }
    const p = e.target.closest("[data-pan]");
    if (p) {
      const dir = PAN_DIRS[p.getAttribute("data-pan")];
      if (dir) panBy(dir[0], dir[1]);
      return;
    }
    const cg = e.target.closest("[data-cluster]");
    if (cg) expandCluster(cg, false);
  };
  boxEl.onkeydown = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "ArrowUp") { e.preventDefault(); panBy(0, -0.2); return; }
    if (e.key === "ArrowDown") { e.preventDefault(); panBy(0, 0.2); return; }
    if (e.key === "ArrowLeft") { e.preventDefault(); panBy(-0.2, 0); return; }
    if (e.key === "ArrowRight") { e.preventDefault(); panBy(0.2, 0); return; }
    if (e.key === "+" || e.key === "=") { e.preventDefault(); zoomBy(0.7); return; }
    if (e.key === "-" || e.key === "_") { e.preventDefault(); zoomBy(1.4); return; }
    if (e.key === "0" || e.key === "Home") { e.preventDefault(); set(full, true); return; }
    if (e.key === "Escape") {
      if (st.clearPin && st.clearPin()) e.preventDefault();
      return;
    }
    if (e.key === "Enter" || e.key === " ") {
      const cg = e.target && e.target.closest && e.target.closest("[data-cluster]");
      if (cg) {
        e.preventDefault();
        expandCluster(cg, true);
      }
    }
  };
  boxEl.onwheel = (e) => { e.preventDefault(); zoomBy(e.deltaY > 0 ? 1.15 : 0.87); };
  bindPanZoom(boxEl, () => vb, (v, repaint) => set(v, repaint));
}

function bindHover(boxEl, o, st) {
  const line = boxEl.querySelector("[data-hover]");
  const svg = boxEl.querySelector("svg");
  if (!line || !svg) return;
  const state = st || stateOf(boxEl, o);
  // A tapped or keyboard-activated zone pins its who-is-here line: touch and
  // keyboard users have no hover to hold it open. Tapping the bare map,
  // toggling the zone again, or pressing Escape lets go.
  const show = (name) => { line.textContent = o.whoIn ? o.whoIn(name) : name; };
  const syncPressed = () => {
    if (typeof svg.querySelectorAll !== "function") return;
    for (const z of svg.querySelectorAll("[data-zone]")) {
      z.setAttribute("aria-pressed", z.getAttribute("data-zone") === state.pinned ? "true" : "false");
    }
  };
  state.clearPin = () => {
    if (!state.pinned) return false;
    state.pinned = null;
    line.textContent = o.summary || "";
    syncPressed();
    return true;
  };
  svg.addEventListener("pointerover", (e) => {
    if (state.pinned) return;
    const p = e.target.closest && e.target.closest("[data-zone]");
    if (p) show(p.getAttribute("data-zone"));
  });
  svg.addEventListener("pointerleave", () => { if (!state.pinned) line.textContent = o.summary || ""; });
  svg.addEventListener("focusin", (e) => {
    if (state.pinned) return;
    const p = e.target && e.target.closest && e.target.closest("[data-zone]");
    if (p) show(p.getAttribute("data-zone"));
  });
  svg.addEventListener("focusout", () => { if (!state.pinned) line.textContent = o.summary || ""; });
  svg.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const p = e.target && e.target.closest && e.target.closest("[data-zone]");
    if (!p) return;
    e.preventDefault();
    const name = p.getAttribute("data-zone");
    if (state.pinned === name) {
      state.pinned = null;
      line.textContent = o.summary || "";
    } else {
      state.pinned = name;
      show(name);
    }
    syncPressed();
    if (typeof p.setAttribute === "function") {
      p.setAttribute("aria-pressed", state.pinned === name ? "true" : "false");
    }
  });
  svg.addEventListener("click", (e) => {
    const p = e.target.closest && e.target.closest("[data-zone]");
    if (p) {
      state.pinned = p.getAttribute("data-zone");
      show(state.pinned);
      syncPressed();
      if (typeof p.setAttribute === "function") p.setAttribute("aria-pressed", "true");
      return;
    }
    const onDot = e.target.closest && (e.target.closest(".wm-dot") || e.target.closest("[data-cluster]"));
    if (!onDot) {
      state.pinned = null;
      line.textContent = o.summary || "";
      syncPressed();
    }
  });
}

// SVG uses xMidYMid meet: remove the letterboxing before converting from
// client coordinates to viewBox units.
function svgOffset(vb, cx, cy, rect) {
  const ppu = pixelsPerUnit(vb, rect.width, rect.height);
  const left = rect.left + (rect.width - vb[2] * ppu) / 2;
  const top = rect.top + (rect.height - vb[3] * ppu) / 2;
  return [(cx - left) / ppu, (cy - top) / ppu];
}

function svgPoint(vb, cx, cy, rect) {
  const [x, y] = svgOffset(vb, cx, cy, rect);
  return [vb[0] + x, vb[1] + y];
}

// The viewBox of width `w` (aspect kept) that puts map point `at` under
// the client point (cx, cy).
function anchored(vb, w, at, cx, cy, rect) {
  const h = w * (vb[3] / vb[2]);
  const [x, y] = svgOffset([0, 0, w, h], cx, cy, rect);
  return [at[0] - x, at[1] - y, w, h];
}

// One pointer pans, two pinch (the zoom stays anchored at the pinch
// midpoint), and a double tap zooms at the tap point. A pan starts only
// after 5px of movement, so a tap on a dot still opens it.
function bindPanZoom(boxEl, getVb, setVb) {
  const pointers = new Map();
  let drag = null;
  let pinch = null;
  let dragged = false;
  let lastTap = null;
  const svgOf = () => boxEl.querySelector("svg");
  const panFrom = (x, y, id, moved) => {
    const vb = getVb().slice();
    const rect = svgOf()?.getBoundingClientRect() || { width: 600, height: 500 };
    return { x, y, vb, ppu: pixelsPerUnit(vb, rect.width, rect.height), moved, id };
  };
  boxEl.onpointerdown = (e) => {
    if (e.target.closest("[data-zoom]") || e.target.closest("[data-pan]")) return;
    const svg = svgOf();
    if (!svg) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    dragged = false;
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const rect = svg.getBoundingClientRect();
      const mid = [(a.x + b.x) / 2, (a.y + b.y) / 2];
      pinch = { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, vb: getVb().slice(), rect, at: svgPoint(getVb(), mid[0], mid[1], rect) };
      drag = null;
    } else if (pointers.size === 1) {
      drag = panFrom(e.clientX, e.clientY, e.pointerId, false);
    }
  };
  boxEl.onpointermove = (e) => {
    if (!pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y) || 1;
      const w = Math.min(W, Math.max(180, pinch.vb[2] * (pinch.d / d)));
      dragged = true;
      setVb(anchored(pinch.vb, w, pinch.at, (a.x + b.x) / 2, (a.y + b.y) / 2, pinch.rect), true);
      return;
    }
    if (!drag) return;
    if (!drag.moved) {
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 5) return;
      drag.moved = true; dragged = true;
      try { boxEl.setPointerCapture(drag.id); } catch (err) { /* released */ }
      boxEl.classList.add("dragging");
    }
    setVb([drag.vb[0] - (e.clientX - drag.x) / drag.ppu, drag.vb[1] - (e.clientY - drag.y) / drag.ppu, drag.vb[2], drag.vb[3]], false);
  };
  const end = (e) => {
    const wasTap = e.type === "pointerup" && !!drag && !drag.moved && !pinch && pointers.size === 1;
    pointers.delete(e.pointerId);
    if (pointers.size < 2) pinch = null;
    if (pointers.size === 1) {
      // One finger left after a pinch: re-seed the pan from it, already
      // moved, so lifting it does not read as a tap.
      const [id, p] = [...pointers.entries()][0];
      drag = panFrom(p.x, p.y, id, true);
    } else if (pointers.size === 0) {
      drag = null;
    }
    boxEl.classList.remove("dragging");
    if (!wasTap) return;
    const now = Date.now();
    if (lastTap && now - lastTap.t < 350 && Math.hypot(e.clientX - lastTap.x, e.clientY - lastTap.y) < 48) {
      lastTap = null;
      const svg = svgOf();
      if (!svg) return;
      const vb = getVb().slice();
      const w = Math.max(180, vb[2] * 0.5);
      if (w >= vb[2]) return;
      const rect = svg.getBoundingClientRect();
      dragged = true;
      setVb(anchored(vb, w, svgPoint(vb, e.clientX, e.clientY, rect), e.clientX, e.clientY, rect), true);
    } else {
      lastTap = { t: now, x: e.clientX, y: e.clientY };
    }
  };
  boxEl.onpointerup = end;
  boxEl.onpointercancel = end;
  const preventDragClick = (e) => {
    if (!dragged) return;
    dragged = false;
    // A touch pinch may leave no synthetic click. The next explicit zoom
    // or pan button is its own action and must still work.
    if (e.target.closest("[data-zoom]") || e.target.closest("[data-pan]")) return;
    e.preventDefault();
    e.stopPropagation();
  };
  const previous = clickGuards.get(boxEl);
  if (previous) boxEl.removeEventListener("click", previous, true);
  boxEl.addEventListener("click", preventDragClick, true);
  clickGuards.set(boxEl, preventDragClick);
}

// Group dots that sit within `limitPx` screen px of another dot in the
// group into one cluster: at full view a dense zone is dozens of dots a
// few screen px apart, and only the topmost hit circle can be tapped.
// Returns {singles, clusters}; a cluster carries its members' names, its
// centre (the mean of its members) and their bounds, so a tap can zoom
// to exactly those bounds. Pure: the grouping depends only on the dots
// and the current scale (screen px per viewBox unit).
export function clusterDots(dots, ppu, limitPx) {
  const limit = (limitPx || 44) / (ppu || 1);
  const points = dots || [];
  const groups = [];
  points.forEach((dot, index) => {
    const matches = groups.filter((group) => group.some((i) => {
      const other = points[i];
      return Math.hypot(dot.x - other.x, dot.y - other.y) <= limit;
    }));
    if (!matches.length) {
      groups.push([index]);
      return;
    }
    const [first, ...rest] = matches;
    // A new point can bridge components that were previously separate.
    for (const group of rest) {
      first.push(...group);
      groups.splice(groups.indexOf(group), 1);
    }
    first.push(index);
  });
  const singles = [], clusters = [];
  groups.forEach((group) => {
    if (group.length === 1) {
      singles.push(points[group[0]]);
      return;
    }
    const members = group.sort((a, b) => a - b).map((i) => points[i]);
    const xs = members.map((d) => d.x), ys = members.map((d) => d.y);
    clusters.push({
      names: members.map((d) => d.name),
      stuck: members.filter((d) => d.stuck).length,
      x: xs.reduce((sum, x) => sum + x, 0) / members.length,
      y: ys.reduce((sum, y) => sum + y, 0) / members.length,
      x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys),
    });
  });
  return { singles, clusters };
}

// The dots for one continent: every member named in `people` (name ->
// {family, color, ghost, stuck, stuckFor, head}) that /api/map places there.
export function dotsFor(shape, cont, mapDots, people) {
  return (mapDots || []).filter((d) => d.continent === cont && people.has(d.name)).map((d) => {
    const p = people.get(d.name);
    const xy = place(shape, d);
    return { name: d.name, x: xy.x, y: xy.y, zone: d.zone, family: p.family, head: p.head, ghost: p.ghost, stuck: !!p.stuck, stuckFor: p.stuckFor || null, instance: !!d.instance, color: p.ghost ? GHOST : p.family ? p.color : MATE };
  });
}

// Family members /api/map does not place, but whose zone /api/wall names: a
// hollow ring at that zone's centre, labeled as exactly that.
export function fallbackDots(shape, placedNames, members) {
  const find = zoneIndex(shape);
  return members.filter((m) => !placedNames.has(m.name) && m.present && m.zone).map((m) => {
    const z = find(m.zone);
    if (!z) return null;
    return { name: m.name, x: n(z.cx), y: n(z.cy), zone: z.name, family: true, head: false, ghost: false, stuck: !!m.stuck, stuckFor: m.stuckFor || null, fallback: true, color: m.class_colour || MATE };
  }).filter(Boolean);
}
