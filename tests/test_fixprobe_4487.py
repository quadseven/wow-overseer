"""The live probe of #4487, on rows from before its fix and after it."""

import json
import unittest

from _probe_world import HOUR, LIVE_AT, World
from fixprobes.pr4487 import PROBE
from fixproof import LIVE, NO_EFFECT, WAITING

# The module's two sentences, from its walk_refusals.json fixture.
NO_WAY = (
    "no trainer of this character's class with a class spell to teach it "
    "is reachable by a safe crossing"
)
NO_TRAINER = (
    "no trainer of this character's class on this map has a class spell to teach it now"
)


class AskedAgainOnTheSpot(unittest.TestCase):
    """#4487: a class walk refused for want of a way is not asked again on the spot."""

    def setUp(self):
        self.world = World(self, PROBE)

    def walk(self, name, hour, x=0, map_id=609, reason=NO_WAY, level=60, **columns):
        """A class walk `hour` hours after the fix, refused `x` yards along."""
        result = {"reason": reason, "map": map_id, "from": {"x": x, "y": 0, "z": 100}}
        row = {
            "target_name": name,
            "source": "guildtrain:" + name,
            "kind": "cast",
            "status": "error",
            "target_arg": str(level),
            "result": json.dumps(result),
            "created_at": LIVE_AT + hour * HOUR,
            "updated_at": LIVE_AT + hour * HOUR,
            **columns,
        }
        self.world.db.execute(
            "INSERT INTO overseer_command (%s) VALUES (%s)"  # noqa: S608 - this file's names
            % (", ".join(row), ", ".join("?" * len(row))),
            tuple(row.values()),
        )

    def test_before_the_fix_the_same_spot_is_refused_again(self):
        for hour in range(8):
            self.walk("Amber", hour)
        self.assertEqual(self.world.counts(), (8, 7))
        self.assertEqual(self.world.verdict(), NO_EFFECT)

    def test_after_the_fix_each_refusal_is_on_a_new_spot(self):
        for step in range(8):
            self.walk("Amber", step, x=60 * step)
        self.assertEqual(self.world.counts(), (8, 0))
        self.assertEqual(self.world.verdict(), LIVE)

    def test_what_frees_a_member_is_no_repeat(self):
        self.walk("Amber", -23)
        self.walk("Amber", 1.5)  # more than a day later
        self.walk("Birch", 1)
        self.walk("Birch", 2, status="applied", result='{"outcome":"aboard"}')
        self.walk("Birch", 3)
        self.walk("Cedar", 1, level=59)
        self.walk("Cedar", 2)
        self.walk("Dogwood", 1, map_id=0)
        self.walk("Dogwood", 2, map_id=1)
        self.walk("Elm", 1, reason=NO_TRAINER)
        self.assertEqual(self.world.counts(), (8, 0))

    def test_both_sentences_and_a_step_aside_are_the_same_spot(self):
        self.walk("Amber", 1, reason=NO_TRAINER)
        self.walk("Amber", 2, x=20)
        self.assertEqual(self.world.counts(), (2, 1))

    def test_another_refusal_and_an_answer_that_is_not_json_are_left_out(self):
        self.walk("Amber", 1, reason="character is in combat")
        self.walk("Amber", 2, reason="character is in combat")
        self.walk("Birch", 1, result=NO_WAY)
        self.walk("Birch", 2, result=NO_WAY)
        self.assertEqual(self.world.counts(), (2, 0))

    def test_too_few_refusals_settle_nothing(self):
        self.walk("Amber", 1)
        self.assertEqual(self.world.verdict(), WAITING)


if __name__ == "__main__":
    unittest.main()
