"""GET /api/v3/loot: one capped page of loot stories, newest first.

The seam is the route over the map server's public loot read:
synthetic loot payloads in, the envelope a page would draw out. No
recorder or cutter behavior is here.
"""

import contextlib
import json
import pathlib
import sys
import unittest
from types import SimpleNamespace

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv3
    from apiv2._context import Context


def setUpModule():
    pass


def tearDownModule():
    pass


def story(
    at,
    entry=1000,
    name="A test sword",
    quality=4,
    guild="Bonkers",
    line="Alpha looted it",
):
    return {
        "item": {
            "entry": entry,
            "name": name,
            "quality": quality,
            "quality_name": "epic",
        },
        "guild": guild,
        "line": line,
        "at": at,
        "since": at,
    }


def loot_payload(
    stories,
    empty="No rare, epic or legendary item has been looted, handed over or equipped yet.",
):
    return {
        "stories": stories,
        "more": max(0, len(stories) - 30),
        "empty": empty,
        "basis": "basis",
    }


def context(payload=None, error=None):
    def read(_ctx):
        if error is not None:
            raise error
        return payload

    return Context(read=None, server=SimpleNamespace(loot_read=read))


def get(query=None, payload=None, error=None):
    return apiv3.handle("/api/v3/loot", query or {}, context(payload, error))


class TheLootPage(unittest.TestCase):
    def test_the_route_pages_newest_first_with_a_stable_cursor(self):
        self.assertIn("/api/v3/loot", apiv3.ROUTES)
        rows = [
            story("2026-12-01T12:00:00", entry=3, name="C sword"),
            story("2026-12-01T11:00:00", entry=2, name="B sword"),
            story("2026-12-01T10:00:00", entry=1, name="A sword"),
        ]
        code, first = get({"limit": ["2"]}, loot_payload(rows))
        self.assertEqual(code, 200)
        self.assertFalse(first["partial"])
        self.assertEqual([s["item"]["entry"] for s in first["data"]["stories"]], [3, 2])
        page = first["data"]["page"]
        self.assertEqual(page["returned"], 2)
        self.assertTrue(page["more_in_window"])
        # A newer story landing at the head moves no page already being read.
        # Newest-first order of {3, 2, 1} is [3, 2, 1]; page 1 (limit=2) takes
        # [3, 2], the cursor marks after entry 2, so page 2 takes [1].
        code, second = get(
            {"limit": ["2"], "cursor": [page["next_cursor"]]},
            loot_payload(
                [story("2026-12-02T12:00:00", entry=4, name="D sword"), *rows]
            ),
        )
        self.assertEqual(code, 200)
        self.assertEqual([s["item"]["entry"] for s in second["data"]["stories"]], [1])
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
                code, _payload = get(query, loot_payload([]))
                self.assertEqual(code, 400)

    def test_a_failed_read_is_partial_never_an_empty_shelf(self):
        code, got = get({}, error=RuntimeError("private detail"))
        self.assertEqual(code, 200)
        self.assertTrue(got["partial"])
        self.assertIsNone(got["data"]["stories"])
        self.assertIsNone(got["data"]["empty"])
        self.assertNotIn("private detail", json.dumps(got))

    def test_an_empty_loot_read_keeps_its_own_words(self):
        _code, got = get({}, loot_payload([]))
        self.assertEqual(got["data"]["stories"], [])
        self.assertEqual(
            got["data"]["empty"],
            "No rare, epic or legendary item has been looted, handed over or equipped yet.",
        )
        self.assertFalse(got["data"]["page"]["more_in_window"])

    def test_cursor_filters_to_stories_older_than_the_mark(self):
        rows = [
            story("2026-12-01T12:00:00", entry=3),
            story("2026-12-01T11:00:00", entry=2),
            story("2026-12-01T10:00:00", entry=1),
        ]
        code, first = get({"limit": ["1"]}, loot_payload(rows))
        self.assertEqual(code, 200)
        self.assertEqual([s["item"]["entry"] for s in first["data"]["stories"]], [3])
        cursor = first["data"]["page"]["next_cursor"]
        code, second = get({"limit": ["2"], "cursor": [cursor]}, loot_payload(rows))
        self.assertEqual(code, 200)
        self.assertEqual(
            [s["item"]["entry"] for s in second["data"]["stories"]], [2, 1]
        )

    def test_a_missing_or_wrong_shaped_empty_is_named_partial(self):
        for payload in ({"stories": []}, {"stories": [], "empty": 7}):
            with self.subTest(payload=payload):
                _code, got = get({}, payload)
                self.assertIsNone(got["data"]["empty"])
                self.assertIn("empty", got["unknowns"])
                self.assertTrue(got["partial"])

    def test_callers_inside_the_window_share_one_loot_read_and_its_clock(self):
        calls = []

        def read(_ctx):
            calls.append(1)
            return loot_payload(
                [
                    story("2026-12-01T12:00:00", entry=2),
                    story("2026-12-01T11:00:00", entry=1),
                ]
            )

        shared = __import__("readcache").ReadCache(
            5.0, open_reader=lambda: contextlib.nullcontext(None)
        )
        ctx = Context(read=None, server=SimpleNamespace(loot_read=read), shared=shared)
        one = apiv3.handle("/api/v3/loot", {"limit": ["1"]}, ctx)[1]
        two = apiv3.handle("/api/v3/loot", {"limit": ["2"]}, ctx)[1]
        self.assertEqual(len(calls), 1)
        self.assertEqual(one["generated_at"], two["generated_at"])
        again = apiv3.handle("/api/v3/loot", {"limit": ["1"]}, ctx)[1]
        self.assertEqual(json.dumps(one), json.dumps(again))

    def test_non_ascii_huge_and_repeated_parameters_are_400(self):
        for query in (
            {"limit": ["\u00b2"]},
            {"limit": ["\u0665"]},
            {"limit": ["9" * 5000]},
            {"limit": ["+5"]},
            {"limit": ["1", "50"]},
            {"cursor": ["x", "y"]},
        ):
            with self.subTest(query=query):
                code, _payload = get(
                    query, loot_payload([story("2026-12-01T12:00:00", entry=1)])
                )
                self.assertEqual(code, 400)


if __name__ == "__main__":
    unittest.main()
