"""A follower hands a finished class quest in across the sea (#4431).

After a raid order without a quorum the family has 90 minutes. A follower whose
finished quest ends on the other continent crosses with a leave in minutes,
hands it in and comes home by hearthstone. The world rows are Call of Air's
(quest 1531, ender 5905 on Kalimdor), as test_classquest_late_handins reads them.
"""

import dataclasses
import unittest
from unittest import mock

import classquest
import classwindow
import familyclass
import guildjobs
import guildroute
import test_classquest_late_handins as late
from test_familyclass import bridge

CAP = guildroute.FAR_WALK_YARDS
MINUTE = 60
AIR = late.CALL_OF_AIR
# Beside a Horde landing of the Eastern Kingdoms (Grom'gol).
AT_THE_PIER = (late.EASTERN, -12400.0, 150.0)
# The far landing of the Horde on Kalimdor is Orgrimmar's, 7,061 yards from the
# ender: 30 minutes of crossing, 31 of walk and five for the talk.
NEEDS_MINUTES = 67


def window(minutes, kind=classwindow.NO_QUORUM):
    return classwindow.Window(kind, minutes * MINUTE)


class CrossingTest(unittest.TestCase):
    plan = late.LateHandIns.plan

    @classmethod
    def setUpClass(cls):
        late.LateHandIns.setUpClass.__func__(cls)

    def seat(self, status=late.COMPLETE, where=AT_THE_PIER, **over):
        _plan, book, m = self.plan(
            (late.SHAMAN, 2, where),
            {AIR: status} if status else {},
            done=(late.CALL_OF_WATER,),
        )
        base = dict(
            role=guildjobs.FAMILY,
            follows=True,
            individual_class_walk=True,
            crossing_leave=True,
            class_window=window(80),
            free_slots=9,
            home_map=late.EASTERN,
        )
        base.update(over)
        return dataclasses.replace(m, **base), book

    def step(self, recent=(), **over):
        m, book = self.seat(**over)
        step, _doing, note = guildjobs.class_step(m, book, recent, CAP)
        return step, note


class TheStep(CrossingTest):
    def test_it_crosses_with_a_leave_hands_in_and_hearths_home(self):
        step, _note = self.step()
        commands = [(r.kind, r.command.split(" max:")[0]) for r in step.rows]
        self.assertEqual(
            commands,
            [
                ("job", "cross-to-map map:1 leave:80"),
                ("job", "walk-to-spawn creature:21167"),
                ("quest", "turnin quest:1531"),
                ("hearth", "use"),
            ],
        )
        self.assertIsNone(step.walk)

    def test_the_leave_never_passes_the_window_or_the_modules_ninety(self):
        self.assertEqual(classwindow.leave_minutes(window(69.9)), 69)
        self.assertEqual(classwindow.leave_minutes(window(90)), 90)
        self.assertEqual(classwindow.leave_minutes(window(200)), 90)

    def test_it_starts_only_while_the_whole_trip_fits(self):
        self.assertIsNotNone(self.step(class_window=window(NEEDS_MINUTES))[0])
        step, note = self.step(class_window=window(NEEDS_MINUTES - 1))
        self.assertIsNone(step)
        self.assertIn("66 minutes there and home, and the window has 66 left", note)

    def test_the_gap_after_a_run_is_no_time_for_the_sea(self):
        for gap in (None, window(90, classwindow.AFTER_RUN)):
            with self.subTest(gap=gap):
                step, note = self.step(class_window=gap)
                self.assertIsNone(step)
                self.assertIn("only the wait after a missed quorum", note)

    def test_an_older_module_is_never_asked(self):
        step, note = self.step(crossing_leave=False)
        self.assertIsNone(step)
        self.assertIn(familyclass.NOT_A_GAP_STEP, note)

    def test_a_leader_and_a_linked_follower_stay(self):
        for over in ({"follows": False}, {"individual_class_walk": False}):
            with self.subTest(over=over):
                step, note = self.step(**over)
                self.assertIsNone(step)
                self.assertIn("no follower that may leave", note)

    def test_it_stays_when_its_stone_does_not_bring_it_home(self):
        used = guildjobs.Recent(
            name="Seatone", action="hearth", age_minutes=20, status="applied"
        )
        for over in (
            {"home_map": late.KALIMDOR},
            {"home_map": None},
            {"recent": [used]},
        ):
            with self.subTest(over=over):
                step, note = self.step(**over)
                self.assertIsNone(step)
                self.assertIn("hearthstone does not bring it home", note)

    def test_it_stays_far_from_the_pier_and_after_a_young_crossing(self):
        step, note = self.step(where=(late.EASTERN, -4700.0, -950.0))
        self.assertIsNone(step)
        self.assertIn("too far from its boat", note)
        crossed = guildjobs.Recent(
            name="Seatone",
            action=classquest.CROSS_ACTION,
            age_minutes=5,
            status="error",
            command="cross-to-map map:1 leave:80",
            dest=late.KALIMDOR,
        )
        step, note = self.step(recent=[crossed])
        self.assertIsNone(step)
        self.assertIn("last crossing is young", note)

    def test_a_quest_not_finished_is_no_reason_to_cross(self):
        self.assertIsNone(self.step(status=late.INCOMPLETE)[0])
        step, note = self.step(status=None)
        self.assertIsNone(step)
        self.assertIn(familyclass.NOT_A_GAP_STEP, note)

    def test_it_does_not_cross_for_a_way_ashore_that_has_killed_it(self):
        with mock.patch.object(guildjobs, "deadly_way_note", return_value="deadly"):
            step, note = self.step()
        self.assertIsNone(step)
        self.assertIn("cannot hand in at once when it lands", note)

    def test_a_raid_seats_crossing_has_no_leave(self):
        step, _note = self.step(role=guildjobs.RAIDER)
        self.assertEqual(step.rows[0].command, "cross-to-map map:1")

    def test_the_row_is_read_back_as_a_crossing_to_that_map(self):
        for command, there in (
            ("cross-to-map map:1 leave:80", 1),
            ("cross-to-map map:1", 1),
            ("cross-to-map map:1 more", 0),
        ):
            with self.subTest(command=command):
                self.assertEqual(guildjobs._cross_dest_of(command), there)


class ThePlan(CrossingTest):
    def commands(self, danger):
        m, book = self.seat()
        plan = guildjobs.plan(
            [],
            classes=book,
            family_members=[m],
            family_danger=danger,
            now=1000.0,
            far_slots=None,
            cross_slots=2,
            cap=CAP,
        )
        return [r.command for s in plan.steps for r in s.rows], plan

    def test_the_family_member_is_planned_the_crossing(self):
        commands, _plan = self.commands({"Seatone": 40})
        self.assertEqual(commands[:1], ["cross-to-map map:1 leave:80"])

    def test_ground_that_is_not_read_or_too_strong_holds_it(self):
        for danger in ({}, {"Seatone": 65}):
            with self.subTest(danger=danger):
                self.assertEqual(self.commands(danger)[0], [])

    def test_the_enders_ground_is_the_one_that_is_read(self):
        m, book = self.seat()
        with mock.patch.object(bridge, "_gather_danger", return_value=41) as ground:
            self.assertEqual(bridge._family_danger([m], book, []), {"Seatone": 41})
        ground.assert_called_once_with(1, -5217.65, -2788.99)


class TheTripAcross(CrossingTest):
    def setUp(self):
        for name in ("_CLASS_OPEN", "_CLASS_TRIPS"):
            patch = mock.patch.dict(getattr(bridge, name), clear=True)
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_planner_waits_for_the_whole_leave(self):
        m, book = self.seat()
        step, _doing, _note = guildjobs.class_step(m, book, [], CAP)
        bridge._CLASS_OPEN[m.name] = bridge._ClassOpen(m.class_window, "Boss", m, True)
        with mock.patch.object(bridge.time, "monotonic", return_value=100.0):
            bridge._note_class_trip(step)
        trip = bridge._CLASS_TRIPS[m.name]
        self.assertEqual(trip.until, 100.0 + 80 * MINUTE)

    def test_it_ends_with_a_refused_crossing_or_the_hearth_home(self):
        trip = classwindow.Trip("Seatone", "Boss", classwindow.NO_QUORUM, 9e9, 0.0)
        for source, status, ended in (
            ("classquest-cross", "error", True),
            ("classquest-cross", "unchanged", True),
            ("classquest-cross", "applied", False),
            ("classquest-walk", "verifying", False),
            ("classquest", "delivered", False),
            ("hearth", "applied", True),
            ("hearth", "error", False),
        ):
            row = {"source": "guildjobs:%s:Seatone" % source, "status": status}
            with self.subTest(row=row):
                self.assertIs(classwindow.over(trip, row), ended)

    def test_the_trips_rows_are_read_by_the_sources_the_step_writes(self):
        m, book = self.seat()
        step, _doing, _note = guildjobs.class_step(m, book, [], CAP)
        bridge._CLASS_TRIPS[m.name] = classwindow.Trip(
            m.name, "Boss", classwindow.NO_QUORUM, float("inf"), 0.0
        )
        cur = mock.MagicMock()
        cur.fetchone.return_value = None
        conn = mock.MagicMock()
        conn.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
        with mock.patch.object(bridge, "_connect", return_value=conn):
            bridge._class_trips_now([m.name])
        _sql, args = cur.execute.call_args.args
        # A druid's teleport is no row of a shaman's step (test_classwindow_glade).
        teleport = guildjobs.source_for(classquest.MOONGLADE_ACTION, m.name)
        self.assertEqual({r.source for r in step.rows} | {teleport}, set(args[1:-1]))


class TheModuleIsAsked(unittest.TestCase):
    def read(self, row=None, error=None):
        cur = mock.MagicMock()
        cur.fetchone.return_value = row
        cur.execute.side_effect = error
        conn = mock.MagicMock()
        conn.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
        with mock.patch.object(bridge, "_connect", return_value=conn):
            return bridge._crossing_leave_supported()

    def test_only_the_build_fact_opens_the_sea(self):
        self.assertTrue(self.read({"value": "leave"}))
        self.assertFalse(self.read(None))
        self.assertFalse(self.read({"value": ""}))
        with self.assertLogs(bridge.log, "ERROR"):
            self.assertFalse(self.read(error=TypeError("odd")))


if __name__ == "__main__":
    unittest.main()
