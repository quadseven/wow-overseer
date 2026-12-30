"""Rocket Car Parts (quest 1110): an unsourced verdict the world rows no
longer hold, freed for a new try (#4624).

The rows are the world's for quest 1110, as ticket #4624 sorts them:
QuestLevel 31, MinLevel 28, Thousand Needles, thirty of item 5798, which no
creature drops and no quest rewards, and the Rocket Car Rubble chests
(gameobject 19868, a type 3 chest over loot 3215) hold. The world spawns 4 to
11 of each of the six chest entries on Kalimdor; the gameobject rows here are
three of them (guids 16962, 16963, 16990). Creature 4452 gives and ends the
quest. The ledger holds the quest broken for the verdict's older sentence,
"its objectives did not move for 2 hours of play, and no spawned creature is
or drops what it asks for" (the row ticket #4348 gathered): the chests stand
now, so the verdict names a world that no longer is, and the mend lifts the
hold. Quest 8497's row ("requires item 19440, which no creature drops, no
chest holds and no quest hands over; questers cannot buy items from
vendors") still tells the truth, so a quest whose rows still starve keeps its
hold.
"""

import unittest

import classquest
import questers
import questledger
from test_questers import ORC, WARRIOR, ended, giver, mirra, quest, started

ROCKET, THOUSAND_NEEDLES, KALIMDOR = 1110, 400, 1
CAR_PARTS, RUBBLE, GIVER = 5798, 19868, 4452
GIVER_GUID = 60011
GIVER_X, GIVER_Y = -6060.0, -4290.0
# spawn guid, x, y (the world's gameobject rows for entry 19868)
CRATES = (
    (16962, -6151.0, -4225.0),
    (16963, -6179.37, -4264.89),
    (16990, -6055.15, -4286.29),
)
# The ledger's stored sentence for quest 1110, the verdict's older wording.
OLD_STALL = (
    "its objectives did not move for 2 hours of play, and no spawned creature "
    "is or drops what it asks for"
)
MISSING = 9999


def crate(guid, x, y, map_id=KALIMDOR):
    return {
        "guid": guid,
        "entry": RUBBLE,
        "map_id": map_id,
        "x": x,
        "y": y,
        "name": "Rocket Car Rubble",
        "rank": 0,
        "level": 0,
        "z": 100.0,
    }


def rocket_world(crates=CRATES, loot=True):
    row = quest(ROCKET, THOUSAND_NEEDLES, 31, min_level=28, title="Rocket Car Parts")
    row.update(item1=CAR_PARTS, item_count1=30)
    giver_rows = [
        giver(
            ROCKET,
            role,
            GIVER_GUID,
            GIVER,
            GIVER_X,
            GIVER_Y,
            map_id=KALIMDOR,
            name="Giver",
        )
        for role in ("start", "end")
    ]
    return questers.catalogue(
        [row],
        giver_rows,
        [],
        [],
        [started(ROCKET, GIVER)],
        [ended(ROCKET, GIVER)],
        chest_rows=[{"item": CAR_PARTS, "entry": RUBBLE}] if loot else [],
        object_rows=[crate(g, x, y) for g, x, y in crates],
    )


def quester():
    return mirra(
        level=31,
        race=ORC,
        class_id=WARRIOR,
        map_id=KALIMDOR,
        x=GIVER_X,
        y=GIVER_Y,
        zone_id=THOUSAND_NEEDLES,
    )


class RocketCarParts(unittest.TestCase):
    def test_the_chests_stand_so_the_rows_supply_every_part(self):
        quest = rocket_world().quest(ROCKET)
        self.assertFalse(classquest.unmet(quest))
        self.assertTrue(questers._sourced_now(quest))

    def test_open_to_refuses_only_while_the_hold_stands(self):
        cat = rocket_world()
        m = quester()
        self.assertTrue(questers.open_to(cat, m, ROCKET))
        self.assertFalse(questers.open_to(cat, m, ROCKET, broken=frozenset({ROCKET})))
        self.assertFalse(questers.open_to(rocket_world(loot=False), m, ROCKET))

    def test_the_verdict_wordings_the_mend_reads(self):
        self.assertEqual(questers.UNSOURCED_STALL_OLD, OLD_STALL)
        holds = [
            OLD_STALL,
            questers.STALLED_UNSOURCED,
            questledger.format_reason(questledger.BrokenKind.UNSOURCED_ITEM, CAR_PARTS),
            questledger.format_reason(
                questledger.BrokenKind.STALLED_UNSOURCED_ITEM, CAR_PARTS
            ),
        ]
        for reason in holds:
            self.assertTrue(questers._unsourced_hold(reason), reason)
        for reason in (questers.STALLED, questers.SCRIPTED_EVENT):
            self.assertFalse(questers._unsourced_hold(reason), reason)

    def test_the_stale_verdict_is_lifted(self):
        cat = rocket_world()
        reasons = {("Mirra", ROCKET): OLD_STALL}
        self.assertEqual(questers.lifted_unsourced(cat, "Mirra", reasons), {ROCKET})
        self.assertEqual(questers.lifted_unsourced(cat, "Tharn", reasons), frozenset())
        fact = questledger.format_reason(
            questledger.BrokenKind.UNSOURCED_ITEM, CAR_PARTS
        )
        self.assertEqual(
            questers.lifted_unsourced(cat, "Mirra", {("Mirra", ROCKET): fact}),
            {ROCKET},
        )
        self.assertEqual(
            questers.lifted_unsourced(cat, "Mirra", {("Mirra", MISSING): OLD_STALL}),
            frozenset(),
        )

    def test_a_chest_the_rows_name_but_do_not_spawn_is_no_source(self):
        # Quest 2987's shape: the loot row names chest 144064, the world
        # spawns none. The book reads the use, so it is not unmet, but no
        # chest stands for the quester to open, so the hold stays.
        quest = rocket_world(crates=()).quest(ROCKET)
        self.assertFalse(classquest.unmet(quest))
        self.assertFalse(questers._sourced_now(quest))
        self.assertEqual(
            questers.lifted_unsourced(
                rocket_world(crates=()), "Mirra", {("Mirra", ROCKET): OLD_STALL}
            ),
            frozenset(),
        )

    def test_a_quest_the_rows_still_starve_keeps_its_hold(self):
        cat = rocket_world(crates=(), loot=False)
        self.assertEqual(
            questers.lifted_unsourced(cat, "Mirra", {("Mirra", ROCKET): OLD_STALL}),
            frozenset(),
        )

    def test_lifted_the_quester_takes_it_again(self):
        cat = rocket_world()
        m = quester()
        reasons = {("Mirra", ROCKET): OLD_STALL}
        held = {ROCKET: OLD_STALL}
        ledger = {("Mirra", ROCKET): questers.LEDGER_BROKEN}
        known = questers.known_broken("Mirra", held, ledger)
        self.assertIsNone(questers.plan(cat, m, questers.Clock(), 0.0, known).move)
        # The bridge's lift loop, verbatim: the hold pops and the ledger read
        # downgrades, so the quest is no longer held broken.
        for qid in questers.lifted_unsourced(cat, "Mirra", reasons):
            held.pop(qid, None)
            ledger[("Mirra", qid)] = questers.LEDGER_STALLED
        known = questers.known_broken("Mirra", held, ledger)
        p = questers.plan(cat, m, questers.Clock(), 0.0, known)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, ROCKET))
        self.assertEqual(p.move.spot.guid, GIVER_GUID)


if __name__ == "__main__":
    unittest.main()
