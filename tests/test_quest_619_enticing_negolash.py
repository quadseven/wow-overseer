"""Enticing Negolash (quest 619, Stranglethorn Vale, level 42): a required
item another quest's reward hands over is not a vendor-only item.

The ticket's world rows: QuestLevel 42, MinLevel 1, and two required items:
Barbecued Buzzard Wing (4457) x10, rewarded by quest 703 and by nothing else,
and Junglevine Wine (4595) x5, dropped by creature entry 14322 and sold by
vendor entry 2832. Its two ledger rows held questers.UNSOURCED_ITEM for 4457:
"no quest hands over" it, when the world rows name quest 703's reward.

The quester pass read no RewardItem column (questers.QUESTS_SQL), so nothing
it read handed 4457 over. It now reads them: classquest.Quest.rewarded_by
names 703 for 4457, the item is no longer vendor-only, and the quest waits
until the quester has been rewarded 703, then is taken, hunted and handed in.

The rows are in questers.QUESTS_SQL's, classquest.LOOT_SQL's and
classquest.SPAWNS_SQL's shapes. Quest 703's zone and level, the giver entry,
every spawn guid and every position are fixture-only: the ticket lists no
giver or spawn rows and no row of quest 703 beyond its reward.
"""

import unittest

import classquest
import questers
import questledger
from test_questers import ORC, PRIEST, ended, giver, mirra, quest, spawn

STRANGLETHORN, BADLANDS = 33, 3
NEGOLASH, BUZZARD_WINGS = 619, 703
WING, WINE = 4457, 4595
WINE_DROPPER = 14322
# Fixture-only: the ticket names no giver or spawn rows.
GIVER = 9619


def negolash_world(wing_reward=True):
    negolash = quest(
        NEGOLASH, STRANGLETHORN, 42, min_level=1, title="Enticing Negolash"
    )
    negolash.update(npc_count1=0, item1=WING, item_count1=10, item2=WINE)
    negolash["item_count2"] = 5
    wings = quest(BUZZARD_WINGS, BADLANDS, 40, title="Barbecued Buzzard Wings")
    if wing_reward:
        wings["ritem1"] = WING
    return questers.catalogue(
        [negolash, wings],
        [
            giver(q, role, 9000 + q, GIVER, 0.0, 0.0)
            for q in (NEGOLASH, BUZZARD_WINGS)
            for role in ("start", "end")
        ],
        [spawn(9700, WINE_DROPPER, 300.0, 0.0, level=42, name="Negolash")],
        [{"item": WINE, "entry": WINE_DROPPER}],
        [
            {"quest": q, "kind": "creature", "entry": GIVER}
            for q in (NEGOLASH, BUZZARD_WINGS)
        ],
        [ended(q, GIVER) for q in (NEGOLASH, BUZZARD_WINGS)],
    )


def quester(done=(BUZZARD_WINGS,), **kw):
    base = dict(
        name="Durga",
        level=42,
        race=ORC,
        class_id=PRIEST,
        zone_id=STRANGLETHORN,
        quests_done=frozenset(done),
    )
    base.update(kw)
    return mirra(**base)


def holder(wings, wine, status=questers.STATUS_INCOMPLETE):
    return quester(
        quest_log={NEGOLASH: status},
        quest_progress={NEGOLASH: wings + wine},
        quest_item_objectives={NEGOLASH: {WING: wings, WINE: wine}},
    )


def negolash_broken(plan):
    return [b.reason for b in plan.broken if b.quest == NEGOLASH]


class TheWorldRowsNameQuest703(unittest.TestCase):
    def test_the_quester_pass_reads_the_reward_items(self):
        for n in range(1, 5):
            self.assertIn("q.RewardItem%d AS ritem%d" % (n, n), questers.QUESTS_SQL)

    def test_the_wing_is_rewarded_by_703(self):
        q = negolash_world().quest(NEGOLASH)
        self.assertEqual(q.rewarded_by, ((WING, BUZZARD_WINGS),))


class AQuesterRewarded703FinishesIt(unittest.TestCase):
    def test_it_is_open_and_taken_with_no_unsourced_row(self):
        cat = negolash_world()
        self.assertTrue(questers.open_to(cat, quester(), NEGOLASH))
        plan = questers.plan(cat, quester(), questers.Clock(), 0.0)
        self.assertEqual((plan.move.kind, plan.move.quest), (classquest.TAKE, NEGOLASH))
        self.assertEqual(negolash_broken(plan), [])

    def test_holding_the_wings_it_hunts_the_wine(self):
        plan = questers.plan(negolash_world(), holder(10, 0), questers.Clock(), 0.0)
        self.assertEqual((plan.move.kind, plan.move.quest), (classquest.HUNT, NEGOLASH))
        self.assertEqual(plan.move.spot.entry, WINE_DROPPER)
        self.assertEqual(negolash_broken(plan), [])

    def test_complete_it_is_handed_in(self):
        done = holder(10, 5, status=questers.STATUS_COMPLETE)
        plan = questers.plan(negolash_world(), done, questers.Clock(), 0.0)
        self.assertEqual(
            (plan.move.kind, plan.move.quest), (classquest.TURN_IN, NEGOLASH)
        )


class AQuesterNotRewarded703Waits(unittest.TestCase):
    def test_it_is_not_taken_and_no_ledger_row_is_written(self):
        cat, member = negolash_world(), quester(done=())
        self.assertFalse(questers.open_to(cat, member, NEGOLASH))
        plan = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertTrue(plan.move is None or plan.move.quest != NEGOLASH)
        self.assertEqual(negolash_broken(plan), [])


class WithNoRewardTheItemIsStillUnsourced(unittest.TestCase):
    def test_the_unsourced_reason_stands(self):
        cat = negolash_world(wing_reward=False)
        plan = questers.plan(cat, quester(), questers.Clock(), 0.0)
        self.assertEqual(
            negolash_broken(plan),
            [questledger.format_reason(questledger.BrokenKind.UNSOURCED_ITEM, WING)],
        )


if __name__ == "__main__":
    unittest.main()
