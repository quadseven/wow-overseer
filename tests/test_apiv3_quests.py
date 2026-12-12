"""GET /api/v3/quests: broken work first, one bounded page at a time.

The v2 quest read is the source seam. Synthetic v2 payloads and a fake
ledger reader go in; the envelope a page would draw comes out.
"""

import json
import logging
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    from apiv3 import quests as api


def setUpModule():
    logging.getLogger("apiv3.quests").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.quests").disabled = False


def quest(i, status="not_reached", attempts=0, **over):
    row = {
        "id": i,
        "title": f"Quest {i}",
        "level": 20,
        "min_level": 18,
        "zone": 10,
        "zone_name": "Test Zone",
        "faction": "both",
        "status": status,
        "attempts": attempts,
    }
    row.update(over)
    return row


def payload(rows):
    return {
        "quests": rows,
        "totals": {"quests": len(rows), "broken": 2},
        "by_faction": {},
        "shown": len(rows),
    }


class FakeRead:
    def __init__(self, rows=(), error=None):
        self._rows, self.error, self.calls = list(rows), error, []

    def rows(self, sql, args, what=None):
        self.calls.append((sql, args, what))
        if self.error:
            raise self.error
        return self._rows


def call(query=None, rows=None, reasons=(), error=None, source=None):
    rows = rows if rows is not None else []
    ctx = SimpleNamespace(read=FakeRead(reasons, error))
    answer = source or (lambda q, c: (200, payload(rows)))
    with mock.patch.object(api.quests_read, "quests", answer):
        return (*api.quests(query or {}, ctx), ctx)


class BrokenFirst(unittest.TestCase):
    def test_broken_rank_first_with_the_recorded_reason_and_attempts(self):
        rows = [
            quest(1, "completed", 9),
            quest(2, "broken", 2),
            quest(3, "taken", 4),
            quest(4, "broken", 5),
        ]
        reasons = [
            {"quest": 2, "reason": "a named world row is missing"},
            {"quest": 4, "reason": "the quest failed in the log"},
        ]
        code, out, ctx = call(rows=rows, reasons=reasons)
        self.assertEqual(code, 200)
        got = out["data"]["quests"]
        self.assertEqual([r["id"] for r in got], [4, 2, 3, 1])
        self.assertEqual(got[0]["verdict"], {"tone": "bad", "label": "Broken"})
        self.assertEqual(got[0]["attempts"], 5)
        self.assertEqual(
            got[0]["reason"],
            "The quest log reported a failure. The cause was not recorded.",
        )
        self.assertEqual(got[1]["reason"], "a named world row is missing")
        self.assertIsNone(got[2]["reason"])
        # One extra read, for the broken rows on this page only.
        self.assertEqual(len(ctx.read.calls), 1)
        self.assertEqual(ctx.read.calls[0][1], (4, 2, "broken"))

    def test_an_unrecognised_state_is_unknown_never_healthy(self):
        _code, out, _ctx = call(rows=[quest(1, "completed", 1), quest(2, "odd")])
        got = out["data"]["quests"][0]
        self.assertEqual(got["id"], 2)
        self.assertIsNone(got["status"])
        self.assertEqual(got["verdict"]["tone"], "unknown")
        self.assertIn("quests.state", out["unknowns"])
        self.assertTrue(out["partial"])

    def test_a_broken_row_without_a_reason_says_so(self):
        _code, out, _ctx = call(rows=[quest(2, "broken", 1)])
        self.assertIsNone(out["data"]["quests"][0]["reason"])
        self.assertIn("quests.reason", out["unknowns"])


class FiltersAndPaging(unittest.TestCase):
    def test_bad_filters_limits_and_cursors_are_refused(self):
        bad = [
            {"faction": ["x"]},
            {"status": ["healthy"]},
            {"zone": ["0"]},
            {"zone": ["1x"]},
            {"level_min": ["61"]},
            {"level_min": ["30"], "level_max": ["20"]},
            {"limit": ["0"]},
            {"limit": ["51"]},
            {"limit": ["-1"]},
            {"cursor": ["not-a-cursor"]},
            {"cursor": ["x" * 3000]},
        ]
        for query in bad:
            with self.subTest(query=query):
                self.assertEqual(call(query)[0], 400)

    def test_an_empty_limit_is_absent_like_an_empty_filter(self):
        code, out, _ctx = call({"limit": [""], "zone": [""]})
        self.assertEqual(code, 200)
        self.assertEqual(out["data"]["page"]["limit"], 30)

    def test_filters_reach_the_v2_read_once(self):
        seen = []

        def source(query, _ctx):
            seen.append(query)
            return 200, payload([])

        code, out, _ctx = call(
            {
                "faction": ["horde"],
                "zone": ["10"],
                "level_min": ["10"],
                "level_max": ["30"],
                "status": ["broken"],
            },
            source=source,
        )
        self.assertEqual(code, 200)
        self.assertEqual(
            seen,
            [
                {
                    "faction": ["horde"],
                    "zone": ["10"],
                    "level_min": ["10"],
                    "level_max": ["30"],
                    "status": ["broken"],
                }
            ],
        )
        self.assertEqual(out["data"]["filters"]["status"], "broken")

    def test_paging_repeats_and_skips_nothing_and_binds_filters(self):
        rows = [quest(i, "broken" if i % 3 else "taken", i % 4) for i in range(1, 14)]
        reasons = [{"quest": i, "reason": "recorded"} for i in range(1, 14)]
        seen, cursor = [], None
        for _ in range(10):
            query = {"limit": ["4"]}
            if cursor:
                query["cursor"] = [cursor]
            _code, out, _ctx = call(query, rows=rows, reasons=reasons)
            seen += [r["id"] for r in out["data"]["quests"]]
            cursor = out["data"]["page"]["next_cursor"]
            if not cursor:
                break
        self.assertEqual(sorted(seen), list(range(1, 14)))
        self.assertEqual(len(seen), len(set(seen)))
        _c, first, _x = call({"limit": ["4"]}, rows=rows, reasons=reasons)
        other = {
            "limit": ["4"],
            "status": ["broken"],
            "cursor": [first["data"]["page"]["next_cursor"]],
        }
        self.assertEqual(call(other, rows=rows, reasons=reasons)[0], 400)


class HonestSources(unittest.TestCase):
    def test_a_failed_quest_read_is_partial_with_null_quests(self):
        def source(_q, _c):
            raise RuntimeError("secret words")

        code, out, _ctx = call(source=source)
        self.assertEqual(code, 200)
        self.assertTrue(out["partial"])
        self.assertIsNone(out["data"]["quests"])
        self.assertEqual(out["sources"]["quests"]["state"], "failed")
        self.assertNotIn("secret words", json.dumps(out))

    def test_a_failed_reason_read_keeps_the_page_and_nulls_reasons(self):
        _code, out, _ctx = call(
            rows=[quest(2, "broken", 1)], error=RuntimeError("down")
        )
        self.assertTrue(out["partial"])
        self.assertEqual(out["sources"]["reasons"]["state"], "failed")
        self.assertIsNone(out["data"]["quests"][0]["reason"])

    def test_the_bounded_page_is_smaller_than_the_whole_v2_list(self):
        # Measured 2026-12-11 on this fixture: v2 71,834 bytes for 500
        # rows, v3 6,754 bytes for the 30-row page (recorded in the PR).
        rows = [
            quest(i, "broken" if i < 6 else "not_reached", 1) for i in range(1, 501)
        ]
        _code, out, _ctx = call(
            rows=rows, reasons=[{"quest": i, "reason": "recorded"} for i in range(1, 6)]
        )
        v2 = len(json.dumps(payload(rows), separators=(",", ":")).encode())
        v3 = len(json.dumps(out, separators=(",", ":")).encode())
        self.assertEqual(len(out["data"]["quests"]), 30)
        self.assertLess(v3, v2 // 4)

    def test_detail_is_lazy_and_carries_attempt_evidence(self):
        detail = {
            "quest": quest(7, "broken", 1),
            "attempts": [
                {"character": "Tester", "state": "broken", "reason": "recorded"}
            ],
        }
        ctx = SimpleNamespace(read=FakeRead())
        with mock.patch.object(
            api.quests_read, "quest", return_value=(200, detail)
        ) as read:
            code, out = api.quest({"id": ["7"]}, ctx)
        self.assertEqual(code, 200)
        read.assert_called_once()
        self.assertEqual(out["data"]["attempts"][0]["reason"], "recorded")
        self.assertEqual(out["data"]["quest"]["verdict"]["label"], "Broken")

    def test_a_bad_detail_id_and_a_missing_quest_are_not_invented(self):
        ctx = SimpleNamespace(read=FakeRead())
        self.assertEqual(api.quest({"id": ["x"]}, ctx)[0], 400)
        with mock.patch.object(
            api.quests_read, "quest", return_value=(404, {"error": "no quest"})
        ):
            self.assertEqual(api.quest({"id": ["7"]}, ctx)[0], 404)


class MovedBranches(unittest.TestCase):
    """Characterization for the helper extraction: same public answers."""

    def test_unreadable_duplicate_and_missing_totals_stay_named(self):
        rows = [quest(1, "completed", 1), quest(1, "broken", 2), {"id": "x"}]

        def source(_q, _c):
            return 200, {"quests": rows, "totals": "unmeasured"}

        code, out, _ctx = call(
            source=source, reasons=[{"quest": 1, "reason": "recorded"}]
        )
        self.assertEqual(code, 200)
        self.assertEqual([r["status"] for r in out["data"]["quests"]], ["broken"])
        self.assertIsNone(out["data"]["totals"])
        self.assertEqual(out["sources"]["quests"]["state"], "partial")
        self.assertEqual(out["unknowns"], ["quests.unreadable_rows", "totals"])

    def test_a_non_200_list_read_is_a_failed_source(self):
        code, out, _ctx = call(source=lambda _q, _c: (503, {}))
        self.assertEqual(code, 200)
        self.assertIsNone(out["data"]["quests"])
        self.assertEqual(out["sources"]["quests"]["state"], "failed")

    def _detail(self, answer):
        ctx = SimpleNamespace(read=FakeRead())
        with mock.patch.object(api.quests_read, "quest", answer):
            return api.quest({"id": ["7"]}, ctx)

    def test_detail_unknown_ticket_and_junk_attempts(self):
        detail = {
            "quest": quest(7, "odd", 1, ticket=42),
            "attempts": ["junk", {"state": "taken", "reason": ""}],
        }
        code, out = self._detail(lambda _q, _c: (200, detail))
        self.assertEqual(code, 200)
        self.assertEqual(out["data"]["quest"]["ticket"], 42)
        self.assertEqual(len(out["data"]["attempts"]), 1)
        self.assertEqual(out["unknowns"], ["quests.state"])
        self.assertEqual(out["sources"]["quests"]["state"], "partial")

    def test_detail_broken_without_reason_and_failed_read(self):
        detail = {
            "quest": quest(7, "broken", 1),
            "attempts": [{"state": "broken", "reason": "  "}],
        }
        _code, out = self._detail(lambda _q, _c: (200, detail))
        self.assertIsNone(out["data"]["quest"]["reason"])
        self.assertEqual(out["unknowns"], ["quests.reason"])

        def down(_q, _c):
            raise RuntimeError("down")

        code, out = self._detail(down)
        self.assertEqual(code, 200)
        self.assertEqual(out["data"], {"quest": None, "attempts": None})
        self.assertEqual(out["unknowns"], ["attempts", "quest"])
        self.assertEqual(out["sources"]["quests"]["state"], "failed")


if __name__ == "__main__":
    unittest.main()
