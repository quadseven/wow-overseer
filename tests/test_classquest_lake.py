"""Trial of the Lake (28, 29): the bauble out of the lake is used at the shrine
and the quest handed in, all in one step, because its clock is half an hour.

A druid that opened the container and stopped came back after the clock had run
out, dropped the quest and took it again (#4431).
"""

import asyncio
import unittest
from unittest import mock

import classquest
import classuse
import guildjobs
from test_classquest_talk import FORM, druid
from test_classquest_use import carried, giver, qrow, spawn
from test_guildsocial_bridge import bridge

KALIMDOR, NIGHT_ELF, TAUREN = 1, 4, 6
BAUBLE, CONTAINER = 15877, 177785
SHRINE, LAKE = 41, 42
OPEN = "use-gameobject 177785"
USE = "use-item-here item:15877"


def book(quest, race, ender_map=KALIMDOR):
    row = qrow(
        quest,
        "Trial of the Lake",
        sort=-263,
        classes=1 << 10,
        races=1 << (race - 1),
        min_level=10,
        source1=BAUBLE,
        reward=FORM,
        display=FORM,
    )
    start = spawn(40, 11802, 8020.0, -2679.0, "Dendrite Starblaze", KALIMDOR)
    end = spawn(SHRINE, 11799, 7874.0, -2224.0, "Tajarri", ender_map)
    return classquest.build(
        [row],
        [giver(quest, "start", start), giver(quest, "end", end)],
        [],
        [],
        chest_rows=[{"item": BAUBLE, "entry": CONTAINER}],
        object_rows=[
            spawn(LAKE, CONTAINER, 7746.0, -2605.0, "Bauble Container", KALIMDOR)
        ],
    )


def step_of(quest=29, race=TAUREN, ender_map=KALIMDOR, **over):
    base = dict(race=race, quest_log={quest: classquest.STATUS_INCOMPLETE})
    base.update(over)
    seat = druid(0, **base)
    return guildjobs.class_step(seat, book(quest, race, ender_map), (), 20000.0)[0]


def commands(step):
    walk = (step.walk,) if step.walk is not None else ()
    return [r.command.split(" max:")[0] for r in (*walk, *step.rows)]


class TheStep(unittest.TestCase):
    def test_the_whole_trial_is_one_step(self):
        for quest, race in ((28, NIGHT_ELF), (29, TAUREN)):
            with self.subTest(quest=quest):
                got = commands(step_of(quest, race))
                self.assertEqual(
                    got,
                    [
                        "walk-to-spawn gameobject:%d near:4" % LAKE,
                        OPEN,
                        "walk-to-spawn creature:%d near:4" % SHRINE,
                        USE,
                        "walk-to-spawn creature:%d" % SHRINE,
                        "turnin quest:%d" % quest,
                    ],
                )

    def test_a_bauble_in_the_bags_goes_straight_to_the_shrine(self):
        got = commands(step_of(carried=carried((BAUBLE, 1))))
        self.assertNotIn(OPEN, got)
        self.assertEqual(got[-3], USE)
        self.assertEqual(got[-1], "turnin quest:29")

    def test_the_take_goes_on_with_it(self):
        got = commands(step_of(quest_log={}))
        self.assertEqual(
            [c for c in got if not c.startswith("walk")],
            ["take quest:29", OPEN, USE, "turnin quest:29"],
        )

    def test_a_shrine_on_another_land_is_no_part_of_the_visit(self):
        self.assertEqual(commands(step_of(ender_map=0))[-1], OPEN)

    def test_a_family_druids_visit_to_moonglade_holds_it_too(self):
        """Its leave is counted over the lake as well as the shrine."""
        for log, stops in (
            ({29: classquest.STATUS_INCOMPLETE}, [LAKE, SHRINE]),
            ({}, [40, LAKE, SHRINE, SHRINE]),
        ):
            with self.subTest(log=log):
                seat = druid(0, race=TAUREN, quest_log=log)
                b = book(29, TAUREN)
                move, _blocked = classquest.next_move(b, seat)
                rows, spots, held = guildjobs._glade_errand(seat, move, (), b, 20000.0)
                self.assertEqual(held, "")
                self.assertEqual([s.guid for s in spots], stops)
                self.assertEqual(rows[-1].command, "turnin quest:29")


class TheRun(unittest.TestCase):
    """`Bridge._run_step_row` on the container's row, the rest of the step seen."""

    def run_it(self, used):
        step = step_of()
        loop = object.__new__(bridge.Bridge)
        rests = []

        async def use(step, row, cap):
            return used

        async def rest(step, rows, cap, why=""):
            rests.append([r.command.split(" max:")[0] for r in rows])

        loop._class_use_row, loop._run_rest = use, rest
        with mock.patch.object(bridge.log, "info"):
            went = asyncio.run(loop._run_step_row(step, step.rows[0], 20000.0))
        self.assertFalse(went)
        return rests

    def test_a_taken_bauble_is_carried_to_the_shrine_at_once(self):
        (rest,) = self.run_it(True)
        self.assertEqual(rest[0], "walk-to-spawn creature:%d near:4" % SHRINE)
        self.assertEqual([rest[1], rest[-1]], [USE, "turnin quest:29"])

    def test_an_empty_container_ends_the_step(self):
        self.assertEqual(self.run_it(False), [])

    def test_the_modules_word_for_taken_loot_goes_on(self):
        said = classuse.judge(
            "Mosshoof", "applied", "", '{"outcome":"spent"}', command=OPEN
        )
        self.assertIn(said.state, classuse.DONE)


if __name__ == "__main__":
    unittest.main()
