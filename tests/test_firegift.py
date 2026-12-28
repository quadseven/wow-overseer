"""Which Molten Core seat an unbound fire resistance piece goes to (#4768).

The expected answers are the ticket's rules: the tank or healer seat of the
same guild that gains most, a seat's own best piece stays where it is, and
armor type and weapon rules hold.
"""

import unittest

import firegift
import fireplan
from test_gearrouting import WARRIOR_SKILLS, member, piece

PRIEST, HUNTER, MAGE = 5, 3, 8
HOLY = "14898,15011,15031"
CLOTH, LEATHER, PLATE = 1, 2, 4
HEAD, CHEST, CLOAK, STAFF = 1, 5, 16, 17


def healer(name, guild="Cave"):
    return member(name, PRIEST, 60, HOLY, skills="415,136,54", guild=guild)


def warrior(name, guild="Cave"):
    return member(name, 1, 60, "12809", skills=WARRIOR_SKILLS + ",293", guild=guild)


def other(name, guild="Cave"):
    return member(name, MAGE, 60, "12873", skills="415,136", guild=guild)


def fire(name, inv, amount, subclass=CLOTH, **kw):
    return piece(name, inv, subclass=subclass, fire_res=amount, req=40, **kw)


HEALERS = {"Ann": fireplan.HEALER, "Bea": fireplan.HEALER}
MEMBERS = [healer("Ann"), healer("Bea"), other("Zed")]


def plan(gear, *, seats=None, members=MEMBERS, banked=(), **kw):
    return firegift.plan(
        HEALERS if seats is None else seats, members, gear, banked, **kw
    )


def sent(gifts):
    return {r.item: r.wearer for r in gifts.routes}


class TheSeatThatGainsMost(unittest.TestCase):
    def test_the_seat_with_the_bigger_gain_gets_it(self):
        gear = [
            fire("Old Hood", HEAD, 7, holder="Ann", slot=0),
            fire("Fire Hood", HEAD, 10, holder="Zed"),
        ]
        gifts = plan(gear)
        self.assertEqual({"Fire Hood": "Bea"}, sent(gifts))
        (route,) = gifts.routes
        self.assertEqual("Zed", route.holder)
        self.assertIn("+10 fire resistance", route.reason)

    def test_nobody_gets_a_piece_that_adds_nothing(self):
        gear = [
            fire("Hood A", HEAD, 10, holder="Ann", slot=0),
            fire("Hood B", HEAD, 12, holder="Bea"),
            fire("Fire Hood", HEAD, 10, holder="Zed"),
        ]
        self.assertEqual({}, sent(plan(gear)))

    def test_on_a_tie_the_seat_with_less_gets_it(self):
        gear = [
            fire("Old Robe", CHEST, 7, holder="Ann", slot=4),
            fire("Fire Hood", HEAD, 10, holder="Zed"),
        ]
        self.assertEqual({"Fire Hood": "Bea"}, sent(plan(gear)))

    def test_two_pieces_for_one_slot_go_to_two_seats(self):
        gear = [
            fire("Hood A", HEAD, 10, holder="Zed"),
            fire("Hood B", HEAD, 10, holder="Zed"),
        ]
        self.assertEqual({"Ann", "Bea"}, set(sent(plan(gear)).values()))

    def test_a_piece_the_seat_has_in_its_own_bank_counts(self):
        gear = [fire("Fire Hood", HEAD, 10, holder="Zed")]
        banked = [fire("Banked Hood", HEAD, 10, holder="Ann")]
        self.assertEqual({"Fire Hood": "Bea"}, sent(plan(gear, banked=banked)))

    def test_a_seat_at_its_target_gets_nothing(self):
        gear = [
            fire("Huge Robe", CHEST, 60, holder="Ann", slot=4),
            fire("Fire Hood", HEAD, 10, holder="Zed"),
        ]
        self.assertEqual({}, sent(plan(gear, seats={"Ann": fireplan.HEALER})))


class WhatDoesNotMove(unittest.TestCase):
    def test_a_bound_piece(self):
        for kw in ({"bonding": 1}, {"instance_flags": 1}):
            with self.subTest(**kw):
                gear = [fire("Fire Hood", HEAD, 10, holder="Zed", **kw)]
                self.assertEqual({}, sent(plan(gear)))

    def test_a_piece_of_another_guild(self):
        gear = [fire("Fire Hood", HEAD, 10, holder="Far", guild="Hollow")]
        self.assertEqual(
            {}, sent(plan(gear, members=[*MEMBERS, other("Far", "Hollow")]))
        )

    def test_a_worn_a_kept_and_a_handed_over_piece(self):
        worn = [fire("Fire Hood", HEAD, 10, holder="Zed", slot=0)]
        self.assertEqual({}, sent(plan(worn)))
        gear = [fire("Fire Hood", HEAD, 10, holder="Zed", guid=77)]
        self.assertEqual({}, sent(plan(gear, keep_names=("Fire Hood",))))
        self.assertEqual({}, sent(plan(gear, handed=frozenset({77}))))

    def test_a_barred_seat_is_passed_over(self):
        gear = [fire("Fire Hood", HEAD, 10, holder="Zed", guid=77)]
        self.assertEqual({"Fire Hood": "Ann"}, sent(plan(gear)))
        self.assertEqual({"Fire Hood": "Bea"}, sent(plan(gear, barred={("Ann", 77)})))

    def test_a_seat_keeps_its_own_best_and_gives_its_second(self):
        gear = [
            fire("Best Hood", HEAD, 10, holder="Ann", guid=1),
            fire("Second Hood", HEAD, 7, holder="Ann", guid=2),
        ]
        gifts = plan(gear)
        self.assertEqual({"Second Hood": "Bea"}, sent(gifts))
        self.assertEqual({1}, gifts.held)

    def test_a_seats_bound_best_is_held_too(self):
        gear = [fire("Bound Hood", HEAD, 10, holder="Ann", guid=1, bonding=1)]
        self.assertEqual({1}, plan(gear).held)


class ArmorAndWeapons(unittest.TestCase):
    SEATS = {"Tom": fireplan.TANK}
    MEMBERS = [warrior("Tom"), other("Zed")]

    def test_a_tank_gets_plate_and_a_cloak_and_no_lighter_armor(self):
        for name, inv, subclass, goes in (
            ("Plate Helm", HEAD, PLATE, True),
            ("Leather Cap", HEAD, LEATHER, False),
            ("Fire Cloak", CLOAK, CLOTH, True),
        ):
            with self.subTest(name):
                gear = [fire(name, inv, 10, subclass, holder="Zed")]
                got = sent(plan(gear, seats=self.SEATS, members=self.MEMBERS))
                self.assertEqual({name: "Tom"} if goes else {}, got)

    def test_no_seat_gets_a_weapon_for_its_fire(self):
        gear = [fire("Fire Staff", STAFF, 10, 10, holder="Zed", item_class=2)]
        self.assertEqual({}, sent(plan(gear)))

    def test_an_off_hand_goes_to_a_seat_with_a_free_hand(self):
        """Ann's staff takes both hands and no other main hand is there."""
        staff = piece("Staff", STAFF, 2, 10, holder="Ann", slot=15)
        orb = fire("Fire Orb", 23, 6, 0, holder="Zed")
        only_ann = {"Ann": fireplan.HEALER}
        self.assertEqual({}, sent(plan([staff, orb], seats=only_ann)))
        mace = piece("Mace", 21, 2, 4, holder="Ann", slot=15)
        self.assertEqual({"Fire Orb": "Ann"}, sent(plan([mace, orb], seats=only_ann)))


class FromTheBank(unittest.TestCase):
    def test_a_banked_piece_is_routed_and_named_as_banked(self):
        banked = [fire("Fire Hood", HEAD, 10, holder="Zed", guid=5)]
        gifts = plan([], banked=banked)
        self.assertEqual({"Fire Hood": "Ann"}, sent(gifts))
        self.assertEqual({5: "Ann"}, gifts.from_bank)

    def test_a_piece_in_the_bags_is_not(self):
        gifts = plan([fire("Fire Hood", HEAD, 10, holder="Zed")])
        self.assertEqual({}, gifts.from_bank)


if __name__ == "__main__":
    unittest.main()
