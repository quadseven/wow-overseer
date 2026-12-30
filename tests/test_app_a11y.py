"""The app's phone and accessibility rules that can be checked from source.

- Every text colour token reads at 4.5:1 or better on the ground, the
  surface and the hover row, in both themes. The ratios are computed here
  from the hex and oklch values in app/tokens.css (WCAG 2 relative luminance).
- No rule colours text with the faint end of a ramp (600 and below).
- On a touch phone an item opens its sheet on a tap, and a second tap (on
  the item, the sheet or outside it) closes it. tooltip.js runs under node
  against a small stand-in for the DOM.
- The card's two-cell rows (slot | type, damage | speed) are separate
  cells laid out left and right, never one run-together string; the hover
  card and the phone sheet share one set of line rules; every colour those
  rules paint text with reads at 4.5:1 on the card; a long line wraps
  instead of pushing the sheet wider than a 375px phone.
- A tab with a minimum width never shrinks below its label.
- A histogram whose bars link is a group of links, not an image.
- Motion a script starts (a smooth scroll, a turning model) asks for
  reduced motion first, because the CSS switch cannot reach it.
"""

import json
import math
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"
TOKENS = (APP / "tokens.css").read_text(encoding="utf-8")

# Text colours: what any view may paint words with.
TEXT_TOKENS = (
    "--color-text",
    "--color-neutral-100",
    "--color-neutral-200",
    "--color-neutral-300",
    "--color-neutral-400",
    "--color-neutral-500",
    "--color-accent-200",
    "--color-accent-300",
    "--ok",
    "--warn",
    "--bad",
    "--q-poor",
    "--q-common",
    "--q-uncommon",
    "--q-rare",
    "--q-epic",
    "--q-legendary",
    "--cls-warrior",
    "--cls-paladin",
    "--cls-rogue",
    "--cls-priest",
    "--cls-mage",
    "--cls-shaman",
    "--cls-druid",
    "--cls-hunter",
    "--cls-warlock",
    "--cls-death-knight",
)
# Grounds: the page, a card, and a hovered or held row.
GROUNDS = ("--color-bg", "--color-surface", "--color-neutral-900")
NON_TEXT_BORDER_TOKENS = (
    "--color-control-border",
    "--color-control-border-hover",
    "--color-chart-bar",
    "--color-chart-bar-hover",
    "--color-chart-track-border",
)
CHART_FILL_TOKENS = (
    "--color-chart-fill",
    "--ok",
    "--warn",
    "--bad",
)
STREAM_BADGE_SELECTORS = (
    ("default", ".st-badge"),
    ("live", '.st-pic[data-state="live"] .st-badge'),
    ("connecting", '.st-pic[data-state="connecting"] .st-badge'),
    ("dark", '.st-pic[data-state="dark"] .st-badge'),
    ("stalled", '.st-pic[data-stalled="1"] .st-badge'),
)


def block(start):
    """The declarations of the first rule that opens with `start`."""
    i = TOKENS.index(start)
    body = TOKENS[TOKENS.index("{", i) + 1 : TOKENS.index("}", i)]
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", body))


def themes():
    dark = block(":root {")
    light = dict(dark)
    light.update(block(':root[data-theme="light"]'))
    return {"dark": dark, "light": light}


def linear_rgb(value):
    """A token value as linear sRGB, from #rrggbb or oklch(L C H)."""
    value = value.strip()
    if value.startswith("#"):
        rgb = [int(value[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        return [
            c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb
        ]
    m = re.fullmatch(r"oklch\(\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\)", value)
    if not m:
        raise ValueError("not a plain colour: %s" % value)
    lightness, chroma, hue = map(float, m.groups())
    a = chroma * math.cos(math.radians(hue))
    b = chroma * math.sin(math.radians(hue))
    l_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    rgb = (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )
    return [min(1.0, max(0.0, c)) for c in rgb]


def contrast(fg, bg):
    lum = [
        0.2126 * r + 0.7152 * g + 0.0722 * b
        for r, g, b in (linear_rgb(fg), linear_rgb(bg))
    ]
    hi, lo = max(lum), min(lum)
    return (hi + 0.05) / (lo + 0.05)


def composite_over(color, backdrop):
    """Composite `rgba(r, g, b, a)` over a #rrggbb backdrop in sRGB."""
    m = re.fullmatch(
        r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([\d.]+)\s*\)",
        color.strip(),
    )
    if not m:
        return color.strip()
    r, g, b = (int(m.group(i)) / 255 for i in (1, 2, 3))
    alpha = float(m.group(4))
    br, bg, bb = (int(backdrop[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return "#%02x%02x%02x" % (
        round((r * alpha + br * (1.0 - alpha)) * 255),
        round((g * alpha + bg * (1.0 - alpha)) * 255),
        round((b * alpha + bb * (1.0 - alpha)) * 255),
    )


def css_rule_declarations(css, selector):
    """Return a dict of property -> value for the exact rule matching `selector`."""
    clean = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    m = re.search(r"(?:^|\})\s*%s\s*\{([^}]*)\}" % re.escape(selector), clean)
    if not m:
        raise AssertionError("missing CSS rule for %s" % selector)
    return dict(re.findall(r"([\w-]+)\s*:\s*([^;]+);", m.group(1)))


def resolve_token(value, token_map):
    """Resolve `var(--token)` against `token_map`, or return literal `value`."""
    m = re.fullmatch(r"var\(\s*(--[\w-]+)\s*\)", value.strip())
    if not m:
        return value.strip()
    return token_map[m.group(1)]


class TheTokenContrast(unittest.TestCase):
    def test_the_arithmetic_matches_known_ratios(self):
        self.assertAlmostEqual(contrast("#000000", "#ffffff"), 21.0, places=2)
        self.assertAlmostEqual(contrast("#777777", "#ffffff"), 4.48, places=2)
        self.assertAlmostEqual(contrast("oklch(1 0 0)", "#ffffff"), 1.0, places=2)

    def test_every_text_colour_reads_at_4_5_in_both_themes(self):
        for theme, tokens in themes().items():
            for fg in TEXT_TOKENS:
                for ground in GROUNDS:
                    ratio = contrast(tokens[fg], tokens[ground])
                    with self.subTest(theme=theme, fg=fg, ground=ground):
                        self.assertGreaterEqual(
                            ratio,
                            4.5,
                            "%s %s on %s is %.2f:1" % (theme, fg, ground, ratio),
                        )

    def test_the_system_light_theme_is_the_chosen_light_theme(self):
        # The light ramp is written twice (chosen, and from the system); a
        # fix to one that misses the other ships a failing theme.
        chosen = block(':root[data-theme="light"]')
        system = block(':root:not([data-theme="dark"])')
        self.assertEqual(chosen, system)

    def test_non_text_border_and_chart_bar_tokens_read_at_3_in_both_themes(self):
        for theme, tokens in themes().items():
            for token in NON_TEXT_BORDER_TOKENS:
                for ground in GROUNDS:
                    ratio = contrast(tokens[token], tokens[ground])
                    with self.subTest(theme=theme, token=token, ground=ground):
                        self.assertGreaterEqual(
                            ratio,
                            3.0,
                            "%s %s on %s is %.2f:1" % (theme, token, ground, ratio),
                        )

    def test_chart_fills_read_at_3_against_track_and_surface_in_both_themes(self):
        for theme, tokens in themes().items():
            track_border = contrast(
                tokens["--color-chart-track-border"], tokens["--color-chart-track"]
            )
            with self.subTest(theme=theme, pair="track-border/track"):
                self.assertGreaterEqual(
                    track_border,
                    3.0,
                    "%s --color-chart-track-border on --color-chart-track is %.2f:1"
                    % (theme, track_border),
                )
            for fill in CHART_FILL_TOKENS:
                for surface in ("--color-chart-track", "--color-surface"):
                    ratio = contrast(tokens[fill], tokens[surface])
                    with self.subTest(theme=theme, fill=fill, surface=surface):
                        self.assertGreaterEqual(
                            ratio,
                            3.0,
                            "%s %s on %s is %.2f:1" % (theme, fill, surface, ratio),
                        )

    def test_stream_badge_states_read_at_4_5_over_dark_and_white_frames(self):
        now_css = (APP / "views" / "now.css").read_text(encoding="utf-8")
        base_decls = css_rule_declarations(now_css, ".st-badge")
        stalled_decls = css_rule_declarations(
            now_css, '.st-pic[data-stalled="1"] .st-badge'
        )
        self.assertIn(
            "background",
            stalled_decls,
            '[data-stalled="1"] .st-badge must declare an explicit background',
        )
        for theme, tokens in themes().items():
            for state, selector in STREAM_BADGE_SELECTORS:
                decls = dict(base_decls)
                if selector != ".st-badge":
                    decls.update(css_rule_declarations(now_css, selector))
                fg = resolve_token(decls["color"], tokens)
                raw_bg = resolve_token(decls["background"], tokens)
                for frame_name, backdrop in (("dark", "#0e0f18"), ("white", "#ffffff")):
                    effective_bg = composite_over(raw_bg, backdrop)
                    ratio = contrast(fg, effective_bg)
                    with self.subTest(theme=theme, state=state, frame=frame_name):
                        self.assertGreaterEqual(
                            ratio,
                            4.5,
                            "%s .st-badge (%s) over %s frame is %.2f:1"
                            % (theme, state, frame_name, ratio),
                        )

    def test_no_rule_colours_text_with_the_faint_end_of_a_ramp(self):
        # 600 and below are for borders, bars and rings. An icon (an <i>) may
        # use them; words may not.
        faint = re.compile(
            r"(?<![\w-])color:\s*var\(--color-(?:neutral|accent)-[6-9]00\)"
        )
        for path in sorted(APP.rglob("*.css")):
            if path.name == "tokens.css":
                continue
            css = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
            for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
                if not faint.search(body):
                    continue
                for sel in selector.split(","):
                    with self.subTest(path=path.name, selector=sel.strip()):
                        self.assertRegex(sel.strip(), r"(^|\s)i$")


def node_dir(files, script):
    """Run `script` as an ES module in a directory holding `files`
    ({name: text}); it prints JSON on its last line."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        for name, text in files.items():
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8")
        (root / "run.js").write_text(script, encoding="utf-8")
        out = subprocess.run(
            [shutil.which("node"), str(root / "run.js")],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    if out.returncode != 0:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout.strip().splitlines()[-1])


# Just enough DOM for tooltip.js: elements with attributes, listeners and the
# two parts of the sheet it looks up; a phone's media query.
FAKE_DOM = r"""
class El {
  constructor(tag) { this.tag = tag; this.attrs = {}; this.hidden = false; this.children = []; this.listeners = {}; this.style = {}; this.parts = {}; this.markup = ""; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  appendChild(c) { this.children.push(c); return c; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  set innerHTML(v) { this.markup = String(v); if (this.markup.includes("tip-body")) { this.parts[".tip-body"] = new El("div"); this.parts[".close"] = new El("button"); } }
  get innerHTML() { return this.markup; }
  querySelector(s) { return this.parts[s] || null; }
  closest(s) { return s === "[data-item]" && "data-item" in this.attrs ? this : null; }
  contains() { return false; }
  focus() {}
  get textContent() { return this.attrs["data-name"] || ""; }
  get offsetHeight() { return 200; }
  getBoundingClientRect() { return { left: 10, top: 300, right: 200, bottom: 321 }; }
}
const listeners = {};
globalThis.document = {
  body: new El("body"),
  createElement: (t) => new El(t),
  addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
  contains: () => true,
};
globalThis.window = { innerWidth: 390, innerHeight: 844, matchMedia: () => ({ matches: true }), addEventListener() {} };
const fire = (list, type, target) => (list[type] || []).forEach((fn) => fn({ target, pointerType: "touch", preventDefault() {} }));
const tap = (target) => fire(listeners, "click", target);
"""

API_STUB = (
    'export const peek = () => ({ data: { name: "Cape", tooltip: { name: "Cape", quality: 3 } } });\n'
    "export const load = () => Promise.resolve();\n"
)


class TheItemSheetOnTouch(unittest.TestCase):
    def run_taps(self):
        script = (
            FAKE_DOM
            + r"""
const T = await import("./tooltip.js");
T.install();
const item = new El("button");
item.setAttribute("data-item", "123");
item.setAttribute("data-name", "Cape");
item.parts["img"] = new El("img");
item.parts["img"].setAttribute("src", "https://example.com/cape.jpg");
const open = () => { const s = document.body.children[1]; return !!s && !s.hidden; };
const out = {};
tap(item); out.first_tap_opens = open();
out.sheet_shows_the_icon = document.body.children[1].parts[".tip-body"].innerHTML.includes('<img class="ticon" src="https://example.com/cape.jpg"');
out.hover_card_stays_shut = document.body.children[0].hidden;
const scrim = document.body.children[1];
fire(scrim.listeners, "click", scrim.parts[".tip-body"]); out.tap_on_sheet_closes = !open();
tap(item); tap(item); out.second_tap_on_item_closes = !open();
tap(item); fire(scrim.listeners, "click", scrim); out.tap_outside_closes = !open();
tap(item); fire(scrim.listeners, "click", scrim.parts[".close"]); out.close_button_closes = !open();
tap(item); out.opens_again = open();
console.log(JSON.stringify(out));
"""
        )
        files = {
            "tooltip.js": (APP / "tooltip.js").read_text(encoding="utf-8"),
            "modal.js": (APP / "modal.js").read_text(encoding="utf-8"),
            "ui.js": (APP / "ui.js").read_text(encoding="utf-8"),
            "api.js": API_STUB,
        }
        return node_dir(files, script)

    def test_a_tap_opens_and_a_second_tap_anywhere_closes(self):
        self.assertEqual(
            self.run_taps(),
            {
                "first_tap_opens": True,
                "sheet_shows_the_icon": True,
                "hover_card_stays_shut": True,
                "tap_on_sheet_closes": True,
                "second_tap_on_item_closes": True,
                "tap_outside_closes": True,
                "close_button_closes": True,
                "opens_again": True,
            },
        )


DESKTOP_TIP_DOM = r"""
class TipEl {
  constructor(tag, attrs = {}) {
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    this.hidden = false;
    this.children = [];
    this.parentElement = null;
    this.listeners = {};
    this.style = {};
    this.id = "";
    this.className = "";
    this.isConnected = true;
    this._markup = "";
    this._rect = { left: 10, top: 300, right: 200, bottom: 321 };
    for (const [k, v] of Object.entries(attrs)) this.setAttribute(k, v);
  }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
    if (k === "id") this.id = String(v);
    if (k === "class") this.className = String(v);
  }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  hasAttribute(k) { return k in this.attrs; }
  removeAttribute(k) { delete this.attrs[k]; if (k === "id") this.id = ""; }
  appendChild(c) { c.parentElement = this; this.children.push(c); return c; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  contains(node) {
    let cur = node;
    while (cur) { if (cur === this) return true; cur = cur.parentElement; }
    return false;
  }
  closest(sel) {
    let cur = this;
    while (cur) {
      if (sel === "[data-item]" && "data-item" in cur.attrs) return cur;
      cur = cur.parentElement;
    }
    return null;
  }
  set innerHTML(v) {
    this._markup = String(v);
    this.children = [];
    const m = this._markup.match(/<a\b[^>]*href="([^"]+)"[^>]*>([^<]*)<\/a>/);
    if (m) {
      const a = new TipEl("a", { href: m[1] });
      a._text = m[2];
      this.appendChild(a);
    }
    if (this._markup.includes("tip-body")) {
      const body = new TipEl("div", { class: "tip-body tipcard" });
      const close = new TipEl("button", { class: "close" });
      this.appendChild(body);
      this.appendChild(close);
    }
  }
  get innerHTML() { return this._markup; }
  querySelector(sel) {
    for (const c of this.children) {
      if (sel === "a[href]" && c.tagName === "A" && c.hasAttribute("href")) return c;
      if (sel === ".tip-body" && (c.className || "").includes("tip-body")) return c;
      if (sel === ".close" && (c.className || "").includes("close")) return c;
      const hit = c.querySelector(sel);
      if (hit) return hit;
    }
    return null;
  }
  focus() {
    globalThis.document.activeElement = this;
    (docListeners.focusin || []).forEach((fn) => fn({ target: this }));
  }
  get textContent() { return this._text || this.attrs["data-name"] || ""; }
  get offsetHeight() { return 200; }
  getBoundingClientRect() { return this._rect; }
}
const docListeners = {};
const winListeners = {};
const timers = new Map();
let nextTimer = 1;
const rafQueue = [];
globalThis.setTimeout = (fn, ms) => { const id = nextTimer++; timers.set(id, { fn, ms }); return id; };
globalThis.clearTimeout = (id) => { timers.delete(id); };
globalThis.requestAnimationFrame = (fn) => { rafQueue.push(fn); return rafQueue.length; };
const flushTimers = () => {
  const entries = [...timers.entries()];
  timers.clear();
  for (const [, t] of entries) t.fn();
};
const flushRaf = () => {
  while (rafQueue.length) rafQueue.shift()();
};
const body = new TipEl("body");
globalThis.document = {
  body,
  activeElement: null,
  createElement: (t) => new TipEl(t),
  addEventListener: (type, fn) => { (docListeners[type] = docListeners[type] || []).push(fn); },
  getElementById: (id) => body.children.find((c) => c.id === id) || null,
  contains: (el) => !!el && el.isConnected !== false,
};
globalThis.window = {
  innerWidth: 1280,
  innerHeight: 800,
  matchMedia: () => ({ matches: false }),
  addEventListener: (type, fn) => { (winListeners[type] = winListeners[type] || []).push(fn); },
};
const emit = (map, type, ev = {}) => {
  const e = { pointerType: "mouse", defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, ...ev };
  (map[type] || []).forEach((fn) => fn(e));
  return e;
};
"""


class TheDesktopItemTooltip(unittest.TestCase):
    def _run(self, body_script, api_stub=API_STUB):
        files = {
            "tooltip.js": (APP / "tooltip.js").read_text(encoding="utf-8"),
            "modal.js": (APP / "modal.js").read_text(encoding="utf-8"),
            "ui.js": (APP / "ui.js").read_text(encoding="utf-8"),
            "api.js": api_stub,
        }
        return node_dir(files, DESKTOP_TIP_DOM + body_script)

    def test_hover_grace_timer_allows_moving_onto_tip_and_dismisses_on_leave(self):
        got = self._run(
            r"""
const T = await import("./tooltip.js");
T.install();
const item = new TipEl("a", { "data-item": "2042", "data-name": "Staff of Westfall", href: "https://example.com" });
document.body.appendChild(item);

emit(docListeners, "pointerover", { target: item });
const tip = document.getElementById("item-tip");
const out = {
  shown_on_hover: !tip.hidden,
  role_tooltip: tip.getAttribute("role"),
  tabindex: tip.getAttribute("tabindex"),
  describedby: item.getAttribute("aria-describedby"),
  expanded_unpinned: item.getAttribute("aria-expanded"),
};

// Leaving trigger across the 6px gap schedules a grace timer without hiding immediately.
emit(docListeners, "pointerout", { target: item, relatedTarget: document.body });
out.stays_open_during_grace = !tip.hidden && timers.size === 1;

// Moving onto #item-tip cancels the close timer and keeps the card open.
emit(tip.listeners, "pointerover", { target: tip });
out.timer_cleared_on_tip_enter = timers.size === 0;
flushTimers();
out.stays_open_on_tip = !tip.hidden;

// Leaving #item-tip schedules dismissal and hides after the grace timer fires.
emit(tip.listeners, "pointerout", { target: tip, relatedTarget: document.body });
out.scheduled_on_tip_leave = !tip.hidden && timers.size === 1;
flushTimers();
out.hidden_after_grace = tip.hidden && item.getAttribute("aria-describedby") === null;

console.log(JSON.stringify(out));
"""
        )
        self.assertEqual(
            got,
            {
                "shown_on_hover": True,
                "role_tooltip": "tooltip",
                "tabindex": "-1",
                "describedby": "item-tip",
                "expanded_unpinned": None,
                "stays_open_during_grace": True,
                "timer_cleared_on_tip_enter": True,
                "stays_open_on_tip": True,
                "scheduled_on_tip_leave": True,
                "hidden_after_grace": True,
            },
        )

    def test_escape_pinning_focus_transfer_and_outside_click_restoration(self):
        got = self._run(
            r"""
const T = await import("./tooltip.js");
T.install();
const item = new TipEl("a", { "data-item": "2042", "data-name": "Staff of Westfall", href: "https://example.com" });
const other = new TipEl("button", { id: "other" });
document.body.appendChild(item);
document.body.appendChild(other);

// Unpinned Escape dismisses without moving focus.
other.focus();
emit(docListeners, "pointerover", { target: item });
const tip = document.getElementById("item-tip");
const escUnpinned = emit(docListeners, "keydown", { key: "Escape" });
const out = {
  unpinned_escape_hides: tip.hidden && escUnpinned.defaultPrevented,
  unpinned_escape_keeps_focus: document.activeElement === other,
};

// Desktop click / Enter pins card, switches role to dialog, sets aria-expanded, focuses Wowhead link.
item.focus();
const clickEv = emit(docListeners, "click", { target: item });
const link = tip.querySelector("a[href]");
out.click_prevented = clickEv.defaultPrevented;
out.pinned_open = !tip.hidden;
out.pinned_role = tip.getAttribute("role");
out.pinned_label = tip.getAttribute("aria-label");
out.pinned_expanded = item.getAttribute("aria-expanded");
out.focused_wowhead_link = !!link && document.activeElement === link;

// Escape on pinned card hides it, resets semantics, and restores focus to anchor.
emit(docListeners, "keydown", { key: "Escape" });
out.pinned_escape_hides = tip.hidden;
out.role_reset = tip.getAttribute("role");
out.label_cleared = tip.getAttribute("aria-label");
out.expanded_cleared = item.getAttribute("aria-expanded");
out.escape_restores_focus = document.activeElement === item;

// Outside click closes pinned card and restores focus to anchor.
emit(docListeners, "click", { target: item });
emit(docListeners, "click", { target: other });
out.outside_click_closes_and_restores = tip.hidden && document.activeElement === item;

// Second click on anchor toggles pinned card closed and restores focus.
emit(docListeners, "click", { target: item });
emit(docListeners, "click", { target: item });
out.second_click_toggles_off = tip.hidden && document.activeElement === item;

console.log(JSON.stringify(out));
"""
        )
        self.assertEqual(
            got,
            {
                "unpinned_escape_hides": True,
                "unpinned_escape_keeps_focus": True,
                "click_prevented": True,
                "pinned_open": True,
                "pinned_role": "dialog",
                "pinned_label": "Staff of Westfall",
                "pinned_expanded": "true",
                "focused_wowhead_link": True,
                "pinned_escape_hides": True,
                "role_reset": "tooltip",
                "label_cleared": None,
                "expanded_cleared": None,
                "escape_restores_focus": True,
                "outside_click_closes_and_restores": True,
                "second_click_toggles_off": True,
            },
        )

    def test_async_load_while_pinned_focuses_tip_then_moves_focus_to_link(self):
        async_api = r"""
const cache = {};
const waiters = {};
export const peek = (p) => (p in cache ? { data: cache[p] } : { data: undefined });
export const load = (p) => new Promise((resolve) => { waiters[p] = resolve; });
export const __resolve = (p, data) => { cache[p] = data; const fn = waiters[p]; delete waiters[p]; if (fn) fn(); };
"""
        got = self._run(
            r"""
const api = await import("./api.js");
const T = await import("./tooltip.js");
T.install();
const item1 = new TipEl("a", { "data-item": "100", "data-name": "Pending Blade", href: "https://example.com" });
const item2 = new TipEl("a", { "data-item": "200", "data-name": "Other Blade", href: "https://example.com" });
document.body.appendChild(item1);
document.body.appendChild(item2);

// Pin before /api/item resolves: focus lands on #item-tip.
emit(docListeners, "click", { target: item1 });
const tip = document.getElementById("item-tip");
const out = { focused_tip_while_loading: document.activeElement === tip };

// Resolve load while focus is still on #item-tip: focus moves to Open on Wowhead link.
api.__resolve("/api/item?entry=100", { entry: 100, name: "Pending Blade", tooltip: { name: "Pending Blade", quality: 3 } });
await Promise.resolve();
await Promise.resolve();
const link1 = tip.querySelector("a[href]");
out.moved_focus_to_link = !!link1 && document.activeElement === link1;

// If focus moved off #item-tip before load resolves, do not steal focus.
emit(docListeners, "click", { target: item2 });
item2.focus();
api.__resolve("/api/item?entry=200", { entry: 200, name: "Other Blade", tooltip: { name: "Other Blade", quality: 3 } });
await Promise.resolve();
await Promise.resolve();
out.did_not_steal_focus = document.activeElement === item2;

console.log(JSON.stringify(out));
""",
            api_stub=async_api,
        )
        self.assertEqual(
            got,
            {
                "focused_tip_while_loading": True,
                "moved_focus_to_link": True,
                "did_not_steal_focus": True,
            },
        )

    def test_focusout_persistence_scroll_guard_and_rapid_trigger_switching(self):
        got = self._run(
            r"""
const T = await import("./tooltip.js");
T.install();
const item1 = new TipEl("a", { "data-item": "101", "data-name": "First Item", href: "https://example.com" });
const item2 = new TipEl("a", { "data-item": "102", "data-name": "Second Item", href: "https://example.com" });
const outside = new TipEl("button", { id: "outside" });
document.body.appendChild(item1);
document.body.appendChild(item2);
document.body.appendChild(outside);

// focusin shows tooltip; focusout into #item-tip (direct relatedTarget or null+rAF) keeps it open.
item1.focus();
emit(docListeners, "focusin", { target: item1 });
const tip = document.getElementById("item-tip");
const link = tip.querySelector("a[href]");
emit(docListeners, "focusout", { target: item1, relatedTarget: link });
const out = { stays_open_on_focus_into_tip: !tip.hidden };

tip.focus();
emit(docListeners, "focusout", { target: item1, relatedTarget: null });
flushRaf();
out.stays_open_on_null_related_target_when_active_in_tip = !tip.hidden;

// Moving focus outside both anchor and #item-tip hides it.
outside.focus();
emit(docListeners, "focusout", { target: tip, relatedTarget: outside });
out.hides_on_focusout_outside = tip.hidden;

// Scroll hides unpinned tooltip, but keeps pinned card open and repositions it.
emit(docListeners, "pointerover", { target: item1 });
emit(winListeners, "scroll");
out.scroll_hides_unpinned = tip.hidden;

emit(docListeners, "click", { target: item1 });
item1._rect = { left: 40, top: 120, right: 200, bottom: 140 };
emit(winListeners, "scroll");
out.scroll_keeps_pinned_and_repositions = !tip.hidden && tip.style.left === "40px";

// Rapid trigger switching unpins previous card, clears aria-expanded, cancels close timer, shows new item.
emit(docListeners, "pointerover", { target: item2 });
out.switch_clears_prev_expanded = item1.getAttribute("aria-expanded") === null;
out.switch_unpins_role = tip.getAttribute("role") === "tooltip";
out.switch_shows_second = !tip.hidden && item2.getAttribute("aria-describedby") === "item-tip";

// Pending close timer from item2 is canceled when switching back to item1.
emit(docListeners, "pointerout", { target: item2, relatedTarget: document.body });
emit(docListeners, "pointerover", { target: item1 });
flushTimers();
out.switch_cancels_pending_close = !tip.hidden && item1.getAttribute("aria-describedby") === "item-tip";

console.log(JSON.stringify(out));
"""
        )
        self.assertEqual(
            got,
            {
                "stays_open_on_focus_into_tip": True,
                "stays_open_on_null_related_target_when_active_in_tip": True,
                "hides_on_focusout_outside": True,
                "scroll_hides_unpinned": True,
                "scroll_keeps_pinned_and_repositions": True,
                "switch_clears_prev_expanded": True,
                "switch_unpins_role": True,
                "switch_shows_second": True,
                "switch_cancels_pending_close": True,
            },
        )


class TheHistogram(unittest.TestCase):
    def draw(self, bins):
        script = (
            'import * as M from "./ui.js";\n'
            'console.log(JSON.stringify(String(M.histogram(%s, { label: "Levels" }))));\n'
            % json.dumps(bins)
        )
        return node_dir({"ui.js": (APP / "ui.js").read_text(encoding="utf-8")}, script)

    def test_linked_bars_are_a_group_of_links_each_its_full_column(self):
        out = self.draw(
            [
                {"label": "10-11", "n": 1, "href": "#/a"},
                {"label": "12-13", "n": 4, "href": "#/b"},
            ]
        )
        self.assertIn('class="histo" role="group"', out)
        self.assertNotIn('role="img"', out)
        self.assertEqual(out.count('<a class="hit"'), 2)
        self.assertIn('<span class="bar " style="height:25%">', out)

    def test_bars_without_links_stay_an_image(self):
        out = self.draw([{"label": "10-11", "n": 1}, {"label": "12-13", "n": 2}])
        self.assertIn('class="histo" role="img"', out)


class TheTouchTargets(unittest.TestCase):
    CSS = (APP / "app.css").read_text(encoding="utf-8")

    def test_items_and_members_are_44px_on_a_touch_screen(self):
        m = re.search(r"@media \(pointer: coarse\) \{\s*([^{}]+)\{([^{}]*)\}", self.CSS)
        self.assertIsNotNone(m)
        self.assertIn(".item", m.group(1))
        self.assertIn("a.member", m.group(1))
        self.assertIn(".chip", m.group(1))
        self.assertIn("min-height: 44px", m.group(2))
        self.assertIn("min-width: 44px", m.group(2))
        self.assertNotIn("justify-content: center", m.group(2))
        start = self.CSS.index("@media (pointer: coarse) {")
        block = self.CSS[start : self.CSS.index("\n}", start)]
        self.assertRegex(block, r"(?m)^\s*\.chip\s*\{[^}]*justify-content:\s*center")

    def test_sortable_headers_are_44px_on_a_touch_screen(self):
        start = self.CSS.index("@media (pointer: coarse) {")
        block = self.CSS[start : self.CSS.index("\n}", start)]
        self.assertRegex(block, r"\.table th button \{[^}]*min-height: 44px")

    def test_the_phone_quest_holders_are_44px_wide(self):
        family = (APP / "views" / "family.css").read_text(encoding="utf-8")
        self.assertIn("width: 44px; height: 44px;", family)
        self.assertNotIn(".qwho { width: 40px; }", family)

    def _run_touch_audit(self, route, markup, profile=None):
        audit_uri = (HERE / "tests" / "touch_audit.mjs").as_uri()
        prof_arg = "" if profile is None else ", " + json.dumps(profile)
        script = (
            "import { loadAppRules, auditHtml } from %s;\n"
            "const rules = loadAppRules(%s%s);\n"
            "const res = auditHtml(%s, rules, %s);\n"
            "console.log(JSON.stringify(res));\n"
            % (
                json.dumps(audit_uri),
                json.dumps(str(APP)),
                prof_arg,
                json.dumps(markup),
                json.dumps(route),
            )
        )
        return node_dir({}, script)

    def test_quests_links_are_44px_on_touch(self):
        markup = (
            '<div class="card qs-quester"><span class="row qs-between">'
            '<a class="mname" href="#/m/Zug?tab=quests">Zug</a></span>'
            '<span class="qs-s"><a href="#/quests/1">Defias</a></span></div>'
            '<div class="card qs-table"><table class="table"><tbody>'
            '<tr><td><a href="#/quests/1">Defias</a></td></tr></tbody></table></div>'
            '<li class="card qs-attempt"><a class="mname" href="#/m/Zug?tab=quests">Zug</a></li>'
            '<a class="qs-s" href="https://github.com/org/repo/issues/1" target="_blank">Ticket #1</a>'
        )
        res = self._run_touch_audit("quests", markup)
        self.assertEqual(res["offenders"], [], res["offenders"])

    def test_economy_links_are_44px_on_touch(self):
        markup = (
            '<div class="card eco-auc-table"><table class="table"><tbody>'
            '<tr><td><a href="#/m/Zug">Zug</a></td></tr></tbody></table></div>'
            '<div class="eco-craft"><span class="eco-who">'
            '<a class="eco-namechip" href="#/m/Zug"><span>Zug</span></a>'
            '<a class="eco-namechip" href="#/m/Al"><span>Al</span></a>'
            "</span></div>"
            '<p class="eco-note"><a href="https://github.com/org/repo/issues/2">Ticket #2</a></p>'
        )
        res = self._run_touch_audit("economy", markup)
        self.assertEqual(res["offenders"], [], res["offenders"])

    def test_gaming_links_are_44px_on_touch(self):
        markup = (
            '<div class="grid">'
            '<article class="card"><div class="row"><span class="card-title">Grug</span>'
            '<a href="#/now/family/grug">Family board</a></div></article>'
            '<article class="card"><div class="row"><span class="card-title">Zug</span>'
            '<a href="#/now/family/zug">Family board</a></div></article>'
            "</div>"
            '<div class="grid">'
            '<article class="card"><div class="row">'
            '<a class="card-title" href="#/guilds/cave">Cave</a>'
            '<span class="tag tag-neutral">Grug</span></div>'
            "<span>3 at level 60</span></article>"
            '<article class="card"><div class="row">'
            '<a class="card-title" href="#/guilds/bonkers">Bonkers</a>'
            '<span class="tag tag-neutral">Zug</span></div>'
            "<span>1 at level 60</span></article>"
            "</div>"
            '<article class="card"><div class="row">'
            '<span class="card-title">Blackrock Depths clear</span>'
            '<span class="tag tag-accent">Live</span></div>'
            '<div class="row"><span>Blackrock Depths</span>'
            '<span class="muted">2026-12-12T23:00:00.000Z</span>'
            '<a href="#/runs/42">Open the overseer story</a></div></article>'
            '<div class="grid"><article class="card"><div class="row">'
            '<button class="item q4" type="button"><span class="nm">Epic Helm</span></button>'
            '<span class="tag tag-neutral">Epic</span></div>'
            '<a href="#/guilds/cave/chronicle?kind=loot">Won Epic Helm</a>'
            '<span class="muted">Cave Chronicle</span></article></div>'
        )
        res = self._run_touch_audit("gaming", markup)
        self.assertEqual(res["total"], 7)
        self.assertEqual(res["offenders"], [], res["offenders"])

    def test_now_guild_card_links_are_44px_on_touch(self):
        markup = (
            '<section class="nr"><div class="nr-grid">'
            '<article class="card nr-guild">'
            '<div class="nr-head"><h3>Cave</h3>'
            '<a class="lad-path" href="#/guilds/cave">Guild page'
            '<i class="ph ph-caret-right" aria-hidden="true"></i></a></div>'
            "</article></div></section>"
        )
        res = self._run_touch_audit("now", markup)
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["offenders"], [], res["offenders"])

    def test_guild_secondary_links_are_44px_on_touch(self):
        markup = (
            '<div class="card g-card g-ready">'
            '<div class="g-card-head"><span class="g-card-title">Raid readiness</span>'
            '<a class="g-ready-link" href="#/raid/mc/cave">Full raid page</a></div>'
            "</div>"
            '<div class="card g-list g-bank">'
            '<div class="g-list-head"><span class="g-card-title">Guild bank, Cave vault</span></div>'
            '<div class="g-row"><span class="g-grow">10g</span></div>'
            '<div class="g-row"><a href="#/economy/bank?guild=cave">Open the guild bank</a></div>'
            "</div>"
            '<div class="card g-list g-bank">'
            '<div class="g-list-head"><span class="g-card-title">Guild bank, Bonkers vault</span></div>'
            '<div class="g-row muted">The guild has not bought a bank tab yet.</div>'
            '<div class="g-row"><a href="#/economy/bank?guild=bonkers">Open the guild bank</a></div>'
            "</div>"
            '<div class="g-ups-list"><div class="g-up">'
            '<button class="item q3" type="button"><span class="nm">Iron Helm</span></button>'
            '<span class="muted">Boss</span>'
            '<a href="#/m/Zug?tab=upgrades" class="g-up-who">Zug, Head at 55</a>'
            '<span class="g-up-gain">+4 iLvl</span>'
            "</div></div>"
        )
        res = self._run_touch_audit("guild", markup)
        self.assertEqual(res["total"], 5)
        self.assertEqual(res["offenders"], [], res["offenders"])

    def test_short_shared_controls_are_44px_wide_on_touch(self):
        markup = (
            '<button class="chip" type="button">All</button>'
            '<a class="member" href="#/m/Zul">Zul</a>'
            '<button class="item" type="button"><span class="nm">Ore</span></button>'
            '<ul class="seat-chips"><li>'
            '<a class="seat-chip" href="#/m/Zul"><span class="seat-pill"><span>Zul</span></span></a>'
            "</li></ul>"
        )
        res = self._run_touch_audit("shared", markup)
        self.assertEqual(res["total"], 4)
        self.assertEqual(res["offenders"], [], res["offenders"])

    def test_map_pins_and_links_are_44px_on_touch(self):
        worldmap_js = (APP / "views" / "now" / "worldmap.js").read_text(
            encoding="utf-8"
        )
        # Render a linked dot at ppu=1 (1 viewBox unit == 1 CSS px) and inspect drawn vs hit circles.
        script = (
            "const src = %s;\n"
            "const mHit = src.match(/const hit = `([^`]+)`/);\n"
            "const mRing = src.match(/const ring = [\\s\\S]*?: `([^`]+)`/);\n"
            "const px = (v) => v;\n"
            "const f1 = (n) => Number(n).toFixed(1);\n"
            "const esc = (s) => String(s);\n"
            'const d = { x: 100, y: 100, r: 5.5, color: "#c69b6d", name: "Zug", label: "Zug", fallback: false };\n'
            "const c = d.color;\n"
            'const hit = eval("`" + mHit[1] + "`");\n'
            'const ring = eval("`" + mRing[1] + "`");\n'
            'const dot = `<a class="wm-dot" href="#/m/Zug" aria-label="Zug">${hit}${ring}</a>`;\n'
            "console.log(JSON.stringify({ hit, ring, dot }));\n"
            % json.dumps(worldmap_js)
        )
        rendered = node_dir({}, script)
        # Drawn pin radius stays 5.5 (halo 12.1); hit circle radius must be >= 22 (44 px diameter).
        self.assertIn('r="5.5"', rendered["ring"])
        self.assertIn('r="22.0"', rendered["hit"])
        markup = (
            rendered["dot"]
            + '<div class="where-who"><a href="#/m/Zug">Zug</a></div>'
            + '<a class="back" href="#/now">Now</a>'
            + '<div class="wm-controls">'
            + '<div class="wm-zoom">'
            + '<button type="button" class="wm-btn" data-zoom="in" aria-label="Zoom in"><i class="ph ph-plus" aria-hidden="true"></i></button>'
            + '<button type="button" class="wm-btn" data-zoom="out" aria-label="Zoom out"><i class="ph ph-minus" aria-hidden="true"></i></button>'
            + '<button type="button" class="wm-btn" data-zoom="reset" aria-label="Reset view"><i class="ph ph-arrows-in" aria-hidden="true"></i></button>'
            + "</div>"
            + '<div class="wm-pan" role="group" aria-label="Pan map">'
            + '<button type="button" class="wm-btn wm-pan-up" data-pan="up" aria-label="Pan up"><i class="ph ph-caret-up" aria-hidden="true"></i></button>'
            + '<button type="button" class="wm-btn wm-pan-left" data-pan="left" aria-label="Pan left"><i class="ph ph-caret-left" aria-hidden="true"></i></button>'
            + '<button type="button" class="wm-btn wm-pan-right" data-pan="right" aria-label="Pan right"><i class="ph ph-caret-right" aria-hidden="true"></i></button>'
            + '<button type="button" class="wm-btn wm-pan-down" data-pan="down" aria-label="Pan down"><i class="ph ph-caret-down" aria-hidden="true"></i></button>'
            + "</div></div>"
        )
        res = self._run_touch_audit("map", markup)
        self.assertEqual(res["offenders"], [], res["offenders"])

    def test_world_map_focus_visible_styles_cover_interactive_controls(self):
        css = (APP / "views" / "now.css").read_text(encoding="utf-8")
        focus_rule = next(
            (line for line in css.splitlines() if ".wm-cluster:focus-visible" in line),
            None,
        )
        self.assertIsNotNone(focus_rule)
        for sel in (
            ".wm-dot:focus-visible",
            ".wm-observer:focus-visible",
            ".wm-cluster:focus-visible",
            ".wm-zone:focus-visible",
            ".wm-btn:focus-visible",
            ".wm-svg:focus-visible",
        ):
            self.assertIn(sel, focus_rule)
        self.assertIn("outline: 2px solid var(--color-accent)", focus_rule)
        self.assertRegex(
            css, r"\.wm-svg:focus-visible\s*\{[^}]*outline-offset:\s*-\d+px"
        )
        self.assertRegex(
            css, r"\.wm-zone:hover,\s*\.wm-zone:focus-visible\s*\{[^}]*fill:"
        )

    def test_histogram_tap_shows_nearest_point_value(self):
        script = (
            'import * as M from "./ui.js";\n'
            "const out = String(M.histogram([\n"
            '  { label: "10-11", n: 2, href: "#/a" },\n'
            '  { label: "12-13", n: 5, href: "#/b" },\n'
            "]));\n"
            'const nearest = typeof M.nearestHistoBar === "function";\n'
            "const bars = [\n"
            '  { getBoundingClientRect: () => ({ left: 10, right: 22 }), getAttribute: (k) => k === "aria-label" ? "10-11: 2 members" : "#/a" },\n'
            '  { getBoundingClientRect: () => ({ left: 25, right: 37 }), getAttribute: (k) => k === "aria-label" ? "12-13: 5 members" : "#/b" },\n'
            "];\n"
            'const picked = nearest ? M.nearestHistoBar(bars, 24)?.getAttribute("aria-label") : null;\n'
            "console.log(JSON.stringify({ out, nearest, picked }));\n"
        )
        res = node_dir({"ui.js": (APP / "ui.js").read_text(encoding="utf-8")}, script)
        self.assertIn("data-histo-read", res["out"])
        self.assertTrue(res["nearest"])
        self.assertEqual(res["picked"], "12-13: 5 members")

    def test_load_app_rules_discovers_all_view_stylesheets(self):
        audit_uri = (HERE / "tests" / "touch_audit.mjs").as_uri()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            views = root / "views"
            views.mkdir()
            (root / "app.css").write_text(
                ".base-a { min-height: 44px; }", encoding="utf-8"
            )
            (views / "alpha.css").write_text(
                ".alpha-btn { min-height: 44px; }", encoding="utf-8"
            )
            (views / "zeta.css").write_text(
                ".zeta-btn { min-width: 44px; }", encoding="utf-8"
            )
            (views / "ignored.txt").write_text(
                ".nope { min-height: 10px; }", encoding="utf-8"
            )
            script = (
                "import { loadAppRules } from %s;\n"
                "const tmpRules = loadAppRules(%s).map((r) => r.sel);\n"
                "const appRules = loadAppRules(%s).map((r) => r.sel);\n"
                "console.log(JSON.stringify({ tmpRules, appRules }));\n"
                % (json.dumps(audit_uri), json.dumps(str(root)), json.dumps(str(APP)))
            )
            got = node_dir({}, script)
        self.assertEqual(got["tmpRules"], [".base-a", ".alpha-btn", ".zeta-btn"])
        # Confirm stylesheets outside the old 5-file hardcoded list are loaded.
        for sel in (".raid-pick", ".tier-detail > summary", ".pd-name", ".qwhos"):
            self.assertIn(sel, got["appRules"])

    def test_parse_css_rules_evaluates_media_queries_at_390_and_844(self):
        audit_uri = (HERE / "tests" / "touch_audit.mjs").as_uri()
        css = (
            ".always { min-height: 44px; }\n"
            "@media (max-width: 759.98px) { .narrow-only { display: block; } }\n"
            "@media (min-width: 760px) { .wide-only { display: flex; } }\n"
            "@media (pointer: coarse) { .coarse-only { min-height: 44px; } }\n"
            "@media (pointer: fine) { .fine-only { min-height: 36px; } }\n"
            "@media (min-width: 760px) and (pointer: coarse) { .wide-coarse { min-width: 44px; } }\n"
        )
        script = (
            "import { parseCssRules, PORTRAIT_TOUCH, LANDSCAPE_TOUCH } from %s;\n"
            "const css = %s;\n"
            "const sels = (p) => parseCssRules(css, p).map((r) => r.sel);\n"
            "console.log(JSON.stringify({\n"
            "  p390: sels(PORTRAIT_TOUCH),\n"
            "  p844: sels(LANDSCAPE_TOUCH),\n"
            '  fine844: sels({ width: 844, height: 390, pointer: "fine" }),\n'
            "}));\n" % (json.dumps(audit_uri), json.dumps(css))
        )
        got = node_dir({}, script)
        self.assertEqual(got["p390"], [".always", ".narrow-only", ".coarse-only"])
        self.assertEqual(
            got["p844"], [".always", ".wide-only", ".coarse-only", ".wide-coarse"]
        )
        self.assertEqual(got["fine844"], [".always", ".wide-only", ".fine-only"])

    def test_audit_html_checks_all_interactive_tags_and_hidden_media_queries(self):
        audit_uri = (HERE / "tests" / "touch_audit.mjs").as_uri()
        css = (
            ".ok-h { min-height: 44px; min-width: 44px; }\n"
            ".short-h { min-height: 30px; min-width: 60px; }\n"
            ".narrow-w { min-height: 44px; min-width: 24px; }\n"
            "@media (max-width: 759.98px) { .only-wide { display: none; } }\n"
            "@media (min-width: 760px) { .only-narrow { display: none; } }\n"
        )
        markup = (
            '<a class="short-h" href="#/a">Link</a>'
            '<button class="narrow-w" type="button">X</button>'
            '<details><summary class="short-h">More</summary></details>'
            '<input class="short-h" type="text">'
            '<input type="hidden" name="csrf" value="1">'
            '<select class="short-h"><option>A</option></select>'
            '<div class="only-wide"><a class="short-h" href="#/wide">Wide</a></div>'
            '<div class="only-narrow"><a class="short-h" href="#/narrow">Narrow</a></div>'
            '<div hidden><button class="short-h" type="button">Hidden</button></div>'
            '<a class="ok-h" href="#/ok">OK</a>'
        )
        script = (
            "import { parseCssRules, auditHtml, PORTRAIT_TOUCH, LANDSCAPE_TOUCH } from %s;\n"
            "const css = %s;\n"
            "const html = %s;\n"
            "const r390 = auditHtml(html, parseCssRules(css, PORTRAIT_TOUCH), 'test');\n"
            "const r844 = auditHtml(html, parseCssRules(css, LANDSCAPE_TOUCH), 'test');\n"
            "console.log(JSON.stringify({ r390, r844 }));\n"
            % (json.dumps(audit_uri), json.dumps(css), json.dumps(markup))
        )
        got = node_dir({}, script)
        tags390 = [
            (o["tag"], o["href"] or o["class"]) for o in got["r390"]["offenders"]
        ]
        tags844 = [
            (o["tag"], o["href"] or o["class"]) for o in got["r844"]["offenders"]
        ]
        self.assertEqual(
            tags390,
            [
                ("a", "#/a"),
                ("button", "narrow-w"),
                ("summary", "short-h"),
                ("input", "short-h"),
                ("select", "short-h"),
                ("a", "#/narrow"),
            ],
        )
        self.assertEqual(
            tags844,
            [
                ("a", "#/a"),
                ("button", "narrow-w"),
                ("summary", "short-h"),
                ("input", "short-h"),
                ("select", "short-h"),
                ("a", "#/wide"),
            ],
        )

    def test_all_routed_views_meet_44px_touch_targets_in_portrait_and_landscape(self):
        audit_uri = (HERE / "tests" / "touch_audit.mjs").as_uri()
        routes = [
            "#/now",
            "#/now/family/grug",
            "#/now/family/zug",
            "#/now/map",
            "#/now/map?c=kal",
            "#/now/map?c=ek",
            "#/now/server",
            "#/guilds/cave",
            "#/guilds/cave/runs",
            "#/guilds/cave/chronicle",
            "#/guilds/bonkers",
            "#/runs/42",
            "#/guilds",
            "#/attention",
            "#/members",
            "#/members/gear",
            "#/members/gear/upgrades",
            "#/members/gear/table",
            "#/m/Tanker",
            "#/m/Tanker/gear",
            "#/m/Tanker/upgrades",
            "#/m/Tanker/quests",
            "#/m/Tanker/bags",
            "#/m/Tanker/bank",
            "#/m/Tanker/activity",
            "#/quests",
            "#/quests/101",
            "#/gear-changes",
            "#/raid/mc/cave",
            "#/raid/mc/bonkers",
            "#/economy",
            "#/economy/auction",
            "#/economy/trades",
            "#/economy/professions",
            "#/economy/bank",
            "#/gaming",
            "#/operator",
            "#/next/server",
            "#/not-a-route",
        ]
        # Unrelated portrait-only content target tracked outside this PR:
        # .eco-auc-card a in app/views/economy.css has min-height: 44px but no min-width: 44px.
        known_portrait_offenders = {
            ("#/economy/auction", "a", "", "#/m/Tanker"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "app"
            shutil.copytree(APP, root)
            (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
            script = r"""
globalThis.window = {
  innerWidth: 390, innerHeight: 844,
  matchMedia: () => ({ matches: true, addEventListener() {}, removeEventListener() {} }),
  addEventListener() {}, removeEventListener() {},
  setInterval: () => 0, clearInterval() {}, setTimeout: () => 0, clearTimeout() {},
  location: { hash: "#/now", origin: "http://example.com", pathname: "/" },
};
globalThis.document = {
  documentElement: { getAttribute: () => null, setAttribute() {}, removeAttribute() {} },
  body: { appendChild() {}, children: [] }, head: { appendChild() {} },
  createElement: () => ({ setAttribute() {}, getAttribute: () => null, appendChild() {}, addEventListener() {}, style: {} }),
  querySelector: () => null, querySelectorAll: () => [], getElementById: () => null, addEventListener() {},
};
globalThis.location = globalThis.window.location;
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };

const { loadAppRules, auditHtml, PORTRAIT_TOUCH, LANDSCAPE_TOUCH } = await import(AUDIT_URI);
const { learn } = await import(APP_URI + "/families.js");
const { parse, resolve } = await import(APP_URI + "/router.js");
const shell = await import(APP_URI + "/shell.js");

const REALM = {
  families: [
    { key: "Grug", names: ["Tanker", "Healer", "Caster", "Scout", "Ranger"] },
    { key: "Zug", names: ["Shield", "Cleric"] },
  ],
  guilds: [
    { name: "Cave", family: "Grug" },
    { name: "Bonkers", family: "Zug" },
  ],
};
learn(REALM);

function renderShell(section, hash, thumbOpts, mainHtml) {
  const slots = {};
  const makeSlot = (name, classes = []) => ({
    name, attrs: {}, hidden: false, innerHTML: "", textContent: "",
    classList: { contains: (c) => classes.includes(c) },
    setAttribute(k, v) { this.attrs[k] = String(v); },
  });
  const root = {
    innerHTML: "",
    querySelector(sel) {
      const m = sel.match(/data-slot="([^"]+)"/);
      return m ? (slots[m[1]] = slots[m[1]] || makeSlot(m[1])) : null;
    },
    querySelectorAll(sel) {
      if (sel.includes("theme")) {
        slots._themeSide = slots._themeSide || makeSlot("theme-side", ["btn", "btn-secondary", "theme-btn"]);
        slots._themeIcon = slots._themeIcon || makeSlot("theme-icon", ["btn", "btn-icon"]);
        return [slots._themeSide, slots._themeIcon];
      }
      const m = sel.match(/data-slot="([^"]+)"/);
      return m ? [(slots[m[1]] = slots[m[1]] || makeSlot(m[1]))] : [];
    },
  };
  shell.mount(root);
  shell.update(root, { section, hash, health: { state: "fresh", at: Date.now() }, theme: "dark" });
  shell.setThumb(root, thumbOpts || null);

  let out = root.innerHTML;
  out = out.replace(/<nav aria-label="Sections" data-slot="sidenav"><\/nav>/, `<nav aria-label="Sections" data-slot="sidenav">${slots.sidenav?.innerHTML || ""}</nav>`);
  out = out.replace(/<nav class="tabbar" aria-label="Sections" data-slot="tabbar"><\/nav>/, `<nav class="tabbar" aria-label="Sections" data-slot="tabbar">${slots.tabbar?.innerHTML || ""}</nav>`);
  out = out.replace(/<a class="op-link" href="#\/operator" data-slot="op"><\/a>/, `<a class="op-link" href="#/operator" data-slot="op">${slots.op?.innerHTML || ""}</a>`);
  out = out.replace(/<button type="button" class="btn btn-secondary theme-btn" data-action="theme"><\/button>/, `<button type="button" class="btn btn-secondary theme-btn" data-action="theme">${slots._themeSide?.innerHTML || ""}</button>`);
  out = out.replace(/<button type="button" class="btn btn-icon" data-action="theme" data-slot="theme-icon"><\/button>/g, `<button type="button" class="btn btn-icon" data-action="theme" data-slot="theme-icon" aria-label="${slots._themeIcon?.attrs["aria-label"] || "Light theme"}">${slots._themeIcon?.innerHTML || ""}</button>`);
  if (thumbOpts && slots.thumb) {
    out = out.replace(/<nav data-slot="thumb" aria-label="Switch guild" hidden><\/nav>/, `<nav data-slot="thumb" aria-label="Switch guild">${slots.thumb.innerHTML}</nav>`);
  }
  out = out.replace(/<main class="main" id="main" tabindex="-1"><\/main>/, `<main class="main" id="main" tabindex="-1">${mainHtml}</main>`);
  return out;
}

const ITEM = { entry: 2042, name: "Iron Helm", quality: 3, ilvl: 55, slot: "Head", icon: "inv_helmet_01" };
const MEMBERS = [
  { name: "Tanker", level: 60, class: "Warrior", guild: "Cave", family: "Grug", online: true, zone: "Ironforge", doing: "Standing in town", ilvl: 62, role: "tank", stuck: false, money: 120000, bags_used: 40, bags_total: 64 },
  { name: "Healer", level: 60, class: "Priest", guild: "Cave", family: "Grug", online: true, zone: "Ironforge", doing: "Following Tanker", ilvl: 60, role: "healer", stuck: false, money: 85000, bags_used: 32, bags_total: 64 },
  { name: "Caster", level: 58, class: "Mage", guild: "Cave", family: "Grug", online: false, zone: "Stormwind", doing: "", ilvl: 55, role: "dps", stuck: false, money: 50000, bags_used: 20, bags_total: 64 },
  { name: "Shield", level: 60, class: "Paladin", guild: "Bonkers", family: "Zug", online: true, zone: "Westfall", doing: "Questing", ilvl: 59, role: "tank", stuck: false, money: 95000, bags_used: 30, bags_total: 64 },
];
const RAGNAROS = { milestones: [], blockers: [], total: { percent: 40, measured: 4, total: 8 }, attempts: 0, roster: [[{ name: "Tanker", class: "Warrior", seat: "tank", level: 60, class_quests: true, attuned: false, fire_resistance: null }], [{ name: null, class: "Mage", seat: "dps", level: null, class_quests: null, attuned: null, fire_resistance: null }]] };
const FIXTURES = {
  "/api/realm": REALM,
  "/api/v2/operator": { enabled: false },
  "/api/v3/attention": { data: { attention_total: 3, attention: [
    { kind: "run", tone: "bad", subject: "Deadmines", problem: "No named boss", since: 1700000000, guild: "Cave", family: "", to: { type: "run", id: "42" } },
    { kind: "stalled_family", tone: "bad", subject: "Tanker", problem: "No progress", since: 1700000000, guild: "Cave", family: "Grug", to: { type: "family", id: "Grug" }, zone: "Ironforge" },
    { kind: "stuck", tone: "warn", subject: "Shield", problem: "Stood still", since: 1700000000, guild: "Bonkers", family: "", to: { type: "member", id: "Shield" }, zone: "Westfall", class: "Paladin", level: 60 },
  ], families: [{ key: "Grug", stalled: true, verdict: { tone: "bad", label: "Stalled" }, members: MEMBERS.slice(0, 3) }], runs: [{ id: 42, guild: "Cave", place: "Deadmines", live: true, seconds_inside: 60 }], recent_runs: [{ id: 41, guild: "Cave", place: "Stockade", verdict: { label: "Cleared" } }] } },
  "/api/v2/roster": { checked_at: 1700000000, members: MEMBERS },
  "/api/armory": { members: [{ name: "Tanker", level: 60, class: "Warrior", race: "Dwarf", guild: "Cave", ilvl: 62, slots: { head: ITEM } }] },
  "/api/armory/member?name=Tanker": { name: "Tanker", level: 60, class: "Warrior", race: "Dwarf", guild: "Cave", ilvl: 62, slots: { head: ITEM }, talents: [] },
  "/api/v2/training?name=Tanker": { spells: [] },
  "/api/v2/classchain?name=Tanker": { chains: [] },
  "/api/client/quests?name=Tanker": { quests: [{ id: 101, name: "The Defias Brotherhood", status: "active" }] },
  "/api/client/bags?name=Tanker": { used: 1, total: 16, money: { gold: 12, silver: 0, copper: 0 }, bags: [{ name: "Backpack", size: 16, items: [ITEM] }] },
  "/api/client/bank?name=Tanker": { used: 1, total: 24, bags: [{ name: "Bank", size: 24, items: [ITEM] }] },
  "/api/v2/activity?name=Tanker": { days: [] },
  "/api/v2/series?name=Tanker": { points: [] },
  "/api/v2/achievements?name=Tanker": { items: [] },
  "/api/guildgear": { members: [{ name: "Tanker", level: 60, class: "Warrior", guild: "Cave", ilvl: 62, upgrades: [{ slot: "Head", item: ITEM, source: "Boss", gain: 4 }] }] },
  "/api/eye": { status: "ok", uptime: 3600, tiers: [{ name: "Realm", status: "ok", summary: "Running", details: ["All checks ok"] }], watchers: [] },
  "/api/v2/upstream": { repos: [{ name: "mod-overseer", url: "https://example.com/repo", behind: 0 }] },
  "/api/v2/whats-live": { items: [] },
  "/api/v2/roll": { active: false },
  "/api/wall": { streams: [] },
  "/api/guildruns": { active: [], recent: [{ id: 42, dungeon: "Blackrock Depths", guild: "Cave", status: "cleared", at: "2026-12-12T10:00:00Z", seats: [{ name: "Tanker", class: "Warrior", role: "tank" }] }] },
  "/api/v2/run?id=42": { id: 42, dungeon: "Blackrock Depths", guild: "Cave", status: "cleared", at: "2026-12-12T10:00:00Z", seats: [{ name: "Tanker", class: "Warrior", role: "tank" }], events: [] },
  "/api/v2/stuck": { members: [] },
  "/api/map": { players: [{ name: "Tanker", class: "Warrior", level: 60, map: 0, x: 100, y: 100, zone: "Ironforge", online: true }] },
  "/shapes.json": { ek: { viewBox: [0, 0, 1000, 1000], zones: [] }, kal: { viewBox: [0, 0, 1000, 1000], zones: [] } },
  "/api/v2/achievements": { items: [] },
  "/api/v2/achievements?guild=cave": { items: [] },
  "/api/live": { online: 3 },
  "/api/spectate": { active: null },
  "/api/family?family=Grug": { family: "Grug", members: [{ name: "Tanker", level: 60, class: "Warrior", present: true, zone: "Ironforge", condition: "ok" }] },
  "/api/family?family=Zug": { family: "Zug", members: [{ name: "Shield", level: 60, class: "Paladin", present: true, zone: "Westfall", condition: "ok" }] },
  "/api/agenda?family=Grug": { items: [] },
  "/api/agenda?family=Zug": { items: [] },
  "/api/levelroute?family=Grug": { steps: [] },
  "/api/levelroute?family=Zug": { steps: [] },
  "/api/needs?family=Grug": { items: [] },
  "/api/needs?family=Zug": { items: [] },
  "/api/questlog?family=Grug": { quests: [] },
  "/api/questlog?family=Zug": { quests: [] },
  "/api/auras": { members: [] },
  "/api/meter": { members: [] },
  "/api/v2/zone-danger": { zones: [] },
  "/api/v2/guild?guild=cave": { guild: "Cave", family: "Grug", members: MEMBERS.slice(0, 3), ready: 2, level_bins: [{ label: "50-60", n: 3 }] },
  "/api/v2/guild?guild=bonkers": { guild: "Bonkers", family: "Zug", members: MEMBERS.slice(3), ready: 1, level_bins: [{ label: "50-60", n: 1 }] },
  "/api/v2/series?guild=cave": { points: [] },
  "/api/v2/series?guild=bonkers": { points: [] },
  "/api/v2/dungeonups?family=grug": { items: [] },
  "/api/runtimeline": { items: [] },
  "/api/guildseats": { seats: [] },
  "/api/v2/chronicle": { items: [{ kind: "clear", at: 1700000000, guild: "Cave", text: "Cave cleared Blackrock Depths." }] },
  "/api/v2/chronicle?guild=cave": { items: [{ kind: "clear", at: 1700000000, guild: "Cave", text: "Cave cleared Blackrock Depths." }] },
  "/api/v2/journeys?guild=cave": { items: [] },
  "/api/loot": { stories: [{ item: ITEM, guild: "Cave", line: "Tanker looted Iron Helm.", at: "2026-12-12T10:00:00Z" }] },
  "/api/clips": { clips: [] },
  "/api/recap": { summary: "A quiet day." },
  "/api/council": { scenes: [] },
  "/api/guildchat?guild=Cave": { messages: [] },
  "/api/client/guildbank?name=Grug": { guild: "Cave", money: 100000, tabs: [{ name: "Vault", items: [ITEM] }] },
  "/api/client/guildbank?name=Zug": { guild: "Bonkers", money: 0, tabs: [] },
  "/api/v2/questers": { questers: [{ name: "Tanker", class: "Warrior", level: 60, quest: { id: 101, name: "The Defias Brotherhood" } }] },
  "/api/v2/quests": { quests: [{ id: 101, name: "The Defias Brotherhood", zone: "Westfall", holders: ["Tanker"] }] },
  "/api/v2/quests/101": { id: 101, name: "The Defias Brotherhood", zone: "Westfall", holders: ["Tanker"], attempts: [{ name: "Tanker", status: "active" }] },
  "/api/v2/upgrades?name=Tanker": { ready: { count: 0, items: [] }, items: [], groups: [], slots: [] },
  "/api/raidgoals": {
    guilds: [
      {
        guild: "Cave", headline: "Cave is preparing for Molten Core.",
        tiles: [{ label: "raiders placed", value: "3 / 40", tone: "up" }],
        gates: { min_level: 50, gear_share: 0.5 },
        blockers: [{ tone: "hard", text: "Need more attuned raiders." }],
        attunement: { line: "1 of 3 attuned.", members: [{ name: "Tanker", status: "yes", line: "Tanker attuned" }], steps: ["Speak with Lothos."] },
        raiders: [{ name: "Tanker", group: 1, role: "tank", ready: true, gear: 0.9, cells: ["1", "Tanker", "yes"] }],
        consumables: [],
      },
      {
        guild: "Bonkers", headline: "Bonkers is preparing for Molten Core.",
        tiles: [], gates: { min_level: 50, gear_share: 0.5 }, blockers: [],
        attunement: { line: "0 of 1 attuned.", members: [], steps: [] }, raiders: [], consumables: [],
      },
    ],
  },
  "/api/v2/raidteams?guild=cave": {
    gaps: { tanks: 0, healers: 0, damage: 1 },
    seats: [[{ name: "Tanker", approved: "Tanker", seat: "tank", class: "Warrior" }]],
    members: { Tanker: { level: 60, class: "Warrior", attuned: true, fire_resistance: 200 } },
  },
  "/api/v2/raidteams?guild=bonkers": {
    gaps: { tanks: 0, healers: 1, damage: 0 },
    seats: [[{ name: "Shield", approved: "Shield", seat: "tank", class: "Paladin" }]],
    members: { Shield: { level: 60, class: "Paladin", attuned: false, fire_resistance: 50 } },
  },
  "/api/v2/ragnaros?guild=cave": RAGNAROS,
  "/api/v2/ragnaros?guild=bonkers": RAGNAROS,
  "/api/wealth": {
    members: [{ name: "Tanker", class: "Warrior", present: true, money: 120000, bags_used: 10, bags_total: 16 }],
    family: { Grug: { total: 255000, members: [{ name: "Tanker", class: "Warrior", present: true, money: 120000 }] } },
    auctions: { listings: [{ item: ITEM, owner: "Tanker", has_bid: false, start: { total: 150 }, bid: { total: 0 }, buyout_label: null, buyout: { total: 0 }, expires_at: null }], any: true, tracked: false, caveat: "Live only." },
  },
  "/api/trades": { trades: [], professions: [{ name: "Blacksmithing", crafters: [{ name: "Tanker", skill: 300, max: 300 }] }] },
  "/api/decree": { decrees: [] },
  "/api/v3/server": {
    generated_at: 1700000000,
    partial: false,
    sources: { eye: { state: "ok", checked_at: 1700000000 } },
    unknowns: [],
    data: {
      verdict: { tone: "ok", label: "Realm up", tiers_on: 1, tiers_total: 1, stale: false },
      eye: {
        checked_at: 1700000000, stale: false,
        tiers: [{ tier: "world", state: "ON", value: "up", headline: "World up", switch: "", expanded: false }],
        strip: [],
      },
      whats_live: { expanded: false, checked_at: 1700000000, bridge: {}, realm: { state: "UP" }, prs: [], unmeasured: [] },
      upstream: { expanded: false, checked_at: 1700000000, state: "ready", rows: [] },
    },
  },
};

const rules390 = loadAppRules(APP_DIR, PORTRAIT_TOUCH);
const rules844 = loadAppRules(APP_DIR, LANDSCAPE_TOUCH);
const views = new Set();
const portrait = {};
const landscape = {};

for (const hash of ROUTES) {
  const parsed = parse(hash);
  const r = resolve(parsed);
  if (r.redirect) throw new Error("unexpected redirect for " + hash);
  views.add(r.view);
  const mod = (await import(APP_URI + "/views/" + r.view + ".js")).default;
  for (const [bucket, rules, isPhone] of [[portrait, rules390, true], [landscape, rules844, false]]) {
    const ctx = {
      view: r.view, section: r.section, params: r.params, query: parsed.query, hash, isPhone, previousVisit: 0,
      get: (p) => {
        if (p in FIXTURES) return { data: FIXTURES[p], at: 1, error: null };
        if (p.startsWith("/api/v2/gear/changes")) return { data: { changes: [] }, at: 1, error: null };
        return { data: undefined, at: 0, error: null, loading: true };
      },
    };
    const body = String(mod.render(ctx));
    const thumb = mod.thumb ? mod.thumb(ctx) : null;
    const full = renderShell(r.section, hash, thumb, body);
    const res = auditHtml(full, rules, hash);
    bucket[hash] = { total: res.total, offenders: res.offenders };
  }
}
console.log(JSON.stringify({ views: [...views].sort(), portrait, landscape }));
"""
            prelude = (
                "const AUDIT_URI = %s;\n"
                "const APP_URI = %s;\n"
                "const APP_DIR = %s;\n"
                "const ROUTES = %s;\n"
                % (
                    json.dumps(audit_uri),
                    json.dumps(root.as_uri()),
                    json.dumps(str(APP)),
                    json.dumps(routes),
                )
            )
            out = subprocess.run(
                [shutil.which("node"), "--input-type=module", "-e", prelude + script],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        if out.returncode != 0:
            raise AssertionError(out.stderr)
        got = json.loads(out.stdout.strip().splitlines()[-1])

        expected_views = sorted(
            [
                "attention",
                "economy",
                "family",
                "gaming",
                "gear",
                "gearchanges",
                "guild",
                "guilds",
                "map",
                "member",
                "members",
                "nextserver",
                "notfound",
                "now",
                "operator",
                "quests",
                "raid",
                "run",
                "server",
            ]
        )
        self.assertEqual(got["views"], expected_views)

        portrait_failures = {}
        landscape_failures = {}
        for hash_route in routes:
            p_res = got["portrait"][hash_route]
            l_res = got["landscape"][hash_route]
            self.assertGreater(
                p_res["total"], 0, f"no targets audited on {hash_route} at 390px"
            )
            self.assertGreater(
                l_res["total"], 0, f"no targets audited on {hash_route} at 844px"
            )
            p_off = [
                o
                for o in p_res["offenders"]
                if (hash_route, o["tag"], o["class"], o["href"])
                not in known_portrait_offenders
            ]
            if p_off:
                portrait_failures[hash_route] = p_off
            if l_res["offenders"]:
                landscape_failures[hash_route] = l_res["offenders"]

        self.assertEqual(
            portrait_failures, {}, f"portrait 390px offenders: {portrait_failures}"
        )
        self.assertEqual(
            landscape_failures, {}, f"landscape 844px offenders: {landscape_failures}"
        )


# A two-handed staff as /api/item answers it, with every kind of line.
STAFF = {
    "entry": 2042,
    "name": "Staff of Westfall",
    "quality": 3,
    "tooltip": {
        "name": "Staff of Westfall",
        "quality": 3,
        "item_level": 24,
        "binding": "Binds when picked up",
        "slot": "Two-Hand",
        "kind": "Staff",
        "damage": {"min": 49.0, "max": 74.0, "speed": 3.0, "dps": 20.5},
        "armor": 10,
        "block": 5,
        "stats": ["+11 Spirit", "+5 Intellect"],
        "resistances": ["+5 Fire Resistance"],
        "enchant": ["Crusader"],
        "durability": "90 / 90",
        "classes": ["Mage"],
        "requires_level": 20,
        "effects": ["Equip: Increases healing done by up to 4."],
        "set": "Westfall Set",
        "flavor": "Old wood",
    },
    "sources": [
        {
            "kind": "drop",
            "boss": "Edwin VanCleef",
            "where": "The Deadmines",
            "chance": 12.34,
        },
        {"kind": "quest", "quest": "The Defias Brotherhood", "zone": "Westfall"},
    ],
}


def card_lines(payload, art=None):
    """tooltip.lines() run under node: the card's markup, one string a line."""
    script = (
        'const T = await import("./tooltip.js");\nconsole.log(JSON.stringify(T.lines(%s, "Staff", %s).map(String)));\n'
        % (
            json.dumps(payload),
            json.dumps(art),
        )
    )
    files = {
        "tooltip.js": (APP / "tooltip.js").read_text(encoding="utf-8"),
        "modal.js": (APP / "modal.js").read_text(encoding="utf-8"),
        "ui.js": (APP / "ui.js").read_text(encoding="utf-8"),
        "api.js": API_STUB,
    }
    return node_dir(files, script)


def text_of(markup):
    return re.sub(r"<[^>]+>", "", markup)


def tipcard_rules():
    """The declarations of every `.tipcard ...` rule in app.css, by selector."""
    css = re.sub(
        r"/\*.*?\*/", "", (APP / "app.css").read_text(encoding="utf-8"), flags=re.S
    )
    out = {}
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        for one in sel.split(","):
            one = one.strip()
            if one.startswith(".tipcard ") or one.startswith(".item-sheet "):
                out.setdefault(one, "")
                out[one] += body
    return out


class TheItemCardLines(unittest.TestCase):
    def test_two_cell_rows_are_separate_cells_left_and_right(self):
        lines = card_lines(STAFF)
        rows = [text_of(x) for x in lines]
        self.assertIn("Two-Hand Staff", rows)
        self.assertIn("49 - 74 Damage Speed 3.00", rows)
        self.assertIn("Item level 24 Rare", rows)
        self.assertIn("Source: Drop 12.3% chance", rows)
        joined = "".join(rows)
        for glued in ("Two-HandStaff", "DamageSpeed", "24Rare"):
            self.assertNotIn(glued, joined)
        slot = next(x for x in lines if "Two-Hand" in x)
        self.assertIn(
            '<span class="ln-l">Two-Hand</span> <span class="ln-r">Staff</span>', slot
        )

    def test_lines_take_the_game_colours(self):
        lines = card_lines(STAFF)
        cls = {text_of(x): re.search(r'class="([^"]*)"', x).group(1) for x in lines}
        self.assertEqual(cls["+11 Spirit"], "ln")
        self.assertEqual(
            cls["Equip: Increases healing done by up to 4."], "ln ln-bonus"
        )
        self.assertEqual(cls["Requires level 20"], "ln ln-req")
        self.assertEqual(cls["Classes: Mage"], "ln ln-req")
        self.assertEqual(cls["Source: Drop 12.3% chance"], "ln ln-src ln-sep")
        self.assertEqual(cls["The Defias Brotherhood, Westfall"], "ln ln-where")

    def test_the_sheet_name_row_carries_the_icon_or_the_slot_mark(self):
        icon = card_lines(STAFF, {"icon": "https://example.com/staff.jpg"})[0]
        self.assertIn('class="ln ln-name tq3"', icon)
        self.assertIn('<img class="ticon" src="https://example.com/staff.jpg"', icon)
        mark = card_lines(STAFF, {"mark": "MH"})[0]
        self.assertIn('<span class="ticon noicon" aria-hidden="true">MH</span>', mark)
        self.assertNotIn("ticon", card_lines(STAFF)[0])

    def test_one_set_of_rules_styles_every_line_in_both_cards(self):
        tooltip = (APP / "tooltip.js").read_text(encoding="utf-8")
        self.assertIn('tip.className = "tip tipcard"', tooltip)
        self.assertIn('<div class="tip-body tipcard">', tooltip)
        rules = tipcard_rules()
        drawn = set()
        for line in card_lines(STAFF, {"mark": "MH"}):
            for c in re.findall(r'class="([^"]*)"', line):
                drawn.update(c.split())
        drawn -= {"noicon"}
        for cls in sorted(drawn):
            with self.subTest(cls=cls):
                self.assertTrue(
                    any(sel.split()[-1].endswith("." + cls) for sel in rules), cls
                )
        self.assertIn("justify-content: space-between", rules[".tipcard .ln"])

    def test_every_card_colour_reads_at_4_5_on_the_card(self):
        rules = tipcard_rules()
        self.assertIn(".tipcard a", rules)
        self.assertIn(".tipcard a:hover", rules)
        self.assertIn(".tipcard a:focus-visible", rules)
        css = re.sub(
            r"/\*.*?\*/", "", (APP / "app.css").read_text(encoding="utf-8"), flags=re.S
        )
        tip_block = re.search(r"(?m)^\.tip\s*\{([^}]*)\}", css)
        self.assertIsNotNone(tip_block)
        self.assertNotIn("pointer-events: none", tip_block.group(1))
        for theme_name, palette in themes().items():
            ground = palette["--tip-bg"]
            colours = []
            for sel, body in rules.items():
                for value in re.findall(r"(?<![\w-])color:\s*([^;]+);", body):
                    value = value.strip()
                    if value.startswith("var("):
                        value = palette[value[4:-1]]
                    if value == "currentColor":
                        continue
                    colours.append((sel, value))
            self.assertGreaterEqual(len(colours), 14)
            for sel, value in colours:
                with self.subTest(theme=theme_name, sel=sel, colour=value):
                    self.assertGreaterEqual(contrast(value, ground), 4.5)

    def test_a_long_line_wraps_inside_a_375px_phone(self):
        # A flex child will not shrink below its longest word unless its
        # minimum width is dropped, so a long name or source would push the
        # sheet past the screen edge; the short right cell never shrinks.
        rules = tipcard_rules()
        self.assertIn("min-width: 0", rules[".tipcard .ln-l"])
        self.assertIn("overflow-wrap: anywhere", rules[".tipcard .ln-l"])
        self.assertIn("flex-shrink: 0", rules[".tipcard .ln-r"])


class TheTabRow(unittest.TestCase):
    def test_a_tab_never_shrinks_below_its_label(self):
        # A min-width on a flex item drops its automatic minimum, so the row
        # would squeeze the labels into each other instead of scrolling.
        css = (APP / "app.css").read_text(encoding="utf-8")
        for body in re.findall(r"\.tabs a \{([^}]*)\}", css):
            if "min-width" in body:
                self.assertIn("flex-shrink: 0", body)


class TheReducedMotion(unittest.TestCase):
    def test_css_motion_stops_when_the_system_asks(self):
        css = (APP / "app.css").read_text(encoding="utf-8")
        block = css[css.index("@media (prefers-reduced-motion: reduce)") :]
        block = block[: block.index("}\n}") + 3]
        for rule in ("animation: none !important", "transition: none !important"):
            self.assertIn(rule, block)

    def test_script_motion_asks_the_system_first(self):
        # CSS cannot stop motion a script starts: a smooth scroll or a model
        # that turns by itself has to ask for itself.
        movers = re.compile(r'behavior:\s*"smooth"|r\.azimuth \+ TURN')
        for path in sorted(APP.rglob("*.js")):
            text = path.read_text(encoding="utf-8")
            if movers.search(text):
                with self.subTest(path=path.name):
                    self.assertIn("prefers-reduced-motion: reduce", text)
                    self.assertNotIn('behavior: "smooth"', text)


MODAL_DOM = r"""
class NodeEl {
  constructor(tag, attrs = {}) {
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    this.hidden = false;
    this.disabled = false;
    this.children = [];
    this.parentElement = null;
    this.listeners = {};
    this.className = "";
    this.id = "";
    this.value = "";
    this.textContent = "";
    this.isConnected = true;
    this._markup = "";
    for (const [k, v] of Object.entries(attrs)) this.setAttribute(k, v);
  }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
    if (k === "id") this.id = String(v);
    if (k === "class") this.className = String(v);
  }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  hasAttribute(k) { return k in this.attrs; }
  removeAttribute(k) { delete this.attrs[k]; if (k === "id") this.id = ""; }
  appendChild(c) { c.parentElement = this; this.children.push(c); return c; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  contains(node) {
    let cur = node;
    while (cur) { if (cur === this) return true; cur = cur.parentElement; }
    return false;
  }
  closest(sel) {
    let cur = this;
    while (cur) {
      if (matchesSel(cur, sel)) return cur;
      cur = cur.parentElement;
    }
    return null;
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (n) => {
      for (const c of n.children) {
        if (matchesSel(c, sel)) out.push(c);
        walk(c);
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  getClientRects() { return this.hidden ? [] : [{ width: 10, height: 10 }]; }
  focus() { globalThis.document.activeElement = this; }
  scrollIntoView() {}
}
function matchesOne(el, part) {
  part = part.trim();
  if (!part) return false;
  if (part === '[hidden]') return el.hidden || el.hasAttribute("hidden");
  if (part === '[inert]') return el.hasAttribute("inert");
  if (part === '[role="dialog"]') return el.getAttribute("role") === "dialog";
  if (part === '[data-close]') return el.hasAttribute("data-close");
  if (part === 'a[href]') return el.tagName === "A" && el.hasAttribute("href");
  if (part === 'button:not([disabled])') return el.tagName === "BUTTON" && !el.disabled && !el.hasAttribute("disabled");
  if (part === 'summary') return el.tagName === "SUMMARY";
  if (part.startsWith('input:')) return el.tagName === "INPUT" && !el.disabled && el.getAttribute("type") !== "hidden";
  if (part.startsWith('select:')) return el.tagName === "SELECT" && !el.disabled;
  if (part.startsWith('textarea:')) return el.tagName === "TEXTAREA" && !el.disabled;
  if (part === '[tabindex]:not([tabindex="-1"])') return el.hasAttribute("tabindex") && el.getAttribute("tabindex") !== "-1";
  if (part === 'input') return el.tagName === "INPUT";
  if (part.startsWith(".")) return (el.className || "").split(/\s+/).includes(part.slice(1));
  if (part.startsWith("#")) return el.id === part.slice(1);
  return el.tagName === part.toUpperCase();
}
function matchesSel(el, sel) {
  return sel.split(",").some((p) => matchesOne(el, p));
}
const docListeners = {};
const winListeners = {};
const appRoot = new NodeEl("div", { id: "app" });
const skipLink = new NodeEl("button", { class: "skip" });
const itemTip = new NodeEl("div", { id: "item-tip" });
itemTip.hidden = true;
const body = new NodeEl("body");
body.appendChild(skipLink);
body.appendChild(appRoot);
body.appendChild(itemTip);
globalThis.document = {
  body,
  activeElement: null,
  createElement: (t) => new NodeEl(t),
  addEventListener: (type, fn) => { (docListeners[type] = docListeners[type] || []).push(fn); },
  querySelectorAll: (sel) => {
    if (sel === "body > #app, body > .skip") return [appRoot, skipLink];
    return body.querySelectorAll(sel);
  },
  getElementById: (id) => (id === "item-tip" ? itemTip : id === "app" ? appRoot : null),
  contains: (el) => !!el && el.isConnected !== false,
};
globalThis.window = {
  addEventListener: (type, fn) => { (winListeners[type] = winListeners[type] || []).push(fn); },
};
function dispatchKey(key, shiftKey = false) {
  const ev = { key, shiftKey, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
  (docListeners.keydown || []).forEach((fn) => fn(ev));
  return ev;
}
function dispatchHashChange() {
  (winListeners.hashchange || []).forEach((fn) => fn({}));
}
"""


class TheModalController(unittest.TestCase):
    def test_tab_and_shift_tab_wrap_inside_active_modal_and_fallback_to_dialog(self):
        script = (
            MODAL_DOM
            + r"""
const { openModal } = await import("./modal.js");
const scrim = new NodeEl("div", { class: "scrim" });
const dialog = new NodeEl("div", { role: "dialog" });
const first = new NodeEl("input", { id: "first" });
const mid = new NodeEl("a", { id: "mid", href: "#/now" });
const last = new NodeEl("button", { id: "last" });
dialog.appendChild(first);
dialog.appendChild(mid);
dialog.appendChild(last);
scrim.appendChild(dialog);
document.body.appendChild(scrim);

const handle = openModal({ scrim, dialog, onClose: () => handle.close() });
const out = {};
last.focus();
const tabFromLast = dispatchKey("Tab", false);
out.tab_wraps_to_first = document.activeElement === first && tabFromLast.defaultPrevented;

first.focus();
const shiftFromFirst = dispatchKey("Tab", true);
out.shift_tab_wraps_to_last = document.activeElement === last && shiftFromFirst.defaultPrevented;

dialog.focus();
const shiftFromDialog = dispatchKey("Tab", true);
out.shift_tab_from_dialog_wraps_to_last = document.activeElement === last && shiftFromDialog.defaultPrevented;

mid.focus();
const tabFromMid = dispatchKey("Tab", false);
out.tab_from_mid_not_prevented = !tabFromMid.defaultPrevented;

skipLink.focus();
const tabFromOutside = dispatchKey("Tab", false);
out.outside_focus_pulled_inside = document.activeElement === first && tabFromOutside.defaultPrevented;
handle.close();

// Dialog with no focusable descendants keeps focus on dialog container with tabindex="-1".
const emptyScrim = new NodeEl("div", { class: "scrim" });
const emptyDialog = new NodeEl("div", { role: "dialog" });
emptyScrim.appendChild(emptyDialog);
document.body.appendChild(emptyScrim);
const emptyHandle = openModal({ scrim: emptyScrim, dialog: emptyDialog, onClose: () => emptyHandle.close() });
const tabEmpty = dispatchKey("Tab", false);
out.empty_dialog_tabindex = emptyDialog.getAttribute("tabindex");
out.empty_dialog_keeps_focus = document.activeElement === emptyDialog && tabEmpty.defaultPrevented;
emptyHandle.close();

console.log(JSON.stringify(out));
"""
        )
        got = node_dir(
            {"modal.js": (APP / "modal.js").read_text(encoding="utf-8")}, script
        )
        self.assertEqual(
            got,
            {
                "tab_wraps_to_first": True,
                "shift_tab_wraps_to_last": True,
                "shift_tab_from_dialog_wraps_to_last": True,
                "tab_from_mid_not_prevented": True,
                "outside_focus_pulled_inside": True,
                "empty_dialog_tabindex": "-1",
                "empty_dialog_keeps_focus": True,
            },
        )

    def test_stacked_inert_toggling_escape_priority_and_hashchange_cleanup(self):
        script = (
            MODAL_DOM
            + r"""
const { openModal, stackDepth } = await import("./modal.js");
const trigger1 = new NodeEl("button", { id: "t1" });
const trigger2 = new NodeEl("button", { id: "t2" });
const scrim1 = new NodeEl("div", { class: "scrim" });
const dialog1 = new NodeEl("div", { role: "dialog" });
dialog1.appendChild(trigger2);
scrim1.appendChild(dialog1);
const scrim2 = new NodeEl("div", { class: "scrim" });
const dialog2 = new NodeEl("div", { role: "dialog" });
scrim2.appendChild(dialog2);

const out = {};
let closed1 = 0, closed2 = 0;
trigger1.focus();
const m1 = openModal({ scrim: scrim1, dialog: dialog1, onClose: (o) => { closed1++; m1.close(o); } });
out.m1_sets_bg_inert = appRoot.hasAttribute("inert") && skipLink.hasAttribute("inert") && !scrim1.hasAttribute("inert");

trigger2.focus();
const m2 = openModal({ scrim: scrim2, dialog: dialog2, onClose: (o) => { closed2++; m2.close(o); } });
out.m2_sets_lower_scrim_inert = scrim1.hasAttribute("inert") && !scrim2.hasAttribute("inert") && appRoot.hasAttribute("inert");

// #item-tip visible: Escape must not close top modal.
itemTip.hidden = false;
dispatchKey("Escape");
out.escape_skipped_when_tip_visible = stackDepth() === 2 && closed2 === 0;

// #item-tip hidden: Escape closes only top modal, restores lower scrim, keeps bg inert.
itemTip.hidden = true;
dispatchKey("Escape");
out.escape_closes_top = stackDepth() === 1 && closed2 === 1 && closed1 === 0;
out.lower_scrim_restored_bg_still_inert = !scrim1.hasAttribute("inert") && appRoot.hasAttribute("inert") && skipLink.hasAttribute("inert");
out.focus_restored_to_trigger2 = document.activeElement === trigger2;

// Closing m2 again is idempotent.
m2.close();
out.idempotent_close = stackDepth() === 1 && appRoot.hasAttribute("inert");

// hashchange closes remaining modals and clears inert on #app and .skip.
dispatchHashChange();
out.hashchange_clears_stack_and_inert = stackDepth() === 0 && !appRoot.hasAttribute("inert") && !skipLink.hasAttribute("inert");

console.log(JSON.stringify(out));
"""
        )
        got = node_dir(
            {"modal.js": (APP / "modal.js").read_text(encoding="utf-8")}, script
        )
        self.assertEqual(
            got,
            {
                "m1_sets_bg_inert": True,
                "m2_sets_lower_scrim_inert": True,
                "escape_skipped_when_tip_visible": True,
                "escape_closes_top": True,
                "lower_scrim_restored_bg_still_inert": True,
                "focus_restored_to_trigger2": True,
                "idempotent_close": True,
                "hashchange_clears_stack_and_inert": True,
            },
        )


class TheSearchCombobox(unittest.TestCase):
    def test_combobox_semantics_activedescendant_and_empty_status(self):
        script = (
            MODAL_DOM
            + r"""
// Minimal HTML parser for search.js scrim/list innerHTML assignments.
function parseSearchHtml(parent, htmlStr) {
  parent.children = [];
  const makeFromTag = (tag, attrStr) => {
    const el = new NodeEl(tag);
    for (const m of attrStr.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) {
      el.setAttribute(m[1], m[2] ?? "");
    }
    return el;
  };
  if (htmlStr.includes('class="search-box"')) {
    const box = new NodeEl("div", { class: "search-box", role: "dialog", "aria-modal": "true", "aria-label": "Search" });
    const row = new NodeEl("div", { class: "search-row" });
    const inpMatch = htmlStr.match(/<input\s+([^>]+)>/);
    const inp = makeFromTag("input", inpMatch ? inpMatch[1] : "");
    const closeBtn = new NodeEl("button", { type: "button", class: "btn btn-ghost", "data-close": "" });
    row.appendChild(inp);
    row.appendChild(closeBtn);
    box.appendChild(row);
    const statusMatch = htmlStr.match(/<div\s+([^>]*search-status[^>]*)>/);
    if (statusMatch) box.appendChild(makeFromTag("div", statusMatch[1]));
    const resMatch = htmlStr.match(/<div\s+([^>]*id="search-results"[^>]*)>/);
    const results = makeFromTag("div", resMatch ? resMatch[1] : 'id="search-results" class="search-results"');
    box.appendChild(results);
    parent.appendChild(box);
    return;
  }
  for (const m of htmlStr.matchAll(/<a\s+([^>]*class="search-hit"[^>]*)>/g)) {
    parent.appendChild(makeFromTag("a", m[1]));
  }
}
Object.defineProperty(NodeEl.prototype, "innerHTML", {
  get() { return this._markup; },
  set(v) { this._markup = String(v); parseSearchHtml(this, this._markup); },
});

const S = await import("./search.js");
const trigger = new NodeEl("button", { id: "open-search" });
trigger.focus();
S.open();

const scrim = document.body.children.find((c) => (c.className || "").includes("search-scrim"));
const box = scrim.querySelector(".search-box");
const input = scrim.querySelector("input");
const results = scrim.querySelector(".search-results");
const status = scrim.querySelector(".search-status");
const initialHits = results.querySelectorAll(".search-hit");

const out = {
  bg_inert_on_open: appRoot.hasAttribute("inert") && skipLink.hasAttribute("inert"),
  input_focused_sync: document.activeElement === input,
  role: input.getAttribute("role"),
  autocomplete: input.getAttribute("aria-autocomplete"),
  controls: input.getAttribute("aria-controls"),
  expanded_on_open: input.getAttribute("aria-expanded"),
  hit_ids: initialHits.map((h) => h.id),
  active_on_open: input.getAttribute("aria-activedescendant"),
  status_role: status && status.getAttribute("role"),
  status_live: status && status.getAttribute("aria-live"),
  status_outside_results: !!status && box.contains(status) && !results.contains(status),
  status_initial_empty: status && status.textContent === "",
};

const fireScrimKey = (key) => {
  const ev = { key, preventDefault() {} };
  (scrim.listeners.keydown || []).forEach((fn) => fn(ev));
};
fireScrimKey("ArrowDown");
out.active_after_down = input.getAttribute("aria-activedescendant");
out.selected_after_down = initialHits.map((h) => h.getAttribute("aria-selected"));
fireScrimKey("ArrowUp");
out.active_after_up = input.getAttribute("aria-activedescendant");

input.value = "zzzz_no_match";
(input.listeners.input || []).forEach((fn) => fn({ target: input }));
await new Promise((r) => setTimeout(r, 0));
out.expanded_when_empty = input.getAttribute("aria-expanded");
out.active_when_empty = input.getAttribute("aria-activedescendant");
out.status_when_empty = status.textContent;
out.focus_stays_on_input = document.activeElement === input;

dispatchKey("Escape");
out.closed_on_escape = !S.isOpen();
out.bg_restored_on_escape = !appRoot.hasAttribute("inert") && !skipLink.hasAttribute("inert");
out.focus_restored_to_trigger = document.activeElement === trigger;
out.expanded_after_close = input.getAttribute("aria-expanded");

console.log(JSON.stringify(out));
"""
        )
        files = {
            "search.js": (APP / "search.js").read_text(encoding="utf-8"),
            "modal.js": (APP / "modal.js").read_text(encoding="utf-8"),
            "ui.js": (APP / "ui.js").read_text(encoding="utf-8"),
            "families.js": "export const families = () => []; export const guilds = () => [];\n",
        }
        got = node_dir(files, script)
        self.assertEqual(
            got,
            {
                "bg_inert_on_open": True,
                "input_focused_sync": True,
                "role": "combobox",
                "autocomplete": "list",
                "controls": "search-results",
                "expanded_on_open": "true",
                "hit_ids": ["search-hit-0", "search-hit-1", "search-hit-2"],
                "active_on_open": "search-hit-0",
                "status_role": "status",
                "status_live": "polite",
                "status_outside_results": True,
                "status_initial_empty": True,
                "active_after_down": "search-hit-1",
                "selected_after_down": ["false", "true", "false"],
                "active_after_up": "search-hit-0",
                "expanded_when_empty": "false",
                "active_when_empty": None,
                "status_when_empty": 'Nothing matches "zzzz_no_match".',
                "focus_stays_on_input": True,
                "closed_on_escape": True,
                "bg_restored_on_escape": True,
                "focus_restored_to_trigger": True,
                "expanded_after_close": "false",
            },
        )

    def test_search_input_has_visible_inset_focus_ring(self):
        css = (APP / "app.css").read_text(encoding="utf-8")
        base = re.search(r"\.search-row input\s*\{([^}]*)\}", css)
        focus = re.search(r"\.search-row input:focus-visible\s*\{([^}]*)\}", css)
        self.assertIsNotNone(base)
        self.assertIsNotNone(focus)
        self.assertNotIn("outline: none", base.group(1))
        self.assertIn("outline: 2px solid var(--color-accent)", focus.group(1))
        self.assertRegex(focus.group(1), r"outline-offset:\s*-\d+px")


class MediaControlBar(unittest.TestCase):
    def test_shared_media_ctl_bar_styles_enforce_44px_scrim_pressed_and_focus(self):
        css = (APP / "app.css").read_text(encoding="utf-8")
        bar = re.search(r"\.media-ctl-bar\s*\{([^}]*)\}", css)
        btn = re.search(r"\.media-ctl-bar \.btn-icon\s*\{([^}]*)\}", css)
        pressed = re.search(
            r'\.media-ctl-bar \.btn-icon\[aria-pressed="true"\]\s*\{([^}]*)\}', css
        )
        focus = re.search(
            r"\.media-ctl-bar \.btn-icon:focus-visible\s*\{([^}]*)\}", css
        )
        self.assertIsNotNone(bar)
        self.assertIsNotNone(btn)
        self.assertIsNotNone(pressed)
        self.assertIsNotNone(focus)
        self.assertIn("min-width: 44px", btn.group(1))
        self.assertIn("min-height: 44px", btn.group(1))
        self.assertIn("rgba(", btn.group(1))
        self.assertIn("var(--color-accent)", pressed.group(1))
        self.assertIn("outline: 2px solid var(--color-accent-400)", focus.group(1))

    @unittest.skipUnless(shutil.which("node"), "node is needed to run app modules")
    def test_media_ctl_bar_helper_renders_accessible_group_and_escapes_inputs(self):
        script = r"""
import { mediaCtlBar } from "./ui.js";
const markup = String(mediaCtlBar('Model "Grug" controls', [
  { icon: "ph-arrow-counter-clockwise", label: "Turn <left>", focus: "m-left", data: { "model-ctl": "left" } },
  { icon: "ph-pause", label: "Pause spin", pressed: true, cls: "extra", data: { "model-ctl": "spin" } },
], "pd-ctls"));
console.log(JSON.stringify(markup));
"""
        out = node_dir({"ui.js": (APP / "ui.js").read_text(encoding="utf-8")}, script)
        self.assertIn('class="media-ctl-bar pd-ctls"', out)
        self.assertIn('role="group"', out)
        self.assertIn('aria-label="Model &quot;Grug&quot; controls"', out)
        self.assertIn('aria-label="Turn &lt;left&gt;"', out)
        self.assertIn('data-focus="m-left"', out)
        self.assertIn('aria-pressed="true"', out)
        self.assertIn('class="btn btn-icon extra"', out)


@unittest.skipUnless(shutil.which("node"), "node is needed to run app modules")
class StreamPauseControls(unittest.TestCase):
    def _run_streams(self, body):
        harness = (
            r"""
const intervals = [];
let nextId = 1;
globalThis.setInterval = (fn, ms) => { const id = nextId++; intervals.push({ id, fn, ms, cleared: false }); return id; };
globalThis.clearInterval = (id) => { const it = intervals.find((x) => x.id === id); if (it) it.cleared = true; };
globalThis.setTimeout = () => 0;
globalThis.clearTimeout = () => {};
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.children = [];
    this.attrs = {};
    this.dataset = {};
    this.style = {};
    this.listeners = {};
    this.classList = { toggle() {}, add() {}, remove() {}, contains() { return false; } };
    this.className = "";
    this.textContent = "";
    this.id = "";
    this.type = "";
    this.parentElement = null;
    this.playCalls = 0;
    this.pauseCalls = 0;
    this.paused = true;
    this.muted = true;
    this.readyState = 4;
    this.videoWidth = 640;
    this.videoHeight = 360;
    this.currentTime = 1;
  }
  appendChild(c) {
    if (c && typeof c === "object" && c.parentElement) {
      const i = c.parentElement.children.indexOf(c);
      if (i >= 0) c.parentElement.children.splice(i, 1);
    }
    if (c && typeof c === "object") c.parentElement = this;
    this.children.push(c);
    return c;
  }
  append(...xs) { xs.forEach((x) => this.appendChild(typeof x === "string" ? { textContent: x } : x)); }
  replaceChildren(...xs) { this.children = []; this.append(...xs); }
  get firstChild() { return this.children[0] || null; }
  get lastChild() { return this.children[this.children.length - 1] || null; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  hasAttribute(k) { return k in this.attrs; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); }
  fire(ev, arg) { (this.listeners[ev] || []).forEach((fn) => fn(arg || { stopPropagation() {}, preventDefault() {} })); }
  play() { this.playCalls++; this.paused = false; return Promise.resolve(); }
  pause() { this.pauseCalls++; this.paused = true; }
  focus() {}
  remove() {
    if (this.parentElement) {
      const i = this.parentElement.children.indexOf(this);
      if (i >= 0) this.parentElement.children.splice(i, 1);
      this.parentElement = null;
    }
  }
}
const docListeners = {};
const docBody = new El("body");
globalThis.document = {
  body: docBody,
  hidden: false,
  fullscreenElement: null,
  createElement: (t) => new El(t),
  createTextNode: (t) => ({ textContent: String(t) }),
  addEventListener: (ev, fn) => (docListeners[ev] ||= []).push(fn),
  querySelector: () => null,
  querySelectorAll: () => [],
  exitFullscreen: () => { globalThis.document.fullscreenElement = null; return Promise.resolve(); },
};
globalThis.location = { protocol: "http:" };
globalThis.CSS = { escape: (s) => String(s) };
globalThis.window = {
  matchMedia: () => ({ matches: false }),
  addEventListener: () => {},
  setInterval: globalThis.setInterval,
  clearInterval: globalThis.clearInterval,
  speechSynthesis: { cancel() {} },
};
let lastPc = null;
globalThis.RTCPeerConnection = class {
  constructor() { lastPc = this; this.connectionState = "new"; this.iceConnectionState = "new"; this.iceGatheringState = "complete"; }
  addTransceiver() {}
  async createOffer() { return { sdp: "v=0", type: "offer" }; }
  async setLocalDescription(d) { this.localDescription = d; }
  async setRemoteDescription() {}
  close() {}
};
globalThis.window.RTCPeerConnection = globalThis.RTCPeerConnection;
globalThis.fetch = async () => ({ ok: true, status: 201, text: async () => "v=0", headers: { get: () => null } });
"""
            + body
        )
        files = {
            "ui.js": (APP / "ui.js").read_text(encoding="utf-8"),
            "api.js": "export const u = (p) => p;\n",
            "families.js": "export const familyKeys = () => ['Grug', 'Zug'];\n",
            "views/now/streams.js": (APP / "views" / "now" / "streams.js").read_text(
                encoding="utf-8"
            ),
            "views/now/whep.js": (APP / "views" / "now" / "whep.js").read_text(
                encoding="utf-8"
            ),
            "views/now/dark.js": (APP / "views" / "now" / "dark.js").read_text(
                encoding="utf-8"
            ),
            "views/now/chatvoice.js": (
                APP / "views" / "now" / "chatvoice.js"
            ).read_text(encoding="utf-8"),
        }
        return node_dir(files, harness)

    def test_per_tile_pause_persists_across_redraws_audio_fullscreen_and_tracks(self):
        got = self._run_streams(
            r"""
const S = await import("./views/now/streams.js");
const ageEl = new El("span");
ageEl.setAttribute("data-frame-age", "Grug");
document.querySelectorAll = (sel) => (sel === "[data-frame-age]" ? [ageEl] : []);

const slot = new El("div");
slot.getAttribute = (k) => (k === "data-stream" ? "Grug" : null);
S.mount({ querySelectorAll: (sel) => (sel === "[data-stream]" ? [slot] : []) });
S.connect("Grug", "/whep/grug");
await Promise.resolve();

const pic = slot.firstChild;
const video = pic.children.find((c) => c.tagName === "VIDEO");
const bar = pic.children.find((c) => c.className.includes("media-ctl-bar"));
const pauseBtn = bar.children.find((c) => c.className.includes("st-pause"));
const fullBtn = bar.children.find((c) => c.className.includes("st-full"));
const badge = pic.children.find((c) => c.className === "st-badge");

// Simulate live track arriving before pause.
video.playCalls = 0;
lastPc.ontrack({ streams: [{ id: "s1" }] });
const playOnInitialTrack = video.playCalls;

// Click per-tile pause.
pauseBtn.fire("click");
const pausedState = {
  isPaused: S.isPaused("Grug"),
  ariaPressed: pauseBtn.getAttribute("aria-pressed"),
  ariaLabel: pauseBtn.getAttribute("aria-label"),
  dataFocus: pauseBtn.getAttribute("data-focus"),
  fullDataFocus: fullBtn.getAttribute("data-focus"),
  dataPaused: pic.dataset.paused || null,
  badgeText: badge.lastChild ? badge.lastChild.textContent : badge.textContent,
  ageText: ageEl.textContent,
  pauseCalls: video.pauseCalls,
  darkIntervalsCleared: intervals.filter((it) => it.ms !== 1000).every((it) => it.cleared),
};

// Redraw (re-mount), audio toggle, fullscreen enter/exit, and late ontrack must NOT call video.play().
video.playCalls = 0;
const slot2 = new El("div");
slot2.getAttribute = slot.getAttribute;
S.mount({ querySelectorAll: (sel) => (sel === "[data-stream]" ? [slot2] : []) });
S.toggleHear("Grug");
pic.requestFullscreen = () => { document.fullscreenElement = pic; return Promise.resolve(); };
fullBtn.fire("click");
document.fullscreenElement = null;
document.querySelector = (sel) => (sel === '[data-stream="Grug"]' ? slot2 : null);
(docListeners.fullscreenchange || []).forEach((fn) => fn());
lastPc.ontrack({ streams: [{ id: "s2" }] });
const playsWhilePaused = video.playCalls;
const stillPausedAfterOps = S.isPaused("Grug") && pic.dataset.paused === "1" && pauseBtn.getAttribute("aria-pressed") === "true";

// Resume via pause button.
pauseBtn.fire("click");
const resumedState = {
  isPaused: S.isPaused("Grug"),
  ariaPressed: pauseBtn.getAttribute("aria-pressed"),
  ariaLabel: pauseBtn.getAttribute("aria-label"),
  dataPaused: pic.dataset.paused || null,
  playCallsOnResume: video.playCalls,
};

console.log(JSON.stringify({ playOnInitialTrack, pausedState, playsWhilePaused, stillPausedAfterOps, resumedState }));
"""
        )
        self.assertEqual(got["playOnInitialTrack"], 1)
        self.assertEqual(
            got["pausedState"],
            {
                "isPaused": True,
                "ariaPressed": "true",
                "ariaLabel": "Resume Grug's stream",
                "dataFocus": "st-pause-Grug",
                "fullDataFocus": "st-full-Grug",
                "dataPaused": "1",
                "badgeText": "PAUSED",
                "ageText": "paused",
                "pauseCalls": 1,
                "darkIntervalsCleared": True,
            },
        )
        self.assertEqual(got["playsWhilePaused"], 0)
        self.assertTrue(got["stillPausedAfterOps"])
        self.assertEqual(
            got["resumedState"],
            {
                "isPaused": False,
                "ariaPressed": "false",
                "ariaLabel": "Pause Grug's stream",
                "dataPaused": None,
                "playCallsOnResume": 1,
            },
        )

    def test_pause_all_streams_toggles_existing_and_newly_mounted_tiles(self):
        got = self._run_streams(
            r"""
const S = await import("./views/now/streams.js");
const slotA = new El("div");
slotA.getAttribute = (k) => (k === "data-stream" ? "Grug" : null);
S.mount({ querySelectorAll: (sel) => (sel === "[data-stream]" ? [slotA] : []) });

const pausedOn = S.togglePauseAll();
// Mount a second stream while pause-all is active.
const slotB = new El("div");
slotB.getAttribute = (k) => (k === "data-stream" ? "Zug" : null);
S.mount({ querySelectorAll: (sel) => (sel === "[data-stream]" ? [slotA, slotB] : []) });
const bothPaused = S.isPaused("Grug") && S.isPaused("Zug") && S.isAllPaused();

const pausedOff = S.togglePauseAll();
const bothResumed = !S.isPaused("Grug") && !S.isPaused("Zug") && !S.isAllPaused();
console.log(JSON.stringify({ pausedOn, bothPaused, pausedOff, bothResumed }));
"""
        )
        self.assertEqual(
            got,
            {
                "pausedOn": True,
                "bothPaused": True,
                "pausedOff": False,
                "bothResumed": True,
            },
        )


@unittest.skipUnless(shutil.which("node"), "node is needed to run app modules")
class ModelStageControls(unittest.TestCase):
    def _run_model(self, body, reduced_motion=False):
        script = (
            r"""
let rafQueue = [];
globalThis.requestAnimationFrame = (fn) => { rafQueue.push(fn); return rafQueue.length; };
globalThis.cancelAnimationFrame = () => {};
globalThis.performance = { now: () => 1000 };
globalThis.window = {
  matchMedia: (q) => ({ matches: %s && q.includes("reduced-motion") }),
  ZamModelViewer: null,
};
class FakeEl {
  constructor(tag, attrs = {}) {
    this.tagName = String(tag).toUpperCase();
    this.attrs = { ...attrs };
    this.dataset = {};
    this.children = [];
    this.listeners = {};
    this.classList = {
      _set: new Set((attrs.class || "").split(/\s+/).filter(Boolean)),
      add(c) { this._set.add(c); },
      remove(c) { this._set.delete(c); },
      contains(c) { return this._set.has(c); },
    };
    this.textContent = "";
    this.parentElement = null;
    this.isConnected = true;
    this.clientWidth = 280;
    this.clientHeight = 320;
  }
  appendChild(c) { c.parentElement = this; this.children.push(c); return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); }
  fire(ev, detail = {}) {
    let prevented = false;
    const e = { ...detail, preventDefault() { prevented = true; } };
    (this.listeners[ev] || []).forEach((fn) => fn(e));
    return prevented;
  }
  closest(sel) {
    if (sel === "[data-model-ctl]" && "data-model-ctl" in this.attrs) return this;
    return this.parentElement ? this.parentElement.closest(sel) : null;
  }
  querySelector(sel) {
    if (sel === "canvas") return this.find((n) => n.tagName === "CANVAS");
    if (sel === ".pd-portrait") return this.find((n) => n.classList.contains("pd-portrait"));
    if (sel === "[data-model-status]") return this.find((n) => "data-model-status" in n.attrs);
    if (sel === '[data-model-ctl="spin"]') return this.find((n) => n.attrs["data-model-ctl"] === "spin");
    if (sel === ".pd-stage") return this.find((n) => n.classList.contains("pd-stage"));
    if (sel === ".pd-model") return this.find((n) => n.classList.contains("pd-model"));
    if (sel === "i") return this.find((n) => n.tagName === "I");
    return null;
  }
  querySelectorAll(sel) {
    if (sel === ".pd-model") return this.findAll((n) => n.classList.contains("pd-model"));
    return [];
  }
  find(pred) {
    for (const c of this.children) {
      if (pred(c)) return c;
      const got = c.find(pred);
      if (got) return got;
    }
    return null;
  }
  findAll(pred, out = []) {
    for (const c of this.children) {
      if (pred(c)) out.push(c);
      c.findAll(pred, out);
    }
    return out;
  }
}
globalThis.document = {
  hidden: false,
  head: new FakeEl("head"),
  createElement: (t) => new FakeEl(t),
  addEventListener: () => {},
  removeEventListener: () => {},
};
"""
            % ("true" if reduced_motion else "false")
            + body
        )
        files = {
            "ui.js": (APP / "ui.js").read_text(encoding="utf-8"),
            "api.js": "export const u = (p) => p;\n",
            "views/_model.js": (APP / "views" / "_model.js").read_text(
                encoding="utf-8"
            ),
        }
        return node_dir(files, script)

    def test_model_stage_markup_has_toolbar_live_region_and_updated_fallback(self):
        got = self._run_model(
            r"""
const M = await import("./views/_model.js");
const htmlStr = String(M.modelStage({
  name: "Grug",
  model: { race: 2, gender: 0, face: 1, skin: 2, hairStyle: 3, hairColor: 4, facialStyle: 5, items: [[1, 100]] },
}));
console.log(JSON.stringify(htmlStr));
"""
        )
        self.assertIn('tabindex="0"', got)
        self.assertIn('role="region"', got)
        self.assertIn('data-focus="model-stage-Grug"', got)
        self.assertIn('class="media-ctl-bar pd-ctls"', got)
        self.assertIn('data-model-ctl="left"', got)
        self.assertIn('data-model-ctl="right"', got)
        self.assertIn('data-model-ctl="spin"', got)
        self.assertIn('data-model-ctl="reset"', got)
        self.assertIn('data-focus="model-left-Grug"', got)
        self.assertIn('data-focus="model-right-Grug"', got)
        self.assertIn('data-focus="model-spin-Grug"', got)
        self.assertIn('data-focus="model-reset-Grug"', got)
        self.assertIn('role="status" aria-live="polite"', got)
        self.assertIn("3D model, use drag or controls to turn", got)

    def test_model_controls_keyboard_canvas_naming_and_reduced_motion(self):
        got = self._run_model(
            r"""
const M = await import("./views/_model.js");
let viewerInst = null;
const stage = new FakeEl("div", { class: "pd-stage", "data-model": "Grug" });
const portrait = new FakeEl("div", { class: "pd-portrait" });
const spinBtn = new FakeEl("button", { "data-model-ctl": "spin", "aria-pressed": "false", "aria-label": "Pause spin, Grug" });
spinBtn.appendChild(new FakeEl("i", { class: "ph ph-pause" }));
const leftBtn = new FakeEl("button", { "data-model-ctl": "left" });
const rightBtn = new FakeEl("button", { "data-model-ctl": "right" });
const resetBtn = new FakeEl("button", { "data-model-ctl": "reset" });
const status = new FakeEl("span", { "data-model-status": "" });
stage.appendChild(portrait);
stage.appendChild(leftBtn);
stage.appendChild(rightBtn);
stage.appendChild(spinBtn);
stage.appendChild(resetBtn);
stage.appendChild(status);

const ctrl = M.createModelController({
  stillMotion: () => true,
  createPane: () => new FakeEl("div", { class: "pd-pane" }),
  buildViewer: (_name, _stage, _model, entry) => {
    const canvas = new FakeEl("canvas");
    entry.pane.appendChild(canvas);
    viewerInst = {
      canvas,
      renderer: {
        azimuth: 0, zenith: 0, distance: 6,
        actors: [{ loaded: true }],
        setSize() {},
        onResize() {},
      },
      destroy() {},
    };
    entry.viewer = viewerInst;
  },
});
ctrl.models.set("Grug", { race: 2, gender: 0, items: [] });
ctrl.bindStage(stage, "Grug");
ctrl.place(stage, "Grug");
await Promise.resolve();
// Run one rAF frame so startLoop marks the model loaded and labels canvas.
if (rafQueue.length) rafQueue.shift()(1016);
ctrl.syncSpinButton(stage, "Grug");

const initial = {
  live: stage.classList.contains("live"),
  portraitHidden: portrait.getAttribute("aria-hidden"),
  canvasRole: viewerInst.canvas.getAttribute("role"),
  canvasLabel: viewerInst.canvas.getAttribute("aria-label"),
  spinPressedReducedMotion: spinBtn.getAttribute("aria-pressed"),
  spinLabelReducedMotion: spinBtn.getAttribute("aria-label"),
};

// Keyboard ArrowRight rotates +22.5 deg (Math.PI / 8), ArrowLeft rotates back to 0.
const rightPrevented = stage.fire("keydown", { key: "ArrowRight", target: stage });
const azAfterRight = viewerInst.renderer.azimuth;
const statusAfterRight = status.textContent;
stage.fire("keydown", { key: "ArrowLeft", target: stage });
const azAfterLeft = viewerInst.renderer.azimuth;

// Button click turns and Home resets.
stage.fire("click", { target: rightBtn });
const azAfterBtnRight = viewerInst.renderer.azimuth;
stage.fire("keydown", { key: "Home", target: stage });
const azAfterHome = viewerInst.renderer.azimuth;
const statusAfterHome = status.textContent;

// Space toggles spin from paused -> spinning -> paused.
const spacePrevented = stage.fire("keydown", { key: " ", target: stage });
const spinAfterSpace1 = { pressed: spinBtn.getAttribute("aria-pressed"), label: spinBtn.getAttribute("aria-label"), status: status.textContent };
stage.fire("click", { target: spinBtn });
const spinAfterClick = { pressed: spinBtn.getAttribute("aria-pressed"), label: spinBtn.getAttribute("aria-label"), status: status.textContent };

console.log(JSON.stringify({
  initial, rightPrevented, azAfterRight, statusAfterRight, azAfterLeft,
  azAfterBtnRight, azAfterHome, statusAfterHome, spacePrevented, spinAfterSpace1, spinAfterClick,
}));
""",
            reduced_motion=True,
        )
        self.assertEqual(
            got["initial"],
            {
                "live": True,
                "portraitHidden": "true",
                "canvasRole": "img",
                "canvasLabel": "Grug, 3D character model",
                "spinPressedReducedMotion": "true",
                "spinLabelReducedMotion": "Resume spin, Grug",
            },
        )
        self.assertTrue(got["rightPrevented"])
        self.assertAlmostEqual(got["azAfterRight"], math.pi / 8, places=6)
        self.assertIn("right", got["statusAfterRight"])
        self.assertAlmostEqual(got["azAfterLeft"], 0.0, places=6)
        self.assertAlmostEqual(got["azAfterBtnRight"], math.pi / 8, places=6)
        self.assertAlmostEqual(got["azAfterHome"], 0.0, places=6)
        self.assertIn("reset", got["statusAfterHome"].lower())
        self.assertTrue(got["spacePrevented"])
        self.assertEqual(got["spinAfterSpace1"]["pressed"], "false")
        self.assertEqual(got["spinAfterSpace1"]["label"], "Pause spin, Grug")
        self.assertEqual(got["spinAfterClick"]["pressed"], "true")
        self.assertEqual(got["spinAfterClick"]["label"], "Resume spin, Grug")


@unittest.skipUnless(shutil.which("node"), "node is needed to run app modules")
class SemanticRailSwitcherCards(unittest.TestCase):
    def test_rail_cards_are_articles_with_no_nested_interactive_controls(self):
        from test_app_now_families import Tree, agenda, render, wall_read

        wall = wall_read(("Grug", True), ("Zug", True))
        html_out = render(
            ["Grug", "Zug"],
            {
                "Grug": agenda("Grug"),
                "Zug": agenda("Zug", stalled=True),
            },
            wall=wall,
        )
        tree = Tree(html_out)
        cards = tree.find("fam-rail-card")
        self.assertEqual(len(cards), 1)
        card = cards[0]
        self.assertEqual(card.tag, "article")

        # No button inside button, and no video or data-stream slot inside a button.
        for node in card.walk():
            if node.tag == "button":
                descendants = list(node.walk())[1:]
                self.assertFalse(
                    any(d.tag == "button" for d in descendants),
                    "button must not nest another button",
                )
                self.assertFalse(
                    any(
                        d.tag == "video" or "data-stream" in d.attrs
                        for d in descendants
                    ),
                    "button must not wrap video or stream slot",
                )

        # Thumb and meta are siblings; stage button is non-nested with stable data-focus.
        direct_classes = [c.classes for c in card.children]
        self.assertTrue(any("rail-thumb" in cs for cs in direct_classes))
        self.assertTrue(any("rail-meta" in cs for cs in direct_classes))
        (stage_btn,) = [n for n in card.walk() if "rail-stage-btn" in n.classes]
        self.assertEqual(stage_btn.tag, "button")
        self.assertEqual(stage_btn.attrs.get("data-stage-fam"), "Zug")
        self.assertEqual(stage_btn.attrs.get("data-focus"), "stage-fam-Zug")
        # Pause-all button is present in the header with stable data-focus.
        pause_all = [n for n in tree.root.walk() if "data-pause-all" in n.attrs]
        self.assertEqual(len(pause_all), 1)
        self.assertEqual(pause_all[0].attrs.get("data-focus"), "pause-all-streams")


class StickyScrollPaddingAndFocusOutlines(unittest.TestCase):
    APP_CSS = (APP / "app.css").read_text(encoding="utf-8")

    def test_tokens_define_shared_sticky_geometry_in_root(self):
        root = block(":root {")
        for token in ("--tabs-h", "--thumb-h", "--view-bar-h", "--scroll-pad-gap"):
            with self.subTest(token=token):
                self.assertIn(token, root)

    def test_root_scroll_padding_and_has_selectors_cover_sticky_chrome(self):
        self.assertIn("scroll-padding-top:", self.APP_CSS)
        self.assertIn("scroll-padding-bottom:", self.APP_CSS)
        for selector in (
            "html:has(.tabs)",
            "html:has(.pd-jump)",
            "html:has(.eco-anchors)",
            "html:has(.qs-sticky)",
            "html:has(.gc-bar)",
            "html:has(.gc-bar):has(.gc-member-head)",
            "html:has(.ro-triage)",
            "html:has(.stage:not([hidden]):not([data-compact]))",
            'html:has([data-slot="thumb"]:not([hidden]))',
            "html:has(.update-toast)",
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, self.APP_CSS)

    def test_main_and_tabindex_targets_render_inset_focus_outline(self):
        self.assertNotIn(
            'main:focus-visible, [tabindex="-1"]:focus-visible { outline: none; }',
            self.APP_CSS,
        )
        self.assertRegex(
            self.APP_CSS,
            r'main:focus-visible,\s*\[tabindex="-1"\]:focus-visible\s*\{[^}]*'
            r"outline:\s*2px solid var\(--color-accent\);\s*outline-offset:\s*-2px;",
        )

    def test_view_sticky_offsets_reuse_shared_tokens_and_clear_mobile_topbar(self):
        members = (APP / "views" / "members.css").read_text(encoding="utf-8")
        gearchanges = (APP / "views" / "gearchanges.css").read_text(encoding="utf-8")
        economy = (APP / "views" / "economy.css").read_text(encoding="utf-8")
        quests = (APP / "views" / "quests.css").read_text(encoding="utf-8")

        self.assertIn("top: var(--tabs-h);", members)
        self.assertIn("var(--tabs-h)", members[members.index(".pd {") :])
        self.assertIn("top: var(--view-bar-h);", gearchanges)
        self.assertRegex(
            gearchanges,
            r"@media \(max-width: 759\.98px\)\s*\{[^}]*\.gc-bar\s*\{[^}]*var\(--header-h\)",
        )
        self.assertIn("top: var(--tabs-h);", economy)
        self.assertRegex(
            economy,
            r"@media \(max-width: 759\.98px\)\s*\{[^}]*\.eco-anchors\s*\{[^}]*var\(--header-h\)",
        )
        self.assertIn("top: var(--tabs-h);", quests)
        self.assertIn("var(--header-h)", quests)

    def test_stale_cache_banner_stays_in_normal_flow(self):
        m = re.search(r"\.banner\[data-stale-cache\]\s*\{([^}]*)\}", self.APP_CSS)
        self.assertIsNotNone(m)
        self.assertNotIn("position: fixed", m.group(1))

    @unittest.skipUnless(shutil.which("node"), "node is needed to run app modules")
    def test_update_toast_dismisses_on_escape_and_close_button_without_losing_focus(
        self,
    ):
        script = r"""
const docListeners = {};
class Node {
  constructor(tag, attrs = {}) {
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    this.children = [];
    this.parentNode = null;
    this.listeners = {};
    this.className = "";
    this.isConnected = true;
    this._markup = "";
    for (const [k, v] of Object.entries(attrs)) this.setAttribute(k, v);
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  removeChild(c) { this.children = this.children.filter((x) => x !== c); c.parentNode = null; c.isConnected = false; }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  contains(node) {
    let cur = node;
    while (cur) { if (cur === this) return true; cur = cur.parentNode; }
    return false;
  }
  closest(sel) {
    let cur = this;
    while (cur) {
      if (sel === '[data-update="dismiss"]' && cur.attrs["data-update"] === "dismiss") return cur;
      if (sel === '[data-update="reload"]' && cur.attrs["data-update"] === "reload") return cur;
      cur = cur.parentNode;
    }
    return null;
  }
  set innerHTML(v) {
    this._markup = String(v);
    this.children = [];
    if (this._markup.includes('data-update="reload"')) {
      this.appendChild(new Node("button", { "data-update": "reload" }));
    }
    if (this._markup.includes('data-update="dismiss"')) {
      this.appendChild(new Node("button", { "data-update": "dismiss" }));
    }
  }
  get innerHTML() { return this._markup; }
  focus() { globalThis.document.activeElement = this; }
}
function runCase(mode) {
  Object.keys(docListeners).forEach((k) => { delete docListeners[k]; });
  const body = new Node("body");
  const mainEl = new Node("main", { id: "main" });
  const linkEl = new Node("a", { id: "row-link" });
  body.appendChild(mainEl);
  mainEl.appendChild(linkEl);
  globalThis.location = { hash: "#/members", reload() {} };
  globalThis.window = {
    scrollY: 0,
    sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    addEventListener() {},
    setInterval() {},
    requestAnimationFrame(fn) { fn(); },
    scrollTo() {},
  };
  globalThis.document = {
    hidden: false,
    body,
    activeElement: linkEl,
    createElement: (t) => new Node(t),
    getElementById: (id) => (id === "main" ? mainEl : null),
    querySelector: (s) => (s === 'meta[name="overseer-build"]' ? { getAttribute: () => "0123456789ab" } : null),
    addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
    removeEventListener(type, fn) { docListeners[type] = (docListeners[type] || []).filter((x) => x !== fn); },
  };
  let realm = { app_build: "0123456789ab" };
  globalThis.__realm = () => realm;
  return import("./update.js?case=" + mode).then(async (U) => {
    U.install();
    await new Promise((r) => setTimeout(r, 0));
    realm = { app_build: "ba9876543210" };
    await U.check();
    const toast = body.children.find((c) => c.className === "update-toast");
    const dismissBtn = toast && toast.children.find((c) => c.attrs["data-update"] === "dismiss");
    if (mode === "escape") {
      let prevented = false;
      (docListeners.keydown || []).slice().forEach((fn) => fn({ key: "Escape", preventDefault() { prevented = true; } }));
      return {
        hasDismissBtn: !!dismissBtn,
        prevented,
        removed: !body.children.some((c) => c.className === "update-toast"),
        keptFocus: document.activeElement === linkEl,
        keydownCleaned: (docListeners.keydown || []).length === 0,
      };
    }
    (toast.listeners.focusin || []).forEach((fn) => fn({ target: dismissBtn, relatedTarget: linkEl }));
    dismissBtn.focus();
    (toast.listeners.click || []).forEach((fn) => fn({ target: dismissBtn }));
    return {
      removed: !body.children.some((c) => c.className === "update-toast"),
      restoredFocus: document.activeElement === linkEl,
      keydownCleaned: (docListeners.keydown || []).length === 0,
    };
  });
}
const escapeRes = await runCase("escape");
const clickRes = await runCase("click");
console.log(JSON.stringify({ escapeRes, clickRes }));
"""
        files = {
            "update.js": (APP / "update.js").read_text(encoding="utf-8"),
            "ui.js": (APP / "ui.js").read_text(encoding="utf-8"),
            "api.js": (
                "export const load = () => Promise.resolve({ data: globalThis.__realm() });\n"
                "export const peek = () => ({ data: globalThis.__realm() });\n"
                "export const onChange = () => {};\n"
            ),
        }
        got = node_dir(files, script)
        self.assertEqual(
            got,
            {
                "escapeRes": {
                    "hasDismissBtn": True,
                    "prevented": True,
                    "removed": True,
                    "keptFocus": True,
                    "keydownCleaned": True,
                },
                "clickRes": {
                    "removed": True,
                    "restoredFocus": True,
                    "keydownCleaned": True,
                },
            },
        )


class TheDarkRampsAreTheDesigns(unittest.TestCase):
    """The dark theme is lavender on midnight navy: every step leans blue."""

    def test_every_step_is_cool(self):
        css = (APP / "tokens.css").read_text(encoding="utf-8")
        dark = css[: css.index(':root[data-theme="light"]')]
        names = [
            f"--color-{ramp}-{step}"
            for ramp in ("accent", "neutral")
            for step in range(100, 1000, 100)
        ]
        names += ["--color-bg", "--color-surface", "--color-line", "--color-accent"]
        for name in names:
            with self.subTest(token=name):
                found = re.search(re.escape(name) + r": #([0-9A-Fa-f]{6});", dark)
                self.assertIsNotNone(found)
                red, _green, blue = bytes.fromhex(found.group(1))
                self.assertGreater(blue, red)


if __name__ == "__main__":
    unittest.main()
