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
            (root / name).write_text(text, encoding="utf-8")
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

    def _run_touch_audit(self, route, markup):
        audit_js = (HERE / "tests" / "touch_audit.mjs").read_text(encoding="utf-8")
        files = {
            "touch_audit.mjs": audit_js,
            "app.css": (APP / "app.css").read_text(encoding="utf-8"),
        }
        for name in ("quests.css", "economy.css", "map.css", "now.css", "guild.css"):
            files[name] = (APP / "views" / name).read_text(encoding="utf-8")
        script = (
            'import { loadAppRules, auditHtml } from "./touch_audit.mjs";\n'
            "const rules = loadAppRules(import.meta.dirname);\n"
            "const res = auditHtml(%s, rules, %s);\n"
            "console.log(JSON.stringify(res));\n"
            % (json.dumps(markup), json.dumps(route))
        )
        return node_dir(files, script)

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
            "<span>3 of 40 raid-ready (level 60)</span></article>"
            '<article class="card"><div class="row">'
            '<a class="card-title" href="#/guilds/bonkers">Bonkers</a>'
            '<span class="tag tag-neutral">Zug</span></div>'
            "<span>1 of 40 raid-ready (level 60)</span></article>"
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
        )
        res = self._run_touch_audit("map", markup)
        self.assertEqual(res["offenders"], [], res["offenders"])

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
        dark = themes()["dark"]
        ground = dark["--tip-bg"]
        colours = []
        for sel, body in tipcard_rules().items():
            for value in re.findall(r"(?<![\w-])color:\s*([^;]+);", body):
                value = value.strip()
                if value.startswith("var("):
                    value = dark[value[4:-1]]
                if value == "currentColor":
                    continue
                colours.append((sel, value))
        self.assertGreaterEqual(len(colours), 12)
        for sel, value in colours:
            with self.subTest(sel=sel, colour=value):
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


if __name__ == "__main__":
    unittest.main()
