"""A crossing that ran out of time waits, longer each time (#4400).

THE RECORDED DAY. Two members on an island asked for the same ride to the mainland
seven times in 24 hours, from two passes, and every ride ended at the module's 30
minute limit. Each took one of the realm's two crossings for that half hour. The
times below are theirs, in minutes; the names are invented.
"""

import asyncio
import types
import unittest
from unittest import mock

import classquest
import classtrain
import crosshold
import guildjobs
import questers
from test_classquest import book, class_plan, class_steps
from test_classquest_crossing import eastern
from test_guildsocial_bridge import bridge

RIDE = classquest.ride_command(1, *classquest.ISLAND_BOAT_STOP)
OVER = classquest.cross_command(1)
# (member, when it began), oldest first.
RIDES = (
    ("Amber", 0),
    ("Birch", 59),
    ("Birch", 790),
    ("Amber", 886),
    ("Amber", 1078),
    ("Birch", 1197),
    ("Amber", 1299),
)
HOUR = 3600


def ended(name, minute, command=RIDE, status="unchanged", detail=crosshold.TIMED_OUT):
    return {
        "id": int(minute * 10),
        "target_name": name,
        "command": command,
        "status": status,
        "detail": detail,
        "ended": minute * 60.0,
    }


def held(rows, minute):
    return crosshold.holds(rows, minute * 60.0)


class TheHold(unittest.TestCase):
    def test_the_recorded_day(self):
        """The third ride of one member is stopped; the next two were due."""
        rows, stopped = [], []
        for name, begun in RIDES:
            if (name, RIDE) in held(rows, begun):
                stopped.append((name, begun))
            else:
                rows.append(ended(name, begun + 30))
        self.assertEqual(stopped, [("Amber", 1078)])
        # Three in a row each by then, so each now waits six hours.
        for name, last in (("Amber", 1329), ("Birch", 1227)):
            with self.subTest(name=name):
                self.assertIn((name, RIDE), held(rows, last + 359))
                self.assertNotIn((name, RIDE), held(rows, last + 361))

    def test_the_wait_doubles_up_to_a_day(self):
        self.assertEqual(
            [crosshold.hours(n) for n in range(8)], [0, 0, 3, 6, 12, 24, 24, 24]
        )

    def test_the_rows_read_reach_back_past_a_member_held_at_the_ceiling(self):
        """Tries a day apart: the count must not fall under the ceiling."""
        most = next(n for n in range(9) if crosshold.hours(n) == crosshold.MOST_HOURS)
        self.assertGreaterEqual(
            crosshold.READ_DAYS * 24, (most - 1) * crosshold.MOST_HOURS
        )

    def test_a_landing_clears_the_count(self):
        rows = [ended("Amber", 30), ended("Amber", 90)]
        self.assertTrue(held(rows, 100))
        landed = ended("Amber", 95, OVER, "applied", "")
        self.assertEqual(held([*rows, landed], 100), {})
        self.assertEqual(held([*rows, landed, ended("Amber", 99)], 100), {})
        self.assertTrue(held([*rows, dict(landed, target_name="Birch")], 100))

    def test_another_destination_and_another_ending_do_not_count(self):
        self.assertEqual(held([ended("Amber", 30), ended("Amber", 60, OVER)], 70), {})
        other = ended("Amber", 60, detail="the character died on the way")
        self.assertEqual(held([ended("Amber", 30), other], 70), {})

    def test_only_a_landing_starts_the_count_again(self):
        """The recorded rides had refusals for a full realm between them. Those rows
        are not even read; one that is read counts for nothing either."""
        between = ended("Amber", 60, status="unchanged", detail="another ending")
        rows = [ended("Amber", 30), between, ended("Amber", 90)]
        self.assertIn(("Amber", RIDE), held(rows, 100))

    def test_the_line_says_why_and_until_when(self):
        rows = [ended("Amber", 30), ended("Amber", 90)]
        line = held(rows, 91)["Amber", RIDE]
        self.assertEqual(line, held(rows, 200)["Amber", RIDE])
        self.assertIn(
            "ran out of time 2 times with no landing between; it waits 3 hours", line
        )
        self.assertIn("until 01 04:30 UTC", line)


class EveryPassAsksIt(unittest.TestCase):
    LINE = "it ran out of time"

    def slots(self, command, name="Amber", free=2):
        return classquest.CrossSlots(free, {(name, command): self.LINE})

    def test_a_guild_pass_gives_the_boat_to_the_next_member(self):
        members = [eastern("Amber"), eastern("Birch")]
        for free in (1, None):
            with self.subTest(free=free):
                result = class_plan(
                    [],
                    b=book(),
                    class_candidates=members,
                    cross_slots=free,
                    cross_held={("Amber", OVER): self.LINE},
                )
                self.assertEqual([s.holder for s in class_steps(result)], ["Birch"])
                self.assertIn(self.LINE, result.class_holds["Amber"])

    def test_the_trainer_pass_gives_the_boat_to_the_next_member(self):
        def cross(name):
            source = guildjobs.source_for(guildjobs.TRAIN_CROSS_ACTION, name)
            return classtrain.Cross(name, "Oaks", 1, "", OVER, source)

        for free in (1, None):
            with self.subTest(free=free):
                slots = self.slots(OVER, free=free)
                walks = classtrain._with_boats(
                    [cross("Amber"), cross("Birch")], {}, (), slots
                )
                self.assertEqual([w.name for w in walks], ["Birch"])
                self.assertEqual(slots.waits["Amber"], self.LINE)

    def test_a_quester_goes_to_a_zone_it_can_reach_without_it(self):
        waits = self.slots(OVER).held_of("Amber")
        self.assertEqual(waits, {OVER: self.LINE})
        self.assertEqual(self.slots(OVER).held_of("Birch"), {})
        move = types.SimpleNamespace(to_map=1)
        self.assertEqual(
            questers.crossing_held("Amber", move, (), waits=waits), self.LINE
        )
        self.assertEqual(questers.failed_crossings("Amber", (), waits=waits), {1})

    def test_the_island_boat_waits_too(self):
        """The recorded ride: a same-map one, which names no other map."""
        boat = types.SimpleNamespace(rows=[types.SimpleNamespace(command=RIDE)])
        spot = types.SimpleNamespace(map_id=1, x=0.0, y=0.0)
        move = types.SimpleNamespace(kind="take", spot=spot, said="walks", quest=1)
        member = types.SimpleNamespace(
            name="Amber",
            online=True,
            alive=True,
            placed=True,
            owned_unique_rewards={},
            quest_log={},
        )
        for waits, asked in ((None, boat), ({RIDE: self.LINE}, None)):
            with (
                self.subTest(waits=waits),
                mock.patch.object(questers, "settled", lambda m, _t: m),
                mock.patch.object(questers, "failures", lambda *a: []),
                mock.patch.object(questers, "walk_wall", lambda *a: ("", 0)),
                mock.patch.object(questers, "_yards", lambda *a: 0.0),
                mock.patch.object(
                    questers, "next_move", lambda *a, **k: (move, "", [])
                ),
                mock.patch.object(
                    guildjobs, "island_boat_step", lambda *a: (boat, "", "")
                ),
            ):
                plan = questers.plan(None, member, None, 0.0, waits=waits)
            self.assertIs(plan.boat, asked)
            if waits:
                self.assertIn(self.LINE, plan.line)


class TheBridge(unittest.TestCase):
    def setUp(self):
        fresh = mock.patch.dict(
            bridge._CROSSINGS_HELD, {"asked": None, "read": None, "rows": {}}
        )
        fresh.start()
        self.addCleanup(fresh.stop)

    def gate(self, rows, step):
        runner = bridge.Bridge.__new__(bridge.Bridge)
        with (
            mock.patch.object(bridge, "_connect", mock.MagicMock()),
            mock.patch.object(bridge, "_job_read", rows),
            mock.patch.object(bridge, "_retry_rows", lambda *a: []),
            mock.patch.object(bridge, "_retry_rows_of", lambda *a: []),
            mock.patch.object(bridge.time, "time", lambda: 100 * 60.0),
        ):
            return asyncio.run(runner._retry_held("gate", step))

    def step(self, name, command=RIDE):
        source = guildjobs.source_for(guildjobs.QUESTER_CROSS_ACTION, name)
        row = types.SimpleNamespace(command=command, source=source)
        return types.SimpleNamespace(holder=name, rows=(row,), walk=None)

    def test_no_pass_writes_a_held_crossing(self):
        """The two timeouts were another pass's: the gate reads one source."""
        rows = mock.Mock(return_value=[ended("Amber", 30), ended("Amber", 90)])
        self.assertTrue(self.gate(rows, self.step("Amber")))
        self.assertFalse(self.gate(rows, self.step("Birch")))
        self.assertFalse(self.gate(rows, self.step("Amber", OVER)))
        # Asked three times, read once.
        self.assertEqual(rows.call_count, 1)

    def test_a_planner_is_given_the_holds_with_the_count(self):
        holds = {("Amber", RIDE): "it waits"}
        with (
            mock.patch.object(bridge, "_crossings_open", lambda: 0),
            mock.patch.object(bridge, "_crossings_held", lambda: holds),
        ):
            slots = asyncio.run(bridge._cross_slots_to_plan())
        self.assertEqual(slots.held_line("Amber", RIDE), "it waits")
        self.assertEqual(slots.free, bridge.CROSSINGS_AT_ONCE)

    def test_what_was_held_stays_held_while_the_rows_cannot_be_read(self):
        rows = mock.Mock(return_value=[ended("Amber", 30), ended("Amber", 90)])
        self.gate(rows, self.step("Amber"))
        self.later(bridge.CROSSINGS_HELD_SECONDS)
        down = mock.Mock(side_effect=bridge.pymysql.err.OperationalError("gone"))
        self.assertTrue(self.gate(down, self.step("Amber")))
        self.assertEqual(down.call_count, 1)

    def later(self, seconds):
        for key in ("asked", "read"):
            bridge._CROSSINGS_HELD[key] -= seconds

    def test_the_whole_read_is_made_once_and_then_only_what_just_ended(self):
        reads = []

        def rows(_cur, what, sql, params):
            self.assertEqual(sql.replace("%%", "").count("%s"), len(params))
            reads.append((what, params))
            first = len(reads) == 1
            return [ended("Amber", 30)] if first else [ended("Amber", 90)]

        self.assertFalse(self.gate(rows, self.step("Amber")))
        self.later(bridge.CROSSINGS_HELD_SECONDS)
        # The one read before still counts beside the one that just ended.
        self.assertTrue(self.gate(rows, self.step("Amber")))
        self.later(classquest.CROSS_OPEN_SECONDS)
        # Too long since the last read to know what ended in between.
        self.gate(rows, self.step("Amber"))
        whole, just, again = reads
        self.assertEqual(
            [what for what, _params in reads],
            ["ended crossings", "just ended crossings", "ended crossings"],
        )
        self.assertEqual(set(whole[1][:-1]), set(guildjobs.CROSS_ACTIONS))
        self.assertEqual(whole, again)
        # A crossing begun just before the last read has ended by this one.
        self.assertGreaterEqual(just[1][0], 2 * classquest.CROSS_OPEN_SECONDS)


if __name__ == "__main__":
    unittest.main()
