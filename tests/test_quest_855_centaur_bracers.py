"""Quest 855 Centaur Bracers: a quester hunts the Kolkar for 15 bracers.

The world rows (read 2026-12-06): QuestLevel 14, MinLevel 9, a Horde quest
(AllowableRaces 690) given and ended by creature 3389, with no previous quest.
It asks for 15 Centaur Bracers (item 5030), which every Kolkar the ticket names
drops at 80%. Five of them are common: Kolkar Wrangler (3272, 70 spawns),
Kolkar Stormer (3273, 54), Kolkar Bloodcharger (3397, 18), Kolkar Marauder
(3275, 14) and Kolkar Pack Runner (3274, 12). The rest are single named
centaurs or unspawned.

So the quest is open, the planner hunts a Kolkar while the count is short, and
it hands the quest in at 15. Two idle hours give the plain STALLED reason, not
STALLED_UNSOURCED. The realm agrees that it can be finished: 350 characters
have it rewarded (read 2026-12-06). The three `broken` ledger rows
(2026-10-18 and 10-19) carry the plain two-hour stall, and the four other
holders abandoned it.

The spawn counts per entry are the world's; positions are fixture-only.
"""

import unittest

import classquest
import questers
from test_questers import HORDE_MASK, ORC, PRIEST, giver, mirra, quest, spawn, world

BRACERS_QUEST = 855
BARRENS = 17
BRACERS, WANTED = 5030, 15
KOLKAR_SPAWNS = {3272: 70, 3273: 54, 3397: 18, 3275: 14, 3274: 12}
GIVER = 3389


def bracers_world():
    row = quest(
        BRACERS_QUEST,
        BARRENS,
        14,
        min_level=9,
        races=HORDE_MASK,
        title="Centaur Bracers",
    )
    row.update(npc_count1=0, item1=BRACERS, item_count1=WANTED)
    spawns = [
        spawn(
            entry * 100 + i,
            entry,
            300.0 + i,
            float(entry - 3272),
            level=13,
            name="Kolkar",
        )
        for entry, count in KOLKAR_SPAWNS.items()
        for i in range(count)
    ]
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(BRACERS_QUEST, "start", 9855, GIVER, 0.0, 0.0, name="Fixture giver"),
            giver(BRACERS_QUEST, "end", 9855, GIVER, 0.0, 0.0, name="Fixture giver"),
        ],
        extra_spawns=spawns,
        extra_loot=[{"item": BRACERS, "entry": entry} for entry in KOLKAR_SPAWNS],
    )


def holder(bracers=0, status=questers.STATUS_INCOMPLETE, **kw):
    base = dict(
        name="Fixtquest",
        level=14,
        race=ORC,
        class_id=PRIEST,
        zone_id=BARRENS,
        quest_log={BRACERS_QUEST: status},
        quest_progress={BRACERS_QUEST: bracers},
        quest_item_objectives={BRACERS_QUEST: {BRACERS: bracers}},
    )
    base.update(kw)
    return mirra(**base)


class AQuesterCanFinishCentaurBracers(unittest.TestCase):
    def test_every_common_kolkar_sources_the_bracers(self):
        row = bracers_world().quest(BRACERS_QUEST)
        # The world's spawn counts (creature table, read 2026-12-06).
        for entry, count in (
            (3272, 70),
            (3273, 54),
            (3397, 18),
            (3275, 14),
            (3274, 12),
        ):
            self.assertEqual(sum(s.entry == entry for s in row.fields), count, entry)
        # The loot rows: a quester short of bracers can take them from every
        # common Kolkar.
        self.assertEqual(
            questers._short_entries(holder(bracers=3), BRACERS_QUEST, row),
            {3272, 3273, 3397, 3275, 3274},
        )

    def test_the_quest_is_open_to_a_fresh_horde_quester(self):
        fresh = holder(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertTrue(questers.open_to(bracers_world(), fresh, BRACERS_QUEST))

    def test_short_of_bracers_it_hunts_a_kolkar(self):
        move = questers.plan(
            bracers_world(), holder(bracers=7), questers.Clock(), 0.0
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, BRACERS_QUEST))
        self.assertIn(move.spot.entry, KOLKAR_SPAWNS)

    def test_with_fifteen_bracers_it_hands_in(self):
        done = holder(bracers=WANTED, status=questers.STATUS_COMPLETE)
        move = questers.plan(bracers_world(), done, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, BRACERS_QUEST))

    def test_two_idle_hours_give_the_sourced_stall_not_unsourced(self):
        cat = bracers_world()
        reason = questers._broken_reason(
            cat.quest(BRACERS_QUEST),
            cat.facts[BRACERS_QUEST],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)


if __name__ == "__main__":
    unittest.main()
