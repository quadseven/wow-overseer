"""GET /api/v3/runs and /api/v3/runs/{id}: runs in one read each.

Synthetic run rows go through guildrun's own reads over a fake reader, so
the statements, bounds and boss kill matching are judged at the route seam.
"""

import datetime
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
    import guildrun
    from apiv2._context import Context
    from apiv3 import runs as runs_api

NOW = 1_700_000_000


def stamp(at):
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def run_row(run_id=1, state="inside", **over):
    row = {
        "id": run_id,
        "guild": "Alphaguild",
        "band": "55-60",
        "composition": "1-1-3",
        "keyword": "deadmines",
        "tank": "Alpha",
        "members": (
            "Alpha:tank:warrior:60,Alphab:healer:priest:60,"
            "Alphac:damage:mage:60,Alphad:damage:rogue:60,"
            "Alphae:damage:hunter:60"
        ),
        "state": state,
        "outcome": "cleared" if state == "ended" else "",
        "why": "",
        "deaths": 1,
        "seconds_inside": 3600,
        "bosses_done": 2,
        "bosses_total": 7,
        "loot_items": 3,
        "loot_notable": 0,
        "ilvl_gained": 0,
        "levels_gained": 0,
        "prior_runs": 0,
        "prior_rate": None,
        "created_at": stamp(NOW - 3600),
        "ended_at": stamp(NOW - 600) if state == "ended" else None,
        "created_unix": NOW - 3600,
        "ended_unix": NOW - 600 if state == "ended" else None,
    }
    row.update(over)
    return row


def kill(member_name="Alpha", entry=644, at=NOW - 300, map_id=36):
    return {
        "member": member_name,
        "entry": entry,
        "name": "Boss %d" % entry,
        "map": map_id,
        "at": stamp(at),
    }


class FakeReader:
    """Run reads by statement shape, honoring the bounds they bind."""

    def __init__(
        self, active=(), ended=(), kills=(), runs_gone=False, kills_gone=False
    ):
        self.active = list(active)
        self.ended = sorted(ended, key=lambda r: -r["id"])
        self.kills = list(kills)
        self.runs_gone = runs_gone
        self.kills_gone = kills_gone
        self.asked = []
        self._unavailable = []

    def unavailable(self):
        return self._unavailable

    def rows(self, sql, params=None, fallback="", what=""):
        self.asked.append((sql, params))
        if "boss_kill" in sql:
            if self.kills_gone:
                self._unavailable.append(what)
                return []
            return [dict(r) for r in self.kills]
        if self.runs_gone:
            self._unavailable.append(what)
            return []
        if "id IN" in sql:
            wanted = set(params[:-1])
            return [dict(r) for r in self.active + self.ended if r["id"] in wanted]
        if "state = 'ended'" in sql:
            rows = self.ended
            if "id <" in sql:
                rows = [r for r in rows if r["id"] < params[0]]
            return [dict(r) for r in rows[: params[-1]]]
        if "state IN" in sql:
            return [dict(r) for r in self.active[: params[-1]]]
        rows = sorted(self.active + self.ended, key=lambda r: -r["id"])
        return [dict(r) for r in rows[: params[-1]]]


def context(reader):
    return Context(read=reader, server=SimpleNamespace(), families=None)


def build(reader, status="live", cursor=None, limit=20):
    return runs_api.build_runs(context(reader), NOW, status, cursor, limit)


class Live(unittest.TestCase):
    def test_live_is_attention_first_with_the_now_verdicts(self):
        # Run 1 is progressing, run 2 has named no boss for over 40 minutes.
        reader = FakeReader(
            active=[
                run_row(1, created_at=stamp(NOW - 3600)),
                run_row(
                    2,
                    guild="Betaguild",
                    bosses_done=0,
                    created_at=stamp(NOW - 3600),
                    members="Beta:tank:warrior:60",
                ),
            ],
            kills=[kill(entry=644), kill(entry=643, at=NOW - 200)],
        )
        got = build(reader)
        self.assertEqual(got["generated_at"], NOW)
        self.assertEqual(got["sources"]["runs"]["state"], "ok")
        self.assertEqual([r["id"] for r in got["data"]["runs"]], [2, 1])
        self.assertEqual(got["data"]["runs"][0]["verdict"]["tone"], "bad")
        self.assertEqual(got["data"]["runs"][1]["verdict"]["tone"], "ok")
        self.assertIsNone(got["data"]["next_cursor"])
        self.assertFalse(got["data"]["truncated"])

    def test_a_missing_run_table_raises_rather_than_reading_as_no_runs(self):
        with self.assertRaises(OSError):
            build(FakeReader(runs_gone=True))

    def test_unmeasured_bosses_stay_null_and_are_named(self):
        reader = FakeReader(active=[run_row(1, keyword="no-such-door")])
        got = build(reader)
        run = got["data"]["runs"][0]
        self.assertIsNone(run["named_bosses"])
        self.assertIsNone(run["unverified"])
        self.assertIn("runs.1.named_bosses", got["unknowns"])


class RecentAndRecords(unittest.TestCase):
    def test_recent_pages_by_id_cursor_without_overlap(self):
        ended = [run_row(i, state="ended") for i in (5, 4, 3, 2, 1)]
        reader = FakeReader(ended=ended, kills=[kill(entry=644), kill(entry=643)])
        first = build(reader, "recent", None, 2)
        self.assertEqual([r["id"] for r in first["data"]["runs"]], [5, 4])
        self.assertEqual(first["data"]["next_cursor"], 4)
        second = build(reader, "recent", first["data"]["next_cursor"], 2)
        self.assertEqual([r["id"] for r in second["data"]["runs"]], [3, 2])
        last = build(reader, "recent", second["data"]["next_cursor"], 2)
        self.assertEqual([r["id"] for r in last["data"]["runs"]], [1])
        self.assertIsNone(last["data"]["next_cursor"])

    def test_records_are_counts_over_a_named_window(self):
        ended = [
            run_row(3, state="ended"),
            run_row(2, state="ended", outcome="wiped"),
            run_row(1, state="ended", outcome="refused"),
        ]
        got = build(FakeReader(ended=ended), "records")
        self.assertEqual(len(got["data"]["records"]), 1)
        record = got["data"]["records"][0]
        self.assertEqual((record["runs"], record["cleared"]), (2, 1))
        self.assertNotIn("rate", record)
        self.assertIn("newest 500 runs", got["data"]["basis"])
        self.assertFalse(got["data"]["truncated"])


class Detail(unittest.TestCase):
    def test_a_contradiction_stays_unverified_beside_the_named_kills(self):
        reader = FakeReader(
            ended=[run_row(7, state="ended", bosses_done=5, why="The group left.")],
            kills=[kill(entry=644, at=NOW - 1800)],
        )
        got = runs_api.build_run(context(reader), NOW, 7)
        run = got["data"]["run"]
        self.assertTrue(run["unverified"])
        self.assertEqual(run["verdict"]["tone"], "warn")
        self.assertEqual([k["entry"] for k in run["named_kills"]], [644])
        self.assertEqual(run["why"], "The group left.")
        for invented in ("health", "wipes", "loot", "ready", "bosses"):
            self.assertNotIn(invented, run)

    def test_unmeasured_kills_are_null_not_an_empty_list(self):
        reader = FakeReader(active=[run_row(7, keyword="no-such-door")])
        got = runs_api.build_run(context(reader), NOW, 7)
        self.assertIsNone(got["data"]["run"]["named_kills"])
        self.assertIn("run.named_kills", got["unknowns"])

    def test_no_such_run_is_a_404_and_a_bad_id_a_400(self):
        ctx = context(FakeReader())
        self.assertEqual(apiv3.handle("/api/v3/runs/9", {}, ctx)[0], 404)
        self.assertEqual(apiv3.handle("/api/v3/runs/0", {}, ctx)[0], 400)
        self.assertEqual(apiv3.handle("/api/v3/runs/1x", {}, ctx)[0], 400)


class Parameters(unittest.TestCase):
    def test_only_bounded_known_parameters_are_answered(self):
        ctx = context(FakeReader())
        bad = [
            {"status": ["all"]},
            {"status": ["recent"], "limit": ["0"]},
            {"status": ["recent"], "limit": ["51"]},
            {"status": ["recent"], "limit": ["many"]},
            {"status": ["recent"], "cursor": ["-1"]},
            {"status": ["live"], "cursor": ["3"]},
            {"status": ["records"], "limit": ["3"]},
            {"guild": ["Alphaguild"]},
            {"status": ["live", "recent"]},
        ]
        for query in bad:
            with self.subTest(query=query):
                self.assertEqual(runs_api.runs(query, ctx)[0], 400)
        self.assertEqual(runs_api.runs({}, ctx)[0], 200)

    def test_the_list_is_smaller_than_the_guildruns_page_it_replaces(self):
        rows = [run_row(i, state="ended") for i in range(1, 31)]
        reader = FakeReader(ended=rows, kills=[kill(entry=644), kill(entry=643)])
        got = build(reader, "recent", None, 20)
        old = guildrun.page([dict(r) for r in reversed(rows)])
        self.assertLess(
            len(json.dumps(got, separators=(",", ":"))),
            len(json.dumps(old, separators=(",", ":"))),
        )
        # One run read and one batched kill read for the page.
        self.assertEqual(len(reader.asked), 2)


class Honesty(unittest.TestCase):
    def test_an_ended_run_with_no_end_time_names_no_kills(self):
        # Without an end, the window would run to now and absorb kills
        # that fell after the run came back.
        reader = FakeReader(
            ended=[run_row(7, state="ended", ended_at=None)],
            kills=[kill(entry=644, at=NOW - 60)],
        )
        got = runs_api.build_run(context(reader), NOW, 7)
        run = got["data"]["run"]
        self.assertIsNone(run["named_bosses"])
        self.assertIsNone(run["named_kills"])
        self.assertIn("run.ended_at", got["unknowns"])
        self.assertIn("run.last_boss_at", got["unknowns"])

    def test_a_missing_kill_table_is_partial_not_ok(self):
        reader = FakeReader(active=[run_row(1)], kills_gone=True)
        got = build(reader)
        self.assertTrue(got["partial"])
        self.assertEqual(got["sources"]["runs"]["state"], "partial")
        self.assertIsNone(got["data"]["runs"][0]["named_bosses"])
        self.assertIn("runs.1.last_boss_at", got["unknowns"])


if __name__ == "__main__":
    unittest.main()
