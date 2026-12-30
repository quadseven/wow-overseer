"""Call of Fire (1526) and repeatable Fire Sapta (1464) recovery.

Minor Manifestation of Fire (creature 5893, spawn 170 on map 1) is invisible
until the shaman drinks Fire Sapta (item 6636, spell 8898). A shaman holding
1526 without a Fire Sapta recovers one from Telf Joolam (creature 5900, spawn
3381 on map 1) via repeatable quest 1464 ("Fire Sapta"), which must still run
even when 1464 is already in quests_done. Turning in 1526 at the Brazier of the
Dormant Flame (gameobject 61934, spawn 12353) immediately takes 1527.
Names here are invented.
"""

import unittest

import classhunt
import classquest
import guildjobs
from test_classquest import (
    KALIMDOR,
    class_plan,
    class_steps,
    qrow,
    who,
)

SHAMAN = 7
SHAMAN_SORT = -82
FIRE_TOTEM_SPELL = 8181

TELF_JOOLAM = {
    "guid": 3381,
    "entry": 5900,
    "map_id": KALIMDOR,
    "x": -269.97,
    "y": -4000.87,
    "name": "Telf Joolam",
    "enemy_group": 0,
}
MANIFESTATION = {
    "guid": 170,
    "entry": 5893,
    "map_id": KALIMDOR,
    "x": -246.26,
    "y": -4009.98,
    "name": "Minor Manifestation of Fire",
    "enemy_group": 0,
}
BRAZIER = {
    "guid": 12353,
    "entry": 61934,
    "kind": "gameobject",
    "map_id": KALIMDOR,
    "x": -243.77,
    "y": -4022.4,
    "name": "Brazier of the Dormant Flame",
    "enemy_group": 0,
}
KRANAL_FISS = {
    "guid": 13174,
    "entry": 5907,
    "map_id": KALIMDOR,
    "x": 268.90,
    "y": -3055.15,
    "name": "Kranal Fiss",
    "enemy_group": 0,
}


def call_of_fire_book():
    quests = [
        qrow(
            1526,
            "Call of Fire",
            sort=SHAMAN_SORT,
            min_level=10,
            reward=0,
            item1=6653,
            item_count1=1,
            item2=6655,
            item_count2=1,
            start_item=6653,
        ),
        qrow(
            1527,
            "Call of Fire",
            sort=SHAMAN_SORT,
            min_level=10,
            prev=1526,
            reward=FIRE_TOTEM_SPELL,
            item1=6654,
            item_count1=1,
            start_item=6654,
        ),
    ]
    giver_rows = [
        {"quest": 1526, "role": "start", **TELF_JOOLAM},
        {"quest": 1526, "role": "end", **BRAZIER},
        {"quest": 1527, "role": "start", **BRAZIER},
        {"quest": 1527, "role": "end", **KRANAL_FISS},
    ]
    loot_rows = [
        {"item": 6655, "entry": 5893, "chance": 100.0},
    ]
    spawn_rows = [MANIFESTATION]
    return classquest.build(
        quest_rows=quests,
        giver_rows=giver_rows,
        loot_rows=loot_rows,
        spawn_rows=spawn_rows,
    )


def _shaman(name="Zugflame", *, items=None, **kw):
    carried_map = {6653: 1, 6636: 1} if items is None else items
    carried = tuple(
        guildjobs.Carried(guid=90000 + i, entry=entry, count=count)
        for i, (entry, count) in enumerate(sorted(carried_map.items()))
    )
    base = dict(
        class_id=SHAMAN,
        race=2,
        level=60,
        map_id=KALIMDOR,
        x=-300.0,
        y=-4000.0,
        quest_log={1526: classquest.STATUS_INCOMPLETE},
        carried=carried,
        free_slots=10,
    )
    base.update(kw)
    return who(name, **base)


def _hunts(cap=4):
    hunts = classquest.Hunts()
    hunts.slots = classhunt.Slots(cap)
    return hunts


class CallOfFire1526Tests(unittest.TestCase):
    def test_watch_items_includes_fire_sapta(self):
        book = call_of_fire_book()
        self.assertIn(classquest.FIRE_SAPTA_ITEM, book.watch_items())

    def test_shaman_with_sapta_drinks_before_hunting_manifestation(self):
        book = call_of_fire_book()
        m = _shaman(items={6653: 1, 6636: 1})
        plan = class_plan([m], book, hunts=_hunts())
        steps = class_steps(plan)
        self.assertEqual(len(steps), 1)
        step = steps[0]
        self.assertIsNotNone(step.walk)
        self.assertIn("creature:170", step.walk.command)
        cmds = [r.command for r in step.rows]
        self.assertEqual(cmds[0], "use-item-here item:6636")
        self.assertTrue(cmds[1].startswith("hunt-spawn "))
        self.assertIn("creature:5893", cmds[1])

    def test_shaman_with_fire_sapta_aura_hunts_without_redrinking(self):
        book = call_of_fire_book()
        m = _shaman(
            items={6653: 1, 6636: 1},
            auras=frozenset({classquest.FIRE_SAPTA_SPELL}),
        )
        plan = class_plan([m], book, hunts=_hunts())
        steps = class_steps(plan)
        self.assertEqual(len(steps), 1)
        cmds = [r.command for r in steps[0].rows]
        self.assertEqual(len(cmds), 1)
        self.assertTrue(cmds[0].startswith("hunt-spawn "))

    def test_shaman_without_sapta_recovers_via_repeatable_1464(self):
        book = call_of_fire_book()
        m = _shaman(items={6653: 1})
        plan = class_plan([m], book, hunts=_hunts())
        steps = class_steps(plan)
        self.assertEqual(len(steps), 1)
        step = steps[0]
        self.assertIsNotNone(step.walk)
        self.assertIn("creature:3381", step.walk.command)
        cmds = [r.command for r in step.rows]
        self.assertEqual(cmds, ["take quest:1464", "turnin quest:1464"])

    def test_repeatable_1464_runs_even_when_already_in_quests_done(self):
        book = call_of_fire_book()
        m = _shaman(items={6653: 1}, quests_done=frozenset({1464}))
        plan = class_plan([m], book, hunts=_hunts())
        steps = class_steps(plan)
        self.assertEqual(len(steps), 1)
        cmds = [r.command for r in steps[0].rows]
        self.assertEqual(cmds, ["take quest:1464", "turnin quest:1464"])

    def test_repeatable_1464_already_in_log_skips_take(self):
        book = call_of_fire_book()
        m = _shaman(
            items={6653: 1},
            quest_log={
                1526: classquest.STATUS_INCOMPLETE,
                1464: classquest.STATUS_COMPLETE,
            },
        )
        plan = class_plan([m], book, hunts=_hunts())
        steps = class_steps(plan)
        self.assertEqual(len(steps), 1)
        cmds = [r.command for r in steps[0].rows]
        self.assertEqual(cmds, ["turnin quest:1464"])

    def test_repeatable_1464_waits_when_bags_are_full(self):
        book = call_of_fire_book()
        m = _shaman(items={6653: 1}, free_slots=0)
        plan = class_plan([m], book, hunts=_hunts())
        self.assertEqual(class_steps(plan), [])
        self.assertTrue(any("no room" in n.lower() for n in plan.notes))
        move, _ = classquest.next_move(book, m)
        step, _doing, why = guildjobs._fire_sapta_recover_step(m, move, book, 20000)
        self.assertIsNone(step)
        self.assertIn("Fire Sapta", why)

    def test_walk_only_without_hunt_slot_does_not_drink_sapta(self):
        book = call_of_fire_book()
        m = _shaman(x=-1000.0, y=-4000.0, items={6653: 1, 6636: 1})
        plan = class_plan([m], book, hunts=classquest.Hunts())
        steps = class_steps(plan)
        self.assertEqual(len(steps), 1)
        cmds = [r.command for r in steps[0].rows]
        self.assertNotIn("use-item-here item:6636", cmds)

    def test_complete_1526_turns_in_at_brazier_and_takes_1527(self):
        book = call_of_fire_book()
        m = _shaman(
            quest_log={1526: classquest.STATUS_COMPLETE},
            items={6653: 1, 6655: 1},
        )
        plan = class_plan([m], book, hunts=_hunts())
        steps = class_steps(plan)
        self.assertEqual(len(steps), 1)
        step = steps[0]
        self.assertIsNotNone(step.walk)
        self.assertIn("12353", step.walk.command)
        cmds = [r.command for r in step.rows]
        self.assertEqual(cmds, ["turnin quest:1526", "take quest:1527"])

    def test_complete_1526_skips_take_1527_if_already_held_or_done(self):
        book = call_of_fire_book()
        m = _shaman(
            quest_log={
                1526: classquest.STATUS_COMPLETE,
                1527: classquest.STATUS_INCOMPLETE,
            },
            items={6653: 1, 6655: 1},
        )
        plan = class_plan([m], book, hunts=_hunts())
        steps = class_steps(plan)
        self.assertEqual(len(steps), 1)
        cmds = [r.command for r in steps[0].rows]
        self.assertEqual(cmds, ["turnin quest:1526"])


if __name__ == "__main__":
    unittest.main()
