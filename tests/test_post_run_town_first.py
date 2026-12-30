"""Post-run job write-backs write `town run` at once when under the bag floor (#2117).

Measured live 2026-12-30: a Spire order ended at 16:58:06Z, the queue wrote
`job quest` at 16:58:49Z, and `town run` arrived 93 seconds later at 17:00:22Z;
in that gap the quest drive walked the leader off the door into lava.
Invented family names only (Oak, Ash, Elm, Fir, Yew).
"""

from __future__ import annotations

import contextlib
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import campaignqueue
    import dungeonpace
    import familycarry
    import jobs
    import raidrun
    from test_guildsocial_bridge import bridge


NAMES = ["Oak", "Ash", "Elm", "Fir", "Yew"]
UNDER_FLOOR = {"Oak": 2, "Ash": 10, "Elm": 9, "Fir": 11, "Yew": 8}
ABOVE_FLOOR = {"Oak": 8, "Ash": 10, "Elm": 9, "Fir": 11, "Yew": 8}


class _DummyCursor:
    def __init__(self, count: int = 0):
        self._count = count
        self.queries = []

    def execute(self, sql, args=()):
        self.queries.append((sql, args))

    def fetchone(self):
        return {"n": self._count}


class _DummyConn:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return contextlib.nullcontext(self._cursor)


class TestPostRunTownFirst(unittest.TestCase):
    def test_queue_move_writes_town_run_at_once_when_under_bag_floor(self):
        move = campaignqueue.Move(
            finish=410,
            start=0,
            keyword="",
            wanted=0,
            quest=True,
            why="spire order ended",
            released_raid_job=jobs.raid_job(raidrun.UPPER_SPIRE),
        )
        current_jobs = {n: jobs.raid_job(raidrun.UPPER_SPIRE) for n in NAMES}
        inserted = []

        with (
            mock.patch.object(bridge, "_mark_queue", return_value=1),
            mock.patch.object(
                bridge, "_jobs_of", side_effect=lambda _: dict(current_jobs)
            ),
            mock.patch.object(bridge, "_fetch_free_slots", return_value=UNDER_FLOOR),
            mock.patch.object(
                bridge, "_insert_job", side_effect=lambda *a: inserted.append(a)
            ),
        ):
            said = bridge._apply_queue_move(move, NAMES, "Oak")

        self.assertEqual(said, "spire order ended")
        self.assertEqual(
            inserted,
            [(n, jobs.TOWN_RUN, bridge.TOWN_ERRAND_SOURCE) for n in NAMES],
        )

    def test_queue_move_writes_quest_when_all_members_above_bag_floor(self):
        move = campaignqueue.Move(
            finish=410,
            start=0,
            keyword="",
            wanted=0,
            quest=True,
            why="spire order ended",
            released_raid_job=jobs.raid_job(raidrun.UPPER_SPIRE),
        )
        current_jobs = {n: jobs.raid_job(raidrun.UPPER_SPIRE) for n in NAMES}
        inserted = []

        with (
            mock.patch.object(bridge, "_mark_queue", return_value=1),
            mock.patch.object(
                bridge, "_jobs_of", side_effect=lambda _: dict(current_jobs)
            ),
            mock.patch.object(bridge, "_fetch_free_slots", return_value=ABOVE_FLOOR),
            mock.patch.object(
                bridge, "_insert_job", side_effect=lambda *a: inserted.append(a)
            ),
        ):
            bridge._apply_queue_move(move, NAMES, "Oak")

        self.assertEqual(
            inserted,
            [(n, jobs.DEFAULT, campaignqueue.SOURCE) for n in NAMES],
        )

    def test_queue_move_stone_wait_yield_writes_town_run_when_under_bag_floor(self):
        move = campaignqueue.Move(
            finish=10,
            start=11,
            keyword=raidrun.UPPER_SPIRE,
            wanted=1,
            quest=False,
            why="yielding to spire",
            yield_to_raid=True,
        )
        current_jobs = {
            "Oak": "dungeon:dire-maul-west-north",
            "Ash": "dungeon:dire-maul-west-north",
            "Elm": "dungeon:dire-maul-west-north",
            "Fir": "dungeon:dire-maul-west-north",
            "Yew": "raid:upper-spire",
        }
        inserted = []

        def stone_wait_only(*args, **kwargs):
            kwargs["withheld"].append(campaignqueue.StoneWait("two walkers en route"))
            return 0

        with (
            mock.patch.object(bridge, "_mark_queue", return_value=1),
            mock.patch.object(bridge, "_drive_raid", side_effect=stone_wait_only),
            mock.patch.object(
                bridge, "_jobs_of", side_effect=lambda _: dict(current_jobs)
            ),
            mock.patch.object(bridge, "_fetch_free_slots", return_value=UNDER_FLOOR),
            mock.patch.object(
                bridge, "_insert_job", side_effect=lambda *a: inserted.append(a)
            ),
        ):
            said = bridge._apply_queue_move(move, NAMES, "Oak")

        self.assertIn("withheld:", said)
        self.assertEqual(
            inserted,
            [
                (n, jobs.TOWN_RUN, bridge.TOWN_ERRAND_SOURCE)
                for n in ("Oak", "Ash", "Elm", "Fir")
            ],
        )

    def test_pace_jobs_writes_town_run_when_under_bag_floor(self):
        current_jobs = {n: "dungeon:blackrock-depths" for n in NAMES}
        inserted = []

        with (
            mock.patch.object(
                bridge, "_jobs_of", side_effect=lambda _: dict(current_jobs)
            ),
            mock.patch.object(bridge, "_fetch_free_slots", return_value=UNDER_FLOOR),
            mock.patch.object(bridge, "_town_errand_active", return_value=False),
            mock.patch.object(
                bridge, "_insert_job", side_effect=lambda *a: inserted.append(a)
            ),
        ):
            written = bridge._pace_jobs(NAMES, jobs.DEFAULT)

        self.assertEqual(written, len(NAMES))
        self.assertEqual(
            inserted,
            [(n, jobs.TOWN_RUN, bridge.TOWN_ERRAND_SOURCE) for n in NAMES],
        )

        # Above bag floor -> ordinary jobs.DEFAULT under dungeonpace.JOB_SOURCE.
        inserted.clear()
        with (
            mock.patch.object(
                bridge, "_jobs_of", side_effect=lambda _: dict(current_jobs)
            ),
            mock.patch.object(bridge, "_fetch_free_slots", return_value=ABOVE_FLOOR),
            mock.patch.object(bridge, "_town_errand_active", return_value=False),
            mock.patch.object(
                bridge, "_insert_job", side_effect=lambda *a: inserted.append(a)
            ),
        ):
            written = bridge._pace_jobs(NAMES, jobs.DEFAULT)

        self.assertEqual(written, len(NAMES))
        self.assertEqual(
            inserted,
            [(n, jobs.DEFAULT, dungeonpace.JOB_SOURCE) for n in NAMES],
        )

    def test_finish_family_carry_writes_town_run_when_under_bag_floor(self):
        cursor = _DummyCursor(count=0)
        inserted = []

        with (
            mock.patch.object(bridge, "_guild_run_members_out", return_value=set()),
            mock.patch.object(bridge, "_fetch_free_slots", return_value=UNDER_FLOOR),
            mock.patch.object(bridge, "_connect", return_value=_DummyConn(cursor)),
            mock.patch.object(
                bridge, "_insert_job", side_effect=lambda *a: inserted.append(a)
            ),
        ):
            ok = bridge._finish_family_carry(NAMES)

        self.assertTrue(ok)
        self.assertEqual(
            inserted,
            [(n, jobs.TOWN_RUN, bridge.TOWN_ERRAND_SOURCE) for n in NAMES],
        )

        # Above bag floor -> ordinary jobs.DEFAULT under familycarry.SOURCE.
        inserted.clear()
        with (
            mock.patch.object(bridge, "_guild_run_members_out", return_value=set()),
            mock.patch.object(bridge, "_fetch_free_slots", return_value=ABOVE_FLOOR),
            mock.patch.object(bridge, "_connect", return_value=_DummyConn(cursor)),
            mock.patch.object(
                bridge, "_insert_job", side_effect=lambda *a: inserted.append(a)
            ),
        ):
            ok = bridge._finish_family_carry(NAMES)

        self.assertTrue(ok)
        self.assertEqual(
            inserted,
            [(n, jobs.DEFAULT, familycarry.SOURCE) for n in NAMES],
        )

    def test_post_run_job_fails_closed_when_free_slots_unreadable(self):
        with mock.patch.object(
            bridge, "_fetch_free_slots", side_effect=OSError("db down")
        ):
            mode, source = bridge._post_run_job(NAMES, campaignqueue.SOURCE)
        self.assertEqual((mode, source), (jobs.DEFAULT, campaignqueue.SOURCE))


if __name__ == "__main__":
    unittest.main()
