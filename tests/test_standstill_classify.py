"""Why a stood-still member is not moving: fighting in place, bag floor,
class-quest hold, or no job offered."""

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


class Classify(unittest.TestCase):
    def test_fighting_in_place(self):
        self.assertEqual(
            standstill.classify(member(in_combat=True), 70), "fighting in place"
        )

    def test_bag_floor(self):
        self.assertEqual(
            standstill.classify(member(free_slots=3), 70), "bag floor"
        )

    def test_bag_floor_at_floor_is_not_bag_floor(self):
        self.assertEqual(
            standstill.classify(member(free_slots=4), 70), "no job offered"
        )

    def test_bag_slots_unread_is_not_bag_floor(self):
        self.assertEqual(
            standstill.classify(member(free_slots=None), 70), "no job offered"
        )

    def test_class_quest_hold(self):
        self.assertEqual(
            standstill.classify(member(quest_log={123: 1}), 70),
            "class-quest hold",
        )

    def test_class_quest_hold_status_3(self):
        self.assertEqual(
            standstill.classify(member(quest_log={456: 3}), 70),
            "class-quest hold",
        )

    def test_no_job_offered(self):
        self.assertEqual(
            standstill.classify(member(), 70), "no job offered"
        )

    def test_fighting_takes_precedence_over_bag_floor(self):
        self.assertEqual(
            standstill.classify(member(in_combat=True, free_slots=1), 70),
            "fighting in place",
        )

    def test_bag_floor_takes_precedence_over_class_quest(self):
        self.assertEqual(
            standstill.classify(member(free_slots=2, quest_log={1: 1}), 70),
            "bag floor",
        )

    def test_class_quest_takes_precedence_over_no_job(self):
        self.assertEqual(
            standstill.classify(member(quest_log={1: 1}), 70),
            "class-quest hold",
        )

    def test_still_for_is_accepted_but_unused(self):
        self.assertEqual(
            standstill.classify(member(), 0), "no job offered"
        )
        self.assertEqual(
            standstill.classify(member(), 500), "no job offered"
        )


if __name__ == "__main__":
    unittest.main()
