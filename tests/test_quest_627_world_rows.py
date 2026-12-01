"""Quest 627 (#3470): a quester can finish it, from the world's own rows.

The ledger row is a stall ("its objectives did not move for 2 hours of play, no
huntable source supplies what it asks for"). Read-only against the realm, the
quest asks for item 4278 x4 and no creature drops it: the only source is the
loot of a gameobject (loot entry 2653), a chest-type deposit. The quester's
catalogue read takes chest rows (CHEST_SQL) and their spawns (OBJECT_SPAWNS_SQL)
beside the creature rows, so the item has a source: the planner walks to the
deposit and uses it. This fixture carries those rows with one pack of deposit
spawns; the giver, ender, spawn guid and coordinates are fixture-only. No cause
is keyed on a quest id: the lane cannot read the live world (#1953).
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest

STRANGLETHORN = 33
QID, ORE, DEPOSIT = 627, 4278, 2653
OTHERS = frozenset({1, 2, 3, 4, 5, 6, 7, 20, 21, 30, 31})


def deposit(guid, x):
    return {
        "guid": guid,
        "entry": DEPOSIT,
        "map_id": 0,
        "x": x,
        "y": 0.0,
        "name": "Lesser Bloodstone Deposit",
        "rank": 0,
        "level": 0,
        "z": 0.0,
    }


def ore_world(chests=True):
    row = quest(QID, STRANGLETHORN, 37, min_level=32, title="Ore Errand")
    row.update(item1=ORE, item_count1=4)
    gives = [
        giver(QID, "start", 91970 + QID, 92480 + QID, 0, 0),
        giver(QID, "end", 91970 + QID, 92480 + QID, 0, 0),
    ]
    return questers.catalogue(
        [row],
        gives,
        [],
        [],
        [{"quest": QID, "kind": "creature", "entry": 92480 + QID}],
        [{"quest": QID, "kind": "creature", "entry": 92480 + QID}],
        chest_rows=[{"item": ORE, "entry": DEPOSIT}] if chests else (),
        object_rows=[deposit(9001, 100.0), deposit(9002, 140.0)] if chests else (),
    )


def holder(status):
    return mirra(
        level=37,
        zone_id=STRANGLETHORN,
        quests_done=OTHERS,
        quest_log={QID: status},
    )


class ACasualQuesterCanFinishIt(unittest.TestCase):
    def test_the_ore_has_a_source_in_a_deposit(self):
        quest_ = ore_world().quest(QID)
        self.assertEqual(classquest.unsourced_items(quest_), ())
        self.assertEqual([u.targets for u in quest_.uses], [(DEPOSIT,)])
        self.assertEqual(quest_.uses[0].count, 4)

    def test_a_quester_is_offered_it(self):
        cat = ore_world()
        member = mirra(level=37, zone_id=STRANGLETHORN)
        self.assertTrue(questers.open_to(cat, member, QID))

    def test_a_quester_holding_it_uses_the_deposit(self):
        cat = ore_world()
        move = questers.plan(
            cat, holder(questers.STATUS_INCOMPLETE), questers.Clock(), 0.0
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.USE, QID))
        self.assertIn(move.spot.entry, {DEPOSIT})

    def test_a_quester_with_it_complete_hands_it_in(self):
        cat = ore_world()
        move = questers.plan(
            cat, holder(questers.STATUS_COMPLETE), questers.Clock(), 0.0
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, QID))

    def test_without_the_chest_rows_the_ore_has_no_source(self):
        quest_ = ore_world(chests=False).quest(QID)
        self.assertEqual(classquest.unsourced_items(quest_), ((ORE, 4),))


if __name__ == "__main__":
    unittest.main()
