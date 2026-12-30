"""Raid seats without the flight point Thorium Point walk there, a few at a
time, and the trial ends itself (#765).

The rule over command rows written here, the step the guild plan makes of it,
and the bridge's read over a fake database. Names, places and flight points are
those read on the dev realm on 2026-12-23.
"""

import asyncio
import json
import types
import unittest
from unittest import mock

import classquest
import flightseat as fs
import guildjobs
from test_attune_allowance import raid_seat
from test_guildjobs import only_step, plan
from test_guildsocial_bridge import bridge
from test_seat_attunement import FakeConn

KARGATH = guildjobs.Spot("creature", 6865, 0, -6632.0, -2178.0, "Kargath")
THORIUM = guildjobs.Spot("creature", 5596, 0, -6559.0, -1100.0, "Thorium Point")
WALK = guildjobs.FlightpointWalk(KARGATH, THORIUM)
FLAME_CREST = 70
FAR = 20000.0


def seat(name="Bigmon", level=60, race=8, map_id=0, **over):
    base = dict(x=1710.0, y=-983.0, taxi_nodes=frozenset({21, FLAME_CREST}))
    base.update(over)
    return raid_seat("Bonkers", (name, level, race, 1, map_id), **base)


def row(name="Bigmon", outcome="", last=True, age=1000, status="error", **said):
    """A walk row as WALKS_SQL returns it."""
    source = "flightpoint-walk" if last else "flightpoint-kargath-walk"
    return {
        "id": 77,
        "target_name": name,
        "source": guildjobs.source_for(source, name),
        "status": status,
        "result": json.dumps({"outcome": outcome, **said}) if outcome else None,
        "created_at": "2026-12-23 04:00:00",
        "updated_at": "2026-12-23 04:09:00",
        "age": age,
    }


def names(members, rows=()):
    return sorted(fs.decide(members, fs.walks_from_rows(rows)).names)


class WhoLacksIt(unittest.TestCase):
    def test_a_level_60_horde_seat_without_the_flight_point(self):
        self.assertTrue(fs.needs(seat()))

    def test_nobody_else(self):
        self.assertFalse(fs.needs(seat(taxi_nodes=frozenset({fs.NODE}))))
        self.assertFalse(fs.needs(seat(taxi_nodes=None)), "unread is unknown")
        self.assertFalse(fs.needs(seat("Deadbeat", level=57)))
        self.assertFalse(fs.needs(seat(race=1)), "the Alliance has another master")


class HowMany(unittest.TestCase):
    CREW = [seat("Bigmon"), seat("Bongo"), seat("Cowpoke")]

    def test_nobody_walks_while_one_walk_is_under_way_and_none_has_arrived(self):
        self.assertEqual(names(self.CREW), ["Bigmon", "Bongo", "Cowpoke"])
        for last in (True, False):
            under_way = row(last=last, age=5, status="claimed")
            self.assertEqual(names(self.CREW, [under_way]), [], last)

    def test_two_at_once_after_the_first_arrival(self):
        proven = row("Grakk", "arrived", status="applied")
        one = row("Bigmon", age=5, status="claimed")
        two = row("Bongo", age=5, status="pending")
        self.assertIn("Cowpoke", names(self.CREW, [proven, one]))
        self.assertEqual(names(self.CREW, [proven, one, two]), [])

    def test_a_walk_without_an_answer_is_over_after_two_hours(self):
        (lost,) = fs.walks_from_rows([row(age=fs.OPEN_MINUTES, status="claimed")])
        self.assertEqual(lost.end, fs.FAILED)


class TheTrialEndsItself(unittest.TestCase):
    CREW = [seat("Cowpoke")]
    FAILED = [row("S%d" % i, end) for i, end in enumerate(("died", "stalled", "died"))]

    def test_four_walks_from_kargath_without_an_arrival_stop_it_for_good(self):
        self.assertEqual(names(self.CREW, self.FAILED), ["Cowpoke"])
        rows = [*self.FAILED, row("S3", "lethal_road", age=500000)]
        found = fs.decide(self.CREW, fs.walks_from_rows(rows))
        self.assertEqual(found.names, frozenset())
        self.assertIn("stopped for good", found.line)
        self.assertIn("Cowpoke", found.line)

    def test_a_refused_walk_and_a_walk_to_kargath_are_not_counted(self):
        for extra in (row("S3", "refused"), row("S3", "died", last=False)):
            self.assertEqual(names(self.CREW, [*self.FAILED, extra]), ["Cowpoke"])

    def test_one_arrival_among_the_four_keeps_it_going(self):
        rows = [*self.FAILED, row("S3", "arrived", status="applied")]
        self.assertEqual(names(self.CREW, rows), ["Cowpoke"])


class OneSeatsTries(unittest.TestCase):
    def test_six_hours_of_rest_after_a_failed_try(self):
        self.assertEqual(names([seat()], [row(outcome="died", age=359)]), [])
        self.assertEqual(names([seat()], [row(outcome="died", age=360)]), ["Bigmon"])

    def test_two_tries_at_most_whichever_walk_failed(self):
        rows = [row(outcome="died"), row(outcome="died", last=False)]
        self.assertEqual(names([seat()], rows), [])

    def test_four_walks_at_most_though_none_failed(self):
        rows = [row(outcome="arrived", last=False, status="applied")] * 4
        self.assertEqual(names([seat()], rows[:3]), ["Bigmon"])
        self.assertEqual(names([seat()], rows), [])

    def test_a_refused_walk_is_no_try_but_waits_half_an_hour(self):
        self.assertEqual(names([seat()], [row(outcome="refused", age=29)]), [])
        self.assertEqual(names([seat()], [row(outcome="refused")] * 5), ["Bigmon"])

    def test_a_seat_that_arrived_is_not_sent_again(self):
        """The saved flight points follow the arrival by minutes."""
        rows = [row(outcome="arrived", status="applied", age=3)]
        self.assertEqual(names([seat()], rows), [])


DEATH = {
    "zone": 51,
    "map": 0,
    "pos_x": -6800.4,
    "pos_y": -1200.2,
    "killer_type": "creature",
    "killer_name": "Dark Iron Lookout",
}


class WhyAWalkFailed(unittest.TestCase):
    def line(self, death=None, **over):
        (walk,) = fs.walks_from_rows([row(**over)])
        self.assertTrue(walk.failed)
        return fs.failure_line(walk, death)

    def test_a_death_says_where_and_by_what(self):
        self.assertEqual(
            self.line(DEATH, outcome="died", reason="died on the way", yards_now=412.3),
            "Bigmon's walk from Kargath to Thorium Point ended 412 yards short "
            "(row 77): it died in Searing Gorge at (-6800, -1200), killed by "
            "Dark Iron Lookout",
        )

    def test_a_death_with_itself_as_the_killer(self):
        own = {**DEATH, "killer_type": "self", "killer_name": "Bigmon"}
        said = self.line(own, outcome="died")
        self.assertIn("itself named as the killer", said)
        self.assertNotIn("killed by Bigmon", said)

    def test_a_death_without_a_row_says_so(self):
        said = self.line(outcome="died", reason="died on the way")
        self.assertIn("no death row says where or by what", said)

    def test_the_modules_own_reason_for_every_other_end(self):
        for outcome, reason in (
            ("lethal_road", "the road to the spawn crosses ground far above its level"),
            ("entered_combat", "entered combat on the way to the spawn"),
            ("timed_out", "did not reach the spawn in time"),
        ):
            said = self.line(outcome=outcome, reason=reason, last=False)
            self.assertIn("Bigmon's walk to Kargath", said)
            self.assertTrue(said.endswith(reason), said)

    def test_a_row_without_a_cause_says_so(self):
        self.assertIn("does not carry the cause", self.line())
        self.assertIn("does not carry the cause", self.line(outcome="stalled"))

    def test_a_refused_walk_never_began(self):
        said = self.line(outcome="refused", reason="character is in combat")
        self.assertIn("was refused before it began", said)
        self.assertTrue(said.endswith("character is in combat"))

    def test_an_arrival_or_an_open_walk_is_no_failure(self):
        rows = [row(outcome="arrived", status="applied"), row(status="claimed", age=5)]
        self.assertFalse(any(w.failed for w in fs.walks_from_rows(rows)))


class TheStep(unittest.TestCase):
    def step(self, *members, **kw):
        crew = guildjobs.with_flightpoint(members, {m.name for m in members}, WALK)
        return [
            s
            for s in plan(crew, cap=FAR, **kw).steps
            if s.action == guildjobs.FLIGHTPOINT_ACTION
        ]

    def test_first_to_kargath_and_held_there(self):
        (step,) = self.step(seat())
        self.assertEqual(
            [(r.command, r.source) for r in step.rows],
            [
                (
                    "walk-to-spawn creature:6865 max:20000 stay:1800",
                    "guildjobs:flightpoint-kargath-walk:Bigmon",
                )
            ],
        )

    def test_from_beside_kargath_to_thorium_point(self):
        (step,) = self.step(seat(x=-6630.0, y=-2170.0))
        self.assertEqual(
            [(r.command, r.source) for r in step.rows],
            [
                (
                    "walk-to-spawn creature:5596 max:20000",
                    "guildjobs:flightpoint-walk:Bigmon",
                )
            ],
        )

    def test_a_seat_on_kalimdor_crosses_first(self):
        (step,) = self.step(seat(map_id=1, x=1600.0, y=-4400.0))
        self.assertEqual([r.command for r in step.rows], ["cross-to-map map:0"])
        self.assertIn(guildjobs.FLIGHTPOINT_CROSS_ACTION, guildjobs.CROSS_ACTIONS)

    def test_every_refusal_of_a_guild_walk(self):
        for over in (
            {"online": False},
            {"alive": False},
            {"in_combat": True},
            {"follows": True},
            {"map_id": 229},
        ):
            self.assertEqual(self.step(seat(**over)), [], over)
        self.assertEqual(self.step(seat(), busy={"Bigmon"}), [])

    def test_one_walk_for_each_pass(self):
        self.assertEqual(len(self.step(seat("Bigmon"), seat("Grakk"))), 1)

    def test_a_seat_that_may_not_go_gets_no_such_step(self):
        step = only_step(plan([seat()], cap=FAR), "Bigmon")
        self.assertNotEqual(getattr(step, "action", ""), guildjobs.FLIGHTPOINT_ACTION)


class TheBridge(unittest.TestCase):
    SPAWN = {
        "map": 0,
        "position_x": -6632.0,
        "position_y": -2178.0,
        "position_z": 244.0,
    }

    def setUp(self):
        self.memos = []
        for patch in (
            mock.patch.object(bridge, "_FLIGHTPOINT_SAID", set()),
            mock.patch.object(
                bridge, "_memo_upsert", lambda kind, row, *a: self.memos.append(row)
            ),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def send(self, rows=(), environ=None, connect=None, said=()):
        conn = FakeConn(
            [],
            {
                "FROM overseer_command": list(rows),
                "FROM overseer_bridge_memo": [{"subject": s} for s in said],
                "FROM overseer_death": [DEATH],
                "FROM acore_world.creature": [{"guid": 6865, **self.SPAWN}],
            },
        )
        cursor = conn.cursor

        def with_fetchone():
            cur = cursor()
            cur.fetchone = lambda: next(iter(cur.result), None)
            return cur

        conn.cursor = with_fetchone
        with (
            mock.patch.object(bridge, "_connect", connect or (lambda: conn)),
            mock.patch.dict("os.environ", environ or {}),
        ):
            (m,), line = bridge._seat_flightpoint([seat()])
        return m.flightpoint, line

    def test_the_seat_is_marked_and_the_line_names_it(self):
        walk, line = self.send()
        self.assertEqual(walk.kargath.spawn, 6865)
        self.assertIn("may go now: Bigmon", line)

    def test_the_stop_is_said_and_outlives_a_restart(self):
        """The count is the command log's: nothing is held in the process."""
        walk, line = self.send([row("S%d" % i, "died") for i in range(4)])
        self.assertIsNone(walk)
        self.assertIn("stopped for good", line)

    def failures(self, **kw):
        """The failure lines one pass logs."""
        with self.assertLogs(bridge.log, "INFO") as logs:
            bridge.log.info("so that there is a line")
            self.send(**kw)
        return [m for m in logs.output if "'s walk " in m]

    def test_each_failed_walk_is_named_once(self):
        rows = [row(outcome="died"), {**row("Bongo", "timed_out"), "id": 78}]
        first = self.failures(rows=rows)
        self.assertEqual(len(first), 2)
        self.assertIn("killed by Dark Iron Lookout", first[0])
        self.assertIn("Bongo", first[1])
        self.assertEqual(self.memos, ["77", "78"])
        self.assertEqual(self.failures(rows=rows), [])

    def test_a_restart_does_not_name_it_again(self):
        """Nothing is left in the process; the memo table still has the row."""
        self.assertEqual(self.failures(rows=[row(outcome="died")], said=["77"]), [])

    def test_an_unreadable_count_sends_nobody(self):
        def connect():
            raise bridge.pymysql.err.MySQLError(2013, "lost")

        with self.assertLogs(bridge.log, "ERROR"):
            self.assertIsNone(self.send(connect=connect)[0])

    def test_a_row_that_cannot_be_judged_sends_nobody(self):
        with self.assertLogs(bridge.log, "ERROR"):
            self.assertIsNone(self.send([{**row(), "age": None}])[0])

    def test_the_switch(self):
        self.assertIsNone(self.send(environ={"FLIGHTPOINT_STEP": "off"})[0])
        self.assertTrue(fs.enabled({}))

    def test_a_walk_a_fight_ended_is_not_asked_again_at_once(self):
        written = []
        step = guildjobs.flightpoint_step(
            guildjobs.with_flightpoint([seat()], {"Bigmon"}, WALK)[0], (), FAR
        )

        async def answer(row_id, seconds):
            return {"status": "error", "detail": bridge.guildroute.COMBAT_ENDING}

        async def again(*a):
            raise AssertionError("asked again at once")

        client = types.SimpleNamespace(
            _await_corps_answer=answer,
            _corps_row_again=again,
            _note_job_walk_unsupported=lambda *a: None,
        )
        with mock.patch.object(
            bridge, "_insert_job_walk", lambda *a: written.append(a) or 1
        ):
            went = asyncio.run(bridge.Bridge._job_row(client, step, step.rows[0], FAR))
        self.assertFalse(went)
        self.assertEqual(len(written), 1)


class TheSql(unittest.TestCase):
    def test_the_pattern_finds_both_walks_and_no_crossing(self):
        pattern = fs.WALKS_SQL.split("LIKE '")[1].split("'")[0]
        head, tail = pattern.split("%")[:2]
        for action, found in (
            ("flightpoint-walk", True),
            ("flightpoint-kargath-walk", True),
            (guildjobs.FLIGHTPOINT_CROSS_ACTION, False),
        ):
            source = guildjobs.source_for(action, "Bigmon")
            self.assertEqual(source.startswith(head) and tail in source, found, action)
        self.assertNotIn("INTERVAL", fs.WALKS_SQL, "the count has no time limit")
        self.assertTrue(classquest.is_cross_row("cross-to-map map:0"))


if __name__ == "__main__":
    unittest.main()
