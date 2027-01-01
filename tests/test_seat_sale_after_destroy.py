"""After a seat's destroy the next turn of its bag loop is the sale's (#3731).

The destroy is the loop's top rung and rests 20 minutes, about as long as one
pass of the jobs takes. A mage's conjured food, a warlock's shards or a badge
given again and again is there to destroy on every pass, so the destroy took
the seat's turn each time and the sale under it waited for an hour and more
with full bags. Names and guids are invented.
"""

from __future__ import annotations

import unittest

import guildjobs
from test_guild_seat_bags import BANKER, carried
from test_guildjobs import member, only_step, plan

SEAT = "Pebblo"
ROLLS = carried(7001, entry=22895, item_class=0, quality=1, sell_price=0, count=10)
CLOAK = carried(7002, entry=4100, item_class=15, quality=1, sell_price=40)


def seat(**over):
    base = dict(
        role=guildjobs.RAIDER,
        level=60,
        class_id=8,
        free_slots=1,
        bag_slots=36,
        alive=True,
        plan_destroy=(ROLLS,),
        plan_sales=(CLOAK,),
        banker=BANKER,
    )
    base.update(over)
    return member(SEAT, **base)


def row(action, minutes, walk=False, name=SEAT, status="delivered"):
    return guildjobs.Recent(name, action, minutes, status=status, walk=walk)


def action_of(m, *recent):
    step = guildjobs.seat_loop_first(m, None, recent, 0)
    return step.action if step else ""


DESTROY, SELL = guildjobs.SEAT_DESTROY_ACTION, guildjobs.SEAT_SELL_ACTION


class TheTwoTakeTurns(unittest.TestCase):
    def test_a_first_destroy_comes_first(self):
        self.assertEqual(action_of(seat()), DESTROY)

    def test_after_a_destroy_the_sale_has_the_turn(self):
        self.assertEqual(action_of(seat(), row(DESTROY, 21)), SELL)

    def test_after_the_sale_walk_the_destroy_has_the_turn_again(self):
        self.assertEqual(
            action_of(seat(), row(DESTROY, 50), row(SELL, 21, walk=True)), DESTROY
        )

    def test_a_sale_that_was_written_counts_as_its_turn(self):
        self.assertEqual(action_of(seat(), row(DESTROY, 50), row(SELL, 21)), DESTROY)

    def test_another_seats_destroy_changes_nothing(self):
        self.assertEqual(action_of(seat(), row(DESTROY, 21, name="Mossa")), DESTROY)

    def test_a_refused_destroy_had_no_turn(self):
        self.assertEqual(action_of(seat(), row(DESTROY, 21, status="error")), DESTROY)

    def test_with_nothing_to_sell_the_destroy_goes_on(self):
        self.assertEqual(action_of(seat(plan_sales=()), row(DESTROY, 21)), DESTROY)

    def test_the_whole_pass_sends_the_seat_to_sell(self):
        step = only_step(plan([seat()], recent=[row(DESTROY, 21)]), SEAT)
        self.assertEqual(step.action, SELL)


if __name__ == "__main__":
    unittest.main()
