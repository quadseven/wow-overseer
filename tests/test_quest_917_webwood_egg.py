"""Quest 917 (Webwood Egg) is worked through its chest, not stalled as unsourced.

The Webwood Egg is looted from a chest (gameobject template 4406, whose loot
entry holds item 5167) and no creature drops it. A stall stored for this quest
read the item as having no source and no vendor, which was true before the
questers read chests. The world rows here are the realm's shapes, with
fixture guids: the quest template, its giver and ender (creature 2082), the
chest template and six chest spawns on map 1 in the zone the giver stands in.
The quester pass must open a chest for the egg, and a quester that never moves
must stall with the plain stall reason, not the vendor-only reason."""

import unittest

import classquest
import questers
from test_questers import ended, giver, mirra, quest

QUEST, EGG, CHEST, GIVER = 917, 5167, 4406, 2082
TELDRASSIL, MAP = 141, 1
NIGHT_ELF, DRUID = 4, 11
# Fixture guids for the six chest spawns (the realm's guids are not used here).
CHEST_SPAWNS = (
    (9171, 10932.4, 911.63, 1337.94),
    (9172, 10929.4, 923.083, 1339.99),
    (9173, 10932.1, 917.925, 1339.32),
    (9174, 10933.3, 922.297, 1340.05),
    (9175, 10933.3, 929.184, 1340.81),
    (9176, 10931.6, 926.534, 1340.53),
)


def chest(guid, x, y, z):
    return {
        "guid": guid,
        "entry": CHEST,
        "map_id": MAP,
        "x": x,
        "y": y,
        "name": "Webwood Eggs",
        "rank": 0,
        "level": 0,
        "z": z,
    }


def egg_world():
    webwood = quest(QUEST, TELDRASSIL, 5, min_level=1, title="Webwood Egg")
    webwood.update(item1=EGG, item_count1=1)
    return questers.catalogue(
        [webwood],
        [
            giver(
                QUEST, "start", 9181, GIVER, 10417.7, 871.194, MAP, "Shadowglen giver"
            ),
            giver(QUEST, "end", 9181, GIVER, 10417.7, 871.194, MAP, "Shadowglen giver"),
        ],
        [],
        [],
        [ended(QUEST, GIVER)],
        [ended(QUEST, GIVER)],
        chest_rows=[{"item": EGG, "entry": CHEST}],
        object_rows=[chest(*spawn) for spawn in CHEST_SPAWNS],
    )


def egg_holder(x=10417.0, y=871.0):
    return mirra(
        name="Quester",
        level=23,
        race=NIGHT_ELF,
        class_id=DRUID,
        map_id=MAP,
        x=x,
        y=y,
        zone_id=TELDRASSIL,
        quest_log={QUEST: questers.STATUS_INCOMPLETE},
        quest_progress={QUEST: 0},
        quest_item_objectives={QUEST: {EGG: 0}},
    )


class TheEggIsAChestItem(unittest.TestCase):
    def test_the_chest_is_the_only_use_of_the_egg(self):
        webwood = egg_world().quest(QUEST)
        (use,) = webwood.uses
        self.assertEqual(
            (use.verb, use.item, use.targets),
            (classquest.USE_OBJECT, EGG, (CHEST,)),
        )
        self.assertEqual(
            sorted(s.guid for s in use.spots), [g for g, *_ in CHEST_SPAWNS]
        )
        self.assertTrue(questers._chested(webwood))

    def test_no_item_of_the_quest_is_unsourced(self):
        self.assertEqual(classquest.unsourced_items(egg_world().quest(QUEST)), ())


class ANightElfWorksTheChest(unittest.TestCase):
    def test_a_quester_beside_the_chest_is_not_unhuntable(self):
        cat = egg_world()
        self.assertFalse(questers._unhuntable(cat, egg_holder(10930.0, 920.0), QUEST))

    def test_its_first_move_is_a_use_at_a_chest_spawn(self):
        cat = egg_world()
        plan = questers.plan(cat, egg_holder(), questers.Clock(), 0.0, last_quest=QUEST)
        self.assertEqual(plan.broken, ())
        self.assertEqual((plan.move.kind, plan.move.quest), ("use", QUEST))
        self.assertEqual(plan.move.spot.entry, CHEST)

    def test_a_quester_that_never_moves_stalls_with_the_plain_stall(self):
        cat = egg_world()
        member = egg_holder()
        clock = questers.Clock()
        plan = questers.plan(cat, member, clock, 0.0, last_quest=QUEST)
        self.assertEqual(plan.broken, ())
        for minute in range(1, 14):
            plan = questers.plan(cat, member, clock, 600.0 * minute, last_quest=QUEST)
        self.assertEqual([b.quest for b in plan.broken], [QUEST])
        self.assertEqual(plan.broken[0].reason, questers.STALLED)


if __name__ == "__main__":
    unittest.main()
