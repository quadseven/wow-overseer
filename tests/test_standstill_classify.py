"""Why a stood-still member is not moving: fighting in place, bag floor,
class-quest hold, or no job offered. Ticket #4314."""

from types import SimpleNamespace

import guildjobs
import standstill
import unittest

MINUTE = 60.0


def member(**over):
    base = dict(
        name="Highlights",
        guild="Bonkers",
        role=guildjobs.RAIDER,
        level=7,
        online=True,
        alive=True,
        in_combat=False,
        map_id=0,
        x=0.0,
        y=0.0,
        free_slots=None,
        quest_log={},
    )
    base.update(over)
    return guildjobs.Member(**base)


def classes(*quest_ids):
    """A minimal classquest.Book stand-in: only quest ids named here are class
    quests."""
    return SimpleNamespace(quests={qid: None for qid in quest_ids})


class Classify(unittest.TestCase):
    def test_fighting_in_place(self):
        self.assertEqual(
            standstill.classify(member(in_combat=True), classes()), "fighting in place"
        )

    def test_bag_floor(self):
        self.assertEqual(
            standstill.classify(member(free_slots=3), classes()), "bag floor"
        )

    def test_bag_floor_at_floor_is_not_bag_floor(self):
        self.assertEqual(
            standstill.classify(member(free_slots=4), classes()), "no job offered"
        )

    def test_bag_slots_unread_is_not_bag_floor(self):
        self.assertEqual(
            standstill.classify(member(free_slots=None), classes()), "no job offered"
        )

    def test_class_quest_hold(self):
        self.assertEqual(
            standstill.classify(member(quest_log={123: 1}), classes(123)),
            "class-quest hold",
        )

    def test_class_quest_hold_status_3(self):
        self.assertEqual(
            standstill.classify(member(quest_log={456: 3}), classes(456)),
            "class-quest hold",
        )

    def test_no_job_offered(self):
        # Ticket #4314: spec default - nothing wrong with the member -> "no job
        # offered". free_slots=99 is well above the free-slot floor and is not
        # None, so the result does not depend on the code's None-guard.
        self.assertEqual(
            standstill.classify(member(free_slots=99), classes()),
            "no job offered",
        )

    def test_fighting_takes_precedence_over_bag_floor(self):
        self.assertEqual(
            standstill.classify(member(in_combat=True, free_slots=1), classes()),
            "fighting in place",
        )

    def test_bag_floor_takes_precedence_over_class_quest(self):
        # free_slots=2 is below the bag free-slot floor: bag floor even with
        # a class quest in the log.
        self.assertEqual(
            standstill.classify(member(free_slots=2, quest_log={1: 1}), classes(1)),
            "bag floor",
        )

    def test_class_quest_takes_precedence_over_no_job(self):
        self.assertEqual(
            standstill.classify(member(quest_log={1: 1}), classes(1)),
            "class-quest hold",
        )

    def test_ordinary_quest_in_log_is_not_a_class_quest_hold(self):
        # Ticket #4314: a quest in the log that is not a class quest does not
        # hold the member -> the spec default "no job offered". Quest 999 is
        # not in classes(), so it is an ordinary quest, not a class quest.
        self.assertEqual(
            standstill.classify(member(quest_log={999: 1}), classes()),
            "no job offered",
        )


if __name__ == "__main__":
    unittest.main()
