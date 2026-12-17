"""Quest 1368 Gelkis Alliance: why the quester gives up, from the world rows.

The ticket's world rows: QuestLevel 33, MinLevel 30, Desolace, and no required
item or creature/object rows. The live quest_template row 1368 also carries
RequiredFactionId1=92, RequiredFactionValue1=3000 (reputation with faction 92
at value 3000) -- a completion gate the quester does not model. The quester's
_broken_reason returns NO_OBJECTIVES after two hours because the quest has no
hunt/item/gameobject objectives, not because the quest is truly unfinishable.
The honest answer is "the quester doesn't model faction requirements", a
quester gap to ticket (wow-overseer#4378), not a broken quest.

The giver/ender entries are fixture-only (synthetic ids): creature_queststarter
and creature_questender have no rows for quest 1368, and the ticket lists no
giver, ender or spawn rows. The names Gurda Wildmane (5412) and Uthek the Wise
(5397) come from outside the ticket and are not used here. The real starter is
probably an item or a gameobject (gameobject_queststarter, or an item's
startquest) -- one line for a reader, not a fixture claim.

Proof of the faction gate (read-only SQL on the dev realm):
  SELECT RequiredFactionId1, RequiredFactionValue1 FROM acore_world.quest_template WHERE ID=1368
  -> RequiredFactionId1=92, RequiredFactionValue1=3000
  SELECT RequiredMinRepFaction, RequiredMinRepValue, RequiredMaxRepFaction, RequiredMaxRepValue, SpecialFlags
    FROM acore_world.quest_template_addon WHERE ID=1368
  -> all zeros (no additional gate)
"""

import unittest

import classhunt
import classquest
import questers
from test_questers import ORC, PRIEST, giver, mirra, quest, world

GELKIS_ALLIANCE = 1368
DESOLACE = 405

# Synthetic ids: creature_queststarter/creature_questender have no row for 1368.
GIVER_ENTRY = 136801
ENDER_ENTRY = 136802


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
        p = questers.plan(cat, member, clock, minute * 60.0, last_quest=GELKIS_ALLIANCE)
        found += [b.reason for b in p.broken if b.quest == GELKIS_ALLIANCE]
        move = p.move or move
    return found, move


class WhyTheQuesterGivesUpOnGelkisAlliance(unittest.TestCase):
    def test_the_world_rows_give_it_no_hunt_item_or_object_objective(self):
        world_quest = gelkis_alliance_world().quest(GELKIS_ALLIANCE)
        self.assertEqual((world_quest.kills, world_quest.items), ((), ()))
        self.assertFalse(world_quest.objects)
        self.assertEqual(0, classhunt.wanted(world_quest))

    def test_it_is_not_broken_before_two_hours_of_play(self):
        found, _move = play(gelkis_alliance_world(), holder(), 115)
        self.assertEqual([], found)

    def test_two_hours_of_play_names_no_objectives_not_a_stall(self):
        found, move = play(gelkis_alliance_world(), holder(), 120)
        self.assertEqual([questers.NO_OBJECTIVES], found)
        self.assertNotIn(questers.STALLED, found)
        self.assertEqual((move.kind, move.quest), (classquest.ABANDON, GELKIS_ALLIANCE))


if __name__ == "__main__":
    unittest.main()
