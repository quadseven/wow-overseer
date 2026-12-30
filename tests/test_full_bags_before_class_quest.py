"""A raid seat with full bags sells once before its class quest (#3731).

The class quest is a member's first job, so a seat that owed one never reached
the bag steps below it and stayed at no free slot. The members are invented.
"""

import unittest

import classquest
import guildjobs
from test_classquest import book, who
from test_guild_seat_bags import carried
from test_guildjobs import only_step, plan

SELL = guildjobs.SEAT_SELL_ACTION
QUEST = classquest.ACTION
WARES = tuple(carried(i, sell_price=40) for i in (1, 2, 3))


def seat(name="Brug", **over):
    facts = dict(level=60, alive=True, free_slots=0, bag_slots=48, plan_sales=WARES)
    return who(name, **{**facts, **over})


def ago(minutes, action=SELL, status="applied", **over):
    return guildjobs.Recent(
        name="Brug", action=action, age_minutes=minutes, status=status, **over
    )


def flight(minutes):
    return ago(
        minutes, status="error", walk=True, refusal="character is on a flight path"
    )


def does(m, recent=(), **kw):
    step = only_step(plan([m], classes=book(), recent=recent, **kw), m.name)
    return step and step.action


class TheSaleGoesFirst(unittest.TestCase):
    def test_a_full_seat_sells_before_its_class_quest(self):
        self.assertEqual(does(seat()), SELL)
        self.assertEqual(does(seat(free_slots=2)), SELL)

    def test_a_seat_with_room_goes_on_with_its_quest(self):
        self.assertEqual(does(seat(free_slots=3)), QUEST)

    def test_a_seat_with_little_to_sell_goes_on_with_its_quest(self):
        self.assertEqual(does(seat(plan_sales=WARES[:2])), QUEST)

    def test_only_a_raid_seat_goes_to_sell_first(self):
        self.assertEqual(does(seat(role=guildjobs.MAINTENANCE)), QUEST)

    def test_a_seat_called_to_its_raid_does_not_go_to_sell(self):
        self.assertNotEqual(does(seat(raid_called=True)), SELL)


class OneTripAndThenTheQuest(unittest.TestCase):
    def test_after_the_trip_the_quest_is_first_for_two_hours(self):
        for minutes in (1, 30, 119):
            for status in ("applied", "error", "unchanged"):
                with self.subTest(minutes=minutes, status=status):
                    self.assertEqual(does(seat(), [ago(minutes, status=status)]), QUEST)

    def test_after_two_hours_it_may_sell_again(self):
        self.assertEqual(does(seat(), [ago(121)]), SELL)

    def test_a_walk_refused_in_flight_is_no_trip(self):
        self.assertEqual(does(seat(), [flight(12)]), SELL)

    def test_but_refusals_do_not_hold_the_quest_for_long(self):
        self.assertEqual(does(seat(), [flight(12), flight(40)]), QUEST)

    def test_a_class_quest_walk_under_way_is_not_cut_off(self):
        walk = ago(3, action=QUEST, status="claimed", walk=True)
        self.assertNotEqual(does(seat(), [walk]), SELL)


class NoTurnLeft(unittest.TestCase):
    def test_a_seat_without_a_bag_turn_goes_on_with_its_quest(self):
        crowd = [seat("Brug%s" % chr(97 + i)) for i in range(30)]
        got = plan(crowd, classes=book())
        actions = [s.action for s in got.steps]
        self.assertIn(SELL, actions)
        self.assertIn(QUEST, actions)


if __name__ == "__main__":
    unittest.main()
