"""Quest 744 Preparation for Ceremony: a quester can finish it given the
world rows the ticket names.

The ticket's world rows: QuestLevel 11, MinLevel 7, Thunder Bluff; required
items 4752 (Azure Feather) and 4753 (Bronze Feather), each required x6,
dropped by creature entries 2964 and 2965.

The stored stall reason ("objectives did not move for 2 hours of play") is a
plain STALLED, not a per-quest blocker: the quest is item-only and each
required item has a creature dropper with a spawn, so it has a huntable
objective and a plain hand-in when the quester holds both. The ticket lists
no giver, ender or spawn rows; the levels and the fixture giver/ender entry
below are fixture-only, in the same shape the questers' GIVERS_SQL and
SPAWNS_SQL reads.

No quest-id-keyed reason string applies; matching tests in this repo pin the
objective and the hand-in, not an id.
"""

import unittest

import classquest
import questers
from test_questers import HUMAN, PRIEST, giver, mirra, quest, spawn, world

PREPARATION_FOR_CEREMONY = 744
AZURE_FEATHER = 4752
BRONZE_FEATHER = 4753
REQUIRED = 6
THUNDER_BLUFF = 1638
AZURE_DROPPER = 2964
BRONZE_DROPPER = 2965
DROPPERS = (AZURE_DROPPER, BRONZE_DROPPER)


def ceremony_world():
    row = quest(
        PREPARATION_FOR_CEREMONY,
        THUNDER_BLUFF,
        11,
        min_level=7,
        title="Preparation for Ceremony",
    )
    row.update(
        item1=AZURE_FEATHER,
        item_count1=REQUIRED,
        item2=BRONZE_FEATHER,
        item_count2=REQUIRED,
    )
    spawns = [
        spawn(6001, AZURE_DROPPER, 100.0, 0.0, level=11),
        spawn(6002, BRONZE_DROPPER, 200.0, 0.0, level=11),
    ]
    loot = [
        {"item": AZURE_FEATHER, "entry": AZURE_DROPPER},
        {"item": BRONZE_FEATHER, "entry": BRONZE_DROPPER},
    ]
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(PREPARATION_FOR_CEREMONY, "start", 9744, 9744, 0.0, 0.0),
            giver(PREPARATION_FOR_CEREMONY, "end", 9744, 9744, 0.0, 0.0),
        ],
        extra_spawns=spawns,
        extra_loot=loot,
    )


def holder(azure=0, bronze=0, status=questers.STATUS_INCOMPLETE):
    return mirra(
        name="Hulani",
        level=11,
        race=HUMAN,
        class_id=PRIEST,
        zone_id=THUNDER_BLUFF,
        x=0.0,
        y=0.0,
        quest_log={PREPARATION_FOR_CEREMONY: status},
        quest_progress={
            PREPARATION_FOR_CEREMONY: azure + bronze,
        },
        quest_item_objectives={
            PREPARATION_FOR_CEREMONY: {AZURE_FEATHER: azure, BRONZE_FEATHER: bronze}
        },
    )


class CanFinishPreparationForCeremony(unittest.TestCase):
    def test_the_catalogue_keeps_the_required_items_and_their_droppers(self):
        ceremony = ceremony_world().quest(PREPARATION_FOR_CEREMONY)

        self.assertEqual(
            ceremony.items,
            ((AZURE_FEATHER, REQUIRED), (BRONZE_FEATHER, REQUIRED)),
        )
        self.assertEqual(
            ceremony.drops,
            ((AZURE_FEATHER, AZURE_DROPPER), (BRONZE_FEATHER, BRONZE_DROPPER)),
        )
        self.assertEqual(
            {field.entry for field in ceremony.fields}, {AZURE_DROPPER, BRONZE_DROPPER}
        )

    def test_the_quest_is_open_to_a_fresh_quester(self):
        cat = ceremony_world()
        fresh = questers.Member(**{**holder().__dict__, "quest_log": {}})
        self.assertTrue(questers.open_to(cat, fresh, PREPARATION_FOR_CEREMONY))

    def test_it_hunts_a_dropper_of_a_short_item(self):
        cat = ceremony_world()
        move = questers.plan(cat, holder(), questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest), (classquest.HUNT, PREPARATION_FOR_CEREMONY)
        )
        self.assertIn(move.spot.entry, DROPPERS)

    def test_it_hands_in_when_both_items_are_held(self):
        cat = ceremony_world()
        member = holder(
            azure=REQUIRED, bronze=REQUIRED, status=questers.STATUS_COMPLETE
        )
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest),
            (classquest.TURN_IN, PREPARATION_FOR_CEREMONY),
        )

    def test_a_stored_stall_does_not_hold_the_quest_from_its_droppers(self):
        cat = ceremony_world()
        ledger = {
            ("Hulani", PREPARATION_FOR_CEREMONY): questers.ledger_state(
                questers.LEDGER_BROKEN, questers.STALLED
            )
        }
        held = questers.known_broken("Hulani", {}, ledger)
        plan = questers.plan(cat, holder(), questers.Clock(), 0.0, broken=held)
        self.assertEqual(
            (plan.move.kind, plan.move.quest),
            (classquest.HUNT, PREPARATION_FOR_CEREMONY),
        )

    def test_two_idle_hours_give_the_sourced_stall_not_unsourced(self):
        # Both items have creature droppers with spawns, so two hours of
        # stillness is the plain STALLED reason, not STALLED_UNSOURCED.
        cat = ceremony_world()
        reason = questers._broken_reason(
            cat.quest(PREPARATION_FOR_CEREMONY),
            cat.facts[PREPARATION_FOR_CEREMONY],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        self.assertNotEqual(reason, questers.STALLED_UNSOURCED)
        self.assertEqual(
            questers.LEDGER_STALLED,
            questers.ledger_state("broken", reason),
        )


if __name__ == "__main__":
    unittest.main()
