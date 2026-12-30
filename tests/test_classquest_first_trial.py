"""The Blood Elf paladin's The First Trial (9678) lights the brazier.

The quest asks for Sangrias Stillblade (17716) killed. He has no spawn row: a
core script summons him when the Gilded Brazier (181956) is used, and no world
table says so. The book had nothing to do for the quest, so a paladin that had
crossed the sea and taken it was brought home with the quest unfinished
(classquest.RELEASED_KILLS). One that had left with the quest was never sent
back either: the orb was for a quest not yet taken (classquest.next_work).
"""

import unittest

import classquest
import guildjobs
from test_classquest_use import giver, qrow, spawn

EASTERN, KALIMDOR, ISLE, KNIGHT_LORD = 0, 1, 530, 17717
TRIAL, NEXT, REWARD = 9678, 9681, 99999
STILLBLADE, BRAZIER = 17716, 181956
PALADIN, BLOOD_ELF = 2, 10
LORD = dict(spawn(1, KNIGHT_LORD, 9850.0, -7520.0, "Knight-Lord", ISLE))
BRAZIER_SPAWN = spawn(27222, BRAZIER, 8103.0, -7541.0, "Gilded Brazier", ISLE)
ORB = {
    "guid": 4401,
    "entry": 184503,
    "map_id": EASTERN,
    "x": 1805.0,
    "y": 349.0,
    "z": 70.9,
    "name": "Orb of Translocation",
}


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
        isle_orb_rows=[ORB],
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


class LeftWithTheQuest(unittest.TestCase):
    def rows(self, status):
        member = paladin(map_id=EASTERN, x=1900.0, y=250.0, quest_log={TRIAL: status})
        step = guildjobs.class_step(member, trials(), [], 5000)[0]
        return [r.command for r in step.rows]

    def test_it_goes_back_through_the_orb_and_on_to_the_brazier(self):
        self.assertEqual(
            self.rows(3),
            [
                guildjobs.ISLE_CLICK,
                "walk-to-spawn gameobject:27222 near:4 max:5000",
                "use-gameobject %d" % BRAZIER,
            ],
        )

    def test_with_the_quest_complete_it_goes_back_to_hand_it_in(self):
        self.assertEqual(
            self.rows(1),
            [
                guildjobs.ISLE_CLICK,
                "walk-to-spawn creature:1 max:5000",
                "turnin quest:%d" % TRIAL,
            ],
        )

    def test_from_kalimdor_it_crosses_to_the_orb_first(self):
        move, _ = classquest.next_move(trials(), paladin(map_id=KALIMDOR))
        self.assertEqual((move.kind, move.to_map), (classquest.CROSS, EASTERN))

    def test_a_raid_seat_that_may_not_leave_stays(self):
        member = paladin(map_id=EASTERN, raid_map=EASTERN)
        self.assertIsNone(classquest.next_move(trials(), member)[0])


BRAZIER_WALK = "walk-to-spawn gameobject:27222 near:4 max:5000"
LIGHT_IT = "use-gameobject %d" % BRAZIER


class TheUseBehindTheTake(unittest.TestCase):
    """The take was made three times and the brazier never lit: the next pass
    came minutes later, after a sale or a battleground queue."""

    def rows(self, book=None, recent=(), **over):
        member = paladin(**{"quest_log": {}, **over})
        step = guildjobs.class_step(member, book or trials(), list(recent), 5000)[0]
        return [r.command for r in step.rows]

    def test_the_brazier_follows_the_take_in_the_same_step(self):
        self.assertEqual(self.rows(), ["take quest:%d" % TRIAL, BRAZIER_WALK, LIGHT_IT])

    def test_so_it_does_for_one_that_comes_through_the_orb(self):
        self.assertEqual(
            self.rows(map_id=EASTERN, x=1900.0, y=250.0),
            [
                guildjobs.ISLE_CLICK,
                "walk-to-spawn creature:1 max:5000",
                "take quest:%d" % TRIAL,
                BRAZIER_WALK,
                LIGHT_IT,
            ],
        )

    def test_a_full_bag_takes_the_quest_and_stops_there(self):
        self.assertEqual(self.rows(free_slots=0), ["take quest:%d" % TRIAL])

    def test_a_use_on_another_map_is_no_part_of_the_step(self):
        book = trials()
        quest = book.quests[TRIAL]
        use = quest.uses[0]
        far = tuple(classquest.replace(s, map_id=KALIMDOR) for s in use.spots)
        book.quests[TRIAL] = classquest.replace(
            quest, uses=(classquest.replace(use, spots=far),)
        )
        self.assertEqual(self.rows(book), ["take quest:%d" % TRIAL])

    def test_a_hunt_is_left_to_the_next_pass(self):
        book = trials()
        quest = book.quests[TRIAL]
        book.quests[TRIAL] = classquest.replace(
            quest, uses=(), fields=quest.uses[0].spots
        )
        self.assertEqual(self.rows(book), ["take quest:%d" % TRIAL])


if __name__ == "__main__":
    unittest.main()
