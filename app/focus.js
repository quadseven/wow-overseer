// Keeping keyboard and screen reader focus across redraws, replaced controls,
// and in-page jumps (WCAG 2.2 SC 2.4.3 Focus Order).
//
// Capture and resolution operate over plain element-shaped values ({ tagName,
// id, children, parentElement, getAttribute, attributes, hidden, disabled })
// so node can test the full cascade without a browser DOM, matching
// app/scrollanchor.js.

const INTERACTIVE_TAGS = new Set(["BUTTON", "SELECT", "TEXTAREA", "SUMMARY"]);
const HEADING_TAGS = new Set(["H1", "H2", "H3", "H4", "H5", "H6"]);

function tagOf(el) {
  return el && el.tagName ? String(el.tagName).toUpperCase() : "";
}

function attrOf(el, name) {
  if (!el) return null;
  if (typeof el.getAttribute === "function") {
    const v = el.getAttribute(name);
    return v === undefined ? null : v;
  }
  if (el.attrs && Object.prototype.hasOwnProperty.call(el.attrs, name)) {
    return el.attrs[name];
  }
  return null;
}

function setAttr(el, name, value) {
  if (!el) return;
  if (typeof el.setAttribute === "function") el.setAttribute(name, value);
  else if (el.attrs) el.attrs[name] = String(value);
}

function dataAttrs(el) {
  const out = [];
  if (!el) return out;
  if (el.attributes && typeof el.attributes.length === "number") {
    for (let i = 0; i < el.attributes.length; i++) {
      const a = el.attributes[i];
      if (a && typeof a.name === "string" && a.name.startsWith("data-") && a.name !== "data-focus") {
        out.push([a.name, String(a.value ?? "")]);
      }
    }
  } else if (el.attrs && typeof el.attrs === "object") {
    for (const [k, v] of Object.entries(el.attrs)) {
      if (k.startsWith("data-") && k !== "data-focus" && v !== null && v !== undefined) {
        out.push([k, String(v)]);
      }
    }
  }
  out.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  return out;
}

function isHidden(el) {
  if (!el) return true;
  if (el.hidden === true) return true;
  const h = attrOf(el, "hidden");
  if (h !== null && h !== "false") return true;
  if (attrOf(el, "aria-hidden") === "true") return true;
  return false;
}

function isDisabled(el) {
  if (!el) return true;
  if (el.disabled === true) return true;
  const d = attrOf(el, "disabled");
  return d !== null && d !== "false";
}

function isVisibleUnder(root, el) {
  let node = el;
  while (node && node !== root) {
    if (isHidden(node)) return false;
    node = node.parentElement || null;
  }
  return true;
}

export function isInteractive(el) {
  if (!el || isHidden(el) || isDisabled(el)) return false;
  const tag = tagOf(el);
  if (tag === "A") return attrOf(el, "href") !== null;
  if (tag === "INPUT") return String(attrOf(el, "type") || "text").toLowerCase() !== "hidden";
  if (INTERACTIVE_TAGS.has(tag)) return true;
  if (tag === "VIDEO" || tag === "AUDIO") {
    return el.controls === true || attrOf(el, "controls") !== null;
  }
  const ti = attrOf(el, "tabindex");
  if (ti !== null && ti !== "") {
    const n = Number(ti);
    if (!Number.isNaN(n) && n >= 0) return true;
  }
  return false;
}

function isProgrammaticallyFocusable(el) {
  if (!el || isHidden(el) || isDisabled(el)) return false;
  if (isInteractive(el)) return true;
  const ti = attrOf(el, "tabindex");
  return ti !== null && ti !== "" && !Number.isNaN(Number(ti));
}

function indexPath(root, el) {
  if (!root || !el || el === root) return null;
  const rev = [];
  let node = el;
  while (node && node !== root) {
    const parent = node.parentElement;
    if (!parent || !parent.children) return null;
    const kids = parent.children;
    let idx = -1;
    for (let i = 0; i < kids.length; i++) {
      if (kids[i] === node) { idx = i; break; }
    }
    if (idx < 0) return null;
    rev.push(idx);
    node = parent;
  }
  if (node !== root) return null;
  rev.reverse();
  return rev;
}

function nodeAtPath(root, path) {
  if (!root || !Array.isArray(path)) return null;
  let node = root;
  for (const i of path) {
    const kids = node && node.children ? node.children : null;
    if (!kids || i < 0 || i >= kids.length) return null;
    node = kids[i];
  }
  return node;
}

function walkVisible(root, predicate, out = []) {
  const kids = root && root.children ? root.children : [];
  for (let i = 0; i < kids.length; i++) {
    const child = kids[i];
    if (isHidden(child)) continue;
    if (predicate(child)) out.push(child);
    walkVisible(child, predicate, out);
  }
  return out;
}

function firstInteractiveIn(node) {
  if (!node || isHidden(node)) return null;
  if (isInteractive(node)) return node;
  const kids = node.children || [];
  for (let i = 0; i < kids.length; i++) {
    const hit = firstInteractiveIn(kids[i]);
    if (hit) return hit;
  }
  return null;
}

function firstHeadingIn(node) {
  if (!node || isHidden(node)) return null;
  if (HEADING_TAGS.has(tagOf(node))) return node;
  const kids = node.children || [];
  for (let i = 0; i < kids.length; i++) {
    const hit = firstHeadingIn(kids[i]);
    if (hit) return hit;
  }
  return null;
}

function detailsKey(details) {
  if (!details || tagOf(details) !== "DETAILS") return null;
  if (details.id) return { attr: "id", value: String(details.id) };
  const df = attrOf(details, "data-focus");
  if (df) return { attr: "data-focus", value: String(df) };
  const attrs = dataAttrs(details);
  if (attrs.length) return { attr: attrs[0][0], value: attrs[0][1] };
  return null;
}

function matchIdentity(el, snap) {
  if (!el || isHidden(el) || isDisabled(el)) return false;
  if (snap.kind === "id") return String(el.id || "") === snap.value;
  if (snap.kind === "data-focus") return attrOf(el, "data-focus") === snap.value;
  if (snap.kind === "href") {
    return tagOf(el) === "A" && attrOf(el, "href") === snap.value;
  }
  if (snap.kind === "data") {
    if (tagOf(el) !== snap.tag) return false;
    for (let i = 0; i < snap.attrs.length; i++) {
      if (attrOf(el, snap.attrs[i][0]) !== snap.attrs[i][1]) return false;
    }
    return true;
  }
  if (snap.kind === "name") {
    return tagOf(el) === snap.tag && attrOf(el, "name") === snap.value;
  }
  if (snap.kind === "summary") {
    if (tagOf(el) !== "SUMMARY") return false;
    const parent = el.parentElement;
    if (!parent || tagOf(parent) !== "DETAILS") return false;
    if (snap.detailsAttr === "id") return String(parent.id || "") === snap.detailsValue;
    return attrOf(parent, snap.detailsAttr) === snap.detailsValue;
  }
  return false;
}

function buildIdentity(el) {
  const id = el.id ? String(el.id) : "";
  if (id) return { kind: "id", value: id };

  const df = attrOf(el, "data-focus");
  if (df) return { kind: "data-focus", value: String(df) };

  const tag = tagOf(el);
  if (tag === "A") {
    const href = attrOf(el, "href");
    if (href) return { kind: "href", tag: "A", value: String(href) };
  }
  if (tag === "BUTTON") {
    const attrs = dataAttrs(el);
    if (attrs.length) return { kind: "data", tag: "BUTTON", attrs };
  }
  const name = attrOf(el, "name");
  if (name) return { kind: "name", tag, value: String(name) };

  if (tag === "SUMMARY") {
    const key = detailsKey(el.parentElement);
    if (key) {
      return { kind: "summary", detailsAttr: key.attr, detailsValue: key.value };
    }
  }
  return { kind: "path" };
}

// Capture the focused element inside `root` as a plain, serializable snapshot.
// Returns null when `activeElement` is absent, equals `root`, or sits outside `root`.
export function captureFocus(root, activeElement) {
  if (!root || !activeElement || activeElement === root) return null;
  const path = indexPath(root, activeElement);
  if (!path) return null;

  const identity = buildIdentity(activeElement);
  let index = 0;
  if (identity.kind !== "path") {
    const matches = walkVisible(root, (n) => matchIdentity(n, identity));
    const at = matches.indexOf(activeElement);
    index = at >= 0 ? at : 0;
  }

  const selection = typeof activeElement.selectionStart === "number"
    ? [activeElement.selectionStart, typeof activeElement.selectionEnd === "number" ? activeElement.selectionEnd : activeElement.selectionStart]
    : null;

  return {
    ...identity,
    tag: tagOf(activeElement),
    path,
    index,
    selection,
  };
}

function pickFromMatches(matches, index) {
  if (!matches.length) return null;
  const i = Math.min(Math.max(0, index || 0), matches.length - 1);
  return matches[i];
}

function findFallback(root, path) {
  if (!root) return null;
  if (Array.isArray(path) && path.length) {
    for (let depth = path.length - 1; depth >= 0; depth--) {
      const parent = nodeAtPath(root, path.slice(0, depth));
      if (!parent || isHidden(parent)) continue;
      const kids = parent.children || [];
      const idx = path[depth];
      // Search outward from the old child index for the nearest surviving interactive sibling.
      for (let delta = 0; delta < kids.length; delta++) {
        const offsets = delta === 0 ? [0] : [delta, -delta];
        for (const off of offsets) {
          const j = idx + off;
          if (j < 0 || j >= kids.length) continue;
          const hit = firstInteractiveIn(kids[j]);
          if (hit) return hit;
        }
      }
      // No interactive sibling survived at this level: try the closest section heading.
      const heading = firstHeadingIn(parent);
      if (heading) return heading;
    }
  }
  return root;
}

// Resolve a captured snapshot inside `root` after a redraw.
// Returns { element, exact } where `exact` is true when the original identity
// matched (so caret/selection should be restored) and false on fallback.
export function resolveFocusMatch(root, snapshot) {
  if (!root || !snapshot) return { element: null, exact: false };

  if (snapshot.kind !== "path") {
    const matches = walkVisible(root, (n) => matchIdentity(n, snapshot));
    let hit = pickFromMatches(matches, snapshot.index);
    // If a button had multiple data-* attributes and a secondary marker changed,
    // fall back to matching its primary data-* attribute when unique.
    if (!hit && snapshot.kind === "data" && snapshot.attrs && snapshot.attrs.length > 1) {
      const primary = { ...snapshot, attrs: [snapshot.attrs[0]] };
      const narrow = walkVisible(root, (n) => matchIdentity(n, primary));
      if (narrow.length === 1) hit = narrow[0];
    }
    if (hit) return { element: hit, exact: true };
  } else {
    const at = nodeAtPath(root, snapshot.path);
    if (at && isVisibleUnder(root, at) && isProgrammaticallyFocusable(at)) {
      if (!snapshot.tag || tagOf(at) === snapshot.tag) {
        return { element: at, exact: true };
      }
    }
  }

  return { element: findFallback(root, snapshot.path), exact: false };
}

export function resolveFocus(root, snapshot) {
  return resolveFocusMatch(root, snapshot).element;
}

function ensureFocusable(el) {
  if (!el) return;
  if (isInteractive(el)) return;
  const existing = attrOf(el, "tabindex");
  if (existing === null || existing === "") {
    setAttr(el, "tabindex", "-1");
  }
}

function focusNode(el, selection) {
  if (!el || typeof el.focus !== "function") return null;
  ensureFocusable(el);
  el.focus({ preventScroll: true });
  if (selection && typeof el.setSelectionRange === "function") {
    try { el.setSelectionRange(selection[0], selection[1]); } catch {}
  }
  return el;
}

function resolveMaybeFn(value) {
  return typeof value === "function" ? value() : value;
}

// Restore focus inside `root` from a snapshot captured before a redraw.
// Uses { preventScroll: true } and falls back to nearest surviving interactive
// sibling, closest section heading, optional `fallback`, or `root`.
export function restoreFocus(root, snapshot, options = {}) {
  if (!root || !snapshot) return null;
  const { element, exact } = resolveFocusMatch(root, snapshot);
  let target = element;
  if (!exact && options.fallback) {
    const custom = resolveMaybeFn(options.fallback);
    if (custom && !isHidden(custom) && !isDisabled(custom)) target = custom;
  }
  if (!target) target = root;
  return focusNode(target, exact ? snapshot.selection : null);
}

// Move focus explicitly when an active control hides or replaces itself.
export function handoffFocus(target, fallback) {
  const primary = resolveMaybeFn(target);
  if (primary && !isHidden(primary) && !isDisabled(primary)) {
    return focusNode(primary, null);
  }
  const fb = resolveMaybeFn(fallback);
  if (fb && !isHidden(fb) && !isDisabled(fb)) {
    return focusNode(fb, null);
  }
  return null;
}

// Wrap a local region redraw so focus inside `container` is preserved or handed off.
export function redrawWithFocus(container, renderFn, options = {}) {
  const doc = options.document || (typeof document !== "undefined" ? document : null);
  const active = doc ? doc.activeElement : null;
  const captureRoot = options.captureRoot || container;
  const snap = captureFocus(captureRoot, active);
  renderFn();
  if (!snap) return null;
  if (options.target !== undefined) {
    return handoffFocus(options.target, options.fallback || container);
  }
  return restoreFocus(container, snap, { fallback: options.fallback });
}

// Scroll to an in-page section target and move focus to it, respecting
// prefers-reduced-motion: reduce and ensuring non-interactive targets have tabindex="-1".
export function jumpToTarget(target, options = {}) {
  const el = resolveMaybeFn(target);
  if (!el) return null;
  ensureFocusable(el);
  const win = options.window || (typeof window !== "undefined" ? window : null);
  const reduced = !!(win && typeof win.matchMedia === "function"
    && win.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const behavior = options.smooth && !reduced ? "smooth" : "auto";
  if (typeof el.scrollIntoView === "function") {
    const scrollOpts = { behavior, block: options.block || "start" };
    if (options.inline) scrollOpts.inline = options.inline;
    el.scrollIntoView(scrollOpts);
  }
  if (typeof el.focus === "function") el.focus({ preventScroll: true });
  return el;
}
