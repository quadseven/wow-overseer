"""A raid that waits for two at its meeting stone asks who can walk (#2571).

A pass asked only as many seats as were missing. A seat in the air was refused
in the same second and the next one was asked a minute later, so an order could
spend its whole wait on refusals. The names and places are invented.
"""

import unittest
from unittest import mock

import spirerun
import stonegather
from stonegather import Walk
from test_stonegather import STONE, seat
from test_stonegather_runner import FAMILY, _Cursor, _row, _World, bridge
import raidrun

SPIRE = raidrun.UPPER_SPIRE
REFUSED = Walk(70, False, retryable_refusal=True)


def spots(at, **east):
    return {name: (0, 100.0 + x, 200.0, float(at)) for name, x in east.items()}


class ThePair(unittest.TestCase):
    def walkers(self, seats, walks=None):
        return stonegather.pair(seats, STONE, walks or {}, 0.0).walkers

    def test_a_seat_in_the_air_is_not_asked(self):
        seats = [seat("Ana", 700, flying=True), seat("Bo", 800), seat("Cy", 900)]
        self.assertEqual(self.walkers(seats), ("Bo", "Cy"))

    def test_after_a_refusal_two_more_are_asked(self):
        seats = [seat(n, 100.0 * i) for i, n in enumerate("ABCDEFG", start=5)]
        self.assertEqual(self.walkers(seats), ("A", "B"))
        self.assertEqual(self.walkers(seats, {"A": REFUSED}), ("B", "C", "D", "E"))

    def test_one_standing_and_a_refusal_ask_three(self):
        seats = [seat("Ana", 3)] + [
            seat(n, 100.0 * i) for i, n in enumerate("BCDEFG", start=5)
        ]
        self.assertEqual(self.walkers(seats, {"B": REFUSED}), ("C", "D", "E"))

    def test_two_under_way_ask_nobody(self):
        seats = [seat(n, 100.0 * i) for i, n in enumerate("ABCDE", start=5)]
        going = {"A": Walk(30, True), "B": Walk(30, True), "C": REFUSED}
        self.assertEqual(self.walkers(seats, going), ())

    def test_an_old_refusal_and_one_of_another_raid_ask_no_more(self):
        seats = [seat(n, 100.0 * i) for i, n in enumerate("ABCDE", start=5)]
        old = Walk(stonegather.WALK_REFUSAL_REST_SECONDS, False, retryable_refusal=True)
        self.assertEqual(len(self.walkers(seats, {"A": old})), 2)
        self.assertEqual(len(self.walkers(seats, {"Zoe": REFUSED})), 2)

    def test_a_walk_that_failed_on_the_road_asks_no_more(self):
        seats = [seat(n, 100.0 * i) for i, n in enumerate("ABCDE", start=5)]
        self.assertEqual(self.walkers(seats, {"A": Walk(70, False)}), ("B", "C"))


class TheBridge(_World):
    SEATS = [("Zed", SPIRE, n, 0, "dps") for n in ("Zed", "Yan", "Ana", "Bo", "Cy")]
    GUILD = [{"name": n, "level": 60} for n in ("Ana", "Bo", "Cy")]

    def setUp(self):
        super().setUp()
        self.reads = [
            spots(100, Ana=900, Bo=800, Cy=700),
            spots(106, Ana=900, Bo=800, Cy=900),
        ]
        for patch in (
            mock.patch.object(bridge, "_fetch_spots", side_effect=self.next_read),
            mock.patch.object(bridge.time, "sleep"),
            mock.patch.dict(bridge._RAID_FLYING, clear=True),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def next_read(self, names):
        found = self.reads.pop(0)
        if isinstance(found, Exception):
            raise found
        return {n: at for n, at in found.items() if n in names}

    def cursor(self):
        return _Cursor([_row("Ana", 900), _row("Bo", 800), _row("Cy", 700)])

    def wait(self):
        return bridge._raid_stone_wait(
            self.cursor(), SPIRE, "Zed", FAMILY, list(self.SEATS)
        )

    def reach(self):
        found = bridge._with_raid_reach(self.cursor(), SPIRE, "Zed", self.GUILD)
        return {m["name"]: m["reach"][0] for m in found}

    def test_the_one_in_the_air_is_not_sent(self):
        self.assertIn("Bo, Ana", self.wait())
        self.assertEqual([row[0] for row in self.rows], ["Bo", "Ana"])

    def test_the_ten_are_picked_from_the_ground_first(self):
        self.assertEqual(
            self.reach(),
            {
                "Ana": spirerun.FREE_THERE,
                "Bo": spirerun.FREE_THERE,
                "Cy": spirerun.BUSY_THERE,
            },
        )

    def test_one_pass_reads_the_air_once(self):
        self.reach()
        self.wait()
        self.assertEqual(self.reads, [])
        self.assertEqual([row[0] for row in self.rows], ["Bo", "Ana"])

    def test_a_failed_read_marks_nobody_and_the_order_still_waits(self):
        self.reads = [RuntimeError("gone")]
        with self.assertLogs(bridge.log, "ERROR"):
            self.assertIn("Cy, Bo", self.wait())

    def test_a_pair_at_the_stone_starts_without_the_read(self):
        cur = _Cursor([_row("Ana", 9), _row("Bo", 8), _row("Cy", 700)])
        self.assertEqual(
            bridge._raid_stone_wait(cur, SPIRE, "Zed", FAMILY, list(self.SEATS)), ""
        )
        self.assertEqual(len(self.reads), 2)


if __name__ == "__main__":
    unittest.main()
