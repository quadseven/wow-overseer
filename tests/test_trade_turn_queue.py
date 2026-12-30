"""The trade turn in the bridge's campaign queue pass (#2262, #2261).

After a queued run ends, the queue yields the family's job for one turn and
then takes it back. Fake rows and fake adapters; no database.
"""

import asyncio
import dataclasses
import types
import unittest

import campaignqueue  # noqa: E402
import classic  # noqa: E402
import craft_rhythm  # noqa: E402
import jobs  # noqa: E402
import profloop  # noqa: E402
import raidrun  # noqa: E402
import townerrand  # noqa: E402
import tradeturn  # noqa: E402
from test_campaign_queue import FakeWorld, _Log, _load, _q, _queue_pass  # noqa: E402

SECONDS = 1200
TOWN_SECONDS = 600
RUN_END = 5000
NOW = 100000.0
LOW = {"Zug": {"Alchemy": 40}}
MAXED = {"Zug": {"Alchemy": classic.MAX_PROFESSION_SKILL}}


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def time(self):
        return self.now


class TurnWorld(FakeWorld):
    """The queue world plus the turn store, the run table and the skills."""

    def __init__(self):
        super().__init__([_q(1, "ragefire", 50, "queued", 0)])
        self.turns = {}
        self.last_end = None
        self.mid_run = False
        self.trades = LOW
        self.clock = Clock()
        self.saved = []
        self.log = _Log()
        self.held = set()
        self.seen = {}
        self.start_values = {}
        self.errand = False
        self.released = []
        self.errands = {}
        self.no_town = {}
        self.marks = {}
        self.last_source = ""
        self.lock = asyncio.Lock()
        # The profession loop's memory and its stored state (#3743).
        self.loops = {}
        self.yielded = set()
        self.stored_loops = {}
        self.loop_env = ""

    def restore_loop(self, key):
        if key in self.stored_loops:
            self.loops[key] = self.stored_loops[key]

    def fetch_turns(self):
        return dict(self.turns)

    def save_turn(self, family, turn):
        self.turns[family] = turn
        self.saved.append((family, turn))

    def fetch_end(self, names):
        self.end_reads = getattr(self, "end_reads", []) + [tuple(names)]
        return self.last_end

    def fetch_skills(self, names):
        return self.trades

    def hooks(self, seconds=SECONDS):
        world = self
        ns = _load(
            ["_trade_turn_pass", "_trade_turn_family", "_prof_loop_seed_yield"],
            {
                "profloop": types.SimpleNamespace(
                    families=lambda: profloop.families(
                        {profloop.ENV_SWITCH: world.loop_env}
                    )
                ),
                "_PROF_LOOPS": self.loops,
                "_PROF_LOOP_YIELD": self.yielded,
                "_prof_loop_restore": self.restore_loop,
                "asyncio": asyncio,
                "dataclasses": dataclasses,
                "campaignqueue": campaignqueue,
                "raidrun": raidrun,
                "tradeturn": tradeturn,
                "jobs": __import__("jobs"),
                "log": self.log,
                "time": self.clock,
                "TRADE_TURN_SECONDS": seconds,
                "_TRADE_TURN": self.held,
                "_fetch_trade_turns": self.fetch_turns,
                "_save_trade_turn": self.save_turn,
                "_fetch_last_run_end": self.fetch_end,
                "_fetch_trade_skills": self.fetch_skills,
                "_insert_job": self.insert_job,
                "TRADE_TURN_TOWN_SECONDS": TOWN_SECONDS,
                "_TRADE_TURN_SEEN": self.seen,
                "_TRADE_TURN_START": self.start_values,
                "craft_rhythm": craft_rhythm,
                "townerrand": townerrand,
                "_TOWN_ERRANDS": self.errands,
                "_TOWN_ERRAND_MARKS": self.marks,
                "_TRADE_TURN_NO_TOWN": self.no_town,
                "_town_errand_active": lambda names: self.errand,
                "_last_job_source": lambda name: self.last_source,
                "TOWN_ERRAND_SOURCE": "overseer:town-errand",
                "_cohort_of": lambda name: "Zug",
                "bonds": types.SimpleNamespace(head_of_family=lambda: "Zug"),
            },
        )

        async def mid_run(names):
            return world.mid_run

        async def release(names, leader, slot, label):
            world.released.append((list(names), leader, slot, label))

        me = types.SimpleNamespace(
            _mid_run=mid_run,
            _town_errand_release=release,
            _town_slot="own slot",
            _cohort_town_slot=lambda key: "slot of " + key,
            _town_errand_lock=lambda names: world.lock,
        )

        async def turn_pass(pending, fams):
            return await ns["_trade_turn_pass"](me, pending, fams)

        me._trade_turn_family = lambda *a: ns["_trade_turn_family"](me, *a)
        return {"_trade_turn_pass": turn_pass}

    def run_pass(self, seconds=SECONDS):
        lines = _queue_pass(
            self, extra={"_TRADE_TURN": self.held}, **self.hooks(seconds)
        )
        return lines + self.log.lines

    def zug(self):
        return self.row("Zug")

    def names(self):
        """The errand's key for the Zug family."""
        return tuple(sorted(r["name"] for r in self.family("Zug")))


def started_world():
    """Entry running, a run just ended."""
    w = TurnWorld()
    w.run_pass()
    assert w.zug()["job"] == "dungeon:ragefire", w.zug()["job"]
    w.last_end = RUN_END
    return w


class TheQueueYieldsForATurn(unittest.TestCase):
    def test_live_molten_core_order_keeps_raid_job_after_prior_run_end(self):
        w = TurnWorld()
        w.queue = [
            _q(1, "moltencore", 2, "active", 0),
            _q(2, "moltencore", 2, "queued", 1),
        ]
        for row in w.family("Zug"):
            row["job"] = "raid:moltencore"
        w.zug()["dungeon_runs_done"] = 1
        w.last_end = RUN_END

        w.run_pass()

        self.assertEqual("raid:moltencore", w.zug()["job"])
        self.assertEqual([], w.saved)
        self.assertEqual(["active", "queued"], [r["status"] for r in w.queue])

    def test_live_upper_spire_order_keeps_raid_job_after_prior_run_end(self):
        # #3743, 2026-12-20: the order started at 23:12:11 and the turn owed for
        # the run before it wrote quest over raid:ubrs at 23:15:54.
        w = TurnWorld()
        w.queue = [_q(1, "ubrs", 1, "active", 0)]
        for row in w.family("Zug"):
            row["job"] = "raid:ubrs"
        w.last_end = RUN_END

        w.run_pass()

        self.assertEqual({"raid:ubrs"}, {r["job"] for r in w.family("Zug")})
        self.assertEqual([], w.saved)
        self.assertEqual("active", w.queue[0]["status"])

    def test_finished_molten_core_order_gives_back_to_back_order_a_craft_turn(self):
        w = TurnWorld()
        w.queue = [
            _q(1, "moltencore", 2, "active", 0),
            _q(2, "moltencore", 2, "queued", 1),
        ]
        for row in w.family("Zug"):
            row["job"] = "raid:moltencore"
        w.zug()["dungeon_runs_done"] = 2
        w.last_end = RUN_END

        w.run_pass()
        self.assertEqual(["done", "queued"], [r["status"] for r in w.queue])
        self.assertEqual("quest", w.zug()["job"])

        w.run_pass()
        self.assertEqual({"Zug"}, w.held)
        self.assertEqual("queued", w.queue[1]["status"])
        w.insert_job("Zug", "craft", profloop.SOURCE)
        w.clock.now += 60
        w.run_pass()
        self.assertEqual("craft", w.zug()["job"])
        self.assertEqual("queued", w.queue[1]["status"])

        w.clock.now += SECONDS
        w.run_pass()
        self.assertEqual("active", w.queue[1]["status"])
        self.assertEqual("raid:moltencore", w.zug()["job"])

    def test_last_molten_core_order_releases_only_its_raid_job(self):
        w = TurnWorld()
        w.queue = [_q(1, "moltencore", 1, "active", 0)]
        for row in w.family("Zug"):
            row["job"] = "raid:ubrs"
        w.zug().update(job="raid:moltencore", dungeon_runs_done=1)

        w.run_pass()

        self.assertEqual("done", w.queue[0]["status"])
        self.assertEqual("quest", w.zug()["job"])
        for row in w.family("Zug"):
            if row["name"] != "Zug":
                self.assertEqual("raid:ubrs", row["job"])

    def test_the_job_is_not_the_queues_for_the_turn_and_comes_back(self):
        w = started_world()
        w.run_pass()
        self.assertEqual("quest", w.zug()["job"], "the turn handed the job off")
        self.assertIn("Zug", w.turns)
        # Mid turn: the queue neither re-asserts nor owns.
        w.clock.now += 600
        before = len(w.jobs)
        w.run_pass()
        self.assertEqual(before, len(w.jobs))
        self.assertEqual({"Zug"}, w.held)
        # Turn spent: the queue admits its entry again, same entry, same count.
        w.clock.now += 700
        w.zug()["dungeon_runs_done"] = 7
        w.run_pass()
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        self.assertEqual(7, w.zug()["dungeon_runs_done"], "the count was reset")
        self.assertEqual(set(), w.held)

    def test_the_last_run_is_the_familys_not_the_leaders(self):
        # #3805: read by the leader alone, a new leader's older run read as
        # a run that had just ended, and a second turn held the order.
        w = started_world()
        w.run_pass()
        family = {r["name"] for r in w.family("Zug")}
        self.assertTrue(w.end_reads)
        for names in w.end_reads:
            self.assertEqual(family, set(names))
        self.assertIn("leader_name IN ({holes})", campaignqueue.LAST_RUN_END_SQL)
        self.assertNotIn("leader_name = %s", campaignqueue.LAST_RUN_END_SQL)

    def test_no_second_turn_until_another_run_ends(self):
        w = started_world()
        w.run_pass()
        w.clock.now += SECONDS + 10
        w.run_pass()
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        starts = len(w.saved)
        w.clock.now += 5000
        w.run_pass()
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        self.assertEqual(starts, len(w.saved))
        w.last_end = RUN_END + 900
        w.run_pass()
        self.assertEqual("quest", w.zug()["job"])

    def test_a_restart_in_the_middle_resumes_the_same_turn(self):
        w = started_world()
        w.run_pass()
        started = w.turns["Zug"].started
        # A new process: nothing in memory, the store remains.
        w.held.clear()
        w.clock.now += 500
        w.run_pass()
        self.assertEqual(started, w.turns["Zug"].started)
        self.assertEqual({"Zug"}, w.held)
        self.assertEqual("quest", w.zug()["job"])

    def test_every_trade_at_the_cap_takes_no_turn_and_logs_why(self):
        w = started_world()
        w.trades = MAXED
        lines = w.run_pass()
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        skips = [ln for ln in lines if "trade turn" in ln and "skip" in ln]
        self.assertEqual(1, len(skips), lines)
        self.assertIn("cap", skips[0])
        self.assertIn("Zug", skips[0])
        # And the skip is said once per run.
        w.run_pass()
        self.assertEqual(1, len([ln for ln in w.log.lines if "skip" in ln]))

    def test_a_setting_of_zero_takes_no_turn_and_logs_why(self):
        w = started_world()
        lines = w.run_pass(seconds=0)
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        self.assertTrue([ln for ln in lines if "TRADE_TURN_SECONDS is 0" in ln])

    def test_a_run_in_progress_is_not_interrupted_and_entries_stand(self):
        w = started_world()
        w.mid_run = True
        w.run_pass()
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        self.assertEqual({}, w.turns)
        self.assertEqual(
            [("active", 50)], [(r["status"], r["runs_wanted"]) for r in w.queue]
        )

    def test_a_turn_changes_no_queue_entry(self):
        w = TurnWorld()
        w.queue = [
            _q(1, "ragefire", 50, "queued", 0),
            _q(2, "wailing", 50, "queued", 1),
        ]
        w.run_pass()
        w.last_end = RUN_END
        before = [(r["id"], r["keyword"], r["position"]) for r in w.queue]
        w.run_pass()
        w.clock.now += 3000
        w.run_pass()
        self.assertEqual(
            before, [(r["id"], r["keyword"], r["position"]) for r in w.queue]
        )

    def test_start_and_end_are_each_logged_once_with_the_family(self):
        w = started_world()
        w.run_pass()
        w.run_pass()
        w.clock.now += SECONDS + 1
        w.run_pass()
        w.run_pass()
        starts = [ln for ln in w.log.lines if "trade turn" in ln and "starts" in ln]
        ends = [ln for ln in w.log.lines if "trade turn" in ln and "ends" in ln]
        self.assertEqual(1, len(starts), w.log.lines)
        self.assertEqual(1, len(ends), w.log.lines)
        self.assertIn("Zug", starts[0])
        self.assertIn("Zug", ends[0])


class TheFinishedRaidReleasesTheOldQueuedSlice(unittest.TestCase):
    def test_yielded_slice_is_cleared_in_memory_and_persisted_for_restart(self):
        old = profloop.State(phase=profloop.GATHER, queued_since=42.0, yielded=True)
        loops = {}
        yielded = {"Zug"}
        saved = {}
        ns = _load(
            ["_prof_loop_release_after_mc"],
            {
                "_PROF_LOOPS": loops,
                "_PROF_LOOP_YIELD": yielded,
                "_prof_loop_restore": lambda key: loops.setdefault(key, old),
                "_prof_loop_keep": lambda key, state: saved.update({key: state}),
                "dataclasses": dataclasses,
            },
        )

        ns["_prof_loop_release_after_mc"]("Zug")

        self.assertFalse(loops["Zug"].yielded)
        self.assertEqual(0.0, loops["Zug"].queued_since)
        self.assertEqual(loops["Zug"], saved["Zug"])
        self.assertNotIn("Zug", yielded)


class TheTurnCountsTradeTimeInTheBridge(unittest.TestCase):
    def test_a_town_errand_holding_the_family_is_released_at_the_allowance(self):
        w = started_world()
        w.run_pass()  # the turn starts
        w.zug()["job"] = jobs.TOWN_RUN
        w.errand = True
        w.errands[w.names()] = townerrand.State(ended=7.0, phase=townerrand.GO)
        w.marks[w.names()] = {"vendor": 1.0}
        w.clock.now += TOWN_SECONDS - 10
        w.run_pass()
        self.assertEqual([], w.released, "released before the allowance was spent")
        w.clock.now += 10
        lines = w.run_pass()
        self.assertEqual(1, len(w.released), "the release path ran once")
        self.assertEqual("Zug", w.released[0][1])
        self.assertEqual(jobs.DEFAULT, w.zug()["job"], "the default job was written")
        said = [ln for ln in lines if "releases" in ln]
        self.assertEqual(1, len(said), lines)
        self.assertIn("Zug", said[0])
        self.assertIn(str(TOWN_SECONDS), said[0])
        # A later pass does not release again.
        w.clock.now += 30
        w.run_pass()
        self.assertEqual(1, len(w.released))
        # The errand is over in memory, with its marks dropped.
        self.assertFalse(w.errands[w.names()].active)
        self.assertEqual(7.0, w.errands[w.names()].ended)
        self.assertNotIn(w.names(), w.marks)

    def test_a_finished_errands_town_run_ends_the_turn_and_the_queue_takes_over(self):
        # Wow-dev 2026-11-13 (#2379): the errand released at 16:59 and left the
        # town run; the live turn made the queue yield, so the family idled for
        # the whole allowance and the turn after it.
        w = started_world()
        w.run_pass()  # the turn starts, job quest
        w.zug()["job"] = jobs.TOWN_RUN
        w.last_source = "overseer:town-errand"
        w.errand = False
        w.clock.now += 30
        lines = w.run_pass()
        self.assertTrue(w.turns["Zug"].over, "the turn outlived its errand")
        self.assertEqual(set(), w.held)
        self.assertEqual(
            "dungeon:ragefire", w.zug()["job"], "the queue did not take the family back"
        )
        self.assertTrue([ln for ln in lines if "errand that held" in ln], lines)

    def test_an_errand_mid_start_holds_the_turn_with_its_lock(self):
        w = started_world()
        w.run_pass()
        w.zug()["job"] = jobs.TOWN_RUN
        w.last_source = "overseer:town-errand"
        w.errand = False
        w.lock = types.SimpleNamespace(locked=lambda: True)
        w.clock.now += 30
        w.run_pass()
        self.assertFalse(w.turns["Zug"].over)
        self.assertEqual({"Zug"}, w.held)

    def errand_starts_during_the_pass(self, w, active):
        """The errand writes its town run after the pass read the jobs."""
        read = w.fetch_skills

        def skills(names):
            for row in w.family("Zug"):
                row["job"] = jobs.TOWN_RUN
            w.errand = active
            w.lock = types.SimpleNamespace(locked=lambda: not active)
            return read(names)

        w.fetch_skills = skills

    def test_a_turn_that_starts_leaves_a_new_errands_town_run_alone(self):
        # #4679: the turn wrote quest over the town run in the same second, and
        # the leader walked off while the errand waited in town for nobody.
        for active in (True, False):  # started, or mid start under its lock
            with self.subTest(active=active):
                w = started_world()
                self.errand_starts_during_the_pass(w, active)
                w.run_pass()
                self.assertFalse(w.turns["Zug"].over)
                self.assertEqual({jobs.TOWN_RUN}, {r["job"] for r in w.family("Zug")})

    def test_a_lock_with_no_errand_only_delays_the_default_job(self):
        w = started_world()
        w.lock = types.SimpleNamespace(locked=lambda: True)
        w.run_pass()
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        w.lock = types.SimpleNamespace(locked=lambda: False)
        w.clock.now += 30
        w.run_pass()
        self.assertEqual({jobs.DEFAULT}, {r["job"] for r in w.family("Zug")})

    def test_a_locked_errand_loop_does_not_release_a_dungeon_job_family(self):
        # Other loops hold the errand lock too (weapon skill, errand ticks); a
        # family on a dungeon job must not read as on an errand (review of #2384).
        w = started_world()
        w.run_pass()
        w.zug()["job"] = "dungeon:ragefire"
        w.clock.now += TOWN_SECONDS + 10
        w.run_pass()
        # The queue wrote its job back (the turn's pass had sent it to quest).
        w.zug()["job"] = "dungeon:ragefire"
        w.lock = types.SimpleNamespace(locked=lambda: True)
        w.clock.now += 30
        w.run_pass()
        self.assertEqual([], w.released, "released an errand that did not exist")

    def test_a_town_run_the_errand_did_not_write_keeps_the_old_clock(self):
        w = started_world()
        w.run_pass()
        w.zug()["job"] = jobs.TOWN_RUN
        w.last_source = "overseer:town-first"
        w.errand = False
        w.clock.now += 30
        w.run_pass()
        self.assertFalse(w.turns["Zug"].over)
        self.assertEqual({"Zug"}, w.held)

    def test_a_release_with_no_errand_in_memory_still_writes_the_default(self):
        # After a restart the errand is forgotten but the job is still town run.
        w = started_world()
        w.run_pass()
        w.zug()["job"] = jobs.TOWN_RUN
        w.errand = False
        w.turns["Zug"] = tradeturn.Turn(RUN_END, NOW, False, off=TOWN_SECONDS - 10)
        w.clock.now += 20
        w.run_pass()
        w.clock.now += 20
        w.run_pass()
        self.assertEqual(jobs.DEFAULT, w.zug()["job"])
        self.assertTrue(w.turns["Zug"].released)
        self.assertEqual({}, w.errands)

    def test_a_released_family_is_barred_from_a_new_errand_until_the_turn_ends(self):
        w = started_world()
        w.run_pass()
        w.zug()["job"] = jobs.TOWN_RUN
        w.errand = True
        w.clock.now += TOWN_SECONDS
        w.run_pass()  # releases
        self.assertIn(w.names(), w.no_town)
        # A held pass keeps it barred; a restart rebuilds it from the row.
        w.no_town.clear()
        w.zug()["job"] = jobs.DEFAULT
        w.errand = False
        w.clock.now += 30
        w.run_pass()
        self.assertIn(w.names(), w.no_town)
        # The turn ends: the bar is lifted.
        w.turns["Zug"] = tradeturn.Turn(
            RUN_END, NOW, False, counted=SECONDS - 5, off=TOWN_SECONDS, released=True
        )
        w.clock.now += 30
        w.run_pass()
        self.assertNotIn(w.names(), w.no_town)

    def test_a_turn_that_has_not_released_bars_nothing(self):
        w = started_world()
        w.run_pass()
        w.clock.now += 30
        w.run_pass()
        self.assertEqual({}, w.no_town)

    def test_a_dungeon_job_on_the_leader_mid_turn_is_sent_back_to_the_default(self):
        w = started_world()
        w.run_pass()
        w.zug()["job"] = "dungeon:ragefire"
        before = len(w.jobs)
        w.clock.now += 30
        w.run_pass()
        self.assertEqual(jobs.DEFAULT, w.zug()["job"])
        self.assertTrue(
            [j for j in w.jobs[before:] if j[1] == jobs.DEFAULT], w.jobs[before:]
        )

    def test_time_in_a_town_errand_inside_the_allowance_is_not_counted(self):
        w = started_world()
        w.run_pass()
        w.zug()["job"] = jobs.TOWN_RUN
        w.errand = True
        w.clock.now += TOWN_SECONDS - 100
        w.run_pass()
        self.assertEqual({"Zug"}, w.held, "the turn counted a town errand")
        self.assertEqual(0, w.turns["Zug"].counted)

    def test_the_end_line_states_the_seconds_and_each_trade_moved(self):
        w = started_world()
        w.run_pass()
        w.clock.now += 600
        w.run_pass()
        w.trades = {"Zug": {"Alchemy": 52}}
        w.clock.now += 600
        lines = w.run_pass()
        ends = [ln for ln in lines if "trade turn" in ln and "ends" in ln]
        self.assertEqual(1, len(ends), lines)
        self.assertIn("1200 seconds counted", ends[0])
        self.assertIn("0 seconds off a trade job", ends[0])
        self.assertIn("Zug Alchemy 40->52", ends[0])

    def test_after_a_restart_the_end_line_says_the_start_values_are_unknown(self):
        w = started_world()
        w.run_pass()
        w.seen.clear()
        w.start_values.clear()
        w.turns["Zug"] = tradeturn.Turn(
            RUN_END, NOW, False, counted=SECONDS - 10, off=30.0
        )
        w.clock.now += 20
        w.run_pass()  # first pass after the restart: no earlier pass to measure
        w.clock.now += 20
        lines = w.run_pass()
        ends = [ln for ln in lines if "trade turn" in ln and "ends" in ln]
        self.assertEqual(1, len(ends), lines)
        self.assertIn("start values are unknown", ends[0])
        self.assertIn("30 seconds off a trade job", ends[0])


class ARestartKeepsTheLoopsYield(unittest.TestCase):
    """A bridge restart must not give a yielded family a trade turn (#3743).

    On 2026-12-05 the bridge restarted while both Molten Core orders were in
    ASSEMBLE. The yield lived in memory only, the turn's HOLD wrote every
    member's job back to quest 56 seconds later, and both raids disbanded.
    """

    def restarted(self, stored_yield, in_loop="Zug"):
        w = started_world()
        w.run_pass()  # the turn starts: the job goes to the default
        w.loop_env = in_loop
        w.stored_loops["Zug"] = profloop.State(
            phase=profloop.GATHER, queued_since=1.0, yielded=stored_yield
        )
        # The queue's own job stands on the family, as it did for the raid.
        for row in w.family("Zug"):
            row["job"] = "dungeon:ragefire"
        # A new process: nothing in memory, the stores remain.
        w.held.clear()
        w.seen.clear()
        w.loops.clear()
        w.yielded.clear()
        w.clock.now += 30
        w.run_pass()
        return w

    def test_a_stored_yield_keeps_the_queue_job_after_a_restart(self):
        w = self.restarted(stored_yield=True)
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        self.assertIn("Zug", w.yielded)
        self.assertNotIn("Zug", w.held)

    def test_no_stored_yield_leaves_the_live_turn_as_it_was(self):
        w = self.restarted(stored_yield=False)
        self.assertEqual(jobs.DEFAULT, w.zug()["job"])
        self.assertEqual({"Zug"}, w.held)

    def test_a_family_outside_the_loop_is_not_seeded(self):
        w = self.restarted(stored_yield=True, in_loop="Grug")
        self.assertNotIn("Zug", w.yielded)
        self.assertEqual(jobs.DEFAULT, w.zug()["job"])

    def test_an_old_live_turn_recovers_after_the_queue_stalls(self):
        w = self.restarted(stored_yield=True)
        w.clock.now = w.turns["Zug"].started + tradeturn.OWNED_CEILING_SECONDS + 1
        lines = w.run_pass()
        self.assertEqual(jobs.DEFAULT, w.zug()["job"])
        self.assertIn("Zug", w.held)
        self.assertTrue(any("queue -> trade" in line for line in lines), lines)

    def test_an_old_turn_does_not_interrupt_a_run_inside(self):
        w = self.restarted(stored_yield=True)
        w.mid_run = True
        w.clock.now = w.turns["Zug"].started + tradeturn.OWNED_CEILING_SECONDS + 1
        w.run_pass()
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        self.assertNotIn("Zug", w.held)

    def test_recovered_turn_ends_then_the_queue_gets_a_cooldown(self):
        w = self.restarted(stored_yield=True)
        w.clock.now = w.turns["Zug"].started + tradeturn.OWNED_CEILING_SECONDS + 1
        w.run_pass()
        w.clock.now += SECONDS + 1
        w.run_pass()
        self.assertTrue(w.turns["Zug"].over)
        self.assertEqual(w.clock.now, w.turns["Zug"].finished_at)
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        w.held.clear()
        w.seen.clear()
        w.loops.clear()
        w.yielded.clear()
        w.clock.now += 1
        w.run_pass()
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        self.assertEqual(set(), w.held)

    def test_the_other_family_recovers_its_own_saved_turn(self):
        w = TurnWorld()
        w.queue = [dict(_q(1, "ragefire", 50, "queued", 0), family="Grug")]
        w.trades = {"Og": {"Tailoring": 157}}
        w.run_pass()
        w.last_end = RUN_END
        w.run_pass()
        w.loop_env = "Grug"
        w.stored_loops["Grug"] = profloop.State(
            phase=profloop.GATHER, queued_since=1.0, yielded=True
        )
        for row in w.family("Grug"):
            row["job"] = "dungeon:ragefire"
        w.held.clear()
        w.seen.clear()
        w.loops.clear()
        w.yielded.clear()
        w.clock.now += 30
        w.run_pass()
        self.assertEqual("dungeon:ragefire", w.row("Grug")["job"])
        w.clock.now = w.turns["Grug"].started + tradeturn.OWNED_CEILING_SECONDS + 1
        w.run_pass()
        self.assertEqual(jobs.DEFAULT, w.row("Grug")["job"])
        self.assertIn("Grug", w.held)


class ASavedTurnKeepsItsCounts(unittest.TestCase):
    """The store through a fake connection that keeps one row per family."""

    def store(self):
        rows = {}

        class Cursor:
            def execute(self, sql, params=()):
                self.sql = sql
                if sql.startswith("INSERT"):
                    head = sql.split("(", 1)[1].split(")", 1)[0]
                    cols = [c.strip() for c in head.split(",")]
                    row = dict(zip(cols, params, strict=True))
                    rows[row["family"]] = row

            def fetchall(self):
                head = self.sql.split("SELECT ", 1)[1].split(" FROM")[0]
                cols = [c.strip() for c in head.split(",")]
                return [{c: row[c] for c in cols} for row in rows.values()]

            def cursor(self):
                return self

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return rows, Cursor

    def test_counted_time_and_allowance_used_read_back(self):
        rows, connect = self.store()
        ns = _load(
            ["_fetch_trade_turns", "_save_trade_turn"],
            {
                "campaignqueue": campaignqueue,
                "tradeturn": tradeturn,
                "_connect": connect,
                "pymysql": types.SimpleNamespace(
                    err=types.SimpleNamespace(MySQLError=OSError)
                ),
            },
        )
        saved = tradeturn.Turn(
            RUN_END,
            NOW,
            True,
            counted=312.5,
            off=90.0,
            released=True,
            finished_at=NOW + 300,
        )
        ns["_save_trade_turn"]("Zug", saved)
        self.assertEqual({"Zug": saved}, ns["_fetch_trade_turns"]())


class TheOtherPassesSeeNoQueueDuringATurn(unittest.TestCase):
    def owns(self, held, family="Zug", dungeon=False):
        ns = _load(
            ["_queue_owns_job"],
            {
                "campaignqueue": campaignqueue,
                "log": _Log(),
                "_cohort_of": lambda name: "Zug",
                "bonds": types.SimpleNamespace(head_of_family=lambda: "Zug"),
                "_fetch_queue_rows": lambda: [_q(1, "ragefire", 50, "active", 0)],
                "_PACE_QUESTING": {},
                "_BAG_HOLD_STUCK": {},
                "_TRADE_TURN": held,
            },
        )
        return ns["_queue_owns_job"](family, dungeon)

    def test_the_queue_does_not_own_the_job_during_a_turn(self):
        self.assertFalse(self.owns({"Zug"}))

    def test_it_owns_the_job_again_when_the_turn_is_over(self):
        self.assertTrue(self.owns(set()))

    def test_the_dungeon_lease_still_sees_the_queue(self):
        self.assertTrue(self.owns({"Zug"}, dungeon=True))

    def test_another_family_is_untouched(self):
        self.assertTrue(self.owns({"Thrak"}))


class TheCampaignPassHidesTheFamilyFromTravelDuringATurn(unittest.TestCase):
    def test_learn_trips_and_town_errands_see_an_empty_queue(self):
        w = started_world()
        seen = []
        w.run_pass()  # starts the turn
        hooks = w.hooks()
        inner = hooks["_trade_turn_pass"]

        async def watching(pending, fams):
            kept = await inner(pending, fams)
            seen.append(sorted(kept))
            return kept

        _queue_pass(w, extra={"_TRADE_TURN": w.held}, _trade_turn_pass=watching)
        self.assertEqual([[]], seen)


class AFinishedTurnDoesNotKeepAStaleYield(unittest.TestCase):
    """A yielded family whose last turn is finished still gets its next turn
    at the ceiling (#2413).

    Live 2026-12-19: Grug and Zug both stored `yielded: true` with a queued run
    that had not opened for days, and their last turn rows were finished. The
    handoff of #3867 cleared a yield only for a LIVE turn, so a finished turn
    plus a stored yield took no new turn: the smiths never got a craft window.
    """

    def finished(self):
        w = TurnWorld()
        w.run_pass()
        w.last_end = RUN_END
        w.run_pass()  # the turn starts
        w.clock.now += SECONDS + 1
        w.run_pass()  # and is spent
        self.assertTrue(w.turns["Zug"].over)
        self.finished_at = w.turns["Zug"].finished_at
        # The profession loop yielded again for the queued run that never
        # opens, and the queue's job stands on the family.
        w.yielded.add("Zug")
        w.held.clear()
        for row in w.family("Zug"):
            row["job"] = "dungeon:ragefire"
        return w

    def test_a_finished_turn_past_the_ceiling_takes_a_new_turn(self):
        w = self.finished()
        w.clock.now = self.finished_at + tradeturn.OWNED_CEILING_SECONDS + 1
        lines = w.run_pass()
        self.assertEqual(jobs.DEFAULT, w.zug()["job"])
        self.assertIn("Zug", w.held)
        self.assertNotIn("Zug", w.yielded)
        self.assertTrue(any("queue -> trade" in line for line in lines), lines)

    def test_a_run_inside_keeps_the_queue_job(self):
        w = self.finished()
        w.mid_run = True
        w.clock.now = self.finished_at + tradeturn.OWNED_CEILING_SECONDS + 1
        w.run_pass()
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        self.assertNotIn("Zug", w.held)
        self.assertIn("Zug", w.yielded)

    def test_a_finished_turn_inside_its_cooldown_keeps_the_yield(self):
        w = self.finished()
        w.clock.now = self.finished_at + tradeturn.OWNED_CEILING_SECONDS - 1
        w.run_pass()
        self.assertEqual("dungeon:ragefire", w.zug()["job"])
        self.assertNotIn("Zug", w.held)
        self.assertIn("Zug", w.yielded)


if __name__ == "__main__":
    unittest.main()
