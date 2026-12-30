"""Quest 3883 Alien Ecology: the provided vial works at the hive hatchery.

The world rows were read from the dev realm on 2026-12-29. The level 52
Un'Goro Crater quest (MinLevel 48) requires one Hive Wall Sample (item 11131)
and its StartItem is the Unused Scraping Vial (item 11132), whose on-use spell
is 13630. No creature drops the sample. The Gorishi Hive Hatchery (gameobject
174793) is a spell-focus object of focus 463, with one spawn (guid 50381) at
(-8071.3, -1268.3) on map 1. Hol'anyee Marshal (creature 9271, spawn 23718)
gives and ends the quest at (-6145.24, -1090.56) on map 1.

The spell's focus is in the client data, not a world database condition, so the
book names the item-to-focus pair as it does the other such items. With that
pair the provided vial has a real use and the sample is no longer unsourced.
"""

import dataclasses
import unittest

import classquest
import questers
from test_questers import ended, giver, mirra, quest, started

QUEST = 3883
UN_GORO = 490
SAMPLE, VIAL = 11131, 11132
FOCUS = 463
HATCHERY, HATCHERY_GUID = 174793, 50381
GIVER, GIVER_GUID = 9271, 23718
GIVER_AT = (-6145.24, -1090.56)
HATCHERY_AT = (-8071.3, -1268.3)


def alien_ecology_world():
    row = quest(QUEST, UN_GORO, 52, min_level=48, title="Alien Ecology")
    row.update(item1=SAMPLE, item_count1=1, provided0=VIAL)
    hatchery = {
        "guid": HATCHERY_GUID,
        "entry": HATCHERY,
        "map_id": 1,
        "x": HATCHERY_AT[0],
        "y": HATCHERY_AT[1],
        "z": -330.911,
        "name": "Gorishi Hive Hatchery",
        "rank": 0,
        "level": 0,
        "creature": False,
    }
    return questers.catalogue(
        [row],
        [
            giver(
                QUEST,
                role,
                GIVER_GUID,
                GIVER,
                GIVER_AT[0],
                GIVER_AT[1],
                map_id=1,
                name="Hol'anyee Marshal",
            )
            for role in ("start", "end")
        ],
        [],
        [],
        [started(QUEST, GIVER)],
        [ended(QUEST, GIVER)],
        object_rows=[hatchery],
        focus_rows=[{"focus": FOCUS, "entry": HATCHERY}],
    )


def quester(**over):
    base = dict(
        level=52,
        map_id=1,
        x=GIVER_AT[0],
        y=GIVER_AT[1],
        zone_id=UN_GORO,
        quests_done=frozenset(),
    )
    base.update(over)
    return mirra(**base)


def holder(**over):
    base = dict(
        quest_log={QUEST: questers.STATUS_INCOMPLETE},
        quest_progress={QUEST: 0},
        quest_item_objectives={QUEST: {SAMPLE: 0}},
        carried=frozenset({VIAL}),
    )
    base.update(over)
    return quester(**base)


class AlienEcology(unittest.TestCase):
    def test_the_provided_vial_is_used_at_the_spawned_hatchery(self):
        row = alien_ecology_world().quest(QUEST)
        self.assertEqual(row.provided, (VIAL,))
        (use,) = row.uses
        self.assertEqual(
            (use.verb, use.item, use.targets, use.provided),
            (classquest.USE_HERE, VIAL, (HATCHERY,), True),
        )
        self.assertEqual([spot.guid for spot in use.spots], [HATCHERY_GUID])
        self.assertEqual(classquest.unsourced_items(row), ())

    def test_the_quest_is_taken_from_the_real_giver(self):
        plan = questers.plan(alien_ecology_world(), quester(), questers.Clock(), 0.0)
        self.assertEqual((plan.move.kind, plan.move.quest), (classquest.TAKE, QUEST))
        self.assertEqual(plan.move.spot.guid, GIVER_GUID)

    def test_the_holder_walks_to_the_hatchery_and_uses_the_vial(self):
        cat = alien_ecology_world()
        member = holder()
        plan = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual((plan.move.kind, plan.move.quest), (classquest.USE, QUEST))
        self.assertEqual(plan.move.spot.guid, HATCHERY_GUID)
        step = questers.step_for(member, plan.move, 0, cat.quest(QUEST))
        self.assertEqual(
            [row.command for row in step.rows], ["use-item-here item:11132"]
        )

    def test_the_sample_is_not_reported_unsourced(self):
        cat = alien_ecology_world()
        reason = questers._broken_reason(
            cat.quest(QUEST),
            cat.facts[QUEST],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)

    def test_the_spawned_use_lifts_the_old_unsourced_ledger_hold(self):
        reasons = {("Mirra", QUEST): questers.STALLED_UNSOURCED}
        lifted = questers.lifted_unsourced(alien_ecology_world(), "Mirra", reasons)
        self.assertEqual(lifted, frozenset({QUEST}))

    def test_an_unrelated_gameobject_objective_is_not_an_item_source(self):
        row = alien_ecology_world().quest(QUEST)
        objective = classquest.Use(
            classquest.USE_OBJECT,
            item=0,
            targets=(HATCHERY,),
            spots=row.uses[0].spots,
        )
        row = dataclasses.replace(row, uses=(objective,))
        self.assertFalse(questers._spawned_use(row))

    def test_the_collected_sample_is_handed_in(self):
        member = holder(
            quest_log={QUEST: questers.STATUS_COMPLETE},
            quest_progress={QUEST: 1},
            quest_item_objectives={QUEST: {SAMPLE: 1}},
        )
        plan = questers.plan(alien_ecology_world(), member, questers.Clock(), 0.0)
        self.assertEqual((plan.move.kind, plan.move.quest), (classquest.TURN_IN, QUEST))
        self.assertEqual(plan.move.spot.guid, GIVER_GUID)


if __name__ == "__main__":
    unittest.main()
