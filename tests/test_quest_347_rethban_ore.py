"""Quest 347 Rethban Ore: the planner hunts the Drudgers, not the ore veins.

The world rows (read 2026-12-05): QuestLevel 24, MinLevel 20, an Alliance
quest (AllowableRaces 1101) given by Foreman Oslow (341) and ended by Brother
Paxton (951), after quest 345. It asks for 5 Rethban Ore (item 2798), which
Redridge Drudgers (creature 580, levels 20 to 21, 14 spawns, all in Rethban
Caverns) drop at 33.8%, and which the Tin and Copper Veins (gameobjects 2054
and 2055) also hold. A vein needs the Mining skill, which a quester may not
have.

So the item is sourced by a creature: the quest is open to a quester who has
done 345, the planner hunts the Drudgers, it never plans a vein use (a chest
use is only for an item no creature drops), and it hands the quest in once
five ore are carried. Two idle hours give the plain STALLED reason, not
STALLED_UNSOURCED. The four `broken` ledger rows (Fizzik, Pindle, Durga,
Bromli, 2026-10-30 to 11-06) carry that plain reason, and each of them has
quest 345 rewarded, so the rows do not show a source fault.

Spawn positions and the vein spawns are fixture-only; the giver and ender
entries, the drop, the item, the count and the spawn count are the world's.
"""

import unittest

import classquest
import questers
from test_questers import DWARF, PRIEST, ended, giver, mirra, quest, spawn, world

RETHBAN_ORE, BEFORE = 347, 345
ZONE = 1519
ORE, WANTED = 2798, 5
DRUDGER, DRUDGER_SPAWNS = 580, 14
OSLOW, PAXTON = 341, 951
# Tin Vein and Copper Vein, and the gameobject loot entries the ticket names.
VEINS = {2054: 1736, 2055: 1735}
ALLIANCE = 1101


def ore_rows():
    before = quest(BEFORE, ZONE, 22, min_level=18, races=ALLIANCE, title="Before")
    ore = quest(
        RETHBAN_ORE,
        ZONE,
        24,
        min_level=20,
        races=ALLIANCE,
        prev=BEFORE,
        title="Rethban Ore",
    )
    ore.update(npc_count1=0, item1=ORE, item_count1=WANTED)
    givers = [
        giver(BEFORE, "start", 9345, OSLOW, 0, 0, name="Foreman Oslow"),
        giver(BEFORE, "end", 9345, OSLOW, 0, 0, name="Foreman Oslow"),
        giver(RETHBAN_ORE, "start", 9341, OSLOW, 0, 0, name="Foreman Oslow"),
        giver(RETHBAN_ORE, "end", 9951, PAXTON, 20, 0, name="Brother Paxton"),
    ]
    spawns = [
        spawn(5800 + i, DRUDGER, 500.0 + i, 0.0, level=20, name="Redridge Drudger")
        for i in range(DRUDGER_SPAWNS)
    ]
    loot = [{"item": ORE, "entry": DRUDGER}]
    return [before, ore], givers, spawns, loot


def ore_world():
    quests, givers, spawns, loot = ore_rows()
    return world(
        extra_quests=quests,
        extra_givers=givers,
        extra_spawns=spawns,
        extra_loot=loot,
    )


def holder(ore=0, status=questers.STATUS_INCOMPLETE, **kw):
    base = dict(
        name="Bromli",
        level=24,
        race=DWARF,
        class_id=PRIEST,
        zone_id=ZONE,
        quests_done=frozenset({BEFORE}),
        quest_log={RETHBAN_ORE: status},
        quest_progress={RETHBAN_ORE: ore},
        quest_item_objectives={RETHBAN_ORE: {ORE: ore}},
    )
    base.update(kw)
    return mirra(**base)


class ThePlannerHuntsTheDrudgers(unittest.TestCase):
    def test_the_ore_is_sourced_by_the_drudgers_spawns(self):
        row = ore_world().quest(RETHBAN_ORE)
        self.assertEqual(sum(s.entry == DRUDGER for s in row.fields), DRUDGER_SPAWNS)

    def test_the_quest_is_open_once_the_quest_before_is_done(self):
        cat = ore_world()
        fresh = holder(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertTrue(questers.open_to(cat, fresh, RETHBAN_ORE))
        early = holder(
            quests_done=frozenset(),
            quest_log={},
            quest_progress={},
            quest_item_objectives={},
        )
        self.assertFalse(questers.open_to(cat, early, RETHBAN_ORE))

    def test_short_of_ore_it_hunts_a_drudger(self):
        move = questers.plan(ore_world(), holder(ore=2), questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest, move.spot.entry),
            (classquest.HUNT, RETHBAN_ORE, DRUDGER),
        )

    def test_with_five_ore_it_hands_in(self):
        done = holder(ore=WANTED, status=questers.STATUS_COMPLETE)
        move = questers.plan(ore_world(), done, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, RETHBAN_ORE))

    def test_two_idle_hours_give_the_sourced_stall_not_unsourced(self):
        cat = ore_world()
        reason = questers._broken_reason(
            cat.quest(RETHBAN_ORE),
            cat.facts[RETHBAN_ORE],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)


class TheVeinsAreNeverPlanned(unittest.TestCase):
    """A vein needs Mining; a chest use is only for an item no creature drops."""

    def catalogue(self):
        quests, givers, spawns, loot = ore_rows()
        starts = [ended(q, OSLOW) for q in (BEFORE, RETHBAN_ORE)]
        enders = [ended(BEFORE, OSLOW), ended(RETHBAN_ORE, PAXTON)]
        veins = [
            {
                "guid": entry * 10,
                "entry": entry,
                "map_id": 0,
                "x": 700.0 + entry - 2054,
                "y": 0.0,
                "z": 0.0,
                "name": "Vein %d" % entry,
                "rank": 0,
                "level": 0,
            }
            for entry in VEINS
        ]
        return questers.catalogue(
            quests,
            givers,
            spawns,
            loot,
            starts,
            enders,
            chest_rows=[{"item": ORE, "entry": entry} for entry in VEINS],
            object_rows=veins,
        )

    def test_a_dropped_item_carries_no_vein_use(self):
        uses = self.catalogue().quest(RETHBAN_ORE).uses
        self.assertFalse(
            [u for u in uses if u.verb == classquest.USE_OBJECT],
            "a vein use was planned for an item the Drudgers drop",
        )

    def test_with_the_veins_spawned_it_still_hunts_a_drudger(self):
        cat = self.catalogue()
        move = questers.plan(cat, holder(ore=1), questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest, move.spot.entry),
            (classquest.HUNT, RETHBAN_ORE, DRUDGER),
        )


if __name__ == "__main__":
    unittest.main()
