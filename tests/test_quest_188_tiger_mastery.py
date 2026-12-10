"""Tiger Mastery (quest 188, Stranglethorn Vale, level 37) can be finished, and
its ticket explains the stored hand-in refusal (#2449).

The ticket's world rows: QuestLevel 37, MinLevel 28, previous quest 187, one
required item, Paw of Sin'Dall (item 3879), dropped by creature 729. Nothing
in those rows stops a quester: it takes the quest, hunts the dropper and hands
the paw in. The quester's last objective counts read itemcount1 1, so its log
held the quest complete when the hand-in was refused.

The ledger reason, "the turn-in NPC would not take it: the core will not
reward it now", is the module's QUEST_CORE_WILL_NOT_REWARD
(mod-overseer/src/overseer_decisions.cpp::QuestErrandRefusal): said only once
the taker is in reach and the quest is complete, when the core's
CanRewardQuest refuses, which also asks whether the reward fits in the bags
(mod-overseer/src/mod_overseer.cpp::ChosenQuestHandInReady). The module marks
it retryable. The ticket now says so, and says the stored rows do not show
which part of the check refused, rather than naming a cause no row shows.

The quest, giver and loot rows are shaped as questers.catalogue reads them
(QUESTS_SQL, GIVERS_SQL, classquest.LOOT_SQL and SPAWNS_SQL) through the
helpers of test_questers; the ticket rows as questcatalogue.load and
questtickets.BROKEN_SQL and OBJECTIVES_SQL read them. Coordinates, the giver
entry and creature levels are invented: the lane could not read the world.
"""

import unittest

import classquest
import questledger
import questers
from test_questers import giver, mirra, quest, spawn
import test_questtickets_world_rows as world_rows
from test_questtickets_world_rows import qc, qt, quest_row, qw

TIGER_MASTERY = 188
PREVIOUS = 187
PAW_OF_SINDALL = 3879
SINDALL = 729
STRANGLETHORN = 33
GIVER_ENTRY = 9188
REASON = questers.REFUSED_TURN_IN + ": " + questers.REWARD_REFUSAL


def tiger_world():
    row = quest(TIGER_MASTERY, STRANGLETHORN, 37, min_level=28, title="Tiger Mastery")
    row.update(item1=PAW_OF_SINDALL, item_count1=1)
    return questers.catalogue(
        [row],
        [
            giver(TIGER_MASTERY, "start", 7188, GIVER_ENTRY, 0, 0),
            giver(TIGER_MASTERY, "end", 7188, GIVER_ENTRY, 0, 0),
        ],
        [spawn(72900, SINDALL, 300, 0, level=37, name="Sin'Dall")],
        [{"item": PAW_OF_SINDALL, "entry": SINDALL}],
        [{"quest": TIGER_MASTERY, "kind": "creature", "entry": GIVER_ENTRY}],
        [{"quest": TIGER_MASTERY, "kind": "creature", "entry": GIVER_ENTRY}],
    )


def quester(**kw):
    base = dict(name="Mortane", level=37, zone_id=STRANGLETHORN, x=10.0, y=0.0)
    base.update(kw)
    return mirra(**base)


def holding(status, paws=0, **kw):
    return quester(
        quest_log={TIGER_MASTERY: status},
        quest_progress={TIGER_MASTERY: 0},
        quest_objectives={TIGER_MASTERY: {}},
        quest_item_objectives={TIGER_MASTERY: {PAW_OF_SINDALL: paws}},
        **kw,
    )


def reward_refused(age):
    return questers.Attempt(
        "Mortane",
        "turnin quest:%d" % TIGER_MASTERY,
        "error",
        reason=questers.REWARD_REFUSAL,
        age_minutes=age,
    )


class AQuesterCanFinishIt(unittest.TestCase):
    def test_the_quest_is_taken_hunted_and_handed_in(self):
        cat = tiger_world()
        clock = questers.Clock()

        take = questers.plan(cat, quester(), clock, 0.0)
        self.assertEqual(take.broken, ())
        self.assertEqual(
            (take.move.kind, take.move.quest), (classquest.TAKE, TIGER_MASTERY)
        )

        hunt = questers.plan(cat, holding(questers.STATUS_INCOMPLETE), clock, 60.0).move
        self.assertEqual(
            (hunt.kind, hunt.quest, hunt.spot.entry),
            (classquest.HUNT, TIGER_MASTERY, SINDALL),
        )

        turn_in = questers.plan(
            cat, holding(questers.STATUS_COMPLETE, paws=1), clock, 120.0
        ).move
        self.assertEqual(
            (turn_in.kind, turn_in.quest), (classquest.TURN_IN, TIGER_MASTERY)
        )

    def test_reward_refusals_with_full_bags_wait_for_the_sale(self):
        tried = [reward_refused(age) for age in (300, 200, 100)]
        p = questers.plan(
            tiger_world(),
            holding(questers.STATUS_COMPLETE, paws=1, free_slots=0),
            questers.Clock(),
            0.0,
            tried=tried,
        )
        self.assertEqual(p.broken, ())

    def test_the_stored_reason_is_the_one_the_quester_pass_writes(self):
        self.assertEqual(
            questledger.format_reason(questledger.BrokenKind.REFUSED_TURN_IN_REWARD),
            REASON,
        )


class TheTicketExplainsTheReason(unittest.TestCase):
    def ticket(self, reason=REASON):
        row = quest_row(
            quest=TIGER_MASTERY,
            title="Tiger Mastery",
            level=37,
            min_level=28,
            sort=STRANGLETHORN,
            follows=PREVIOUS,
            item1=PAW_OF_SINDALL,
            item_count1=1,
        )
        ids = str(PAW_OF_SINDALL)
        catalogue = world_rows.WorldRows.catalogue(
            self,
            row,
            {
                qc.ITEM_NAMES_SQL.format(ids=ids): [
                    {"entry": PAW_OF_SINDALL, "name": "Paw of Sin'Dall"}
                ],
                qw.DROP_SQL.format(ids=ids): [
                    {"item": PAW_OF_SINDALL, "entry": SINDALL}
                ],
                qc.REWARD_SQL.format(ids=ids): [],
                qc.VENDOR_SQL.format(ids=ids): [],
            },
        )
        ledger = {"quest": TIGER_MASTERY, "guid": 7, "character_name": "Quester A"}
        ledger.update(state="broken", reason=reason, ticket=None)
        counts = {"guid": 7, **{"mobcount%d" % i: 0 for i in range(1, 5)}}
        counts.update({"itemcount%d" % i: 0 for i in range(1, 7)}, itemcount1=1)
        return qt.body(TIGER_MASTERY, catalogue[0], [ledger], [counts], "")

    def test_the_world_rows_and_the_reward_refusal_note(self):
        text = self.ticket()
        self.assertIn("QuestLevel: 37; MinLevel: 28", text)
        self.assertIn("Previous quest: 187", text)
        self.assertIn(
            "Required item 3879 x1 (Paw of Sin'Dall): dropped by creature entries 729",
            text,
        )
        self.assertIn("Reason: " + REASON, text)
        self.assertIn("Last objective counts: itemcount1 1", text)
        self.assertIn(qt.REWARD_REFUSAL_NOTE, text)

    def test_another_hand_in_refusal_gets_no_reward_note(self):
        other = questers.REFUSED_TURN_IN + ": no taker of that quest in reach"
        self.assertNotIn(qt.REWARD_REFUSAL_NOTE, self.ticket(other))


if __name__ == "__main__":
    unittest.main()
