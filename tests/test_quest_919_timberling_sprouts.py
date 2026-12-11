"""Quest 919 Timberling Sprouts: a quester can finish it from the world rows.

The ticket's world rows (read 2026-12-09 from acore_world): QuestLevel 7,
MinLevel 4, Teldrassil (QuestSortID 141); required item 5169 (Timberling
Sprout) x12. No creature drops 5169, so the only source is gameobject loot:
chest entry 4608 (gameobject type 3, Data1 = loot entry 2712), whose loot
row gives 5169 at 100%. Chest 4608 has 33 spawns on map 1 with no pool or
spawn-group row gating them. The ledger's two stored "broken" rows date from
October and November, before the chest read existed (2026-11-15).

Levels and the giver/ender are fixture-only: the ticket lists no giver or
ender row.
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest, spawn  # noqa: F401
from test_questers_chests import chest_spawn

TIMBERLING = 919
TELDRASSIL = 141
SPROUT = 5169
CHEST = 4608
LOOT = 2712
WANTED = 12
GIVER = 9919
NIGHT_ELF, PRIEST = 4, 5

# (guid, x, y) of the 33 spawns of chest 4608 on map 1, read from acore_world.gameobject.
CHEST_SPAWNS = [
    (49467, 9438.71, 756.401),
    (49468, 9494.46, 676.276),
    (49469, 9424.74, 721.665),
    (49470, 9386.93, 1264.87),
    (49471, 9359.21, 827.195),
    (49472, 9508.07, 649.094),
    (49473, 9347.0, 1196.95),
    (49474, 9493.85, 1119.84),
    (49475, 9408.91, 1123.34),
    (49476, 9464.73, 756.767),
    (49477, 9457.63, 699.055),
    (49478, 9492.57, 1079.29),
    (49479, 9440.77, 1089.94),
    (49480, 9366.38, 1270.76),
    (49481, 9477.68, 778.675),
    (49482, 9458.01, 1010.13),
    (49483, 9591.29, 1007.3),
    (49484, 9354.87, 1130.44),
    (49485, 9483.56, 1141.8),
    (49486, 9383.43, 753.562),
    (49487, 9446.56, 1067.29),
    (49488, 9427.97, 1221.07),
    (49489, 9319.93, 1150.49),
    (49490, 9668.24, 765.36),
    (49491, 9594.89, 701.125),
    (49492, 9375.99, 786.278),
    (49493, 9323.76, 1241.87),
    (49494, 9607.18, 895.855),
    (49495, 9561.51, 970.763),
    (49496, 9614.88, 864.638),
    (49497, 9644.13, 891.584),
    (49498, 9643.76, 856.489),
    (49499, 9638.86, 736.849),
]


def sprout_world():
    row = quest(TIMBERLING, TELDRASSIL, 7, min_level=4, title="Timberling Sprouts")
    row.update(npc_count1=0, item1=SPROUT, item_count1=WANTED)
    return questers.catalogue(
        [row],
        [
            giver(
                TIMBERLING,
                "start",
                GIVER,
                GIVER,
                9400.0,
                750.0,
                map_id=1,
                name="fixture giver",
            ),
            giver(
                TIMBERLING,
                "end",
                GIVER,
                GIVER,
                9400.0,
                750.0,
                map_id=1,
                name="fixture giver",
            ),
        ],
        [],
        [],
        [{"quest": TIMBERLING, "kind": "creature", "entry": GIVER}],
        [{"quest": TIMBERLING, "kind": "creature", "entry": GIVER}],
        chest_rows=[{"item": SPROUT, "entry": CHEST}],
        object_rows=[
            chest_spawn(guid, CHEST, x, y, map_id=1) for guid, x, y in CHEST_SPAWNS
        ],
    )


def holder(sprouts=0, **kw):
    base = dict(
        name="Tharn",
        level=7,
        race=NIGHT_ELF,
        class_id=PRIEST,
        zone_id=TELDRASSIL,
        map_id=1,
        x=9400.0,
        y=750.0,
        quest_log={TIMBERLING: questers.STATUS_INCOMPLETE},
        quest_progress={TIMBERLING: sprouts},
        quest_item_objectives={TIMBERLING: {SPROUT: sprouts}},
    )
    base.update(kw)
    return mirra(**base)


class TheChestsAreTheSource(unittest.TestCase):
    def test_the_catalogue_reads_chest_4608_as_the_use_for_the_sprouts(self):
        q = sprout_world().quest(TIMBERLING)
        (use,) = q.uses
        self.assertEqual(
            (use.verb, use.item, use.count, use.targets),
            (classquest.USE_OBJECT, SPROUT, WANTED, (CHEST,)),
        )
        self.assertEqual(len(use.spots), len(CHEST_SPAWNS))

    def test_no_creature_is_a_dropper_of_the_sprouts(self):
        q = sprout_world().quest(TIMBERLING)
        self.assertEqual(q.fields, ())


class TheQuesterWorksTheChests(unittest.TestCase):
    def test_a_fresh_quester_in_reach_takes_the_quest(self):
        cat = sprout_world()
        fresh = holder(quest_log={})
        self.assertIn(TIMBERLING, questers.in_reach(cat, fresh, TELDRASSIL))

    def test_short_of_twelve_it_opens_a_chest(self):
        p = questers.plan(sprout_world(), holder(sprouts=3), questers.Clock(), 0.0)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.USE, TIMBERLING))
        self.assertIn(p.move.spot.guid, {guid for guid, _x, _y in CHEST_SPAWNS})

    def test_a_quest_nobody_moves_on_stalls_as_stalled_not_unsourced(self):
        cat = sprout_world()
        member = holder()
        clock = questers.Clock()
        p = questers.plan(cat, member, clock, 0.0, last_quest=TIMBERLING)
        for i in range(1, 14):
            p = questers.plan(cat, member, clock, 600.0 * i, last_quest=TIMBERLING)
        self.assertEqual([b.quest for b in p.broken], [TIMBERLING])
        self.assertEqual(p.broken[0].reason, questers.STALLED)


if __name__ == "__main__":
    unittest.main()
