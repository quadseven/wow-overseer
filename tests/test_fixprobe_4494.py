"""The live probe of #4494, on rows from before its fix and after it."""

import unittest

from _probe_world import HOUR, LIVE_AT, World
from fixprobes.pr4494 import PROBE
from fixproof import LIVE, NO_EFFECT

WALK = "walk-to-trainer class max:20000"
MINUTE = 1 / 60


class CommandsIntoAHold(unittest.TestCase):
    """#4494: no strategy command goes to a member while a row holds it."""

    def setUp(self):
        self.world = World(self, PROBE)

    def row(self, name, hour, command, kind="bot", minutes=0, source="overseer:life"):
        """A row written at `hour` whose last change came `minutes` later."""
        at = LIVE_AT + hour * HOUR
        self.world.db.execute(
            "INSERT INTO overseer_command (target_name, command, kind, status, source, "
            "created_at, updated_at) VALUES (?, ?, ?, 'applied', ?, ?, ?)",
            (name, command, kind, source, at, at + minutes * 60),
        )

    def test_before_the_fix_commands_landed_on_walks(self):
        for n in range(6):
            self.row("Amber", n, WALK, "cast", minutes=10)
            self.row("Amber", n + 5 * MINUTE, "nc +gather")
            self.row("Amber", n + 30 * MINUTE, "nc +gather")
        self.assertEqual(self.world.counts(), (12, 6))
        self.assertEqual(self.world.verdict(), NO_EFFECT)

    def test_after_the_fix_they_wait_for_the_end_of_it(self):
        self.row("Amber", 1, WALK, "cast", minutes=10)
        self.row("Amber", 1.3, "nc +new rpg")
        self.row("Amber", 2, "use", "hearth", minutes=1)
        self.row("Amber", 2 + 3.5 * MINUTE, "nc +new rpg")
        self.row("Birch", 1, "hello", "chat", minutes=10)
        self.row("Birch", 1.1, "co +retreat from danger")
        for n in range(2600):  # As many commands as in a day before the fix.
            self.row("Cedar", n / 200, "nc +follow")
        self.assertEqual(self.world.counts(), (2603, 0))
        self.assertEqual(self.world.verdict(), LIVE)

    def test_a_hold_outlasts_its_row(self):
        self.row("Amber", 1, WALK, "cast", minutes=10)
        self.row("Amber", 1 + 10.5 * MINUTE, "nc +new rpg")
        self.assertEqual(self.world.counts(), (1, 1))

    def test_a_persons_order_and_another_command_are_left_out(self):
        self.row("Amber", 1, WALK, "cast", minutes=10)
        self.row("Amber", 1.1, "nc +grind", source="discord:1")
        self.row("Amber", 1.1, "follow")
        self.row("Amber", 1.1, "nc +gather", source="overseer:guildgather")
        self.assertEqual(self.world.counts(), (0, 0))

    def test_each_kind_of_hold_counts(self):
        for n, (kind, command) in enumerate(
            (
                ("hearth", "use"),
                ("job", "cross-to-map map:0"),
                ("job", "walk-to-spawn creature:1"),
                ("job", "ride-to-stop map:1 x:1 y:1"),
                ("job", "hunt-spawn creature:1"),
                ("quest", "use-gameobject 7"),
            )
        ):
            name = "Elm%d" % n
            self.row(name, 1, command, kind, minutes=10)
            self.row(name, 1.1, "nc -grind")
        self.assertEqual(self.world.counts(), (6, 6))


if __name__ == "__main__":
    unittest.main()
