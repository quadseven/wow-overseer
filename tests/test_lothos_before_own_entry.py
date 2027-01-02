"""The walk to Lothos Riftwaker goes before a queue entry the overseer wrote
itself (#4714).

The planner always keeps one entry in a capped family's queue, and the
attunement step waited for the queue to run out, so a family whose campaign
never started never went for Attunement to the Core.
"""

import ast
import asyncio
import dataclasses
import logging
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import attunestep
import campaignplan
import campaignqueue
import familycarry
import jobs
import townslot
import travel

BRIDGE = (Path(__file__).resolve().parent.parent / "bridge.py").read_text(
    encoding="utf-8"
)
_BRIDGE_TREE = ast.parse(BRIDGE)
_BRIDGE_FUNCTIONS = tuple(
    node
    for node in ast.walk(_BRIDGE_TREE)
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
)


def _bridge_tree():
    """The one parsed bridge.py tree; bridge_methods selects from it."""
    return _BRIDGE_TREE


SPAWN = (0, -7520.0, -1037.0, 178.0)
AT_HIM = travel.ground_aim(*SPAWN)  # the aim of the last hop
QUESTS = (attunestep.QuestRow(7487, 55, 690), attunestep.QuestRow(7848, 55, 1101))
FAMILY = ("Ann", "Bea", "Cid")
TURN = campaignplan.OWN_ENTRY_TURN_SECONDS


def entry(source=campaignplan.SOURCE, status="active", age=TURN, **over):
    row = {
        "id": 7,
        "family": "Ann",
        "position": 0,
        "keyword": "dire-maul-west-north",
        "runs_wanted": 11,
        "status": status,
        "source": source,
        "active_seconds": age,
    }
    row.update(over)
    return row


def facts(map_id=0, **over):
    base = dict(
        family="Ann",
        leader="Ann",
        members=tuple(
            attunestep.Member(n, 60, 1, map_id, -8900.0, 560.0, 94.0) for n in FAMILY
        ),
        quests=QUESTS,
        spawn=SPAWN,
        job="quest",
        due=False,
        yields=7,
    )
    base.update(over)
    return attunestep.Facts(**base)


class WhichEntryGivesWay(unittest.TestCase):
    def test_each_source_the_overseer_writes(self):
        for source in (
            campaignplan.SOURCE,
            campaignplan.SOURCE_JEV,
            campaignplan.IDLE_QUEST_SOURCE,
        ):
            self.assertEqual(campaignplan.yielding_entry([entry(source)]), 7, source)

    def test_an_operators_order_never_does(self):
        for source in ("operator", "", None, "overseer:planner-x"):
            self.assertEqual(campaignplan.yielding_entry([entry(source)]), 0, source)

    def test_an_entry_has_its_turn_first(self):
        self.assertEqual(campaignplan.yielding_entry([entry(age=TURN - 1)]), 0)
        self.assertEqual(campaignplan.yielding_entry([entry(age=None)]), 0)

    def test_not_while_queued_nor_with_an_entry_behind_it(self):
        self.assertEqual(campaignplan.yielding_entry([entry(status="queued")]), 0)
        self.assertEqual(
            campaignplan.yielding_entry([entry(), entry("operator", id=8)]), 0
        )
        self.assertEqual(campaignplan.yielding_entry([]), 0)

    def test_the_queue_read_carries_the_age(self):
        self.assertIn("AS active_seconds", campaignqueue.SELECT_PENDING_SQL)


class TheStep(unittest.TestCase):
    def test_a_family_between_runs_walks_and_ends_the_entry(self):
        s = attunestep.step(facts())
        self.assertEqual((s.verdict, s.aim, s.finish), (attunestep.GO, True, 7))

    def test_an_order_that_does_not_give_way_is_waited_for(self):
        s = attunestep.step(facts(yields=0))
        self.assertEqual((s.verdict, s.finish), (attunestep.WAIT, 0))
        self.assertIn("after the family's queued runs", s.line)
        self.assertFalse(s.hold_planner)

    def test_a_run_under_way_is_waited_for(self):
        s = attunestep.step(facts(mid_run=True))
        self.assertEqual((s.verdict, s.finish), (attunestep.WAIT, 0))
        self.assertFalse(s.hold_planner)

    def test_a_family_off_the_continent_keeps_its_entry(self):
        s = attunestep.step(facts(map_id=1))
        self.assertEqual((s.verdict, s.finish), (attunestep.WAIT, 0))

    def test_on_the_campaigns_job_the_entry_ends_and_the_walk_is_next(self):
        s = attunestep.step(facts(job="dungeon:dire-maul-north"))
        self.assertEqual((s.verdict, s.aim, s.finish), (attunestep.WAIT, False, 7))
        self.assertTrue(s.hold_planner)

    def test_a_family_that_needs_nothing_keeps_its_entry(self):
        done = tuple(
            attunestep.Member(n, 60, 1, 0, 0.0, 0.0, 0.0, rewarded=True) for n in FAMILY
        )
        self.assertEqual(attunestep.step(facts(members=done)).finish, 0)


class TheWalkThatRests(unittest.TestCase):
    """Given up by the town slot, the walk holds neither planner nor entry."""

    def rest(self, x=-8900.0, y=560.0, z=94.0, aim=attunestep.WAY_AIM, **over):
        members = tuple(attunestep.Member(n, 60, 1, 0, x, y, z) for n in FAMILY)
        return attunestep.step(facts(members=members, resting=frozenset({aim}), **over))

    def test_the_step_waits_and_holds_nobody(self):
        for job in ("quest", "dungeon:dire-maul-north"):
            step = self.rest(job=job)
            self.assertEqual(step.verdict, attunestep.WAIT, job)
            self.assertEqual(
                (step.hold_planner, step.finish, step.aim), (False, 0, False)
            )
            self.assertIn("rests", step.line)

    def test_a_family_at_lothos_still_takes_its_quest(self):
        step = self.rest(*SPAWN[1:], aim=AT_HIM)
        self.assertEqual(step.verdict, attunestep.GO)
        self.assertEqual(len(step.rows), len(FAMILY))

    def test_a_member_at_lothos_takes_its_quest_while_the_leader_is_far(self):
        there = attunestep.Member("Bea", 60, 1, *SPAWN)
        far = attunestep.Member("Ann", 60, 1, 0, -8900.0, 560.0, 94.0)
        step = attunestep.step(
            facts(members=(far, there), resting=frozenset({attunestep.WAY_AIM}))
        )
        self.assertEqual([name for name, _ in step.rows], ["Bea"])

    def test_a_family_whose_rows_are_written_is_still_released_there(self):
        said = frozenset((n, "take quest:7848") for n in FAMILY) | frozenset(
            (n, "take quest:7487") for n in FAMILY
        )
        step = self.rest(*SPAWN[1:], aim=AT_HIM, recent=said)
        self.assertEqual((step.verdict, step.rows), (attunestep.GO, ()))
        self.assertTrue(step.release)

    def test_the_last_hop_goes_though_the_long_walk_rests(self):
        step = self.rest(SPAWN[1] + attunestep.HOP_YARDS - 1.0, *SPAWN[2:])
        self.assertEqual(step.verdict, attunestep.GO)
        self.assertTrue(step.aim)


def bridge_methods(*names, **space):
    """bridge.py's own methods of these names, over the given globals."""
    nodes = [n for n in _BRIDGE_FUNCTIONS if n.name in names]
    space.setdefault("log", logging.getLogger("test-lothos-first"))
    exec(  # noqa: S102 - bridge.py's own methods
        compile(ast.Module(body=nodes, type_ignores=[]), "bridge.py", "exec"), space
    )
    return [space[n] for n in names]


class TheBridge(unittest.TestCase):
    def run_step(
        self,
        job="quest",
        claimed=True,
        mid=False,
        row=None,
        queued=True,
        freed=None,
        was_due=False,
        spent=False,
        gave_up="",
    ):
        self.ended, self.jobs, self.walks, self.steps = [], [], set(), []
        self.due = {"Ann"} if was_due else set()
        asked = {}

        def read(family, leader, names, job, mid_run, due, yields=0):
            asked.setdefault("yields", yields)
            return facts(job=job, mid_run=mid_run, due=due, yields=yields)

        attune, end = bridge_methods(
            "_attunement_for",
            "_attune_end_entry",
            ATTUNE_CLAIMANT="attunement",
            asyncio=asyncio,
            attunestep=attunestep,
            campaignplan=campaignplan,
            campaignqueue=campaignqueue,
            dataclasses=dataclasses,
            jobs=jobs,
            time=time,
            _queue_level_rows=lambda fam: [
                {"name": n, "level": 60, "race": 1, "map_id": 0} for n in FAMILY
            ],
            _attunement_facts=read,
            _finish_planned=lambda e: self.ended.append(e) or 1,
            _pace_jobs=lambda names, mode: (
                self.jobs.append(mode) or (len(names) if freed is None else freed)
            ),
            _ATTUNE_WALKS=self.walks,
            _ATTUNE_DUE=self.due,
        )

        async def mid_run(names):
            return mid

        async def carry(key, who, leader, own, step):
            self.steps.append((step.verdict, step.aim))
            return claimed or not step.aim

        slot = townslot.Slot()
        if gave_up:
            slot.abandon("attunement", gave_up, True, time.monotonic())
        owner = types.SimpleNamespace(
            # Own family, own ledger: another family's says nothing here.
            _cohort_town_slot=lambda cohort=None: (
                slot if cohort is None else townslot.Slot()
            ),
            _mid_run=mid_run,
            _attune_carry_out=carry,
            _attune_hold_spent=lambda *a: spent,
            _attune_said={},
        )
        owner._attune_end_entry = types.MethodType(end, owner)
        owner._attunement_for = types.MethodType(attune, owner)
        self.pending = {"Zed": [entry(id=9)]}
        if queued:
            self.pending["Ann"] = [row or entry()]
        fam = {
            "names": list(FAMILY),
            "leader": {"name": "Ann", "job": job, "dungeon_runs_done": 0},
        }
        held = asyncio.run(attune(owner, "Ann", fam, self.pending, True))
        self.yields = asked["yields"]
        return held

    def test_the_entry_ends_and_leaves_this_pass(self):
        self.assertTrue(self.run_step())
        self.assertEqual((self.ended, self.jobs), ([7], [jobs.DEFAULT]))
        self.assertEqual(sorted(self.pending), ["Zed"])

    def test_the_campaigns_own_jobs_are_taken_off(self):
        for job in ("dungeon:dire-maul-north", jobs.TOWN_RUN):
            self.assertTrue(self.run_step(job=job), job)
            self.assertEqual((self.ended, self.jobs), ([7], [jobs.DEFAULT]), job)

    def test_the_walk_is_asked_for_in_the_pass_that_frees_the_family(self):
        for job in ("dungeon:dire-maul-north", jobs.TOWN_RUN):
            self.assertTrue(self.run_step(job=job), job)
            self.assertEqual(
                self.steps, [(attunestep.WAIT, False), (attunestep.GO, True)], job
            )
            self.assertEqual(self.walks, {"Ann"}, job)

    def test_a_family_whose_errand_still_runs_is_not_asked_twice(self):
        self.assertTrue(self.run_step(job=jobs.TOWN_RUN, freed=0))
        self.assertEqual(self.steps, [(attunestep.WAIT, False)])
        self.assertEqual(self.walks, set())

    def test_a_walk_that_waits_for_the_job_alone_is_due(self):
        for job in (jobs.TOWN_RUN, "farm:mining", "craft"):
            self.run_step(job=job, queued=False)
            self.assertEqual((self.due, self.walks), ({"Ann"}, set()), job)

    def test_the_walk_is_no_longer_due_once_it_goes_or_its_hold_is_spent(self):
        self.run_step(queued=False, was_due=True)
        self.assertEqual((self.due, self.walks), (set(), {"Ann"}))
        self.run_step(job="farm:mining", queued=False, was_due=True, spent=True)
        self.assertEqual(self.due, set())

    def test_a_walk_that_waits_its_turn_holds_a_family_with_no_entry(self):
        self.assertTrue(self.run_step(claimed=False, queued=False))
        self.assertEqual(self.walks, {"Ann"})
        self.assertTrue(self.run_step(job="dungeon:dire-maul-north", claimed=False))
        self.assertEqual((self.ended, self.walks), ([7], {"Ann"}))

    def test_a_walk_that_rests_leaves_the_planner_its_family(self):
        self.assertFalse(self.run_step(queued=False, gave_up=attunestep.WAY_AIM))
        self.assertEqual(self.steps, [(attunestep.WAIT, False)])
        self.assertEqual((self.due, self.walks), (set(), set()))

    def test_no_working_entry_ends_for_a_walk_that_rests(self):
        for job in ("quest", "dungeon:dire-maul-north", jobs.TOWN_RUN):
            held = self.run_step(job=job, gave_up=attunestep.WAY_AIM)
            self.assertFalse(held, job)
            self.assertEqual((self.ended, self.jobs), ([], []), job)
            self.assertIn("Ann", self.pending)

    def test_another_aim_that_rests_does_not_stop_this_walk(self):
        self.assertTrue(self.run_step(gave_up="at:0:1.0,2.0,3.0"))
        self.assertEqual(self.ended, [7])

    def test_a_family_on_its_walk_reads_as_owned_to_every_job_writer(self):
        walks = {"Ann"}
        (owns,) = bridge_methods(
            "_queue_owns_job",
            _ATTUNE_WALKS=walks,
            _BAG_HOLD_STUCK={},
            _fetch_queue_rows=list,
            campaignqueue=campaignqueue,
        )
        self.assertEqual((owns("Ann"), owns("Ann", True)), (True, True))
        self.assertFalse(owns("Zed"))
        walks.clear()
        self.assertFalse(owns("Ann"))

    def test_another_pass_job_keeps_the_entry(self):
        self.assertFalse(self.run_step(job="farm:herbalism"))
        self.assertEqual((self.yields, self.ended), (0, []))
        self.assertIn("Ann", self.pending)

    def test_a_walk_that_was_not_granted_keeps_the_entry(self):
        self.assertFalse(self.run_step(claimed=False))
        self.assertEqual((self.ended, self.walks), ([], set()))
        self.assertIn("Ann", self.pending)

    def test_a_run_under_way_and_an_operators_order_keep_it(self):
        self.assertFalse(self.run_step(mid=True))
        self.assertEqual(self.ended, [])
        self.assertFalse(self.run_step(row=entry("operator")))
        self.assertEqual(self.ended, [])

    def test_the_idle_quest_pass_queues_nothing_over_the_walk(self):
        (idle,) = bridge_methods(
            "_idle_quest_pass",
            asyncio=asyncio,
            campaignplan=campaignplan,
            campaignqueue=campaignqueue,
            familycarry=familycarry,
            jobs=jobs,
            _fetch_family_intents=lambda: {
                n: {"current_kind": "quest", "current_target": ""}
                for n in ("Ann", "Zed")
            },
        )
        asked = []

        async def queue(key, fam, job, intent, held_order=False, raid_waits=False):
            asked.append(key)
            return True

        async def not_queued(key, fam, leader, pending):
            return False

        fams = {
            k: {"names": [k], "leader": {"name": k, "job": "quest"}}
            for k in ("Ann", "Zed")
        }
        owner = types.SimpleNamespace(
            _idle_quest_for=queue,
            _idle_held_state=not_queued,
            _attuning=frozenset({"Ann"}),
        )
        asyncio.run(idle(owner, {}, fams))
        self.assertEqual(asked, ["Zed"])


class TheBridgeIsParsedOnce(unittest.TestCase):
    """The bridge source is parsed once, not again on each bridge_methods call."""

    def test_bridge_methods_select_without_reparsing_bridge(self):
        with mock.patch.object(
            ast, "parse", side_effect=AssertionError("bridge re-parsed")
        ) as parse:
            (owns,) = bridge_methods(
                "_queue_owns_job",
                _ATTUNE_WALKS=set(),
                _BAG_HOLD_STUCK={},
                _fetch_queue_rows=list,
                campaignqueue=campaignqueue,
            )
        parse.assert_not_called()
        self.assertTrue(callable(owns))


if __name__ == "__main__":
    unittest.main()
