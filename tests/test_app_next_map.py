"""The Map preview at #/next/map: one v3 map read, drawn continent picture, capped list.

Router and view are the public seams, run under node like the other app
tests. Fixtures are synthetic and follow apiv3/worldmap.py and shapes.json.
"""

import json
import pathlib
import unittest

from test_app_flagship import needs_node
from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent
AT = 1700000000

SHAPES = {
    "0": {
        "name": "Eastern Kingdoms",
        "aspect": 1.2,
        "coast": ["M0 0 L1000 0 L1000 1200 L0 1200 Z"],
        "zones": [
            {
                "name": "ElwynnForest",
                "label": "Elwynn Forest",
                "d": "M10 10 L100 100 Z",
                "cx": 55.5,
                "cy": 44.5,
            }
        ],
    },
    "1": {
        "name": "Kalimdor",
        "aspect": 1.1,
        "coast": ["M0 0 L1000 0 L1000 1100 L0 1100 Z"],
        "zones": [{"name": "Durotar", "label": "Durotar", "d": "M20 20 L120 120 Z"}],
    },
}


def member(name="Alpha", **over):
    row = {
        "name": name,
        "level": 60,
        "map_id": 0,
        "faction": "horde",
        "zone": "Elwynn Forest",
        "combat": False,
        "bot": True,
        "age_seconds": 5,
        "continent": "0",
        "u": 0.42,
        "v": 0.58,
        "placement": "measured",
        "instance": False,
    }
    row.update(over)
    return row


def unplaced_member(name="Lostbot", **over):
    row = {
        "name": name,
        "level": 45,
        "map_id": 99999,
        "faction": "alliance",
        "zone": "Unknown Map 99999",
        "combat": False,
        "bot": True,
        "age_seconds": 12,
    }
    row.update(over)
    return row


def envelope(data, **over):
    row = {
        "generated_at": AT,
        "version": "v1",
        "partial": False,
        "sources": {"map": {"state": "ok", "checked_at": AT}},
        "unknowns": [],
        "data": data,
    }
    row.update(over)
    return row


def map_payload(**over):
    data = {
        "continent": "0",
        "continents": [
            {"id": "0", "name": "Eastern Kingdoms", "placed": 4},
            {"id": "1", "name": "Kalimdor", "placed": 1},
        ],
        "members": [
            member("Scout", placement="measured", zone="Elwynn Forest"),
            member("Edgewalker", placement="clamped", u=1.0, v=0.0, zone="Swamp"),
            member(
                "Delver",
                placement="instance_entrance",
                instance=True,
                map_id=34,
                zone="The Stockade",
            ),
            member(
                "Rimdelver",
                placement="instance_entrance_clamped",
                instance=True,
                map_id=48,
                u=0.0,
                v=1.0,
                zone="Blackfathom Deeps",
            ),
        ],
        "instance_members": ["Delver", "Rimdelver"],
        "other_continents": [
            {"id": "1", "name": "Kalimdor", "members": ["Westrunner"]}
        ],
        "unplaced_members": [unplaced_member("Lostbot")],
        "freshest_seconds": 5,
    }
    data.update(over.pop("data", {}))
    return envelope(data, **over)


EK_PATH = "/api/v3/map?continent=0"


def families(**names):
    held = [{"key": key, "names": list(who)} for key, who in names.items()]
    return {"data": {"shell": {"families": held}}}


def render(
    query=None, payloads=None, now_ms=None, shapes=SHAPES, now=None, **read_over
):
    reads = {}
    for path, payload in (payloads or {EK_PATH: map_payload()}).items():
        read = {
            "data": payload,
            "at": AT * 1000,
            "error": None,
            "failures": 0,
            "loading": False,
            "saved": False,
        }
        read.update(read_over)
        reads[path] = read
    if now is not None:
        reads["/api/v3/now"] = {"data": now}
    if shapes is not None:
        reads["/shapes.json"] = {
            "data": shapes,
            "at": AT * 1000,
            "error": None,
            "failures": 0,
            "loading": False,
            "saved": False,
        }
    clock_setup = ""
    if now_ms is not None:
        clock_setup = "Date.now = () => %d;\n" % now_ms
    script = (
        clock_setup
        + "const reads = %s; const asked = [];\n"
        + "const ctx = { params: {}, query: %s,"
        + " get: (k) => { asked.push(k); return reads[k]; } };\n"
        + "const t0 = performance.now();\n"
        + "const markup = M.default.render(ctx).s;\n"
        + "const drawMs = performance.now() - t0;\n"
        + "console.log(JSON.stringify({markup, asked, drawMs,"
        + " reads: M.default.reads(ctx), once: M.default.once, css: M.default.css}));"
    ) % (json.dumps(reads), json.dumps(query or {}))
    return node_module("views/nextmap.js", script)


@needs_node
class Preview(unittest.TestCase):
    def test_route_is_separate_and_current_map_stays(self):
        got = node_module(
            "router.js",
            """
console.log(JSON.stringify({sections: M.SECTIONS, routes:
 ["#/next/map", "#/next/map?continent=0", "#/next/map/extra",
  "#/now/map", "#/now/map?c=ek", "#/operator"].map((h) => M.resolve(M.parse(h)))}));
""",
        )
        self.assertNotIn("next", got["sections"])
        self.assertEqual(got["routes"][0]["view"], "nextmap")
        self.assertEqual(got["routes"][1]["view"], "nextmap")
        self.assertEqual(got["routes"][2]["view"], "notfound")
        self.assertEqual(got["routes"][3]["view"], "map")
        self.assertEqual(got["routes"][4]["view"], "map")
        self.assertEqual(got["routes"][5]["view"], "operator")

    def test_defaults_to_eastern_kingdoms_and_switches_continent_in_one_read(self):
        ek = render()
        self.assertEqual(ek["reads"], [EK_PATH])
        self.assertEqual(ek["once"], ["/shapes.json", "/api/v3/now"])
        self.assertEqual(set(ek["asked"]), {EK_PATH, "/shapes.json", "/api/v3/now"})
        self.assertIn("#/next/map?continent=0", ek["markup"])
        self.assertIn("#/next/map?continent=1", ek["markup"])
        self.assertIn("Other continents (1)", ek["markup"])
        self.assertIn("Westrunner", ek["markup"])
        self.assertIn("Instance members (2)", ek["markup"])

        kal_path = "/api/v3/map?continent=1"
        kal_payload = map_payload(
            data={
                "continent": "1",
                "members": [member("Westrunner", continent="1", zone="Durotar")],
                "instance_members": [],
                "other_continents": [
                    {"id": "0", "name": "Eastern Kingdoms", "members": ["Scout"]}
                ],
            }
        )
        kal = render(query={"continent": "1"}, payloads={kal_path: kal_payload})
        self.assertEqual(kal["reads"], [kal_path])
        self.assertIn("Kalimdor map with 1 placed members", kal["markup"])

        # Bad continent query falls back to Eastern Kingdoms ("0").
        bad = render(
            query={"continent": "bad/continent!"}, payloads={EK_PATH: map_payload()}
        )
        self.assertEqual(bad["reads"], [EK_PATH])

    def test_draws_continent_svg_with_four_distinct_shapes_and_legend(self):
        out = render()["markup"]
        # Continent SVG picture is drawn with coast, zones, and all four dot shapes.
        self.assertIn('<svg class="nm-svg"', out)
        self.assertIn('class="nm-coast"', out)
        self.assertIn('class="nm-zone"', out)
        self.assertIn('class="nm-svg-dot--measured"', out)
        self.assertIn('class="nm-svg-dot--clamped"', out)
        self.assertIn('class="nm-svg-dot--instance"', out)
        self.assertIn('class="nm-svg-dot--instance-clamped"', out)
        # Legend names all four placement kinds explicitly.
        self.assertIn("Measured inside region", out)
        self.assertIn("Clamped to region edge", out)
        self.assertIn("Instance entrance", out)
        self.assertIn("Clamped instance entrance", out)
        # Unplaced member is named with recorded facts, never given a dot.
        self.assertIn("Lostbot", out)
        self.assertIn("Unknown Map 99999", out)
        self.assertIn("no dot placed", out)
        self.assertNotIn("zone center", out.lower())

    def test_2600_members_draw_on_svg_and_cap_list_at_50_rows(self):
        # 2,600 live-scale characters on one continent: all plotted as SVG dots,
        # list below capped at 50 rows with "2550 more".
        script = (
            "const many = Array.from({ length: 2600 }, (_, i) => ({\n"
            "  name: 'Bot' + i, level: 60, map_id: 0, faction: 'horde',\n"
            "  zone: 'Elwynn Forest', combat: false, bot: true, age_seconds: 5,\n"
            "  continent: '0', u: (i %% 100) / 100, v: (Math.floor(i / 100) %% 26) / 26,\n"
            "  placement: i %% 2 === 0 ? 'measured' : 'clamped', instance: false,\n"
            "}));\n"
            "const payload = {\n"
            "  generated_at: %d, version: 'v1', partial: false,\n"
            "  sources: { map: { state: 'ok', checked_at: %d } }, unknowns: [],\n"
            "  data: {\n"
            "    continent: '0',\n"
            "    continents: [{ id: '0', name: 'Eastern Kingdoms', placed: 2600 }],\n"
            "    members: many, instance_members: [], other_continents: [],\n"
            "    unplaced_members: [], freshest_seconds: 5,\n"
            "  },\n"
            "};\n"
            "const reads = {\n"
            "  %s: { data: payload, at: %d, error: null, failures: 0, loading: false, saved: false },\n"
            "  '/shapes.json': { data: %s, at: %d, error: null, failures: 0, loading: false, saved: false },\n"
            "};\n"
            "const ctx = { params: {}, query: {}, get: (k) => reads[k] };\n"
            "const t0 = performance.now();\n"
            "const markup = M.default.render(ctx).s;\n"
            "const drawMs = performance.now() - t0;\n"
            "console.log(JSON.stringify({ markup, drawMs }));\n"
        ) % (AT, AT, json.dumps(EK_PATH), AT * 1000, json.dumps(SHAPES), AT * 1000)
        got = node_module("views/nextmap.js", script)
        out = got["markup"]
        self.assertEqual(out.count('class="nm-row"'), 50)
        self.assertIn("Showing 50 of 2600 (2550 more).", out)
        self.assertEqual(
            out.count('class="nm-svg-dot--measured"')
            + out.count('class="nm-svg-dot--clamped"'),
            2600,
        )
        print(
            f"nextmap 2600-member draw: {got['drawMs']:.1f} ms, 50 list rows, 2550 more"
        )
        self.assertLess(got["drawMs"], 2000.0)

    def crowd(self, sides, zone="ElwynnForest", **over):
        return [
            member("%s%d" % (zone, n), faction=side, zone=zone, **over)
            for n, side in enumerate(sides)
        ]

    def drawn(self, members, **kw):
        payload = map_payload(data={"members": members})
        return render(payloads={EK_PATH: payload}, **kw)["markup"]

    def test_dots_and_counts_take_the_side_of_the_member(self):
        out = self.drawn(self.crowd(["alliance", "horde", "horde", None]))
        dot = 'class="nm-svg-dot--measured" data-side="%s"'
        self.assertEqual(
            [1, 2, 1],
            [out.count(dot % side) for side in ("alliance", "horde", "none")],
        )
        self.assertIn('<span class="v">1</span><span class="k">Alliance</span>', out)
        self.assertIn('<span class="v">2</span><span class="k">Horde</span>', out)
        self.assertIn("1 with no side measured", out)

    def test_family_members_stand_out_and_are_drawn_over_the_rest(self):
        members = [member("Ash"), member("Birch"), member("Cedar", placement="clamped")]
        out = self.drawn(members, now=families(Ash=["Ash", "Cedar", "Dogwood"]))
        picture = out[out.index('<svg class="nm-svg"') : out.index("</figure>")]
        self.assertEqual(2, picture.count('data-family="yes"'))
        self.assertLess(picture.index("Birch ("), picture.index("Ash ("))
        self.assertIn('r="12" data-family="yes"', picture)
        self.assertIn('width="24" height="24" data-family="yes"', picture)
        self.assertIn(
            "Family member", out[out.index('aria-label="Placement legend"') :]
        )
        css = (HERE / "app" / "views" / "nextmap.css").read_text()
        rule = css[css.index('.nm-svg [data-family="yes"]') :]
        self.assertIn("fill: var(--color-accent)", rule[: rule.index("}")])

    def test_the_families_card_names_who_is_here_and_where(self):
        out = self.drawn(
            [member("Ash", zone="ElwynnForest"), member("Birch")],
            now=families(Ash=["Ash", "Dogwood"], Fir=["Fir"]),
        )
        card = out[out.index('aria-label="Families"') :]
        card = card[: card.index("</section>")]
        self.assertIn("Ash in Elwynn Forest", card)
        self.assertIn("1 of 2 here", card)
        self.assertIn("0 of 1 here", card)
        self.assertNotIn("Birch", card)

    def test_families_nobody_read_are_not_claimed(self):
        for now in (None, {}, {"data": {"shell": {"families": [{"names": None}]}}}):
            with self.subTest(now):
                out = self.drawn([member("Ash")], now=now)
                self.assertNotIn('data-family="yes"', out)
                self.assertNotIn('aria-label="Families"', out)

    def test_an_unknown_side_never_reaches_the_markup_as_a_side(self):
        out = self.drawn(self.crowd(["constructor"]))
        self.assertIn('data-side="none"', out)
        self.assertNotIn("constructor", out)

    def test_fighting_is_counted_and_never_zero_when_not_measured(self):
        fighting = '<span class="k">Fighting now</span>'
        some = self.drawn(
            self.crowd(["horde"], combat=True) + self.crowd(["horde"], zone="Swamp")
        )
        self.assertIn('<span class="v">1</span>' + fighting, some)
        none = self.drawn(self.crowd(["horde"], combat=None))
        self.assertNotIn('<span class="v">0</span>' + fighting, none)

    def test_the_picture_and_the_list_name_a_zone_by_its_label(self):
        out = self.drawn(self.crowd(["horde"]))
        self.assertIn(
            '<text class="nm-zonename" x="55.5" y="44.5">Elwynn Forest</text>', out
        )
        self.assertNotIn("ElwynnForest,", out)
        self.assertIn("Level 60; Elwynn Forest;", out)

    def test_a_shape_with_no_place_for_its_name_draws_no_name(self):
        shapes = {"0": dict(SHAPES["0"], zones=[{"name": "A", "label": "A Zone"}])}
        self.assertNotIn("nm-zonename", self.drawn([member()], shapes=shapes))

    def test_the_busiest_zones_come_first_and_the_rest_sit_behind_a_tap(self):
        members = self.crowd(["alliance", "horde", "horde"], zone="Busy")
        for n in range(11):
            members += self.crowd(["horde"], zone="Quiet%02d" % n)
        out = self.drawn(members)
        zones = out[out.index('aria-label="Busiest zones"') :]
        self.assertLess(zones.index("Busy"), zones.index("Quiet00"))
        self.assertIn("1 Alliance, 2 Horde", zones)
        self.assertIn("Show 2 more", zones)
        self.assertLess(zones.index("Quiet08"), zones.index("Show 2 more"))
        self.assertLess(zones.index("Show 2 more"), zones.index("Quiet09"))

    def test_null_partial_empty_saved_and_failed_states_are_honest(self):
        null_payload = map_payload(
            partial=True,
            sources={"map": {"state": "failed", "checked_at": AT}},
            unknowns=["members", "unplaced_members"],
            data={
                "continents": None,
                "members": None,
                "instance_members": None,
                "other_continents": None,
                "unplaced_members": None,
                "freshest_seconds": None,
            },
        )
        null_out = render(payloads={EK_PATH: null_payload})["markup"]
        self.assertIn("not measured", null_out)
        self.assertIn("Some data is missing", null_out)
        self.assertNotIn("No fresh members", null_out)

        empty_payload = map_payload(
            unknowns=["freshest_seconds"],
            data={
                "members": [],
                "instance_members": [],
                "other_continents": [],
                "unplaced_members": [],
                "freshest_seconds": None,
            },
        )
        empty_out = render(payloads={EK_PATH: empty_payload})["markup"]
        self.assertIn("No fresh members", empty_out)

        saved_out = render(saved=True, now_ms=(AT + 90) * 1000)["markup"]
        self.assertIn("Saved copy", saved_out)
        self.assertNotIn("nm-ok", saved_out)
        err_out = render(error="503", now_ms=(AT + 90) * 1000)["markup"]
        self.assertIn("Latest read failed", err_out)
        self.assertNotIn("nm-ok", err_out)

    def test_ages_advance_against_the_render_clock_and_are_never_frozen(self):
        early = render(now_ms=(AT + 10) * 1000)["markup"]
        later = render(now_ms=(AT + 190) * 1000)["markup"]
        self.assertIn("15s", early)
        self.assertIn("3m", later)
        self.assertNotEqual(early, later)

    def test_hostile_names_and_zones_are_escaped(self):
        payload = map_payload(
            data={
                "members": [
                    member(
                        "Bad<script>alert(1)</script>",
                        zone='<img src=x onerror="alert(2)">',
                    )
                ],
                "instance_members": [],
                "other_continents": [],
                "unplaced_members": [
                    unplaced_member("Lost<b>bot</b>", zone="Zone<&>One")
                ],
            }
        )
        out = render(payloads={EK_PATH: payload})["markup"]
        self.assertNotIn("<script>", out)
        self.assertNotIn("<img src=x", out)
        self.assertNotIn("<b>bot</b>", out)
        self.assertIn("&lt;script&gt;", out)
        self.assertIn("&lt;img src=x", out)
        self.assertIn("Lost&lt;b&gt;bot&lt;/b&gt;", out)

    def test_css_targets_theme_tokens_and_no_legacy_reads(self):
        css = (HERE / "app/views/nextmap.css").read_text()
        js = (HERE / "app/views/nextmap.js").read_text()
        self.assertIn("min-height: 44px", css)
        self.assertIn("min-width: 0", css)
        self.assertNotIn("#", css)
        self.assertTrue(all(ord(c) < 128 for c in js + css))
        self.assertNotIn("/api/map", js)
        self.assertNotIn("/api/wall", js)
        self.assertNotIn("/api/v2/", js)
        self.assertNotIn("operator", js.lower())


if __name__ == "__main__":
    unittest.main()
