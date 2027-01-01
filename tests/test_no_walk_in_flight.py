"""A member on a flight path is ordered no walk, and costs its guild no turn (#3731).

The module refuses every walk and crossing of a character on a flight path. A
sale walk ordered for one was refused, and the turn it took was lost to a seat
that could have gone.

A seat with a planned sale is the exception: it takes one flight after another,
so its step starts in the air and asks for the walk once it has landed.
"""

import asyncio
import time
import unittest
from dataclasses import replace
from unittest import mock

import guildjobs
import standstill
from test_guild_seat_bags import carried, seat
from test_guildjobs import only_step, plan
from test_guildsocial_bridge import bridge
from test_in_flight_wait import CAP, runner, walk_step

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

    def test_a_flying_seat_with_a_sale_walks_once_it_lands(self):
        self.assertFalse(only_step(plan([self.seller("Aa")]), "Aa").lands_first)
        step = only_step(plan([self.seller("Aa", flying=True)]), "Aa")
        self.assertEqual(step.action, guildjobs.SEAT_SELL_ACTION)
        self.assertTrue(step.lands_first)

    def test_any_other_walk_of_a_flying_member_is_refused(self):
        m = replace(seat(), flying=True)
        walk = replace(only_step(plan([self.seller("Aa")]), "Aa"), action="sell")
        self.assertEqual(
            guildjobs._step_refusal(m, set(), {}, 1, walk),
            "%s is on a flight path" % m.name,
        )

    def test_it_takes_no_turn_from_a_seat_on_the_ground(self):
        with mock.patch.object(guildjobs, "SEAT_SELL_STEPS_PER_GUILD", 1):
            result = plan(
                [self.seller("Aa", flying=True, free_slots=0), self.seller("Bb")]
            )
        self.assertEqual([s.holder for s in result.steps], ["Aa", "Bb"])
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

    def test_it_waits_for_the_next_reading_and_no_longer(self):
        # The realm writes every position at once, now and then later than usual.
        old = {"A": spot(0, 100), "B": spot(0, 100)}
        new = {"A": spot(15 * FLIGHT, 115), "B": spot(0, 115)}
        got, slept = self.read(old, old, old, new)
        self.assertEqual(got, {"A": True, "B": False})
        self.assertEqual(
            [call.args[0] for call in slept.await_args_list],
            [bridge.FLIGHT_READ_SECONDS] + [bridge.FLIGHT_REREAD_SECONDS] * 2,
        )

    def test_a_member_is_judged_by_its_first_newer_reading(self):
        # A lands while B's row still stands: A was in the air when it was read.
        got, _ = self.read(
            {"A": spot(0, 100), "B": spot(0, 100)},
            {"A": spot(6 * FLIGHT, 106), "B": spot(0, 100)},
            {"A": spot(6 * FLIGHT, 126), "B": spot(0, 108)},
        )
        self.assertEqual(got, {"A": True, "B": False})

    def test_the_wait_ends_after_twenty_seconds_for_the_whole_pass(self):
        old = {"A": spot(0, 100), "B": spot(0, 100)}
        with self.assertLogs(bridge.log, level="INFO") as said:
            got, slept = self.read(*[old] * 30)
        self.assertEqual(got, {"A": False, "B": False})
        # Twenty seconds is the bound the ticket sets.
        self.assertEqual(sum(call.args[0] for call in slept.await_args_list), 20)
        self.assertIn("2 of 2 position(s) did not move on in 20 s", said.output[0])

    def test_a_failed_read_marks_nobody_and_is_logged(self):
        with self.assertLogs(bridge.log, level="ERROR"):
            got, _ = self.read(bridge.pymysql.err.OperationalError(2013, "lost"))
        self.assertEqual(got, {"A": False, "B": False})


class TheHeldLine(unittest.TestCase):
    """The line of a member left without a step says what refused its step."""

    def line(self, member):
        return guildjobs.held_reason(plan([member]), member.name)

    def seller(self, **over):
        return seat(plan_sales=(carried(1, sell_price=40),), **over)

    def test_the_refusal_stands_beside_the_wish(self):
        wish = "Aa walks to a vendor to sell 3 stack(s)"
        for why in ("Aa is on a flight path", "Aa waits: 20 steps per pass"):
            with self.subTest(why=why):
                result = guildjobs.JobsPlan(lines={"Aa": wish}, refused={"Aa": why})
                self.assertEqual(
                    guildjobs.held_reason(result, "Aa"),
                    "%s; not started: %s" % (wish, why),
                )

    def test_the_plan_carries_what_it_refused(self):
        m = self.seller(in_combat=True)
        self.assertEqual(plan([m]).refused, {m.name: "%s is in combat" % m.name})
        self.assertTrue(
            self.line(m).endswith("; not started: %s is in combat" % m.name)
        )

    def test_a_refusal_the_class_hold_already_says_is_not_said_twice(self):
        for hold in ("Aa is in combat", "class quest: is in combat"):
            with self.subTest(hold=hold):
                result = guildjobs.JobsPlan(
                    class_holds={"Aa": hold}, refused={"Aa": "Aa is in combat"}
                )
                self.assertEqual(guildjobs.held_reason(result, "Aa"), hold)

    def test_a_member_that_was_refused_nothing_reads_as_before(self):
        result = guildjobs.JobsPlan(lines={"Aa": "Aa rests"})
        self.assertEqual(guildjobs.held_reason(result, "Aa"), "Aa rests")
        self.assertEqual(
            guildjobs.held_reason(result, "Bb"),
            "no eligible guild job in this planner pass",
        )

    def test_the_bridge_logs_that_reason(self):
        m = self.seller(in_combat=True)
        writer = mock.Mock(spec=["_log_stranded_knights"])
        with self.assertLogs(bridge.log, level="INFO") as said:
            bridge.Bridge._log_guild_job_plan(writer, [m], plan([m]))
        held = [line for line in said.output if "%s held: " % m.name in line]
        self.assertEqual(len(held), 1)
        self.assertIn("; not started: %s is in combat" % m.name, held[0])

    def test_the_line_names_who_holds_a_member_on_another_walk(self):
        m = self.seller()
        result = guildjobs.JobsPlan(
            lines={m.name: "wish"},
            refused={m.name: "%s is already on another guild walk" % m.name},
        )
        for held, said in (
            ({"raid order": {m.name}, "post walk": {"Bb"}}, "guild walk (raid order)"),
            ({"post walk": {"Bb"}}, "guild walk"),
        ):
            writer = mock.Mock(spec=["_log_stranded_knights", "_claims"])
            writer._claims.guild_held.return_value = held
            with self.assertLogs(bridge.log, level="INFO") as out:
                bridge.Bridge._log_guild_job_plan(writer, [m], result)
            line = next(x for x in out.output if "%s held: " % m.name in x)
            self.assertTrue(line.endswith(said), line)


class TheWaitForTheLanding(unittest.TestCase):
    def wait(self, *reads):
        this = mock.Mock(_job_steps={"A": 0.0})
        with (
            mock.patch.object(bridge, "_fetch_spots", side_effect=list(reads)) as read,
            mock.patch.object(bridge.asyncio, "sleep", mock.AsyncMock()),
        ):
            landed = asyncio.run(bridge.Bridge._wait_landing(this, "A"))
        self.reads = read.call_count
        return landed, this

    def test_it_goes_on_at_the_second_reading_on_the_ground(self):
        landed, this = self.wait(
            {"A": spot(0, 100)},
            {"A": spot(6 * FLIGHT, 106)},
            {"A": spot(16 * FLIGHT, 116)},  # read anew after the pause
            {"A": spot(16 * FLIGHT + 5, 122)},
            {"A": spot(16 * FLIGHT + 9, 128)},
        )
        self.assertTrue(landed)
        self.assertGreater(this._job_steps["A"], 0.0)

    def test_one_slow_reading_in_a_bend_is_no_landing(self):
        """A flight path bends, and the straight line between two spots is short."""
        landed, _ = self.wait(
            {"A": spot(0, 100)},
            {"A": spot(40, 106)},
            {"A": spot(40 + 6 * FLIGHT, 112)},
            {"A": spot(500, 122)},
            {"A": spot(540, 128)},
            {"A": spot(540, 134)},
        )
        self.assertTrue(landed)
        self.assertEqual(self.reads, 6)

    def test_slower_than_a_flight_but_faster_than_a_mount_is_still_the_air(self):
        self.assertGreater(bridge.LANDED_SPEED, 14.0)  # the fastest mount
        landed, _ = self.wait(
            {"A": spot(0, 100)},
            {"A": spot(6 * 17, 106)},
            {"A": spot(6 * 17, 116)},
            {"A": spot(6 * 17, 122)},
            {"A": spot(6 * 17, 128)},
        )
        self.assertTrue(landed)
        self.assertEqual(self.reads, 5)

    def test_a_member_whose_position_is_not_read_is_left_alone(self):
        self.assertFalse(self.wait({}, *[{}] * 20)[0])

    def test_a_failed_read_leaves_the_question_to_the_realm(self):
        gone = bridge.pymysql.err.OperationalError(2013, "gone")
        self.assertTrue(self.wait({"A": spot(0, 100)}, gone)[0])

    def test_the_wait_is_bounded(self):
        with mock.patch.object(bridge, "LANDING_WAIT_SECONDS", 0):
            self.assertFalse(self.wait({"A": spot(0, 100)})[0])

    def test_the_step_asks_for_no_walk_before_it(self):
        step = replace(walk_step(), lands_first=True)
        for landed in (False, True):
            with self.subTest(landed=landed):
                b = runner()
                b._retry_held = mock.AsyncMock(return_value=False)
                b._wait_landing = mock.AsyncMock(return_value=landed)
                b._hold_called_raid_seats = mock.AsyncMock()
                with mock.patch.object(
                    bridge, "_insert_job_walk", return_value=0
                ) as asked:
                    asyncio.run(b._run_job_step(step, CAP))
                b._wait_landing.assert_awaited_once_with(step.holder)
                self.assertEqual(asked.call_count, int(landed))

    def test_refused_in_the_air_after_it_the_step_waits_for_the_landing_again(self):
        """A stop between two flights reads as a landing; the next one is waited
        for, not asked into every thirty seconds."""
        for step, waits, sleeps in (
            (replace(walk_step(), lands_first=True), 3, 0),
            (replace(walk_step(), action="quester-sell"), 2, 0),
            (replace(walk_step(), action="sell"), 2, 0),
            (walk_step(), 2, 0),
        ):
            with self.subTest(action=step.action, lands_first=step.lands_first):
                b = runner()
                b._retry_held = mock.AsyncMock(return_value=False)
                b._wait_landing = mock.AsyncMock(return_value=True)
                b._hold_called_raid_seats = mock.AsyncMock()
                air = mock.Mock(state="refused", said="character is on a flight path")
                over = mock.Mock(state="failed", said="stopped getting nearer")
                b._follow_guild_walk = mock.AsyncMock(
                    side_effect=[(air, 1), (air, 2), (over, 3)]
                )
                slept = mock.AsyncMock()
                with (
                    mock.patch.object(bridge, "_insert_job_walk", return_value=1),
                    mock.patch.object(bridge, "_memo_delete"),
                    mock.patch.object(bridge.asyncio, "sleep", slept),
                ):
                    asyncio.run(b._run_job_step(step, CAP))
                self.assertEqual(b._wait_landing.await_count, waits)
                self.assertEqual(slept.await_count, sleeps)

    def test_the_waits_of_one_step_share_one_bound(self):
        this = mock.Mock(_job_steps={"A": 0.0})
        with (
            mock.patch.object(bridge, "_fetch_spots", return_value={}) as read,
            mock.patch.object(bridge.asyncio, "sleep", mock.AsyncMock()),
        ):
            over = bridge.Bridge._wait_landing(this, "A", time.monotonic() - 1)
            self.assertFalse(asyncio.run(over))
        self.assertEqual(read.call_count, 1)


if __name__ == "__main__":
    unittest.main()
