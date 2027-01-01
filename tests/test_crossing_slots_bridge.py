"""The bridge's half of the crossing count (#4454): the count read from the
realm, the trainer and quester passes that share it, and the next member asked
when the one given a slot is turned down at once."""

import asyncio
import types
import unittest
from unittest import mock

import classquest
import classtrain
import guildcorps
import guildjobs
from test_classtrain_crossing import (
    DARKSHORE,
    EASTERN_KINGDOMS,
    KALIMDOR,
    NO_TRAINER_RESULT,
    _spawns,
    _trainee,
    _walker,
)
from test_guildsocial_bridge import bridge
from test_questers import giver, quest, world
from test_questers_bridge import Pass, quester

AT_ONCE = "the realm already has as many crossings as it allows (Overseer.Cross.AtOnce)"


def connection(rows=(), error=None):
    cur = mock.MagicMock()
    cur.fetchall.return_value = list(rows)
    if error is not None:
        cur.execute.side_effect = error
    conn = mock.MagicMock()
    conn.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = cur
    return conn, cur


class TheCountComesFromTheRealm(unittest.TestCase):
    def setUp(self):
        for patched in (
            mock.patch.object(bridge, "_CROSSINGS_STARTING", set()),
            mock.patch.dict(bridge._CROSSINGS_UNREAD, {"said": False}),
            mock.patch.object(bridge, "_crossings_held", dict),
        ):
            patched.start()
            self.addCleanup(patched.stop)

    def free(self, conn):
        with mock.patch.object(bridge, "_connect", return_value=conn):
            return asyncio.run(bridge._cross_slots_now()).free

    def test_open_rows_of_both_verbs_are_taken_from_the_ceiling(self):
        conn, cur = connection([{"open_crossings": 1}])
        self.assertEqual(self.free(conn), bridge.CROSSINGS_AT_ONCE - 1)
        sql, args = cur.execute.call_args[0]
        for word in ("cross-to-map", "ride-to-stop", "pending", "claimed", "verifying"):
            self.assertIn(word, sql)
        self.assertEqual(args, (classquest.CROSS_OPEN_SECONDS,))

    def test_a_crossing_started_and_not_yet_written_counts(self):
        conn, _cur = connection([{"open_crossings": 0}])
        bridge._CROSSINGS_STARTING.add("Aa")
        self.assertEqual(self.free(conn), bridge.CROSSINGS_AT_ONCE - 1)

    def test_an_unread_count_holds_nothing_back_and_is_said_once(self):
        lost, _cur = connection(error=bridge.pymysql.err.MySQLError(2013, "lost"))
        with self.assertLogs("wow-overseer", level="WARNING") as said:
            self.assertIsNone(self.free(lost))
            self.assertIsNone(self.free(lost))
        self.assertEqual(len(said.output), 1)
        self.assertIn("open crossings is unread", said.output[0])
        # Said again when it goes unread after a good read.
        self.free(connection([{"open_crossings": 0}])[0])
        with self.assertLogs("wow-overseer", level="WARNING"):
            self.free(lost)


class TheTrainerPass(unittest.TestCase):
    NAMES = ("ShamyA", "ShamyB", "ShamyC")

    def plan(self, slots, recent=()):
        rows = [
            {
                "target_name": n,
                "source": f"{classtrain.SOURCE}:{n}",
                "age": 5,
                "status": "refused",
                "result": NO_TRAINER_RESULT,
            }
            for n in self.NAMES
        ]
        planned, notes = classtrain.plan(
            [_trainee(n) for n in self.NAMES],
            {n: _walker(n, KALIMDOR, DARKSHORE) for n in self.NAMES},
            classtrain.recent_walkers(rows),
            busy=frozenset(),
            stranded=classtrain.stranded(rows),
            trainer_spawns=_spawns(),
            cross_recent=recent,
            cross_slots=slots,
        )
        return [p.name for p in planned if isinstance(p, classtrain.Cross)], notes

    def test_no_slot_is_no_crossing_and_each_member_is_named(self):
        slots = classquest.CrossSlots(0)
        self.assertEqual(self.plan(slots)[0], [])
        self.assertEqual(set(slots.waits), set(self.NAMES))

    def test_one_slot_goes_by_the_fair_order(self):
        crossed = guildjobs.Recent(
            "ShamyA",
            guildjobs.TRAIN_CROSS_ACTION,
            300,
            status="applied",
            dest=EASTERN_KINGDOMS,
        )
        self.assertEqual(self.plan(classquest.CrossSlots(1), (crossed,))[0], ["ShamyB"])

    def test_an_unread_count_keeps_the_guild_allowance(self):
        planned, _notes = self.plan(classquest.CrossSlots(None))
        self.assertEqual(len(planned), guildjobs.CROSS_STEPS_PER_GUILD)


class TheQuesterPass(unittest.TestCase):
    """Three questers whose next zone is across the sea."""

    def run_pass(self, open_crossings, **extra):
        cat = world(
            extra_quests=[quest(40, 148, 4, title="Darkshore Fish")],
            extra_givers=[
                giver(40, "start", 1040, 140, 0, 0, map_id=1),
                giver(40, "end", 1040, 140, 0, 0, map_id=1),
            ],
        )
        done = frozenset({1, 2, 3, 6, 20, 30})
        members = [
            quester(name, level=5, quests_done=done, **extra)
            for name in ("Mirra", "Bromli", "Kellan")
        ]
        run = Pass(members, cat=cat)
        run.open_crossings = open_crossings
        return run.run()

    def boats(self, run):
        return [
            s.holder for s in run.started if classquest.is_cross_row(s.rows[0].command)
        ]

    def test_an_unread_count_starts_them_all(self):
        self.assertEqual(len(self.boats(self.run_pass(None))), 3)

    def test_no_free_slot_starts_no_crossing(self):
        self.assertEqual(self.boats(self.run_pass(2)), [])

    def test_one_free_slot_starts_one(self):
        self.assertEqual(len(self.boats(self.run_pass(1))), 1)


class AnEscapeByBoat(unittest.TestCase):
    """A death loop's way out for a quester or a member of a wiped run."""

    def escape(self, step, slots):
        started = []
        this = types.SimpleNamespace(
            _job_steps={},
            _quester_last={},
            _start_quester_step=lambda planned, _cap: started.append(planned),
        )
        member = quester("Mirra", zone_id=405)
        facts = {
            "loops": {"Mirra": types.SimpleNamespace(zone=405)},
            "recent": (),
            "leveling": None,
        }
        found = (step, step.said, "", "")
        with mock.patch.object(guildjobs, "death_loop_first", return_value=found):
            skipped = bridge.Bridge._quester_death_loop_step(
                this, member, facts, 300.0, 1.0, slots
            )
        self.assertTrue(skipped)
        self.assertEqual(set(this._job_steps), {s.holder for s in started})
        return started

    def test_it_waits_for_a_free_crossing_and_is_named(self):
        slots = classquest.CrossSlots(0)
        self.assertEqual(self.escape(boat("Mirra"), slots), [])
        self.assertIn("Mirra", slots.waits)

    def test_it_takes_the_free_crossing(self):
        slots = classquest.CrossSlots(1)
        self.assertEqual(len(self.escape(boat("Mirra"), slots)), 1)
        self.assertEqual(slots.free, 0)

    def test_an_escape_on_foot_is_unchanged_with_no_slot_free(self):
        hearth = guildcorps.Step(
            "Mirra",
            "hearth",
            0,
            "Mirra hearths home",
            rows=(guildcorps.Row("hearth", "use", "", "guildjobs:hearth:Mirra"),),
        )
        slots = classquest.CrossSlots(0)
        self.assertEqual(self.escape(hearth, slots), [hearth])
        self.assertEqual(slots.waits, {})


def boat(name):
    source = guildjobs.source_for(classquest.CROSS_ACTION, name)
    row = guildcorps.Row("job", classquest.cross_command(1), "", source)
    return guildcorps.Step(name, classquest.ACTION, 1498, "%s crosses" % name, (row,))


class TheNextMemberIsAsked(unittest.TestCase):
    """The slot's own row answers; `answers` name -> (status, detail)."""

    def asked(self, answers, standby, free=1, busy=()):
        rows, slots = [], iter(free if isinstance(free, list) else [free] * 9)

        def insert(holder, _row):
            rows.append(holder)
            return len(rows)

        async def answer(row_id, _seconds):
            status, detail = answers[rows[row_id - 1]]
            return {"status": status, "detail": detail}

        async def not_held(_prefix, _step):
            return False

        async def count():
            return classquest.CrossSlots(next(slots))

        runner = bridge.Bridge.__new__(bridge.Bridge)
        runner._job_steps = {}
        runner._retry_held = not_held
        runner._await_corps_answer = answer
        runner._claims = types.SimpleNamespace(guild_busy=lambda _owner: set(busy))
        with (
            mock.patch.object(bridge, "_insert_corps_row", insert),
            mock.patch.object(bridge, "_cross_slots_now", count),
            mock.patch.object(bridge, "_errand_names", lambda: set()),
            mock.patch.object(bridge, "_CROSSINGS_STARTING", set()) as starting,
        ):
            asyncio.run(
                runner._run_boat_step(boat("Wukk"), [boat(n) for n in standby], 5000.0)
            )
        self.assertEqual(starting, set())
        self.assertEqual(runner._job_steps, {})
        return rows

    COMBAT = ("error", "the character is in combat")
    FLIGHT = ("error", "the character is in flight")

    def test_a_member_in_combat_passes_the_slot_on(self):
        answers = {"Wukk": self.COMBAT, "Sogg": ("verifying", "")}
        self.assertEqual(self.asked(answers, ["Sogg", "Yugg"]), ["Wukk", "Sogg"])

    def test_a_member_in_flight_passes_the_slot_on(self):
        answers = {"Wukk": self.FLIGHT, "Sogg": ("verifying", "")}
        with (
            mock.patch.object(bridge, "IN_FLIGHT_WAIT_SECONDS", 0.0),
            mock.patch.object(bridge, "IN_FLIGHT_REASKS", 0),
        ):
            self.assertEqual(self.asked(answers, ["Sogg", "Yugg"]), ["Wukk", "Sogg"])

    def test_a_crossing_under_way_keeps_its_slot(self):
        self.assertEqual(self.asked({"Wukk": ("verifying", "")}, ["Sogg"]), ["Wukk"])

    def test_died_on_the_way_passes_the_slot_on(self):
        answers = {
            "Wukk": ("error", "the character died on the way"),
            "Sogg": ("verifying", ""),
        }
        self.assertEqual(self.asked(answers, ["Sogg"]), ["Wukk", "Sogg"])

    def test_a_full_realm_ends_the_asking(self):
        self.assertEqual(self.asked({"Wukk": ("error", AT_ONCE)}, ["Sogg"]), ["Wukk"])

    def test_nobody_is_asked_when_the_slot_was_taken_meanwhile_or_is_unread(self):
        # The first count is the one Wukk's own slot is taken on (#4400).
        for free in ([1, 0], [1, None]):
            self.assertEqual(
                self.asked({"Wukk": self.COMBAT}, ["Sogg"], free), ["Wukk"]
            )

    def test_a_slot_gone_before_the_first_ask_writes_no_row(self):
        self.assertEqual(self.asked({"Wukk": self.COMBAT}, ["Sogg"], 0), [])

    def test_a_member_another_pass_took_is_passed_over(self):
        answers = {"Wukk": self.COMBAT, "Yugg": ("verifying", "")}
        self.assertEqual(
            self.asked(answers, ["Sogg", "Yugg"], busy=("Sogg",)), ["Wukk", "Yugg"]
        )

    def test_the_asking_ends_with_the_standby(self):
        answers = dict.fromkeys(("Wukk", "Sogg", "Yugg"), self.COMBAT)
        self.assertEqual(
            self.asked(answers, ["Sogg", "Yugg"]), ["Wukk", "Sogg", "Yugg"]
        )


if __name__ == "__main__":
    unittest.main()
