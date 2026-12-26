import unittest

import equipscore


def piece(guid, inventory_type, fire, **fields):
    return {
        "item_guid": guid,
        "entry": guid,
        "item_class": 4,
        "item_subclass": 0,
        "inventory_type": inventory_type,
        "fire_res": fire,
        **fields,
    }


class MoltenCoreFireLoadoutTest(unittest.TestCase):
    def setUp(self):
        self.wearer = equipscore.Wearer("Testbear", 11, 58)

    def picks(self, pieces, seat="main tank", wearer=None):
        return tuple(
            row["item_guid"]
            for row in equipscore.mc_fire_loadout(seat, wearer or self.wearer, pieces)
        )

    def test_only_seats_with_fire_targets_change_gear(self):
        cloak = piece(1, 16, 12)
        # The seat policy gives damage no target, but all three support seats one.
        self.assertEqual((), self.picks([cloak], "ranged"))
        for seat in ("main tank", "tank", "healer"):
            with self.subTest(seat=seat):
                self.assertEqual((1,), self.picks([cloak], seat))
        self.assertEqual((), self.picks([]))

    def test_best_legal_owned_piece_beats_normal_gear_in_shared_chest_slot(self):
        worn = piece(1, 5, 0, equipment_slot=4, item_level=70)
        bagged = piece(2, 5, 10)
        banked = piece(3, 20, 12, place="bank")
        too_high = piece(4, 20, 25, required_level=59)
        wrong_class = piece(5, 5, 30, allowable_class=1)  # Warrior bit.
        needs_plate = piece(6, 5, 40, item_subclass=4)
        # Chest and robe share a slot. The +12 robe wins after rejecting
        # the higher-level, warrior-only and unlearned armor candidates.
        rows = [worn, bagged, banked, too_high, wrong_class, needs_plate]
        self.assertEqual((3,), self.picks(rows))
        # Ordinary gear scoring still prefers the worn chest to FR alone.
        self.assertEqual((), equipscore.choose(self.wearer, [worn], rows[1:]))

    def test_unique_ring_counts_once_and_equal_fire_preserves_worn_piece(self):
        ring = piece(1, 11, 15, item_flags=0x80000)
        duplicate = {**ring, "item_guid": 2}
        other = piece(3, 11, 10)
        worn = piece(4, 11, 10, equipment_slot=10)
        rows = [ring, duplicate, other, worn]
        # +15 unique and the worn +10 win; the equal +10 is not a swap.
        self.assertEqual((1,), self.picks(rows))
        self.assertEqual((1,), self.picks(reversed(rows)))
        # Identical rings without the unique flag can fill both slots.
        plain = {**ring, "item_flags": 0}
        self.assertEqual((1, 2), self.picks([plain, {**plain, "item_guid": 2}]))

    def test_compare_two_hander_to_both_hands_together(self):
        wearer = equipscore.Wearer("Testcaster", 8, 60, skills=frozenset({136, 173}))
        staff = piece(1, 17, 15, item_class=2, item_subclass=10, equipment_slot=15)
        dagger = piece(2, 13, 0, item_class=2, item_subclass=15)
        held = piece(3, 23, 20)
        # An offhand cannot replace the staff on its own. A legal dagger
        # unlocks +20 and must be fitted before the offhand.
        self.assertEqual((), self.picks([staff, held], "healer", wearer))
        self.assertEqual((2, 3), self.picks([staff, dagger, held], "healer", wearer))

    def test_protection_tank_keeps_a_shield(self):
        wearer = equipscore.Wearer(
            "Testguard", 1, 60, skills=frozenset({43, 55, 433}), shield_tank=True
        )
        sword = piece(1, 13, 0, item_class=2, item_subclass=7, equipment_slot=15)
        shield = piece(2, 14, 0, item_subclass=6, equipment_slot=16)
        two_hand = piece(3, 17, 30, item_class=2, item_subclass=8)
        fire_shield = piece(4, 14, 8, item_subclass=6)
        # The +30 two-hander would strip the shield; +8 is the legal upgrade.
        self.assertEqual(
            (4,), self.picks([sword, shield, two_hand, fire_shield], wearer=wearer)
        )
