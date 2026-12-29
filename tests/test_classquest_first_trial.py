"""The Blood Elf paladin's The First Trial (9678) lights the brazier.

The quest asks for Sangrias Stillblade (17716) killed. He has no spawn row: a
core script summons him when the Gilded Brazier (181956) is used, and no world
table says so. The book had nothing to do for the quest, so a paladin that had
crossed the sea and taken it was brought home with the quest unfinished
(classquest.RELEASED_KILLS).
"""

import unittest

import classquest
import guildjobs
from test_classquest_use import giver, qrow, spawn

ISLE, KNIGHT_LORD = 530, 17717
TRIAL, NEXT, REWARD = 9678, 9681, 99999
STILLBLADE, BRAZIER = 17716, 181956
PALADIN, BLOOD_ELF = 2, 10
LORD = dict(spawn(1, KNIGHT_LORD, 9850.0, -7520.0, "Knight-Lord", ISLE))
BRAZIER_SPAWN = spawn(27222, BRAZIER, 8103.0, -7541.0, "Gilded Brazier", ISLE)


def paladin_quest(entry, title, **over):
    return qrow(entry, title, sort=-141, classes=2, races=512, min_level=12, **over)


def trials():
    return classquest.build(
        quest_rows=[
            paladin_quest(TRIAL, "The First Trial", npc1=STILLBLADE, npc_count1=1),
            paladin_quest(NEXT, "Next", prev=TRIAL, reward=REWARD, display=REWARD),
        ],
        giver_rows=[
            giver(quest, role, LORD)
            for quest in (TRIAL, NEXT)
            for role in ("start", "end")
        ],
        spawn_rows=[],
        loot_rows=[],
        object_rows=[BRAZIER_SPAWN],
    )


def paladin(**over):
    base = dict(
        name="Dawnzug",
        guild="Bonkers",
        role=guildjobs.RAIDER,
        level=60,
        class_id=PALADIN,
        race=BLOOD_ELF,
        online=True,
        map_id=ISLE,
        x=9850.0,
        y=-7520.0,
        zone_id=3487,
        eligible=True,
        quest_log={TRIAL: 3},
    )
    base.update(over)
    return guildjobs.Member(**base)


class TheFirstTrial(unittest.TestCase):
    def test_the_brazier_is_read_for_its_spawn(self):
        self.assertEqual(
            classquest.released_objects({STILLBLADE}), frozenset({BRAZIER})
        )

    def test_a_paladin_with_the_quest_goes_to_the_brazier(self):
        move, blocked = classquest.next_move(trials(), paladin())
        self.assertEqual(blocked, [])
        self.assertEqual(
            (move.kind, move.quest, move.spot.guid),
            (classquest.USE, TRIAL, BRAZIER_SPAWN["guid"]),
        )

    def test_it_uses_the_brazier(self):
        move, _ = classquest.next_move(trials(), paladin())
        self.assertEqual(
            classquest.use_command(move.use, move.spot), "use-gameobject %d" % BRAZIER
        )

    def test_the_finished_trial_is_handed_in(self):
        move, _ = classquest.next_move(trials(), paladin(quest_log={TRIAL: 1}))
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, TRIAL))


if __name__ == "__main__":
    unittest.main()
