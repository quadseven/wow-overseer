"""The live probe of #4496, on lists from before its fix and after it."""

import unittest

from _probe_world import World
from fixprobes.pr4496 import PROBE
from fixproof import LIVE, NO_EFFECT

RIGHT = "+chat,+default,+gather,+loot,+new rpg"
NO_RPG = "+chat,+default,+gather,+loot"
STAYS = "+chat,+default,+gather,+loot,+stay"


class SavedLists(unittest.TestCase):
    """#4496: a member whose saved strategies a hold broke gets them back."""

    def setUp(self):
        self.world = World(self, PROBE)
        self.guid = 0

    def save(self, saved, count=1, roster=False):
        for _ in range(count):
            self.guid += 1
            name = "Member%d" % self.guid
            db = self.world.db
            db.execute(
                "INSERT INTO characters (guid, name) VALUES (?, ?)", (self.guid, name)
            )
            db.executemany(
                "INSERT INTO acore_playerbots.playerbots_db_store VALUES (?, ?, ?)",
                ((self.guid, "nc", saved), (self.guid, "co", "+aoe")),
            )
            if roster:
                db.execute("INSERT INTO overseer_roster VALUES (?)", (name,))

    def test_before_the_fix_most_lists_were_broken(self):
        self.save(NO_RPG, 8)
        self.save(STAYS, 7)
        self.save(RIGHT, 4)
        self.assertEqual(self.world.counts(), (19, 15))
        self.assertEqual(self.world.verdict(), NO_EFFECT)

    def test_after_the_fix_two_may_wait_for_their_turn(self):
        self.save(RIGHT, 17)
        self.save(NO_RPG, 2)
        self.assertEqual(self.world.counts(), (19, 2))
        self.assertEqual(self.world.verdict(), LIVE)

    def test_a_right_list_with_a_stay_is_broken_and_a_family_is_left_out(self):
        self.save(RIGHT + ",+stay")
        self.save(NO_RPG, 5, roster=True)
        self.assertEqual(self.world.counts(), (1, 1))


if __name__ == "__main__":
    unittest.main()
