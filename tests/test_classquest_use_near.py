"""Class-quest USE_OBJECT and USE_HERE walks end inside interaction reach.

On the live realm on 2026-12-30, Dakk walked to Wickerman Effigy
(gameobject:22150, entry 181672) for Call of Fire (9467) four times in a row
without `near:`, stopped at SPAWN_WALK_ARRIVE_YARDS (20 yards), and failed
`use-gameobject 181672` every time with "the target is too far to use the item
or object". The First Trial's Gilded Brazier (181956) and every other
class-quest USE_OBJECT / plain-focus USE_HERE walk went through the same
`_class_spot` without `near:`, even though `_use_in_reach` and `questers.py`
already require `classquest.USE_NEAR` (4 yards).
"""

import unittest

import classquest
import guildjobs
from test_classquest_first_trial import (
    BRAZIER,
    BRAZIER_SPAWN,
    EASTERN,
    TRIAL,
    paladin,
    trials,
)
from test_classquest_use import giver, qrow, spawn

OUTLAND = 530
SHAMAN = 7
DRAENEI = 11
CALL_OF_FIRE = 9467
NEXT_SHAMAN = 9468
REWARD_SPELL = 99998
EFFIGY_ENTRY = 181672
EFFIGY_GUID = 22150
GIVER = dict(spawn(61720, 17219, -4900.0, -10900.0, "Sulaa", OUTLAND))
EFFIGY_SPAWN = spawn(
    EFFIGY_GUID, EFFIGY_ENTRY, -4986.0, -10982.0, "Wickerman Effigy", OUTLAND
)


def call_of_fire_book():
    return classquest.build(
        quest_rows=[
            qrow(
                CALL_OF_FIRE,
                "Call of Fire",
                sort=-141,
                classes=1 << (SHAMAN - 1),
                races=1 << (DRAENEI - 1),
                min_level=10,
                npc1=-EFFIGY_ENTRY,
                npc_count1=1,
            ),
            qrow(
                NEXT_SHAMAN,
                "Call of Fire Next",
                sort=-141,
                classes=1 << (SHAMAN - 1),
                races=1 << (DRAENEI - 1),
                min_level=10,
                prev=CALL_OF_FIRE,
                reward=REWARD_SPELL,
                display=REWARD_SPELL,
            ),
        ],
        giver_rows=[
            giver(q, role, GIVER)
            for q in (CALL_OF_FIRE, NEXT_SHAMAN)
            for role in ("start", "end")
        ],
        spawn_rows=[],
        loot_rows=[],
        object_rows=[EFFIGY_SPAWN],
    )


def dakk(**over):
    base = dict(
        name="Dakk",
        guild="Cave",
        role=guildjobs.RAIDER,
        level=60,
        class_id=SHAMAN,
        race=DRAENEI,
        online=True,
        map_id=OUTLAND,
        x=-4900.0,
        y=-10900.0,
        zone_id=3524,
        eligible=True,
        quest_log={CALL_OF_FIRE: 3},
    )
    base.update(over)
    return guildjobs.Member(**base)


class ClassUseNearTests(unittest.TestCase):
    def test_dakk_use_gameobject_walk_requests_use_near(self):
        step, _doing, _note = guildjobs.class_step(
            dakk(), call_of_fire_book(), [], 20000
        )
        self.assertIsNotNone(step)
        self.assertIsNotNone(step.walk)
        self.assertEqual(
            step.walk.command,
            "walk-to-spawn gameobject:%d near:%d max:20000"
            % (EFFIGY_GUID, int(classquest.USE_NEAR)),
        )
        self.assertEqual(step.rows[0].command, "use-gameobject %d" % EFFIGY_ENTRY)

    def test_first_trial_brazier_walk_requests_use_near_on_direct_step(self):
        step, _doing, _note = guildjobs.class_step(paladin(), trials(), [], 5000)
        self.assertIsNotNone(step)
        self.assertIsNotNone(step.walk)
        self.assertEqual(
            step.walk.command,
            "walk-to-spawn gameobject:%d near:%d max:5000"
            % (BRAZIER_SPAWN["guid"], int(classquest.USE_NEAR)),
        )
        self.assertEqual(step.rows[0].command, "use-gameobject %d" % BRAZIER)

    def test_first_trial_brazier_walk_requests_use_near_after_orb_and_take(self):
        expected_walk = "walk-to-spawn gameobject:%d near:%d max:5000" % (
            BRAZIER_SPAWN["guid"],
            int(classquest.USE_NEAR),
        )
        # Returning through the orb while already holding 9678.
        returning = paladin(map_id=EASTERN, x=1900.0, y=250.0, quest_log={TRIAL: 3})
        step_ret = guildjobs.class_step(returning, trials(), [], 5000)[0]
        self.assertEqual(
            [r.command for r in step_ret.rows],
            [guildjobs.ISLE_CLICK, expected_walk, "use-gameobject %d" % BRAZIER],
        )
        # Taking 9678 on map 530 and immediately walking to the brazier.
        taking = paladin(quest_log={})
        step_take = guildjobs.class_step(taking, trials(), [], 5000)[0]
        self.assertEqual(
            [r.command for r in step_take.rows],
            ["take quest:%d" % TRIAL, expected_walk, "use-gameobject %d" % BRAZIER],
        )

    def test_plain_use_here_focus_gets_use_near_while_explicit_near_is_kept(self):
        # Plain USE_HERE at a focus gameobject with near=0 gets USE_NEAR.
        plain_spot = classquest.Spawn(
            guid=129401, entry=191748, map_id=609, x=2400.0, y=-5600.0, name="Runeforge"
        )
        plain_move = classquest.Move(
            kind=classquest.USE,
            quest=12842,
            said="use",
            why="test",
            spot=plain_spot,
            use=classquest.Use(classquest.USE_HERE, 38607, 1, (191748,), (plain_spot,)),
        )
        self.assertEqual(
            guildjobs._class_spot(plain_move).near, int(classquest.USE_NEAR)
        )

        # Explicit spot.near (e.g. CAST_MAINHAND near=8, SCRIPTED_FOCI near=1) is kept.
        scripted_spot = classquest.Spawn(
            guid=14384,
            entry=6168,
            map_id=1,
            x=-100.0,
            y=-200.0,
            name="Circle",
            near=1,
            creature=True,
        )
        scripted_move = classquest.Move(
            kind=classquest.USE,
            quest=1795,
            said="use",
            why="test",
            spot=scripted_spot,
            use=classquest.Use(classquest.USE_HERE, 6999, 1, (6168,), (scripted_spot,)),
        )
        self.assertEqual(guildjobs._class_spot(scripted_move).near, 1)


if __name__ == "__main__":
    unittest.main()
