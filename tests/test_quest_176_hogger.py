"""Quest 176, Wanted: "Hogger" (#4009): an item only elites drop is a group's.

The ticket's world rows: Elwynn Forest, QuestLevel 11, MinLevel 5; required
item 1931 (Huge Gnoll Claw) x1, dropped by creature entries 448 and 36923.
Its one ledger row is the group-only stall: the objectives did not move for
two hours of play, and an objective creature is elite or rare at every
spawn. The rows give neither a numeric rank nor spawn counts, so the fixture
carries one spawn of each dropper at the elite rank, as a fixture only; the
giver, ender, spawn guids and coordinates are fixture-only too.

What no fixture held before: a required item with more than one dropper,
every one of them elite. Quest 228's fixture is a single dropper and quest
527's is a creature objective, so neither exercises the all-droppers rule in
classquest.elite_only -- the rule whose `any` form once kept a class from its
quest over one elite among thousands of droppers. The control below makes
one dropper plain and the quest is an ordinary lone quester's again. No cause
is keyed on a quest id (#1953), and nothing here says what the live ledger
holds now.
"""

import unittest

import classquest
import questers
from test_questers import ELWYNN, giver, mirra, quest, spawn

QUEST_ID = 176
CLAW = 1931
DROPPERS = (448, 36923)
GIVER = 91760  # fixture-only


def hogger_world(ranks=(1, 1)):
    row = quest(QUEST_ID, ELWYNN, 11, min_level=5, title='Wanted: "Hogger"')
    row.update(item1=CLAW, item_count1=1)
    spawns = []
    for n, (entry, rank) in enumerate(zip(DROPPERS, ranks, strict=True)):
        one = spawn(17600 + n, entry, 100.0 + 100 * n, 0.0, level=11)
        one["rank"] = rank
        spawns.append(one)
    return questers.catalogue(
        [row],
        [
            giver(QUEST_ID, "start", 9176, GIVER, 0, 0),
            giver(QUEST_ID, "end", 9176, GIVER, 0, 0),
        ],
        spawns,
        [{"item": CLAW, "entry": entry} for entry in DROPPERS],
        [{"quest": QUEST_ID, "kind": "creature", "entry": GIVER}],
        [{"quest": QUEST_ID, "kind": "creature", "entry": GIVER}],
    )


def quester(level=11, log=None):
    return mirra(level=level, zone_id=ELWYNN, x=0.0, quest_log=log or {})


def stall_reasons(cat):
    member = quester(log={QUEST_ID: questers.STATUS_INCOMPLETE})
    clock, found = questers.Clock(), []
    for minute in range(0, 135, 5):
        plan = questers.plan(cat, member, clock, minute * 60.0, last_quest=QUEST_ID)
        found += [b.reason for b in plan.broken if b.quest == QUEST_ID]
    return found


class Hogger(unittest.TestCase):
    def test_the_rows_make_an_item_every_dropper_of_which_is_elite(self):
        hogger = hogger_world().quest(QUEST_ID)
        self.assertEqual(hogger.items, ((CLAW, 1),))
        self.assertEqual({entry for _item, entry in hogger.drops}, set(DROPPERS))
        self.assertTrue(classquest.elite_only(hogger))

    def test_a_held_quest_stalls_as_a_groups_not_the_bare_stall(self):
        self.assertEqual(
            stall_reasons(hogger_world())[:1], [questers.STALLED_GROUP_ONLY]
        )

    def test_one_plain_dropper_makes_it_a_lone_questers_quest_again(self):
        cat = hogger_world(ranks=(1, 0))
        self.assertFalse(classquest.elite_only(cat.quest(QUEST_ID)))
        self.assertTrue(questers.open_to(cat, quester(), QUEST_ID))
        self.assertEqual(stall_reasons(cat)[:1], [questers.STALLED])

    def test_it_is_not_offered_near_its_level_but_is_past_the_solo_gap(self):
        cat = hogger_world()
        self.assertFalse(questers.open_to(cat, quester(level=11), QUEST_ID))
        past = 5 + classquest.OVERLEVEL_SOLO_GAP
        self.assertTrue(questers.open_to(cat, quester(level=past), QUEST_ID))


if __name__ == "__main__":
    unittest.main()
