"""A raid seat puts on the better bag it carries, whoever's turn it is (#3731)."""

import unittest
from types import SimpleNamespace
from unittest import mock

import bag_upgrade
import guildbags
import guildjobs
from test_guildbags_handover import HERE, seat
from test_guildjobs import member

WORN = (6, 6, 8, 8)


def row(holder, guid, slots, bag, slot, entry, used=0):
    return dict(
        holder=holder, guid=guid, name="Sack of %d" % slots, slots=slots, bag=bag,
        slot=slot, used=used, entry=entry, subclass=0, instance_flags=0, bonding=0,
    )  # fmt: skip


def rows(name, base, *spares):
    """`name` wears WORN, full; a spare is (slots, the bag it lies in, its slot)."""
    worn = [
        row(name, base + n, size, 0, 19 + n, 100 + size, used=size)
        for n, size in enumerate(WORN)
    ]
    return worn + [
        row(name, base + 50 + n, size, bag, slot, 100 + size)
        for n, (size, bag, slot) in enumerate(spares)
    ]


class TheCopyTheServerFindsFirst(unittest.TestCase):
    """`e` names an item id: the server takes the first copy it meets, in the
    backpack and then in the worn bags in order. Seat 20 holds the bag that a
    swap replaces (the last of the smallest)."""

    def moves(self, *spares, backpack_used=16):
        found = bag_upgrade.members_from_rows(
            rows("Abel", 1000, *spares), ["Abel"], backpack_used={"Abel": backpack_used}
        )
        return bag_upgrade.self_equips(found)

    def test_a_copy_in_the_bag_to_be_replaced_is_met_first(self):
        # One in the replaced bag, one in a later bag: the order would name the
        # first, and a bag cannot take the place of the bag it lies in.
        self.assertEqual(self.moves((12, 1001, 0), (12, 1002, 0)), [])

    def test_that_copy_is_moved_out_when_there_is_room(self):
        (move,) = self.moves((12, 1001, 0), (12, 1002, 0), backpack_used=3)
        self.assertEqual((move.verb, move.guid), (bag_upgrade.MOVE_OUT_VERB, 1050))

    def test_a_copy_met_before_it_is_put_on(self):
        (move,) = self.moves((12, 1001, 0), (12, 0, 23))
        self.assertEqual((move.verb, move.guid), ("e", 1051))

    def test_another_kind_of_bag_is_put_on_instead(self):
        (move,) = self.moves((12, 1001, 0), (12, 1002, 0), (10, 1002, 1))
        self.assertEqual(move.entry, 110)


class EverySeatInEveryPass(unittest.IsolatedAsyncioTestCase):
    async def steps(self, members, found, backpack=None, busy=(), recent=()):
        from test_guildsocial_bridge import bridge

        with (
            mock.patch.object(bridge, "_fetch_bag_state", return_value=found),
            mock.patch.object(bridge, "_fetch_bag_vendors", return_value=[]) as vendors,
            mock.patch.object(bridge, "_fetch_bags_in_post", return_value=frozenset()),
            mock.patch.object(
                bridge, "_fetch_backpack_used", return_value=backpack or {}
            ),
        ):
            steps = await bridge.Bridge._job_bag_steps(
                SimpleNamespace(_bag_read_offset=0), members, recent, set(busy), HERE
            )
        return steps, vendors

    def crowd(self):
        return [member("Crowd%s" % chr(97 + n), free_slots=1) for n in range(20)]

    async def test_a_seat_whose_turn_it_is_not_puts_its_bag_on(self):
        members = self.crowd() + [seat("Yorick"), seat("Zed")]
        found = rows("Yorick", 1000, (12, 0, 23)) + rows("Zed", 2000, (12, 0, 23))
        steps, vendors = await self.steps(members, found)
        for name in ("Yorick", "Zed"):
            (order,) = steps[name].step.rows
            self.assertEqual((order.kind, order.command), ("bot", "e Hitem:112:0"))
        asked = {c.args[0].name for c in vendors.call_args_list}
        self.assertFalse(asked & {"Yorick", "Zed"}, "wearing asks no vendor")

    async def test_a_busy_a_fighting_and_a_cooling_seat_are_left_alone(self):
        found = rows("Zed", 2000, (12, 0, 23))
        self.assertIn("Zed", (await self.steps(self.crowd() + [seat("Zed")], found))[0])
        for other, busy in ((seat("Zed"), {"Zed"}), (seat("Zed", in_combat=True), ())):
            steps, _ = await self.steps(self.crowd() + [other], found, busy=busy)
            self.assertNotIn("Zed", steps)
        with mock.patch.object(guildjobs, "_cooling", return_value=True):
            steps, _ = await self.steps(self.crowd() + [seat("Zed")], found)
        self.assertNotIn("Zed", steps)

    async def test_the_room_in_the_backpack_is_read(self):
        found = rows("Zed", 2000, (12, 2001, 0))
        members = self.crowd() + [seat("Zed")]
        steps, _ = await self.steps(members, found, backpack={"Zed": 3})
        self.assertTrue(steps["Zed"].step.rows[0].command.startswith("ue "))
        steps, _ = await self.steps(members, found, backpack={"Zed": 16})
        self.assertNotIn("Zed", steps)


class WearingTakesNoTurnFromTheJobs(unittest.TestCase):
    def test_every_seat_with_a_bag_to_wear_gets_its_order_in_one_pass(self):
        seats = [seat("Seat%s" % chr(97 + n)) for n in range(9)]
        steps = {}
        for n, one in enumerate(seats):
            found = rows(one.name, 1000 * (n + 1), (12, 0, 23))
            (bags,) = bag_upgrade.members_from_rows(found, [one.name])
            steps[one.name] = guildbags.wear(one, bags)
        plan = guildjobs.plan(seats, bags=steps)
        wearing = {s.holder for s in plan.steps if s.action == guildjobs.BAG_ACTION}
        self.assertEqual(wearing, {s.name for s in seats})


if __name__ == "__main__":
    unittest.main()
