"""A member on a flight path is ordered no walk, and costs its guild no turn (#3731).

The module refuses every walk and crossing of a character on a flight path. A
sale walk ordered for one was refused, and the turn it took was lost to a seat
that could have gone.
"""

import asyncio
import unittest
from dataclasses import replace
from unittest import mock

import guildjobs
import standstill
from test_guild_seat_bags import carried, seat
from test_guildjobs import only_step, plan
from test_guildsocial_bridge import bridge

FLIGHT = 32.0  # yards a second, a taxi's speed in the client's data
EPIC_MOUNT = 14.0  # 7 yards a second on foot, doubled


def spot(x, at, map_id=0):
    return (map_id, x, 0.0, at)


class WhoIsFlying(unittest.TestCase):
    def names(self, before, after):
        return standstill.flying({"A": before}, {"A": after})

    def test_a_flight_is_told_from_a_mount(self):
        for speed, want in ((FLIGHT, {"A"}), (EPIC_MOUNT, set()), (0.0, set())):
            with self.subTest(speed=speed):
                got = self.names(spot(0, 100), spot(6 * speed, 106))
                self.assertEqual(got, want)

    def test_a_clock_a_second_off_changes_neither(self):
        # The snapshot's time is in whole seconds.
        self.assertEqual(self.names(spot(0, 100), spot(6 * EPIC_MOUNT, 105)), set())
        self.assertEqual(self.names(spot(0, 100), spot(6 * FLIGHT, 107)), {"A"})

    def test_a_port_is_no_flight(self):
        self.assertEqual(self.names(spot(0, 100), spot(5000, 106)), set())
        self.assertEqual(self.names(spot(0, 100), spot(190, 106, map_id=1)), set())

    def test_a_reading_that_did_not_move_on_says_nothing(self):
        self.assertEqual(self.names(spot(0, 100), spot(190, 100)), set())

    def test_a_member_read_once_is_not_named(self):
        self.assertEqual(standstill.flying({"A": spot(0, 100)}, {}), set())
        self.assertEqual(standstill.flying({}, {"A": spot(0, 100)}), set())


class NoWalkInFlight(unittest.TestCase):
    def seller(self, name, **over):
        sale = (carried(1, sell_price=40),)
        return replace(seat(plan_sales=sale, **over), name=name)

    def test_a_flying_seat_is_sent_on_no_walk(self):
        self.assertIsNotNone(only_step(plan([self.seller("Aa")]), "Aa").walk)
        result = plan([self.seller("Aa", flying=True)])
        self.assertEqual([s for s in result.steps if s.holder == "Aa"], [])
        self.assertIn("Aa is on a flight path", result.notes)

    def test_it_takes_no_turn_from_a_seat_on_the_ground(self):
        with mock.patch.object(guildjobs, "SEAT_SELL_STEPS_PER_GUILD", 1):
            result = plan(
                [self.seller("Aa", flying=True, free_slots=0), self.seller("Bb")]
            )
        self.assertEqual([s.holder for s in result.steps], ["Bb"])
        self.assertEqual(result.bag_waits, ())

    def test_no_turn_is_kept_for_it(self):
        # Nine free slots: due for nothing, so it yields to the full seats.
        with mock.patch.object(guildjobs, "SEAT_SELL_STEPS_PER_GUILD", 1):
            result = plan(
                [
                    self.seller("Aa", free_slots=9),
                    self.seller("Bb", flying=True, free_slots=0),
                ]
            )
        self.assertEqual([s.holder for s in result.steps], ["Aa"])

    def test_a_step_without_a_walk_goes_on(self):
        m = seat(plan_destroy=(carried(1),), flying=True)
        self.assertEqual(
            only_step(plan([m]), m.name).action, guildjobs.SEAT_DESTROY_ACTION
        )

    def test_a_crossing_is_not_queued(self):
        m = replace(seat(), flying=True)
        ride = mock.Mock(action="level", walk=None)
        ride.rows = (mock.Mock(kind="job", command="cross-to-map map:1"),)
        self.assertEqual(
            guildjobs._step_refusal(m, set(), {}, 1, ride),
            "%s is on a flight path" % m.name,
        )


class TheReading(unittest.TestCase):
    def members(self):
        return [guildjobs.Member(n, "G", "member", online=True) for n in ("A", "B")]

    def read(self, *reads):
        with (
            mock.patch.object(bridge, "_fetch_spots", side_effect=list(reads)),
            mock.patch.object(bridge.asyncio, "sleep", mock.AsyncMock()) as slept,
        ):
            got = asyncio.run(bridge._read_flying(self.members()))
        return {m.name: m.flying for m in got}, slept

    def test_the_flying_are_marked_from_two_readings(self):
        got, slept = self.read(
            {"A": spot(0, 100), "B": spot(0, 100)},
            {"A": spot(6 * FLIGHT, 106), "B": spot(0, 106)},
        )
        self.assertEqual(got, {"A": True, "B": False})
        slept.assert_awaited_once_with(bridge.FLIGHT_READ_SECONDS)

    def test_a_failed_read_marks_nobody_and_is_logged(self):
        with self.assertLogs(bridge.log, level="ERROR"):
            got, _ = self.read(bridge.pymysql.err.OperationalError(2013, "lost"))
        self.assertEqual(got, {"A": False, "B": False})


if __name__ == "__main__":
    unittest.main()
