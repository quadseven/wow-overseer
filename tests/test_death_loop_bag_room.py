"""A seat that hearthed out of a death loop empties its bags before it walks on.

WHY THIS EXISTS. Read on the dev realm on 2026-12-09 over the guild members of
level 40 or more: of the 70 that died 12 or more times in a day, 90% had no
free carried slot and their worn gear averaged 21.6 item levels under their own
level; of the 202 that died 3 times or fewer, 15% had full bags and the gap was
6.0. A member with full bags loots nothing and takes no upgrade by trade or
letter, so it falls behind its level and dies in every zone that fits it.

The seats among them had a bag plan (seat bags: "Fabulosa: 0 free slot(s), the
plan sells 0 stack(s), banks 17"; "Ribcage: 1 free slot(s), ... banks 25") and
a personal bank with all 28 slots free, yet no deposit row was written for any
of them in that day. The death loop's rung comes first on every pass: in the
loop's zone the hearth, and out of it the walk on to a hub of another zone
(death_loop_resume), so the bag loop (seat_loop_first) never got a pass, and
the member walked on with the same full bags to die again.

THE RULE. Out of the loop's zone, after the food and before the walk on, a seat
short of room takes its bag loop: the sale and the deposit the plan already
made. In the loop's zone the hearth still comes first, so the bag loop runs in
town.
"""

import unittest

import guildjobs
from test_guildjobs_death_loop_resume import (
    CAP,
    at_home,
    hearthed,
    loop_of,
    member,
    world,
)

NAME = "Looper"
BANKER = guildjobs.Spot(
    kind="creature", spawn=777, map_id=0, x=-9459.0, y=40.0, name="Banker"
)


def carried(guid):
    return guildjobs.Carried(guid=guid, entry=1000 + guid, name="item %d" % guid)


def full_seat(**over):
    base = dict(
        free_slots=0,
        bag_slots=46,
        plan_bank=tuple(carried(g) for g in range(1, 18)),
        banker=BANKER,
    )
    base.update(over)
    return at_home(**base)


def first(m, recent):
    return guildjobs.death_loop_first(m, loop_of(), world(), recent, CAP)


class TheBagRoomAfterTheHearth(unittest.TestCase):
    def test_a_full_seat_that_hearthed_out_banks_before_it_walks_on(self):
        found = first(full_seat(), (hearthed(8),))
        self.assertIsNotNone(found)
        step = found[0]
        self.assertEqual(step.action, guildjobs.SEAT_BANK_ACTION)
        self.assertTrue(all(r.kind == "bank" for r in step.rows))
        self.assertIn("walks to a banker", step.said)

    def test_a_seat_with_room_walks_on_as_before(self):
        found = first(full_seat(free_slots=20), (hearthed(8),))
        self.assertIsNotNone(found)
        self.assertNotEqual(found[0].action, guildjobs.SEAT_BANK_ACTION)

    def test_a_bank_visit_cooling_down_lets_the_walk_on_go(self):
        banked = guildjobs.Recent(NAME, guildjobs.SEAT_BANK_ACTION, 2, "applied")
        found = first(full_seat(), (hearthed(8), banked))
        self.assertIsNotNone(found)
        self.assertNotEqual(found[0].action, guildjobs.SEAT_BANK_ACTION)

    def test_in_the_loop_zone_the_hearth_still_comes_first(self):
        m = member(
            NAME,
            rewarded=frozenset(),
            free_slots=0,
            bag_slots=46,
            plan_bank=(carried(1),),
            banker=BANKER,
        )
        found = first(m, ())
        self.assertIsNotNone(found)
        self.assertEqual(found[0].action, "hearth")


class TotemsWhereNoWayOutIsLeft(unittest.TestCase):
    """A shaman with its totems in the bank casts nothing, so it keeps dying where
    it stands. With no escape left it goes for them (#3844)."""

    # Its hearth and its level walk are both spent.
    SPENT = (hearthed(8), guildjobs.Recent(NAME, "level", 8, "applied"))

    def found(self, recent, banked=(4, 9), **over):
        facts = dict(
            rewarded=frozenset(), free_slots=8, bag_slots=46, banker=BANKER, level=60
        )
        m = member(NAME, banked_tools=banked, **{**facts, **over})
        return first(m, recent)

    def test_it_goes_to_the_banker_for_them(self):
        step = self.found(self.SPENT)[0]
        self.assertEqual(guildjobs.SEAT_BANK_ACTION, step.action)
        self.assertEqual(
            ["withdraw guid:4", "withdraw guid:9"], [r.command for r in step.rows]
        )

    def test_a_way_out_still_comes_first(self):
        self.assertEqual("hearth", self.found(())[0].action)

    def test_without_any_banked_it_is_held_as_before(self):
        step, said = self.found(self.SPENT, banked=())[:2]
        self.assertIsNone(step)
        self.assertIn("plans no quest in", said)

    def test_one_trip_per_rest(self):
        tried = guildjobs.Recent(NAME, guildjobs.SEAT_BANK_ACTION, 5, "error")
        self.assertIsNone(self.found((*self.SPENT, tried))[0])


if __name__ == "__main__":
    unittest.main()
