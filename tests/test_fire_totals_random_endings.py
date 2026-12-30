"""Tests for random 'of Fire Resistance' endings in site and gate totals (#4750)."""

import unittest

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import armory
    import fireplan
    import guildsocial
    import raidgear
    import raidready
    import raidsupply
    from apiv2 import raidteams

BOOK = armory.ItemBook.load(".")


class TestFireTotalsRandomEndings(unittest.TestCase):
    def test_sql_reads_random_property_for_site_and_gate(self):
        for sql in (guildsocial.FIRE_OWNED_SQL, raidteams.WORN_SQL, raidgear.WORN_SQL):
            self.assertIn("randomPropertyId", sql)
            self.assertIn("enchantments", sql)
        self.assertIn("randomPropertyId <> 0", guildsocial.FIRE_OWNED_SQL)

    def test_guildsocial_fire_seat_totals_counts_random_fire_endings(self):
        seats = {"TankA": fireplan.MAIN_TANK, "HealA": fireplan.HEALER}
        rows = [
            {
                "name": "TankA",
                "class_id": 1,
                "entry": 11977,
                "InventoryType": 11,
                "inventory_type": 11,
                "subclass": 0,
                "fire_res": 0,
                "random_property_id": 1416,  # +18 FR ring
                "enchantments": "",
            },
            {
                "name": "TankA",
                "class_id": 1,
                "entry": 15633,
                "InventoryType": 14,
                "inventory_type": 14,
                "subclass": 6,
                "fire_res": 0,
                "random_property_id": 1411,  # +13 FR shield
                "enchantments": "",
            },
            {
                "name": "HealA",
                "class_id": 5,
                "entry": 14315,
                "InventoryType": 7,
                "inventory_type": 7,
                "subclass": 1,
                "fire_res": 0,
                "random_property_id": 1424,  # +26 FR cloth legs
                "enchantments": "",
            },
        ]
        entries, slots, totals = guildsocial.fire_seat_totals(seats, rows, book=BOOK)
        self.assertEqual(totals["TankA"], 31)
        self.assertEqual(totals["HealA"], 26)
        self.assertEqual(slots["TankA"][10], 18)
        self.assertEqual(slots["TankA"][16], 13)
        self.assertIn(11977, entries["TankA"])

    def test_raidready_and_raidsupply_count_random_fire_endings(self):
        worn_rows = [
            {
                "name": "TankA",
                "slot": 10,
                "fire_res": 0,
                "random_property_id": 1416,  # +18 FR
                "enchantments": "",
            },
            {
                "name": "TankA",
                "slot": 8,
                "fire_res": 10,
                "random_property_id": 0,
                "enchantments": "",
            },
        ]
        self.assertEqual(raidready.fire_resistance(worn_rows, book=BOOK), {"TankA": 28})
        # Default book also decodes random endings when book is omitted.
        self.assertEqual(raidready.fire_resistance(worn_rows), {"TankA": 28})
        worn_map = raidsupply._worn_fire(worn_rows, book=BOOK)
        self.assertEqual(sum(f for _s, f in worn_map["TankA"]), 28)

        _att, fire, _cons = raidteams.raid_fields(
            {"attuned": [], "worn": worn_rows, "consumables": []}
        )
        self.assertEqual(fire, {"TankA": 28})


if __name__ == "__main__":
    unittest.main()
