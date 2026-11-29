"""Every white weapon worn at level 50 and up names why it stays (#2372).

Measured on the dev realm on 2026-11-28: guild members at 50 and up wore 22
white weapons in the main hand, off hand or ranged slot, 8 of them throwing
weapons, the same count as eleven days before, and no log line said why any
one of them stayed. Fixtures follow those members: a level 60 rogue with a
white Rondel (item level 44) in each hand, a level 60 warrior with a white
throwing knife (item level 16) in the ranged slot.
"""

import pathlib
import unittest

import bag_pressure
import gear
import whiteweapon

HERE = pathlib.Path(__file__).resolve().parents[1]

ROGUE, WARRIOR = 4, 1


def worn(name, class_id, level, slot, inv, ilvl, quality, item):
    return {
        "name": name,
        "class_id": class_id,
        "level": level,
        "equipment_slot": slot,
        "inventory_type": inv,
        "item_level": ilvl,
        "quality": quality,
        "item_name": item,
    }


def rogue(level=60, quality=1):
    return [
        worn("Elbow", ROGUE, level, 15, 13, 44, quality, "Rondel"),
        worn("Elbow", ROGUE, level, 16, 13, 44, quality, "Rondel"),
    ]


# The holder: the route leaves a holder it read nothing about alone.
HOLDER = [worn("High", 2, 60, 15, 17, 56, 3, "Greatsword")]


def warrior():
    return [
        worn("Big", WARRIOR, 60, 15, 13, 53, 2, "Smashing Star"),
        worn("Big", WARRIOR, 60, 17, 25, 16, 1, "Keen Throwing Knife"),
    ]


def carried(holder, guid, name, inv, subclass, ilvl, quality=3, **over):
    row = {
        "holder": holder,
        "item_guid": guid,
        "entry": guid,
        "name": name,
        "quality": quality,
        "item_level": ilvl,
        "required_level": ilvl - 5,
        "allowable_class": -1,
        "inventory_type": inv,
        "item_class": gear.ITEM_CLASS_WEAPON,
        "item_subclass": subclass,
        "instance_flags": 0,
        "has_effect": 0,
        "bonding": 2,
    }
    row.update(over)
    return row


class _Member:
    def __init__(self, name):
        self.name = name
        self.online = True


def reasons(equipped, gear_rows=(), grants=(), online=None):
    names = online if online is not None else sorted({r["name"] for r in equipped})
    return bag_pressure.white_weapon_reasons(
        list(gear_rows), equipped, [], [_Member(n) for n in names], grants
    )


class WornWhites(unittest.TestCase):
    def test_a_white_weapon_at_60_is_found_in_each_hand(self):
        whites = whiteweapon.worn_whites(rogue())

        self.assertEqual(
            [(15, "Rondel", 44), (16, "Rondel", 44)],
            [(w.position, w.item, w.item_level) for w in whites],
        )

    def test_green_gear_below_50_or_a_white_shield_is_not_a_white_weapon(self):
        rows = (
            rogue(quality=2)
            + rogue(level=49)
            + [worn("Tank", WARRIOR, 60, 16, 14, 40, 1, "Buckler")]
        )

        self.assertEqual([], whiteweapon.worn_whites(rows))

    def test_a_row_without_quality_is_left_out(self):
        row = dict(rogue()[0])
        del row["quality"]

        self.assertEqual([], whiteweapon.worn_whites([row]))


class NamedReasons(unittest.TestCase):
    def test_no_source_in_the_guild_is_said_for_each_white_weapon(self):
        lines = reasons(rogue())

        self.assertEqual(2, len(lines))
        self.assertIn(
            "Elbow (level 60) keeps white Rondel in the main hand (item level 44)",
            lines[0],
        )
        self.assertIn("off hand", lines[1])
        for line in lines:
            self.assertIn("no online guildmate carries a green or better", line)

    def test_a_guildmate_green_routed_to_the_wearer_is_named(self):
        widowmaker = carried("High", 72095053, "Widowmaker", 13, 15, 47)
        decided = bag_pressure.guild_routes_from_rows(
            [widowmaker], rogue() + HOLDER, [], [_Member("Elbow"), _Member("High")]
        )

        lines = reasons(rogue(), [widowmaker], decided.grants)

        self.assertIn(
            "High carries Widowmaker (item level 47, +3) for it; the guild route "
            "hands it over when the two can meet",
            lines[0],
        )

    def test_a_green_routed_to_someone_else_says_who(self):
        widowmaker = carried("High", 72095053, "Widowmaker", 13, 15, 47)
        other = worn("Sneak", ROGUE, 60, 15, 13, 20, 2, "Dirk")
        decided = bag_pressure.guild_routes_from_rows(
            [widowmaker],
            rogue() + [other] + HOLDER,
            [],
            [_Member("Elbow"), _Member("High"), _Member("Sneak")],
        )

        lines = reasons(rogue() + [other], [widowmaker], decided.grants)

        self.assertIn("the guild route gives it to Sneak first", lines[0])

    def test_an_effect_weapon_says_the_route_cannot_price_it(self):
        scalpel = carried(
            "Coom", 76984205, "Bloodletter Scalpel", 13, 7, 46, has_effect=1
        )

        lines = reasons(rogue(), [scalpel])

        self.assertIn("Coom carries Bloodletter Scalpel", lines[0])
        self.assertIn("an effect item level cannot price", lines[0])

    def test_a_routable_source_is_named_before_a_bigger_one_held_back(self):
        scalpel = carried(
            "Coom", 76984205, "Bloodletter Scalpel", 13, 7, 60, has_effect=1
        )
        widowmaker = carried("High", 72095053, "Widowmaker", 13, 15, 47)
        decided = bag_pressure.guild_routes_from_rows(
            [widowmaker], rogue() + HOLDER, [], [_Member("Elbow"), _Member("High")]
        )

        lines = reasons(rogue(), [scalpel, widowmaker], decided.grants)

        self.assertIn("High carries Widowmaker", lines[0])
        self.assertIn("1 other piece(s) could also replace it", lines[0])

    def test_a_bound_or_white_or_lower_piece_is_no_source(self):
        rows = [
            carried("A", 1, "Bound Blade", 13, 15, 50, instance_flags=1),
            carried("B", 2, "Plain Dirk", 13, 15, 50, quality=1),
            carried("C", 3, "Old Dirk", 13, 15, 40),
        ]

        for line in reasons(rogue(), rows):
            self.assertIn("no online guildmate carries", line)

    def test_a_white_throwing_weapon_names_a_carried_green_gun(self):
        gun = carried("Bork", 7, "Percussion Shotgun", 26, 3, 50)

        lines = reasons(warrior(), [gun])

        self.assertEqual(1, len(lines))
        self.assertIn(
            "Big (level 60) keeps white Keen Throwing Knife in the ranged slot "
            "(item level 16): Bork carries Percussion Shotgun",
            lines[0],
        )

    def test_a_member_the_route_did_not_read_gets_no_line(self):
        self.assertEqual([], reasons(rogue(), online=[]))


class TheBridgeLogsThem(unittest.TestCase):
    bridge = (HERE / "bridge.py").read_text(encoding="utf-8")

    def sql(self, name):
        sql = self.bridge[self.bridge.index(name + " = (") :]
        return sql[: sql.index("\n)\n")]

    def test_both_equipped_reads_carry_quality_and_the_item_name(self):
        for name in ("_FAMILY_EQUIPPED_SQL", "_FAMILY_EQUIPPED_ROLES_SQL"):
            with self.subTest(sql=name):
                sql = self.sql(name)
                self.assertIn("it.Quality AS quality", sql)
                self.assertIn("it.name AS item_name", sql)

    def test_the_route_pass_logs_every_reason_before_it_can_return(self):
        body = self.bridge[self.bridge.index("async def _guild_route_once(") :]
        body = body[: body.index("\n    async def ")]
        logged = body.index(
            '_log_changed("white weapons", bag_pressure.white_weapon_reasons('
        )
        self.assertLess(logged, body.index("if not decided.grants:"))
        self.assertIn("capped=False", body[logged : logged + 400])


if __name__ == "__main__":
    unittest.main()
