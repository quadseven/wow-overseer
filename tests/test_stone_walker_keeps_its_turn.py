"""A seat whose walk brought it nearer the raid's stone keeps its turn (#2571).

A walk that ends on the road made the seat rest for half an hour, also when it
had brought the seat most of the way, and a seat much farther off went instead.
The names and places are invented.
"""

import json
import unittest
from unittest import mock

import raidrun
import stonegather
from stonegather import Walk
from test_stonegather import STONE, seat
from test_stonegather_runner import FAMILY, _Cursor, _row, _World, bridge

SPIRE = raidrun.UPPER_SPIRE
STEP = stonegather.WALK_NEARER_YARDS
NEARER = Walk(700, False, nearer=STEP, ended=60)


def ended(outcome, start, now, **facts):
    return {"outcome": outcome, "start_yards": start, "yards_now": now, **facts}


class HowMuchNearer(unittest.TestCase):
    def test_the_yards_a_walk_won_are_read_from_its_result(self):
        for body, won in (
            (ended("timed_out", 700.0, 520.0), 180.0),
            (ended("stalled", 4200, 300), 3900.0),
            (ended("timed_out", 500.0, 560.0), 0.0),
        ):
            with self.subTest(body):
                self.assertEqual(
                    stonegather.walk_nearer("unchanged", json.dumps(body)), won
                )
                self.assertEqual(stonegather.walk_nearer("unchanged", body), won)

    def test_what_did_not_walk_or_cannot_be_read_won_nothing(self):
        for status, result in (
            ("verifying", json.dumps(ended("walking", 700.0, 300.0))),
            ("error", json.dumps(ended("refused", 700.0, 300.0))),
            ("unchanged", json.dumps({"outcome": "stalled"})),
            ("unchanged", json.dumps(ended("stalled", None, 300.0))),
            ("unchanged", json.dumps(ended("stalled", "far", 300.0))),
            ("unchanged", "not json"),
            ("unchanged", "[]"),
            ("unchanged", None),
        ):
            with self.subTest(result):
                self.assertEqual(stonegather.walk_nearer(status, result), 0.0)


class TheTurn(unittest.TestCase):
    def step(self, seats, walks):
        return stonegather.pair(seats, STONE, walks, 0.0)

    def seats(self, **facts):
        return [seat("Bo", 500, **facts), seat("Cy", 900), seat("Di", 9000)]

    def test_the_nearest_goes_on_after_a_walk_that_brought_it_nearer(self):
        step = self.step(self.seats(), {"Bo": NEARER})
        self.assertEqual(step.walkers, ("Bo", "Cy"))

    def test_a_walk_that_won_too_little_ends_the_turn(self):
        short = Walk(700, False, nearer=STEP - 1, ended=60)
        self.assertEqual(self.step(self.seats(), {"Bo": short}).walkers, ("Cy", "Di"))
        self.assertTrue(stonegather.gave_up(short))

    def test_a_seat_that_came_nearer_has_not_given_up(self):
        self.assertFalse(stonegather.gave_up(NEARER))

    def test_a_nearer_free_seat_still_goes_first(self):
        step = self.step(
            [seat("Bo", 500), seat("Cy", 90), seat("Di", 80)], {"Bo": NEARER}
        )
        self.assertEqual(step.walkers, ("Di", "Cy"))

    def test_a_fight_between_two_walks_does_not_give_the_turn_away(self):
        step = self.step(self.seats(in_combat=True), {"Bo": NEARER})
        self.assertEqual(step.walkers, ("Cy",))
        self.assertEqual(step.names, ("Bo", "Cy"))

    def test_the_turn_is_not_kept_for_ever(self):
        late = Walk(1200, False, nearer=STEP, ended=stonegather.TURN_KEPT_SECONDS)
        step = self.step(self.seats(in_combat=True), {"Bo": late})
        self.assertEqual(step.walkers, ("Cy", "Di"))
        self.assertNotIn("Bo", step.names)

    def test_who_cannot_click_keeps_no_turn(self):
        for facts in (
            {"alive": False},
            {"head": True},
            {"family": True},
            {"group": 5},
            {"busy": True},
            {"map_id": 1},
        ):
            with self.subTest(facts):
                step = self.step(self.seats(**facts), {"Bo": NEARER})
                self.assertEqual(step.names, ("Cy", "Di"))


class TheBridge(_World):
    SEATS = [("Zed", SPIRE, n, 0, "dps") for n in ("Zed", "Yan", "Bo", "Cy", "Di")]

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(bridge, "_raid_flying", return_value=set())
        patch.start()
        self.addCleanup(patch.stop)

    def cursor(self, now=300.0, **facts):
        walk = {
            "target_name": "Bo",
            "status": "unchanged",
            "detail": "did not reach the spawn in time",
            "result": json.dumps(ended("timed_out", 700.0, now)),
            "age": 700,
            "since": 60,
        }
        rows = [_row("Bo", now, **facts), _row("Cy", 900), _row("Di", 9000)]
        return _Cursor(rows, [walk])

    def wait(self, cur):
        return bridge._raid_stone_wait(cur, SPIRE, "Zed", FAMILY, list(self.SEATS))

    def test_the_same_seat_is_sent_on(self):
        self.wait(self.cursor())
        self.assertEqual([row[0] for row in self.rows], ["Bo", "Cy"])

    def test_it_stays_held_off_other_errands_while_it_fights(self):
        self.wait(self.cursor(in_combat=1))
        self.assertEqual([row[0] for row in self.rows], ["Cy"])
        self.assertEqual(bridge._RAID_STONE_HELD["Zed"], {"Bo", "Cy"})

    def test_a_walk_that_won_nothing_passes_the_turn_on(self):
        self.wait(self.cursor(now=690.0))
        self.assertEqual([row[0] for row in self.rows], ["Cy", "Di"])

    def test_its_place_among_the_ten_is_kept(self):
        with mock.patch.dict(
            bridge._RAID_PICKED,
            {"Zed": (SPIRE, frozenset({"Bo"}), bridge.time.monotonic())},
        ):
            kept, behind = bridge._raid_pick_kept(self.cursor(), SPIRE, "Zed")
        self.assertEqual((kept, behind), (frozenset({"Bo"}), set()))


if __name__ == "__main__":
    unittest.main()
