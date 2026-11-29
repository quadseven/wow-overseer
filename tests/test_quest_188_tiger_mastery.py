"""Tiger Mastery (quest 188, Stranglethorn Vale, level 37): a hand-in the
core will not reward waits for a sale, whatever the bags read (#2449).

The ticket's world rows: QuestLevel 37, MinLevel 28, previous quest 187, one
required item, Paw of Sin'Dall (item 3879), dropped by creature 729. The
quester held the paw (itemcount1 1) and the quest complete, and the module
refused the hand-in in its own words: "the core will not reward it now"
(mod-overseer QUEST_CORE_WILL_NOT_REWARD). The module asks
CanRewardQuest(quest, reward, false) for that answer, which also asks whether
the reward items fit in the bags (mod_overseer.cpp ChosenQuestHandInReady).

The pass read that refusal as a bag wait only while the quester's bags read
no free slot at all (#2788, #2790). Bags can read as having room and still be
full to the core, as they can for a take (#1992): a reward of more than one
item, or a free slot only in a profession bag. With a slot free, the hand-in
was asked again every pass, refused three times in minutes and filed broken,
and the quester never sold first. Now any reward refusal sends the quester
to sell and holds the hand-in for SELL_COOLDOWN_MINUTES before it is asked
again. A refusal with room still counts toward FAILS_BEFORE_BROKEN, so a
quest the core never rewards is still found broken after that many sales.

The quest, giver and loot rows are shaped as questers.catalogue reads them
(QUESTS_SQL, GIVERS_SQL, classquest.LOOT_SQL and SPAWNS_SQL) through the
helpers of test_questers. Coordinates, creature levels and giver entries are
invented: the lane could not read the world, and the fixture fixes them to
show the rule.
"""

import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from _stub_modules import PYMYSQL, stub_modules  # noqa: E402

import classquest  # noqa: E402
import questers  # noqa: E402
from test_questers import giver, mirra, quest, spawn  # noqa: E402

with stub_modules(pymysql=PYMYSQL):
    import questtickets  # noqa: E402

TIGER_MASTERY = 188
BEFORE = 187
PAW_OF_SIN_DALL = 3879
SIN_DALL = 729
STRANGLETHORN = 33
GIVER_ENTRY = 9188


def tiger_world():
    row = quest(
        TIGER_MASTERY,
        STRANGLETHORN,
        37,
        min_level=28,
        prev=BEFORE,
        title="Tiger Mastery",
    )
    row.update(item1=PAW_OF_SIN_DALL, item_count1=1)
    return questers.catalogue(
        [row],
        [
            giver(TIGER_MASTERY, "start", 5188, GIVER_ENTRY, 0, 0),
            giver(TIGER_MASTERY, "end", 5188, GIVER_ENTRY, 0, 0),
        ],
        [spawn(7290, SIN_DALL, 300, 0, level=37, name="Sin'Dall")],
        [{"item": PAW_OF_SIN_DALL, "entry": SIN_DALL}],
        [{"quest": TIGER_MASTERY, "kind": "creature", "entry": GIVER_ENTRY}],
        [{"quest": TIGER_MASTERY, "kind": "creature", "entry": GIVER_ENTRY}],
    )


def quester(**kw):
    base = dict(
        name="Mortane",
        level=37,
        zone_id=STRANGLETHORN,
        x=10.0,
        y=0.0,
        quests_done=frozenset({BEFORE}),
    )
    base.update(kw)
    return mirra(**base)


def holding(status, paws=0, free_slots=6):
    return quester(
        free_slots=free_slots,
        quest_log={TIGER_MASTERY: status},
        quest_progress={TIGER_MASTERY: 0},
        quest_objectives={TIGER_MASTERY: {}},
        quest_item_objectives={TIGER_MASTERY: {PAW_OF_SIN_DALL: paws}},
    )


def refused(age, name="Mortane"):
    return questers.Attempt(
        name,
        "turnin quest:%d" % TIGER_MASTERY,
        "error",
        reason=questers.REWARD_REFUSAL,
        age_minutes=age,
    )


def move_of(plan):
    return (plan.move.kind, plan.move.quest) if plan.move else None


class AQuesterCanFinishIt(unittest.TestCase):
    def test_the_quest_is_taken_hunted_and_handed_in(self):
        cat = tiger_world()
        clock = questers.Clock()
        take = questers.plan(cat, quester(), clock, 0.0)
        self.assertEqual(take.broken, ())
        self.assertEqual(move_of(take), (classquest.TAKE, TIGER_MASTERY))
        hunt = questers.plan(cat, holding(questers.STATUS_INCOMPLETE), clock, 60.0)
        self.assertEqual(
            (hunt.move.kind, hunt.move.spot.entry), (classquest.HUNT, SIN_DALL)
        )
        hand_in = questers.plan(
            cat, holding(questers.STATUS_COMPLETE, paws=1), clock, 120.0
        )
        self.assertEqual(move_of(hand_in), (classquest.TURN_IN, TIGER_MASTERY))


class AReturnRefusalWithRoomWaitsForTheSale(unittest.TestCase):
    def test_the_refused_hand_in_is_held_and_the_quester_sells(self):
        member = holding(questers.STATUS_COMPLETE, paws=1)
        tried = [refused(age=2)]
        self.assertTrue(questers.needs_sale(member, tried))
        self.assertIn(TIGER_MASTERY, questers.turn_in_held("Mortane", tried, 6))
        held = questers.plan(tiger_world(), member, questers.Clock(), 0.0, tried=tried)
        self.assertNotEqual(move_of(held), (classquest.TURN_IN, TIGER_MASTERY))
        self.assertEqual(held.broken, ())

    def test_the_hand_in_is_asked_again_after_the_cooldown(self):
        member = holding(questers.STATUS_COMPLETE, paws=1)
        tried = [refused(age=questers.SELL_COOLDOWN_MINUTES)]
        self.assertFalse(questers.needs_sale(member, tried))
        after = questers.plan(tiger_world(), member, questers.Clock(), 0.0, tried=tried)
        self.assertEqual(move_of(after), (classquest.TURN_IN, TIGER_MASTERY))

    def test_the_sale_names_the_refused_hand_in(self):
        member = holding(questers.STATUS_COMPLETE, paws=1)
        self.assertEqual(
            questers.sale_room_words(member, [refused(age=2)]),
            "was refused a hand-in for %s" % questers.REWARD_REFUSAL,
        )

    def test_three_refusals_with_room_after_sales_are_still_broken(self):
        tried = [refused(age=m) for m in (300, 200, 100)]
        p = questers.plan(
            tiger_world(),
            holding(questers.STATUS_COMPLETE, paws=1),
            questers.Clock(),
            0.0,
            tried=tried,
        )
        self.assertEqual([b.quest for b in p.broken], [TIGER_MASTERY])


class TheTicketExplainsTheReason(unittest.TestCase):
    def test_the_ticket_reads_the_questers_words(self):
        self.assertEqual(questtickets.REWARD_REFUSAL, questers.REWARD_REFUSAL)

    def test_the_body_says_what_the_refusal_asks(self):
        rows = [
            {
                "quest": TIGER_MASTERY,
                "guid": 1,
                "character_name": "Mortane",
                "reason": questers.REFUSED_TURN_IN + ": " + questers.REWARD_REFUSAL,
            }
        ]
        text = questtickets.body(TIGER_MASTERY, None, rows, [], "")
        self.assertIn(questtickets.REWARD_REFUSAL_NOTE, text)

    def test_another_reason_gets_no_such_note(self):
        rows = [
            {
                "quest": TIGER_MASTERY,
                "guid": 1,
                "character_name": "Mortane",
                "reason": questers.STALLED,
            }
        ]
        text = questtickets.body(TIGER_MASTERY, None, rows, [], "")
        self.assertNotIn(questtickets.REWARD_REFUSAL_NOTE, text)


if __name__ == "__main__":
    unittest.main()
