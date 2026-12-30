"""The class quest milestone counts the reward groups the seat's race may take.

The class chain view drops a reward group when no quest of it admits the
seat's race. The milestone must drop the same groups, or such a seat waits for
a reward it can never get.
"""

import pathlib
import sys
import unittest

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

    from apiv2 import classchain, ragnaros

WARRIOR = 1
HUMAN, ORC = 1, 2
HUMAN_BIT, ORC_BIT = 1, 2


def quest(qid, reward, races=0, prev=0, classes=1):
    return {
        "id": qid,
        "title": "Quest %d" % qid,
        "sort": 0,
        "min_level": 10,
        "races": races,
        "classes": classes,
        "prev": prev,
        "exclusive": 0,
        "reward": reward,
        "display": 0,
        "grp": 0,
    }


# Reward 71: any race. 72: orcs only. 73: humans only. 74: sold by a trainer.
QUESTS = [
    quest(1, 71),
    quest(2, 72, races=ORC_BIT),
    quest(3, 73, races=HUMAN_BIT),
    quest(4, 74),
]
STARTED = {1, 2, 3, 4}


def book():
    return classchain.book_of(QUESTS, STARTED, [{"spell": 74}])


class TheRosterOfTheRoad(unittest.TestCase):
    def test_each_seat_carries_what_the_goal_asks_of_it(self):
        seat = {"class": "Warrior", "seat": "tank"}
        teams = {
            "seats": [[{"name": "Grug", **seat}, {"name": None, **seat}]],
            "members": {
                "Grug": {
                    "level": 60,
                    "class_quests": True,
                    "attuned": False,
                    "fire_resistance": 12,
                }
            },
        }
        ((grug, vacant),) = ragnaros._roster(teams)
        self.assertEqual(
            grug,
            {
                "name": "Grug",
                **seat,
                "level": 60,
                "class_quests": True,
                "attuned": False,
                "fire_resistance": 12,
            },
        )
        self.assertIsNone(vacant["name"])
        self.assertIsNone(vacant["attuned"])

    def test_a_guild_with_no_lineup_has_no_roster(self):
        self.assertIsNone(ragnaros._roster(None))


class TheMilestoneRace(unittest.TestCase):
    def test_done_once_every_group_the_race_can_take_is_rewarded(self):
        # The human can take rewards 71 and 73, not the orc-only 72.
        self.assertTrue(ragnaros._quest_done(book(), WARRIOR, {1, 3}, set(), HUMAN))

    def test_a_reward_known_by_spell_counts_as_rewarded(self):
        self.assertTrue(ragnaros._quest_done(book(), WARRIOR, {1}, {73}, HUMAN))

    def test_not_done_while_a_group_the_race_can_take_is_missing(self):
        self.assertFalse(ragnaros._quest_done(book(), WARRIOR, {1}, set(), HUMAN))
        self.assertFalse(ragnaros._quest_done(book(), WARRIOR, {3}, set(), HUMAN))

    def test_the_other_race_needs_its_own_groups(self):
        # The orc can take 71 and 72, not the human-only 73.
        self.assertTrue(ragnaros._quest_done(book(), WARRIOR, {1, 2}, set(), ORC))
        self.assertFalse(ragnaros._quest_done(book(), WARRIOR, {1, 3}, set(), ORC))

    def test_a_seat_with_no_race_read_owes_every_group_of_its_class(self):
        # A row with no race cannot be tested against a race mask, so the
        # milestone asks for every group, as it did before race was read.
        self.assertFalse(ragnaros._quest_done(book(), WARRIOR, {1, 3}, set(), 0))
        self.assertTrue(ragnaros._quest_done(book(), WARRIOR, {1, 2, 3}, set(), 0))

    def test_the_chain_view_and_the_milestone_agree(self):
        # The view lists exactly the human's takeable groups; rewarding the
        # last quest of each listed chain satisfies the milestone, and
        # leaving any one out does not.
        char = {"class_id": WARRIOR, "race": HUMAN, "level": 20}
        listed = classchain.chains(book(), char, {}, set(), set(), 0)
        self.assertEqual(sorted(c["title"] for c in listed), ["Quest 1", "Quest 3"])
        last = [c["steps"][-1]["id"] for c in listed]
        self.assertTrue(ragnaros._quest_done(book(), WARRIOR, set(last), set(), HUMAN))
        for skipped in last:
            rest = set(last) - {skipped}
            self.assertFalse(ragnaros._quest_done(book(), WARRIOR, rest, set(), HUMAN))


# Alliance races share one mask (human, dwarf, night elf, gnome, draenei).
ALLIANCE = 1101
PRIEST = 5
PRIEST_MASK = 1 << (PRIEST - 1)


class TheMilestoneCount(unittest.TestCase):
    """Who milestone B counts as done, beside the race rule above."""

    def test_a_faction_mask_the_race_is_outside_is_not_owed(self):
        # A class quest the Alliance races may take is not a Horde seat's.
        rows = [quest(1, 71), quest(2, 80, races=ALLIANCE)]
        got = classchain.book_of(rows, {1, 2}, [])
        self.assertTrue(ragnaros._quest_done(got, WARRIOR, {1}, set(), ORC))
        self.assertFalse(ragnaros._quest_done(got, WARRIOR, set(), set(), ORC))
        self.assertFalse(ragnaros._quest_done(got, WARRIOR, {1}, set(), HUMAN))
        self.assertTrue(ragnaros._quest_done(got, WARRIOR, {1, 2}, set(), HUMAN))

    def test_another_class_reward_is_not_owed(self):
        rows = [quest(1, 71), quest(2, 80, classes=PRIEST_MASK)]
        got = classchain.book_of(rows, {1, 2}, [])
        self.assertTrue(ragnaros._quest_done(got, WARRIOR, {1}, set(), HUMAN))
        self.assertFalse(ragnaros._quest_done(got, PRIEST, {1}, set(), HUMAN))
        self.assertTrue(ragnaros._quest_done(got, PRIEST, {2}, set(), HUMAN))

    def test_either_quest_of_one_reward_spell_counts(self):
        # Two ways to the same spell are one group: either rewarded quest, or
        # the spell known from somewhere else, finishes it.
        rows = [quest(1, 71), quest(2, 71)]
        got = classchain.book_of(rows, {1, 2}, [])
        self.assertTrue(ragnaros._quest_done(got, WARRIOR, {1}, set(), HUMAN))
        self.assertTrue(ragnaros._quest_done(got, WARRIOR, {2}, set(), HUMAN))
        self.assertTrue(ragnaros._quest_done(got, WARRIOR, set(), {71}, HUMAN))
        self.assertFalse(ragnaros._quest_done(got, WARRIOR, set(), set(), HUMAN))
        # A different spell id is not that reward.
        self.assertFalse(ragnaros._quest_done(got, WARRIOR, set(), {8121}, HUMAN))

    def test_a_shorter_reward_on_the_same_road_is_still_owed(self):
        # The page draws a tame-then-train road once. Each reward spell is
        # still its own group: knowing only the later spell leaves the first.
        rows = [quest(1, 0), quest(2, 71, prev=1), quest(3, 72, prev=2)]
        got = classchain.book_of(rows, {1}, [])
        char = {"class_id": WARRIOR, "race": HUMAN, "level": 60}
        listed = classchain.chains(got, char, {}, set(), set(), 0)
        self.assertEqual([c["title"] for c in listed], ["Quest 3"])
        self.assertFalse(ragnaros._quest_done(got, WARRIOR, set(), {72}, HUMAN))
        self.assertTrue(ragnaros._quest_done(got, WARRIOR, set(), {71, 72}, HUMAN))
        self.assertTrue(ragnaros._quest_done(got, WARRIOR, {2, 3}, set(), HUMAN))

    def test_a_later_quest_of_a_live_chain_is_still_owed(self):
        rows = [quest(1, 0), quest(2, 71, prev=1)]
        got = classchain.book_of(rows, {1}, [])
        self.assertIn(2, got.quests)
        self.assertFalse(ragnaros._quest_done(got, WARRIOR, set(), set(), HUMAN))
        self.assertTrue(ragnaros._quest_done(got, WARRIOR, {2}, set(), HUMAN))

    def test_an_opener_outside_the_class_book_keeps_the_reward(self):
        # PrevQuestID names a quest this book does not hold. A creature
        # starts that opener, so the reward stays owed.
        rows = [quest(2, 71, prev=999)]
        got = classchain.book_of(rows, {999}, [])
        self.assertIn(2, got.quests)
        self.assertFalse(ragnaros._quest_done(got, WARRIOR, set(), set(), HUMAN))

    def test_touch_of_weakness_is_not_owed_when_nothing_starts_10638(self):
        # Quest 10379, Touch of Weakness, previous 10638, reward 19318.
        # 10638 is not in this book and nothing starts it, so the reward is
        # not owed. The same row stays owed when something starts 10638.
        row = quest(10379, 19318, prev=10638)
        row["title"] = "Touch of Weakness"
        dropped = classchain.book_of([row], set(), [])
        self.assertNotIn(10379, dropped.quests)
        kept = classchain.book_of([row], {10638}, [])
        self.assertIn(10379, kept.quests)
        self.assertEqual(kept.quests[10379].title, "Touch of Weakness")
        self.assertEqual(kept.quests[10379].reward, 19318)
        self.assertEqual(kept.quests[10379].prev, 10638)
        self.assertFalse(ragnaros._quest_done(kept, WARRIOR, set(), set(), HUMAN))

    def test_a_reward_behind_a_retired_class_quest_is_not_owed(self):
        # The head is a class quest nothing starts, so it is retired. The
        # reward that follows it is not offered either, and a level 60 seat
        # must not wait on it for milestone B.
        rows = [quest(1, 71), quest(10, 0), quest(11, 90, prev=10)]
        got = classchain.book_of(rows, {1}, [])
        self.assertNotIn(10, got.quests)
        self.assertNotIn(11, got.quests)
        self.assertTrue(ragnaros._quest_done(got, WARRIOR, {1}, set(), HUMAN))
        char = {"class_id": WARRIOR, "race": HUMAN, "level": 60}
        listed = classchain.chains(got, char, {}, {1}, set(), 0)
        self.assertEqual([c["title"] for c in listed], ["Quest 1"])


# 10379 Touch of Weakness. 10638 is not a class quest, so the class-quest
# starter read never asks for it.
TOUCH = {
    "id": 10379,
    "title": "Touch of Weakness",
    "prev": 10638,
    "reward": 19318,
    "display": 0,
}


class WorldRead:
    """The class-chain world's reader: quest rows, then starter rows."""

    def __init__(self, quests, started, fail=None):
        self.quests = quests
        self.started = {int(q) for q in started}
        self.fail = fail
        self.calls = []
        self._unavailable = []

    def unavailable(self):
        return self._unavailable

    def rows(self, sql, params=(), *, fallback="", what=""):
        params = tuple(params or ())
        self.calls.append((sql, params, what))
        if what == "quest_template":
            return list(self.quests)
        if "creature_queststarter" in sql:
            asked = [int(q) for q in params[: len(params) // 3]]
            if self.fail is not None and 10638 in asked:
                if self.fail == "gap":
                    self._unavailable.append(what or "a read")
                    return []
                raise self.fail
            return [{"quest": q} for q in asked if q in self.started]
        if what == "trainer_spell":
            return []
        raise AssertionError(what or sql[:80])


def _starter_calls(rd):
    return [c for c in rd.calls if "creature_queststarter" in c[0]]


def _asked(call):
    params = call[1]
    return params[: len(params) // 3]


class TheOutsideOpenerRead(unittest.TestCase):
    """`started` is the class quests, plus one more read for a previous quest
    the book does not hold."""

    def setUp(self):
        classchain._WORLD.clear()

    def tearDown(self):
        classchain._WORLD.clear()

    def test_touch_of_weakness_is_asked_in_a_second_starter_read(self):
        other = {"id": 1, "prev": 0, "reward": 71, "display": 0}
        rd = WorldRead([TOUCH, other], {1, 10638})
        found = classchain._world(rd)
        calls = _starter_calls(rd)
        self.assertEqual(len(calls), 2)
        self.assertEqual(set(_asked(calls[0])), {10379, 1})
        self.assertEqual(_asked(calls[1]), (10638,))
        self.assertEqual(found["started"], {1, 10638})

    def test_nothing_starts_the_outside_opener(self):
        rd = WorldRead([TOUCH], set())
        found = classchain._world(rd)
        self.assertEqual(len(_starter_calls(rd)), 2)
        self.assertNotIn(10638, found["started"])

    def test_a_previous_quest_in_the_class_read_is_not_asked_again(self):
        rows = [
            {"id": 1, "prev": 0, "reward": 0, "display": 0},
            {"id": 2, "prev": 1, "reward": 71, "display": 0},
        ]
        rd = WorldRead(rows, {1})
        found = classchain._world(rd)
        self.assertEqual(len(_starter_calls(rd)), 1)
        self.assertEqual(found["started"], {1})

    def test_an_unreadable_outside_read_counts_the_opener_as_started(self):
        # A missing table is an empty answer. That used to leave the reward
        # owed, and it still does.
        rd = WorldRead([TOUCH], set(), fail="gap")
        found = classchain._world(rd)
        self.assertIn(10638, found["started"])

    def test_a_raised_outside_read_counts_the_opener_as_started(self):
        rd = WorldRead([TOUCH], set(), fail=RuntimeError("down"))
        found = classchain._world(rd)
        self.assertIn(10638, found["started"])
        self.assertEqual(len(_starter_calls(rd)), 2)

    def test_only_a_good_outside_read_is_cached(self):
        # Touch of Weakness depends on 10638, which has no starter on the realm.
        for failure in ("gap", RuntimeError("down")):
            with self.subTest(failure=failure):
                classchain._WORLD.clear()
                row = quest(10379, 19318, prev=10638)
                rd = WorldRead([row], set(), fail=failure)
                first = classchain._world(rd)
                kept = classchain.book_of(
                    first["quests"], first["started"], first["trained"]
                )
                self.assertIn(10379, kept.quests)

                rd.fail = None
                rd.calls.clear()
                second = classchain._world(rd)
                self.assertEqual(
                    [_asked(c) for c in _starter_calls(rd)], [(10379,), (10638,)]
                )
                dropped = classchain.book_of(
                    second["quests"], second["started"], second["trained"]
                )
                self.assertNotIn(10379, dropped.quests)

                rd.calls.clear()
                third = classchain._world(rd)
                self.assertEqual(rd.calls, [])
                self.assertEqual(third, second)
