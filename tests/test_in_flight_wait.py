"""A walk or crossing refused in flight waits for landing instead of spending the try (#4431).

On the live realm (24h window to 2026-12-30 13:10Z), 36 class-quest rows across
12 raid seats failed immediately because the character was on a flight path
("character is on a flight path" on walk-to-spawn, "the character is in flight"
on cross-to-map). Waiting for landing inside the step and leaving in-flight
refusals out of the retry gate prevents spending the try or locking the seat
out for hours.
"""

import asyncio
import dataclasses
import json
import unittest
from unittest import mock

import claims
import classquest
import guildcorps
import guildjobs
import guildroute
import retrygate
from test_guildsocial_bridge import bridge

NAME = "Coom"
WALK = "walk-to-spawn creature:3381 max:%d" % guildroute.FAR_WALK_YARDS
CROSS = classquest.cross_command(1)
CAP = float(guildroute.FAR_WALK_YARDS)
WALK_FLIGHT = "character is on a flight path"
CROSS_FLIGHT = "the character is in flight"


def result(reason, retryable=True):
    return json.dumps(
        {"outcome": "refused", "reason": reason, "retryable": retryable},
        separators=(",", ":"),
    )


def walk_step():
    return guildcorps.Step(
        NAME,
        classquest.ACTION,
        1525,
        "%s walks to its class quest" % NAME,
        walk=guildcorps.Row(
            "job", WALK, "", guildjobs.source_for(classquest.ACTION + "-walk", NAME)
        ),
        rows=(
            guildcorps.Row(
                "quest",
                "turnin quest:1525",
                "",
                guildjobs.source_for(classquest.ACTION, NAME),
            ),
        ),
    )


def cross_step():
    return guildcorps.Step(
        NAME,
        classquest.ACTION,
        1525,
        "%s crosses to map 1" % NAME,
        rows=(
            guildcorps.Row(
                "job", CROSS, "", guildjobs.source_for(classquest.CROSS_ACTION, NAME)
            ),
        ),
    )


def runner():
    r = bridge.Bridge.__new__(bridge.Bridge)
    r._job_steps = {}
    r._claims = claims.Claims()
    return r


class InFlightMatcherAndRetryGate(unittest.TestCase):
    def test_refused_in_flight_matches_walk_and_cross_literals(self):
        self.assertTrue(guildroute.refused_in_flight(WALK_FLIGHT))
        self.assertTrue(guildroute.refused_in_flight(CROSS_FLIGHT))
        self.assertFalse(guildroute.refused_in_flight("character is in combat"))
        self.assertFalse(guildroute.refused_in_flight(""))

    def test_retry_hold_leaves_out_walk_in_flight_refusals(self):
        source = guildjobs.source_for(classquest.ACTION + "-walk", NAME)
        rows = [
            {
                "id": 100 + i,
                "target_name": NAME,
                "source": source,
                "command": WALK,
                "status": "error",
                "age": i + 1,
                "result": result(WALK_FLIGHT),
            }
            for i in range(retrygate.GIVE_UP_AFTER + 2)
        ]
        self.assertIsNone(guildjobs.retry_hold(source, WALK, rows))

    def held_after(self, reason, ages):
        source = guildjobs.source_for(classquest.CROSS_ACTION, NAME)
        rows = [
            {
                "command": CROSS,
                "status": "error",
                "age": age,
                "result": result(reason),
            }
            for age in ages
        ]
        return guildjobs.retry_hold(source, CROSS, rows)

    def test_the_busy_refusals_of_one_step_count_as_one(self):
        # Ten asks some 35 seconds apart, as the SQL gives them in whole minutes.
        step = [35 * n // 60 for n in range(10)]
        for reason in bridge.guildroute.CROSS_BUSY_REASONS:
            hold = self.held_after(reason, step)
            self.assertEqual(hold, self.held_after(reason, [0]))
            self.assertEqual(hold.kind, retrygate.BACKOFF)
            self.assertIsNone(
                self.held_after(reason, [retrygate.BASE_MINUTES + n for n in step])
            )
            self.assertEqual(
                self.held_after(reason, [10 * n for n in range(5)]).kind,
                retrygate.GAVE_UP,
            )
        dead = self.held_after("the character is dead", step)
        self.assertEqual(dead.kind, retrygate.GAVE_UP)

    def test_retry_hold_leaves_out_crossing_in_flight_refusals(self):
        source = guildjobs.source_for(classquest.CROSS_ACTION, NAME)
        rows = [
            {
                "id": 200 + i,
                "target_name": NAME,
                "source": source,
                "command": CROSS,
                "status": "error",
                "age": i + 1,
                "result": result(CROSS_FLIGHT),
            }
            for i in range(retrygate.GIVE_UP_AFTER + 2)
        ]
        self.assertIsNone(guildjobs.retry_hold(source, CROSS, rows))


class WalkWaitsForLanding(unittest.TestCase):
    def run_step(self, answers, landings, before=(), called=(), step=None):
        """(walks asked, rows run, sleeps) of a class quest step whose walks get
        `answers` and whose landings are `landings`, one for each wait. `before`
        are the seats a raid had called at its start, `called` those it has
        called at the landing."""
        b = runner()
        b._claims.walks.register(claims.RAID_ORDER, frozenset(before))
        sleeps, ran = [], []
        b._retry_held = mock.AsyncMock(return_value=False)
        b._follow_guild_walk = mock.AsyncMock(side_effect=answers)
        b._wait_landing = mock.AsyncMock(side_effect=landings)
        b._note_job_walk_unsupported = lambda *_a, **_kw: None
        b._note_follow_up = lambda: None

        async def run_row(_step, row, _cap):
            ran.append(row.command)
            return True

        async def sleep(seconds):
            sleeps.append(seconds)

        b._run_step_row = run_row
        insert = mock.Mock(side_effect=range(1, 100))
        with (
            mock.patch.object(bridge, "_insert_job_walk", insert),
            mock.patch.object(bridge, "_memo_delete", lambda *_a: None),
            mock.patch.object(bridge.asyncio, "sleep", sleep),
            mock.patch.object(
                bridge, "_fetch_called_raid_seats", return_value=frozenset(called)
            ),
        ):
            asyncio.run(b._run_job_step(step or walk_step(), CAP))
        self.waits = b._wait_landing.await_args_list
        return insert.call_count, ran, sleeps

    def refused(self, times):
        return [(mock.Mock(state="refused", said=WALK_FLIGHT), 1)] * times

    def test_a_walk_refused_in_flight_is_asked_again_at_the_landing(self):
        arrived = (mock.Mock(state=guildroute.ARRIVED, said="", yards=2.0), 2)
        asked, ran, sleeps = self.run_step(self.refused(1) + [arrived], [True])
        self.assertEqual((asked, ran), (2, ["turnin quest:1525"]))
        # One wait for the landing, however long the flight: no count of fixed ones.
        self.assertEqual(sleeps, [])
        self.assertEqual(self.waits[0].args[0], NAME)

    def test_a_stop_between_two_flights_is_waited_out_as_well(self):
        arrived = (mock.Mock(state=guildroute.ARRIVED, said="", yards=2.0), 3)
        asked, ran, _ = self.run_step(self.refused(2) + [arrived], [True, True])
        self.assertEqual((asked, ran), (3, ["turnin quest:1525"]))
        # Both waits share the one deadline of the step.
        self.assertEqual(self.waits[0].args[1], self.waits[1].args[1])

    def test_a_flight_that_outlasts_the_wait_ends_the_step(self):
        asked, ran, _ = self.run_step(self.refused(1), [False])
        self.assertEqual((asked, ran), (1, []))

    def test_a_seat_called_to_a_raid_in_flight_is_not_asked_again(self):
        asked, ran, _ = self.run_step(self.refused(2), [True, True], called={NAME})
        self.assertEqual((asked, ran), (1, []))

    def test_one_called_while_it_lands_first_is_asked_for_no_walk(self):
        step = dataclasses.replace(walk_step(), lands_first=True)
        asked, ran, _ = self.run_step([], [True], called={NAME}, step=step)
        self.assertEqual((asked, ran), (0, []))

    def test_a_step_planned_for_a_called_seat_goes_on(self):
        arrived = (mock.Mock(state=guildroute.ARRIVED, said="", yards=2.0), 2)
        asked, ran, _ = self.run_step(
            self.refused(1) + [arrived], [True], before={NAME}, called={NAME}
        )
        self.assertEqual((asked, ran), (2, ["turnin quest:1525"]))

    def test_the_call_of_another_seat_changes_nothing(self):
        arrived = (mock.Mock(state=guildroute.ARRIVED, said="", yards=2.0), 2)
        asked, _, _ = self.run_step(
            self.refused(1) + [arrived], [True], called={"Another"}
        )
        self.assertEqual(asked, 2)

    def test_the_asks_are_bounded(self):
        times = bridge.IN_FLIGHT_REASKS + 1
        asked, ran, _ = self.run_step(self.refused(times), [True] * times)
        self.assertEqual((asked, ran), (times, []))


class CrossingWaitsForLanding(unittest.TestCase):
    def test_crossing_refused_in_flight_waits_reclaims_and_succeeds(self):
        b = runner()
        step = cross_step()
        row = step.rows[0]
        sleeps = []
        claims = []
        written = []
        inserts = []
        answers = [
            {"status": "error", "detail": CROSS_FLIGHT},
            {"status": "applied", "detail": "arrived"},
        ]

        async def fake_sleep(seconds):
            sleeps.append(seconds)

        async def fake_claim(name):
            claims.append(name)
            return True

        async def fake_written(name):
            written.append(name)

        async def fake_await(_row_id, _seconds):
            return answers.pop(0)

        def fake_insert(_step, r, _rest, _cap):
            inserts.append(r.command)
            return len(inserts)

        b._claim_boat = fake_claim
        b._boat_row_written = fake_written
        b._await_corps_answer = fake_await

        with (
            mock.patch.object(bridge, "_insert_job_walk", fake_insert),
            mock.patch.object(bridge.asyncio, "sleep", fake_sleep),
        ):
            asyncio.run(b._class_cross_row(step, row, CAP))

        self.assertEqual(len(inserts), 2)
        self.assertEqual(sleeps, [bridge.IN_FLIGHT_WAIT_SECONDS])
        self.assertEqual(claims, [NAME])
        self.assertEqual(written, [NAME, NAME])
        self.assertIn(NAME, b._boats_used())

    def rows_asked(self, detail, on_trip):
        b, step = runner(), cross_step()
        answers = [
            {"status": "error", "detail": detail},
            {"status": "applied", "detail": "arrived"},
        ]
        b._claim_boat = mock.AsyncMock(return_value=True)
        b._boat_row_written = mock.AsyncMock()
        b._await_corps_answer = mock.AsyncMock(side_effect=answers)
        insert = mock.Mock(side_effect=[1, 2])
        with (
            mock.patch.object(bridge, "_insert_job_walk", insert),
            mock.patch.object(bridge.asyncio, "sleep", mock.AsyncMock()),
            mock.patch.object(bridge, "_trip_travellers", lambda: on_trip),
        ):
            asyncio.run(b._class_cross_row(step, step.rows[0], CAP))
        return insert.call_count

    def test_a_busy_head_on_its_trip_asks_again_and_no_other_member(self):
        for detail in (
            "the character is on a walk or held by another job",
            "the character is in combat",
        ):
            self.assertEqual(self.rows_asked(detail, {NAME}), 2)
            self.assertEqual(self.rows_asked(detail, set()), 1)
        for detail in ("the character is dead", "the character is in an instance"):
            self.assertEqual(self.rows_asked(detail, {NAME}), 1)

    def test_crossing_refused_in_flight_stops_if_no_boat_slot_on_reclaim(self):
        b = runner()
        step = cross_step()
        row = step.rows[0]
        sleeps = []
        inserts = []

        async def fake_sleep(seconds):
            sleeps.append(seconds)

        async def fake_claim(_name):
            return False

        async def fake_written(_name):
            pass

        async def fake_await(_row_id, _seconds):
            return {"status": "error", "detail": CROSS_FLIGHT}

        def fake_insert(_step, r, _rest, _cap):
            inserts.append(r.command)
            return len(inserts)

        b._claim_boat = fake_claim
        b._boat_row_written = fake_written
        b._await_corps_answer = fake_await

        with (
            mock.patch.object(bridge, "_insert_job_walk", fake_insert),
            mock.patch.object(bridge.asyncio, "sleep", fake_sleep),
        ):
            asyncio.run(b._class_cross_row(step, row, CAP))

        self.assertEqual(len(inserts), 1)
        self.assertEqual(sleeps, [bridge.IN_FLIGHT_WAIT_SECONDS])
        self.assertNotIn(NAME, b._boats_used())


if __name__ == "__main__":
    unittest.main()
