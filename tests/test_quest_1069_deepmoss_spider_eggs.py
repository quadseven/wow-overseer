"""Quest 1069's only starter has a 275-second respawn (#4260)."""

import unittest

import classquest
import questers
from test_questers import (
    BARRENS,
    DUROTAR,
    ORC,
    ended,
    giver,
    mirra,
    quest,
    spawn,
    started,
)

NO_GIVER = "no giver of that quest in reach"


def deepmoss_world():
    # The egg is gameobject loot. Spawn IDs and distances are synthetic.
    eggs = quest(1069, BARRENS, 20, min_level=15, title="Deepmoss Spider Eggs")
    eggs.update(npc_count1=0, item1=5570, item_count1=15)
    return questers.catalogue(
        [eggs],
        [
            dict(giver(1069, role, 101, 3446, 50, 0, map_id=1), respawn=275)
            for role in ("start", "end")
        ],
        [],
        [],
        [started(1069, 3446)],
        [ended(1069, 3446)],
        chest_rows=[{"item": 5570, "entry": 19541}],
        object_rows=[spawn(102, 19541, 90, 0, map_id=1, name="Deepmoss Eggs")],
    )


class DeepmossSpiderEggs(unittest.TestCase):
    def setUp(self):
        self.cat = deepmoss_world()

    def plan(self, zone, age, **state):
        member = mirra(level=20, race=ORC, map_id=1, zone_id=zone, **state)
        tried = [
            questers.Attempt(
                member.name, "take quest:1069", "error", reason=NO_GIVER, age_minutes=m
            )
            for m in (age + 4, age + 3, age)
        ]
        return questers.plan(self.cat, member, questers.Clock(), 0, tried=tried)

    def test_giver_wait_applies_to_travel_and_local_takes(self):
        for zone in (DUROTAR, BARRENS):
            with self.subTest(zone=zone):
                plan = self.plan(zone, 4)
                self.assertEqual(plan.broken, ())
                self.assertIsNone(plan.move)
                self.assertIn("1069", plan.line)
                self.assertIn(NO_GIVER, plan.line)

    def test_the_take_returns_at_five_minutes(self):
        # 275 seconds rounds up to five minutes from the newest refusal.
        for zone in (DUROTAR, BARRENS):
            with self.subTest(zone=zone):
                plan = self.plan(zone, 5)
                self.assertEqual(plan.broken, ())
                self.assertEqual(
                    (plan.move.kind, plan.move.quest), (classquest.TAKE, 1069)
                )
                self.assertEqual(plan.move.spot.entry, 3446)

    def test_a_refused_take_does_not_block_egg_collection_or_hand_in(self):
        for status, expected, entry in (
            (questers.STATUS_INCOMPLETE, classquest.USE, 19541),
            (questers.STATUS_COMPLETE, classquest.TURN_IN, 3446),
        ):
            with self.subTest(status=status):
                plan = self.plan(BARRENS, 1, quest_log={1069: status})
                self.assertEqual(plan.broken, ())
                self.assertEqual(
                    (plan.move.kind, plan.move.spot.entry), (expected, entry)
                )
