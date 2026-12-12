"""A stack a sale path lets go goes to the family enchanter first (#2411, #1978).

Both family enchanters read Enchanting 1 on 2026-11-13 with no dust in their
bags, while the sale paths walked disenchantable greens to vendors. The rule
is `bag_pressure.disenchant_route`; `bridge._insert_sell` asks it after the
keep marks and the epic gate, so it never widens what may leave the guild.
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import bag_pressure  # noqa: E402
import lootpolicy  # noqa: E402

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)


def function_text(name: str) -> str:
    """One top-level bridge function, by its text: def to the next def."""
    start = BRIDGE.index("\ndef %s(" % name)
    return BRIDGE[start : BRIDGE.index("\ndef ", start + 1)]


def facts(**kw):
    base = dict(
        item_class=4, quality=2, disenchant_id=1, required_skill=1, soulbound=False
    )
    base.update(kw)
    return bag_pressure.DisenchantFacts(**base)


ENCHANTERS = {"Og": 30}


class TheRoute(unittest.TestCase):
    def test_the_enchanter_disenchants_what_it_would_have_sold(self):
        self.assertEqual(
            (bag_pressure.DISENCHANT, "Og"),
            bag_pressure.disenchant_route("Og", facts(soulbound=True), ENCHANTERS),
        )

    def test_a_sibling_gives_a_bind_on_equip_item_to_the_enchanter(self):
        self.assertEqual(
            (bag_pressure.GIVE_TO_ENCHANTER, "Og"),
            bag_pressure.disenchant_route("Grug", facts(), ENCHANTERS),
        )

    def test_a_soulbound_item_off_the_enchanter_is_still_sold(self):
        self.assertIsNone(
            bag_pressure.disenchant_route("Grug", facts(soulbound=True), ENCHANTERS)
        )

    def test_skill_gates_the_item_level(self):
        """RequiredDisenchantSkill above the enchanter's Enchanting: sold."""
        self.assertIsNone(
            bag_pressure.disenchant_route("Og", facts(required_skill=50), ENCHANTERS)
        )
        self.assertIsNone(
            bag_pressure.disenchant_route("Grug", facts(required_skill=50), ENCHANTERS)
        )

    def test_the_core_gate_is_copied_exactly(self):
        for why, f in (
            ("not gear", facts(item_class=7)),
            ("grey", facts(quality=0)),
            ("white", facts(quality=1)),
            ("legendary", facts(quality=5)),
            ("no DisenchantID", facts(disenchant_id=0)),
            ("never disenchantable", facts(required_skill=-1)),
        ):
            with self.subTest(why=why):
                self.assertIsNone(bag_pressure.disenchant_route("Og", f, ENCHANTERS))
        for quality in (2, 3, 4):
            with self.subTest(quality=quality):
                self.assertIsNotNone(
                    bag_pressure.disenchant_route(
                        "Og", facts(quality=quality), ENCHANTERS
                    )
                )

    def test_an_unread_item_is_sold_as_before(self):
        self.assertIsNone(bag_pressure.disenchant_route("Og", None, ENCHANTERS))

    def test_no_enchanter_no_route(self):
        self.assertIsNone(bag_pressure.disenchant_route("Grug", facts(), {}))

    def test_the_most_skilled_enchanter_takes_a_give_by_name_on_a_tie(self):
        self.assertEqual(
            (bag_pressure.GIVE_TO_ENCHANTER, "Ab"),
            bag_pressure.disenchant_route("Grug", facts(), {"Og": 5, "Ab": 5}),
        )
        self.assertEqual(
            (bag_pressure.GIVE_TO_ENCHANTER, "Og"),
            bag_pressure.disenchant_route("Grug", facts(), {"Og": 9, "Ab": 5}),
        )


class TheSaleAsksTheRouteLast(unittest.TestCase):
    def setUp(self):
        self.body = function_text("_insert_sell")

    def test_after_the_keep_marks_and_the_epic_gate(self):
        keep = self.body.index("_KEEP.blocks(")
        epic = self.body.index("_loot_policy_blocks(")
        route = self.body.index("_disenchant_instead(")
        insert = self.body.index("INSERT INTO overseer_command")
        self.assertLess(keep, route)
        self.assertLess(epic, route)
        self.assertLess(route, insert)

    def test_the_route_has_its_own_switch_and_fails_open_to_the_sale(self):
        body = function_text("_disenchant_instead")
        self.assertIn("if not DISENCHANT_ROUTE:", body)
        # A database or connection fault falls back to the sale; a bug raises.
        self.assertIn("except (pymysql.err.MySQLError, OSError):", body)
        self.assertIn(
            'DISENCHANT_ROUTE = os.environ.get("DISENCHANT_ROUTE", "0") == "1"', BRIDGE
        )

    def test_a_standing_row_holds_the_item_at_any_age(self):
        self.assertIn(
            "status IN ('pending', 'claimed')",
            BRIDGE[BRIDGE.index("_DISENCHANT_ROUTED_SQL = (") :][:400],
        )

    def test_a_routed_item_is_not_written_twice(self):
        body = function_text("_disenchant_instead")
        self.assertLess(body.index("_DISENCHANT_ROUTED_SQL"), body.index("INSERT INTO"))


class TheEnchantersAreTheGuildsToo(unittest.TestCase):
    """The materials come from the whole guild, not the ten family members.

    On 2026-11-15 the guilds' tradable skill-1 and skill-25 greens sat in the
    bags of non-roster members (28 to 35 holders a guild) while the enchanter
    read was keyed on the holder's roster family, so a member with no family
    could never route a stack to Og or Oz (#2411).
    """

    def setUp(self):
        self.sql = BRIDGE[BRIDGE.index("_FAMILY_ENCHANTERS_SQL = (") :]
        self.sql = self.sql[: self.sql.index("\n)\n") + 3]
        self.body = function_text("_family_enchanters")

    def test_a_guildmate_with_enchanting_is_an_enchanter(self):
        self.assertIn("guild_member", self.sql)
        self.assertIn("gm.guildid", self.sql)

    def test_the_family_rule_still_holds(self):
        self.assertIn("r.family = (SELECT r2.family", self.sql)

    def test_only_an_enabled_roster_member_is_asked_to_disenchant(self):
        """The module's disenchant queue reads the roster; a non-roster
        enchanter could be handed an item and never break it down."""
        self.assertIn("r.enabled = 1", self.sql)
        self.assertIn("FROM overseer_roster r", self.sql)

    def test_the_holder_is_bound_once_per_placeholder(self):
        marks = self.sql.count("%s")
        self.assertEqual(2, marks)
        self.assertIn("(holder, holder)", self.body)

    def test_a_guild_member_with_no_family_routes_a_give_to_the_enchanter(self):
        self.assertEqual(
            (bag_pressure.GIVE_TO_ENCHANTER, "Oz"),
            bag_pressure.disenchant_route("Zarnok", facts(), {"Oz": 13, "Groovy": 0}),
        )


class TheNamedDisenchantWaitsForTheGift(unittest.TestCase):
    """A named row written with the give can time out in transit (#2411).

    The diagnosis read a named disenchant that ended because the item never
    reached the enchanter inside the module's window, while the transfer
    itself took longer. The give is therefore the only row written up front;
    the disenchant is written by a later pass, and only for an item the
    enchanter is actually carrying then.
    """

    GIFTS = (("Oz", "guid:41"),)

    def test_a_delayed_gift_is_not_an_arrival_yet(self):
        self.assertEqual(
            (), bag_pressure.disenchant_arrivals(self.GIFTS, {41: "Zarnok"})
        )

    def test_the_same_gift_arrives_once_the_enchanter_carries_it(self):
        self.assertEqual(
            (("Oz", 41),),
            bag_pressure.disenchant_arrivals(self.GIFTS, {41: "Oz"}),
        )

    def test_a_gift_that_never_lands_writes_no_disenchant(self):
        # Full recipient bags, a refusal, or the piece moving on: in every
        # case the enchanter does not carry it, so nothing is named.
        for carried in ({}, {41: "Zarnok"}, {42: "Oz"}):
            with self.subTest(carried=carried):
                self.assertEqual(
                    (), bag_pressure.disenchant_arrivals(self.GIFTS, carried)
                )

    def test_repeat_and_malformed_gift_rows_name_an_item_once(self):
        gifts = (
            ("Oz", "guid:41"),
            ("Oz", "guid:41"),
            ("Oz", "guid:41 count:1"),
            ("Oz", "send item:42 subject:x"),
            ("", "guid:43"),
        )
        self.assertEqual(
            (("Oz", 41),),
            bag_pressure.disenchant_arrivals(gifts, {41: "Oz", 42: "Oz", 43: "Oz"}),
        )

    def test_the_give_is_written_without_its_disenchant(self):
        body = function_text("_disenchant_instead")
        self.assertIn("_insert_give_once(", body)
        self.assertNotIn('command + " count:1"', body)

    def test_arrival_is_rejudged_before_anything_is_broken_down(self):
        body = function_text("_write_arrived_disenchant")
        insert = body.index("INSERT INTO overseer_command")
        for gate in (
            "_DISENCHANT_ROUTED_SQL",
            "_KEEP.blocks(",
            "_epic_blocks(",
            "bag_pressure.disenchant_route(",
        ):
            with self.subTest(gate=gate):
                self.assertLess(body.index(gate), insert)
        self.assertIn('"disenchant")', body)

    def test_a_genuine_gear_upgrade_is_never_disenchanted(self):
        upgrade = lootpolicy.Verdict(lootpolicy.UPGRADE, "an upgrade")
        self.assertFalse(lootpolicy.allowed(upgrade, "disenchant"))

    def test_the_sweep_runs_above_the_vendor_gates(self):
        start = BRIDGE.index("    async def _vendor_once(")
        body = BRIDGE[start : BRIDGE.index("\n    async def ", start + 1)]
        self.assertLess(
            body.index("_write_arrived_disenchants"),
            body.index("family_town_run_needed"),
        )


if __name__ == "__main__":
    unittest.main()
