"""The Map preview at #/next/map: one v3 map read, phone-first, honest states.

Router and view are the public seams, run under node like the other app
tests. Fixtures are synthetic and follow apiv3/worldmap.py.
"""

import json
import pathlib
import unittest

from test_app_flagship import needs_node
from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent
AT = 1700000000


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
        "continent": None,
        "continents": [
            {"id": "0", "name": "Eastern Kingdoms", "placed": 3},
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
                continent="1",
                u=0.0,
                v=1.0,
                zone="Blackfathom Deeps",
            ),
        ],
        "instance_members": ["Delver", "Rimdelver"],
        "other_continents": [],
        "unplaced_members": [unplaced_member("Lostbot")],
        "freshest_seconds": 5,
    }
    data.update(over.pop("data", {}))
    return envelope(data, **over)


def render(query=None, payloads=None, now_ms=None, **read_over):
    reads = {}
    for path, payload in (payloads or {"/api/v3/map": map_payload()}).items():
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
    clock_setup = ""
    if now_ms is not None:
        clock_setup = "Date.now = () => %d;\n" % now_ms
    script = (
        clock_setup
        + "const reads = %s; const asked = [];\n"
        + "const ctx = { params: {}, query: %s,"
        + " get: (k) => { asked.push(k); return reads[k]; } };\n"
        + "console.log(JSON.stringify({markup: M.default.render(ctx).s, asked,"
        + " reads: M.default.reads(ctx), css: M.default.css}));"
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

    def test_one_primary_read_and_continent_scope_control(self):
        whole = render()
        self.assertEqual(whole["reads"], ["/api/v3/map"])
        self.assertEqual(set(whole["asked"]), {"/api/v3/map"})
        self.assertIn("#/next/map?continent=0", whole["markup"])
        self.assertIn("#/next/map?continent=1", whole["markup"])

        scoped_path = "/api/v3/map?continent=0"
        scoped_payload = map_payload(
            data={
                "continent": "0",
                "members": [
                    member("Scout", placement="measured"),
                    member("Edgewalker", placement="clamped"),
                    member("Delver", placement="instance_entrance", instance=True),
                ],
                "instance_members": ["Delver"],
                "other_continents": [
                    {"id": "1", "name": "Kalimdor", "members": ["Rimdelver"]}
                ],
            }
        )
        scoped = render(
            query={"continent": "0"}, payloads={scoped_path: scoped_payload}
        )
        self.assertEqual(scoped["reads"], [scoped_path])
        self.assertEqual(set(scoped["asked"]), {scoped_path})
        self.assertIn("Kalimdor", scoped["markup"])
        self.assertIn("Rimdelver", scoped["markup"])
        self.assertIn("Delver", scoped["markup"])
        self.assertIn("Lostbot", scoped["markup"])

        # Bad continent query falls back to unscoped read rather than injecting.
        bad = render(
            query={"continent": "bad/continent!"},
            payloads={"/api/v3/map": map_payload()},
        )
        self.assertEqual(bad["reads"], ["/api/v3/map"])

    def test_all_four_placement_kinds_are_distinct_and_legended_and_unplaced_has_no_dot(
        self,
    ):
        out = render()["markup"]
        # Legend names all four placement kinds explicitly.
        self.assertIn("Measured inside region", out)
        self.assertIn("Clamped to region edge", out)
        self.assertIn("Instance entrance", out)
        self.assertIn("Clamped instance entrance", out)
        # Distinct marker classes for each placement kind.
        self.assertIn("nm-dot--measured", out)
        self.assertIn("nm-dot--clamped", out)
        self.assertIn("nm-dot--instance", out)
        self.assertIn("nm-dot--instance-clamped", out)
        # Unplaced member is named with recorded facts, never given a dot.
        self.assertIn("Lostbot", out)
        self.assertIn("Unknown Map 99999", out)
        self.assertNotIn("zone center", out.lower())

    def test_null_partial_empty_saved_and_failed_states_are_honest(self):
        # Null members: never draw as an empty world.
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
        null_out = render(payloads={"/api/v3/map": null_payload})["markup"]
        self.assertIn("not measured", null_out)
        self.assertIn("Some data is missing", null_out)
        self.assertNotIn("No fresh members", null_out)

        # Measured empty world.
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
        empty_out = render(payloads={"/api/v3/map": empty_payload})["markup"]
        self.assertIn("No fresh members", empty_out)

        # Saved copy and failed refresh notices with no green verdict.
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
                "unplaced_members": [
                    unplaced_member("Lost<b>bot</b>", zone="Zone<&>One")
                ],
            }
        )
        out = render(payloads={"/api/v3/map": payload})["markup"]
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
        self.assertTrue(all(ord(c) < 128 for c in js + css))
        self.assertNotIn("/api/map", js)
        self.assertNotIn("/api/wall", js)
        self.assertNotIn("/api/v2/", js)
        self.assertNotIn("/shapes.json", js)
        self.assertNotIn("operator", js.lower())


if __name__ == "__main__":
    unittest.main()
