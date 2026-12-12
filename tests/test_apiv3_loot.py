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
        self.assertEqual(
            {(story["id"], story["id_kind"]) for story in stories},
            {
                ("item:9001", "item_guid"),
                ("item:9002", "item_guid"),
                ("event:3", "anchor_event"),
            },
        )
        # A later step grows the sentence; the recorded identity stands.
        grown = lootstory.build_loot(
            [*rows, row(4, 20, kind="item_equip", via="", item_guid=9001)],
            ZONES,
            limit=None,
        )["stories"]
        before = next(s for s in stories if s["id"] == "item:9001")
        after = next(s for s in grown if s["id"] == "item:9001")
        self.assertNotEqual(before["line"], after["line"])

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
        # The module mutes this logger for the other tests; here the
        # failure must reach the log, and its words must stay out of the body.
        logger = logging.getLogger("apiv3.loot")
        logger.disabled = False
        try:
            with self.assertLogs("apiv3.loot", level="ERROR") as logged:
                code, answer = get(error=OSError("private words"))
        finally:
            logger.disabled = True
        self.assertIn("private words", "\n".join(logged.output))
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

    def test_limit_is_only_a_short_ascii_digit_string_in_range(self):
        # A superscript two passes str.isdigit and raises in int(); a
        # 5000 digit string raises the conversion limit. Both are a
        # caller's bad input, so 400, never a raise the server draws 503.
        for raw in ("²", "٥", "9" * 5000, "", " 5", "+5", "5.0", "-1"):
            code, _answer = get({"limit": [raw]}, payload([row(1, 0)]))
            self.assertEqual(code, 400, raw[:20])
        for raw in ("", "x" * 600, "²²", "e30"):
            code, _answer = get({"cursor": [raw]}, payload([row(1, 0)]))
            self.assertEqual(code, 400, raw[:20])

    def test_a_repeated_parameter_is_refused_not_silently_first(self):
        _code, first = get({"limit": ["1"]}, payload([row(1, 0), row(2, 5)]))
        cursor = first["data"]["page"]["next_cursor"]
        for query in (
            {"limit": ["1", "2"]},
            {"limit": ["1", "1"]},
            {"cursor": [cursor, cursor]},
        ):
            code, _answer = get(query, payload([row(1, 0)]))
            self.assertEqual(code, 400, query)

    def test_a_story_missing_any_carried_field_is_one_unreadable_story(self):
        for field in ("id", "id_kind", "item", "guild", "line", "at", "since"):
            with self.subTest(field=field):
                held = payload([row(1, 0), row(2, 5)])
                del held["stories"][0][field]
                code, answer = get(held=held)
                self.assertEqual(code, 200)
                self.assertTrue(answer["partial"])
                self.assertIn("stories.unreadable_stories", answer["unknowns"])
                self.assertEqual(len(answer["data"]["stories"]), 1)

    def test_null_empty_or_basis_is_named_and_partial(self):
        for field, bad in (("empty", 7), ("basis", ["words"]), ("empty", None)):
            with self.subTest(field=field, bad=bad):
                code, answer = get(held=payload([row(1, 0)], **{field: bad}))
                self.assertEqual(code, 200)
                self.assertIsNone(answer["data"][field])
                self.assertIn(field, answer["unknowns"])
                self.assertTrue(answer["partial"])
                self.assertEqual(answer["sources"]["loot"]["state"], "partial")

    def test_negative_caps_are_a_failed_source_not_a_measurement(self):
        for over in ({"source_rows": -1}, {"source_row_limit": -2000}):
            with self.subTest(over=over):
                code, answer = get(held=payload([row(1, 0)], **over))
                self.assertEqual(code, 200)
                self.assertTrue(answer["partial"])
                self.assertIsNone(answer["data"]["stories"])
                self.assertEqual(answer["sources"]["loot"]["state"], "failed")

    def test_at_cap_is_a_measured_window_named_unknown_not_partial(self):
        # Pinned decision: the cap is the window the read measured, not
        # a failure. Older stories are named unknown, the source stays
        # ok and partial stays false, as the clips read answers its cap.
        held = payload([row(1, 0)], source_rows=2000, source_at_limit=True)
        _code, answer = get(held=held)
        self.assertIn("stories.older_stories", answer["unknowns"])
        self.assertFalse(answer["partial"])
        self.assertEqual(answer["sources"]["loot"]["state"], "ok")

    def test_a_story_that_gains_a_step_between_pages_waits_for_a_refresh(self):
        # Pinned decision: the cursor places a story by its latest
        # step, so an unseen story that gains a step between pages
        # moves ahead of the cursor and is skipped for that paging
        # session, never drawn twice. A fresh first page leads with it.
        rows = [row(n, n) for n in (1, 2, 3)]
        _code, first = get({"limit": ["1"]}, payload(rows))
        self.assertEqual([s["id"] for s in first["data"]["stories"]], ["item:9003"])
        moved = [*rows, row(4, 40, kind="item_equip", via="", item_guid=9001)]
        cursor = first["data"]["page"]["next_cursor"]
        _code, second = get({"limit": ["2"], "cursor": [cursor]}, payload(moved))
        self.assertEqual([s["id"] for s in second["data"]["stories"]], ["item:9002"])
        _code, fresh = get({"limit": ["1"]}, payload(moved))
        self.assertEqual([s["id"] for s in fresh["data"]["stories"]], ["item:9001"])

    def test_only_the_named_item_and_clip_fields_ride_the_answer(self):
        held = payload([row(1, 0)])
        held["stories"][0]["item"]["unnamed"] = "raw"
        held["stories"][0]["clip"] = {
            "url": "/clips/one.mp4",
            "kind": "loot",
            "view_note": "another view",
            "unnamed": "raw",
        }
        _code, answer = get(held=held)
        story = answer["data"]["stories"][0]
        self.assertEqual(
            set(story["item"]),
            {
                "entry",
                "name",
                "quality",
                "quality_name",
                "ilvl",
                "icon",
                "wowhead",
                "tooltip",
            },
        )
        self.assertEqual(set(story["clip"]), {"url", "kind", "view_note"})

    def test_a_bad_named_item_or_clip_field_is_one_unreadable_story(self):
        bad_items = (
            {"quality": "epic"},
            {"ilvl": "high"},
            {"icon": 7},
            {"wowhead": None},
            {"tooltip": "words"},
            {"tooltip": {"lines": {1, 2}}},
            {"entry": 0},
        )
        for bad in bad_items:
            with self.subTest(bad=bad):
                held = payload([row(1, 0)])
                held["stories"][0]["item"].update(bad)
                _code, answer = get(held=held)
                self.assertTrue(answer["partial"])
                self.assertEqual(answer["data"]["stories"], [])
        for clip in ({"url": 7, "kind": "loot"}, {"url": "/x"}, {"kind": "loot"}):
            with self.subTest(clip=clip):
                held = payload([row(1, 0)])
                held["stories"][0]["clip"] = clip
                _code, answer = get(held=held)
                self.assertTrue(answer["partial"])
                self.assertEqual(answer["data"]["stories"], [])
        held = payload([row(1, 0)])
        del held["stories"][0]["item"]["quality_name"]
        _code, answer = get(held=held)
        self.assertTrue(answer["partial"])
        self.assertEqual(answer["data"]["stories"], [])

    def test_the_api_document_lists_the_route(self):
        doc = (HERE / "docs" / "API.md").read_text(encoding="utf-8")
        self.assertIn("/api/v3/loot", doc)


if __name__ == "__main__":
    unittest.main()
