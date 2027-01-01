"""The class window: a class quest step too far for the ordinary gap (#4431).

Two families' tanks and healers owed class quests whose givers stood 4,000 to
6,600 yards away, and every pass held them as too far. The yards and minutes
below are from a read of the dev realm's log and tables; the names are invented.
"""

import types
import unittest
from unittest import mock

import campaignplan
import campaignqueue
import classquest
import classwindow
import familyclass
import guildjobs
import headtrip
import spirerun
import townerrand
from test_classquest_item_start import book
from test_familyclass import CAP, bridge, member, recent_walk

MINUTE = 60
# A hand-in 4,465 yards off, seen after a dungeon run on the giver's land.
HAND_IN_YARDS = 4465.0
# A giver 4,973 yards off, after a raid order without a quorum.
GIVER_YARDS = 4973.0
FAR = dict(x=-4633.5 + HAND_IN_YARDS, y=-932.0)


def quorum_window(minutes):
    return classwindow.Window(classwindow.NO_QUORUM, minutes * MINUTE)


RUN_WINDOW = classwindow.Window(classwindow.AFTER_RUN, 30 * MINUTE)


def last(**over):
    row = dict(
        status="done", finished_at=1000.0, cleared=0, entered=0, quorum_ended_at=940.0
    )
    row.update(over)
    return spirerun.last_of(row)


def trip(name="Seatone", kind=classwindow.AFTER_RUN, until=1600.0):
    return classwindow.Trip(name, "Boss", kind, until, 50.0)


def move(**over):
    return campaignqueue.Move(
        **{
            "start": 7,
            "keyword": "dire-maul-west-north",
            "wanted": 9,
            "order_source": campaignplan.SOURCE,
            "why": "starting",
            **over,
        }
    )


class WhenAWindowIsOpen(unittest.TestCase):
    def test_a_missed_quorum_opens_it_until_the_next_order_may_be_written(self):
        window = classwindow.no_quorum(last(), 940.0 + 30 * MINUTE)
        self.assertEqual(window.kind, classwindow.NO_QUORUM)
        self.assertEqual(window.left, 60 * MINUTE)
        self.assertIsNone(classwindow.no_quorum(last(), 940.0 + 90 * MINUTE))

    def test_any_other_end_of_a_raid_opens_none(self):
        for over in (
            {"cleared": 1},
            {"entered": 1},
            {"quorum_ended_at": None},
            {"status": "cancelled"},
        ):
            with self.subTest(over=over):
                self.assertIsNone(classwindow.no_quorum(last(**over), 1100.0))
        self.assertIsNone(classwindow.no_quorum(None, 1100.0))

    def test_a_finished_run_opens_half_an_hour_once_in_four_hours(self):
        self.assertEqual(classwindow.after_run(60, []), RUN_WINDOW)
        self.assertEqual(classwindow.after_run(60, [240]), RUN_WINDOW)
        self.assertIsNone(classwindow.after_run(60, [900, 239]))

    def test_the_three_measured_gaps_after_a_run_open_it(self):
        # The family stood on the giver's land 230, 42 and 71 minutes after its
        # last run had ended.
        for minutes in (230, 42, 71):
            with self.subTest(minutes=minutes):
                self.assertEqual(
                    classwindow.after_run(minutes * MINUTE, []), RUN_WINDOW
                )

    def test_a_run_that_ended_long_ago_or_is_not_read_opens_none(self):
        self.assertIsNone(classwindow.after_run(240 * MINUTE + 1, []))
        self.assertIsNone(classwindow.after_run(None, []))

    def test_a_raid_or_a_persons_order_goes_first(self):
        planned = {"keyword": "dire-maul-west-north", "source": "overseer:planner"}
        self.assertEqual(classwindow.ordered_first([planned]), "")
        self.assertEqual(classwindow.ordered_first(None), "")
        raid = {"keyword": "ubrs", "source": "overseer:spire"}
        self.assertIn("raid", classwindow.ordered_first([raid, planned]))
        typed = {"keyword": "dire-maul-west-north", "source": "web:overseer"}
        self.assertIn("a person", classwindow.ordered_first([typed]))

    def test_a_raid_behind_a_dungeon_order_does_not_close_it(self):
        # Two of the three measured hand-ins stood in such a queue: the raid
        # order waits hours for the dungeon order's last run.
        planned = {"keyword": "dire-maul-west-north", "source": "overseer:planner"}
        raid = {"keyword": "ubrs", "source": "overseer:spire"}
        self.assertEqual(classwindow.ordered_first([planned, raid]), "")
        typed = {"keyword": "ubrs", "source": "web:overseer"}
        self.assertIn("a person", classwindow.ordered_first([planned, typed]))


class WhatFits(unittest.TestCase):
    def test_the_measured_hand_in_fits_the_half_hour(self):
        # 4,465 yards at 5 a second with a third for bends is 19.8 minutes.
        self.assertEqual(
            int(classwindow.trip_seconds(HAND_IN_YARDS, RUN_WINDOW)), 5 * 60 + 1190
        )
        self.assertEqual(classwindow.refusal(HAND_IN_YARDS, RUN_WINDOW), "")

    def test_the_way_back_counts_after_a_missed_quorum(self):
        # 4,973 yards: 22.1 minutes each way and five for the talk.
        self.assertEqual(classwindow.refusal(GIVER_YARDS, quorum_window(50)), "")
        why = classwindow.refusal(GIVER_YARDS, quorum_window(49))
        self.assertIn("49 minutes there and back", why)
        self.assertIn("has 49 left", why)

    def test_a_way_that_is_too_long_for_the_half_hour_is_named(self):
        why = classwindow.refusal(9711.0, RUN_WINDOW)
        self.assertIn("9711 yards", why)
        self.assertNotIn("back", why)


class TheFamilyStep(unittest.TestCase):
    def step(self, **over):
        return guildjobs.class_step(member(**over), book(), [], CAP)

    def test_a_far_giver_is_walked_to_in_a_window_and_not_without_one(self):
        step, _doing, note = self.step(**FAR)
        self.assertIsNone(step)
        self.assertIn("too far for the gap between runs", note)
        step, _doing, _note = self.step(class_window=RUN_WINDOW, **FAR)
        self.assertEqual([r.command for r in step.rows], ["take quest:1645"])
        self.assertIsNotNone(step.walk)

    def test_a_window_that_is_nearly_over_starts_nothing(self):
        step, _doing, note = self.step(class_window=quorum_window(20), **FAR)
        self.assertIsNone(step)
        self.assertIn("has 20 left", note)

    def test_the_ordinary_walk_and_its_two_hours_are_as_before(self):
        near = dict(x=-4633.5 + 2000.0, y=-932.0, class_window=quorum_window(1))
        self.assertIsNotNone(self.step(**near)[0])
        _step, _doing, note = guildjobs.class_step(
            member(class_window=RUN_WINDOW, **FAR), book(), [recent_walk(100)], CAP
        )
        self.assertIn("one per 120 minutes", note)

    def test_the_far_givers_ground_is_read_before_the_walk(self):
        spot = classquest.Spawn(guid=1, entry=1, map_id=0, x=-4633.5, y=-932.0)
        for window, read in (
            (None, False),
            (RUN_WINDOW, True),
            (quorum_window(5), False),
        ):
            with self.subTest(window=window):
                m = member(class_window=window, **FAR)
                self.assertIs(familyclass.needs_ground_read(m, spot), read)

    def test_a_hunt_and_another_land_stay_out_of_the_window(self):
        m = member(class_window=quorum_window(90), **FAR)
        hunt = classquest.Move(kind=classquest.HUNT, quest=1)
        self.assertEqual(familyclass.holds(m, hunt, []), familyclass.NOT_A_GAP_STEP)
        spot = classquest.Spawn(guid=1, entry=1, map_id=1, x=0.0, y=0.0)
        there = classquest.Move(kind=classquest.TAKE, quest=1, spot=spot)
        self.assertIn("another map", familyclass.holds(m, there, []))


class TheTownErrandYields(unittest.TestCase):
    def test_only_a_follower_with_room_and_a_window_is_let_go(self):
        free = classwindow.free_of_errand
        self.assertTrue(free(member(class_window=RUN_WINDOW, free_slots=8), "Boss"))
        self.assertFalse(free(member(class_window=RUN_WINDOW, free_slots=7), "Boss"))
        self.assertFalse(free(member(class_window=RUN_WINDOW, free_slots=None), "Boss"))
        self.assertFalse(free(member(class_window=None, free_slots=20), "Boss"))
        self.assertFalse(free(member(class_window=RUN_WINDOW, free_slots=20), "Dwarf"))


class Rows:
    """A cursor that answers by what the statement reads."""

    def __init__(self, spire=None, run_age=None, trip_row=None, roster=True):
        self.spire, self.run_age = spire, run_age
        self.trip_row, self.roster = trip_row, roster
        self.asked = []

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def cursor(self):
        return self

    def execute(self, sql, args=()):
        self.asked.append((sql, args))

    def fetchall(self):
        return []

    def fetchone(self):
        sql = self.asked[-1][0]
        if sql == spirerun.LAST_SQL:
            return self.spire
        if sql == bridge._LAST_RUN_AGE_SQL:
            return None if self.run_age is None else {"age": self.run_age}
        if sql == classwindow.TRIP_ROW_SQL:
            return self.trip_row
        if "FROM overseer_snapshot" in sql:
            return {"guid": 7, "group_leader": 3, "leader_name": "Boss", "age": 4}
        if "FROM overseer_roster" in sql:
            return {"yes": 1} if self.roster else None
        raise AssertionError(sql)


class BridgeTest(unittest.TestCase):
    def setUp(self):
        for name in ("_CLASS_OPEN", "_CLASS_TRIPS"):
            patch = mock.patch.dict(getattr(bridge, name), clear=True)
            patch.start()
            self.addCleanup(patch.stop)

    def database(self, **rows):
        cur = Rows(**rows)
        patch = mock.patch.object(bridge, "_connect", lambda: cur)
        patch.start()
        self.addCleanup(patch.stop)
        return cur


class TheBridgeReadsTheWindows(BridgeTest):
    def windows(self, jobs=None, pending=(), recent=(), called=(), **rows):
        self.database(**rows)
        rows = [dict({"status": "queued"}, **r, family="Boss") for r in pending]
        seats = mock.Mock(side_effect=lambda: frozenset(called))
        with (
            mock.patch.object(bridge, "_fetch_queue_rows", return_value=rows),
            mock.patch.object(bridge, "_fetch_called_raid_seats", seats),
        ):
            return bridge._class_windows(
                {"Boss": {"Boss", "Dwarf"}},
                {"Boss": jobs or {"Boss": "quest", "Dwarf": "town run"}},
                recent,
            )

    def test_after_a_run_and_after_a_missed_quorum(self):
        self.assertEqual(self.windows(run_age=90), {"Boss": RUN_WINDOW})
        now = bridge.time.time()
        spire = dict(
            status="done",
            finished_at=now - 50,
            cleared=0,
            entered=0,
            replaced=0,
            quorum_ended_at=now - 60,
        )
        window = self.windows(spire=spire, run_age=90)["Boss"]
        self.assertEqual(window.kind, classwindow.NO_QUORUM)
        self.assertAlmostEqual(window.left, 89 * MINUTE, delta=5)

    def test_a_family_whose_head_is_on_its_own_trip_has_none(self):
        now = bridge.time.time()
        for trip, windows in (
            (headtrip.Trip("Boss", "Boss", now - 60), {}),
            (headtrip.Trip("Boss", "Boss", now - 60, ended=now), {"Boss": RUN_WINDOW}),
            (headtrip.Trip("Other", "Other", now - 60), {"Boss": RUN_WINDOW}),
        ):
            with (
                self.subTest(trip.name),
                mock.patch.object(bridge, "_HEAD_TRIPS", (trip,)),
            ):
                self.assertEqual(self.windows(run_age=90), windows)

    def test_a_head_that_goes_first_is_asked_without_a_clock(self):
        due = {"Boss": headtrip.Due("Boss", bridge.time.time(), ready=True)}
        written = mock.Mock()
        with (
            mock.patch.object(bridge, "_HEAD_TRIPS", ()),
            mock.patch.object(bridge, "_HEAD_TRIP_DUE", due),
            mock.patch.object(bridge, "_HEAD_TRIP_HELD", {}),
            mock.patch.object(bridge, "_memo_upsert", written),
        ):
            self.assertEqual(self.windows(run_age=90), {})
        written.assert_not_called()

    def test_a_family_on_a_run_or_a_raid_has_none(self):
        for job in ("dungeon:dire-maul-west-north", "raid:ubrs"):
            with self.subTest(job=job):
                self.assertEqual(self.windows(jobs={"Boss": job}, run_age=90), {})

    def test_a_waiting_raid_order_closes_it(self):
        raid = {"keyword": "ubrs", "source": "overseer:spire"}
        self.assertEqual(self.windows(pending=[raid], run_age=90), {})

    def test_a_raid_that_only_gathers_closes_it(self):
        """From the order's first minute, for its own family and for a family of
        which another one's raid has called a seat."""
        raid = {"keyword": "moltencore", "source": "overseer:x", "status": "active"}
        self.assertEqual(self.windows(pending=[raid], run_age=90), {})
        for called, windows in (
            ({"Dwarf"}, {}),
            ({"Boss"}, {}),
            ({"Stranger"}, {"Boss": RUN_WINDOW}),
        ):
            with self.subTest(called=called):
                self.assertEqual(self.windows(called=called, run_age=90), windows)

    def test_a_class_walk_of_the_family_closes_the_half_hour(self):
        self.assertEqual(self.windows(recent=[recent_walk(200)], run_age=90), {})
        other = [recent_walk(200, name="Stranger")]
        self.assertEqual(self.windows(recent=other, run_age=90), {"Boss": RUN_WINDOW})

    def test_an_unread_table_is_no_window(self):
        def broken():
            raise bridge.pymysql.err.OperationalError(2006, "gone")

        with (
            mock.patch.object(bridge, "_connect", broken),
            mock.patch.object(bridge, "_fetch_queue_rows", return_value=[]),
            self.assertLogs(bridge.log, "ERROR"),
        ):
            self.assertEqual(bridge._class_windows({"Boss": {"Boss"}}, {}, []), {})

    def test_a_window_that_throws_leaves_the_pass_its_plan(self):
        for broken in ("ordered_first", "after_run"):
            with (
                self.subTest(broken=broken),
                mock.patch.object(classwindow, broken, side_effect=TypeError("odd")),
                self.assertLogs(bridge.log, "ERROR"),
            ):
                near = member(name="Dwarf", follows=True, free_slots=9)
                idle, _holds = self.state(near, errands=())
                self.assertEqual([m.name for m in idle], ["Dwarf", "Boss"])
                self.assertEqual([m.class_window for m in idle], [None, None])
                plan = guildjobs.plan(
                    [], classes=book(), family_members=idle, now=1000.0, far_slots=None
                )
                self.assertIn("Dwarf", [s.holder for s in plan.steps])

    def state(self, m, errands=("Dwarf", "Boss"), leader_map=0):
        self.database(run_age=90)
        roster = [
            {"name": "Dwarf", "family": "Boss", "job": "town run"},
            {"name": "Boss", "family": "Boss", "job": "town run"},
        ]
        with (
            mock.patch.object(bridge, "_fetch_queue_roster", return_value=roster),
            mock.patch.object(bridge, "_fetch_queue_rows", return_value=[]),
            mock.patch.object(bridge, "_errand_names", return_value=set(errands)),
            mock.patch.dict("os.environ", {"FAMILY_INDIVIDUAL": "Boss"}),
        ):
            head = member(name="Boss", map_id=leader_map)
            return bridge._family_class_state(
                {"family_members": [m, head], "recent": []}
            )

    def test_a_member_on_another_land_than_its_leader_has_no_window(self):
        # The module hearths such a follower to its leader at once.
        m = member(free_slots=8, follows=True, **FAR)
        idle, _holds = self.state(m, errands=(), leader_map=1)
        self.assertEqual(
            [(i.name, i.class_window) for i in idle],
            [("Dwarf", None), ("Boss", RUN_WINDOW)],
        )

    def reaches(self, leave, failed):
        near = member(name="Dwarf", free_slots=8, follows=True, **FAR)
        with (
            mock.patch.object(bridge, "_crossing_leave_supported", return_value=leave),
            mock.patch.object(bridge, "_casts_failed", return_value=failed) as casts,
        ):
            (dwarf,), _holds = self.state(near)
        return dwarf.crossing_leave, dwarf.cast_failed, casts.call_count

    def test_the_leave_and_a_failed_cast_reach_the_member(self):
        self.assertEqual(self.reaches(True, {"Dwarf"}), (True, True, 1))
        self.assertEqual(self.reaches(True, set()), (True, False, 1))
        self.assertEqual(self.reaches(False, {"Dwarf"}), (False, False, 0))

    def test_a_follower_with_room_is_planned_although_the_errand_stands(self):
        idle, holds = self.state(member(free_slots=8, follows=True, **FAR))
        self.assertEqual([m.name for m in idle], ["Dwarf"])
        self.assertEqual(idle[0].class_window, RUN_WINDOW)
        self.assertNotIn("Dwarf", holds)
        idle, holds = self.state(member(free_slots=3, follows=True, **FAR))
        self.assertEqual(idle, [])
        self.assertEqual(holds["Dwarf"], "the member is on a town errand")


class TheTrip(BridgeTest):
    def set_off(self):
        m = member(class_window=RUN_WINDOW, free_slots=9, **FAR)
        bridge._CLASS_OPEN["Dwarf"] = bridge._ClassOpen(RUN_WINDOW, "Boss", m, True)
        step, _doing, _note = guildjobs.class_step(m, book(), [], CAP)
        now = bridge.time.monotonic()
        with self.assertLogs(bridge.log, "INFO") as said:
            bridge._note_class_trip(step)
        self.assertIn("it is given 24 minutes", said.output[0])
        return bridge._CLASS_TRIPS["Dwarf"].until - now

    def test_it_lasts_as_long_as_the_way_takes(self):
        self.assertAlmostEqual(self.set_off(), 5 * 60 + 1190, delta=1)

    def test_it_ends_on_the_clock_that_is_asked(self):
        """The end is monotonic, the start an epoch second for the rows it asks."""
        after = bridge.time.monotonic() + classwindow.AFTER_RUN_SECONDS + 5
        wall = bridge.time.time()
        self.set_off()
        self.assertAlmostEqual(bridge._CLASS_TRIPS["Dwarf"].began, wall, delta=5)
        self.assertEqual(bridge._class_trip_names(["Dwarf"]), {"Dwarf"})
        with mock.patch.object(bridge.time, "monotonic", return_value=after):
            self.assertEqual(bridge._class_trip_names(["Dwarf"]), set())

    def test_a_step_with_no_window_is_no_trip(self):
        step, _doing, _note = guildjobs.class_step(member(), book(), [], CAP)
        bridge._note_class_trip(step)
        self.assertEqual(bridge._CLASS_TRIPS, {})

    def held(self, row, **over):
        self.database(trip_row=row)
        return bridge._class_trip_withholds(["Dwarf", "Boss"], move(**over))

    def test_the_planners_run_waits_and_says_for_whom_and_how_long(self):
        self.set_off()
        walking = {"source": "guildjobs:classquest-walk:Dwarf", "status": "verifying"}
        why = self.held(walking)
        self.assertIn("Dwarf on a class quest step", why)
        self.assertIn("at most 25 more minute(s)", why)

    def test_a_raid_and_an_ordered_run_never_wait(self):
        self.set_off()
        self.assertEqual(self.held(None, keyword="ubrs"), "")
        for source in ("web:overseer", ""):
            self.assertEqual(self.held(None, order_source=source), "")

    def test_a_run_the_overseer_wrote_by_itself_waits(self):
        self.set_off()
        self.assertNotEqual(self.held(None, order_source="overseer:idle-quest"), "")

    def test_a_failed_walk_and_the_givers_answer_end_it(self):
        for row in (
            {"source": "guildjobs:classquest-walk:Dwarf", "status": "error"},
            {"source": "guildjobs:classquest-walk:Dwarf", "status": "unchanged"},
            {"source": "guildjobs:classquest:Dwarf", "status": "delivered"},
        ):
            with self.subTest(row=row):
                self.set_off()
                self.assertEqual(self.held(row), "")
                self.assertEqual(bridge._CLASS_TRIPS, {})

    def test_a_trip_that_cannot_be_noted_or_read_is_no_trip(self):
        m = member(class_window=RUN_WINDOW, free_slots=9, **FAR)
        bridge._CLASS_OPEN["Dwarf"] = bridge._ClassOpen(RUN_WINDOW, "Boss", m, True)
        step, _doing, _note = guildjobs.class_step(m, book(), [], CAP)
        with (
            mock.patch.object(
                classwindow, "trip_seconds", side_effect=TypeError("odd")
            ),
            self.assertLogs(bridge.log, "ERROR"),
        ):
            bridge._note_class_trip(step)
        self.assertEqual(bridge._CLASS_TRIPS, {})
        self.set_off()
        with (
            mock.patch.object(classwindow, "over", side_effect=TypeError("odd")),
            self.assertLogs(bridge.log, "ERROR"),
        ):
            self.assertEqual(self.held(None), "")

    def test_after_a_missed_quorum_the_way_back_is_waited_for_too(self):
        answered = {"source": "guildjobs:classquest:Seatone", "status": "delivered"}
        back = trip(kind=classwindow.NO_QUORUM)
        self.assertFalse(classwindow.over(back, answered))
        self.assertTrue(classwindow.over(trip(), answered))
        self.assertFalse(classwindow.over(trip(), None))

    def test_a_trip_past_its_time_holds_nothing(self):
        self.assertEqual(classwindow.under_way([trip()], ["Seatone"], 1600.0), [])
        self.assertEqual(classwindow.under_way([trip()], ["Seatone"], 1599.0), [trip()])

    def test_the_queue_writes_no_dungeon_job_while_it_lasts(self):
        bridge._CLASS_TRIPS["Dwarf"] = trip("Dwarf", until=float("inf"))
        bridge._CLASS_TRIPS["Dwarf"] = trip(
            "Dwarf", until=bridge.time.monotonic() + 600
        )
        self.database(trip_row=None)
        with mock.patch.object(bridge, "_drive_dungeon") as drive:
            said = bridge._apply_queue_move(move(), ["Dwarf", "Boss"], "Boss")
        drive.assert_not_called()
        self.assertTrue(said.startswith("withheld: class window: Dwarf"), said)


class TheWalkIsWritten(BridgeTest):
    COMMAND = "walk-to-spawn creature:81163 max:20000"

    def held(self, source, roster=True):
        cur = self.database(roster=roster)
        with (
            mock.patch.object(bridge, "_FOLLOWERS", bridge.followhold.Holds()),
            self.assertLogs(bridge.log, "INFO"),
        ):
            return bridge._held_as_follower(cur, "Dwarf", self.COMMAND, source)

    def test_a_family_followers_class_walk_is_no_longer_dropped(self):
        self.assertFalse(self.held("guildjobs:classquest-walk:Dwarf"))

    def test_a_guild_seats_class_walk_and_any_other_walk_are_held_as_before(self):
        self.assertTrue(self.held("guildjobs:classquest-walk:Dwarf", roster=False))
        self.assertTrue(self.held("guildjobs:gather-walk:Dwarf"))


class TheErrandLeavesItAlone(BridgeTest):
    def test_a_member_on_its_trip_is_left_out_of_the_gathering(self):
        bridge._CLASS_TRIPS["Dwarf"] = trip(
            "Dwarf", until=bridge.time.monotonic() + 600
        )
        away = bridge._class_trip_names(["Dwarf", "Boss"])
        state = townerrand.leave_out(townerrand.State(), away)
        self.assertEqual(
            townerrand.active_members(["Dwarf", "Boss"], state.left_out), ["Boss"]
        )

    def test_the_step_starts_while_the_errand_stands_only_for_who_was_freed(self):
        m = member(class_window=RUN_WINDOW, **FAR)
        step, _doing, _note = guildjobs.class_step(m, book(), [], CAP)
        for freed, started in ((True, 1), (False, 0)):
            with self.subTest(freed=freed):
                bridge._CLASS_OPEN["Dwarf"] = bridge._ClassOpen(
                    RUN_WINDOW, "Boss", m, freed
                )
                pass_ = types.SimpleNamespace(
                    _guild_run_names=(),
                    _job_steps={},
                    _mail_walk_tasks=set(),
                    _mail_walk_task_done=None,
                    _run_job_step=mock.Mock(),
                )
                plan = types.SimpleNamespace(steps=[step], boat_standby=())
                with (
                    mock.patch.object(bridge, "_errand_names", return_value={"Dwarf"}),
                    mock.patch.object(bridge, "_shadow_class_step"),
                    mock.patch.object(bridge.asyncio, "create_task"),
                ):
                    count = bridge.Bridge._start_guild_job_steps(
                        pass_, plan, 0.0, CAP, True
                    )
                self.assertEqual(count, started)
                self.assertEqual(set(pass_._job_steps), {"Dwarf"} if freed else set())
                self.assertEqual(
                    set(bridge._CLASS_TRIPS), {"Dwarf"} if freed else set()
                )
                bridge._CLASS_TRIPS.clear()


if __name__ == "__main__":
    unittest.main()
