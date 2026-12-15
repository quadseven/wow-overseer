// One item tooltip for the whole app. Every item link carries data-item (see
// ui.item). On a device that can hover, hover or keyboard focus shows a
// 280px card beside the link; on a touch phone a tap opens a bottom sheet,
// and a second tap, on the item, the sheet or outside it, closes it.
// The card is drawn from /api/item, read once per item and kept.

import { load, peek } from "./api.js";
import { html, wowheadItemUrl } from "./ui.js";
import { openModal } from "./modal.js";

const QNAME = ["Poor", "Common", "Uncommon", "Rare", "Epic", "Legendary", "Artifact", "Heirloom"];
const SOURCE_KIND = {
  drop: "Drop", quest: "Quest", vendor: "Vendor", craft: "Crafted", honor: "Honor",
  pvp: "Honor", chest: "Container", reputation: "Reputation", fishing: "Fishing",
  pickpocket: "Pickpocket", world: "World drop", starting: "Starting gear",
};

const CLOSE_DELAY = 180;

let tip = null;     // the hover card
let scrim = null;   // the phone sheet
let sheetModal = null;
let current = 0;    // entry shown
let anchor = null;
let pinned = false;
let closeTimer = 0;
let suppressFocus = false;

const touchFirst = () => window.matchMedia("(hover: none), (max-width: 759.98px)").matches;

function path(entry) { return "/api/item?entry=" + entry; }

// One line of the card. A two-cell row (slot | type, damage | speed, item
// level | quality) is two elements laid out left and right, with a space
// between them, so the cells never run together: not on screen, not read
// aloud and not copied. A one-cell row is one element.
function row(cls, left, right) {
  const c = "ln" + (cls ? " " + cls : "");
  if (right === undefined || right === null || right === "") return html`<div class="${c}"><span class="ln-l">${left}</span></div>`;
  return html`<div class="${c}"><span class="ln-l">${left}</span> <span class="ln-r">${right}</span></div>`;
}

// A drop chance as the card says it. /api/item reports a percent rounded to
// two places (itemsource.py), so 0 there means a chance too small to keep,
// never "cannot drop", and a chance under a tenth of a percent rounds to 0
// at one place. Both read as "rare drop" rather than "0%".
export function chanceText(n) {
  const v = Number(n);
  if (!isFinite(v) || v < 0.1) return "rare drop";
  return Math.round(v * 10) / 10 + "%";
}

function kindOf(s) {
  return SOURCE_KIND[s.kind] || (s.kind ? s.kind.charAt(0).toUpperCase() + s.kind.slice(1) : "Source");
}

function placeOf(s) {
  return [s.boss || s.npc || s.quest || s.object || s.recipe || s.name, s.where || s.zone].filter(Boolean).join(", ");
}

// One source that is not one of several drops: the kind and its chance on
// one row, the boss, quest or vendor and the zone under it.
function chanceCell(s) {
  const has = (v) => v !== undefined && v !== null;
  if (!has(s.chance) && !has(s.chance_max)) return "";
  const t = chanceText(has(s.chance) ? s.chance : s.chance_max);
  if (t === "rare drop") return t;
  return has(s.chance) ? t + " chance" : "up to " + t;
}

function oneSource(s, first) {
  const out = [row(first ? "ln-src ln-sep" : "ln-src", "Source: " + kindOf(s), chanceCell(s))];
  const where = placeOf(s);
  if (where) out.push(row("ln-where", where));
  return out;
}

// Several bosses dropping the item: one "Drops from" heading, then each
// zone once with its bosses and their chances under it.
function dropGroup(drops, first) {
  const out = [row(first ? "ln-src ln-sep" : "ln-src", "Drops from")];
  const zones = [];
  drops.forEach((d) => {
    const z = d.where || d.zone || "";
    let g = zones.find((x) => x.zone === z);
    if (!g) { g = { zone: z, list: [] }; zones.push(g); }
    g.list.push(d);
  });
  zones.forEach((g) => {
    if (g.zone) out.push(row("ln-where ln-zone", g.zone));
    g.list.forEach((d) => out.push(row("ln-drop", d.boss || d.name || "A creature", chanceCell(d).replace(/ chance$/, ""))));
  });
  return out;
}

// Where an item comes from, set apart under a rule.
function sourceLines(sources) {
  const list = sources || [];
  const drops = list.filter((s) => s.kind === "drop");
  const out = [];
  if (drops.length > 1) {
    out.push(...dropGroup(drops, true));
    list.filter((s) => s.kind !== "drop").slice(0, 2).forEach((s) => out.push(...oneSource(s, false)));
  } else {
    list.slice(0, 3).forEach((s, i) => out.push(...oneSource(s, i === 0)));
  }
  if (!out.length) out.push(row("ln-src ln-sep", "Source: not measured"));
  return out;
}

// The name row. The phone sheet also draws the item's icon beside it, ringed
// in the quality colour: the icon the tapped link shows, or its slot mark.
function nameRow(q, name, art) {
  let pic = "";
  if (art && art.icon) pic = html`<img class="ticon" src="${art.icon}" alt="" width="36" height="36">`;
  else if (art) pic = html`<span class="ticon noicon" aria-hidden="true">${art.mark || ""}</span>`;
  return html`<div class="ln ln-name tq${q}">${pic}<span class="ln-l">${name}</span></div>`;
}

// The foot of every card: a plain link to the WotLK page on Wowhead.
function wowheadRow(entry) {
  return html`<div class="ln ln-sep"><a class="ln-l" href="${wowheadItemUrl(entry)}" target="_blank" rel="noopener">Open on Wowhead</a></div>`;
}

// The card's lines, in the game's order: white stats, green Equip and Use
// lines, dim requirements, the item level and quality, then the sources and
// the Wowhead link.
export function lines(payload, fallbackName, art, entry) {
  if (!payload) return [nameRow(1, fallbackName || "Item", art), row("ln-dim", "Reading the item...")];
  const t = payload.tooltip || {};
  const q = Number(t.quality ?? payload.quality ?? 1);
  const L = [nameRow(q, t.name || payload.name || fallbackName, art)];
  if (t.binding) L.push(row("", t.binding));
  if (t.slot || t.kind) L.push(row("", t.slot || "", t.kind || ""));
  if (t.damage) {
    const d = t.damage;
    L.push(row("", Math.round(d.min) + " - " + Math.round(d.max) + " Damage", "Speed " + Number(d.speed).toFixed(2)));
    if (d.dps) L.push(row("", "(" + Number(d.dps).toFixed(1) + " damage per second)"));
  }
  if (t.armor) L.push(row("", t.armor + " Armor"));
  if (t.block) L.push(row("", t.block + " Block"));
  (t.stats || []).forEach((s) => L.push(row("", s)));
  (t.resistances || []).forEach((s) => L.push(row("", s)));
  (t.enchant || []).forEach((s) => L.push(row("ln-bonus", s)));
  if (t.durability) L.push(row("", "Durability " + t.durability));
  if (t.classes) L.push(row("ln-req", "Classes: " + (Array.isArray(t.classes) ? t.classes.join(", ") : t.classes)));
  if (t.requires_level) L.push(row("ln-req", "Requires level " + t.requires_level));
  (t.effects || []).forEach((s) => L.push(row("ln-bonus", typeof s === "string" ? s : s.text || "")));
  if (t.set) L.push(row("ln-dim", typeof t.set === "string" ? t.set : t.set.name || ""));
  if (t.flavor) L.push(row("ln-flavor", '"' + t.flavor + '"'));
  if (t.item_level) L.push(row("ln-dim ln-gap", "Item level " + t.item_level, QNAME[q] || ""));
  return L.concat(sourceLines(payload.sources)).concat(wowheadRow(payload.entry || entry || 0));
}

function clearCloseTimer() {
  if (!closeTimer) return;
  clearTimeout(closeTimer);
  closeTimer = 0;
}

function isInsideTipOrAnchor(node) {
  if (!node) return false;
  if (tip && (node === tip || (typeof tip.contains === "function" && tip.contains(node)))) return true;
  if (anchor && (node === anchor || (typeof anchor.contains === "function" && anchor.contains(node)))) return true;
  return false;
}

function setPinnedState(on, name) {
  pinned = !!on;
  if (tip) {
    if (pinned) {
      tip.setAttribute("role", "dialog");
      tip.setAttribute("aria-label", name || "Item");
    } else {
      tip.setAttribute("role", "tooltip");
      tip.removeAttribute("aria-label");
    }
  }
  if (anchor) {
    if (pinned) anchor.setAttribute("aria-expanded", "true");
    else anchor.removeAttribute("aria-expanded");
  }
}

function scheduleClose() {
  if (pinned) return;
  clearCloseTimer();
  closeTimer = setTimeout(() => {
    closeTimer = 0;
    if (!pinned) hide();
  }, CLOSE_DELAY);
}

function focusTipLink() {
  if (!tip || tip.hidden) return;
  const link = tip.querySelector && tip.querySelector("a[href]");
  if (link && typeof link.focus === "function") link.focus({ preventScroll: true });
  else if (typeof tip.focus === "function") tip.focus({ preventScroll: true });
}

function restoreFocus(el) {
  if (!el || typeof el.focus !== "function") return;
  if (el.isConnected === false) return;
  if (typeof document.contains === "function" && !document.contains(el)) return;
  suppressFocus = true;
  try {
    el.focus({ preventScroll: true });
  } finally {
    suppressFocus = false;
  }
}

function ensure() {
  if (tip) return;
  tip = document.createElement("div");
  tip.className = "tip tipcard";
  tip.setAttribute("role", "tooltip");
  tip.setAttribute("tabindex", "-1");
  tip.id = "item-tip";
  tip.hidden = true;
  tip.addEventListener("pointerover", (e) => {
    if (e.pointerType !== "mouse") return;
    clearCloseTimer();
  });
  tip.addEventListener("pointerout", (e) => {
    if (e.pointerType !== "mouse" || pinned) return;
    if (isInsideTipOrAnchor(e.relatedTarget)) return;
    scheduleClose();
  });
  document.body.appendChild(tip);
  scrim = document.createElement("div");
  scrim.className = "scrim";
  scrim.hidden = true;
  scrim.innerHTML = '<div class="sheet item-sheet" role="dialog" aria-modal="true" aria-label="Item"><span class="grab" aria-hidden="true"></span><div class="tip-body tipcard"></div><button type="button" class="close">Close</button></div>';
  document.body.appendChild(scrim);
  // The sheet only shows the card, so any tap on it, or outside it, closes it.
  scrim.addEventListener("click", () => hide());
}

function fill(target, entry, name, art) {
  target.innerHTML = lines(peek(path(entry)).data, name, art, entry).join("");
}

// The tapped link's icon (or slot mark), for the sheet's name row.
function artOf(el) {
  const img = el.querySelector && el.querySelector("img");
  if (img && img.getAttribute("src")) return { icon: img.getAttribute("src") };
  const mark = el.querySelector && el.querySelector(".noicon");
  return { mark: mark ? mark.textContent.trim() : "" };
}

function place(el) {
  const r = el.getBoundingClientRect();
  const h = tip.offsetHeight || 220;
  const left = Math.max(8, Math.min(r.left, window.innerWidth - 292));
  const below = r.bottom + h + 12 <= window.innerHeight;
  tip.style.left = left + "px";
  tip.style.top = (below ? r.bottom + 6 : Math.max(8, r.top - h - 6)) + "px";
}

export function show(el, opts) {
  ensure();
  clearCloseTimer();
  const pin = !!(opts && opts.pin);
  const phone = touchFirst();
  if (!phone && anchor && anchor !== el) {
    anchor.removeAttribute("aria-describedby");
    anchor.removeAttribute("aria-expanded");
    setPinnedState(false);
  }
  const entry = Number(el.getAttribute("data-item")) || 0;
  const name = el.getAttribute("data-name") || el.textContent.trim();
  if (!phone && !pin && pinned && anchor === el && current === entry && !tip.hidden) {
    return;
  }
  current = entry; anchor = el;
  const body = phone ? scrim.querySelector(".tip-body") : tip;
  const art = phone ? artOf(el) : null;
  fill(body, entry, name, art);
  if (phone) {
    if (scrim.hidden) {
      scrim.hidden = false;
      sheetModal = openModal({
        scrim,
        dialog: scrim.querySelector(".item-sheet") || scrim,
        onClose: (o) => hide(o && o.quiet),
        returnFocus: () => anchor,
      });
    }
    const closeBtn = scrim.querySelector(".close");
    if (closeBtn) closeBtn.focus({ preventScroll: true });
  } else {
    tip.hidden = false;
    el.setAttribute("aria-describedby", "item-tip");
    setPinnedState(pin, name);
    place(el);
    if (pin) focusTipLink();
  }
  if (entry > 0 && peek(path(entry)).data === undefined) {
    load(path(entry)).then(() => {
      if (current !== entry) return;
      fill(phone ? scrim.querySelector(".tip-body") : tip, entry, name, art);
      if (!phone && anchor) {
        place(anchor);
        if (pinned && document.activeElement === tip) focusTipLink();
      }
    });
  }
}

export function hide(quiet) {
  clearCloseTimer();
  setPinnedState(false);
  if (tip) tip.hidden = true;
  if (scrim && !scrim.hidden) {
    scrim.hidden = true;
  }
  if (sheetModal) {
    const m = sheetModal;
    sheetModal = null;
    m.close({ quiet: !!quiet });
  }
  if (anchor) {
    anchor.removeAttribute("aria-describedby");
    anchor.removeAttribute("aria-expanded");
  }
  current = 0;
  anchor = null;
}

export function install() {
  document.addEventListener("pointerover", (e) => {
    if (e.pointerType !== "mouse") return;
    const el = e.target && e.target.closest && e.target.closest("[data-item]");
    if (!el) return;
    clearCloseTimer();
    if (anchor === el && tip && !tip.hidden) return;
    show(el);
  });
  document.addEventListener("pointerout", (e) => {
    if (e.pointerType !== "mouse" || pinned) return;
    const el = e.target && e.target.closest && e.target.closest("[data-item]");
    if (el && anchor === el && !isInsideTipOrAnchor(e.relatedTarget)) scheduleClose();
  });
  document.addEventListener("focusin", (e) => {
    if (suppressFocus) return;
    const el = e.target && e.target.closest && e.target.closest("[data-item]");
    if (el && !touchFirst()) show(el);
  });
  document.addEventListener("focusout", (e) => {
    if (touchFirst() || !tip || tip.hidden) return;
    const fromTrigger = e.target && e.target.closest && e.target.closest("[data-item]");
    const fromTip = e.target === tip || (typeof tip.contains === "function" && tip.contains(e.target));
    if (!fromTrigger && !fromTip) return;
    if (e.relatedTarget) {
      if (!isInsideTipOrAnchor(e.relatedTarget)) hide();
      return;
    }
    const check = () => {
      if (!tip || tip.hidden) return;
      if (!isInsideTipOrAnchor(document.activeElement)) hide();
    };
    if (typeof requestAnimationFrame === "function") requestAnimationFrame(check);
    else check();
  });
  document.addEventListener("click", (e) => {
    const el = e.target && e.target.closest && e.target.closest("[data-item]");
    if (el) {
      e.preventDefault();
      if (touchFirst()) {
        if (scrim && !scrim.hidden && anchor === el) hide();
        else show(el);
      } else if (pinned && anchor === el && tip && !tip.hidden) {
        hide();
        restoreFocus(el);
      } else {
        show(el, { pin: true });
      }
      return;
    }
    if (!touchFirst() && pinned && tip && !tip.hidden && !isInsideTipOrAnchor(e.target)) {
      const prev = anchor;
      hide();
      restoreFocus(prev);
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && tip && !tip.hidden) {
      e.preventDefault();
      const wasPinned = pinned;
      const prev = anchor;
      hide();
      if (wasPinned) restoreFocus(prev);
    }
  });
  window.addEventListener("hashchange", () => hide(true));
  window.addEventListener("scroll", () => {
    if (!tip || tip.hidden) return;
    if (pinned) {
      if (anchor) place(anchor);
    } else {
      hide();
    }
  }, { passive: true });
}

