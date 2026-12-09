"""Quest 896, Miner's Fortune: the planner offers it to a quester in its band.

The ticket's world rows say The Barrens, QuestLevel 18, MinLevel 13, and item
5097 x1 (Cats Eye Emerald) dropped by creature entries 3283, 3286 and 9336.
The ticket's stored take refusal ("no giver of that quest in reach") is one
attempt of one quester; it predates the module's walk to a giver that is out of
reach, and the rows do not say why the lookup found no giver.

This fixture carries the ticket's rows with one spawn of each dropper and one
static giver and ender, and shows the planner path with nothing in the way: a
quester at level 15 to 22 is offered it, takes it, hunts a creature that drops
the item, and hands it in. The band is QuestLevel less levelroute.ABOVE up to
QuestLevel plus WORTH_BELOW; the ticket's MinLevel 13 is the game's floor, and
a quester at 13 or 14 waits. It also shows why no one is offered it today: the
live questers are all above the band, and the questers leave a quest more than
WORTH_BELOW levels under them (`questers.under_worth`).
Guids, entries of the giver and ender, and coordinates are fixture-only. No
cause is keyed on the quest id: the lane cannot read the live world, and such
strings have claimed causes the world database contradicts (#1953). The live
proof (a completed ledger row from a quester at level 13 to 22) is the
ticket's own Proof read.
"""

import unittest

from test_questers import giver, mirra, quest, spawn, world

import classquest
import levelroute
import questers

QID = 896
BARRENS = 17
KALIMDOR = 1
LEVEL, MIN_LEVEL = 18, 13
EMERALD = 5097
DROPPERS = (3283, 3286, 9336)
GIVER_ENTRY, GIVER_GUID = 93896, 92896
GIVER_AT = (300.0, 0.0)
# The base world's own quests, done, so the plan is about the quest under test.
OTHERS = frozenset({1, 2, 3, 4, 5, 6, 7, 20, 21, 30, 31})


def fortune_world():
    row = quest(QID, BARRENS, LEVEL, min_level=MIN_LEVEL, title="Miner's Fortune")
    row.update(item1=EMERALD, item_count1=1)
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(QID, "start", GIVER_GUID, GIVER_ENTRY, *GIVER_AT, map_id=KALIMDOR),
            giver(QID, "end", GIVER_GUID, GIVER_ENTRY, *GIVER_AT, map_id=KALIMDOR),
        ],
        extra_spawns=[
            spawn(8960 + i, e, 100.0 + 30.0 * i, 0.0, level=LEVEL, map_id=KALIMDOR)
            for i, e in enumerate(DROPPERS)
        ],
        extra_loot=[{"item": EMERALD, "entry": e} for e in DROPPERS],
    )


def quester(level=LEVEL, status=None, **kw):
    base = {
        "level": level,
        "map_id": KALIMDOR,
        "zone_id": BARRENS,
        "x": GIVER_AT[0],
        "y": GIVER_AT[1],
        "quests_done": OTHERS,
        "quest_log": {} if status is None else {QID: status},
    }
    base.update(kw)
    return mirra(**base)


class MinersFortuneFromItsWorldRows(unittest.TestCase):
    def setUp(self):
        self.cat = fortune_world()

    def test_the_catalogue_reads_the_item_and_its_ticket_droppers(self):
        row = self.cat.quest(QID)
        self.assertEqual(row.items, ((EMERALD, 1),))
        self.assertEqual({e for i, e in row.drops if i == EMERALD}, set(DROPPERS))
        self.assertEqual(self.cat.facts[QID].level, LEVEL)
        self.assertEqual(row.min_level, MIN_LEVEL)

    def test_it_is_not_a_group_s_quest(self):
        self.assertFalse(classquest._elite_only(self.cat.quest(QID)))

    def test_a_quester_at_its_level_is_offered_it_and_takes_it(self):
        member = quester()
        self.assertTrue(questers.open_to(self.cat, member, QID))
        move = questers.plan(self.cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TAKE, QID))

    def test_the_band_runs_from_above_under_it_to_worth_below_over_it(self):
        low, top = LEVEL - levelroute.ABOVE, LEVEL + questers.WORTH_BELOW
        self.assertGreaterEqual(low, MIN_LEVEL)
        for level in (low, LEVEL, top):
            with self.subTest(level=level):
                self.assertTrue(questers.open_to(self.cat, quester(level), QID))
        for level in (low - 1, top + 1):
            with self.subTest(level=level):
                self.assertFalse(questers.open_to(self.cat, quester(level), QID))

    def test_a_quester_one_level_past_the_band_is_not_offered_it(self):
        member = quester(LEVEL + questers.WORTH_BELOW + 1)
        self.assertTrue(questers.under_worth(member, self.cat.facts[QID]))
        self.assertNotIn(QID, questers.in_reach(self.cat, member, BARRENS))

    def test_a_quester_at_the_minimum_level_waits_until_it_is_in_reach_of_it(self):
        # MinLevel 13 is the game's floor; the quester takes a quest only
        # levelroute.ABOVE levels over it, so the first offer is at 15.
        member = quester(MIN_LEVEL)
        self.assertFalse(questers.open_to(self.cat, member, QID))

    def test_a_quester_in_the_band_is_offered_it_in_reach(self):
        self.assertIn(QID, questers.in_reach(self.cat, quester(), BARRENS))

    def test_a_quester_holding_it_hunts_a_creature_that_drops_the_emerald(self):
        member = quester(status=questers.STATUS_INCOMPLETE)
        move = questers.plan(self.cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, QID))
        self.assertIn(move.spot.entry, DROPPERS)

    def test_a_quester_with_it_complete_hands_it_in(self):
        member = quester(status=questers.STATUS_COMPLETE)
        move = questers.plan(self.cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, QID))

    def test_a_stall_in_the_ledger_is_one_attempt_not_a_fact_about_the_quest(self):
        reason = questers._broken_reason(
            self.cat.quest(QID),
            self.cat.facts[QID],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        state = questers.ledger_state("broken", reason)
        self.assertEqual(state, questers.LEDGER_STALLED)
        held = questers.known_broken("Mirra", {}, {("Mirra", QID): state})
        self.assertEqual(held, frozenset())


if __name__ == "__main__":
    unittest.main()
