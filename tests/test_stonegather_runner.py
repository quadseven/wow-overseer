"""The bridge side of a raid's gathering by the meeting stone (#3734): the order
waits for two at the stone, the summons follow each other, the pair goes free.
Names here are invented.
"""

import asyncio
import dataclasses
import time
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import guildjobs
    import raidrun
    import stonegather

    from test_guildsocial_bridge import bridge

STONE = guildjobs.Spot("gameobject", 700, 0, 100.0, 200.0, "Meeting Stone")
FAMILY = ["Zed", "Yan"]
MC = raidrun.MOLTEN_CORE


def _row(name, east=0.0, **facts):
    row = dict(
        name=name,
        map_id=0,
        x=100.0 + east,
        y=200.0,
        health=90,
        in_combat=0,
        group_leader="",
    )
    return {**row, **facts}


class _Cursor:
    """Answers the snapshot read and the walk read of one pass."""

    def __init__(self, snapshot, walks=()):
        self.answers = {"overseer_snapshot": snapshot, "overseer_command": walks}
        self.asked = []

    def execute(self, sql, args=()):
        self.asked.append((sql, args))
        self.found = next(v for k, v in self.answers.items() if k in sql)

    def fetchall(self):
        return list(self.found)


class _World(unittest.TestCase):
    full = ()

    def free_slots(self, names):
        return {n: 5 if n in self.full else 6 for n in names}

    def setUp(self):
        self.rows = []

        def insert(holder, row):
            self.rows.append((holder, row.kind, row.command, row.target_arg))
            return len(self.rows)

        for patch in (
            mock.patch.object(bridge, "_insert_corps_row", insert),
            mock.patch.object(bridge, "_raid_stone", lambda cur, keyword: STONE),
            mock.patch.object(bridge, "_errand_names", return_value=set()),
            mock.patch.object(bridge, "_fetch_free_slots", self.free_slots),
            mock.patch.object(bridge, "_raid_ferry_busy", return_value={"Ana", "Di"}),
            mock.patch.dict(bridge._RAID_STONE_BUSY, clear=True),
            mock.patch.dict(bridge._RAID_STONE_WAIT, clear=True),
            mock.patch.dict(bridge._RAID_STONE_HELD, clear=True),
        ):
            patch.start()
            self.addCleanup(patch.stop)


class TheOrderWaits(_World):
    SEATS = [("Zed", MC, n, 0, "dps") for n in ("Zed", "Yan", "Ana", "Bo", "Cy")]

    def wait(self, cur, keyword=MC):
        return bridge._raid_stone_wait(cur, keyword, "Zed", FAMILY, self.SEATS)

    def test_it_sends_the_two_nearest_and_says_so(self):
        cur = _Cursor(
            [_row("Ana", 900), _row("Bo", 800), _row("Cy", 5000), _row("Yan", 700)]
        )
        why = self.wait(cur)
        self.assertIn("Bo, Ana", why)
        walk = "walk-to-spawn gameobject:700 max:20000 stay:2400"
        self.assertEqual(self.rows, [("Bo", "job", walk, ""), ("Ana", "job", walk, "")])
        self.assertEqual(bridge._RAID_STONE_HELD["Zed"], {"Ana", "Bo"})

    def test_a_walk_under_way_and_a_fresh_arrival_are_not_asked_again(self):
        walks = [
            dict(target_name="Bo", status="claimed", age=300, since=300),
            dict(target_name="Ana", status="applied", age=900, since=20),
        ]
        self.assertTrue(
            self.wait(
                _Cursor([_row("Ana", 900), _row("Bo", 800), _row("Cy", 850)], walks)
            )
        )
        self.assertEqual(self.rows, [])

    def test_it_starts_when_two_stand_there(self):
        cur = _Cursor([_row("Ana", 9), _row("Bo", 8), _row("Cy", 5000)])
        self.assertEqual(self.wait(cur), "")
        self.assertEqual(self.rows, [])
        self.assertEqual(bridge._RAID_STONE_HELD["Zed"], {"Ana", "Bo"})
        self.assertNotIn("Zed", bridge._RAID_STONE_WAIT)

    def test_who_is_on_another_errand_is_not_sent(self):
        bridge._RAID_STONE_BUSY["names"] = frozenset({"Bo"})
        self.wait(_Cursor([_row("Ana", 900), _row("Bo", 800), _row("Cy", 5000)]))
        self.assertEqual([row[0] for row in self.rows], ["Ana", "Cy"])

    def test_who_has_full_bags_is_not_sent_and_does_not_count(self):
        # The raid order would take it from the stone to a vendor.
        self.full = ("Ana", "Bo")
        cur = _Cursor([_row("Ana", 9), _row("Bo", 800), _row("Cy", 5000)])
        self.assertIn("Cy", self.wait(cur))
        self.assertEqual([row[0] for row in self.rows], ["Cy"])

    def test_it_does_not_wait_for_ever(self):
        now = time.monotonic()
        bridge._RAID_STONE_WAIT["Zed"] = (now - stonegather.PAIR_WAIT_SECONDS, now)
        self.assertEqual(self.wait(_Cursor([_row("Cy", 5000)])), "")

    def test_an_old_wait_of_a_gone_order_does_not_count(self):
        now = time.monotonic()
        bridge._RAID_STONE_WAIT["Zed"] = (now - 9000, now - 8000)
        self.assertTrue(self.wait(_Cursor([_row("Cy", 5000)])))

    def test_another_raid_or_the_switch_never_waits(self):
        self.assertEqual(self.wait(None, raidrun.UPPER_SPIRE), "")
        with mock.patch.dict("os.environ", {"RAID_STONE_GATHER": "0"}):
            self.assertEqual(self.wait(None), "")

    def test_a_failed_read_holds_no_raid_back(self):
        with self.assertLogs(bridge.log, "ERROR"):
            self.assertEqual(self.wait(None), "")


class _Bridge:
    _raid_stone_once = bridge.Bridge._raid_stone_once
    _raid_stone_summon = bridge.Bridge._raid_stone_summon
    _raid_stone_release = bridge.Bridge._raid_stone_release
    _raid_stone_hold = bridge.Bridge._raid_stone_hold
    _raid_ferry_hold = bridge.Bridge._raid_ferry_hold
    _raid_ferry_free = bridge.Bridge._raid_ferry_free

    detail = ""

    async def _await_corps_answer(self, row_id, seconds):
        return {"status": "applied", "detail": self.detail, "result": ""}


class TheRaidIsSummoned(_World):
    def setUp(self):
        super().setUp()
        self.this = _Bridge()
        self.seats = {
            "Ana": stonegather.Seat("Ana", "dps", 0, 101.0, 200.0, group=9),
            "Bo": stonegather.Seat("Bo", "dps", 0, 103.0, 200.0, group=9),
            "Zed": stonegather.Seat("Zed", "tank", 1, head=True, group=9),
            "Lil": stonegather.Seat("Lil", "healer", 1, group=9),
        }
        bridge._RAID_STONE_HELD["Zed"] = {"Ana", "Bo"}

    def once(self, order=True):
        found = ("Zed", 7, tuple(self.seats.values()), STONE) if order else None
        with mock.patch.object(bridge, "_raid_stone_order", return_value=found):
            return asyncio.run(self.this._raid_stone_once())

    def arrive(self, name):
        old = self.seats[name]
        self.seats[name] = stonegather.Seat(
            name, old.role, 0, 150.0, 200.0, head=old.head, group=9
        )

    def test_the_leader_first_and_the_pair_goes_free_at_the_end(self):
        self.assertTrue(self.once())
        self.arrive("Zed")
        self.assertTrue(self.once())
        self.assertEqual(
            self.rows,
            [("Ana", "summon", "use Zed", "Bo"), ("Ana", "summon", "use Lil", "Bo")],
        )
        self.assertEqual(self.this._raid_ferry_names, {"Ana", "Bo"})
        self.arrive("Lil")
        self.rows.clear()
        self.assertFalse(self.once())
        self.assertFalse(self.once())
        go = "walk-to-spawn gameobject:700"
        self.assertEqual(self.rows, [("Ana", "job", go, ""), ("Bo", "job", go, "")])
        self.assertEqual(self.this._raid_ferry_names, set())

    def test_nobody_is_summoned_before_the_raid_stands(self):
        for name, old in self.seats.items():
            self.seats[name] = dataclasses.replace(old, group=0)
        self.assertFalse(self.once())
        self.assertEqual(self.rows, [])
        self.assertEqual(self.this._raid_ferry_names, {"Ana", "Bo"})

    def test_a_seat_of_another_group_is_passed_over(self):
        self.seats["Zed"] = dataclasses.replace(self.seats["Zed"], group=4)
        self.assertTrue(self.once())
        self.assertEqual([row[2] for row in self.rows], ["use Lil"])

    def test_a_seat_is_not_asked_twice_in_a_minute(self):
        self.assertTrue(self.once())
        self.assertTrue(self.once())
        self.assertFalse(self.once())
        self.assertEqual(len(self.rows), 2)

    def test_a_seat_the_raid_has_not_taken_in_loses_no_try(self):
        self.this.detail = "the character to summon is not in the same party"
        self.once()
        self.this.detail = "the character to summon is dead"
        self.once()
        book = self.this._raid_stone_asked["seats"]
        self.assertEqual((book["Zed"][:2], book["Lil"][:2]), ((0, 1), (1, 0)))

    def test_the_pair_goes_free_when_the_leader_is_inside(self):
        self.seats["Zed"] = stonegather.Seat(
            "Zed", "tank", raidrun.MOLTEN_CORE_MAP, head=True
        )
        self.assertFalse(self.once())
        self.assertEqual([row[1] for row in self.rows], ["job", "job"])

    def test_the_pair_is_not_busy_with_its_own_errand(self):
        self.once()
        self.assertEqual(bridge._RAID_STONE_BUSY["names"], {"Di"})

    def test_a_new_order_asks_everybody_again(self):
        self.once()
        self.this._raid_stone_asked["id"] = 6
        self.once()
        self.assertEqual([row[2] for row in self.rows], ["use Zed", "use Zed"])

    def test_who_is_held_for_an_order_that_is_gone_goes_free(self):
        self.once()
        self.assertFalse(self.once(order=False))
        self.assertEqual(self.this._raid_ferry_names, set())
        self.assertEqual(self.rows[1:], [])

    def test_who_walks_for_a_waiting_order_stays_held(self):
        now = time.monotonic()
        bridge._RAID_STONE_WAIT["Zed"] = (now, now)
        self.assertFalse(self.once(order=False))
        self.assertEqual(self.this._raid_ferry_names, {"Ana", "Bo"})


if __name__ == "__main__":
    unittest.main()
