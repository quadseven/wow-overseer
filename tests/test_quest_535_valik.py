"""Quest 535 Valik: a quester hunts the Drunken Footpads beside Valik.

The world rows (read 2026-12-06): QuestLevel 34, MinLevel 29, open to every
race (AllowableRaces 0), given and ended by Valik (creature 2333) at about
(202, -817) on map 0. It asks for 1 Southshore Stout (item 3703), which
Drunken Footpad (creature 2440, level 32) drops at 99.4%. The Footpad has two
spawns, at about (198, -877) and (245, -859), within 60 yards of Valik. Two
vendors also sell the stout (Innkeeper Shay 2388, Barkeep Kelly 20377), but
the drop alone sources it.

So the quest is open, the planner hunts a Footpad, and it hands the quest in
once the stout is carried. Two idle hours give the plain STALLED reason, not
STALLED_UNSOURCED. The realm agrees that the quest can be finished: three
characters have it rewarded (read 2026-12-06). The one `broken` ledger row
(Grakk, 2026-11-13) carries the plain two-hour stall, and the five other
holders abandoned it.

Spawn positions and levels follow the world rows; the giver's guid is
fixture-only.
"""

import unittest

import classquest
import questers
from test_questers import ORC, PRIEST, giver, mirra, quest, spawn, world

VALIK = 535
ALTERAC = 36
STOUT, WANTED = 3703, 1
FOOTPAD, FOOTPAD_SPAWNS = 2440, 2
VALIK_NPC = 2333


def valik_world():
    row = quest(VALIK, ALTERAC, 34, min_level=29, title="Valik")
    row.update(npc_count1=0, item1=STOUT, item_count1=WANTED)
    spawns = [
        spawn(24400, FOOTPAD, 198.0, -877.0, level=32, name="Drunken Footpad"),
        spawn(24401, FOOTPAD, 245.0, -859.0, level=32, name="Drunken Footpad"),
    ]
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(VALIK, "start", 9535, VALIK_NPC, 202.0, -817.0, name="Valik"),
            giver(VALIK, "end", 9535, VALIK_NPC, 202.0, -817.0, name="Valik"),
        ],
        extra_spawns=spawns,
        extra_loot=[{"item": STOUT, "entry": FOOTPAD}],
    )


def holder(stout=0, status=questers.STATUS_INCOMPLETE, **kw):
    base = dict(
        name="Grakk",
        level=34,
        race=ORC,
        class_id=PRIEST,
        zone_id=ALTERAC,
        quest_log={VALIK: status},
        quest_progress={VALIK: stout},
        quest_item_objectives={VALIK: {STOUT: stout}},
    )
    base.update(kw)
    return mirra(**base)


class AQuesterCanFinishValik(unittest.TestCase):
    def test_the_stout_is_sourced_by_the_footpads_spawns(self):
        row = valik_world().quest(VALIK)
        self.assertEqual(sum(s.entry == FOOTPAD for s in row.fields), FOOTPAD_SPAWNS)

    def test_the_quest_is_open_to_a_fresh_quester(self):
        fresh = holder(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertTrue(questers.open_to(valik_world(), fresh, VALIK))

    def test_without_the_stout_it_hunts_a_footpad(self):
        move = questers.plan(valik_world(), holder(), questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest, move.spot.entry),
            (classquest.HUNT, VALIK, FOOTPAD),
        )

    def test_with_the_stout_it_hands_in(self):
        done = holder(stout=WANTED, status=questers.STATUS_COMPLETE)
        move = questers.plan(valik_world(), done, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, VALIK))

    def test_two_idle_hours_give_the_sourced_stall_not_unsourced(self):
        cat = valik_world()
        reason = questers._broken_reason(
            cat.quest(VALIK),
            cat.facts[VALIK],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)


if __name__ == "__main__":
    unittest.main()
