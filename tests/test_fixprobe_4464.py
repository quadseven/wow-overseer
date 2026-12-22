"""The live probe of #4464, on rows from before its fix and after it."""

import unittest

from _probe_world import HOUR, LIVE_AT, TAKEN, World
from fixprobes.pr4464 import PROBE
from fixproof import LIVE, NO_EFFECT


class WalkCutByARestart(unittest.TestCase):
    """#4458: a walk that arrived is followed by the row it was for."""

    WALK = "walk-to-spawn creature:3328 near:12 max:20000"
    ARRIVED = '{"outcome":"arrived","reason":""}'

    def setUp(self):
        self.world = World(self, PROBE)

    def step(self, member, hour, took=600, then=5, kind="attune", walk="-walk"):
        """A walk of `took` seconds, and its next row `then` seconds after it."""
        at = LIVE_AT + hour * HOUR
        rows = [(kind + walk, self.WALK, "applied", self.ARRIVED, at, at + took)]
        if then is not None:
            end = at + took + then
            rows.append((kind, "take quest:7848", "applied", TAKEN, end, end))
        for action, command, status, result, made, ended in rows:
            self.world.db.execute(
                "INSERT INTO overseer_command (target_name, command, source, status, "
                "result, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    member,
                    command,
                    "guildjobs:%s:%s" % (action, member),
                    status,
                    result,
                    made,
                    ended,
                ),
            )

    def fill(self, cut):
        for n in range(420 - cut):
            self.step("Seat%d" % n, 1 + n / 10)
        for n in range(cut):
            self.step("Cut%d" % n, 2 + n, then=None)

    def test_at_the_old_rate_it_reads_no_effect_and_shows_who_was_cut(self):
        self.fill(cut=19)
        self.assertEqual(self.world.counts(), (420, 19))
        self.assertEqual(self.world.verdict(), NO_EFFECT)
        self.assertEqual(self.world.shown()[0], "Cut18")

    def test_with_the_walks_carried_on_it_reads_live(self):
        self.fill(cut=2)
        self.assertEqual(self.world.verdict(), LIVE)

    def test_a_row_too_late_or_another_walk_is_not_the_next_row(self):
        self.step("Amber", 1, then=301)
        self.step("Birch", 1, then=None)
        self.step("Birch", 2)
        self.step("Cedar", 1, then=300)
        self.assertEqual(self.world.counts(), (4, 2))

    def test_a_walk_written_under_its_jobs_own_source_counts(self):
        self.step("Amber", 1, kind="supply", walk="")
        self.step("Birch", 1, kind="supply", walk="", then=None)
        self.assertEqual(self.world.counts(), (2, 1))

    def test_a_walk_that_just_arrived_is_not_judged_yet(self):
        self.step("Amber", 72 - 0.2, then=None)
        self.assertEqual(self.world.counts(), (0, 0))

    def test_another_kinds_walk_is_left_out(self):
        self.step("Amber", 1, kind="level", then=None)
        self.assertEqual(self.world.counts(), (0, 0))


if __name__ == "__main__":
    unittest.main()
