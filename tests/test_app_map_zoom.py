"""The world map's touch pass (quadseven/wow-overseer#3377).

- Dots carry whether the member is inside an instance, so the page can
  split its count honestly instead of drawing instance members as if
  standing in the open world.
- Dots within 44 screen px of each other cluster into one count badge;
  the grouping is a pure function of the dots and the current scale, so
  it is pinned here without a browser.
- No label is ever clipped by the map edge: zone labels shift inside the
  viewBox or drop, member labels flip to end anchored near the right
  edge or drop. A missing label beats a clipped one. The same placement
  code draws the Now minimaps, so the pins here cover them too.
- Pinch zooms toward the pinch midpoint and a double tap zooms toward
  the tap point; both are driven through the view's own pointer
  handlers against a stand-in box.
- The map page leads with family chips, splits its continent count
  (placed, in an instance, position not read), names the guildmates on
  continents the map cannot draw, and caps each Where card at 8 names
  behind a show-all disclosure with no spectate buttons.

The JavaScript runs under node against small stand-ins for the browser.
"""

import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from test_app_flagship import app_file, needs_node, run_node

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"
NODE = shutil.which("node")


def run_app_node(script):
    """Run `script` as an ES module with the whole app tree beside it;
    it prints JSON on its last line (the test_perf_wave2 pattern)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        shutil.copytree(APP, root / "app")
        (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        (root / "run.js").write_text(script, encoding="utf-8")
        out = subprocess.run(
            [NODE, str(root / "run.js")],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    if out.returncode != 0:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout.strip().splitlines()[-1])


WM_FILES = {
    "views/now/worldmap.js": app_file("views/now/worldmap.js"),
    "ui.js": app_file("ui.js"),
}


@needs_node
class DotsCarryInstance(unittest.TestCase):
    def test_dots_for_keeps_the_instance_flag(self):
        got = run_node(
            WM_FILES,
            r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Eastern Kingdoms", aspect: 1, zones: [] };
const people = new Map([
  ["In", { family: true, color: "#fff", ghost: false, head: true }],
  ["Out", { family: false, color: "#fff", ghost: false, head: false }],
]);
const dots = wm.dotsFor(shape, "0", [
  { name: "In", continent: "0", u: 0.5, v: 0.5, zone: "Z", instance: true },
  { name: "Out", continent: "0", u: 0.25, v: 0.25, zone: "Z", instance: false },
], people);
console.log(JSON.stringify(dots.map((d) => [d.name, d.instance])));
""",
        )
        self.assertEqual(got, [["In", True], ["Out", False]])


@needs_node
class Clustering(unittest.TestCase):
    def cluster(self, dots, ppu):
        return run_node(
            WM_FILES,
            r"""
const wm = await import("./views/now/worldmap.js");
const out = wm.clusterDots(%s, %s);
console.log(JSON.stringify({
  singles: out.singles.map((d) => d.name),
  clusters: out.clusters.map((c) => ({ names: c.names, x: c.x, y: c.y, x0: c.x0, y0: c.y0, x1: c.x1, y1: c.y1 })),
}));
"""
            % (dots, ppu),
        )

    def test_close_dots_cluster_at_full_view_scale(self):
        # 10 units apart at 0.36 px per unit is 3.6 screen px: one badge.
        got = self.cluster(
            '[{ "name": "A", "x": 100, "y": 100 }, { "name": "B", "x": 110, "y": 100 }, { "name": "C", "x": 500, "y": 500 }]',
            "0.36",
        )
        self.assertEqual(got["singles"], ["C"])
        self.assertEqual(len(got["clusters"]), 1)
        self.assertEqual(got["clusters"][0]["names"], ["A", "B"])
        self.assertEqual(got["clusters"][0]["x"], 105)
        self.assertEqual(got["clusters"][0]["y"], 100)

    def test_dots_beyond_44_screen_px_stay_single(self):
        # 200 units apart at 0.36 px per unit is 72 screen px: no badge.
        got = self.cluster(
            '[{ "name": "A", "x": 100, "y": 100 }, { "name": "B", "x": 300, "y": 100 }]',
            "0.36",
        )
        self.assertEqual(got["singles"], ["A", "B"])
        self.assertEqual(got["clusters"], [])

    def test_a_chain_groups_into_one_badge_with_its_bounds(self):
        got = self.cluster(
            '[{ "name": "A", "x": 0, "y": 0 }, { "name": "B", "x": 30, "y": 0 }, { "name": "C", "x": 60, "y": 0 }]',
            "1",
        )
        self.assertEqual(got["singles"], [])
        self.assertEqual(len(got["clusters"]), 1)
        c = got["clusters"][0]
        self.assertEqual(c["names"], ["A", "B", "C"])
        self.assertEqual([c["x0"], c["y0"], c["x1"], c["y1"]], [0, 0, 60, 0])

    def test_a_bridge_dot_joins_both_groups_without_reordering_their_members(self):
        dots = [
            {"name": "A", "x": 0, "y": 0},
            {"name": "B", "x": 70, "y": 0},
            {"name": "Apart", "x": 200, "y": 0},
            {"name": "C", "x": 35, "y": 0},
        ]
        got = self.cluster(json.dumps(dots), "1")
        self.assertEqual(got["singles"], ["Apart"])
        self.assertEqual(
            got["clusters"],
            [
                {
                    "names": ["A", "B", "C"],
                    "x": 35,
                    "y": 0,
                    "x0": 0,
                    "y0": 0,
                    "x1": 70,
                    "y1": 0,
                }
            ],
        )


FAKE_BOX = r"""
function fakeBox(w, h) {
  const attrs = new Map();
  let lastHtml = "";
  const svgAttrs = {};
  const svg = {
    addEventListener() {},
    setAttribute(k, v) { svgAttrs[k] = String(v); },
    getBoundingClientRect: () => ({ width: w, height: h, left: 0, top: 0 }),
    _attrs: svgAttrs,
  };
  return {
    clientWidth: w, clientHeight: h,
    get innerHTML() { return lastHtml; },
    set innerHTML(v) { lastHtml = v; },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    addEventListener() {},
    removeEventListener() {},
    classList: { add() {}, remove() {} },
    querySelector(sel) {
      if (sel === "svg" && lastHtml.includes("<svg")) return svg;
      return null;
    },
    _svg: svg,
  };
}
function viewBoxOf(box) {
  if (box._svg._attrs.viewBox) return box._svg._attrs.viewBox.split(" ").map(Number);
  const m = /viewBox="([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+)"/.exec(box.innerHTML);
  return m ? m.slice(1).map(Number) : null;
}
const NO_TARGET = { closest: () => null };
function labels(html) {
  const out = [];
  const re = /<text ([^>]*)>([^<]*)<\/text>/g;
  let m;
  while ((m = re.exec(html))) {
    const attrs = {};
    const are = /([\w-]+)="([^"]*)"/g;
    let a;
    while ((a = are.exec(m[1]))) attrs[a[1]] = a[2];
    out.push({ attrs, text: m[2] });
  }
  return out;
}
// The label box model the placement code works to: a label is fs tall-ish
// and about 0.56 * fs per character wide, anchored per its text-anchor.
function labelBox(l) {
  const fs = Number(l.attrs["font-size"]);
  const w = fs * 0.56 * l.text.length;
  const x = Number(l.attrs.x), y = Number(l.attrs.y);
  const anchor = l.attrs["text-anchor"] || "start";
  const x0 = anchor === "middle" ? x - w / 2 : anchor === "end" ? x - w : x;
  return [x0, y - fs * 1.05 * 0.8, x0 + w, y + fs * 1.05 * 0.25];
}
"""


class ZoneLabelStyle(unittest.TestCase):
    def test_zone_labels_are_not_italic(self):
        # Zone labels render between 12 and 13px, always under the 14px
        # line below which they must not be italic.
        css = app_file("views/now.css")
        rule = next(line for line in css.splitlines() if line.startswith(".wm-zl {"))
        self.assertNotIn("italic", rule)


@needs_node
class ZoomControlAfterPinch(unittest.TestCase):
    def test_first_zoom_control_tap_works_and_redraw_retires_old_gesture(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const box = fakeBox(390, 390);
const captures = new Set();
box.addEventListener = (type, listener, capture) => {
  if (type === "click" && capture) captures.add(listener);
};
box.removeEventListener = (type, listener, capture) => {
  if (type === "click" && capture) captures.delete(listener);
};
const zoom = { getAttribute: () => "reset" };
const reset = { closest: (selector) => selector === "[data-zoom]" ? zoom : null };
const target = NO_TARGET;
function click(target) {
  let prevented = false, stopped = false;
  const event = {
    target,
    preventDefault() { prevented = true; },
    stopPropagation() { stopped = true; },
  };
  for (const listener of captures) listener(event);
  if (!stopped) box.onclick(event);
  return prevented;
}
const opts = {
  key: "zoom-control-after-pinch",
  shape: { name: "Kalimdor", aspect: 1, coast: [], zones: [] },
  dots: [], compact: false, focus: null, summary: "",
};
function pinch() {
  const point = (pointerId, clientX, type = "pointerdown") =>
    ({ pointerId, clientX, clientY: 195, target, pointerType: "touch", type });
  box.onpointerdown(point(1, 155));
  box.onpointerdown(point(2, 235));
  box.onpointermove(point(1, 75, "pointermove"));
  box.onpointerup(point(1, 75, "pointerup"));
  box.onpointerup(point(2, 235, "pointerup"));
  return viewBoxOf(box)[2];
}
wm.draw(box, opts);
const pinchedWidth = pinch();
const resetPrevented = click(reset);
const resetWidth = viewBoxOf(box)[2];
pinch();
const draggedMapClickPrevented = click(target);
click(reset);
pinch();
wm.draw(box, opts);
const freshMapClickPrevented = click(target);
console.log(JSON.stringify({
  pinchedWidth, resetPrevented, resetWidth, draggedMapClickPrevented, freshMapClickPrevented,
}));
""",
        )
        self.assertEqual(
            got,
            {
                "pinchedWidth": 500,
                "resetPrevented": False,
                "resetWidth": 1000,
                "draggedMapClickPrevented": True,
                "freshMapClickPrevented": False,
            },
        )


@needs_node
class ClusterBadges(unittest.TestCase):
    DOTS = (
        '[{ "name": "Aaa", "x": 100, "y": 100, "color": "#fff", "family": true, "head": false },'
        ' { "name": "Bbb", "x": 110, "y": 100, "color": "#fff", "family": false, "head": false },'
        ' { "name": "Ccc", "x": 900, "y": 900, "color": "#fff", "family": true, "head": true }]'
    )

    def test_full_map_draws_one_badge_for_a_dense_group(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [] };
const box = fakeBox(360, 360);
wm.draw(box, { key: "clu-full", shape, compact: false, focus: null, summary: "", dots: %s });
const html = box.innerHTML;
console.log(JSON.stringify({
  badges: (html.match(/data-cluster=/g) || []).length,
  badgeSays2: /data-cluster="0"[^>]*>[\s\S]*?<text[^>]*>2<\/text>/.test(html),
  cccLinked: html.includes('href="#/m/Ccc"'),
  aaaLinked: html.includes('href="#/m/Aaa"'),
}));
"""
            % self.DOTS,
        )
        self.assertEqual(got["badges"], 1)
        self.assertTrue(got["badgeSays2"])
        self.assertTrue(got["cccLinked"])
        self.assertFalse(got["aaaLinked"])

    def test_minimap_keeps_every_dot_individual(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Kalimdor", aspect: 1, coast: [], zones: [] };
const box = fakeBox(360, 360);
wm.draw(box, { key: "clu-mini", shape, compact: true, focus: [0, 0, 1000, 1000], summary: "", dots: %s });
const html = box.innerHTML;
console.log(JSON.stringify({
  badges: (html.match(/data-cluster=/g) || []).length,
  dots: (html.match(/wm-dot/g) || []).length,
}));
"""
            % self.DOTS,
        )
        self.assertEqual(got["badges"], 0)
        self.assertEqual(got["dots"], 3)

    def test_a_badge_still_zooms_after_an_unchanged_redraw(self):
        # A redraw with identical data skips the repaint, but draw()
        # rebinds the tap handler every call; the badge must still work.
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [] };
const box = fakeBox(360, 360);
const opts = { key: "clu-redraw", shape, compact: false, focus: null, summary: "", dots: %s };
wm.draw(box, opts);
wm.draw(box, opts);
const badge = { getAttribute: (k) => (k === "data-cluster" ? "0" : null) };
box.onclick({ target: { closest: (sel) => (sel === "[data-cluster]" ? badge : null) } });
const m = /viewBox="([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+)"/.exec(box.innerHTML);
console.log(JSON.stringify({ vb: m ? m.slice(1).map(Number) : null }));
"""
            % self.DOTS,
        )
        self.assertIsNotNone(got["vb"])
        self.assertLess(got["vb"][2], 1000)

    def test_tapping_a_badge_zooms_to_its_members(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [] };
const box = fakeBox(360, 360);
wm.draw(box, { key: "clu-tap", shape, compact: false, focus: null, summary: "", dots: %s });
const badge = { getAttribute: (k) => (k === "data-cluster" ? "0" : null) };
box.onclick({ target: { closest: (sel) => (sel === "[data-cluster]" ? badge : null) } });
const m = /viewBox="([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+)"/.exec(box.innerHTML);
console.log(JSON.stringify({ vb: m ? m.slice(1).map(Number) : null }));
"""
            % self.DOTS,
        )
        vb = got["vb"]
        self.assertIsNotNone(vb)
        self.assertLess(vb[2], 1000)
        # The zoomed view contains the two clustered members at (100..110, 100).
        self.assertLessEqual(vb[0], 100)
        self.assertLessEqual(vb[1], 100)
        self.assertGreaterEqual(vb[0] + vb[2], 110)
        self.assertGreaterEqual(vb[1] + vb[3], 100)


@needs_node
class PinchAndDoubleTap(unittest.TestCase):
    SETUP = r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [] };
"""

    def test_pinch_zooms_toward_the_pinch_midpoint(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + self.SETUP
            + r"""
const box = fakeBox(1000, 1000);
wm.draw(box, { key: "pinch", shape, compact: false, focus: null, summary: "", dots: [] });
box.onpointerdown({ pointerId: 1, clientX: 400, clientY: 500, target: NO_TARGET });
box.onpointerdown({ pointerId: 2, clientX: 600, clientY: 500, target: NO_TARGET });
box.onpointermove({ pointerId: 2, clientX: 800, clientY: 500 });
const vb = viewBoxOf(box);
// Fingers spread from 200px apart to 400px: the view halves in width,
// and the map point under the moving midpoint (500, 500) stays under it.
console.log(JSON.stringify({ vb, underMid: vb ? [vb[0] + 600 * (vb[2] / 1000), vb[1] + 500 * (vb[2] / 1000)] : null }));
""",
        )
        self.assertEqual(got["vb"], [200, 250, 500, 500])
        self.assertEqual(got["underMid"], [500, 500])

    def test_pinch_at_phone_width_390(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + self.SETUP
            + r"""
const box = fakeBox(390, 390);
wm.draw(box, { key: "pinch390", shape, compact: false, focus: null, summary: "", dots: [] });
box.onpointerdown({ pointerId: 1, clientX: 150, clientY: 195, target: NO_TARGET });
box.onpointerdown({ pointerId: 2, clientX: 240, clientY: 195, target: NO_TARGET });
box.onpointermove({ pointerId: 2, clientX: 330, clientY: 195 });
const vb = viewBoxOf(box);
const round = (v) => Math.round(v * 10) / 10;
console.log(JSON.stringify({ vb: vb.map(round), underMid: [round(vb[0] + 240 * (vb[2] / 390)), round(vb[1] + 195 * (vb[2] / 390))] }));
""",
        )
        # Fingers spread 90px to 180px: the view halves, and the map
        # point under the moving midpoint stays under it.
        self.assertEqual(got["vb"], [192.3, 250, 500, 500])
        self.assertEqual(got["underMid"], [500, 500])

    def test_double_tap_zooms_toward_the_tap_point(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + self.SETUP
            + r"""
const box = fakeBox(1000, 1000);
wm.draw(box, { key: "dbltap", shape, compact: false, focus: null, summary: "", dots: [] });
const tap = () => {
  box.onpointerdown({ pointerId: 1, clientX: 250, clientY: 250, target: NO_TARGET });
  box.onpointerup({ pointerId: 1, clientX: 250, clientY: 250, type: "pointerup", target: NO_TARGET });
};
tap();
const afterOne = viewBoxOf(box);
tap();
const afterTwo = viewBoxOf(box);
console.log(JSON.stringify({ afterOne, afterTwo }));
""",
        )
        self.assertEqual(got["afterOne"], [0, 0, 1000, 1000])
        self.assertEqual(got["afterTwo"], [125, 125, 500, 500])

    def test_pinch_preserves_the_midpoint_when_the_phone_map_has_top_padding(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + self.SETUP
            + r"""
const box = fakeBox(390, 540);
wm.draw(box, { key: "pinch-letterbox", shape, compact: false, focus: null, summary: "", dots: [] });
box.onpointerdown({ pointerId: 1, clientX: 120, clientY: 255, target: NO_TARGET });
box.onpointerdown({ pointerId: 2, clientX: 220, clientY: 255, target: NO_TARGET });
box.onpointermove({ pointerId: 2, clientX: 320, clientY: 255 });
console.log(JSON.stringify(viewBoxOf(box)));
""",
        )
        # The rendered square is 390 px high, with 75 px above it. The
        # fingers move from a 170 px to a 220 px midpoint at the same height.
        self.assertEqual(got, [153.8, 230.8, 500, 500])

    def test_double_tap_preserves_the_point_when_the_map_has_side_padding(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + self.SETUP
            + r"""
const box = fakeBox(390, 520);
wm.draw(box, { key: "double-letterbox", shape: { ...shape, aspect: 2 }, compact: false, focus: null, summary: "", dots: [] });
for (let i = 0; i < 2; i++) {
  box.onpointerdown({ pointerId: 1, clientX: 160, clientY: 260, target: NO_TARGET });
  box.onpointerup({ pointerId: 1, clientX: 160, clientY: 260, type: "pointerup", target: NO_TARGET });
}
console.log(JSON.stringify(viewBoxOf(box)));
""",
        )
        # This tall map uses 260 of 390 px, so the tap is 95 px from the
        # map's left edge and halfway down the 2,000-unit map.
        self.assertEqual(got, [182.7, 500, 500, 1000])

    def test_one_pointer_drag_still_pans(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + self.SETUP
            + r"""
const box = fakeBox(1000, 1000);
wm.draw(box, { key: "pan", shape, compact: false, focus: [200, 200, 500, 500], summary: "", dots: [] });
box.onpointerdown({ pointerId: 1, clientX: 500, clientY: 500, target: NO_TARGET });
box.onpointermove({ pointerId: 1, clientX: 400, clientY: 500 });
box.onpointerup({ pointerId: 1, clientX: 400, clientY: 500, type: "pointerup", target: NO_TARGET });
console.log(JSON.stringify({ vb: viewBoxOf(box) }));
""",
        )
        self.assertEqual(got["vb"], [250, 200, 500, 500])

    def test_drag_uses_the_same_scale_on_a_letterboxed_map(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + self.SETUP
            + r"""
const box = fakeBox(390, 260);
wm.draw(box, { key: "pan-letterbox", shape, compact: false, focus: [200, 200, 520, 520], summary: "", dots: [] });
box.onpointerdown({ pointerId: 1, clientX: 200, clientY: 150, target: NO_TARGET });
box.onpointermove({ pointerId: 1, clientX: 170, clientY: 130 });
console.log(JSON.stringify(viewBoxOf(box)));
""",
        )
        self.assertEqual(got, [260, 240, 520, 520])


@needs_node
class ZoneTapPins(unittest.TestCase):
    def test_a_tapped_zone_stays_after_the_pointer_leaves(self):
        got = run_node(
            WM_FILES,
            r"""
const wm = await import("./views/now/worldmap.js");
const listeners = {};
const line = { textContent: "" };
const svg = {
  addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
  setAttribute() {},
  getBoundingClientRect: () => ({ width: 1000, height: 1000, left: 0, top: 0 }),
};
const attrs = new Map();
let lastHtml = "";
const box = {
  clientWidth: 1000, clientHeight: 1000,
  get innerHTML() { return lastHtml; },
  set innerHTML(v) { lastHtml = v; },
  getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
  setAttribute(k, v) { attrs.set(k, String(v)); },
  addEventListener() {},
  classList: { add() {}, remove() {} },
  querySelector(sel) {
    if (sel === "svg" && lastHtml.includes("<svg")) return svg;
    if (sel === "[data-hover]") return line;
    return null;
  },
};
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [] };
wm.draw(box, { key: "pin", shape, compact: false, focus: null, summary: "the summary",
  dots: [], whoIn: (z) => z + ": Aaa, Bbb" });
const fire = (t, e) => (listeners[t] || []).forEach((fn) => fn(e));
const zoneTarget = { closest: (sel) => (sel === "[data-zone]" ? { getAttribute: () => "BurningSteppes" } : null) };
const bareTarget = { closest: () => null };
const seen = [];
fire("pointerover", { target: zoneTarget });
seen.push(line.textContent);
fire("pointerleave", {});
seen.push(line.textContent);
fire("click", { target: zoneTarget });
fire("pointerleave", {});
seen.push(line.textContent);
fire("click", { target: bareTarget });
seen.push(line.textContent);
console.log(JSON.stringify(seen));
""",
        )
        self.assertEqual(
            got,
            [
                "BurningSteppes: Aaa, Bbb",
                "the summary",
                "BurningSteppes: Aaa, Bbb",
                "the summary",
            ],
        )


@needs_node
class SetView(unittest.TestCase):
    def test_set_view_points_the_next_draw_at_a_new_box(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [] };
const box = fakeBox(1000, 1000);
const opts = { key: "sv", shape, compact: false, focus: null, summary: "", dots: [] };
wm.draw(box, opts);
const before = viewBoxOf(box);
wm.setView("sv", shape, [100, 100, 400, 400]);
wm.draw(box, opts);
console.log(JSON.stringify({ before, after: viewBoxOf(box) }));
""",
        )
        self.assertEqual(got["before"], [0, 0, 1000, 1000])
        self.assertEqual(got["after"], [100, 100, 400, 400])


MAP_FIXTURE = r"""
globalThis.window = {
  addEventListener() {},
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  dispatchEvent(e) { (globalThis.__events = globalThis.__events || []).push(e.type); },
};
globalThis.document = { addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
const mapView = (await import("./app/views/map.js")).default;
const fams = await import("./app/families.js");
fams.learn({
  families: [
    { key: "Grug", names: ["Grug", "Ugga", "Fally"] },
    { key: "Zug", names: ["Zug"] },
  ],
  guilds: [],
});
const shape = {
  name: "Eastern Kingdoms", aspect: 1, coast: [],
  zones: [
    { name: "StormwindCity", label: "Stormwind City", d: "M0 0 L5 5 Z", cx: 100, cy: 100, room: 40 },
    { name: "SearingGorge", label: "Searing Gorge", d: "M0 0 L5 5 Z", cx: 500, cy: 500, room: 40 },
  ],
};
const sg = Array.from({ length: 10 }, (_, i) => ({
  name: "SG" + String(i + 1).padStart(2, "0"), continent: "0", u: 0.5, v: 0.5, zone: "SearingGorge", instance: false,
}));
const mapData = {
  unplaced: 3,
  dots: [
    { name: "Grug", continent: "0", u: 0.1, v: 0.1, zone: "StormwindCity", instance: false },
    { name: "Ugga", continent: "0", u: 0.11, v: 0.1, zone: "StormwindCity", instance: false },
    { name: "Insto", continent: "0", u: 0.6, v: 0.6, zone: "BlackrockDepths", instance: true },
    { name: "Offy", continent: "quelthalas", u: 0.5, v: 0.5, zone: "Outland", instance: false },
    ...sg,
  ],
};
const wallData = {
  members: [
    { name: "Grug", family: "Grug", class: "warrior", class_colour: "#c79c6e", leader: true },
    { name: "Ugga", family: "Grug", class: "priest", class_colour: "#fff" },
    { name: "Fally", family: "Grug", class: "mage", class_colour: "#69c", present: true, zone: "StormwindCity" },
    { name: "Zug", family: "Zug", class: "warrior", class_colour: "#c79c6e", leader: true },
  ],
};
const gearData = {
  guilds: [{ name: "Cave", members: [
    { name: "Insto", class: "rogue" }, { name: "Offy", class: "mage" },
    ...sg.map((d) => ({ name: d.name, class: "warrior" })),
  ] }],
};
const reads = {
  "/shapes.json": { data: { "0": shape, "1": { ...shape, name: "Kalimdor", zones: [] } }, at: 1 },
  "/api/map": { data: mapData, at: 1 },
  "/api/wall": { data: wallData, at: 1 },
  "/api/guildgear": { data: gearData, at: 1 },
  "/api/v2/roster": { data: { members: [...wallData.members, ...gearData.guilds[0].members] }, at: 1 },
  "/api/spectate": { data: null, at: 0 },
  "/api/v2/operator": { data: { enabled: false }, at: 1 },
};
const ctx = { params: { continent: "ek" }, get: (p) => reads[p] || { data: null, at: 0 } };
"""


@needs_node
class MapPage(unittest.TestCase):
    def test_family_chip_moves_the_svg_without_a_full_redraw(self):
        got = run_app_node(
            MAP_FIXTURE
            + FAKE_BOX
            + r"""
const box = fakeBox(390, 390);
let clicked;
const chip = { getAttribute: () => "Grug", addEventListener: (_type, handle) => { clicked = handle; } };
const main = {
  querySelector: () => box,
  querySelectorAll: (sel) => sel === "[data-fam]" ? [chip] : [],
};
const before = mapView.render(ctx).s;
mapView.after(main, ctx);
const full = viewBoxOf(box);
clicked();
console.log(JSON.stringify({
  markupUnchanged: mapView.render(ctx).s === before,
  full,
  focused: viewBoxOf(box),
}));
""",
        )
        self.assertEqual(
            got,
            {
                "markupUnchanged": True,
                "full": [0, 0, 1000, 1000],
                "focused": [0, 0, 600, 660],
            },
        )

    def test_both_continents_reconcile_to_the_roster_and_keep_observers_separate(self):
        got = run_app_node(
            MAP_FIXTURE
            + FAKE_BOX
            + r"""
const kal = { name: "Kalimdor", aspect: 1, coast: [], zones: [
  { name: "Durotar", label: "Durotar", d: "M0 0 L5 5 Z", cx: 420, cy: 420, room: 40 },
] };
const members = [
  { name: "Grug", family: "Grug", lead: true, class: "warrior" },
  { name: "Fallback", family: "Grug", class: "priest" },
  { name: "InVault", guild: "Cave", class: "mage" },
  { name: "NewGuildmate", guild: "Cave", class: "rogue" },
  { name: "IslandMate", guild: "Cave", class: "warlock" },
  { name: "UnreadOne", guild: "Cave", class: "hunter" },
  { name: "UnreadTwo", guild: "Cave", class: "warrior" },
];
const dot = (name, continent, zone, u, instance = false) => ({ name, continent, zone, u, v: 0.5, instance });
reads["/shapes.json"].data = { "0": shape, "1": kal };
reads["/api/v2/roster"].data = { members, checked_at: 100 };
reads["/api/guildgear"].data = {
  guilds: [{ name: "Cave", members: members.filter(m => m.name !== "NewGuildmate") }],
};
reads["/api/wall"].data = { members: [
  { ...members[0], leader: true },
  { ...members[1], present: true, zone: "Stormwind City" },
  { name: "StreamObserver", family: "", role: "observer", present: true, zone: "Durotar" },
] };
reads["/api/map"].data = { unplaced: 12, dots: [
  dot("Grug", "0", "SearingGorge", 0.1),
  dot("InVault", "0", "An Instance", 0.7, true),
  dot("NewGuildmate", "1", "Durotar", 0.5),
  dot("IslandMate", "azuremyst", "An Island", 0.4),
  dot("StreamObserver", "1", "Durotar", 0.501),
] };
function capture(continent) {
  const c = { ...ctx, params: { continent } };
  const page = mapView.render(c).s;
  const box = fakeBox(390, 390);
  mapView.after({
    querySelector: () => box,
    querySelectorAll: () => [],
  }, c);
  const line = (prefix) => page.split("\n").find(row => row.includes(prefix)) || "";
  const continentCounts = line("Of ours on this continent").match(/\d+/g)?.map(Number);
  const missing = line("Position not read on either map");
  const offMap = line("Not on a map this page draws");
  const where = page.slice(page.indexOf('class="where"'));
  return {
    continentCounts,
    marked: Number(box.innerHTML.match(/map with (\d+) characters marked/)?.[1] || 0),
    offMap: offMap.includes("IslandMate") && offMap.includes("Azuremyst Isles"),
    unread: ["UnreadOne", "UnreadTwo", "Fallback"].filter(n => missing.includes(n)),
    rosterTotal: Number(line("Roster total").match(/Roster total: (\d+)\./)?.[1] || 0),
    observerWhere: where.includes("StreamObserver"),
    observerShown: box.innerHTML.includes("StreamObserver (observer)"),
    newMateWhere: where.includes("NewGuildmate"),
    global: page.includes("12 characters in the world could not be placed"),
    watcherClustered: /characters here: [^"]*StreamObserver/.test(box.innerHTML),
  };
}
console.log(JSON.stringify({ east: capture("ek"), kal: capture("kal") }));
""",
        )
        common = {
            "offMap": True,
            "unread": ["UnreadOne", "UnreadTwo"],
            "rosterTotal": 7,
            "observerWhere": False,
            "global": True,
            "watcherClustered": False,
        }
        self.assertEqual(
            got["east"],
            {
                **common,
                "continentCounts": [1, 1, 1],
                "marked": 3,
                "observerShown": False,
                "newMateWhere": False,
            },
        )
        self.assertEqual(
            got["kal"],
            {
                **common,
                "continentCounts": [1, 0, 0],
                "marked": 1,
                "observerShown": True,
                "newMateWhere": True,
            },
        )
        self.assertEqual(
            got["east"]["marked"]
            + got["kal"]["marked"]
            + int(got["east"]["offMap"])
            + len(got["east"]["unread"]),
            7,
        )

    def test_unknown_roster_keeps_known_members_without_claiming_a_total(self):
        got = run_app_node(
            MAP_FIXTURE
            + r"""
reads["/api/v2/roster"] = { error: "HTTP 503" };
const html = mapView.render(ctx).s;
console.log(JSON.stringify({
  markedFromKnownReads: html.includes("12 placed") && html.includes("1 in an instance"),
  scopeIsProvisional: html.includes("Counts cover the members the map knows about"),
  rosterTotal: html.includes("Roster total"),
}));
""",
        )
        self.assertEqual(
            got,
            {
                "markedFromKnownReads": True,
                "scopeIsProvisional": True,
                "rosterTotal": False,
            },
        )

    def test_same_fallback_zone_on_both_continents_does_not_count_twice(self):
        got = run_app_node(
            MAP_FIXTURE
            + r"""
reads["/shapes.json"].data["1"] = { ...shape, name: "Kalimdor" };
console.log(JSON.stringify(["ek", "kal"].map(continent => {
  const html = mapView.render({ ...ctx, params: { continent } }).s;
  return {
    onThisContinent: html.includes("0 position not read"),
    namedUnresolved: /Position not read on either map \(2\): Fally, Zug\./.test(html),
  };
})));
""",
        )
        self.assertEqual(got, [{"onThisContinent": True, "namedUnresolved": True}] * 2)

    def test_chips_counts_offmap_and_where_cap(self):
        got = run_app_node(
            MAP_FIXTURE
            + r"""
const html = mapView.render(ctx).s.replace(/&#39;/g, "'");
const where = html.slice(html.indexOf('class="where"'));
console.log(JSON.stringify({
  grugChip: html.includes('data-fam="Grug"') && html.includes("Stormwind City") && html.includes("3 here"),
  zugChip: html.includes('data-fam="Zug"') && html.includes("not placed") && html.includes("disabled"),
  counts: html.includes("12 placed") && html.includes("1 in an instance") && html.includes("1 position not read"),
  offMap: html.includes("Offy") && html.includes("Quel'Thalas"),
  unplaced: html.includes("3 characters in the world could not be placed"),
  hint: html.includes("Pinch or use the buttons to zoom"),
  panHint: html.includes("arrow keys") && html.includes("pan buttons") && html.includes("cluster to zoom in"),
  oldProse: html.includes("scroll or use the buttons"),
  whereCount: where.includes("10 here"),
  shownNames: ["SG01", "SG02", "SG03", "SG04", "SG05", "SG06", "SG07", "SG08"].every((n) => where.includes(n)),
  cappedNames: !where.includes("SG09") && !where.includes("SG10"),
  showAll: where.includes("Show all 10"),
  spectateInWhere: where.includes("sp-mini"),
}));
"""
        )
        for key, want in [
            ("grugChip", True),
            ("zugChip", True),
            ("counts", True),
            ("offMap", True),
            ("unplaced", True),
            ("hint", True),
            ("panHint", True),
            ("oldProse", False),
            ("whereCount", True),
            ("shownNames", True),
            ("cappedNames", True),
            ("showAll", True),
            ("spectateInWhere", False),
        ]:
            self.assertEqual(got[key], want, key)

    def test_map_links_to_the_operator_gated_watch_control_on_member_profiles(self):
        got = run_app_node(
            MAP_FIXTURE
            + r"""
const { parse, resolve } = await import("./app/router.js");
const memberView = (await import("./app/views/member.js")).default;
reads["/api/spectate"].data = { active: false };
function render(enabled) {
  reads["/api/v2/operator"].data.enabled = enabled;
  const map = mapView.render(ctx).s;
  const link = map.match(/href="(#\/m\/Ugga)"/);
  if (!link) throw new Error("Missing link to the member profile");
  const route = resolve(parse(link[1]));
  const profile = memberView.render({ ...ctx, ...route }).s;
  return {
    mapHasWatch: /data-spectate-|sp-mini/.test(map),
    memberView: route.view,
    profileHasWatch: profile.includes('data-spectate-char="Ugga"'),
    profileExplainsDisabled: profile.includes("Operator actions are off on this site"),
  };
}
console.log(JSON.stringify({
  operator: render(true),
  guest: render(false),
  cameraReads: mapView.reads(ctx).filter((url) => url === "/api/spectate" || url === "/api/v2/operator"),
}));
"""
        )
        self.assertEqual(got["cameraReads"], [])
        self.assertEqual(
            got["operator"],
            {
                "mapHasWatch": False,
                "memberView": "member",
                "profileHasWatch": True,
                "profileExplainsDisabled": False,
            },
        )
        self.assertEqual(
            got["guest"],
            {
                "mapHasWatch": False,
                "memberView": "member",
                "profileHasWatch": False,
                "profileExplainsDisabled": True,
            },
        )

    def test_entering_the_map_releases_the_previous_watch_video(self):
        got = run_app_node(
            MAP_FIXTURE
            + r"""
const { bind } = await import("./app/views/_spectate.js");
globalThis.location = { protocol: "https:" };
globalThis.document.createElement = () => ({ setAttribute() {} });
const connections = [];
globalThis.RTCPeerConnection = class {
  constructor() { connections.push(this); this.closed = false; }
  addTransceiver() {}
  createOffer() { return new Promise(() => {}); }
  close() { this.closed = true; }
};
const slot = { getAttribute: () => "https://stream.example.test/watch", append() {} };
bind({ querySelector: () => slot, querySelectorAll: () => [] });
const closedBeforeMap = connections.map((c) => c.closed);
mapView.after({ querySelector: () => null, querySelectorAll: () => [] }, ctx);
console.log(JSON.stringify({ closedBeforeMap, closedAfterMap: connections.map((c) => c.closed) }));
"""
        )
        self.assertEqual(got, {"closedBeforeMap": [False], "closedAfterMap": [True]})

    def test_status_summary_and_warnings_render_above_the_map(self):
        got = run_app_node(
            MAP_FIXTURE
            + r"""
const html = mapView.render(ctx).s;
const pos = (needle) => html.indexOf(needle);
const head = pos('<header class="page-head">');
const row = pos('class="page-head-row"');
const status = pos('<p class="summary');
const counts = pos("Of ours on this continent:");
const roster = pos("Roster total:");
const warn = pos('<details class="wm-warn"');
const offMap = pos("Not on a map this page draws:");
const unread = pos("Position not read on either map");
const unplaced = pos("3 characters in the world could not be placed");
const chips = pos('class="wm-chips"');
const canvas = pos('<div class="wm" data-map-box="full">');
const hint = pos('class="dim small wm-hint"');
const where = pos('class="where"');
const topBlock = html.slice(status, chips);
const nonAscii = /[^\x20-\x7e\n]/.test(topBlock);
console.log(JSON.stringify({
  order:
    head >= 0 &&
    head < row &&
    row < status &&
    status < counts &&
    counts < roster &&
    roster < warn &&
    warn < offMap &&
    offMap < unread &&
    unread < unplaced &&
    unplaced < chips &&
    chips < canvas &&
    canvas < hint &&
    hint < where,
  headline: html.includes("3 items need attention: 1 off-map, 1 unread position, 3 unplaced in world"),
  nonAscii,
}));
"""
        )
        self.assertEqual(got, {"order": True, "headline": True, "nonAscii": False})

    def test_healthy_map_hides_the_attention_block(self):
        got = run_app_node(
            MAP_FIXTURE
            + r"""
reads["/api/v2/roster"].data = {
  members: [{ name: "Grug", family: "Grug", guild: "Cave", class: "warrior", lead: true }],
  checked_at: 100,
};
reads["/api/wall"].data = {
  members: [{ name: "Grug", family: "Grug", class: "warrior", leader: true, present: true, zone: "Stormwind City" }],
};
reads["/api/map"].data = {
  unplaced: 0,
  dots: [{ name: "Grug", continent: "0", zone: "StormwindCity", u: 0.4, v: 0.5, instance: false }],
};
const html = mapView.render(ctx).s;
const status = html.indexOf("Of ours on this continent: 1 placed, 0 in an instance, 0 position not read.");
const roster = html.indexOf("Roster total: 1.");
const canvas = html.indexOf('<div class="wm" data-map-box="full">');
console.log(JSON.stringify({
  statusBeforeMap: status >= 0 && roster > status && roster < canvas,
  hasWarning: html.includes("wm-warn") || html.includes("<details"),
}));
"""
        )
        self.assertEqual(got, {"statusBeforeMap": True, "hasWarning": False})

    def test_roster_unavailable_shows_not_measured_and_warning_above_map(self):
        got = run_app_node(
            MAP_FIXTURE
            + r"""
reads["/api/v2/roster"] = { error: "HTTP 503" };
reads["/api/guildgear"].data = { guilds: [{ name: "Cave", members: [{ name: "Grug", class: "warrior" }] }] };
reads["/api/wall"].data = {
  members: [{ name: "Grug", family: "Grug", class: "warrior", leader: true, present: true, zone: "Stormwind City" }],
};
reads["/api/map"].data = {
  unplaced: 0,
  dots: [{ name: "Grug", continent: "0", zone: "StormwindCity", u: 0.4, v: 0.5, instance: false }],
};
const html = mapView.render(ctx).s;
const notMeasured = html.indexOf('<span class="unmeasured">not measured</span>');
const warn = html.indexOf('<details class="wm-warn"');
const notice = html.indexOf("The roster did not answer. Counts cover the members the map knows about.");
const canvas = html.indexOf('<div class="wm" data-map-box="full">');
console.log(JSON.stringify({
  notMeasuredBeforeWarn: notMeasured >= 0 && notMeasured < warn,
  warnBeforeMap: warn < notice && notice < canvas,
  headline: html.includes("1 item needs attention: roster unavailable"),
  rosterTotal: html.includes("Roster total"),
}));
"""
        )
        self.assertEqual(
            got,
            {
                "notMeasuredBeforeWarn": True,
                "warnBeforeMap": True,
                "headline": True,
                "rosterTotal": False,
            },
        )

    def test_show_all_opens_the_whole_zone_card(self):
        got = run_app_node(
            MAP_FIXTURE
            + r"""
mapView.render(ctx);
let clicked = null;
const btn = { getAttribute: (k) => (k === "data-showall" ? "Searing Gorge" : null), addEventListener: (t, fn) => { clicked = fn; } };
const main = {
  querySelector: () => null,
  querySelectorAll: (sel) => (sel === "[data-showall]" ? [btn] : []),
};
mapView.after(main, ctx);
clicked();
const html = mapView.render(ctx).s;
const where = html.slice(html.indexOf('class="where"'));
console.log(JSON.stringify({
  allShown: where.includes("SG09") && where.includes("SG10"),
  redraws: (globalThis.__events || []).filter((t) => t === "overseer:redraw").length,
}));
"""
        )
        self.assertTrue(got["allShown"])
        self.assertGreaterEqual(got["redraws"], 1)

    def test_page_head_renders_structured_header_tones_and_error_fallback(self):
        got = run_app_node(
            MAP_FIXTURE
            + r"""
const warnHtml = mapView.render(ctx).s;
const warnHead = warnHtml.split("</header>")[0];

reads["/api/v2/roster"].data = {
  members: [{ name: "Grug", family: "Grug", guild: "Cave", class: "warrior", lead: true }],
  checked_at: 100,
};
reads["/api/wall"].data = {
  members: [{ name: "Grug", family: "Grug", class: "warrior", leader: true, present: true, zone: "Stormwind City" }],
};
reads["/api/map"].data = {
  unplaced: 0,
  dots: [{ name: "Grug", continent: "0", zone: "StormwindCity", u: 0.4, v: 0.5, instance: false }],
};
const okHead = mapView.render(ctx).s.split("</header>")[0];

reads["/api/map"] = { error: "HTTP 503" };
const errHead = mapView.render(ctx).s.split("</header>")[0];

console.log(JSON.stringify({ warnHead, okHead, errHead }));
"""
        )
        for head in (got["warnHead"], got["okHead"], got["errHead"]):
            self.assertIn('<header class="page-head">', head)
            self.assertIn('<a class="page-head-back" href="#/now">', head)
            self.assertIn("<h1>World map</h1>", head)
            self.assertIn('<div class="page-head-actions">', head)
        self.assertIn(
            '<p class="summary summary-warn" data-tone="warn">', got["warnHead"]
        )
        self.assertIn('<p class="summary summary-ok" data-tone="ok">', got["okHead"])
        self.assertIn('<p class="summary summary-bad" data-tone="bad">', got["errHead"])
        self.assertIn('<span class="unmeasured">not measured</span>', got["errHead"])


@needs_node
class LabelPlacement(unittest.TestCase):
    def draw(self, script):
        return run_node(WM_FILES, FAKE_BOX + script)

    def test_member_label_flips_to_end_anchored_at_the_right_edge(self):
        got = self.draw(
            r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [] };
const box = fakeBox(1000, 1000);
wm.draw(box, { key: "lbl-flip", shape, compact: false, focus: null, summary: "",
  dots: [{ name: "Longname", x: 990, y: 500, color: "#fff", family: true, head: true }] });
const ls = labels(box.innerHTML).filter((l) => l.text.startsWith("Longname"));
console.log(JSON.stringify({ found: ls.length, anchor: ls.length ? (ls[0].attrs["text-anchor"] || "start") : null,
  box: ls.length ? labelBox(ls[0]) : null }));
"""
        )
        self.assertEqual(got["found"], 1)
        self.assertEqual(got["anchor"], "end")
        self.assertGreaterEqual(got["box"][0], 0)
        self.assertLessEqual(got["box"][2], 1000)

    def test_member_label_drops_when_neither_side_fits(self):
        got = self.draw(
            r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [] };
const box = fakeBox(120, 120);
wm.draw(box, { key: "lbl-drop", shape, compact: false, focus: [400, 400, 120, 120], summary: "",
  dots: [{ name: "Averyverylongnameindeed", x: 460, y: 460, color: "#fff", family: true, head: true }] });
const ls = labels(box.innerHTML).filter((l) => l.text.startsWith("Averyverylongnameindeed"));
console.log(JSON.stringify({ found: ls.length, hasDot: box.innerHTML.includes("wm-dot") }));
"""
        )
        self.assertEqual(got["found"], 0)
        self.assertTrue(got["hasDot"])

    def test_zone_label_shifts_inside_the_right_edge(self):
        got = self.draw(
            r"""
const wm = await import("./views/now/worldmap.js");
const zone = { name: "Edgezone", label: "Edgezone", d: "M0 0 L5 5 Z", cx: 985, cy: 500, room: 40 };
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [zone] };
const box = fakeBox(1000, 1000);
wm.draw(box, { key: "lbl-zone-shift", shape, compact: false, focus: null, summary: "", dots: [] });
const ls = labels(box.innerHTML).filter((l) => l.text === "Edgezone");
console.log(JSON.stringify({ found: ls.length, box: ls.length ? labelBox(ls[0]) : null }));
"""
        )
        self.assertEqual(got["found"], 1)
        self.assertGreaterEqual(got["box"][0], 0)
        self.assertLessEqual(got["box"][2], 1000)

    def test_zone_label_drops_when_wider_than_the_view(self):
        got = self.draw(
            r"""
const wm = await import("./views/now/worldmap.js");
const zone = { name: "Wide", label: "Averyverylongzonename", d: "M0 0 L5 5 Z", cx: 60, cy: 500, room: 40 };
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [zone] };
const box = fakeBox(120, 1000);
wm.draw(box, { key: "lbl-zone-drop", shape, compact: false, focus: [0, 0, 120, 1000], summary: "", dots: [] });
const ls = labels(box.innerHTML).filter((l) => l.text === "Averyverylongzonename");
console.log(JSON.stringify({ found: ls.length }));
"""
        )
        self.assertEqual(got["found"], 0)

    def test_only_zones_intersecting_the_view_can_label_its_edges(self):
        got = self.draw(
            r"""
const wm = await import("./views/now/worldmap.js");
const zone = (label, cx, cy) => ({ name: label, label, d: "M0 0 L5 5 Z", cx, cy, room: 40 });
const shape = { name: "Kalimdor", aspect: 1, coast: [], zones: [
  zone("Near edge", 495, 325), zone("Far east", 830, 230), zone("Far north", 340, 35),
] };
const box = fakeBox(390, 540);
wm.draw(box, { key: "lbl-offscreen", shape, compact: false, focus: [100, 100, 400, 400], summary: "", dots: [] });
console.log(JSON.stringify(labels(box.innerHTML).map((label) => label.text)));
"""
        )
        self.assertEqual(got, ["Near edge"])

    def test_zone_labels_have_a_12px_floor(self):
        got = self.draw(
            r"""
const wm = await import("./views/now/worldmap.js");
const zone = { name: "Small", label: "Small", d: "M0 0 L5 5 Z", cx: 500, cy: 500, room: 20 };
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [zone] };
const box = fakeBox(1000, 1000);
wm.draw(box, { key: "lbl-floor", shape, compact: false, focus: null, summary: "", dots: [] });
const ls = labels(box.innerHTML).filter((l) => l.text === "Small");
console.log(JSON.stringify({ found: ls.length, fs: ls.length ? Number(ls[0].attrs["font-size"]) : null }));
"""
        )
        self.assertEqual(got["found"], 1)
        self.assertGreaterEqual(got["fs"], 12)

    def test_minimap_member_label_is_not_clipped_either(self):
        got = self.draw(
            r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Kalimdor", aspect: 0.7, coast: [], zones: [] };
const box = fakeBox(320, 220);
wm.draw(box, { key: "lbl-mini", shape, compact: true, focus: [0, 0, 420, 294], summary: "",
  dots: [{ name: "Edge", x: 415, y: 100, color: "#fff", family: true, head: true }] });
const ls = labels(box.innerHTML).filter((l) => l.text.startsWith("Edge"));
console.log(JSON.stringify({ found: ls.length, anchor: ls.length ? (ls[0].attrs["text-anchor"] || "start") : null,
  box: ls.length ? labelBox(ls[0]) : null }));
"""
        )
        self.assertEqual(got["found"], 1)
        self.assertEqual(got["anchor"], "end")
        self.assertLessEqual(got["box"][2], 420)

    def test_now_minimap_flips_a_wide_letter_name_that_would_cross_the_edge(self):
        got = self.draw(
            r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Kalimdor", aspect: 0.7, coast: [], zones: [] };
const box = fakeBox(280, 196);
wm.draw(box, { key: "lbl-wide-minimap", shape, compact: true, focus: [0, 0, 420, 294], summary: "",
  dots: [{ name: "Wwwwwwwwww", x: 333.7, y: 100, color: "#fff", family: true, head: true }] });
const text = labels(box.innerHTML).find((label) => label.text === "Wwwwwwwwww");
console.log(JSON.stringify({ anchor: text?.attrs["text-anchor"] || null }));
""",
        )
        # In the browser's map font this name paints about 107px wide at
        # 12px. The original start anchor leaves only about 68px to its right.
        self.assertEqual(got["anchor"], "end")


STAGE_BOX = r"""
class MapNode {
  constructor(tag, attrs = {}) {
    this.tag = tag;
    this.attrs = {};
    this.listeners = {};
    this.children = [];
    this.parent = null;
    this.textContent = "";
    this._html = "";
    for (const [k, v] of Object.entries(attrs)) this.setAttribute(k, v);
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  hasAttribute(k) { return k in this.attrs; }
  addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); }
  appendChild(c) { c.parent = this; this.children.push(c); return c; }
  focus() { globalThis.document.activeElement = this; }
  matches(sel) {
    if (sel === "svg") return this.tag === "svg";
    if (sel.startsWith(".")) return (this.attrs.class || "").split(/\s+/).includes(sel.slice(1));
    const m = /^\[([\w-]+)(?:="([^"]*)")?\]$/.exec(sel);
    if (m) return m[2] === undefined ? this.hasAttribute(m[1]) : this.getAttribute(m[1]) === m[2];
    return this.tag === sel;
  }
  closest(sel) {
    let cur = this;
    while (cur) {
      if (cur.matches(sel)) return cur;
      cur = cur.parent;
    }
    return null;
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (n) => {
      for (const c of n.children) {
        if (c.matches(sel)) out.push(c);
        walk(c);
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  getBoundingClientRect() { return { width: this._w || 600, height: this._h || 500, left: 0, top: 0 }; }
}
function parseAttrs(str) {
  const out = {};
  for (const m of str.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) out[m[1]] = m[2] ?? "";
  return out;
}
function parseSvgInto(stage, html, w, h) {
  stage.children = [];
  const svgM = /<svg\s+([^>]*)>/.exec(html);
  if (!svgM) return;
  const svg = new MapNode("svg", parseAttrs(svgM[1]));
  svg._w = w; svg._h = h;
  for (const m of html.matchAll(/<path\s+([^>]*class="wm-zone"[^>]*)>/g)) svg.appendChild(new MapNode("path", parseAttrs(m[1])));
  for (const m of html.matchAll(/<a\s+([^>]*class="wm-dot"[^>]*)>/g)) svg.appendChild(new MapNode("a", parseAttrs(m[1])));
  for (const m of html.matchAll(/<g\s+([^>]*class="wm-cluster[^"]*"[^>]*)>/g)) svg.appendChild(new MapNode("g", parseAttrs(m[1])));
  stage.appendChild(svg);
}
function stageBox(w, h) {
  globalThis.document = { activeElement: null };
  const box = new MapNode("div");
  box.clientWidth = w; box.clientHeight = h;
  box.classList = { add() {}, remove() {} };
  const captures = new Set();
  box.addEventListener = (t, fn, cap) => { if (t === "click" && cap) captures.add(fn); };
  box.removeEventListener = (t, fn, cap) => { if (t === "click" && cap) captures.delete(fn); };
  box._captures = captures;
  Object.defineProperty(box, "innerHTML", {
    get() { return this._html; },
    set(v) {
      this._html = String(v);
      this.children = [];
      const title = new MapNode("div", { class: "wm-title" });
      const nameM = /<span class="wm-name">([^<]*)<\/span>/.exec(this._html);
      const nameEl = new MapNode("span", { class: "wm-name" });
      nameEl.textContent = nameM ? nameM[1] : "";
      const hoverM = /<span\s+([^>]*data-hover[^>]*)>([^<]*)<\/span>/.exec(this._html);
      const hoverEl = new MapNode("span", hoverM ? parseAttrs(hoverM[1]) : { class: "wm-hover", "data-hover": "" });
      hoverEl.textContent = hoverM ? hoverM[2] : "";
      title.appendChild(nameEl);
      title.appendChild(hoverEl);
      this.appendChild(title);
      for (const m of this._html.matchAll(/<button\s+([^>]*)>/g)) {
        this.appendChild(new MapNode("button", parseAttrs(m[1])));
      }
      if (this._html.includes("data-map-stage")) {
        const stage = new MapNode("div", { class: "wm-stage", "data-map-stage": "" });
        Object.defineProperty(stage, "innerHTML", {
          get() { return this._html; },
          set(sv) { this._html = String(sv); parseSvgInto(this, this._html, w, h); },
        });
        stage.innerHTML = this._html;
        this.appendChild(stage);
      }
    },
  });
  return box;
}
function stageViewBox(box) {
  const svg = box.querySelector("svg");
  return svg && svg.getAttribute("viewBox") ? svg.getAttribute("viewBox").split(" ").map(Number) : null;
}
"""


@needs_node
class PanAndKeyboardControls(unittest.TestCase):
    def test_pan_buttons_shift_clamp_and_preserve_chrome_across_zoom(self):
        got = run_node(
            WM_FILES,
            STAGE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Kalimdor", aspect: 1, coast: [], zones: [] };
const box = stageBox(600, 600);
wm.draw(box, { key: "pan-btns", shape, compact: false, focus: [200, 200, 400, 400], summary: "init", dots: [] });

const zoomIn = box.querySelector('[data-zoom="in"]');
const panUp = box.querySelector('[data-pan="up"]');
const panDown = box.querySelector('[data-pan="down"]');
const panLeft = box.querySelector('[data-pan="left"]');
const panRight = box.querySelector('[data-pan="right"]');
const hover = box.querySelector("[data-hover]");

const clickEl = (el) => {
  let stopped = false;
  const ev = { target: el, preventDefault() {}, stopPropagation() { stopped = true; } };
  for (const fn of box._captures) fn(ev);
  if (!stopped) box.onclick(ev);
};

clickEl(panRight); const afterRight = stageViewBox(box);
clickEl(panDown);  const afterDown = stageViewBox(box);
clickEl(panLeft);  const afterLeft = stageViewBox(box);
clickEl(panUp);    const afterUp = stageViewBox(box);

// Zooming in repaints [data-map-stage] only, keeping chrome buttons mounted & focused.
zoomIn.focus();
clickEl(zoomIn);
const sameZoomBtn = box.querySelector('[data-zoom="in"]') === zoomIn;
const samePanBtn = box.querySelector('[data-pan="right"]') === panRight;
const sameHover = box.querySelector("[data-hover]") === hover;
const focusKeptOnZoom = document.activeElement === zoomIn;

// Pan button still works immediately after a touch pinch (not swallowed by drag guard).
box.onpointerdown({ pointerId: 1, clientX: 250, clientY: 300, target: box.querySelector("svg") });
box.onpointerdown({ pointerId: 2, clientX: 350, clientY: 300, target: box.querySelector("svg") });
box.onpointermove({ pointerId: 2, clientX: 450, clientY: 300 });
box.onpointerup({ pointerId: 1, clientX: 250, clientY: 300, type: "pointerup" });
box.onpointerup({ pointerId: 2, clientX: 450, clientY: 300, type: "pointerup" });
const beforePostPinchPan = stageViewBox(box);
clickEl(panRight);
const afterPostPinchPan = stageViewBox(box);

// At full view, panning clamps and stays at [0, 0, 1000, 1000].
clickEl(box.querySelector('[data-zoom="reset"]'));
clickEl(panLeft);
clickEl(panUp);
const clampedFull = stageViewBox(box);

console.log(JSON.stringify({
  afterRight, afterDown, afterLeft, afterUp,
  sameZoomBtn, samePanBtn, sameHover, focusKeptOnZoom,
  postPinchPanned: afterPostPinchPan[0] > beforePostPinchPan[0],
  clampedFull,
}));
""",
        )
        self.assertEqual(got["afterRight"], [280, 200, 400, 400])
        self.assertEqual(got["afterDown"], [280, 280, 400, 400])
        self.assertEqual(got["afterLeft"], [200, 280, 400, 400])
        self.assertEqual(got["afterUp"], [200, 200, 400, 400])
        self.assertTrue(got["sameZoomBtn"])
        self.assertTrue(got["samePanBtn"])
        self.assertTrue(got["sameHover"])
        self.assertTrue(got["focusKeptOnZoom"])
        self.assertTrue(got["postPinchPanned"])
        self.assertEqual(got["clampedFull"], [0, 0, 1000, 1000])

    def test_keyboard_pan_zoom_reset_and_modifier_passthrough(self):
        got = run_node(
            WM_FILES,
            STAGE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Kalimdor", aspect: 1, coast: [], zones: [] };
const box = stageBox(600, 600);
wm.draw(box, { key: "kb-nav", shape, compact: false, focus: [200, 200, 400, 400], summary: "", dots: [] });
const key = (k, mods = {}) => {
  let prevented = false;
  box.onkeydown({ key: k, target: box.querySelector("svg"), preventDefault() { prevented = true; }, ...mods });
  return { prevented, vb: stageViewBox(box) };
};
const r = key("ArrowRight");
const d = key("ArrowDown");
const l = key("ArrowLeft");
const u = key("ArrowUp");
const mod = key("ArrowRight", { altKey: true });
const zin = key("+");
const zinEq = key("=");
const zout = key("-");
const modZoom = key("=", { ctrlKey: true });
const reset0 = key("0");
key("+");
const resetHome = key("Home");
console.log(JSON.stringify({ r, d, l, u, mod, zin, zinEq, zout, modZoom, reset0, resetHome }));
""",
        )
        self.assertEqual(got["r"], {"prevented": True, "vb": [280, 200, 400, 400]})
        self.assertEqual(got["d"], {"prevented": True, "vb": [280, 280, 400, 400]})
        self.assertEqual(got["l"], {"prevented": True, "vb": [200, 280, 400, 400]})
        self.assertEqual(got["u"], {"prevented": True, "vb": [200, 200, 400, 400]})
        self.assertEqual(got["mod"], {"prevented": False, "vb": [200, 200, 400, 400]})
        self.assertTrue(got["zin"]["prevented"])
        self.assertLess(got["zin"]["vb"][2], 400)
        self.assertTrue(got["zinEq"]["prevented"])
        self.assertLess(got["zinEq"]["vb"][2], got["zin"]["vb"][2])
        self.assertTrue(got["zout"]["prevented"])
        self.assertGreater(got["zout"]["vb"][2], got["zinEq"]["vb"][2])
        self.assertFalse(got["modZoom"]["prevented"])
        self.assertEqual(got["modZoom"]["vb"], got["zout"]["vb"])
        self.assertEqual(got["reset0"], {"prevented": True, "vb": [0, 0, 1000, 1000]})
        self.assertEqual(
            got["resetHome"], {"prevented": True, "vb": [0, 0, 1000, 1000]}
        )

    def test_cluster_keyboard_activation_restores_focus_to_revealed_dot_or_cluster(
        self,
    ):
        got = run_node(
            WM_FILES,
            STAGE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Kalimdor", aspect: 1, coast: [], zones: [] };

// Case 1: cluster separates into individual dots on Enter -> focus moves to revealed member dot.
const box1 = stageBox(360, 360);
wm.draw(box1, {
  key: "kb-clu-sep", shape, compact: false, focus: null, summary: "",
  dots: [
    { name: "FarOne", x: 900, y: 900, color: "#fff", family: true, head: true },
    { name: "NearA", x: 200, y: 200, color: "#fff", family: true, head: false },
    { name: "NearB", x: 240, y: 200, color: "#fff", family: false, head: false },
  ],
});
const clu1 = box1.querySelector("[data-cluster]");
const clu1Tab = clu1.getAttribute("tabindex");
clu1.focus();
let enterPrevented = false;
box1.onkeydown({ key: "Enter", target: clu1, preventDefault() { enterPrevented = true; } });
const active1 = document.activeElement;

// Case 2: tightly packed cluster stays clustered on Space -> focus moves to remaining cluster.
const box2 = stageBox(360, 360);
wm.draw(box2, {
  key: "kb-clu-tight", shape, compact: false, focus: null, summary: "",
  dots: [
    { name: "TightA", x: 200, y: 200, color: "#fff", family: true, head: false },
    { name: "TightB", x: 201, y: 200, color: "#fff", family: false, head: false },
  ],
});
const clu2 = box2.querySelector("[data-cluster]");
clu2.focus();
let spacePrevented = false;
box2.onkeydown({ key: " ", target: clu2, preventDefault() { spacePrevented = true; } });
const active2 = document.activeElement;

console.log(JSON.stringify({
  clu1Tab,
  enterPrevented,
  active1Class: active1 && active1.getAttribute("class"),
  active1Href: active1 && active1.getAttribute("href"),
  spacePrevented,
  active2Class: active2 && active2.getAttribute("class"),
}));
""",
        )
        self.assertEqual(got["clu1Tab"], "0")
        self.assertTrue(got["enterPrevented"])
        self.assertEqual(got["active1Class"], "wm-dot")
        self.assertIn(got["active1Href"], ("#/m/NearA", "#/m/NearB"))
        self.assertTrue(got["spacePrevented"])
        self.assertEqual(got["active2Class"], "wm-cluster")

    def test_keyboard_zone_focus_pin_escape_and_refresh_preservation(self):
        got = run_node(
            WM_FILES,
            STAGE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const shape = {
  name: "Kalimdor", aspect: 1, coast: [],
  zones: [
    { name: "Durotar", label: "Durotar", d: "M0 0 L10 10 Z", cx: 200, cy: 200, room: 40 },
    { name: "Mulgore", label: "Mulgore", d: "M20 20 L30 30 Z", cx: 400, cy: 400, room: 40 },
  ],
};
const box = stageBox(600, 600);
const opts = {
  key: "kb-zone", shape, compact: false, focus: null, summary: "initial summary",
  dots: [], whoIn: (z) => z + ": Aaa",
};
wm.draw(box, opts);
const fireSvg = (type, ev) => (box.querySelector("svg").listeners[type] || []).forEach((fn) => fn(ev));
const zoneOf = (name) => box.querySelectorAll("[data-zone]").find((z) => z.getAttribute("data-zone") === name);
const hover = box.querySelector("[data-hover]");

// Focusin previews zone, focusout restores summary when unpinned.
fireSvg("focusin", { target: zoneOf("Durotar") });
const onFocus = hover.textContent;
fireSvg("focusout", { target: zoneOf("Durotar") });
const onBlur = hover.textContent;

// Enter pins Durotar and sets aria-pressed="true".
fireSvg("keydown", { key: "Enter", target: zoneOf("Durotar"), preventDefault() {} });
const pressedAfterPin = zoneOf("Durotar").getAttribute("aria-pressed");
fireSvg("focusout", { target: zoneOf("Durotar") });
const staysPinnedOnBlur = hover.textContent;

// 15-second refresh updates whoIn in place without clobbering the pinned zone with summary.
wm.draw(box, { ...opts, summary: "refreshed summary", whoIn: (z) => z + ": Aaa, Bbb" });
const afterRefresh = hover.textContent;
const pressedAfterRefresh = zoneOf("Durotar").getAttribute("aria-pressed");

// Space toggles the pinned zone off.
fireSvg("keydown", { key: " ", target: zoneOf("Durotar"), preventDefault() {} });
const afterToggleOff = hover.textContent;
const pressedAfterToggle = zoneOf("Durotar").getAttribute("aria-pressed");

// Pin Mulgore, then Escape clears the pin.
fireSvg("keydown", { key: "Enter", target: zoneOf("Mulgore"), preventDefault() {} });
let escPrevented = false;
box.onkeydown({ key: "Escape", target: zoneOf("Mulgore"), preventDefault() { escPrevented = true; } });
const afterEscape = hover.textContent;
const mulgoreAfterEscape = zoneOf("Mulgore").getAttribute("aria-pressed");

console.log(JSON.stringify({
  onFocus, onBlur, pressedAfterPin, staysPinnedOnBlur,
  afterRefresh, pressedAfterRefresh, afterToggleOff, pressedAfterToggle,
  escPrevented, afterEscape, mulgoreAfterEscape,
}));
""",
        )
        self.assertEqual(
            got,
            {
                "onFocus": "Durotar: Aaa",
                "onBlur": "initial summary",
                "pressedAfterPin": "true",
                "staysPinnedOnBlur": "Durotar: Aaa",
                "afterRefresh": "Durotar: Aaa, Bbb",
                "pressedAfterRefresh": "true",
                "afterToggleOff": "refreshed summary",
                "pressedAfterToggle": "false",
                "escPrevented": True,
                "afterEscape": "refreshed summary",
                "mulgoreAfterEscape": "false",
            },
        )

    def test_full_map_dom_order_live_region_and_compact_non_interactivity(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const shape = {
  name: "Kalimdor", aspect: 1, coast: [],
  zones: [{ name: "TheBarrens", label: "The Barrens", d: "M0 0 L10 10 Z", cx: 200, cy: 200, room: 40 }],
};
const full = fakeBox(600, 600);
wm.draw(full, { key: "dom-full", shape, compact: false, focus: null, summary: "ok", dots: [] });
const fh = full.innerHTML;

const mini = fakeBox(320, 220);
wm.draw(mini, { key: "dom-mini", shape, compact: true, focus: [0, 0, 420, 294], summary: "ok", dots: [] });
const mh = mini.innerHTML;

console.log(JSON.stringify({
  controlsBeforeStage: fh.indexOf('class="wm-controls"') > -1 && fh.indexOf('class="wm-controls"') < fh.indexOf('data-map-stage'),
  liveRegion: fh.includes('data-hover role="status" aria-live="polite" aria-atomic="true"'),
  svgFocusable: /<svg class="wm-svg" tabindex="0"/.test(fh),
  zoneFocusable: fh.includes('class="wm-zone" data-zone="TheBarrens" tabindex="0" role="button" aria-label="The Barrens" aria-pressed="false"'),
  panDirs: ["up", "down", "left", "right"].every((d) => fh.includes(`data-pan="${d}"`) && fh.includes(`ph-caret-${d}`)),
  miniHasControls: mh.includes("wm-controls") || mh.includes("data-pan") || mh.includes("data-zoom"),
  miniHasTabindex: mh.includes("tabindex="),
  miniHasLiveRegion: mh.includes('role="status"') || mh.includes("aria-live="),
  miniZoneInteractive: /class="wm-zone"[^>]*role="button"/.test(mh),
}));
""",
        )
        self.assertEqual(
            got,
            {
                "controlsBeforeStage": True,
                "liveRegion": True,
                "svgFocusable": True,
                "zoneFocusable": True,
                "panDirs": True,
                "miniHasControls": False,
                "miniHasTabindex": False,
                "miniHasLiveRegion": False,
                "miniZoneInteractive": False,
            },
        )


@needs_node
class StuckIndicators(unittest.TestCase):
    def test_roster_stuck_and_stuck_names_distinguish_unmeasured_from_zero(self):
        got = run_app_node(
            r"""
const { roster } = await import("./app/models/roster.js");
const notReady = roster({ data: null, at: 0 });
const failed = roster({ error: "HTTP 503" });
const healthy = roster({
  data: { checked_at: 1000, members: [{ name: "Grug", stuck: false }] },
  at: 1,
});
const withStuck = roster({
  data: {
    checked_at: 1000,
    members: [
      { name: "Grug", stuck: false },
      { name: "Ugga", stuck: true, since: 1000 - 18 * 60 },
      { name: "Zug", stuck: true, since: null },
    ],
  },
  at: 1,
});
console.log(JSON.stringify({
  notReady: [notReady.stuck(), notReady.stuckNames().size],
  failed: [failed.stuck(), failed.stuckNames().size],
  healthy: [healthy.stuck(), [...healthy.stuckNames()]],
  withStuck: [withStuck.stuck().map((m) => m.name), [...withStuck.stuckNames()]],
}));
"""
        )
        self.assertEqual(got["notReady"], [None, 0])
        self.assertEqual(got["failed"], [None, 0])
        self.assertEqual(got["healthy"], [[], []])
        self.assertEqual(got["withStuck"], [["Ugga", "Zug"], ["Ugga", "Zug"]])

    def test_dots_for_propagates_stuck_and_preserves_ghost_color(self):
        got = run_node(
            WM_FILES,
            r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Eastern Kingdoms", aspect: 1, zones: [] };
const people = new Map([
  ["Ugga", { family: true, color: "#c69b6d", ghost: false, stuck: true, stuckFor: "18m", head: false }],
  ["Spooky", { family: true, color: "#c69b6d", ghost: true, stuck: true, stuckFor: "5m", head: false }],
  ["Fine", { family: false, color: "#d9c79c", ghost: false, stuck: false, stuckFor: null, head: false }],
]);
const dots = wm.dotsFor(shape, "0", [
  { name: "Ugga", continent: "0", u: 0.2, v: 0.2, zone: "StormwindCity" },
  { name: "Spooky", continent: "0", u: 0.4, v: 0.4, zone: "StormwindCity" },
  { name: "Fine", continent: "0", u: 0.6, v: 0.6, zone: "StormwindCity" },
], people);
console.log(JSON.stringify(dots.map((d) => ({
  name: d.name, stuck: d.stuck, stuckFor: d.stuckFor, ghost: d.ghost, color: d.color,
}))));
""",
        )
        self.assertEqual(
            got,
            [
                {
                    "name": "Ugga",
                    "stuck": True,
                    "stuckFor": "18m",
                    "ghost": False,
                    "color": "#c69b6d",
                },
                {
                    "name": "Spooky",
                    "stuck": True,
                    "stuckFor": "5m",
                    "ghost": True,
                    "color": "#9aa4b8",
                },
                {
                    "name": "Fine",
                    "stuck": False,
                    "stuckFor": None,
                    "ghost": False,
                    "color": "#d9c79c",
                },
            ],
        )

    def test_stuck_dot_svg_ring_labels_aria_legend_and_signature(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [] };
const box = fakeBox(1000, 1000);
const dots = [
  { name: "Ugga", x: 200, y: 200, color: "#c69b6d", family: true, head: false, ghost: false, stuck: true, stuckFor: "18m" },
  { name: "Spooky", x: 500, y: 500, color: "#9aa4b8", family: true, head: false, ghost: true, stuck: true, stuckFor: null },
  { name: "Fine", x: 800, y: 800, color: "#d9c79c", family: false, head: false, ghost: false, stuck: false, stuckFor: null },
];
wm.draw(box, { key: "stuck-svg", shape, compact: false, focus: null, summary: "", dots });
const html1 = box.innerHTML;
const sig1 = box.getAttribute("data-map-sig");
const texts1 = labels(html1).map((l) => l.text);

// Update duration only: signature must invalidate and label must update.
dots[0] = { ...dots[0], stuckFor: "19m" };
wm.draw(box, { key: "stuck-svg", shape, compact: false, focus: null, summary: "", dots });
const html2 = box.innerHTML;
const sig2 = box.getAttribute("data-map-sig");

// Recover from stuck: signature must invalidate and ring must disappear.
dots[0] = { ...dots[0], stuck: false, stuckFor: null };
wm.draw(box, { key: "stuck-svg", shape, compact: false, focus: null, summary: "", dots });
const html3 = box.innerHTML;
const sig3 = box.getAttribute("data-map-sig");

console.log(JSON.stringify({
  stuckRings1: (html1.match(/class="wm-stuck-ring"/g) || []).length,
  amberRings1: (html1.match(/class="wm-stuck-ring"[^>]*stroke="#f59e0b"/g) || []).length,
  uggaAria1: html1.includes('aria-label="Ugga (stuck 18m)"'),
  spookyAria1: html1.includes('aria-label="Spooky (stuck) (ghost)"'),
  spookyGhostFill: html1.includes('fill="#9aa4b8"'),
  fineAria1: html1.includes('aria-label="Fine"'),
  texts1,
  legendStuck: html1.includes('<span class="wm-key stuck"></span>stuck'),
  sigChangedOnDuration: sig1 !== sig2,
  uggaUpdatedLabel: html2.includes("Ugga (stuck 19m)"),
  sigChangedOnRecover: sig2 !== sig3,
  stuckRingsAfterRecover: (html3.match(/class="wm-stuck-ring"/g) || []).length,
}));
""",
        )
        self.assertEqual(got["stuckRings1"], 2)
        self.assertEqual(got["amberRings1"], 2)
        self.assertTrue(got["uggaAria1"])
        self.assertTrue(got["spookyAria1"])
        self.assertTrue(got["spookyGhostFill"])
        self.assertTrue(got["fineAria1"])
        self.assertIn("Ugga (stuck 18m)", got["texts1"])
        self.assertIn("Spooky (stuck) (ghost)", got["texts1"])
        self.assertTrue(got["legendStuck"])
        self.assertTrue(got["sigChangedOnDuration"])
        self.assertTrue(got["uggaUpdatedLabel"])
        self.assertTrue(got["sigChangedOnRecover"])
        self.assertEqual(got["stuckRingsAfterRecover"], 1)

    def test_cluster_badge_highlights_stuck_members_in_amber_and_aria(self):
        got = run_node(
            WM_FILES,
            FAKE_BOX
            + r"""
const wm = await import("./views/now/worldmap.js");
const shape = { name: "Eastern Kingdoms", aspect: 1, coast: [], zones: [] };
const dots = [
  { name: "Zug", x: 100, y: 100, color: "#c69b6d", family: true, head: true, stuck: true, stuckFor: "14m" },
  { name: "SG01", x: 105, y: 100, color: "#d9c79c", family: false, head: false, stuck: false },
  { name: "SG02", x: 110, y: 100, color: "#d9c79c", family: false, head: false, stuck: true, stuckFor: "4m" },
  { name: "OkA", x: 800, y: 800, color: "#d9c79c", family: false, head: false, stuck: false },
  { name: "OkB", x: 805, y: 800, color: "#d9c79c", family: false, head: false, stuck: false },
];
const grouped = wm.clusterDots(dots, 0.36);
const box = fakeBox(360, 360);
wm.draw(box, { key: "clu-stuck", shape, compact: false, focus: null, summary: "", dots });
const html = box.innerHTML;
console.log(JSON.stringify({
  clusterCounts: grouped.clusters.map((c) => ({ names: c.names, stuck: c.stuck })),
  stuckClusterClass: html.includes('class="wm-cluster is-stuck"'),
  stuckClusterStroke: /class="wm-cluster is-stuck"[^>]*>[\s\S]*?stroke="#f59e0b"/.test(html),
  stuckClusterAria: html.includes('aria-label="3 characters here (2 stuck): Zug, SG01, SG02"'),
  healthyClusterAria: html.includes('aria-label="2 characters here: OkA, OkB"'),
  healthyClusterStroke: /aria-label="2 characters here: OkA, OkB"[^>]*>[\s\S]*?stroke="#e8d9b0"/.test(html),
}));
""",
        )
        self.assertEqual(
            got["clusterCounts"],
            [
                {"names": ["Zug", "SG01", "SG02"], "stuck": 2},
                {"names": ["OkA", "OkB"], "stuck": 0},
            ],
        )
        self.assertTrue(got["stuckClusterClass"])
        self.assertTrue(got["stuckClusterStroke"])
        self.assertTrue(got["stuckClusterAria"])
        self.assertTrue(got["healthyClusterAria"])
        self.assertTrue(got["healthyClusterStroke"])

    def test_map_page_sorts_stuck_first_in_zone_cards_and_marks_who_in(self):
        got = run_app_node(
            MAP_FIXTURE
            + FAKE_BOX
            + r"""
const now = 1700000000;
reads["/shapes.json"].data["0"] = {
  ...shape,
  zones: [
    { name: "StormwindCity", label: "Stormwind City", d: "M0 0 L5 5 Z", cx: 300, cy: 300, room: 40 },
    { name: "SearingGorge", label: "Searing Gorge", d: "M0 0 L5 5 Z", cx: 500, cy: 500, room: 40 },
  ],
};
reads["/api/v2/roster"].data = {
  checked_at: now,
  members: [
    { name: "Grug", family: "Grug", class: "warrior", lead: true, stuck: false },
    { name: "Ugga", family: "Grug", class: "priest", stuck: true, since: now - 18 * 60 },
    { name: "Fally", family: "Grug", class: "mage", stuck: true, since: null },
    { name: "Zug", family: "Zug", class: "warrior", lead: true, stuck: false },
    { name: "Insto", guild: "Cave", class: "rogue", stuck: false },
    { name: "Offy", guild: "Cave", class: "mage", stuck: false },
    ...sg.map((d, i) => ({
      name: d.name,
      guild: "Cave",
      class: "warrior",
      stuck: d.name === "SG10",
      since: d.name === "SG10" ? now - 14 * 60 : null,
    })),
  ],
};
const page = mapView.render(ctx).s;
const where = page.slice(page.indexOf('class="where"'));
const swCard = where.slice(where.indexOf("Stormwind City"), where.indexOf("BlackrockDepths"));
const sgCard = where.slice(where.indexOf("Searing Gorge"), where.indexOf("Stormwind City"));

// Drive after() with a hover-capable fake box to check whoIn readout.
const listeners = {};
const hoverLine = { textContent: "" };
const box = fakeBox(1000, 1000);
box._svg.addEventListener = (t, fn) => { (listeners[t] = listeners[t] || []).push(fn); };
const origQs = box.querySelector.bind(box);
box.querySelector = (sel) => (sel === "[data-hover]" ? hoverLine : origQs(sel));
mapView.after({ querySelector: () => box, querySelectorAll: () => [] }, ctx);
const fireOver = (zone) => (listeners.pointerover || []).forEach((fn) => fn({
  target: { closest: (sel) => (sel === "[data-zone]" ? { getAttribute: () => zone } : null) },
}));
fireOver("StormwindCity");
const swHover = hoverLine.textContent;
fireOver("SearingGorge");
const sgHover = hoverLine.textContent;

const countLine = page.split("\n").find((r) => r.includes("Of ours on this continent")) || "";
console.log(JSON.stringify({
  continentCounts: countLine.match(/\d+/g)?.map(Number),
  uggaBeforeGrug: swCard.indexOf("Ugga") >= 0 && swCard.indexOf("Ugga") < swCard.indexOf("Grug"),
  fallyBeforeGrug: swCard.indexOf("Fally") >= 0 && swCard.indexOf("Fally") < swCard.indexOf("Grug"),
  uggaStuckTag: swCard.includes('<span class="where-stuck">(stuck 18m)</span>'),
  fallyStuckTag: swCard.includes('<span class="where-stuck">(stuck)</span>'),
  sg10PromotedFirst: sgCard.indexOf("SG10") >= 0 && sgCard.indexOf("SG10") < sgCard.indexOf("SG01"),
  sg10StuckTag: sgCard.includes('<span class="where-stuck">(stuck 14m)</span>'),
  sgStillCappedAt8: sgCard.includes("Show all 10") && !sgCard.includes("SG09"),
  swHover,
  sgHover,
  fallbackHasStuckRing: /aria-label="Fally \(stuck\) \(zone centre, position not read\)"[^>]*>[\s\S]*?class="wm-stuck-ring"/.test(box.innerHTML),
}));
"""
        )
        self.assertEqual(got["continentCounts"], [12, 1, 1])
        self.assertTrue(got["uggaBeforeGrug"])
        self.assertTrue(got["fallyBeforeGrug"])
        self.assertTrue(got["uggaStuckTag"])
        self.assertTrue(got["fallyStuckTag"])
        self.assertTrue(got["sg10PromotedFirst"])
        self.assertTrue(got["sg10StuckTag"])
        self.assertTrue(got["sgStillCappedAt8"])
        self.assertEqual(
            got["swHover"], "Stormwind City: Ugga (stuck 18m), Fally (stuck), Grug"
        )
        self.assertTrue(
            got["sgHover"].startswith("Searing Gorge: SG10 (stuck 14m), SG01")
        )
        self.assertTrue(got["fallbackHasStuckRing"])

    def test_now_minimap_surfaces_stuck_bots_and_invalidates_stamp(self):
        got = run_app_node(
            FAKE_BOX
            + r"""
globalThis.window = {
  addEventListener() {},
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  dispatchEvent() {},
  setInterval() { return 0; },
  clearInterval() {},
};
globalThis.document = {
  addEventListener() {},
  getElementById: () => null,
  querySelector: () => null,
  querySelectorAll: () => [],
  createElement: () => {
    const node = {
      className: "",
      style: {},
      dataset: {},
      children: [],
      get firstChild() { return this.children[0]; },
      get lastChild() { return this.children[this.children.length - 1]; },
      setAttribute() {},
      getAttribute: () => null,
      addEventListener() {},
      removeEventListener() {},
      append(...xs) { this.children.push(...xs); },
      appendChild(x) { this.children.push(x); return x; },
      remove() {},
      querySelector: () => null,
      querySelectorAll: () => [],
      classList: { add() {}, remove() {}, toggle() {} },
    };
    return node;
  },
};
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const nowView = (await import("./app/views/now.js")).default;
const fams = await import("./app/families.js");
fams.learn({
  families: [{ key: "Grug", names: ["Grug", "Ugga"] }],
  guilds: [{ slug: "cave", name: "Cave" }],
});
const shape = {
  name: "Eastern Kingdoms", aspect: 1, coast: [],
  zones: [{ name: "StormwindCity", label: "Stormwind City", d: "M0 0 L5 5 Z", cx: 100, cy: 100, room: 40 }],
};
const now = 1700000000;
const v3 = (famMembers, gen, at) => ({ data: {
  generated_at: gen, version: "3", partial: false,
  sources: { roster: { state: "ok" }, runs: { state: "ok" } },
  unknowns: [],
  data: { shell: null, realm: null, attention: [], attention_total: 0,
    guilds: [], runs: [],
    families: [{ key: "Grug", leader: "Grug", online: 2, stalled: false, members: famMembers }] },
}, at });
const reads = {
  "/shapes.json": { data: { "0": shape }, at: 1 },
  "/api/map": {
    data: {
      dots: [
        { name: "Grug", continent: "0", u: 0.35, v: 0.5, zone: "StormwindCity" },
        { name: "Ugga", continent: "0", u: 0.45, v: 0.5, zone: "StormwindCity" },
      ],
    },
    at: 1,
  },
  "/api/wall": {
    data: {
      members: [
        { name: "Grug", family: "Grug", class: "warrior", class_colour: "#c79c6e", leader: true },
        { name: "Ugga", family: "Grug", class: "priest", class_colour: "#fff" },
      ],
    },
    at: 1,
  },
  "/api/v3/now": v3(
    [
      { name: "Grug", life: "alive", stuck: false },
      { name: "Ugga", life: "alive", stuck: false },
    ],
    now,
    1,
  ),
  "/api/v2/achievements": { data: { items: [] }, at: 1 },
};
const ctx = { get: (p) => reads[p] || { data: null, at: 0 } };
const box = fakeBox(420, 294);
const link = { attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, querySelector: () => null };
const main = {
  querySelector: (sel) => {
    if (sel === '[data-map-box="Grug"]') return box;
    if (sel === '[data-minimap="Grug"]') return link;
    return null;
  },
  querySelectorAll: () => [],
};

const stampHealthy = nowView.stamp(ctx);
nowView.after(main, ctx);
const htmlHealthy = box.innerHTML;

reads["/api/v3/now"] = v3(
  [
    { name: "Grug", life: "alive", stuck: false },
    { name: "Ugga", life: "alive", stuck: true, since: now - 18 * 60 },
  ],
  now,
  2,
);
const stampStuck = nowView.stamp(ctx);
nowView.after(main, ctx);
const htmlStuck = box.innerHTML;

reads["/api/v3/now"] = v3(
  [
    { name: "Grug", life: "alive", stuck: false },
    { name: "Ugga", life: "alive", stuck: true, since: now - 18 * 60 },
  ],
  now + 60,
  3,
);
const stampLater = nowView.stamp(ctx);

console.log(JSON.stringify({
  stampChangedOnStuck: stampHealthy !== stampStuck,
  stampChangedOnDuration: stampStuck !== stampLater,
  healthyHasRing: htmlHealthy.includes("wm-stuck-ring"),
  healthySummaryHasStuck: htmlHealthy.includes("stuck"),
  stuckHasRing: htmlStuck.includes('class="wm-stuck-ring"'),
  stuckSummary: htmlStuck.includes("2 of 2 here; Grug in Stormwind City; 1 stuck"),
  stuckDotLabel: htmlStuck.includes("Ugga (stuck 18m)"),
}));
"""
        )
        self.assertTrue(got["stampChangedOnStuck"])
        self.assertTrue(got["stampChangedOnDuration"])
        self.assertFalse(got["healthyHasRing"])
        self.assertFalse(got["healthySummaryHasStuck"])
        self.assertTrue(got["stuckHasRing"])
        self.assertTrue(got["stuckSummary"])
        self.assertTrue(got["stuckDotLabel"])


if __name__ == "__main__":
    unittest.main()
