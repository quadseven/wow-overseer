"""Quest 731, The Absent Minded Prospector: a scripted event with no objectives.

The ticket's world rows: QuestLevel 20, MinLevel 15, Darkshore, previous quest
729, and no required item or creature/object rows. The quest completes only by
a scripted event no lone quester drives, so no quester can finish it.

With no objective row there is no counter for a quester's hunt, loot or use to
move, so a held quest cannot progress. After two hours of play the quester pass
names that as SCRIPTED_EVENT (the quest completes only by a scripted event no
lone quester drives), not NO_OBJECTIVES and not a bare STALLED. No cause
beyond the world rows is named here.
"""

import unittest

import classhunt
import classquest
import guildlevel
import questers
from test_questers import HUMAN, PRIEST, giver, mirra, quest, world

DARKSHORE = 100
QUEST_731 = 731


def absent_minded_world():
    row = quest(
        QUEST_731,
        DARKSHORE,
        20,
        min_level=15,
        prev=729,
        title="The Absent Minded Prospector",
    )
    row["npc_count1"] = 0
    row["special"] = guildlevel.EXPLORATION_OR_EVENT_FLAG
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(QUEST_731, "start", 7310, 731, 0, 0),
            giver(QUEST_731, "end", 7310, 731, 0, 0),
        ],
    )


def holder():
    return mirra(
        name="Mirra",
        level=20,
        race=HUMAN,
        class_id=PRIEST,
        zone_id=DARKSHORE,
        quests_done=frozenset({729}),
        quest_log={QUEST_731: questers.STATUS_INCOMPLETE},
    )


def play(cat, member, minutes):
    clock, found, move = questers.Clock(), [], None
    for minute in range(0, minutes + 1, 5):
        p = questers.plan(cat, member, clock, minute * 60.0, last_quest=QUEST_731)
        found += [b.reason for b in p.broken if b.quest == QUEST_731]
        move = p.move or move
    return found, move


class WhyNoQuesterFinishesAbsentMindedProspector(unittest.TestCase):
    def test_the_world_rows_give_it_no_objective(self):
        world_quest = absent_minded_world().quest(QUEST_731)
        self.assertEqual((world_quest.kills, world_quest.items), ((), ()))
        self.assertEqual(0, classhunt.wanted(world_quest))
        self.assertTrue(absent_minded_world().facts[QUEST_731].scripted_event)

    def test_it_is_not_broken_before_two_hours_of_play(self):
        found, _move = play(absent_minded_world(), holder(), 115)
        self.assertEqual([], found)

    def test_two_hours_of_play_name_the_scripted_event_not_a_stall(self):
        found, move = play(absent_minded_world(), holder(), 120)
        self.assertEqual([questers.SCRIPTED_EVENT], found)
        self.assertNotIn(questers.STALLED, found)
        self.assertNotIn(questers.NO_OBJECTIVES, found)
        self.assertEqual((move.kind, move.quest), (classquest.ABANDON, QUEST_731))


if __name__ == "__main__":
    unittest.main()
