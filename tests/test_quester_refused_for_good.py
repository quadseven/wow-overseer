"""A quester whose walk to one spawn is refused for good goes on with other work.

A hand-in stood with a creature of a world event that was not running. The
module refused the walk for good, the shared retry gate held every walk of that
quester for retrygate.PERMANENT_MINUTES, and the planner came back to the same
hand-in when its own shorter hold was over. The quester walked to no quest for
as long as the event was away (#2002).
"""

import json
import unittest

import classquest
import guildjobs
import questers
import retrygate
from test_questers import mirra, quest, giver, world

EVENT = "the spawn belongs to a world event that is not running"
AWAY = 1051
AWAY_WALK = "walk-to-spawn creature:%d near:1 max:20000" % AWAY
OTHER_WALK = "walk-to-spawn creature:77 near:1 max:20000"
SOURCE = guildjobs.source_for(questers.WALK_ACTION, "Mirra")


def refused(age, reason=EVENT, retryable=False, command=AWAY_WALK):
    said = {"outcome": "refused", "reason": reason, "retryable": retryable}
    return {
        "id": 1,
        "target_name": "Mirra",
        "source": SOURCE,
        "command": command,
        "status": "error",
        "age": age,
        "result": json.dumps(said, separators=(",", ":")),
    }


class TheGateHoldsTheSpawnAlone(unittest.TestCase):
    def test_the_gate_and_the_planner_name_the_same_action(self):
        self.assertEqual(guildjobs.QUESTER_WALK_ACTION, questers.WALK_ACTION)

    def test_another_walk_of_the_quester_may_go_at_once(self):
        rows = [refused(5)]
        self.assertEqual(
            guildjobs.retry_hold(SOURCE, AWAY_WALK, rows).kind, retrygate.PERMANENT
        )
        self.assertIsNone(guildjobs.retry_hold(SOURCE, OTHER_WALK, rows))

    def test_a_refusal_about_the_quester_holds_every_walk(self):
        rows = [refused(1, "character is in combat", retryable=True)]
        self.assertIsNotNone(guildjobs.retry_hold(SOURCE, OTHER_WALK, rows))


class ThePlannerLeavesItAsLong(unittest.TestCase):
    def left(self, *row, **kw):
        return questers.left_spawns("Mirra", questers.attempts([refused(*row, **kw)]))

    def test_a_refusal_for_good_is_left_as_long_as_the_gate_holds_it(self):
        for age in (
            0,
            classquest.SPAWN_REFUSED_MINUTES,
            retrygate.PERMANENT_MINUTES - 1,
        ):
            self.assertEqual(self.left(age), frozenset({AWAY}), age)
            self.assertIsNotNone(
                guildjobs.retry_hold(SOURCE, AWAY_WALK, [refused(age)]), age
            )
        self.assertEqual(self.left(retrygate.PERMANENT_MINUTES), frozenset())

    def test_a_refusal_that_may_pass_keeps_its_shorter_hold(self):
        age = classquest.SPAWN_REFUSED_MINUTES
        self.assertEqual(self.left(age, retryable=True), frozenset())

    def test_a_death_on_the_way_keeps_the_short_hold(self):
        age = classquest.SPAWN_SHORT_MINUTES
        self.assertEqual(self.left(age, reason=classquest.DEATH_REASON), frozenset())

    def test_the_quester_does_other_work_while_the_event_is_away(self):
        cat = world(
            extra_quests=[quest(51, 12, 2, title="The Faire")],
            extra_givers=[
                giver(51, "start", AWAY, 0, 0, 0),
                giver(51, "end", AWAY, 0, 0, 0),
            ],
        )
        member = mirra(quest_log={51: classquest.STATUS_COMPLETE})

        def move(tried):
            return questers.plan(
                cat, member, questers.Clock(), 0.0, tried=questers.attempts(tried)
            ).move

        first = move([])
        self.assertEqual((first.kind, first.quest), (classquest.TURN_IN, 51))
        for age in (5, retrygate.PERMANENT_MINUTES - 1):
            instead = move([refused(age)])
            self.assertIsNotNone(instead, age)
            self.assertNotEqual(instead.quest, 51, age)


if __name__ == "__main__":
    unittest.main()
