"""Rite of Vision (quest 771, Mulgore, level 7): a take refused as already in
the quest log is a log-state observation, not a broken quest.

The world rows name Well Stone (item 4808, x2) and Ambercorn (item 4809, x2)
from gameobject loot entries 2910 and 2912, so the quester opens chests for
them. A take the world refused because it thought the quest was already in the
quest log says nothing about whether the objectives can be completed; the
quester must be able to take it again and finish it."""

import unittest

import classquest
import questers
from test_questers import giver, quest, spawn

TAUREN, WARRIOR = 6, 1

MULGORE = 215
RITE_OF_VISION = 771
WELL_STONE = 4808
AMBERCORN = 4809
WELL_STONE_CHEST = 2910
AMBERCORN_CHEST = 2912
GIVER = 9002


def rite_of_vision_world():
    row = quest(
        RITE_OF_VISION,
        MULGORE,
        7,
        min_level=3,
        title="Rite of Vision",
    )
    row.update(
        item1=WELL_STONE,
        item_count1=2,
        item2=AMBERCORN,
        item_count2=2,
    )
    giver_rows = [
        giver(RITE_OF_VISION, "start", 9901, GIVER, 100.0, 0.0, map_id=0),
        giver(RITE_OF_VISION, "end", 9901, GIVER, 100.0, 0.0, map_id=0),
    ]
    chest_rows = [
        {"item": WELL_STONE, "entry": WELL_STONE_CHEST},
        {"item": AMBERCORN, "entry": AMBERCORN_CHEST},
    ]
    object_rows = [
        spawn(9990, WELL_STONE_CHEST, 100.0, 0.0, map_id=0),
        spawn(9991, AMBERCORN_CHEST, 200.0, 0.0, map_id=0),
    ]
    return questers.catalogue(
        [row],
        giver_rows,
        [],  # no creature spawns
        [],  # no creature loot
        [{"quest": RITE_OF_VISION, "kind": "creature", "entry": GIVER}],
        [{"quest": RITE_OF_VISION, "kind": "creature", "entry": GIVER}],
        chest_rows=chest_rows,
        object_rows=object_rows,
    )


def holder(**kw):
    base = dict(
        name="Hulani",
        level=7,
        race=TAUREN,
        class_id=WARRIOR,
        zone_id=MULGORE,
        map_id=0,
        x=10.0,
        y=0.0,
        online=True,
        quest_log={},
        quests_done=frozenset(),
    )
    base.update(kw)
    return questers.Member(**base)


class RiteOfVisionTakeRefusedForLogState(unittest.TestCase):
    def test_a_take_refused_as_already_in_the_log_is_not_broken(self):
        cat = rite_of_vision_world()
        member = holder()
        # The world once refused the take as "already in the quest log": a
        # log-state observation, not a fact the quest cannot be finished.
        tried = [
            questers.Attempt(
                "Hulani",
                "take quest:%d" % RITE_OF_VISION,
                "refused",
                reason="already in the quest log",
                age_minutes=10,
            )
        ]
        plan = questers.plan(cat, member, questers.Clock(), 0.0, tried=tried)
        self.assertIsNone(plan.move)
        self.assertEqual([b.quest for b in plan.broken], [])

    def test_the_quest_is_taken_again_and_can_be_finished(self):
        cat = rite_of_vision_world()
        member = holder()
        plan = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual((plan.move.kind, plan.move.quest), (classquest.TAKE, RITE_OF_VISION))

        # The take went through: the quest is in the log, incomplete.
        taken = questers.Member(
            **{
                **member.__dict__,
                "quest_log": {RITE_OF_VISION: questers.STATUS_INCOMPLETE},
                "quest_item_objectives": {
                    RITE_OF_VISION: {WELL_STONE: 0, AMBERCORN: 0}
                },
            }
        )
        worked = questers.plan(cat, taken, questers.Clock(), 0.0)
        self.assertEqual((worked.move.kind, worked.move.quest), (classquest.USE, RITE_OF_VISION))

        completed = questers.Member(
            **{
                **taken.__dict__,
                "quest_progress": {RITE_OF_VISION: 4},
                "quest_item_objectives": {
                    RITE_OF_VISION: {WELL_STONE: 2, AMBERCORN: 2}
                },
            }
        )
        hand_in = questers.plan(cat, completed, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest), (classquest.TURN_IN, RITE_OF_VISION)
        )


if __name__ == "__main__":
    unittest.main()
