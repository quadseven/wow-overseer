"""The live probe of #4513, on rows from before its fix and after it."""

import unittest

from _probe_world import World
from fixprobes.pr4513 import PROBE
from fixproof import LIVE, NO_EFFECT

ORC, DRAENEI = 2, 11
# Spawn id -> its faction template and that template's EnemyGroup, as the client
# has them: Thunder Bluff attacks the Alliance (2), the Exodar the Horde (4).
SILN, JAVAD, TARGET = 26656, 1815, 9955
PEOPLE = {SILN: (104, 2), JAVAD: (1638, 4), TARGET: (123, 4)}


class TheOtherSidesGiver(unittest.TestCase):
    """#4513: no member is walked to a class quest giver of the other side."""

    def world(self, *walks):
        """Five walks an hour of each (member, spawn) of `walks`, for 8 hours."""
        world = World(self, PROBE)
        for spawn, (faction, enemy) in PEOPLE.items():
            for into, row in (
                ("creature VALUES (?, 0, ?)", (spawn, spawn)),
                ("creature_template VALUES (?, ?)", (spawn, faction)),
                ("factiontemplate_dbc VALUES (?, ?)", (faction, enemy)),
            ):
                world.db.execute("INSERT INTO acore_world." + into, row)
        world.db.execute(
            "INSERT INTO acore_world.creature_queststarter VALUES (?, 8410)", (SILN,)
        )
        world.db.execute(
            "INSERT INTO acore_world.creature_questender VALUES (?, 8410)", (JAVAD,)
        )
        for guid, (name, race) in enumerate((("Oak", DRAENEI), ("Thorn", ORC))):
            world.db.execute(
                "INSERT INTO characters (guid, name, race) VALUES (?, ?, ?)",
                (guid, name, race),
            )
        for n in range(40):
            for name, spawn in walks:
                command = "walk-to-spawn creature:%d max:20000" % spawn
                world.row("classquest-walk", name, n % 8, command=command)
        return world

    def test_walks_to_the_other_sides_giver_read_no_effect(self):
        world = self.world(("Oak", SILN), ("Thorn", JAVAD), ("Thorn", SILN))
        self.assertEqual(world.counts(), (120, 80))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_its_own_givers_read_live_and_a_hostile_target_is_no_giver(self):
        world = self.world(("Oak", JAVAD), ("Thorn", SILN), ("Thorn", TARGET))
        self.assertEqual(world.counts(), (80, 0))
        self.assertEqual(world.verdict(), LIVE)


if __name__ == "__main__":
    unittest.main()
