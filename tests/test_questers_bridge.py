"""The bridge's quester pass (#924), driven for real with the reads stubbed:
each quester's move becomes a guild job step, a quest found broken is written
into the quest ledger with its reason, and the five share their quests."""

import asyncio
import types
import unittest
from unittest import mock

import deathloop
import guildjobs
import questers
import raidteams
from test_guildsocial_bridge import bridge
from test_questers import (
    ELWYNN,
    NORTHSHIRE,
    NO_TRANSPORT,
    ORC,
    REDRIDGE,
    crossing_row,
    giver,
    quest,
    started,
    ended,
    spawn,
    world,
)
from test_questers_chests import ARUGAL_FOLLY, REMEDY, arugals_folly_world

SILVERPINE = 130


def quester(name="Mirra", **kw):
    base = dict(
        name=name,
        level=2,
        race=1,
        class_id=5,
        map_id=0,
        x=10.0,
        y=0.0,
        zone_id=ELWYNN,
        online=True,
    )
    base.update(kw)
    return questers.Member(**base)


def erland_world():
    row = quest(
        435,
        SILVERPINE,
        11,
        min_level=10,
        count=0,
        title="Escorting Erland",
    )
    return questers.catalogue(
        [row],
        [
            giver(435, "start", 900435, 900435, 0, 0),
            giver(435, "end", 900435, 900435, 0, 0),
        ],
        [spawn(900435, 900435, 0, 0, level=11)],
        [],
        [started(435, 900435)],
        [ended(435, 900435)],
    )


def argent_dawn_world():
    return questers.catalogue(
        [quest(5401, ELWYNN, 57, title="Argent Dawn Commission")],
        [
            giver(5401, "start", 1001, 100, 0, 0),
            giver(5401, "end", 1001, 100, 0, 0),
        ],
        [],
        [],
        [started(5401, 100)],
        [ended(5401, 100)],
    )


class Pass:
    """A bridge with only what the quester pass reads, and what it wrote."""

    def __init__(
        self,
        members,
        ledger=None,
        ledger_reasons=None,
        cat=None,
        broken=None,
        clock=None,
        judged=None,
        death_facts=None,
        death_error=None,
        aims=None,
        aim_error=None,
        active_steps=None,
        avoid_memos=None,
        freed_markers=(),
    ):
        self.members = list(members)
        self.avoid_memos = dict(avoid_memos or {})
        # The quests a questtickets pass has freed (#4540): what the bridge's
        # freed read answers this pass.
        self.freed_markers = frozenset(freed_markers)
        self.avoid_writes, self.avoid_drops = [], []
        self.ledger = dict(ledger or {})
        self.ledger_reasons = dict(ledger_reasons or {})
        self.cat = cat or world()
        self.broken = {name: dict(rows) for name, rows in (broken or {}).items()}
        self.clock = dict(clock or {})
        self.broken_written = None
        self.judged = dict(judged or {})
        self.death_facts = death_facts or {"loops": {}, "recent": (), "leveling": None}
        self.death_error = death_error
        self.aims = dict(aims or {})
        self.aim_error = aim_error
        self.judged_written = None
        self.hunts_open = 0
        self.crossings = ()
        # The crossing rows open on the realm; None is a count not read.
        self.open_crossings = None
        # The members of the guild runs queued or inside.
        self.in_runs = ()
        self.tried = ()
        self.started, self.recorded, self.shared, self.asked = [], [], [], []
        self.self = types.SimpleNamespace(
            _job_steps=dict(active_steps or {}),
            _guild_walk_cap=lambda: 0,
            _start_quester_step=self._start,
        )
        # The sale's retry gate reads this quester's sale walk rows (#1813).
        self.retry_rows = []
        # The gear the families' bag floor relief lets a full quester sell
        # (bridge._quester_floor_relief): none unless a test names it.
        self.relief = lambda _member, _carried: frozenset()
        for method in (
            "_quester_ledger",
            "_quester_start",
            "_start_quester_boats",
            "_begin_quester_move",
            "_quester_death_loop_step",
            "_quester_may_sell",
            "_retry_held",
        ):
            setattr(
                self.self,
                method,
                types.MethodType(getattr(bridge.Bridge, method), self.self),
            )

    def _start(self, step, cap):
        # The step runs and ends before the next pass.
        self.started.append(step)
        self.self._job_steps.pop(step.holder, None)

    def _facts(self, names):
        self.asked.append(list(names))
        return (
            self.members,
            self.tried,
            self.ledger,
            self.hunts_open,
            self.crossings,
            self.ledger_reasons,
        )

    def _death_facts(self, _members):
        if self.death_error is not None:
            raise self.death_error
        return self.death_facts

    def _roster_aims(self, _names):
        if self.aim_error is not None:
            raise self.aim_error
        return dict(self.aims)

    def _write_memos(self, _clock, broken, _now):
        self.broken_written = {name: dict(rows) for name, rows in broken.items()}

    def _avoid_upsert(self, kind, subject, value, _since, expires):
        self.avoid_writes.append((subject, value, expires))

    def _avoid_delete(self, kind, subject):
        self.avoid_drops.append(subject)

    def _write_judged(self, judged, _now):
        self.judged_written = dict(judged)

    def run(self, now=0.0):
        async def to_thread(fn, *args, **kwargs):
            return fn(*args, **kwargs)

        with (
            mock.patch.multiple(
                bridge,
                _quester_memos=lambda: (self.clock, self.broken),
                _quester_memos_write=self._write_memos,
                _quester_judged=lambda: dict(self.judged),
                _quester_judged_write=self._write_judged,
                _quester_catalogue=lambda: self.cat,
                _fetch_quester_facts=self._facts,
                _crossings_open=lambda: self.open_crossings,
                _crossings_held=dict,
                _active_guild_run_names=lambda: list(self.in_runs),
                _fetch_quester_death_facts=self._death_facts,
                _roster_aims=self._roster_aims,
                _record_quest_broken=lambda b: self.recorded.append(b) or True,
                _share_family_quests=lambda *a: self.shared.append(a),
                _retry_rows=lambda _holder, _source: list(self.retry_rows),
                _death_avoid_memos=lambda: dict(self.avoid_memos),
                _quester_freed_quests=lambda: self.freed_markers,
                _quester_floor_relief=self.relief,
                _memo_upsert=self._avoid_upsert,
                _memo_delete=self._avoid_delete,
            ),
            mock.patch.object(bridge.asyncio, "to_thread", to_thread),
            mock.patch.object(bridge.time, "time", return_value=now),
            mock.patch.object(bridge.time, "monotonic", return_value=now),
        ):
            asyncio.run(bridge.Bridge._quester_once(self.self))
        return self


class TheQuesterPass(unittest.TestCase):
    def test_an_active_step_holds_quest_planning_in_a_death_loop(self):
        member = quester(
            name="Hoofa",
            level=37,
            map_id=0,
            zone_id=405,
        )
        loop = deathloop.Loop(
            name="Hoofa",
            zone=405,
            map_id=0,
            deaths=6,
            killer="Raging Thunder Lizard",
            level=37,
            first_age=3600,
            last_age=60,
        )
        run = Pass(
            [member],
            active_steps={"Hoofa": 100.0},
            death_facts={"loops": {"Hoofa": loop}, "recent": (), "leveling": None},
        ).run(now=100.0)

        self.assertEqual(run.started, [])
        self.assertEqual(run.self._job_steps, {"Hoofa": 100.0})

    def test_a_quester_in_a_guild_run_is_not_sent_home(self):
        """A run's tank was sent home by hearthstone out of its dungeon."""
        member = quester(name="Hoofa", level=37, map_id=0, zone_id=405, home_zone=1)
        loop = deathloop.Loop(
            name="Hoofa",
            zone=405,
            map_id=0,
            deaths=6,
            killer="Raging Thunder Lizard",
            level=37,
            first_age=3600,
            last_age=60,
        )
        facts = {"loops": {"Hoofa": loop}, "recent": (), "leveling": None}
        run = Pass([member], death_facts=facts)
        run.in_runs = ("Hoofa",)
        self.assertEqual(run.run(now=100.0).started, [])

    def test_a_quester_in_a_death_loop_uses_the_shared_hearth_escape(self):
        member = quester(
            name="Hoofa",
            level=37,
            map_id=0,
            zone_id=405,
            home_map=0,
            home_zone=1,
            home_x=50.0,
            home_y=50.0,
        )
        loop = deathloop.Loop(
            name="Hoofa",
            zone=405,
            map_id=0,
            deaths=6,
            killer="Raging Thunder Lizard",
            level=37,
            first_age=3600,
            last_age=60,
        )
        run = Pass(
            [member],
            cat=world(),
            death_facts={"loops": {"Hoofa": loop}, "recent": (), "leveling": None},
        ).run(now=100.0)

        self.assertEqual(len(run.started), 1)
        self.assertEqual(run.started[0].action, "hearth")
        self.assertIn("Hoofa hearths home", run.started[0].said)

    def test_unreadable_death_facts_rethrow_without_planning(self):
        run = Pass(
            [quester()],
            death_error=bridge.pymysql.err.OperationalError("test read failure"),
        )
        with self.assertRaises(bridge.pymysql.err.OperationalError):
            run.run(now=100.0)

        self.assertEqual(run.started, [])
        self.assertEqual(run.shared, [])
        self.assertIsNone(run.broken_written)

    def test_the_roster_aim_reaches_the_plan_before_nearer_work(self):
        member = quester(
            level=10,
            zone_id=NORTHSHIRE,
            quest_log={1: questers.STATUS_INCOMPLETE},
            quest_progress={1: 0},
            quest_objectives={1: {}},
            quest_item_objectives={1: {}},
        )
        ordinary = Pass([member]).run()
        self.assertEqual(ordinary.started[0].key, 7)

        aimed = Pass([member], aims={"Mirra": 1}).run()
        (step,) = aimed.started
        self.assertEqual(step.key, 1)
        self.assertEqual(
            [row.command for row in step.rows],
            ["hunt-spawn creature:200 count:8 max:480"],
        )

    def test_an_unreadable_roster_aim_keeps_the_ordinary_order(self):
        member = quester(
            level=10,
            zone_id=NORTHSHIRE,
            quest_log={1: questers.STATUS_INCOMPLETE},
            quest_progress={1: 0},
            quest_objectives={1: {}},
            quest_item_objectives={1: {}},
        )

        run = Pass(
            [member],
            aim_error=bridge.pymysql.err.OperationalError("test aim read failure"),
        ).run(now=100.0)

        (step,) = run.started
        self.assertEqual(step.key, 7)

    def test_a_quest_waiting_for_a_hunt_slot_does_not_stall(self):
        # The item/dropper values mirror the ticket's world rows in the
        # quest, loot and spawn row shapes read by questers and classquest.
        wanted = quest(398, 85, 10, min_level=4, title="Wanted: Maggot Eye")
        wanted.update(item1=3635, item_count1=1)
        cat = questers.catalogue(
            [wanted],
            [
                giver(398, "start", 5398, 100, 0, 0),
                giver(398, "end", 5399, 101, 0, 0),
            ],
            [spawn(51753, 1753, 20, 0, level=0, name="Maggot Eye")],
            [{"item": 3635, "entry": 1753}],
            [{"quest": 398, "kind": "creature", "entry": 100}],
            [{"quest": 398, "kind": "creature", "entry": 101}],
        )
        member = quester(
            name="Quester",
            level=10,
            zone_id=85,
            x=20.0,
            quest_log={398: questers.STATUS_INCOMPLETE},
            quest_progress={398: 0},
            quest_objectives={398: {}},
            quest_item_objectives={398: {3635: 0}},
        )
        clock = questers.Clock()
        started = []
        bridge_state = types.SimpleNamespace(
            _job_steps={},
            _quester_last={},
            _start_quester_step=lambda step, cap: started.append(step),
        )
        bridge_state._begin_quester_move = types.MethodType(
            bridge.Bridge._begin_quester_move, bridge_state
        )

        first = questers.plan(cat, member, clock, 0.0)
        self.assertEqual((first.move.kind, first.move.quest), ("hunt", 398))
        self.assertFalse(
            bridge.Bridge._quester_start(
                bridge_state, member, first, cat, 0, 0.0, hunt=False
            )
        )
        self.assertEqual(started, [])

        for minute in range(5, 125, 5):
            waiting = questers.plan(
                cat,
                member,
                clock,
                minute * 60.0,
                last_quest=bridge_state._quester_last.get(member.name, 0),
            )

        self.assertEqual(waiting.broken, ())
        ready = questers.plan(cat, member, clock, 7500.0)
        self.assertTrue(
            bridge.Bridge._quester_start(
                bridge_state, member, ready, cat, 0, 7500.0, hunt=True
            )
        )
        self.assertEqual(
            [row.command for row in started[0].rows],
            ["hunt-spawn creature:1753 item:3635 count:1 max:480"],
        )

    def test_a_stalled_quest_with_remote_droppers_is_retried_and_unheld(self):
        wanted = quest(180, REDRIDGE, 26, title="Wanted: Lieutenant Fangore")
        wanted.update(item1=3632, item_count1=1)
        cat = questers.catalogue(
            [wanted],
            [
                giver(180, "start", 5180, 187, 0, 0),
                giver(180, "end", 5181, 187, 400, 0),
            ],
            [spawn(5703, 703, 100, 0, level=26, map_id=0)],
            [{"item": 3632, "entry": 703}],
            [{"quest": 180, "kind": "creature", "entry": 187}],
            [{"quest": 180, "kind": "creature", "entry": 187}],
        )
        sylvi = quester(
            name="Sylvi",
            level=28,
            race=4,
            map_id=1,
            zone_id=1657,
            quest_log={180: questers.STATUS_INCOMPLETE},
            quest_progress={180: 0},
            quest_objectives={180: {}},
        )
        clock = {
            "Sylvi:180": [
                [questers.STATUS_INCOMPLETE, 0],
                questers.STALL_SECONDS,
                questers.STALL_SECONDS,
            ]
        }
        run = Pass(
            [sylvi],
            cat=cat,
            broken={"Sylvi": {180: questers.STALLED}},
            clock=clock,
        ).run()

        self.assertEqual(
            [r.command for r in run.started[0].rows], ["cross-to-map map:0"]
        )
        self.assertEqual(run.broken_written, {"Sylvi": {}})
        self.assertEqual(run.recorded, [])
        self.assertEqual(run.judged_written, {"Sylvi": frozenset({180})})

        # The same stall held again: judged once retried, so it stays held.
        again = Pass(
            [sylvi],
            cat=cat,
            broken={"Sylvi": {180: questers.STALLED}},
            clock=clock,
            judged=run.judged_written,
        ).run()
        self.assertEqual(again.broken_written, {"Sylvi": {180: questers.STALLED}})
        self.assertEqual(again.judged_written, {"Sylvi": frozenset({180})})

    def test_it_reads_the_questers_and_nobody_else(self):
        run = Pass([quester()]).run()
        self.assertEqual(run.asked, [sorted(raidteams.quester_names())])

    def test_a_quester_takes_the_nearest_open_quest_of_its_zone(self):
        run = Pass([quester(x=0.0)]).run()
        (step,) = run.started
        self.assertEqual(step.holder, "Mirra")
        self.assertEqual(
            step.walk.command.split()[:2], ["walk-to-spawn", "creature:1001"]
        )
        self.assertEqual([r.command for r in step.rows], ["take quest:1"])

    def test_kobold_camp_cleanup_walks_inside_the_quest_givers_reach(self):
        cat = world(
            extra_quests=[
                quest(7, 9, 2, kill=40, count=8, title="Kobold Camp Cleanup")
            ],
            extra_givers=[
                giver(7, "start", 1007, 197, 55, 0),
                giver(7, "end", 1007, 197, 55, 0),
            ],
            extra_starts=[started(7, 197)],
            extra_ends=[ended(7, 197)],
            extra_spawns=[spawn(2007, 40, 250, 0)],
            drop={1001},
        )
        run = Pass(
            [quester(x=55.0, quests_done=frozenset({1, 2, 3, 6}))], cat=cat
        ).run()
        (step,) = run.started
        self.assertEqual([r.command for r in step.rows], ["take quest:7"])
        self.assertEqual(step.walk.command, "walk-to-spawn creature:1007 near:1")

        hand_in = Pass(
            [quester(quest_log={7: questers.STATUS_COMPLETE})], cat=cat
        ).run()
        (step,) = hand_in.started
        self.assertEqual([r.command for r in step.rows], ["turnin quest:7"])
        self.assertEqual(step.walk.command, "walk-to-spawn creature:1007 near:1")

        hunt = Pass(
            [
                quester(
                    quest_log={7: questers.STATUS_INCOMPLETE},
                    quests_done=frozenset({1, 2, 3, 6}),
                    x=225.0,
                )
            ],
            cat=cat,
        ).run()
        (step,) = hunt.started
        self.assertEqual(
            [r.command for r in step.rows], ["hunt-spawn creature:40 count:8 max:480"]
        )
        self.assertEqual(step.walk.command, "walk-to-spawn creature:2007 near:12")

    def test_it_moves_zones_only_when_nothing_in_its_zone_is_left(self):
        left = Pass([quester(level=5, quests_done=frozenset({1, 3, 6}))]).run()
        self.assertEqual([r.command for r in left.started[0].rows], ["take quest:2"])
        done = Pass([quester(level=5, quests_done=frozenset({1, 2, 3, 6}))]).run()
        self.assertEqual([r.command for r in done.started[0].rows], ["take quest:20"])

    def test_a_held_instance_chest_stall_rewrites_the_ledger_reason(self):
        key = ("Mirra", ARUGAL_FOLLY)
        run = Pass(
            [
                quester(
                    level=12,
                    zone_id=SILVERPINE,
                    quest_log={ARUGAL_FOLLY: questers.STATUS_INCOMPLETE},
                    quest_progress={ARUGAL_FOLLY: 0},
                    quest_item_objectives={ARUGAL_FOLLY: {REMEDY: 0}},
                )
            ],
            ledger={key: questers.LEDGER_STALLED},
            ledger_reasons={key: questers.STALLED},
            cat=arugals_folly_world(),
            broken={"Mirra": {ARUGAL_FOLLY: questers.STALLED}},
        ).run()

        self.assertEqual(
            [(b.quest, b.reason) for b in run.recorded],
            [(ARUGAL_FOLLY, questers.STALLED_INSTANCE_CHEST)],
        )
        self.assertEqual(
            run.broken_written,
            {"Mirra": {ARUGAL_FOLLY: questers.STALLED_INSTANCE_CHEST}},
        )

    def test_a_crossing_the_world_refused_for_good_is_not_written_every_pass(self):
        # Two death knights in Acherus asked for Kalimdor 1,097 times in a day
        # (2026-10-18); the quester pass reads the crossing rows and holds it.
        member = quester(level=5, quests_done=frozenset({1, 2, 3, 6, 20, 30}))
        cat = world(
            extra_quests=[quest(40, 148, 4, title="Darkshore Fish")],
            extra_givers=[
                giver(40, "start", 1040, 140, 0, 0, map_id=1),
                giver(40, "end", 1040, 140, 0, 0, map_id=1),
            ],
        )
        first = Pass([member], cat=cat).run()
        self.assertEqual(
            [(r.command, r.source) for r in first.started[0].rows],
            [("cross-to-map map:1", "guildjobs:quester-cross:Mirra")],
        )
        walled = Pass([member], cat=cat)
        walled.crossings = guildjobs.recent_from_rows(
            [crossing_row(NO_TRANSPORT, False, age=3)]
        )
        self.assertEqual(walled.run().started, [])

    def test_a_quester_already_on_a_step_is_given_no_other(self):
        run = Pass([quester()])
        run.self._job_steps["Mirra"] = bridge.time.monotonic()
        run.run()
        self.assertEqual(run.started, [])

    def test_a_step_that_fails_to_start_leaves_no_marker_holding_the_quester(self):
        run = Pass([quester(x=0.0)])

        def refuse(step, cap):
            raise RuntimeError("no task")

        run.self._start_quester_step = refuse
        with self.assertRaises(RuntimeError):
            run.run()
        self.assertNotIn("Mirra", run.self._job_steps)

    def test_the_five_of_a_guild_share_their_quests(self):
        names = sorted(raidteams.quester_names("Cave"))
        run = Pass([quester(n) for n in names]).run()
        self.assertEqual([a[0] for a in run.shared], [names])

    def test_a_stalled_quest_is_recorded_broken_with_its_reason_and_dropped(self):
        member = quester(quest_log={1: 3}, quests_done=frozenset({2, 3}), x=150.0)
        run = Pass([member])
        for minute in range(0, 125, 5):
            run.started.clear()
            run.run(now=minute * 60.0)
        self.assertEqual(
            [(b.name, b.quest, b.reason, b.held) for b in run.recorded],
            [("Mirra", 1, questers.STALLED, True)],
        )
        (step,) = run.started
        self.assertEqual([r.command for r in step.rows], ["abandon quest:1"])

    def test_erland_world_rows_leave_no_move_and_explain_why_no_quester_can_finish(
        self,
    ):
        cat = erland_world()
        held = cat.quest(435)
        self.assertEqual(
            (held.kills, held.items, held.objects, held.uses), ((), (), (), ())
        )
        member = quester(
            name="Quester",
            level=11,
            race=ORC,
            zone_id=SILVERPINE,
            quest_log={435: questers.STATUS_INCOMPLETE},
        )
        run = Pass([member], cat=cat)
        for minute in range(0, 121, 5):
            run.started.clear()
            run.run(now=minute * 60.0)
            if minute < 120:
                self.assertEqual(run.started, [])
                self.assertEqual(run.recorded, [])
        self.assertEqual(
            [(b.quest, b.reason, b.held) for b in run.recorded],
            [
                (
                    435,
                    "the world rows define no required creature, item, or object "
                    "objective a quester can work",
                    True,
                )
            ],
        )
        (step,) = run.started
        self.assertEqual([r.command for r in step.rows], ["abandon quest:435"])

    def test_a_broken_quest_the_ledger_holds_is_not_written_again(self):
        member = quester(quest_log={3: 1})
        cat = world(drop={1003})
        run = Pass([member], cat=cat).run()
        self.assertEqual(
            [(b.quest, b.reason) for b in run.recorded], [(3, questers.ENDER_MISSING)]
        )
        run.ledger[("Mirra", 3)] = "broken"
        run.recorded.clear()
        run.run()
        self.assertEqual(run.recorded, [])

    def test_owned_unique_reward_clears_stale_turn_in_refusal_memo(self):
        member = quester(
            quest_log={5401: questers.STATUS_INCOMPLETE},
            owned_unique_rewards={5401: 12846},
        )
        memo = "the turn-in NPC would not take it: the core will not reward it now"
        run = Pass(
            [member],
            broken={"Mirra": {5401: memo, 2: questers.ENDER_MISSING}},
            ledger={("Mirra", 5401): "taken", ("Mirra", 2): "broken"},
            ledger_reasons={("Mirra", 2): questers.ENDER_MISSING},
        ).run()

        self.assertEqual(run.recorded, [])
        self.assertEqual(run.broken_written, {"Mirra": {2: questers.ENDER_MISSING}})

    def test_a_no_objective_reward_hold_clears_its_stale_memo(self):
        # Quest 5401 stays active and incomplete while its unique reward is
        # owned: the plan holds it, so a no-objective row an earlier pass
        # wrote must not be put back over the ledger's taken row.
        member = quester(
            level=57,
            quest_log={5401: questers.STATUS_INCOMPLETE},
            owned_unique_rewards={5401: 12846},
        )
        run = Pass(
            [member],
            cat=argent_dawn_world(),
            broken={"Mirra": {5401: questers.NO_OBJECTIVES}},
            ledger={("Mirra", 5401): "taken"},
        ).run()

        self.assertEqual(run.recorded, [])
        self.assertEqual(run.broken_written, {"Mirra": {}})

    def test_a_reward_held_quest_is_not_dropped_for_an_old_broken_row(self):
        # The ledger may still say broken from a stale memo. The quester
        # waits on the owned reward instead of abandoning the quest, which
        # would only have it take the quest again and retry the same hand-in.
        member = quester(
            level=57,
            quest_log={5401: questers.STATUS_INCOMPLETE},
            owned_unique_rewards={5401: 12846},
        )
        run = Pass(
            [member],
            cat=argent_dawn_world(),
            ledger={("Mirra", 5401): questers.LEDGER_BROKEN},
            ledger_reasons={("Mirra", 5401): questers.NO_OBJECTIVES},
        ).run()

        commands = [row.command for step in run.started for row in step.rows]
        self.assertEqual([c for c in commands if c.startswith("abandon")], [])
        self.assertEqual(run.recorded, [])
        self.assertEqual(run.broken_written, {"Mirra": {}})

    def test_a_world_fact_replaces_a_stale_stall_in_the_ledger(self):
        broken = questers.Broken(
            "Mirra", 3, "Report to Goldshire", questers.ENDER_MISSING, True
        )
        recorded = []
        state = types.SimpleNamespace(_quester_unledgered=0.0)
        ledger = {("Mirra", 3): questers.LEDGER_STALLED}
        held = {3: questers.STALLED}

        async def inline_to_thread(function, *args, **kwargs):
            return function(*args, **kwargs)

        with (
            mock.patch.object(bridge.asyncio, "to_thread", new=inline_to_thread),
            mock.patch.object(
                bridge,
                "_record_quest_broken",
                side_effect=lambda row: recorded.append(row) or True,
            ),
        ):
            asyncio.run(
                bridge.Bridge._quester_ledger(
                    state,
                    quester(),
                    types.SimpleNamespace(broken=(broken,)),
                    held,
                    ledger,
                    {},
                    0.0,
                )
            )

        self.assertEqual(held, {3: questers.ENDER_MISSING})
        self.assertEqual(
            [(b.quest, b.reason) for b in recorded], [(3, questers.ENDER_MISSING)]
        )

    def test_a_held_unique_reward_quest_the_plan_no_longer_reports_is_cleared_not_broken(
        self,
    ):
        # A quest whose fixed unique reward is already owned is held by the
        # plan, not marked broken (#3547). A stale memo from an earlier
        # refusal must be cleared instead of re-emitted as a broken ledger row.
        recorded = []
        state = types.SimpleNamespace(_quester_unledgered=0.0)
        ledger = {}
        held = {5401: questers.REWARD_REFUSAL}
        member = quester(
            name="Mirra",
            quest_log={5401: 1},
            owned_unique_rewards={5401: 12846},
        )

        async def inline_to_thread(function, *args, **kwargs):
            return function(*args, **kwargs)

        with (
            mock.patch.object(bridge.asyncio, "to_thread", new=inline_to_thread),
            mock.patch.object(
                bridge,
                "_record_quest_broken",
                side_effect=lambda row: recorded.append(row) or True,
            ),
        ):
            asyncio.run(
                bridge.Bridge._quester_ledger(
                    state,
                    member,
                    types.SimpleNamespace(broken=()),
                    held,
                    ledger,
                    {},
                    0.0,
                )
            )

        self.assertEqual(held, {})
        self.assertEqual(recorded, [])

    def test_a_broken_quest_the_ledger_lost_is_written_again(self):
        # The ledger's own pass reads only the log: while the quest is still
        # held it may read it as taken again (#923). The quester puts it back.
        run = Pass([quester(quest_log={3: 1})], cat=world(drop={1003})).run()
        run.ledger[("Mirra", 3)] = "taken"
        run.recorded.clear()
        run.run()
        self.assertEqual(
            [(b.quest, b.reason) for b in run.recorded], [(3, questers.ENDER_MISSING)]
        )

    def test_a_broken_quest_is_never_taken_again(self):
        run = Pass([quester(x=0.0)], ledger={("Mirra", 1): "broken"}).run()
        self.assertNotIn(
            "take quest:1", [r.command for s in run.started for r in s.rows]
        )
        self.assertEqual(run.started[0].rows[0].command.split()[0], "take")

    def test_a_hunt_is_a_walk_to_the_objective_and_the_hunt_of_its_creature(self):
        member = quester(quest_log={1: 3}, quests_done=frozenset({2, 3}), x=-400.0)
        (step,) = Pass([member]).run().started
        self.assertEqual((step.action, step.key), (questers.ACTION, 1))
        self.assertIn("creature:2001", step.walk.command)
        self.assertEqual(
            [r.command for r in step.rows], ["hunt-spawn creature:200 count:8 max:480"]
        )

    def test_a_quester_at_its_objective_hunts_with_no_walk(self):
        member = quester(quest_log={1: 3}, quests_done=frozenset({2, 3}), x=150.0)
        (step,) = Pass([member]).run().started
        self.assertIsNone(step.walk)
        self.assertEqual(step.rows[0].command.split()[0], "hunt-spawn")

    def test_the_questers_hold_no_more_than_their_share_of_the_realms_hunts(self):
        far = dict(quest_log={1: 3}, quests_done=frozenset({2, 3}), x=-400.0)
        names = sorted(raidteams.quester_names("Cave"))
        run = Pass([quester(n, **far) for n in names]).run()
        hunting = [s for s in run.started if s.rows]
        self.assertEqual(len(hunting), bridge.QUESTER_HUNTS)
        self.assertEqual(len(run.started), len(names))
        full = Pass([quester(**far)])
        full.hunts_open = bridge.QUESTER_HUNTS
        (step,) = full.run().started
        self.assertEqual(step.rows, ())

    def test_with_no_hunt_verb_a_quester_at_its_objective_is_left_to_work_it(self):
        member = quester(quest_log={1: 3}, quests_done=frozenset({2, 3}), x=150.0)
        run = Pass([member])
        run.self._class_hunt_unsupported_until = bridge.time.monotonic() + 600
        self.assertEqual(run.run().started, [])

    def test_an_island_quester_with_a_mainland_giver_starts_the_boat_ride(self):
        from test_questers_across_water import cat, isle

        run = Pass([isle()], cat=cat())
        (step,) = run.run().started
        self.assertIsNone(step.walk)
        self.assertTrue(step.rows[0].command.startswith("ride-to-stop map:1 "))


FERALAS = 357
TAHOMI_KILLER = "Gordunni Mage-Lord"


def feralas_deaths(
    name="Tahomi", level=42, ages=(60, 600, 1200, 1800, 2400, 3000, 3540)
):
    """Seven level-42 deaths in Feralas inside an hour, the measured shape of a loop."""
    return [
        {
            "name": name,
            "zone": FERALAS,
            "map": 1,
            "level": level,
            "killer": TAHOMI_KILLER,
            "age": age,
        }
        for age in ages
    ]


def loop_facts(rows, levels):
    loops, _risks, avoided = deathloop.judge(rows, levels)
    return {"loops": loops, "recent": (), "leveling": None, "avoided": avoided}


class TheQuesterDeathAvoidance(unittest.TestCase):
    """The quester pass publishes the zones a loop leaves avoided (#3642), as the
    family pass does, so native idle movement keeps a looping quester out of them."""

    def test_a_looping_quester_keeps_its_zone_avoided_outside_it(self):
        tahomi = quester("Tahomi", level=42, map_id=1, zone_id=ELWYNN)
        run = Pass(
            [tahomi],
            death_facts=loop_facts(feralas_deaths(), {"Tahomi": 42}),
        ).run(now=100.0)

        self.assertEqual(
            [(name, value) for name, value, _ in run.avoid_writes],
            [("Tahomi", {"zones": [FERALAS]})],
        )
        self.assertEqual(run.avoid_drops, [])

    def test_the_avoidance_is_published_when_the_quester_escapes_by_hearth(self):
        tahomi = quester(
            "Tahomi",
            level=42,
            map_id=1,
            zone_id=FERALAS,
            home_map=0,
            home_zone=1,
            home_x=50.0,
            home_y=50.0,
        )
        run = Pass(
            [tahomi],
            cat=world(),
            death_facts=loop_facts(feralas_deaths(), {"Tahomi": 42}),
        ).run(now=100.0)

        self.assertEqual([step.action for step in run.started], ["hearth"])
        self.assertEqual(
            [(name, value) for name, value, _ in run.avoid_writes],
            [("Tahomi", {"zones": [FERALAS]})],
        )

    def test_the_avoidance_clears_when_the_quester_gains_a_level(self):
        tahomi = quester("Tahomi", level=43, map_id=1, zone_id=ELWYNN)
        run = Pass(
            [tahomi],
            avoid_memos={"Tahomi": ({"zones": [FERALAS]}, 1900.0)},
            death_facts=loop_facts(feralas_deaths(), {"Tahomi": 43}),
        ).run(now=100.0)

        self.assertEqual(run.avoid_writes, [])
        self.assertEqual(run.avoid_drops, ["Tahomi"])


class TheFreedQuestsLift(unittest.TestCase):
    """A questtickets pass frees a cold quest's rows under a freed_<quest>
    marker (#4540). The quester memo loads once per process and is written
    back whole every cycle, so the marker must lift the copy in memory on
    the pass's own cycle, or the write-back holds the quest again for
    another memo month and the free never happens."""

    REASON = "requires item 8424, which no creature drops"

    def test_a_freed_quest_leaves_the_memo_unless_the_ledger_says_broken(self):
        # Mirra's rows were deleted by the free and her ledger answers
        # nothing: her hold lifts. Pindle's ledger still says broken, so his
        # hold stays: the marker must not lift a hold whose fresh failure
        # has already re-registered the quest. Night Quester is not in the
        # world tonight; the pass's own stale-memo cleanup walks members
        # only, so the marker's lift is what reaches him.
        run = Pass(
            [quester(name="Mirra"), quester(name="Pindle")],
            broken={
                "Mirra": {4463: self.REASON},
                "Pindle": {4463: self.REASON},
                "Night Quester": {4463: self.REASON},
            },
            ledger={("Pindle", 4463): questers.LEDGER_BROKEN},
            freed_markers={4463},
        ).run()
        self.assertEqual(run.broken_written["Mirra"], {})
        self.assertEqual(run.broken_written["Pindle"], {4463: self.REASON})
        self.assertEqual(run.broken_written["Night Quester"], {})

    def test_no_freed_marker_leaves_the_backed_hold_standing(self):
        # Before the free, the quest's broken rows still stand and back the
        # memo: without a marker the hold is not lifted. (A hold with no
        # ledger row behind it is cleared by the pass itself, marker or
        # not — the stale-memo cleanup.)
        run = Pass(
            [quester(name="Mirra")],
            broken={"Mirra": {4463: self.REASON}},
            ledger={("Mirra", 4463): questers.LEDGER_BROKEN},
        ).run()
        self.assertEqual(run.broken_written["Mirra"], {4463: self.REASON})

    def test_a_quester_not_in_the_world_is_lifted_too(self):
        # The lift runs over the whole memo, not over the members: a quester
        # offline on the free's night loses its hold the same as one abroad.
        broken = {"Night Quester": {4463: self.REASON}}
        bridge._drop_freed_holds(broken, frozenset({4463}), {})
        self.assertEqual(broken, {"Night Quester": {}})

    def test_a_fresh_failure_keeps_its_new_hold(self):
        # The marker stands for a month, but the retry's fresh broken row
        # re-registers the quest in the ledger: the ledger gate keeps the
        # new hold, so the marker never lifts the same failure twice.
        broken = {"Mirra": {4463: self.REASON}}
        bridge._drop_freed_holds(
            broken, frozenset({4463}), {("Mirra", 4463): questers.LEDGER_BROKEN}
        )
        self.assertEqual(broken, {"Mirra": {4463: self.REASON}})


if __name__ == "__main__":
    unittest.main()
