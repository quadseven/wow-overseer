"""Keep An Eye Out (quest 576, Stranglethorn Vale, level 42) can be finished, and
its ticket explains the stored hand-in refusal.

The ticket's world rows: QuestLevel 42, MinLevel 37, previous quest 595, one
required item, Dizzy's Eye (item 3897), dropped by thirteen creature entries.
Nothing in those rows stops a quester: it takes the quest, hunts a dropper and
hands the eye in. The quester's last objective counts read itemcount1 1, so
its log held the quest complete when the hand-in was refused with the stored
reason "the turn-in NPC would not take it: the core will not reward it now".

That reason is the module's QUEST_CORE_WILL_NOT_REWARD: CanRewardQuest refused
a complete quest whose turn-in NPC was in reach (see
tests/test_quest_188_tiger_mastery.py). The rows do not show which part of the
core's check refused, so the ticket names no cause. A refusal the bags do not
explain is retried after the hand-in hold, and a ledger row that says broken
does not stop the hand-in of a quest the log holds complete.

The quest, giver and loot rows are shaped as questers.catalogue reads them
(through the helpers of test_questers) and the ticket rows as
questtickets.body reads them (through test_questtickets_world_rows). The
coordinates, the giver entry and the names of the quester are invented: the
lane could not read the world. The item and creature entries are the ticket's.
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest, spawn
import test_questtickets_world_rows as world_rows
from test_questtickets_world_rows import qc, qt, quest_row, qw

KEEP_AN_EYE_OUT = 576
PREVIOUS = 595
DIZZYS_EYE = 3897
DROPPERS = (
    1561,
    1562,
    1563,
    1564,
    1565,
    1653,
    2546,
    2548,
    2549,
    2550,
    2551,
    4505,
    4506,
)
STRANGLETHORN = 33
GIVER_ENTRY = 9576
REASON = questers.REFUSED_TURN_IN + ": " + questers.REWARD_REFUSAL
BAGS_WITH_ROOM = 8


def eye_world():
    row = quest(KEEP_AN_EYE_OUT, STRANGLETHORN, 42, min_level=37, prev=PREVIOUS)
    row.update(title="Keep An Eye Out", item1=DIZZYS_EYE, item_count1=1)
    return questers.catalogue(
        [row],
        [
            giver(KEEP_AN_EYE_OUT, "start", 7576, GIVER_ENTRY, 0, 0),
            giver(KEEP_AN_EYE_OUT, "end", 7576, GIVER_ENTRY, 0, 0),
        ],
        [spawn(75760, DROPPERS[0], 300, 0, level=42, name="Dropper")],
        [{"item": DIZZYS_EYE, "entry": entry} for entry in DROPPERS],
        [{"quest": KEEP_AN_EYE_OUT, "kind": "creature", "entry": GIVER_ENTRY}],
        [{"quest": KEEP_AN_EYE_OUT, "kind": "creature", "entry": GIVER_ENTRY}],
    )


def quester(**kw):
    base = dict(name="Quester B", level=42, zone_id=STRANGLETHORN, x=10.0, y=0.0)
    base.update(kw)
    return mirra(**base)


def holding_complete(**kw):
    return quester(
        quest_log={KEEP_AN_EYE_OUT: questers.STATUS_COMPLETE},
        quest_progress={KEEP_AN_EYE_OUT: 0},
        quest_objectives={KEEP_AN_EYE_OUT: {}},
        quest_item_objectives={KEEP_AN_EYE_OUT: {DIZZYS_EYE: 1}},
        **kw,
    )


def reward_refused(age):
    return questers.Attempt(
        "Quester B",
        "turnin quest:%d" % KEEP_AN_EYE_OUT,
        "error",
        reason=questers.REWARD_REFUSAL,
        age_minutes=age,
    )


def hand_in_move(plan):
    return (plan.move.kind, plan.move.quest) if plan.move else None


class AQuesterCanFinishIt(unittest.TestCase):
    def test_a_complete_quest_is_handed_in(self):
        plan = questers.plan(eye_world(), holding_complete(), questers.Clock(), 0.0)
        self.assertEqual(plan.broken, ())
        self.assertEqual(hand_in_move(plan), (classquest.TURN_IN, KEEP_AN_EYE_OUT))

    def test_a_ledger_row_that_says_broken_does_not_stop_the_hand_in(self):
        plan = questers.plan(
            eye_world(),
            holding_complete(),
            questers.Clock(),
            0.0,
            broken=frozenset({KEEP_AN_EYE_OUT}),
        )
        self.assertEqual(hand_in_move(plan), (classquest.TURN_IN, KEEP_AN_EYE_OUT))

    def test_refusals_with_room_in_the_bags_hold_the_hand_in_then_release_it(self):
        tried = [reward_refused(age) for age in (500, 400, 300)]
        held = questers.plan(
            eye_world(),
            holding_complete(free_slots=BAGS_WITH_ROOM),
            questers.Clock(),
            0.0,
            tried=tried,
        )
        self.assertNotEqual(hand_in_move(held), (classquest.TURN_IN, KEEP_AN_EYE_OUT))
        released = [reward_refused(age) for age in (500, 400, 361)]
        after = questers.plan(
            eye_world(),
            holding_complete(free_slots=BAGS_WITH_ROOM),
            questers.Clock(),
            0.0,
            tried=released,
        )
        self.assertEqual(hand_in_move(after), (classquest.TURN_IN, KEEP_AN_EYE_OUT))


class TheTicketExplainsTheReason(unittest.TestCase):
    def ticket(self, reason=REASON):
        row = quest_row(
            quest=KEEP_AN_EYE_OUT,
            title="Keep An Eye Out",
            level=42,
            min_level=37,
            sort=STRANGLETHORN,
            follows=PREVIOUS,
            item1=DIZZYS_EYE,
            item_count1=1,
        )
        ids = str(DIZZYS_EYE)
        catalogue = world_rows.WorldRows.catalogue(
            self,
            row,
            {
                qc.ITEM_NAMES_SQL.format(ids=ids): [
                    {"entry": DIZZYS_EYE, "name": "Dizzy's Eye"}
                ],
                qw.DROP_SQL.format(ids=ids): [
                    {"item": DIZZYS_EYE, "entry": entry} for entry in DROPPERS
                ],
                qc.REWARD_SQL.format(ids=ids): [],
                qc.VENDOR_SQL.format(ids=ids): [],
            },
        )
        ledger = {"quest": KEEP_AN_EYE_OUT, "guid": 7, "character_name": "Quester A"}
        ledger.update(state="broken", reason=reason, ticket=None)
        counts = {"guid": 7, **{"mobcount%d" % i: 0 for i in range(1, 5)}}
        counts.update({"itemcount%d" % i: 0 for i in range(1, 7)}, itemcount1=1)
        return qt.body(KEEP_AN_EYE_OUT, catalogue[0], [ledger], [counts], "")

    def test_the_world_rows_and_the_reward_refusal_note(self):
        text = self.ticket()
        self.assertIn("QuestLevel: 42; MinLevel: 37", text)
        self.assertIn("Previous quest: 595", text)
        self.assertIn(
            "Required item 3897 x1 (Dizzy's Eye): dropped by creature entries "
            "1561, 1562, 1563, 1564, 1565, 1653, 2546, 2548, 2549, 2550, 2551, "
            "4505, 4506",
            text,
        )
        self.assertIn("Reason: " + REASON, text)
        self.assertIn("Last objective counts: itemcount1 1", text)
        self.assertIn(qt.REWARD_REFUSAL_NOTE, text)


if __name__ == "__main__":
    unittest.main()
