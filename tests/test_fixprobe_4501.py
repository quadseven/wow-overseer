"""The live probe of #4501, on rows from before its fix and after it."""

import unittest

from _probe_world import HOUR, LIVE_AT, World
from fixprobes.pr4501 import PROBE
from fixproof import LIVE, NO_EFFECT

TRAIN = "guildtrain:%s"
MINUTE = 1 / 60


class FreeAfterAShortWalk(unittest.TestCase):
    """#4501: a member is free for the other passes when its training walk ends."""

    def setUp(self):
        self.world = World(self, PROBE)

    def row(self, name, hour, source=TRAIN, command="walk-to-trainer class", took=2):
        at = LIVE_AT + hour * HOUR
        self.world.db.execute(
            "INSERT INTO overseer_command (target_name, command, source, kind, status, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, 'error', ?, ?)",
            (
                name,
                command,
                source % name,
                "cast" if source == TRAIN else "job",
                at,
                at + took,
            ),
        )

    def errand(self, name, hour, source="guildjobs:farm:%s"):
        self.row(name, hour, source, "walk-to-spawn creature:1", took=600)

    def test_before_the_fix_nobody_else_walked_the_member(self):
        for n in range(40):
            self.row("Amber%d" % n, 1)
            self.errand("Amber%d" % n, 1 + 46 * MINUTE)
        self.assertEqual(self.world.counts(), (40, 0))
        self.assertEqual(self.world.verdict(), NO_EFFECT)

    def test_after_the_fix_others_do(self):
        for n in range(40):
            self.row("Amber%d" % n, 1)
        for n in range(15):
            self.errand("Amber%d" % n, 1 + 20 * MINUTE)
        self.assertEqual(self.world.counts(), (40, 15))
        self.assertEqual(self.world.verdict(), LIVE)

    def test_a_crossing_counts_and_a_long_or_a_late_walk_does_not(self):
        crossing = "guildjobs:train-cross:%s"
        self.row("Birch", 1, crossing, "cross-to-map map:0")
        self.errand("Birch", 1.2)
        self.row("Cedar", 1, took=600)
        self.errand("Cedar", 1.5)
        self.row("Dogwood", 23.5)
        self.assertEqual(self.world.counts(), (1, 1))

    def test_its_own_pass_and_the_questers_do_not_count(self):
        for n, source in enumerate(
            (TRAIN, "guildjobs:quester-walk:%s", "overseer:guildrun%.0s")
        ):
            self.row("Elm%d" % n, 1)
            self.errand("Elm%d" % n, 1.2, source)
        self.assertEqual(self.world.counts()[1], 0)


if __name__ == "__main__":
    unittest.main()
