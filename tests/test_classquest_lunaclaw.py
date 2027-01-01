"""Body and Heart (6001, 6002): Lunaclaw is called, fought and its spirit heard.

The quest hands over a dust that works beside a Moonkin Stone. Lunaclaw comes and
attacks; its spirit rises where it falls, stays two minutes, and one option of
its only menu credits the quest (#4431).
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
STONE = 177525
# quest -> (race, dust, the stone's spawn, the option that credits it)
SIDES = {
    6001: (NIGHT_ELF, 15208, (48565, 6326.0, 93.0), 0),
    6002: (TAUREN, 15710, (13477, -2500.0, -1633.0), 1),
}


def stones(*quests):
    return [
        spawn(guid, STONE, x, y, "Moonkin Stone", KALIMDOR)
        for guid, x, y in (SIDES[quest][2] for quest in quests)
    ]


def book(quest, stands=None):
    race, dust, (_guid, x, y), _option = SIDES[quest]
    ender = dict(spawn(77, 3033, x + 900.0, y, "Druid Trainer", KALIMDOR))
    row = qrow(
        quest,
        "Body and Heart",
        sort=-263,
        classes=1 << 10,
        races=1 << (race - 1),
        min_level=10,
        provided0=dust,
        reward=FORM,
        display=FORM,
    )
    return classquest.build(
        [row],
        [giver(quest, end, ender) for end in ("start", "end")],
        [],
        [],
        focus_rows=[{"focus": 943, "entry": STONE}],
        object_rows=stones(*(stands or (quest,))),
    )


def seat(quest, **over):
    race, dust, (_guid, x, y), _option = SIDES[quest]
    base = dict(
        race=race,
        x=x + 500.0,
        y=y,
        zone_id=148,
        quest_log={quest: classquest.STATUS_INCOMPLETE},
        carried=carried((dust, 1)),
    )
    base.update(over)
    return druid(0, **base)


def step_of(quest, **over):
    return guildjobs.class_step(seat(quest, **over), book(quest), (), 20000.0)[0]


class TheStep(unittest.TestCase):
    def test_each_side_uses_its_dust_at_its_stone_and_hears_the_spirit(self):
        for quest, (_race, dust, (guid, _x, _y), option) in SIDES.items():
            with self.subTest(quest=quest):
                step = step_of(quest)
                self.assertIn("gameobject:%d" % guid, step.walk.command)
                self.assertEqual(
                    [r.command for r in step.rows],
                    [
                        "use-item-here item:%d" % dust,
                        "talk creature:12144 menu:3862 option:%d quest:%d"
                        % (option, quest),
                    ],
                )

    def test_the_other_sides_stone_is_never_used_however_near(self):
        """Each dust calls Lunaclaw to one place, so the nearer stone is no use."""
        for quest, other in ((6001, 6002), (6002, 6001)):
            with self.subTest(quest=quest):
                _race, _dust, (_guid, x, y), _option = SIDES[other]
                beside = seat(quest, x=x + 5.0, y=y)
                step = guildjobs.class_step(
                    beside, book(quest, (6001, 6002)), (), 20000.0
                )[0]
                own = SIDES[quest][2][0]
                self.assertIn("gameobject:%d " % own, step.walk.command)
                gone, blocked = classquest.next_move(book(quest, (other,)), beside)
                self.assertTrue(gone is None or gone.spot is None)
                self.assertTrue(blocked)

    def test_full_bags_are_no_reason_to_sell_first(self):
        step = step_of(6002, free_slots=0)
        self.assertEqual(step.rows[0].command, "use-item-here item:15710")

    def test_a_druid_already_at_the_stone_has_a_walk_back_too(self):
        """The walk back is what holds it there for the spirit."""
        _race, _dust, (guid, x, _y), _option = SIDES[6002]
        step = step_of(6002, x=x)
        self.assertIn("gameobject:%d" % guid, step.walk.command)

    def test_a_spent_dust_is_taken_again(self):
        step = step_of(6002, carried=())
        self.assertEqual([r.command for r in step.rows], ["abandon quest:6002"])

    def test_no_other_use_is_followed_by_a_talk(self):
        use = classquest.Use(classquest.USE_HERE, item=6913)
        move = mock.Mock(use=use)
        self.assertEqual(guildjobs._rows_after_talk(seat(6002), move, 0.0), ())


class TheSpirit(unittest.TestCase):
    """`Bridge._run_step_row` on the dust's row, its writes and answers stubbed."""

    GONE = {
        "status": "error",
        "detail": "quest creature out of interaction range or unavailable",
    }
    NEAR = {"status": "error", "detail": "walking up to the quest creature"}
    BUSY = {"status": "error", "detail": "bot unavailable for dialogue"}
    HEARD = {"status": "applied", "result": '{"quest_id":6002,"before":3,"status":1}'}
    REFUSED = {
        "status": "error",
        "detail": "no known dialogue for this quest and option",
    }

    def run_it(self, answers, used=True):
        step = step_of(6002)
        self.asked, self.walked, clock = [], 0, [1000.0]
        self.back, self.out = [], step.walk.command
        loop = self.loop = object.__new__(bridge.Bridge)
        loop._class_hunts = classquest.Hunts()
        loop._class_use_streaks = classuse.RefusalStreaks()
        loop._job_steps = {}
        answers = iter(answers)

        async def use(step, row, cap):
            return used

        async def answer(row_id, seconds):
            return next(answers, self.GONE)

        async def rewalk(step, cap):
            self.walked += 1
            self.back.append(step.walk.command)
            return True

        async def sleep(seconds):
            clock[0] += seconds

        def insert(holder, row):
            self.asked.append(row.command)
            return len(self.asked)

        loop._class_use_row, loop._class_rewalk = use, rewalk
        loop._await_corps_answer = answer
        with (
            mock.patch.object(bridge, "_insert_corps_row", insert),
            mock.patch.object(bridge.asyncio, "sleep", sleep),
            mock.patch.object(bridge.time, "monotonic", lambda: clock[0]),
        ):
            went = asyncio.run(loop._run_step_row(step, step.rows[0], 20000.0))
        self.assertFalse(went)
        return clock[0] - 1000.0

    def failures(self):
        return self.loop._class_use_streaks._by

    def test_it_asks_through_the_fight_until_the_spirit_is_heard(self):
        self.run_it([self.BUSY, self.GONE, self.NEAR, self.HEARD])
        talk = "talk creature:12144 menu:3862 option:1 quest:6002"
        self.assertEqual((self.asked, self.walked), ([talk] * 4, 3))
        self.assertEqual(self.failures(), {})

    def test_the_walk_back_holds_the_member_until_the_next_ask(self):
        """Let go on arrival, its own play took it away from a spirit in sight."""
        self.run_it([self.GONE, self.HEARD])
        self.assertEqual(self.back, [self.out + " stay:40"] * 2)
        self.assertNotIn("stay:", self.out)
        self.assertGreater(
            classuse.SPIRIT_STAY_SECONDS, 3 * classuse.SPIRIT_WAIT_SECONDS
        )

    def test_a_use_that_did_not_go_is_followed_by_no_talk(self):
        self.run_it([self.HEARD], used=False)
        self.assertEqual(self.asked, [])

    def test_a_spirit_that_never_comes_ends_and_counts_once(self):
        took = self.run_it([])
        self.assertEqual(took, classuse.SPIRIT_SECONDS)
        self.assertEqual([n for _why, n in self.failures().values()], [1])

    def test_a_walk_up_is_no_failure(self):
        self.run_it([self.NEAR] * 99)
        self.assertGreater(len(self.asked), 5)
        self.assertEqual((self.failures(), self.walked), ({}, 1))

    def test_a_module_that_does_not_know_the_spirit_is_asked_once(self):
        with self.assertLogs("wow-overseer", "WARNING"):
            self.run_it([self.REFUSED])
        self.assertEqual(len(self.asked), 1)
        self.assertIsNotNone(self.loop._class_hunts.get("Mosshoof").until)


if __name__ == "__main__":
    unittest.main()
