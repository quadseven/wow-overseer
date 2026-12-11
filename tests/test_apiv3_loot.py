"""GET /api/v3/loot: one capped page of loot stories, identity recorded.

The seam is the route over the map server's public loot read, and the
story builder under it: synthetic event rows in, the envelope a page
would draw out. No loot or council behavior is here.
"""

import json
import logging
import pathlib
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv3
    import lootstory
    import map_server
    from apiv2._context import Context

T0 = datetime(2026, 12, 1, 12, 0, 0)
ZONES = {12: "Elwynn Forest"}


def setUpModule():
    logging.getLogger("apiv3.loot").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.loot").disabled = False


def row(ident, minutes, **over):
    held = {
        "id": ident,
        "character_name": "Alpha",
        "kind": "item_loot",
        "subject_id": 647,
        "subject_name": "Destiny",
        "subject_quality": 4,
        "map": 0,
        "zone": 12,
        "item_guid": 9000 + ident,
        "counterpart": "",
        "via": "loot",
        "source": "",
        "first_seen": T0 + timedelta(minutes=minutes),
        "last_seen": T0 + timedelta(minutes=minutes),
        "guild": "Cave",
    }
    held.update(over)
    return held


def payload(rows, **over):
    held = lootstory.build_loot(rows, ZONES, limit=None)
    held.update(
        {
            "council": [],
            "source_rows": len(rows),
            "source_row_limit": 2000,
            "source_at_limit": False,
            "council_at_limit": False,
        }
    )
    held.update(over)
    return held


def context(held=None, error=None):
    def read(limit=None):
        if error is not None:
            raise error
        assert limit is None, "the v3 page pages the whole window itself"
        return held

    return Context(read=None, server=SimpleNamespace(loot_read=read))


def get(query=None, held=None, error=None):
    return apiv3.handle("/api/v3/loot", query or {}, context(held, error))


class TheLootPage(unittest.TestCase):
    def test_identity_is_recorded_never_a_hash_of_the_sentence(self):
        rows = [
            row(1, 0),
            row(2, 5, kind="item_equip", via=""),
            row(3, 10, item_guid=0, character_name="Beta"),
        ]
        stories = lootstory.build_loot(rows, ZONES, limit=None)["stories"]
        by_kind = {story["id_kind"]: story for story in stories}
        self.assertEqual(by_kind["item_guid"]["id"], "item:9001")
        self.assertEqual(by_kind["anchor_event"]["id"], "event:3")

    def test_the_route_pages_newest_first_with_a_stable_cursor(self):
        self.assertIn("/api/v3/loot", apiv3.ROUTES)
        rows = [row(n, n) for n in (1, 2, 3)]
        code, first = get({"limit": ["2"]}, payload(rows))
        self.assertEqual(code, 200)
        self.assertFalse(first["partial"])
        self.assertEqual(
            [s["id"] for s in first["data"]["stories"]],
            ["item:9003", "item:9002"],
        )
        self.assertNotIn("council", first["data"])
        page = first["data"]["page"]
        self.assertTrue(page["more_in_window"])
        code, second = get(
            {"limit": ["2"], "cursor": [page["next_cursor"]]},
            payload([*rows, row(4, 40)]),
        )
        self.assertEqual(code, 200)
        self.assertEqual([s["id"] for s in second["data"]["stories"]], ["item:9001"])
        self.assertIsNone(second["data"]["page"]["next_cursor"])

    def test_stories_that_share_a_time_page_without_repeat_or_skip(self):
        rows = [row(n, 0) for n in (1, 2, 3)]
        seen, cursor = [], None
        for _ in range(3):
            query = {"limit": ["1"]}
            if cursor:
                query["cursor"] = [cursor]
            _code, answer = get(query, payload(rows))
            seen += [s["id"] for s in answer["data"]["stories"]]
            cursor = answer["data"]["page"]["next_cursor"]
        self.assertEqual(sorted(seen), ["item:9001", "item:9002", "item:9003"])
        self.assertIsNone(cursor)

    def test_bad_limit_and_cursor_are_refused_not_defaulted(self):
        for query in (
            {"limit": ["0"]},
            {"limit": ["51"]},
            {"limit": ["many"]},
            {"cursor": ["not-a-cursor"]},
        ):
            code, _answer = get(query, payload([row(1, 0)]))
            self.assertEqual(code, 400, query)

    def test_a_source_at_its_cap_names_older_stories_unknown(self):
        held = payload(
            [row(1, 0)],
            source_rows=2000,
            source_at_limit=True,
            council_at_limit=True,
        )
        _code, answer = get(held=held)
        self.assertIn("stories.older_stories", answer["unknowns"])
        self.assertIn("stories.council_reasons", answer["unknowns"])
        self.assertTrue(answer["data"]["page"]["source_at_limit"])

    def test_a_failed_source_is_null_stories_never_an_empty_fortnight(self):
        code, answer = get(error=OSError("private words"))
        self.assertEqual(code, 200)
        self.assertTrue(answer["partial"])
        self.assertIsNone(answer["data"]["stories"])
        self.assertIsNone(answer["data"]["page"]["source_rows"])
        self.assertNotIn("private words", json.dumps(answer))

    def test_an_unreadable_story_is_partial_and_named(self):
        held = payload([row(1, 0)])
        held["stories"] = [*held["stories"], {"id": None}]
        _code, answer = get(held=held)
        self.assertTrue(answer["partial"])
        self.assertIn("stories.unreadable_stories", answer["unknowns"])

    def test_a_measured_empty_window_is_not_a_failure(self):
        _code, answer = get(held=payload([]))
        self.assertFalse(answer["partial"])
        self.assertEqual(answer["data"]["stories"], [])
        self.assertFalse(answer["data"]["page"]["more_in_window"])

    def test_the_existing_route_shares_the_public_read(self):
        self.assertTrue(callable(map_server.loot_read))
        source = (HERE / "map_server.py").read_text(encoding="utf-8")
        self.assertIn("return 200, loot_read()", source)

    def test_a_page_is_measured_against_the_whole_window(self):
        rows = [row(n, n) for n in range(1, 151)]
        held = payload(rows)
        _code, answer = get(held=held)
        whole = len(json.dumps(held, default=str).encode())
        page = len(json.dumps(answer).encode())
        print(f"loot fixture: 150 stories {whole} json bytes, v3 page {page}")
        self.assertLess(page, whole)
        self.assertEqual(len(answer["data"]["stories"]), 30)

    def test_the_api_document_lists_the_route(self):
        doc = (HERE / "docs" / "API.md").read_text(encoding="utf-8")
        self.assertIn("/api/v3/loot", doc)


if __name__ == "__main__":
    unittest.main()
