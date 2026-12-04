"""Quest 794 Burning Blade Medallion: a quester can finish it given the
world rows the ticket names.

The ticket's world rows: QuestLevel 5, MinLevel 1; required item 4859 x1,
dropped by creature entry 3183.

The stored take refusals ("no giver of that quest in reach", "not eligible (level, race, class, prerequisite or exclusive group)") are not
per-quest blockers: the quest is item-only and its one required item has a
creature dropper with a spawn, so it has a huntable objective and a plain
hand-in when the quester holds the item. The ticket names no giver, ender,
zone or spawn rows; the fixture giver and spawn below are fixture-only, in
the same shape the questers' GIVERS_SQL and SPAWNS_SQL reads, and the
fixture zone 9990 stands in for the zone the ticket leaves out.

No quest-id-keyed reason string applies; matching tests in this repo pin the
objective and the hand-in, not an id.
"""

import unittest

import classquest
import questers
from test_questers import HUMAN, PRIEST, giver, mirra, quest, spawn, world

BURNING_BLADE_MEDALLION = 794
ITEM = 4859
DROPPER = 3183
ZONE = 9990
FIXTURE_GIVER = 9794
FIXTURE_SPAWN = 7001
FIXTURE_GIVER_NAME = "Burning Blade Medallion"


def burning_blade_world():
    row = quest(
        BURNING_BLADE_MEDALLION,
        ZONE,
        5,
        min_level=1,
        title=FIXTURE_GIVER_NAME,
    )
    row.update(
        item1=ITEM,
        item_count1=1,
    )
    spawns = [spawn(FIXTURE_SPAWN, DROPPER, 100.0, 0.0, level=5)]
    loot = [{"item": ITEM, "entry": DROPPER}]
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(
                BURNING_BLADE_MEDALLION, "start", FIXTURE_GIVER, FIXTURE_GIVER, 0.0, 0.0
            ),
            giver(
                BURNING_BLADE_MEDALLION, "end", FIXTURE_GIVER, FIXTURE_GIVER, 0.0, 0.0
            ),
        ],
        extra_spawns=spawns,
        extra_loot=loot,
    )


def holder(status=questers.STATUS_INCOMPLETE, have=0):
    return mirra(
        name="Grakk",
        level=5,
        race=HUMAN,
        class_id=PRIEST,
        zone_id=ZONE,
        x=0.0,
        y=0.0,
        quest_log={BURNING_BLADE_MEDALLION: status},
        quest_progress={BURNING_BLADE_MEDALLION: have},
        quest_item_objectives={BURNING_BLADE_MEDALLION: {ITEM: have}},
    )


class CanFinishBurningBladeMedallion(unittest.TestCase):
    def test_the_catalogue_keeps_the_item_and_its_dropper(self):
        cat = burning_blade_world().quest(BURNING_BLADE_MEDALLION)

        self.assertEqual(cat.items, ((ITEM, 1),))
        self.assertEqual(cat.drops, ((ITEM, DROPPER),))
        self.assertEqual({field.entry for field in cat.fields}, {DROPPER})

    def test_the_quest_is_open_to_a_fresh_quester(self):
        cat = burning_blade_world()
        fresh = questers.Member(
            **{
                **holder(status=questers.STATUS_INCOMPLETE, have=0).__dict__,
                "quest_log": {},
                "quest_progress": {},
                "quest_item_objectives": {},
            }
        )
        self.assertTrue(questers.open_to(cat, fresh, BURNING_BLADE_MEDALLION))

    def test_it_takes_as_a_fresh_quester(self):
        cat = burning_blade_world()
        fresh = questers.Member(
            **{
                **holder().__dict__,
                "quest_log": {},
                "quest_progress": {},
                "quest_item_objectives": {},
            }
        )
        move = questers.plan(cat, fresh, questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest),
            (classquest.TAKE, BURNING_BLADE_MEDALLION),
        )

    def test_it_hunts_the_dropper_of_the_short_item(self):
        cat = burning_blade_world()
        move = questers.plan(cat, holder(), questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest),
            (classquest.HUNT, BURNING_BLADE_MEDALLION),
        )
        self.assertEqual(move.spot.entry, DROPPER)

    def test_it_hands_in_when_the_item_is_held(self):
        cat = burning_blade_world()
        member = holder(status=questers.STATUS_COMPLETE, have=1)
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest),
            (classquest.TURN_IN, BURNING_BLADE_MEDALLION),
        )

    def test_stored_take_refusals_do_not_hold_the_quest_broken(self):
        # The stored rows explain the refusal ("no giver of that quest in
        # reach", "not eligible ...") but this quest is finishable given the
        # world rows, so a stored refusal is a stall, not a broken quest.
        cat = burning_blade_world()
        ledger = {
            ("Grakk", BURNING_BLADE_MEDALLION): questers.ledger_state(
                questers.LEDGER_BROKEN,
                questers.REFUSED_TAKE + ": no giver of that quest in reach",
            )
        }
        held = questers.known_broken("Grakk", {}, ledger)
        self.assertEqual(held, frozenset())
        move = questers.plan(cat, holder(), questers.Clock(), 0.0, broken=held).move
        self.assertEqual(
            (move.kind, move.quest),
            (classquest.HUNT, BURNING_BLADE_MEDALLION),
        )

    def test_two_idle_hours_give_the_sourced_stall_not_unsourced(self):
        # The item has a creature dropper with a spawn, so two hours of
        # stillness is the plain STALLED reason, not STALLED_UNSOURCED.
        cat = burning_blade_world()
        reason = questers._broken_reason(
            cat.quest(BURNING_BLADE_MEDALLION),
            cat.facts[BURNING_BLADE_MEDALLION],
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
