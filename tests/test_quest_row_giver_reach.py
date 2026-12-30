"""A take or a hand-in is written only with its giver in reach (#3150).

The module takes or hands in a quest only with a creature (or object) of the
quest's relations within 20 yards of the member, and each refusal for no giver
in reach counts toward a broken quest. A walk whose own result puts the member
past that reach is not an arrival for a quest row, and a quest row refused
because its giver walked out of reach (a giver on a path) walks to the giver
once more and is asked once more. The evidence is in #3150.
"""

import asyncio
import json
import types
import unittest
from unittest import mock

import classquest
import classuse
import guildjobs
import guildroute
import questers
from test_guildsocial_bridge import bridge
from test_questers import ended, giver, mirra, quest, spawn, started

TAKE_REFUSED = {
    "status": "error",
    "detail": "refused",
    "result": json.dumps(
        {
            "outcome": "refused",
            "reason": "no giver of that quest in reach",
            "quest_id": 765,
            "retryable": True,
            "request": "take quest:765",
        }
    ),
}
TAKEN = {"status": "delivered", "detail": "", "result": "{}"}


def walk_result(yards):
    return json.dumps(
        {
            "outcome": "arrived",
            "goal": "spawn",
            "reached": {"name": "a giver", "yards": yards, "held_seconds": 0},
        }
    )


def step_of(command="take quest:765", walk=True):
    row = guildjobs.guildcorps.Row("quest", command, "", "guildjobs:quester:Hoofa")
    walk_row = (
        guildjobs.guildcorps.Row(
            "job",
            "walk-to-spawn creature:26577 near:12 max:2000",
            "",
            "guildjobs:quester-walk:Hoofa",
        )
        if walk
        else None
    )
    return guildjobs.guildcorps.Step(
        "Hoofa", questers.ACTION, 765, "Hoofa takes it", rows=(row,), walk=walk_row
    )


class TheWalkSaysHowFar(unittest.TestCase):
    def test_an_arrival_carries_the_reached_yards(self):
        answer = guildroute.judge_walk("Hoofa", "applied", "", walk_result(33.5774))
        self.assertEqual(answer.state, guildroute.ARRIVED)
        self.assertAlmostEqual(answer.yards, 33.5774)

    def test_an_arrival_without_yards_carries_none(self):
        body = json.dumps({"outcome": "arrived", "reached": {"name": "a box"}})
        answer = guildroute.judge_walk("Hoofa", "applied", "", body)
        self.assertEqual(answer.state, guildroute.ARRIVED)
        self.assertIsNone(answer.yards)


class AQuestWalkShortOfReach(unittest.TestCase):
    def arrived(self, yards):
        return guildroute.WalkAnswer(guildroute.ARRIVED, "", "a giver", yards=yards)

    def test_a_take_after_a_walk_33_yards_off_is_short(self):
        self.assertTrue(guildjobs.quest_walk_short(step_of(), self.arrived(33.6)))

    def test_a_hand_in_after_a_walk_185_yards_off_is_short(self):
        step = step_of("turnin quest:5481")
        self.assertTrue(guildjobs.quest_walk_short(step, self.arrived(185.5)))

    def test_inside_the_reach_is_not_short(self):
        self.assertFalse(guildjobs.quest_walk_short(step_of(), self.arrived(4.6)))
        self.assertFalse(
            guildjobs.quest_walk_short(
                step_of(), self.arrived(guildjobs.QUEST_ROW_REACH_YARDS)
            )
        )

    def test_unknown_yards_are_trusted(self):
        self.assertFalse(guildjobs.quest_walk_short(step_of(), self.arrived(None)))

    def test_any_other_row_is_never_short(self):
        step = step_of("use-gameobject 190584")
        self.assertFalse(guildjobs.quest_walk_short(step, self.arrived(80.0)))

    def test_the_out_of_reach_refusals(self):
        self.assertTrue(guildjobs.out_of_reach_refusal(TAKE_REFUSED))
        eligible = dict(TAKE_REFUSED, result=json.dumps({"reason": "not eligible"}))
        self.assertFalse(guildjobs.out_of_reach_refusal(eligible))
        self.assertFalse(guildjobs.out_of_reach_refusal(None))
        self.assertFalse(guildjobs.out_of_reach_refusal({"result": "not json"}))


class _Loop:
    """The Bridge methods that run a job step's walk and quest row, nothing else."""

    def __init__(self, walks, answers):
        self._job_steps = {}
        self.walks = list(walks)
        self.answers = list(answers)
        self.written = []

    async def _retry_held(self, prefix, step):
        return False

    async def _follow_guild_walk(self, label, holder, row_id, cap, insert, goal=""):
        return self.walks.pop(0), row_id

    def _note_job_walk_unsupported(self, step, row, detail):
        pass


for _name in (
    "_follow_up_event",
    "_note_follow_up",
    "_run_job_step",
    "_job_walk_arrived",
    "_run_step_row",
    "_class_rewalk",
    "_quest_reach_row",
):
    setattr(_Loop, _name, getattr(bridge.Bridge, _name))


def arrived(yards):
    return guildroute.WalkAnswer(
        guildroute.ARRIVED, "at a giver", "a giver", yards=yards
    )


class TheStepWritesTheQuestRowOnlyInReach(unittest.TestCase):
    def run_step(self, step, walks, answers):
        loop = _Loop(walks, answers)
        ids = iter(range(1, 100))

        def insert(holder, row):
            loop.written.append(row.command)
            return next(ids)

        async def answer(row_id, seconds):
            return loop.answers.pop(0)

        loop._await_corps_answer = answer
        saved = bridge._insert_corps_row
        saved_to_thread = asyncio.to_thread

        async def inline_thread(function, *args, **kwargs):
            return function(*args, **kwargs)

        bridge._insert_corps_row = insert
        asyncio.to_thread = inline_thread
        try:
            # The memo a restart reads (#4458) is not this test's.
            with (
                mock.patch.object(bridge, "_memo_upsert"),
                mock.patch.object(bridge, "_memo_delete"),
            ):
                asyncio.run(loop._run_job_step(step, 5000.0))
        finally:
            bridge._insert_corps_row = saved
            asyncio.to_thread = saved_to_thread
        return loop

    def test_a_walk_that_ended_33_yards_off_writes_no_take(self):
        loop = self.run_step(step_of(), [arrived(33.5774)], [])
        self.assertNotIn("take quest:765", loop.written)

    def test_a_walk_in_reach_writes_the_take(self):
        loop = self.run_step(step_of(), [arrived(4.6)], [TAKEN])
        self.assertEqual(
            loop.written,
            ["walk-to-spawn creature:26577 near:12 max:2000", "take quest:765"],
        )

    def test_a_giver_that_walked_on_is_walked_to_once_more(self):
        loop = self.run_step(
            step_of(), [arrived(4.6), arrived(2.7)], [TAKE_REFUSED, TAKEN]
        )
        self.assertEqual(loop.written.count("take quest:765"), 2)
        self.assertEqual(loop.written.count(step_of().walk.command), 2)

    def test_only_once_more(self):
        loop = self.run_step(
            step_of(), [arrived(4.6), arrived(2.7)], [TAKE_REFUSED, TAKE_REFUSED]
        )
        self.assertEqual(loop.written.count("take quest:765"), 2)

    def test_a_rewalk_that_ends_short_asks_no_more(self):
        loop = self.run_step(step_of(), [arrived(4.6), arrived(60.0)], [TAKE_REFUSED])
        self.assertEqual(loop.written.count("take quest:765"), 1)

    def test_another_refusal_is_not_walked_again(self):
        eligible = dict(TAKE_REFUSED, result=json.dumps({"reason": "not eligible"}))
        loop = self.run_step(step_of(), [arrived(4.6)], [eligible])
        self.assertEqual(loop.written.count("take quest:765"), 1)
        self.assertEqual(loop.written.count(step_of().walk.command), 1)

    def test_a_take_with_no_walk_keeps_the_plain_row(self):
        # An item-started take has no giver to walk to (#2297): the row goes
        # the ordinary way, once.
        loop = _Loop([], [])
        asked = []

        async def job_row(this_step, this_row, cap):
            asked.append(this_row.command)
            return False

        loop._job_row = job_row
        asyncio.run(loop._run_job_step(step_of(walk=False), 5000.0))
        self.assertEqual(asked, ["take quest:765"])


class AQuesterWalksCloseToTheLiveQuestGiver(unittest.TestCase):
    """Quest 765's item source is a real ticket row; giver rows are fixtures.

    The spawn walk ends at a stored coordinate, while the quest command looks
    for a live creature. The fixture keeps those two lookups separate and
    checks the planned quest step leaves a tight approach margin.
    """

    QUEST = 765
    ITEM = 4819
    DROPPER = 3051
    ZONE = 215
    FIXTURE_GIVER = 999001
    FIXTURE_SPAWN = 999002

    def catalogue(self):
        row = quest(
            self.QUEST,
            self.ZONE,
            12,
            min_level=5,
            prev=751,
            title="Supervisor Fizsprocket",
        )
        row.update(item1=self.ITEM, item_count1=1)
        return questers.catalogue(
            [row],
            [
                giver(
                    self.QUEST,
                    "start",
                    self.FIXTURE_SPAWN,
                    self.FIXTURE_GIVER,
                    50.0,
                    0.0,
                    map_id=1,
                ),
                giver(
                    self.QUEST,
                    "end",
                    self.FIXTURE_SPAWN,
                    self.FIXTURE_GIVER,
                    50.0,
                    0.0,
                    map_id=1,
                ),
            ],
            [spawn(999003, self.DROPPER, 100.0, 0.0, level=12, map_id=1)],
            [{"item": self.ITEM, "entry": self.DROPPER}],
            [started(self.QUEST, self.FIXTURE_GIVER)],
            [ended(self.QUEST, self.FIXTURE_GIVER)],
        )

    def test_the_real_planned_take_walks_inside_the_giver_search_radius(self):
        cat = self.catalogue()
        quest_row = cat.quest(self.QUEST)
        self.assertEqual(quest_row.items, ((self.ITEM, 1),))
        self.assertIn((self.ITEM, self.DROPPER), quest_row.drops)
        member = mirra(
            name="Quester",
            level=12,
            map_id=1,
            zone_id=self.ZONE,
            x=0.0,
            y=0.0,
            quests_done=frozenset({751}),
        )
        plan = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(
            (plan.move.kind, plan.move.quest), (classquest.TAKE, self.QUEST)
        )

        step = questers.step_for(member, plan.move, 2000, cat.quest(self.QUEST))
        self.assertEqual(step.rows[0].command, "take quest:765")
        self.assertEqual(
            step.walk.command,
            "walk-to-spawn creature:999002 near:1 max:2000",
        )

        incomplete = mirra(
            name="Quester",
            level=12,
            map_id=1,
            zone_id=self.ZONE,
            quests_done=frozenset({751}),
            quest_log={self.QUEST: questers.STATUS_INCOMPLETE},
            quest_item_objectives={self.QUEST: {self.ITEM: 0}},
        )
        hunt = questers.plan(cat, incomplete, questers.Clock(), 0.0).move
        self.assertEqual(
            (hunt.kind, hunt.quest, hunt.spot.entry),
            (classquest.HUNT, self.QUEST, self.DROPPER),
        )

        complete = mirra(
            name="Quester",
            level=12,
            map_id=1,
            zone_id=self.ZONE,
            quests_done=frozenset({751}),
            quest_log={self.QUEST: questers.STATUS_COMPLETE},
            quest_progress={self.QUEST: 1},
            quest_item_objectives={self.QUEST: {self.ITEM: 1}},
        )
        hand_in = questers.plan(cat, complete, questers.Clock(), 0.0).move
        self.assertEqual(
            (hand_in.kind, hand_in.quest), (classquest.TURN_IN, self.QUEST)
        )
        hand_in_step = questers.step_for(complete, hand_in, 2000, quest_row)
        self.assertEqual(
            hand_in_step.walk.command,
            "walk-to-spawn creature:999002 near:1 max:2000",
        )


class TheRowsAfterATake(unittest.TestCase):
    """The Binding's circle is gone about two minutes after the take, so the
    take's step walks to it and uses the tome at once."""

    ARRIVED = guildroute.WalkAnswer(guildroute.ARRIVED, "", "a giver", yards=2.0)
    NOTHING = {"status": "unchanged", "detail": "the use changed nothing"}
    MOVING = {"status": "error", "detail": "character is moving"}
    SUMMONED = {"status": "applied", "result": json.dumps({"outcome": "spent"})}
    OWN_PET = {
        "status": "applied",
        "result": json.dumps(
            {
                "outcome": "progressed",
                "pet_gained": True,
                "counter_before": 7,
                "counter_after": 7,
            }
        ),
    }

    def run_step(self, answers):
        loop = _Loop([self.ARRIVED] * 9, answers)
        loop._class_use_streaks = classuse.RefusalStreaks()
        loop._class_hunts = classquest.Hunts()
        loop._run_rest = types.MethodType(bridge.Bridge._run_rest, loop)
        loop._class_use_row = types.MethodType(bridge.Bridge._class_use_row, loop)
        loop._class_rewalk = types.MethodType(bridge.Bridge._class_rewalk, loop)
        row = guildjobs.guildcorps.Row
        source = "guildjobs:classquest:Mok"
        step = guildjobs.guildcorps.Step(
            "Mok",
            classquest.ACTION,
            1795,
            "Mok takes The Binding",
            rows=(
                row("quest", "take quest:1795", "", source),
                row("job", "walk-to-spawn creature:14384 near:1 max:2000", "", source),
                row("quest", "use-item-here item:6999", "", source),
            ),
            walk=row("job", "walk-to-spawn creature:14366 max:2000", "", source),
        )
        written, slept = [], []

        def insert(holder, one):
            written.append(one.command)
            return len(written)

        def insert_walk(step, walk, rows, cap):
            return insert(step.holder, walk)

        async def nap(seconds):
            slept.append(seconds)

        async def answer(row_id, seconds):
            return loop.answers.pop(0)

        loop._await_corps_answer = answer

        with (
            mock.patch.object(bridge, "_insert_corps_row", insert),
            mock.patch.object(bridge, "_insert_job_walk", insert_walk),
            mock.patch.object(bridge, "_memo_delete", lambda kind, name: None),
            mock.patch.object(bridge.asyncio, "sleep", nap),
        ):
            asyncio.run(loop._run_job_step(step, 2000.0))
        return [c.split(" max:")[0] for c in written], slept

    CHAIN = [
        "walk-to-spawn creature:14366",
        "take quest:1795",
        "walk-to-spawn creature:14384 near:1",
    ]
    USE = "use-item-here item:6999"
    BACK = CHAIN[-1]

    def test_the_tome_is_used_at_once_and_the_member_stays_for_the_demon(self):
        written, slept = self.run_step([TAKEN, self.SUMMONED])
        self.assertEqual(written, [*self.CHAIN, self.USE, self.BACK])
        self.assertEqual(slept, [])

    def test_a_use_before_the_circle_stands_is_asked_again_beside_it(self):
        for early in (self.NOTHING, self.MOVING):
            with self.subTest(early=early["detail"]):
                written, slept = self.run_step([TAKEN, early, self.SUMMONED])
                self.assertEqual(
                    written, [*self.CHAIN, self.USE, self.BACK, self.USE, self.BACK]
                )
                self.assertEqual(slept, [classuse.LATER_WAIT_SECONDS])

    def test_the_members_own_pet_back_is_not_the_demon(self):
        written, _slept = self.run_step([TAKEN, self.OWN_PET, self.SUMMONED])
        self.assertEqual(written.count(self.USE), 2)

    def test_the_asks_end_and_a_refused_take_uses_nothing(self):
        written, _slept = self.run_step([TAKEN] + [self.NOTHING] * 9)
        self.assertEqual(written.count(self.USE), classuse.FOCUS_ATTEMPTS)
        self.assertEqual(written[-1], self.USE)
        written, _slept = self.run_step([{"status": "error", "detail": "not eligible"}])
        self.assertEqual(written, self.CHAIN[:2])


if __name__ == "__main__":
    unittest.main()
