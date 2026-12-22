"""The live probe of #4468, on rows from before its fix and after it."""

import unittest

from _probe_world import HOUR, LIVE_AT, REFUSED, World
from fixprobes.pr4468 import PROBE
from fixproof import LIVE, NO_EFFECT


class TrainerCrossing(unittest.TestCase):
    """#4468: no mage sails for a spell taught on map 530 alone."""

    # Trainer list -> its spells, each with the level and the spell it asks.
    # 1 stands on both continents, 2 (Alliance) on map 1, 3 in Shattrath.
    TEACHES = {1: ((10, 60, 0), (11, 60, 99), (12, 70, 0)), 2: ((20, 60, 0),)}
    TEACHES[3] = ((30, 60, 0),)
    STANDS = ((1, 0, 0), (1, 1, 0), (2, 1, 4), (3, 530, 8))
    LEARNED = '{"outcome":"learned","taught":[20]}'

    def world(self, knows, race=1, crossings=5):
        """One level 60 mage that `knows` these spells and asked for boats."""
        world = World(self, PROBE)
        for trainer, spells in self.TEACHES.items():
            world.db.execute(
                "INSERT INTO acore_world.trainer VALUES (?, 0, 8)", (trainer,)
            )
            for spell in spells:
                world.db.execute(
                    "INSERT INTO acore_world.trainer_spell VALUES (?, ?, ?, ?)",
                    (trainer, *spell),
                )
        for entry, (trainer, map_id, enemy) in enumerate(self.STANDS):
            for insert, row in (
                ("creature_default_trainer VALUES (?, ?)", (entry, trainer)),
                ("creature (id, map) VALUES (?, ?)", (entry, map_id)),
                ("creature_template VALUES (?, ?)", (entry, entry)),
                ("factiontemplate_dbc VALUES (?, ?)", (entry, enemy)),
            ):
                world.db.execute("INSERT INTO acore_world." + insert, row)
        world.db.execute(
            "INSERT INTO characters VALUES (1, 'Amber', 60, 0, 8, ?)", (race,)
        )
        for spell in knows:
            world.db.execute("INSERT INTO character_spell VALUES (1, ?)", (spell,))
        self.walk(world, -30, "error", REFUSED)
        for n in range(crossings):
            world.row("train-cross", "Amber", n, "cross-to-map map:1", "{}")
        return world

    @staticmethod
    def walk(world, hour, status, result):
        world.db.execute(
            "INSERT INTO overseer_command (target_name, command, source, status, "
            "result, created_at) VALUES ('Amber', 'walk-to-trainer class', "
            "'guildtrain:Amber', ?, ?, ?)",
            (status, result, LIVE_AT + hour * HOUR),
        )

    def test_before_the_fix_it_reads_no_effect_and_shows_the_mage(self):
        world = self.world(knows=(10, 20))
        self.assertEqual(world.counts(), (1, 5))
        self.assertEqual(world.verdict(), NO_EFFECT)
        self.assertEqual(set(world.shown()), {"Amber"})

    def test_with_the_mage_at_home_it_reads_live(self):
        world = self.world(knows=(10, 20), crossings=0)
        self.assertEqual(world.verdict(), LIVE)

    def test_a_mage_that_can_still_learn_over_there_is_left_out(self):
        self.assertEqual(self.world(knows=(10,)).counts(), (0, 0))
        # The same spell is no way out for the side that trainer attacks.
        self.assertEqual(self.world(knows=(10,), race=2).counts(), (1, 5))

    def test_a_crossing_that_ended_in_a_lesson_is_left_out(self):
        world = self.world(knows=(10, 20))
        self.walk(world, 6, "applied", self.LEARNED)
        self.assertEqual(world.counts(), (1, 0))


if __name__ == "__main__":
    unittest.main()
