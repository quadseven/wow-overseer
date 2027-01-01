"""A shaman's totems stay in its bags, and banked ones come back out.

Every totem spell asks for its totem item in the bags. They have no sale price, so
the item plan banked them, and a shaman without them stood in its fights and cast
nothing.
"""

import unittest
from dataclasses import replace
from unittest import mock

import bank
import classquest
import disposition
import guildjobs
import seatbags
from itemplan import BANK_PERSONAL, KEEP_CARRY, Context
from test_classquest import book, who
from test_guild_seat_bags import BANKER, SEAT, carried, seat
from test_guildjobs import member, only_step, plan
from test_guildsocial_bridge import bridge
from test_itemplan import member as holder
from test_itemplan import one, stack

SHAMAN = 7
EARTH, AIR = 5175, 5178


class ThePlanKeepsThem(unittest.TestCase):
    # The class spells were read, and no spell uses a totem up.
    CTX = Context(fire_gear=frozenset(), class_reagents={})

    def totem(self, entry, **kw):
        return stack(
            entry=entry, name="Totem", subclass=1, bind=1, soulbound=True, **kw
        )

    def test_each_totem_is_carried_in_full_bags_too(self):
        for entry in sorted(disposition.CLASS_TOOLS):
            with self.subTest(entry=entry):
                t = self.totem(entry)
                got = one([t], [holder(cls=SHAMAN, carried_slots=1)], t, self.CTX)
                self.assertEqual(KEEP_CARRY, got.route)

    def test_another_thing_without_a_price_still_goes_to_the_bank(self):
        t = self.totem(5179)
        got = one([t], [holder(cls=SHAMAN, carried_slots=1)], t, self.CTX)
        self.assertEqual(BANK_PERSONAL, got.route)


class TheSeatFetchesThem(unittest.TestCase):
    def seat(self, **kw):
        return seat(**kw)

    def attach(self, m, pairs=((SEAT, 9), (SEAT, 4))):
        return seatbags.attach_tools([m], pairs, lambda maps: (BANKER,), 20_000)[0]

    def first(self, m):
        return guildjobs.seat_loop_first(m, (), (), 20_000)

    def test_it_walks_to_a_banker_and_takes_them_out(self):
        step = self.first(self.attach(self.seat(free_slots=8)))
        self.assertEqual(guildjobs.SEAT_BANK_ACTION, step.action)
        self.assertEqual(
            ["withdraw guid:4", "withdraw guid:9"], [r.command for r in step.rows]
        )

    def test_it_goes_before_a_deposit_and_takes_what_has_room(self):
        m = self.seat(free_slots=1, plan_bank=(carried(guid=5),))
        step = self.first(self.attach(m))
        self.assertEqual(["withdraw guid:4"], [r.command for r in step.rows])

    def test_with_no_room_the_seat_puts_something_down_first(self):
        m = self.seat(free_slots=0, plan_bank=(carried(guid=5),))
        step = self.first(self.attach(m))
        self.assertEqual(["deposit guid:5"], [r.command for r in step.rows])

    def before_quest(self, recent=(), **kw):
        m = self.attach(self.seat(free_slots=8, **kw))
        return guildjobs.tools_before_quest(m, recent, 20_000)

    def test_the_trip_goes_before_the_class_quest_once_a_rest(self):
        step = self.before_quest()
        self.assertEqual(2, len(step.rows))
        tried = guildjobs.Recent(SEAT, guildjobs.SEAT_BANK_ACTION, 5, "delivered")
        self.assertIsNone(self.before_quest((tried,)))

    def test_a_seat_called_to_its_raid_or_in_a_fight_does_not_go(self):
        self.assertIsNone(self.before_quest(raid_called=True))
        self.assertIsNone(self.before_quest(in_combat=True))

    def test_a_raid_seats_turn_is_kept_for_it(self):
        m = self.seat(free_slots=20)
        self.assertFalse(guildjobs._bag_turn_due(m))
        self.assertTrue(guildjobs._bag_turn_due(self.attach(m)))

    def test_nothing_banked_asks_nothing(self):
        self.assertIsNone(self.first(self.attach(self.seat(free_slots=8), ())))

    def test_the_family_is_left_to_its_own_bank_pass(self):
        m = self.seat(role=guildjobs.FAMILY)
        self.assertEqual((), self.attach(m).banked_tools)


class AWholeGuildPass(unittest.TestCase):
    def does(self, **kw):
        facts = dict(level=60, alive=True, free_slots=9, bag_slots=48, banker=BANKER)
        m = who(SEAT, **{**facts, **kw})
        step = only_step(plan([m], classes=book()), SEAT)
        return step and step.action

    def test_the_totems_are_fetched_before_the_class_quest(self):
        for role in (guildjobs.RAIDER, guildjobs.MAINTENANCE):
            with self.subTest(role=role):
                self.assertEqual(
                    guildjobs.SEAT_BANK_ACTION, self.does(role=role, banked_tools=(4,))
                )
                self.assertEqual(classquest.ACTION, self.does(role=role))


class TheRosterFetchesThem(unittest.TestCase):
    def wanted(self, entry, stays):
        item = disposition.Item("Earth Totem", known=True, quest_item=False)
        held = bank.Holding("Ann", 4, bank.BANK, 1, 0, item, template_id=entry)
        storage = mock.Mock(
            routed={},
            spare=(),
            dropped_second_sets=(),
            plan_leaves={},
            plan_stays=stays,
        )
        who = bank.Member("Ann", 60, 5, 5, banked=(held,))
        family = disposition.Family()
        return bank._wanted_back(held, who, family, {}, storage)

    def test_a_totem_the_plan_leaves_in_the_bank_is_wanted_back(self):
        self.assertIn("class spells", self.wanted(EARTH, stays={4}))


class TheBridgeReadsThem(unittest.TestCase):
    def test_only_shamans_outside_the_family_are_read(self):
        members = [
            replace(member("Ann"), class_id=SHAMAN, role=guildjobs.RAIDER),
            replace(member("Bob"), class_id=8, role=guildjobs.RAIDER),
            replace(member("Cid"), class_id=SHAMAN, role=guildjobs.FAMILY),
        ]
        read = mock.Mock(return_value={("Ann", 4)})
        with (
            mock.patch.multiple(
                bridge,
                _fetch_banked_class_tools=read,
                _read_seat_bags=mock.Mock(),
                _fetch_banker_spots=lambda maps: (BANKER,),
                _fire_gift_pieces=lambda: {},
                _mustering_raid_seats=lambda: (),
            ),
            mock.patch.object(seatbags, "relieve", lambda ms, *a, **k: (ms, ())),
        ):
            out, _lines = bridge._seat_bag_relief(members, 20_000)
        read.assert_called_once_with(["Ann"])
        self.assertEqual([(4,), (), ()], [m.banked_tools for m in out])


if __name__ == "__main__":
    unittest.main()
