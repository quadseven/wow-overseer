"""Quest 297 Gathering Idols: a quester can finish it from the world rows.

The ticket's world rows (#2555): QuestLevel 18, MinLevel 13, Loch Modan;
required item 2636 (Carved Stone Idol) x8. No chest holds it; it drops from
creature entries 1165 (Stonesplinter Geomancer, 38%), 1167 (Stonesplinter
Digger, 38%) and 1393 (Berserk Trogg, 100%), with 11, 15 and 5 spawns on map
0 (read 2026-12-06).

So the quest has a spawned source: a quester takes it, hunts a dropper while
short, hands it in with eight idols, and two idle hours give the plain STALLED
reason, not STALLED_UNSOURCED. The stored "objectives did not move" rows are
from October and November; the newest two are abandons.

Levels, positions and the giver/ender are fixture-only: the ticket lists no
giver, ender or spawn rows.
"""

import unittest

import classquest
import questers
from test_questers import HUMAN, PRIEST, giver, mirra, quest, spawn, world

GATHERING_IDOLS = 297
LOCH_MODAN = 38
IDOL = 2636
WANTED = 8
DROPPERS = {1165: 11, 1167: 15, 1393: 5}


def idols_world():
    row = quest(GATHERING_IDOLS, LOCH_MODAN, 18, min_level=13, title="Gathering Idols")
    row.update(npc_count1=0, item1=IDOL, item_count1=WANTED)
    spawns = [
        spawn(29700 + 100 * k + i, entry, 100.0 + 10.0 * i, 50.0 * k, level=18)
        for k, (entry, count) in enumerate(DROPPERS.items())
        for i in range(count)
    ]
    loot = [{"item": IDOL, "entry": entry} for entry in DROPPERS]
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(GATHERING_IDOLS, "start", 9297, 9297, 0, 0, name="fixture giver"),
            giver(GATHERING_IDOLS, "end", 9297, 9297, 0, 0, name="fixture giver"),
        ],
        extra_spawns=spawns,
        extra_loot=loot,
    )


def holder(idols=0, status=questers.STATUS_INCOMPLETE):
    return mirra(
        name="Kellan",
        level=18,
        race=HUMAN,
        class_id=PRIEST,
        zone_id=LOCH_MODAN,
        quest_log={GATHERING_IDOLS: status},
        quest_progress={GATHERING_IDOLS: idols},
        quest_item_objectives={GATHERING_IDOLS: {IDOL: idols}},
    )


class CanFinishGatheringIdols(unittest.TestCase):
    def test_every_dropper_is_a_spawned_source(self):
        row = idols_world().quest(GATHERING_IDOLS)
        for entry, count in DROPPERS.items():
            with self.subTest(entry=entry):
                self.assertEqual(sum(s.entry == entry for s in row.fields), count)

    def test_the_quest_is_open_to_a_fresh_quester(self):
        fresh = questers.Member(**{**holder().__dict__, "quest_log": {}})
        self.assertTrue(questers.open_to(idols_world(), fresh, GATHERING_IDOLS))

    def test_short_of_eight_it_hunts_a_dropper(self):
        move = questers.plan(idols_world(), holder(idols=3), questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, GATHERING_IDOLS))
        self.assertIn(move.spot.entry, DROPPERS)

    def test_with_eight_it_hands_it_in(self):
        done = holder(idols=WANTED, status=questers.STATUS_COMPLETE)
        move = questers.plan(idols_world(), done, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, GATHERING_IDOLS))

    def test_two_idle_hours_give_the_sourced_stall_not_unsourced(self):
        cat = idols_world()
        reason = questers._broken_reason(
            cat.quest(GATHERING_IDOLS),
            cat.facts[GATHERING_IDOLS],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        self.assertNotEqual(reason, questers.STALLED_UNSOURCED)


if __name__ == "__main__":
    unittest.main()
