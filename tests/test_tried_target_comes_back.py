"""A class quest whose only target was tried is asked again after a while (#1447).

The Symbol of Life has one creature in the world that counts for Redemption (9600).
A use there that came to nothing marked it as tried. The mark went only with progress
on the quest, and there is no progress without another use. Names here are invented;
the quest and the creature are the world's.
"""

import unittest

import classquest
from test_classquest import who

QUEST, MIN = 9600, 60.0
STALL, REST = classquest.HUNT_STALL_MINUTES * MIN, classquest.GIVE_UP_MINUTES * MIN
SHAMAN = classquest.Spawn(
    63139, 17542, 530, -2444.9, -12205.1, "Young Furbolg Shaman", near=4, creature=True
)


def left(hunts, now):
    """The target the member is sent to at `now`, None when it was tried."""
    avoid, off = hunts.state("Horn", now)
    member = who("Horn", map_id=530, x=-2450.0, y=-12200.0)
    tried = avoid.get(QUEST, ())
    return None if off else classquest._nearest_untried(member, (SHAMAN,), tried)


class TheOnlyTarget(unittest.TestCase):
    def stalled(self):
        hunts = classquest.Hunts()
        self.assertEqual(hunts.observe("Horn", QUEST, 0, SHAMAN, 0.0), "")
        again = hunts.observe("Horn", QUEST, 0, SHAMAN, STALL)
        self.assertEqual(again, classquest.REROLL)
        return hunts

    def test_it_is_left_alone_for_the_rest(self):
        hunts = self.stalled()
        self.assertIsNone(left(hunts, STALL + 1))
        self.assertIsNone(left(hunts, STALL + REST - 1))

    def test_it_is_asked_again_after_the_rest(self):
        self.assertEqual(left(self.stalled(), STALL + REST), SHAMAN)

    def test_the_new_round_has_its_own_half_hour(self):
        hunts, again = self.stalled(), STALL + REST
        self.assertEqual(hunts.observe("Horn", QUEST, 0, SHAMAN, again), "")
        self.assertEqual(hunts.observe("Horn", QUEST, 0, SHAMAN, again + STALL - 1), "")
        self.assertEqual(left(hunts, again + STALL - 1), SHAMAN)
        last = hunts.observe("Horn", QUEST, 0, SHAMAN, again + STALL)
        self.assertEqual(last, classquest.REROLL)
        self.assertIsNone(left(hunts, again + STALL + 1))


class TheClockOfAMemberThatWasAway(unittest.TestCase):
    def test_the_first_failed_use_after_hours_elsewhere_is_no_stall(self):
        hunts = classquest.Hunts()
        hunts.observe("Horn", QUEST, 0, SHAMAN, 0.0)
        back = 5 * REST
        self.assertEqual(hunts.observe("Horn", QUEST, 0, SHAMAN, back), "")
        self.assertEqual(left(hunts, back + MIN), SHAMAN)

    def test_a_short_absence_still_counts(self):
        hunts = classquest.Hunts()
        hunts.observe("Horn", QUEST, 0, SHAMAN, 0.0)
        late = hunts.observe("Horn", QUEST, 0, SHAMAN, REST - 1)
        self.assertEqual(late, classquest.REROLL)


if __name__ == "__main__":
    unittest.main()
