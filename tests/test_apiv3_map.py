"""GET /api/v3/map: every fresh member, with how each dot was placed.

The seam is the route over the map server's public map read, and the
builder under it: synthetic snapshot rows in, the envelope a page would
draw out. No snapshot or realm behavior is here.
"""

import json
import logging
import pathlib
import sys
import unittest
from types import SimpleNamespace

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv3
    import map_server
    from apiv2._context import Context
    from map_core import build_payload
    from transform import Geometry

GEO = Geometry.load(str(HERE))


def setUpModule():
    logging.getLogger("apiv3.worldmap").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.worldmap").disabled = False


def row(name="Alpha", **over):
    held = {
        "name": name,
        "level": 60,
        "race": 2,
        "map_id": 1,
        "pos_x": 1573.0,
        "pos_y": -4399.0,
        "in_combat": 0,
        "is_bot": 1,
        "age_seconds": 4,
    }
    held.update(over)
    return held


def world():
    return build_payload(
        [
            row("Measured"),
            row("Clamped", map_id=0, pos_x=999999.0, pos_y=999999.0),
            row("Inside", map_id=34, pos_x=0.0, pos_y=0.0),
            row("Exile", map_id=530, pos_x=-3000.0, pos_y=-12000.0),
            row("Lost", map_id=99999, pos_x=0.0, pos_y=0.0),
        ],
        GEO,
    )


def context(payload=None, error=None):
    def read():
        if error is not None:
            raise error
        return payload

    return Context(read=None, server=SimpleNamespace(map_read=read, GEO=GEO))


def get(query=None, payload=None, error=None):
    return apiv3.handle("/api/v3/map", query or {}, context(payload, error))


class TheMapRead(unittest.TestCase):
    def test_every_dot_names_how_it_was_placed(self):
        self.assertIn("/api/v3/map", apiv3.ROUTES)
        code, answer = get(payload=world())
        self.assertEqual(code, 200)
        self.assertFalse(answer["partial"])
        members = {m["name"]: m for m in answer["data"]["members"]}
        self.assertEqual(members["Measured"]["placement"], "measured")
        self.assertEqual(members["Clamped"]["placement"], "clamped")
        self.assertEqual(members["Inside"]["placement"], "instance_entrance")
        self.assertTrue(members["Inside"]["instance"])
        self.assertEqual(members["Inside"]["zone"], "The Stockade")
        # An exile region is a region, never an instance.
        self.assertEqual(members["Exile"]["continent"], "azuremyst")
        self.assertEqual(members["Exile"]["placement"], "measured")
        self.assertFalse(members["Exile"]["instance"])
        self.assertEqual(answer["data"]["instance_members"], ["Inside"])
        self.assertEqual(answer["data"]["freshest_seconds"], 4)

    def test_unplaced_members_are_named_not_only_counted(self):
        _code, answer = get(payload=world())
        (lost,) = answer["data"]["unplaced_members"]
        self.assertEqual(lost["name"], "Lost")
        self.assertEqual(lost["map_id"], 99999)
        self.assertEqual(lost["level"], 60)
        self.assertNotIn("u", lost)
        self.assertNotIn("placement", lost)

    def test_a_continent_scope_keeps_the_others_explicit(self):
        code, answer = get({"continent": ["0"]}, world())
        self.assertEqual(code, 200)
        data = answer["data"]
        self.assertEqual(data["continent"], "0")
        self.assertEqual(
            sorted(m["name"] for m in data["members"]), ["Clamped", "Inside"]
        )
        others = {row["id"]: row["members"] for row in data["other_continents"]}
        self.assertEqual(others["1"], ["Measured"])
        self.assertEqual(others["azuremyst"], ["Exile"])
        self.assertEqual([m["name"] for m in data["unplaced_members"]], ["Lost"])
        counts = {row["id"]: row["placed"] for row in data["continents"]}
        self.assertEqual(counts["0"], 2)
        self.assertEqual(counts["571"], 0)

    def test_a_bad_continent_is_refused_not_defaulted(self):
        for asked in ("nowhere", "", "0/1"):
            code, answer = get({"continent": [asked]}, world())
            self.assertEqual(code, 400, asked)
            self.assertIn("continent", answer["error"])

    def test_an_empty_world_is_measured_and_its_clock_is_unknown(self):
        code, answer = get(payload=build_payload([], GEO))
        self.assertEqual(code, 200)
        self.assertFalse(answer["partial"])
        self.assertEqual(answer["data"]["members"], [])
        self.assertEqual(answer["data"]["unplaced_members"], [])
        self.assertIsNone(answer["data"]["freshest_seconds"])
        self.assertIn("freshest_seconds", answer["unknowns"])

    def test_a_failed_source_is_null_members_never_an_empty_world(self):
        code, answer = get(error=OSError("private words"))
        self.assertEqual(code, 200)
        self.assertTrue(answer["partial"])
        self.assertIsNone(answer["data"]["members"])
        self.assertIsNone(answer["data"]["unplaced_members"])
        self.assertIsNone(answer["data"]["freshest_seconds"])
        self.assertNotIn("private words", json.dumps(answer))

    def test_an_unreadable_member_is_partial_and_named(self):
        payload = world()
        payload["dots"] = [*payload["dots"], {"name": "Broken"}]
        _code, answer = get(payload=payload)
        self.assertTrue(answer["partial"])
        self.assertIn("members.unreadable_members", answer["unknowns"])
        self.assertNotIn("Broken", [m["name"] for m in answer["data"]["members"]])

    def test_the_existing_route_shares_the_public_read(self):
        self.assertTrue(callable(map_server.map_read))
        source = (HERE / "map_server.py").read_text(encoding="utf-8")
        self.assertIn("return 200, map_read()", source)

    def test_a_scoped_page_is_measured_against_the_whole_world(self):
        rows = [row(f"East{n}", map_id=0, pos_x=0.0, pos_y=0.0) for n in range(100)]
        rows += [row(f"West{n}") for n in range(100)]
        payload = build_payload(rows, GEO)
        _code, whole = get(payload=payload)
        _code, scoped = get({"continent": ["0"]}, payload)
        whole_bytes = len(json.dumps(whole).encode())
        scoped_bytes = len(json.dumps(scoped).encode())
        print(
            f"map fixture: 200 members {whole_bytes} json bytes, "
            f"one continent {scoped_bytes}"
        )
        self.assertLess(scoped_bytes, whole_bytes)
        self.assertEqual(len(scoped["data"]["members"]), 100)

    def test_the_api_document_lists_the_route(self):
        doc = (HERE / "docs" / "API.md").read_text(encoding="utf-8")
        self.assertIn("/api/v3/map", doc)


if __name__ == "__main__":
    unittest.main()
