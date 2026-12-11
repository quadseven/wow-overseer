"""GET /api/v3/clips: one capped page of the saved clip shelf.

The seam is the route over the map server's public clip shelf read:
synthetic shelf payloads in, the envelope a page would draw out. No
stream, recorder or cutter behavior is here.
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
    import clipledger
    import map_server
    from apiv2._context import Context


def setUpModule():
    logging.getLogger("apiv3.clips").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.clips").disabled = False


def clip(ident, at="2026-12-01T12:00:00", **over):
    row = {
        "id": ident,
        "kind": "level",
        "character": "Alpha",
        "view_owner": "Alpha",
        "subject": "",
        "at": at,
        "url": f"/clips/clip-{ident}.mp4",
    }
    row.update(over)
    return row


def shelf(clips):
    return {"clips": clips, "missed": [], "empty": clipledger.SHELF_EMPTY}


def context(payload=None, error=None):
    def read(_ctx):
        if error is not None:
            raise error
        return payload

    return Context(read=None, server=SimpleNamespace(clip_shelf=read))


def get(query=None, payload=None, error=None):
    return apiv3.handle("/api/v3/clips", query or {}, context(payload, error))


class TheClipsPage(unittest.TestCase):
    def test_the_route_pages_newest_first_with_a_stable_cursor(self):
        self.assertIn("/api/v3/clips", apiv3.ROUTES)
        rows = [clip(3), clip(2), clip(1, at="2026-11-30T12:00:00")]
        code, first = get({"limit": ["2"]}, shelf(rows))
        self.assertEqual(code, 200)
        self.assertFalse(first["partial"])
        self.assertEqual([row["id"] for row in first["data"]["clips"]], [3, 2])
        page = first["data"]["page"]
        self.assertEqual(page["returned"], 2)
        self.assertTrue(page["more_in_window"])
        self.assertFalse(page["source_at_limit"])
        # A newer clip landing at the head moves no page already being read.
        code, second = get(
            {"limit": ["2"], "cursor": [page["next_cursor"]]},
            shelf([clip(4, at="2026-12-02T12:00:00"), *rows]),
        )
        self.assertEqual(code, 200)
        self.assertEqual([row["id"] for row in second["data"]["clips"]], [1])
        self.assertIsNone(second["data"]["page"]["next_cursor"])

    def test_bad_limit_and_cursor_are_refused_not_defaulted(self):
        for query in (
            {"limit": ["0"]},
            {"limit": ["51"]},
            {"limit": ["many"]},
            {"cursor": ["not-a-cursor"]},
            {"cursor": ["x" * 3000]},
        ):
            with self.subTest(query=query):
                code, _payload = get(query, shelf([]))
                self.assertEqual(code, 400)

    def test_the_shelf_cap_names_older_clips_unknown(self):
        rows = [clip(100 - n) for n in range(100)]
        code, got = get({"limit": ["50"]}, shelf(rows))
        self.assertEqual(code, 200)
        self.assertEqual(len(got["data"]["clips"]), 50)
        self.assertEqual(got["data"]["page"]["source_clips"], 100)
        self.assertTrue(got["data"]["page"]["source_at_limit"])
        self.assertIn("clips.older_clips", got["unknowns"])

    def test_a_folded_card_still_counts_every_clip_at_the_cap(self):
        folded = clip(
            100,
            count=100,
            earlier=[
                {"url": f"/clips/old-{n}.mp4", "at": "2026-12-01T11:00:00"}
                for n in range(99)
            ],
        )
        _code, got = get({}, shelf([folded]))
        self.assertEqual(got["data"]["page"]["source_clips"], 100)
        self.assertTrue(got["data"]["page"]["source_at_limit"])

    def test_an_unreadable_row_is_partial_and_named_not_drawn(self):
        _code, got = get({}, shelf([clip(2), {"id": "x", "url": "https://x"}]))
        self.assertTrue(got["partial"])
        self.assertEqual([row["id"] for row in got["data"]["clips"]], [2])
        self.assertIn("clips.unreadable_clips", got["unknowns"])

    def test_a_failed_shelf_is_null_never_an_empty_shelf(self):
        code, got = get({}, error=RuntimeError("private detail"))
        self.assertEqual(code, 200)
        self.assertTrue(got["partial"])
        self.assertIsNone(got["data"]["clips"])
        self.assertIsNone(got["data"]["empty"])
        self.assertNotIn("private detail", json.dumps(got))

    def test_an_empty_shelf_keeps_its_own_words(self):
        _code, got = get({}, shelf([]))
        self.assertEqual(got["data"]["clips"], [])
        self.assertEqual(got["data"]["empty"], clipledger.SHELF_EMPTY)
        self.assertFalse(got["data"]["page"]["more_in_window"])

    def test_a_full_page_stays_under_its_payload_budget(self):
        rows = [
            clip(100 - n, context="A dungeon, on a run", subject="A sword")
            for n in range(100)
        ]
        _code, got = get({"limit": ["50"]}, shelf(rows))
        whole = len(json.dumps(shelf(rows)).encode())
        page = len(json.dumps(got).encode())
        print(f"clips fixture: shelf {whole} json bytes, v3 page {page}")
        self.assertLess(page, whole)
        self.assertLess(page, 20000)


class ThePublicShelfSeam(unittest.TestCase):
    def test_the_map_server_shelf_read_is_public_and_shared(self):
        calls = []

        class Reader:
            def rows(self, sql, params=(), **_kw):
                calls.append(params)
                if "state = 'ready'" in sql:
                    return [
                        {
                            "id": 7,
                            "kind": "level",
                            "character": "Alpha",
                            "event_key": "level:7",
                            "event_at": "2026-12-01T12:00:00",
                            "state": "ready",
                            "file_name": "a.mp4",
                            "detail": "",
                        }
                    ]
                return []

        ctx = Context(read=Reader(), server=map_server)
        got = map_server.clip_shelf(ctx)
        self.assertEqual([row["id"] for row in got["clips"]], [7])
        self.assertEqual(got["clips"][0]["url"], "/clips/a.mp4")
        self.assertIn((clipledger.SHELF_LIMIT,), calls)


if __name__ == "__main__":
    unittest.main()
