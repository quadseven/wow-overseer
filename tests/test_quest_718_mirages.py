"""Mirages (quest 718, Badlands, level 38): the Supply Crate it requires comes
from a chest that has no spawns in the world.

The world rows name gameobject loot entry 2867 for item 4629 (Supply Crate).
The chest (gameobject 2867) is not spawned, so no quester can open it.
The ledger records a specific reason explaining this, not a generic stall."""

import unittest

import classquest
import questers
from test_questers import ended, giver, mirra, quest, spawn

BADLANDS = 3
MIRAGES = 718
SUPPLY_CRATE = 4629
SUPPLY_CHEST = 2867
# Fixture-only entry: the ticket does not include the giver rows.
GIVER = 9002


def mirages_world(spawn_chest=False):
    row = quest(
        MIRAGES,
        BADLANDS,
        38,
        min_level=35,
        title="Mirages",
    )
    row.update(
        item1=SUPPLY_CRATE,
        item_count1=1,
    )
    giver_rows = [
        giver(MIRAGES, "start", 9901, GIVER, 0, 0),
        giver(MIRAGES, "end", 9901, GIVER, 0, 0),
    ]
    # The chest loot template exists but the chest has no spawns.
    chest_rows = [{"item": SUPPLY_CRATE, "entry": SUPPLY_CHEST}]
    object_rows = [spawn(9990, SUPPLY_CHEST, 250.0, 0.0)] if spawn_chest else []
    return questers.catalogue(
        [row],
        giver_rows,
        [],  # no creature spawns
        [],  # no creature loot
        [{"quest": MIRAGES, "kind": "creature", "entry": GIVER}],
        [ended(MIRAGES, GIVER)],
        chest_rows=chest_rows,
        object_rows=object_rows,
    )


def holder(**kw):
    base = dict(
        level=38,
        zone_id=BADLANDS,
        quest_log={MIRAGES: questers.STATUS_INCOMPLETE},
        quest_progress={MIRAGES: 0},
        quest_item_objectives={MIRAGES: {SUPPLY_CRATE: 0}},
    )
    base.update(kw)
    return mirra(**base)


def fresh_member(**kw):
    base = dict(level=38, zone_id=BADLANDS)
    base.update(kw)
    return mirra(**base)


class MiragesQuestHasNoSpawnedChest(unittest.TestCase):
    def test_mirages_with_no_chest_spawn_has_specific_reason(self):
        cat = mirages_world(spawn_chest=False)
        member = holder()
        clock = questers.Clock()
        plan = questers.plan(cat, member, clock, 0.0, last_quest=MIRAGES)

        for minute in range(1, 13):
            plan = questers.plan(cat, member, clock, 600.0 * minute, last_quest=MIRAGES)

        self.assertEqual([b.quest for b in plan.broken], [MIRAGES])
        self.assertNotEqual(plan.broken[0].reason, questers.STALLED_UNSOURCED)
        self.assertIn("Supply Crate", plan.broken[0].reason)
        self.assertIn("2867", plan.broken[0].reason)
        self.assertIn("no spawn", plan.broken[0].reason.lower())

    def test_mirages_with_spawned_chest_can_be_completed(self):
        cat = mirages_world(spawn_chest=True)
        member = fresh_member()
        take = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual((take.move.kind, take.move.quest), (classquest.TAKE, MIRAGES))

        holder_member = holder()
        use = questers.plan(cat, holder_member, questers.Clock(), 0.0)
        self.assertEqual((use.move.kind, use.move.quest), (classquest.USE, MIRAGES))
        self.assertEqual(use.move.spot.guid, 9990)
        step = questers.step_for(holder_member, use.move, 0, cat.quest(MIRAGES))
        self.assertEqual(step.rows[0].command, "use-gameobject %d" % SUPPLY_CHEST)

        completed = holder(
            quest_progress={MIRAGES: 1},
            quest_item_objectives={MIRAGES: {SUPPLY_CRATE: 1}},
        )
        hand_in = questers.plan(cat, completed, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest), (classquest.TURN_IN, MIRAGES)
        )


if __name__ == "__main__":
    unittest.main()
