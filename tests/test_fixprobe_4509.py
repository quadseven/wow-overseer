"""The live probe of #4509, on rows from before its fix and after it."""

import unittest

from _probe_world import World
from fixprobes.pr4509 import PROBE
from fixproof import LIVE, NO_EFFECT

HUMAN, ORC = 1, 2
# Spawn id -> its faction template and that template's EnemyGroup, as the client
# has them: Undercity attacks the Alliance (2), Ironforge the Horde (4), Booty
# Bay neither.
UNDERCITY, IRONFORGE, BOOTY_BAY = 38406, 111, 8
BANKERS = {UNDERCITY: (68, 2), IRONFORGE: (55, 4), BOOTY_BAY: (120, 0)}


class TheOtherSidesBank(unittest.TestCase):
    """#4509: no member is walked to a banker of the other side."""

    def world(self, walks):
        """One walk an hour of each (pass, member, banker) of `walks`."""
        world = World(self, PROBE)
        for spawn, (faction, enemy) in BANKERS.items():
            for into, row in (
                ("creature VALUES (?, 0, ?)", (spawn, spawn)),
                ("creature_template VALUES (?, ?)", (spawn, faction)),
                ("factiontemplate_dbc VALUES (?, ?)", (faction, enemy)),
            ):
                world.db.execute("INSERT INTO acore_world." + into, row)
        for guid, (name, race) in enumerate((("Oak", HUMAN), ("Thorn", ORC))):
            world.db.execute(
                "INSERT INTO characters (guid, name, race) VALUES (?, ?, ?)",
                (guid, name, race),
            )
        for hour in range(8):
            for action, name, spawn in walks:
                command = "walk-to-spawn creature:%d max:20000" % spawn
                world.row(action, name, hour, command=command)
        return world

    def test_walks_to_the_other_sides_banker_read_no_effect(self):
        world = self.world(
            [
                ("seat-bank-walk", "Oak", UNDERCITY),
                ("quester-sell-bank-walk", "Thorn", IRONFORGE),
                ("seat-bank-walk", "Oak", IRONFORGE),
            ]
        )
        self.assertEqual(world.counts(), (24, 16))
        self.assertEqual(world.verdict(), NO_EFFECT)

    def test_walks_to_its_own_or_a_neutral_banker_read_live(self):
        world = self.world(
            [
                ("seat-bank-walk", "Oak", IRONFORGE),
                ("quester-sell-bank-walk", "Thorn", UNDERCITY),
                ("seat-bank-walk", "Thorn", BOOTY_BAY),
                # Another pass's walk is not counted.
                ("classquest-walk", "Oak", UNDERCITY),
            ]
        )
        self.assertEqual(world.counts(), (24, 0))
        self.assertEqual(world.verdict(), LIVE)


if __name__ == "__main__":
    unittest.main()
