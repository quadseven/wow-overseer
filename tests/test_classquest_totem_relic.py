"""The relic a shaman gets for its four totems is no class reward.

Relic of the Earthen Ring (14111, 14100) asks for the totems the Calls of Earth,
Fire, Water and Air hand over and gives one relic that stands for them. It teaches
no spell. A shaman that lacked a totem, or kept them in the bank, took it over and
over, ahead of the Call it still owed, and could never hand it in.
"""

import unittest

import classquest
import guildjobs
from test_classquest_use import giver, qrow, spawn

SHAMAN, ORC = 7, 2
FIRE, WATER = 5176, 5177
CALL_OF_FIRE, CALL_OF_WATER = 1527, 96
RELICS = (14100, 14111)


def book():
    call = dict(classes=1 << (SHAMAN - 1), races=0)
    quests = [
        qrow(CALL_OF_FIRE, "Call of Fire", **call, reward=2075, display=3599),
        qrow(
            CALL_OF_WATER,
            "Call of Water",
            **call,
            min_level=20,
            reward=5396,
            display=5394,
        ),
    ]
    quests += [
        qrow(
            relic,
            "Relic of the Earthen Ring",
            **call,
            min_level=30,
            display=66747,
            item1=FIRE,
            item_count1=1,
            item2=WATER,
            item_count2=1,
        )
        for relic in RELICS
    ]
    spots = {CALL_OF_FIRE: 500.0, CALL_OF_WATER: 600.0, 14100: 10.0, 14111: 20.0}
    givers = [
        giver(quest, role, spawn(quest, quest, x, 0.0, "Giver %d" % quest))
        for quest, x in spots.items()
        for role in ("start", "end")
    ]
    return classquest.build(quests, givers, [], [])


def shaman(*done, **over):
    base = dict(
        name="Zug",
        guild="Bonkers",
        role=guildjobs.RAIDER,
        level=60,
        class_id=SHAMAN,
        race=ORC,
        online=True,
        map_id=1,
        x=0.0,
        y=0.0,
        quests_done=frozenset(done),
    )
    base.update(over)
    return guildjobs.Member(**base)


class TheRelicIsNoClassReward(unittest.TestCase):
    def test_a_shaman_that_lacks_a_totem_is_sent_for_it_alone(self):
        found = classquest.moves(book(), shaman(CALL_OF_FIRE))
        self.assertEqual({m.quest for m in found}, {CALL_OF_WATER})

    def test_a_shaman_with_every_totem_quest_done_owes_nothing(self):
        done = shaman(CALL_OF_FIRE, CALL_OF_WATER)
        self.assertEqual(classquest.next_move(book(), done), (None, []))
        self.assertIsNone(classquest.owed(book(), done))

    def test_the_count_of_class_rewards_leaves_it_out(self):
        spells = {s for _klass, group in book().groups for s in group}
        self.assertEqual(spells, {2075, 3599, 5396, 5394})

    def test_one_the_log_holds_complete_is_still_handed_in(self):
        held = shaman(CALL_OF_FIRE, CALL_OF_WATER, quest_log={14111: 1})
        move, _blocked = classquest.next_move(book(), held)
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, 14111))


if __name__ == "__main__":
    unittest.main()
