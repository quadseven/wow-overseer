// Shared modal controller: stacked inert containment, Tab/Shift+Tab focus
// trapping, Escape dismissal (preserving #item-tip hover priority), and
// hashchange cleanup so the page behind is never left inert.

const FOCUSABLE =
  'a[href], button:not([disabled]), summary, input:not([disabled]):not([type="hidden"]), ' +
  'select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

const stack = [];
let installed = false;

export function focusables(root) {
  if (!root || typeof root.querySelectorAll !== "function") return [];
  return Array.from(root.querySelectorAll(FOCUSABLE)).filter((n) => {
    if (n.hidden || n.disabled) return false;
    if (typeof n.closest === "function" && n.closest("[hidden], [inert]")) return false;
    if (typeof n.getClientRects === "function" && !n.getClientRects().length) return false;
    return true;
  });
}

function setAttrInert(el, on) {
  if (!el) return;
  if (on) {
    if (typeof el.setAttribute === "function") el.setAttribute("inert", "");
  } else if (typeof el.removeAttribute === "function") {
    el.removeAttribute("inert");
  }
}

function setBackgroundInert(on) {
  if (typeof document === "undefined" || typeof document.querySelectorAll !== "function") return;
  document.querySelectorAll("body > #app, body > .skip").forEach((n) => setAttrInert(n, on));
}

function itemTipShowing() {
  if (typeof document === "undefined" || typeof document.getElementById !== "function") return false;
  const tip = document.getElementById("item-tip");
  return !!(tip && !tip.hidden);
}

function ensureDialogTabIndex(dialog) {
  if (!dialog || typeof dialog.getAttribute !== "function" || typeof dialog.setAttribute !== "function") return;
  if (dialog.getAttribute("tabindex") === null) dialog.setAttribute("tabindex", "-1");
}

function focusEl(el) {
  if (!el || typeof el.focus !== "function") return;
  el.focus({ preventScroll: true });
}

function isConnected(el) {
  if (!el) return false;
  if (el.isConnected === false) return false;
  if (typeof document !== "undefined" && typeof document.contains === "function") {
    return document.contains(el);
  }
  return true;
}

function closeEntry(entry, opts = {}) {
  if (!entry || entry.closed) return;
  entry.closed = true;
  const idx = stack.indexOf(entry);
  if (idx >= 0) {
    const wasTop = idx === stack.length - 1;
    stack.splice(idx, 1);
    if (stack.length === 0) {
      setBackgroundInert(false);
    } else if (wasTop) {
      setAttrInert(stack[stack.length - 1].scrim, false);
    }
  }
  if (!opts.quiet) {
    const target = typeof entry.returnFocus === "function" ? entry.returnFocus() : entry.returnFocus;
    if (isConnected(target)) focusEl(target);
  }
}

function onKeyDown(e) {
  if (!stack.length) return;
  const top = stack[stack.length - 1];
  if (e.key === "Escape") {
    if (e.defaultPrevented || itemTipShowing()) return;
    if (typeof e.preventDefault === "function") e.preventDefault();
    if (typeof top.onClose === "function") top.onClose({ reason: "escape" });
    else closeEntry(top);
    return;
  }
  if (e.key !== "Tab") return;
  const dialog = top.dialog;
  const list = focusables(dialog);
  if (!list.length) {
    if (typeof e.preventDefault === "function") e.preventDefault();
    ensureDialogTabIndex(dialog);
    focusEl(dialog);
    return;
  }
  const first = list[0];
  const last = list[list.length - 1];
  const at = typeof document !== "undefined" ? document.activeElement : null;
  const inside = !!(at && dialog && (at === dialog || (typeof dialog.contains === "function" && dialog.contains(at))));
  if (!inside) {
    if (typeof e.preventDefault === "function") e.preventDefault();
    focusEl(e.shiftKey ? last : first);
    return;
  }
  if (e.shiftKey && (at === first || at === dialog)) {
    if (typeof e.preventDefault === "function") e.preventDefault();
    focusEl(last);
  } else if (!e.shiftKey && at === last) {
    if (typeof e.preventDefault === "function") e.preventDefault();
    focusEl(first);
  }
}

function onHashChange() {
  while (stack.length) {
    const top = stack[stack.length - 1];
    if (typeof top.onClose === "function") top.onClose({ quiet: true, reason: "hashchange" });
    if (!top.closed) closeEntry(top, { quiet: true });
  }
}

function installOnce() {
  if (installed) return;
  installed = true;
  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    document.addEventListener("keydown", onKeyDown, true);
  }
  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("hashchange", onHashChange);
  }
}

export function openModal({ scrim, dialog, onClose, returnFocus } = {}) {
  installOnce();
  const dialogEl =
    dialog ||
    (scrim && typeof scrim.querySelector === "function" && scrim.querySelector('[role="dialog"]')) ||
    scrim;
  ensureDialogTabIndex(dialogEl);
  const prevFocus =
    returnFocus !== undefined
      ? returnFocus
      : typeof document !== "undefined"
        ? document.activeElement
        : null;
  if (stack.length === 0) {
    setBackgroundInert(true);
  } else {
    setAttrInert(stack[stack.length - 1].scrim, true);
  }
  setAttrInert(scrim, false);
  const entry = {
    scrim,
    dialog: dialogEl,
    onClose,
    returnFocus: prevFocus,
    closed: false,
  };
  stack.push(entry);
  return {
    close(opts) {
      closeEntry(entry, opts);
    },
  };
}

export function stackDepth() {
  return stack.length;
}
