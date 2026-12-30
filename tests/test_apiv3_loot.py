"""GET /api/v3/loot: one capped, cursor-paged page of notable loot stories.

The seam is the route over map_server's public loot_read: synthetic loot
payloads in, the envelope a page draws out. Both /api/loot and /api/v3/loot
share map_server.loot_read so no query or sentence is copied.
"""

import logging
import pathlib
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv3
    import lootstory
    import map_server
    from apiv2._context import Context


def setUpModule():
    logging.getLogger("apiv3.loot").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.loot").disabled = False


def story_row(
    ident,
    at="2026-12-01T12:00:00",
    *,
    id_kind="item_guid",
    name="Destiny",
    entry=647,
    quality=4,
    guild="Cave",
    **over,
):
    row = {
        "id": ident,
        "id_kind": id_kind,
        "item": {
            "entry": entry,
            "name": name,
            "quality": quality,
            "quality_name": "epic",
            "icon": "inv_sword_04",
        },
        "guild": guild,
        "line": f"Avenah looted {name} in Elwynn Forest.",
        "at": at,
        "since": at,
    }
    row.update(over)
    return row


def loot_payload(stories, *, source_rows=None, source_limit=None):
    limit = map_server.LOOT_EVENT_LIMIT if source_limit is None else source_limit
    rows = len(stories) if source_rows is None else source_rows
    return {
        "stories": stories,
        "more": 0,
        "empty": lootstory.EMPTY,
        "basis": lootstory.BASIS,
        "source_rows": rows,
        "source_limit": limit,
    }


def context(payload=None, error=None):
    def read(_ctx, **_kwargs):
        if error is not None:
            raise error
        return payload

    return Context(read=None, server=SimpleNamespace(loot_read=read))


def get(query=None, payload=None, error=None):
    return apiv3.handle("/api/v3/loot", query or {}, context(payload, error))


class TheLootPage(unittest.TestCase):
    def test_route_pages_newest_first_with_stable_cursor_and_no_council_board(self):
        self.assertIn("/api/v3/loot", apiv3.ROUTES)
        rows = [
            story_row(9003, at="2026-12-03T12:00:00"),
            story_row(9002, at="2026-12-02T12:00:00"),
            story_row(42, at="2026-12-01T12:00:00", id_kind="event"),
        ]
        code, first = get({"limit": ["2"]}, loot_payload(rows))
        self.assertEqual(code, 200)
        self.assertFalse(first["partial"])
        self.assertNotIn("council", first["data"])
        self.assertEqual(
            [(s["id_kind"], s["id"]) for s in first["data"]["stories"]],
            [("item_guid", 9003), ("item_guid", 9002)],
        )
        page = first["data"]["page"]
        self.assertEqual(page["returned"], 2)
        self.assertTrue(page["more_in_window"])
        self.assertFalse(page["source_at_limit"])

        # A newer story landing at the head moves no page already being read.
        newer = [story_row(9004, at="2026-12-04T12:00:00"), *rows]
        code, second = get(
            {"limit": ["2"], "cursor": [page["next_cursor"]]},
            loot_payload(newer),
        )
        self.assertEqual(code, 200)
        self.assertEqual(
            [(s["id_kind"], s["id"]) for s in second["data"]["stories"]],
            [("event", 42)],
        )
        self.assertFalse(second["data"]["page"]["more_in_window"])
        self.assertIsNone(second["data"]["page"]["next_cursor"])

    def test_bad_limit_and_cursor_are_refused_not_defaulted(self):
        for query in (
            {"limit": ["0"]},
            {"limit": ["51"]},
            {"limit": ["many"]},
            {"limit": ["10", "20"]},
            {"cursor": ["not-a-cursor"]},
            {"cursor": ["x" * 600]},
            {"cursor": ["a", "b"]},
        ):
            with self.subTest(query=query):
                code, _payload = get(query, loot_payload([]))
                self.assertEqual(code, 400)

    def test_source_row_cap_names_older_stories_unknown(self):
        rows = [
            story_row(10000 + n, at=f"2026-12-01T12:{n // 60:02d}:{n % 60:02d}")
            for n in range(60)
        ]
        code, got = get(
            {"limit": ["50"]},
            loot_payload(rows, source_rows=map_server.LOOT_EVENT_LIMIT),
        )
        self.assertEqual(code, 200)
        self.assertFalse(got["partial"])
        self.assertEqual(len(got["data"]["stories"]), 50)
        self.assertEqual(
            got["data"]["page"]["source_rows"], map_server.LOOT_EVENT_LIMIT
        )
        self.assertTrue(got["data"]["page"]["source_at_limit"])
        self.assertIn("stories.older_stories", got["unknowns"])

    def test_story_without_recorded_identity_is_rejected_not_hashed(self):
        rows = [
            story_row(9001, at="2026-12-02T12:00:00"),
            story_row(None, at="2026-12-01T12:00:00", id_kind=None),
        ]
        code, got = get({}, loot_payload(rows))
        self.assertEqual(code, 200)
        self.assertTrue(got["partial"])
        self.assertEqual([s["id"] for s in got["data"]["stories"]], [9001])
        self.assertIn("stories.unreadable_stories", got["unknowns"])

    def test_failed_source_returns_null_stories_and_named_unknowns(self):
        code, got = get({}, error=RuntimeError("secret db host unreachable"))
        self.assertEqual(code, 200)
        self.assertTrue(got["partial"])
        self.assertEqual(got["sources"]["loot"]["state"], "failed")
        self.assertIsNone(got["data"]["stories"])
        self.assertIsNone(got["data"]["empty"])
        self.assertIsNone(got["data"]["basis"])
        self.assertEqual(got["unknowns"], ["basis", "empty", "stories"])
        self.assertNotIn("secret db host", str(got))

    def test_existing_loot_route_and_v3_share_one_public_loot_read(self):
        t0 = datetime(2026, 12, 1, 12, 0, 0)
        fetched = {
            "rows": [
                {
                    "id": 77,
                    "character_name": "Avenah",
                    "kind": "item_loot",
                    "subject_id": 647,
                    "subject_name": "Destiny",
                    "subject_quality": 4,
                    "map": 0,
                    "zone": 12,
                    "item_guid": 9001,
                    "counterpart": "",
                    "via": "loot",
                    "source": "Defias Pillager",
                    "first_seen": t0,
                    "last_seen": t0 + timedelta(minutes=1),
                    "guild": "Cave",
                }
            ],
            "items": {},
            "icons": {},
            "book": None,
            "council_rows": [],
            "clips": {},
        }
        sent = {}

        class _Sender:
            def _send(self, code, _ctype, body):
                sent["code"] = code
                sent["body"] = body

        with mock.patch.object(
            map_server, "_fetch_loot", return_value=fetched
        ) as fetch:
            map_server.Handler.GET_ROUTES["/api/loot"](_Sender(), {})
            ctx = Context(read=None, server=map_server)
            v3_code, v3 = apiv3.handle("/api/v3/loot", {}, ctx)
        import json

        v1_code = sent["code"]
        v1 = json.loads(sent["body"])
        self.assertEqual(v1_code, 200)
        self.assertEqual(v3_code, 200)
        self.assertEqual(fetch.call_count, 2)
        self.assertIn("council", v1)
        self.assertNotIn("council", v3["data"])
        self.assertEqual(v1["stories"][0]["line"], v3["data"]["stories"][0]["line"])
        self.assertEqual(v1["stories"][0]["id"], v3["data"]["stories"][0]["id"])
        self.assertEqual(v1["stories"][0]["id_kind"], "item_guid")


if __name__ == "__main__":
    unittest.main()
