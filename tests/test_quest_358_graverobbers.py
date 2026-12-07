"""Quest 358 Graverobbers: a quester can plan every objective from the world rows.

The ticket's world rows (#3069): QuestLevel 8, MinLevel 4, Tirisfal Glades;
required item 2834 (Embalming Ichor) x8, dropped by creature entries 1674,
1675 and 1941; required kills of 1941 (Rot Hide Graverobber) x8 with 25
spawns and 1675 (Rot Hide Mongrel) x5 with 19 spawns, all on the quest's map.

So every objective has a spawned source: the quest is open, the planner hunts
an entry still short, moves on to the other kill once one is met, and hands
the quest in when all three counters are full. Two idle hours give the plain
STALLED reason, not STALLED_UNSOURCED: nothing in these rows says no one can
finish it. The realm agrees: 578 characters have the quest in
character_queststatus_rewarded (read 2026-12-05).

Spawn positions, levels and the giver/ender are fixture-only: the ticket lists
no giver, ender or spawn rows. Entry 1674 has no spawn count in the ticket,
so it is given none here; the item is still sourced by 1675 and 1941.
"""

import unittest

import classquest
import questers
from test_questers import HUMAN, PRIEST, giver, mirra, quest, spawn, world

GRAVEROBBERS = 358
TIRISFAL = 85
ICHOR = 2834
GRAVEROBBER = 1941
MONGREL = 1675
ICHOR_DROPPERS = (1674, MONGREL, GRAVEROBBER)
ICHOR_WANTED = 8
GRAVEROBBERS_WANTED = 8
MONGRELS_WANTED = 5
GRAVEROBBER_SPAWNS = 25
MONGREL_SPAWNS = 19


def graverobbers_world():
    row = quest(GRAVEROBBERS, TIRISFAL, 8, min_level=4, title="Graverobbers")
    row.update(
        npc1=GRAVEROBBER,
        npc_count1=GRAVEROBBERS_WANTED,
        npc2=MONGREL,
        npc_count2=MONGRELS_WANTED,
        item1=ICHOR,
        item_count1=ICHOR_WANTED,
    )
    spawns = [
        spawn(
            7000 + i, GRAVEROBBER, 100.0 + i, 0.0, level=7, name="Rot Hide Graverobber"
        )
        for i in range(GRAVEROBBER_SPAWNS)
    ]
    spawns.extend(
        spawn(7100 + i, MONGREL, 300.0 + i, 0.0, level=7, name="Rot Hide Mongrel")
        for i in range(MONGREL_SPAWNS)
    )
    loot = [{"item": ICHOR, "entry": entry} for entry in ICHOR_DROPPERS]
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(GRAVEROBBERS, "start", 9358, 9358, 0, 0, name="fixture giver"),
            giver(GRAVEROBBERS, "end", 9358, 9358, 0, 0, name="fixture giver"),
        ],
        extra_spawns=spawns,
        extra_loot=loot,
    )


def holder(robbers=0, mongrels=0, ichor=0, status=questers.STATUS_INCOMPLETE):
    return mirra(
        name="Gorvash",
        level=8,
        race=HUMAN,
        class_id=PRIEST,
        zone_id=TIRISFAL,
        quest_log={GRAVEROBBERS: status},
        quest_progress={GRAVEROBBERS: robbers + mongrels + ichor},
        quest_objectives={GRAVEROBBERS: {GRAVEROBBER: robbers, MONGREL: mongrels}},
        quest_item_objectives={GRAVEROBBERS: {ICHOR: ichor}},
    )


class CanFinishGraverobbers(unittest.TestCase):
    def test_the_world_rows_give_every_objective_a_source(self):
        cat = graverobbers_world()
        row = cat.quest(GRAVEROBBERS)
        self.assertEqual(
            dict(row.kills),
            {GRAVEROBBER: GRAVEROBBERS_WANTED, MONGREL: MONGRELS_WANTED},
        )
        self.assertEqual(
            sum(s.entry == GRAVEROBBER for s in row.fields), GRAVEROBBER_SPAWNS
        )
        self.assertEqual(sum(s.entry == MONGREL for s in row.fields), MONGREL_SPAWNS)

    def test_the_quest_is_open_to_a_fresh_quester(self):
        cat = graverobbers_world()
        fresh = questers.Member(**{**holder().__dict__, "quest_log": {}})
        self.assertTrue(questers.open_to(cat, fresh, GRAVEROBBERS))

    def test_it_hunts_an_objective_still_short(self):
        cat = graverobbers_world()
        move = questers.plan(cat, holder(), questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, GRAVEROBBERS))
        self.assertIn(move.spot.entry, (GRAVEROBBER, MONGREL))

    def test_the_short_entries_follow_each_counter(self):
        row = graverobbers_world().quest(GRAVEROBBERS)
        # 1674 has no spawn in the fixture, so only spawned droppers source
        # the ichor; both of those are kill objectives too.
        self.assertEqual(
            questers._short_entries(holder(), GRAVEROBBERS, row),
            {GRAVEROBBER, MONGREL},
        )
        # Graverobbers and ichor met: only the mongrels are left.
        met = holder(robbers=GRAVEROBBERS_WANTED, ichor=ICHOR_WANTED)
        self.assertEqual(questers._short_entries(met, GRAVEROBBERS, row), {MONGREL})

    def test_with_the_graverobbers_done_it_hunts_the_mongrels(self):
        cat = graverobbers_world()
        member = holder(robbers=GRAVEROBBERS_WANTED, ichor=ICHOR_WANTED)
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest, move.spot.entry),
            (classquest.HUNT, GRAVEROBBERS, MONGREL),
        )

    def test_it_hands_in_when_every_counter_is_full(self):
        cat = graverobbers_world()
        member = holder(
            robbers=GRAVEROBBERS_WANTED,
            mongrels=MONGRELS_WANTED,
            ichor=ICHOR_WANTED,
            status=questers.STATUS_COMPLETE,
        )
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, GRAVEROBBERS))

    def test_two_idle_hours_give_the_sourced_stall_not_unsourced(self):
        cat = graverobbers_world()
        reason = questers._broken_reason(
            cat.quest(GRAVEROBBERS),
            cat.facts[GRAVEROBBERS],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        self.assertNotEqual(reason, questers.STALLED_UNSOURCED)


if __name__ == "__main__":
    unittest.main()
