"""Quest 1368 Gelkis Alliance: why no quester can finish it, from the world rows.

The ticket's world rows: QuestLevel 33, MinLevel 30, Desolace, and no required
item or creature/object rows. Its giver is Gurda Wildmane (creature 5412) and
its ender is Uthek the Wise (creature 5397), both on map 1. With no objective
row there is no counter for a quester's hunt, loot or use to move, so a held
quest cannot progress. After two hours of play the quester pass names that as
NO_OBJECTIVES rather than a bare stall, and drops the quest. No cause beyond
the world rows is named here.

The giver/ender entry and spawn position are fixture-only: the ticket lists no
giver, ender or spawn rows.
"""

import unittest

import classhunt
import classquest
import questers
from test_questers import ORC, PRIEST, giver, mirra, quest, world

GELKIS_ALLIANCE = 1368
DESOLACE = 405
GIVER_ENTRY = 5412
ENDER_ENTRY = 5397


def gelkis_alliance_world():
    row = quest(
        GELKIS_ALLIANCE,
        DESOLACE,
        33,
        min_level=30,
        title="Gelkis Alliance",
    )
    row["npc_count1"] = 0
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(GELKIS_ALLIANCE, "start", 136801, GIVER_ENTRY, 0, 0, map_id=1),
            giver(GELKIS_ALLIANCE, "end", 136802, ENDER_ENTRY, 0, 0, map_id=1),
        ],
    )


def holder():
    return mirra(
        name="Mortane",
        level=33,
        race=ORC,
        class_id=PRIEST,
        zone_id=DESOLACE,
        quest_log={GELKIS_ALLIANCE: questers.STATUS_INCOMPLETE},
    )


def play(cat, member, minutes):
    clock, found, move = questers.Clock(), [], None
    for minute in range(0, minutes + 1, 5):
        p = questers.plan(
            cat, member, clock, minute * 60.0, last_quest=GELKIS_ALLIANCE
        )
        found += [b.reason for b in p.broken if b.quest == GELKIS_ALLIANCE]
        move = p.move or move
    return found, move


class WhyNoQuesterFinishesGelkisAlliance(unittest.TestCase):
    def test_the_world_rows_give_it_no_objective(self):
        world_quest = gelkis_alliance_world().quest(GELKIS_ALLIANCE)
        self.assertEqual((world_quest.kills, world_quest.items), ((), ()))
        self.assertEqual(0, classhunt.wanted(world_quest))

    def test_it_is_not_broken_before_two_hours_of_play(self):
        found, _move = play(gelkis_alliance_world(), holder(), 115)
        self.assertEqual([], found)

    def test_two_hours_of_play_name_the_missing_objectives_not_a_stall(self):
        found, move = play(gelkis_alliance_world(), holder(), 120)
        self.assertEqual([questers.NO_OBJECTIVES], found)
        self.assertNotIn(questers.STALLED, found)
        self.assertEqual(
            (move.kind, move.quest), (classquest.ABANDON, GELKIS_ALLIANCE)
        )


if __name__ == "__main__":
    unittest.main()
