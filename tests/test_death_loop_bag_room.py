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

import bag_upgrade
import guildbags
import guildjobs
from test_guildbags_wear import row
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


class RoomBeforeTheTotemsWhereNoWayOutIsLeft(unittest.TestCase):
    """The totem trip takes them out into free slots. A held member with full bags
    had none and was never offered its bag loop, nor the bags in its own pack."""

    SPENT = TotemsWhereNoWayOutIsLeft.SPENT
    SALE = guildjobs.Carried(guid=31, entry=1031, name="tusk", quality=0, sell_price=9)

    def found(self, recent=(), spares=(10, 8), **over):
        """The pass's step for a member whose `spares` lie empty in its pack."""
        facts = dict(
            rewarded=frozenset(), free_slots=0, bag_slots=16, banker=BANKER, level=60,
            banked_tools=(4,), plan_sales=(self.SALE,), carried=(self.SALE,),
        )  # fmt: skip
        m = member(NAME, **{**facts, **over})
        rows = [
            row(NAME, 50 + n, size, 0, 24 + n, 100 + size)
            for n, size in enumerate(spares)
        ]
        (held,) = bag_upgrade.members_from_rows(
            rows, [NAME], backpack_used={NAME: 16 - m.free_slots}
        )
        recent = (*self.SPENT, *recent)
        return guildjobs.death_loop_first(
            m, loop_of(), world(), recent, CAP, bag=guildbags.wear(m, held, recent)
        )

    @staticmethod
    def done(action, status="applied"):
        return guildjobs.Recent(NAME, action, 5, status)

    def test_the_bag_then_the_sale_then_the_totems_one_a_pass(self):
        step = self.found()[0]
        self.assertEqual(guildjobs.BAG_ACTION, step.action)
        self.assertEqual(["e Hitem:110:0"], [r.command for r in step.rows])
        self.assertIsNone(step.walk)
        # The other bag waits for the bag step's rest, and the sale goes on.
        worn = self.done(guildjobs.BAG_ACTION)
        step = self.found((worn,), spares=(8,))[0]
        self.assertEqual(guildjobs.SEAT_SELL_ACTION, step.action)
        sold = self.done(guildjobs.SEAT_SELL_ACTION, "delivered")
        step = self.found((worn, sold), spares=(8,), free_slots=3)[0]
        self.assertEqual(["withdraw guid:4"], [r.command for r in step.rows])

    def test_with_room_made_by_the_bags_the_totems_come_next(self):
        worn = self.done(guildjobs.BAG_ACTION)
        step = self.found((worn,), spares=(), free_slots=20)[0]
        self.assertEqual(["withdraw guid:4"], [r.command for r in step.rows])

    def test_a_deposit_makes_room_only_where_the_totems_have_none(self):
        facts = dict(spares=(), plan_sales=(), carried=(), plan_bank=(carried(7),))
        step = self.found(**facts)[0]
        self.assertEqual(["deposit guid:7"], [r.command for r in step.rows])
        step = self.found(free_slots=2, **facts)[0]
        self.assertEqual(["withdraw guid:4"], [r.command for r in step.rows])

    def test_a_seat_called_to_its_raid_is_left_alone(self):
        self.assertIsNone(self.found(raid_called=True)[0])

    def test_a_bag_still_to_be_bought_is_not_asked_here(self):
        walk = guildjobs.guildcorps.Row("job", "walk-to-vendor item:4497", "", "x")
        buy = guildjobs.guildcorps.Step(
            NAME, guildjobs.BAG_ACTION, 4497, "buys", walk=walk
        )
        m = member(NAME, rewarded=frozenset(), free_slots=8, level=60)
        found = guildjobs.death_loop_first(
            m, loop_of(), world(), self.SPENT, CAP, bag=guildbags.Recovery(buy)
        )
        self.assertIsNone(found[0])

    def test_the_whole_plan_hands_the_bag_to_the_held_member(self):
        row_ = guildjobs.guildcorps.Row("bot", "e Hitem:110:0", "", "x")
        wear = guildjobs.guildcorps.Step(
            NAME, guildjobs.BAG_ACTION, 110, "puts it on", rows=(row_,)
        )
        m = member(NAME, rewarded=frozenset(), free_slots=0, bag_slots=16, level=60)
        result = guildjobs.plan(
            [m], recent=self.SPENT, leveling=world(), cap=CAP,
            loops={NAME: loop_of()}, bags={NAME: guildbags.Recovery(wear)},
        )  # fmt: skip
        self.assertEqual([wear], list(result.steps))


if __name__ == "__main__":
    unittest.main()
