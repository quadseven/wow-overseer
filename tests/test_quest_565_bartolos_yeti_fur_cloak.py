"""Quest 565 Bartolo's Yeti Fur Cloak: Hillman's Cloak has no source.

The ticket's world rows say Hillsbrad Foothills, QuestLevel 34, MinLevel 29,
and required items:

  - 2997 Bolt of Woolen Cloth x1: gameobject loot and vendor 16631
  - 2321 Fine Thread x1: sold by vendors
  - 3719 Hillman's Cloak x1: no source in the world rows
  - 3720 Yeti Fur x10: dropped by creature entries 2248, 2249, 2250, 2251,
    2452, 4504

Item 3719 has no source at all, so no quester can finish the quest. The
fixture shapes rows as questers.catalogue reads them; dropper entries and
levels come from the ticket, spawn positions are placeholders.

A quester that holds it stalls, and the ledger reason names the unsourced
item rather than a generic stall. Live accessibility and the live ledger
reason remain for the station's proof run.
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest, spawn

HILLSBRAD = 267
QUEST_ID = 565
HILLMANS_CLOAK = 3719
YETI_FUR = 3720
YETI_DROPPERS = (2248, 2249, 2250, 2251, 2452, 4504)
QUEST_GIVER = 9001


def yeti_cloak_world():
    row = quest(
        QUEST_ID,
        HILLSBRAD,
        34,
        min_level=29,
        title="Bartolo's Yeti Fur Cloak",
    )
    row.update(
        item1=2997,
        item_count1=1,
        item2=2321,
        item_count2=1,
        item3=HILLMANS_CLOAK,
        item_count3=1,
        item4=YETI_FUR,
        item_count4=10,
    )
    spawns = [
        spawn(9000 + i, entry, 100.0 + i, 0.0, level=0, name="Yeti source")
        for i, entry in enumerate(YETI_DROPPERS)
    ]
    loot = [{"item": YETI_FUR, "entry": entry} for entry in YETI_DROPPERS]
    return questers.catalogue(
        [row],
        [
            giver(QUEST_ID, "start", 9556, QUEST_GIVER, 0.0, 0.0),
            giver(QUEST_ID, "end", 9556, QUEST_GIVER, 0.0, 0.0),
        ],
        spawns,
        loot,
        [{"quest": QUEST_ID, "kind": "creature", "entry": QUEST_GIVER}],
        [{"quest": QUEST_ID, "kind": "creature", "entry": QUEST_GIVER}],
    )


def holder():
    return mirra(
        name="Mirra",
        level=34,
        zone_id=HILLSBRAD,
        x=0.0,
        y=0.0,
        quest_log={QUEST_ID: questers.STATUS_INCOMPLETE},
        quest_progress={QUEST_ID: 0},
        quest_item_objectives={
            QUEST_ID: {2997: 0, 2321: 0, HILLMANS_CLOAK: 0, YETI_FUR: 0}
        },
    )


class BartolosYetiFurCloak(unittest.TestCase):
    def test_the_catalogue_reads_the_unsourced_cloak(self):
        cat = yeti_cloak_world()
        q = cat.quest(QUEST_ID)
        self.assertIn((HILLMANS_CLOAK, 1), q.items)
        self.assertEqual({i for i, _n in q.items if i in q.droppable}, {YETI_FUR})
        self.assertIn(
            (HILLMANS_CLOAK, 1), classquest.unsourced_items(q)
        )

    def test_a_stalled_quester_is_broken_for_the_unsourced_item(self):
        cat = yeti_cloak_world()
        member = holder()
        clock = questers.Clock()
        plan = questers.plan(cat, member, clock, 0.0, last_quest=QUEST_ID)
        for minute in range(1, 13):
            plan = questers.plan(cat, member, clock, 600.0 * minute, last_quest=QUEST_ID)

        self.assertEqual([b.quest for b in plan.broken], [QUEST_ID])
        self.assertEqual(
            plan.broken[0].reason,
            questers.UNSOURCED_ITEM % HILLMANS_CLOAK,
        )
        state = questers.ledger_state("broken", plan.broken[0].reason)
        self.assertEqual(state, questers.LEDGER_BROKEN)

    def test_the_reason_explains_why_no_quester_can_finish_it(self):
        cat = yeti_cloak_world()
        reason = questers._broken_reason(
            cat.quest(QUEST_ID),
            cat.facts[QUEST_ID],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
            vendor_item=_first_unsourced(cat.quest(QUEST_ID)),
        )
        self.assertIn("no creature drops", reason)
        self.assertIn(str(HILLMANS_CLOAK), reason)


def _first_unsourced(quest) -> int:
    for item, _count in classquest.unsourced_items(quest):
        return item
    return 0


if __name__ == "__main__":
    unittest.main()
