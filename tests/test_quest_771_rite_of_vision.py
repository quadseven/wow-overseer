"""Quest 771 Rite of Vision: a quester can finish it from the world's own rows.

The ticket's world rows: QuestLevel 7, MinLevel 3, Mulgore, previous quest 767,
required items 4808 x2 (Well Stone) and 4809 x2 (Ambercorn), each from gameobject
loot entries 2910 and 2912. These are chests: the catalogue reads the chest loot
(classquest.CHEST_SQL) and the chest spawns (classquest.OBJECT_SPAWNS_SQL), and
the quester opens the chests to collect each item, then hands the quest in.

The ticket lists no giver, ender or spawn rows; the zone and the fixture entries
below are fixture-only, in the same shape the questers' reads expect.

No quest-id-keyed reason string applies; matching tests pin the chest, the item
count and the hand-in, not an id.
"""

import unittest

import classquest
import questers
from test_questers import ended, giver, mirra, quest

MULGORE = 215
RITE_OF_VISION = 771
PREVIOUS = 767
WELL_STONE = 4808
AMBERCORN = 4809
WELL_STONE_CHEST = 2910
AMBERCORN_CHEST = 2912
# Fixture-only entries: the ticket does not include the giver, ender or spawn rows.
GIVER = 9002
ENDER = 9003


def rite_of_vision_world():
    row = quest(
        RITE_OF_VISION,
        MULGORE,
        7,
        min_level=3,
        prev=PREVIOUS,
        title="Rite of Vision",
    )
    row.update(
        item1=WELL_STONE,
        item_count1=2,
        item2=AMBERCORN,
        item_count2=2,
    )
    giver_rows = [
        giver(RITE_OF_VISION, "start", 9771, GIVER, 0.0, 0.0),
        giver(RITE_OF_VISION, "end", 9772, ENDER, 0.0, 0.0),
    ]
    chest_rows = [
        {"item": WELL_STONE, "entry": WELL_STONE_CHEST},
        {"item": AMBERCORN, "entry": AMBERCORN_CHEST},
    ]
    object_rows = [
        {"guid": 9770, "entry": WELL_STONE_CHEST, "map_id": 0, "x": 100.0, "y": 0.0,
         "name": "Well Stone Chest", "rank": 0, "level": 0, "z": 5.0},
        {"guid": 9773, "entry": AMBERCORN_CHEST, "map_id": 0, "x": 200.0, "y": 0.0,
         "name": "Ambercorn Chest", "rank": 0, "level": 0, "z": 5.0},
    ]
    return questers.catalogue(
        [row],
        giver_rows,
        [],  # no creature spawns
        [],  # no creature loot
        [{"quest": RITE_OF_VISION, "kind": "creature", "entry": GIVER}],
        [ended(RITE_OF_VISION, ENDER)],
        chest_rows=chest_rows,
        object_rows=object_rows,
    )


def fresh_member(**kw):
    base = dict(
        name="Hulani",
        level=7,
        zone_id=MULGORE,
        map_id=0,
        x=0.0,
        y=0.0,
        quests_done=frozenset({PREVIOUS}),
        quest_log={},
    )
    base.update(kw)
    return mirra(**base)


def holder(well=0, amber=0, status=questers.STATUS_INCOMPLETE):
    return mirra(
        name="Hulani",
        level=7,
        zone_id=MULGORE,
        map_id=0,
        x=0.0,
        y=0.0,
        quests_done=frozenset({PREVIOUS}),
        quest_log={RITE_OF_VISION: status},
        quest_progress={RITE_OF_VISION: well + amber},
        quest_item_objectives={
            RITE_OF_VISION: {WELL_STONE: well, AMBERCORN: amber}
        },
    )


class CanFinishRiteOfVision(unittest.TestCase):
    def test_the_catalogue_keeps_the_required_items_and_their_chests(self):
        cat = rite_of_vision_world()
        quest771 = cat.quest(RITE_OF_VISION)

        self.assertEqual(
            quest771.items,
            ((WELL_STONE, 2), (AMBERCORN, 2)),
        )
        self.assertEqual(
            {use.item for use in quest771.uses if use.verb == classquest.USE_OBJECT},
            {WELL_STONE, AMBERCORN},
        )
        self.assertTrue(questers._chested(quest771))

    def test_the_quest_is_open_to_a_fresh_quester(self):
        cat = rite_of_vision_world()
        self.assertTrue(questers.open_to(cat, fresh_member(), RITE_OF_VISION))

    def test_it_opens_the_nearest_chest_for_a_short_item(self):
        cat = rite_of_vision_world()
        move = questers.plan(cat, holder(), questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.USE, RITE_OF_VISION))
        self.assertIsInstance(move.use, classquest.Use)
        self.assertIn(move.use.item, (WELL_STONE, AMBERCORN))
        self.assertIn(move.spot.entry, (WELL_STONE_CHEST, AMBERCORN_CHEST))
        step = questers.step_for(holder(), move, 0, cat.quest(RITE_OF_VISION))
        self.assertEqual(
            step.rows[0].command, "use-gameobject %d" % int(move.spot.entry)
        )

    def test_it_hands_in_when_both_items_are_held(self):
        cat = rite_of_vision_world()
        member = holder(
            well=2, amber=2, status=questers.STATUS_COMPLETE
        )
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest), (classquest.TURN_IN, RITE_OF_VISION)
        )

    def test_a_stored_stall_does_not_hold_the_quest_from_its_chests(self):
        cat = rite_of_vision_world()
        ledger = {
            ("Hulani", RITE_OF_VISION): questers.ledger_state(
                questers.LEDGER_BROKEN, questers.STALLED
            )
        }
        held = questers.known_broken("Hulani", {}, ledger)
        plan = questers.plan(cat, holder(), questers.Clock(), 0.0, broken=held)
        self.assertEqual(plan.move.kind, classquest.USE)
        self.assertEqual(plan.move.quest, RITE_OF_VISION)

    def test_two_idle_hours_give_the_sourced_stall_not_unsourced(self):
        # Both items have chests with spawns, so two hours of stillness is the
        # plain STALLED reason, not STALLED_UNSOURCED: each required item has a
        # source the quester can work.
        cat = rite_of_vision_world()
        reason = questers._broken_reason(
            cat.quest(RITE_OF_VISION),
            cat.facts[RITE_OF_VISION],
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
