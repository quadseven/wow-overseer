"""A follower druid does its class quest in Moonglade inside a window (#4431).

Its own Teleport: Moonglade carries a leave, so the module does not hearth it
after its leader; it takes the quest, hears the spirit out, hands it in, takes
the next one and comes home by its stone, or the module fetches it.
"""

import asyncio
import dataclasses
import unittest
from unittest import mock

import classquest
import classwindow
import familyclass
import guildjobs
from test_classquest_talk import BACK, BEAR_QUEST, COMMAND, book, druid
from test_guildsocial_bridge import bridge

EASTERN = 0
MINUTE = 60
KEEPER_WALK = "walk-to-spawn creature:42334"
SPIRIT_WALK = "walk-to-spawn creature:42356 near:4"
TELEPORT = str(classquest.MOONGLADE_SPELL)


def window(minutes, kind=classwindow.NO_QUORUM):
    return classwindow.Window(kind, minutes * MINUTE)


def seat(status=0, **over):
    base = dict(
        role=guildjobs.FAMILY,
        follows=True,
        individual_class_walk=True,
        crossing_leave=True,
        class_window=window(80),
        known=frozenset({classquest.MOONGLADE_SPELL}),
        map_id=EASTERN,
        x=-10000.0,
        y=100.0,
        zone_id=12,
        home_map=EASTERN,
    )
    base.update(over)
    return druid(status, **base)


def hearthed(age=5):
    return guildjobs.Recent(
        name="Mosshoof", action="hearth", age_minutes=age, status="applied"
    )


class GladeTest(unittest.TestCase):
    def step(self, status=0, recent=(), **over):
        step, _doing, note = guildjobs.class_step(
            seat(status, **over), book(), list(recent), 20000.0
        )
        return step, note

    def commands(self, step):
        self.assertIsNone(step.walk)
        return [r.command.split(" max:")[0] for r in step.rows]


class TheErrand(GladeTest):
    def test_the_whole_visit_is_one_step(self):
        step, _note = self.step()
        cast, *rest = self.commands(step)
        self.assertRegex(cast, r"^18960 leave:\d+$")
        self.assertEqual(
            rest,
            [
                KEEPER_WALK,
                "take quest:%d" % BEAR_QUEST,
                SPIRIT_WALK,
                COMMAND,
                KEEPER_WALK,
                "turnin quest:%d" % BEAR_QUEST,
                "take quest:%d" % BACK,
                "use",
            ],
        )
        self.assertEqual((step.rows[0].kind, step.rows[-1].kind), ("cast", "hearth"))

    def test_a_quest_already_held_goes_to_the_spirit_first(self):
        step, _note = self.step(classquest.STATUS_INCOMPLETE)
        self.assertEqual(self.commands(step)[1:3], [SPIRIT_WALK, COMMAND])

    def test_the_leave_covers_the_errand_and_stays_inside_the_modules_limit(self):
        step, _note = self.step()
        minutes = int(step.rows[0].command.rsplit(":", 1)[1])
        self.assertTrue(10 <= minutes <= 25, minutes)
        self.assertEqual(classwindow.errand_leave_minutes(10**6), 90)

    def test_without_its_stone_the_leave_ends_and_the_log_says_so(self):
        for over in (
            {"recent": [hearthed()]},
            {"home_map": classquest.MOONGLADE_MAP},
            {"home_map": None},
        ):
            with self.subTest(over=over):
                step, _note = self.step(**over)
                self.assertNotIn("hearth", [r.kind for r in step.rows])
                self.assertIn("is fetched by boat, its stone is not ready", step.said)
        self.assertIn("comes home by its stone", self.step()[0].said)

    def test_the_way_home_by_boat_needs_more_of_the_window(self):
        short = window(30)
        self.assertIsNotNone(self.step(class_window=short)[0])
        step, note = self.step(class_window=short, recent=[hearthed()])
        self.assertIsNone(step)
        self.assertIn("minutes there and back, and the window has 30", note)


class TheHolds(GladeTest):
    def test_what_holds_it(self):
        cast = guildjobs.Recent(
            name="Mosshoof",
            action=classquest.MOONGLADE_ACTION,
            age_minutes=1,
            status="error",
        )
        for over, word in (
            ({"cast_failed": True}, "last cast did not start"),
            ({"follows": False}, "no follower that may leave"),
            ({"individual_class_walk": False}, "no follower that may leave"),
            ({"class_window": None}, "waits for a long gap"),
            ({"class_window": window(5)}, "minutes there and back"),
            ({"recent": [cast]}, "waits to cast"),
            ({"crossing_leave": False}, familyclass.NOT_A_GAP_STEP),
        ):
            with self.subTest(over=over):
                step, note = self.step(**over)
                self.assertIsNone(step)
                self.assertIn(word, note)

    def test_a_druid_without_the_spell_is_not_sent_by_teleport(self):
        step, _note = self.step(known=frozenset())
        self.assertIsNone(step)

    def test_a_raid_seats_teleport_has_no_leave(self):
        step, _note = self.step(role=guildjobs.RAIDER)
        self.assertEqual([r.command for r in step.rows], [TELEPORT])


class TheRun(GladeTest):
    """`Bridge._run_step_row` on the teleport row, its writes stubbed."""

    def run_it(self, step, cast_went=True, beside_leader=False):
        ran, homes = [], []
        loop = object.__new__(bridge.Bridge)

        async def job_row(step, row, cap):
            return cast_went

        async def rest(step, rows, cap, why="is ashore"):
            ran.extend(r.command.split(" max:")[0] for r in rows)

        loop._job_row, loop._run_rest = job_row, rest
        whole = loop._run_step_row

        async def one(step, row, cap):
            if row.kind == "hearth":
                homes.append(row.command)
                return False
            return await whole(step, row, cap)

        loop._run_step_row = one
        with mock.patch.object(
            bridge, "_on_its_leaders_land", return_value=beside_leader
        ):
            asyncio.run(one(step, step.rows[0], 20000.0))
        return ran, homes

    def test_it_does_its_errand_and_then_goes_home(self):
        step, _note = self.step()
        ran, homes = self.run_it(step)
        self.assertEqual(ran, self.commands(step)[1:-1])
        self.assertEqual(homes, ["use"])

    def test_a_cast_that_did_not_go_ends_the_step(self):
        self.assertEqual(self.run_it(self.step()[0], cast_went=False), ([], []))

    def test_no_stone_when_its_leader_stands_on_the_same_land(self):
        ran, homes = self.run_it(self.step()[0], beside_leader=True)
        self.assertTrue(ran)
        self.assertEqual(homes, [])

    def test_a_take_after_the_hand_in_is_no_walk(self):
        step, _note = self.step()
        rows = step.rows[-2:]
        landed = guildjobs.landing_step(step, rows)
        self.assertEqual((landed.walk, landed.rows), (None, rows))


class TheTrip(GladeTest):
    def setUp(self):
        for name in ("_CLASS_OPEN", "_CLASS_TRIPS"):
            patch = mock.patch.dict(getattr(bridge, name), clear=True)
            patch.start()
            self.addCleanup(patch.stop)

    def note(self):
        step, _note = self.step()
        m = seat()
        bridge._CLASS_OPEN[m.name] = bridge._ClassOpen(m.class_window, "Boss", m, True)
        with mock.patch.object(bridge.time, "monotonic", return_value=100.0):
            bridge._note_class_trip(step)
        return bridge._CLASS_TRIPS[m.name]

    def test_the_planner_waits_until_it_is_home(self):
        trip = self.note()
        self.assertTrue(trip.away)
        self.assertEqual(trip.until, 100.0 + 80 * MINUTE)
        after = dataclasses.replace(trip, kind=classwindow.AFTER_RUN)
        for source, status, ended in (
            ("classquest", "delivered", False),
            ("moonglade", "applied", False),
            ("moonglade", "unchanged", True),
            ("hearth", "applied", True),
        ):
            row = {"source": "guildjobs:%s:Mosshoof" % source, "status": status}
            with self.subTest(row=row):
                self.assertIs(classwindow.over(after, row), ended)

    def test_its_leaders_land_is_read_live(self):
        self.note()
        for boss, same in ((1, True), (0, False), (None, False)):
            at = {"Mosshoof": {"map_id": 1}, "Boss": {"map_id": boss}}
            with (
                self.subTest(boss=boss),
                mock.patch.object(bridge, "_fetch_positions", return_value=at),
            ):
                self.assertIs(bridge._on_its_leaders_land("Mosshoof"), same)


class TheLastCast(unittest.TestCase):
    def failed(self, row=None, error=None):
        cur = mock.MagicMock()
        cur.fetchone.return_value = row
        cur.execute.side_effect = error
        conn = mock.MagicMock()
        conn.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
        other = dataclasses.replace(seat(), name="Other", known=frozenset())
        with mock.patch.object(bridge, "_connect", return_value=conn):
            return bridge._casts_failed([seat(), other])

    def test_only_a_cast_that_left_it_standing_holds_it(self):
        failed = {"status": "unchanged", "age": 60}
        self.assertEqual(self.failed(failed), {"Mosshoof"})
        self.assertEqual(self.failed({"status": "applied", "age": 60}), set())
        self.assertEqual(self.failed(None), set())

    def test_a_failed_cast_holds_it_for_two_hours_and_no_longer(self):
        for age, held in ((7199, {"Mosshoof"}), (7200, set()), (86400, set())):
            with self.subTest(age=age):
                row = {"status": "unchanged", "age": age}
                self.assertEqual(self.failed(row), held)

    def test_an_unread_cast_holds_it(self):
        with self.assertLogs("wow-overseer", "ERROR"):
            self.assertEqual(self.failed(error=OSError("gone")), {"Mosshoof"})


if __name__ == "__main__":
    unittest.main()
