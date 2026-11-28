"""A take or a hand-in is written only with its giver in reach (#3150).

The module takes or hands in a quest only with a creature (or object) of the
quest's relations within 20 yards of the member (mod-overseer
SPAWN_WALK_ARRIVE_YARDS). Read from the dev realm's command rows and the
worldserver log on 2026-11-28, the refusals "no giver of that quest in reach"
left since the spawn walk lingers and follows its giver came in two shapes:

- the spawn walk answered `arrived` while its own result put the member 33 to
  185 yards from the giver (`reached.yards`), most of them a walk that ran out
  its time, and the take was written anyway and refused;
- a giver that patrols a waypoint path was reached at 2 to 5 yards, and 11 to
  15 seconds later the take found it 27 to 48 yards on down its path.

So a walk that ended past the reach is not an arrival for a quest row, and a
quest row refused because its giver walked out of reach walks to the giver
once more and is asked once more.
"""

import asyncio
import json
import unittest

import guildjobs
import guildroute
import questers
from test_guildsocial_bridge import bridge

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
        bridge._insert_corps_row = insert
        try:
            asyncio.run(loop._run_job_step(step, 5000.0))
        finally:
            bridge._insert_corps_row = saved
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


if __name__ == "__main__":
    unittest.main()
