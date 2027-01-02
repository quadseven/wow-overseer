"""The Molten Core supply (#275): targets, the corps' steps, the budget, Jev.

Pure unit tests against raidsupply.py, plus source checks on the bridge pass,
the Raid tab and the page. The fixtures are the dev realm as measured on
2026-09-23: alchemists at 300 who know Major Healing Potion and nothing
pattern-taught, herbs scattered across the guild, no Greater Fire Protection
Potion anywhere, and a guild bank of about 804 gold that only the guild master
may draw on.
"""

import ast
import asyncio
import pathlib
import types
import unittest
from unittest import mock

import auction
import farmassign as fa
import guildcorps as gc
import jev
import raidready
import raidsupply as rs

HERE = pathlib.Path(__file__).resolve().parents[1]
BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")
SERVER = (HERE / "map_server.py").read_text(encoding="utf-8")
KALIMDOR = 1
VIAL = 8925
HEALING_SPELL = 17556
MANA_SPELL = 17580
MANA_RECIPE = 13501
FIRE_RECIPE = 13494


def member(name, guild="Cave", **over):
    base = dict(
        name=name,
        guild=guild,
        class_id=8,
        level=60,
        online=True,
        map_id=KALIMDOR,
        maintenance=True,
    )
    base.update(over)
    return gc.Member(**base)


def held(guid, entry, count):
    return gc.Held(guid, entry, count)


def raider(name, role, class_id, **over):
    return rs.Raider(name=name, role=role, class_id=class_id, **over)


# A small raid: the main tank, a second tank, a priest healer, a rogue, a
# hunter and a mage.
RAIDERS = (
    raider("Grug", rs.TANK, rs.WARRIOR, main_tank=True, family=True, fire=10),
    raider("Anneve", rs.TANK, rs.WARRIOR),
    raider("Aylysae", rs.HEALER, rs.PRIEST),
    raider("Atherene", rs.PHYSICAL, rs.ROGUE),
    raider("Arran", rs.PHYSICAL, rs.HUNTER),
    raider("Alindy", rs.CASTER, rs.MAGE),
)
ALCHEMIST = gc.Post("Oden", "alchemist", gc.ALCHEMY, 300, 375)


def facts(members, raiders=RAIDERS, posts=(ALCHEMIST,), vendors=None, **over):
    return rs.GuildFacts(
        "Cave", tuple(members), tuple(raiders), tuple(posts), vendors or {}, **over
    )


def alchemist(**over):
    over.setdefault("known", frozenset({HEALING_SPELL}))
    over.setdefault("skills", {gc.ALCHEMY: (300, 375)})
    return member("Oden", **over)


def raider_members():
    return [
        member(r.name, maintenance=False, family=r.family, class_id=r.class_id)
        for r in RAIDERS
    ]


class TheNightsTargets(unittest.TestCase):
    def test_each_role_wants_its_own_potions(self):
        wants = rs.night_wants(RAIDERS)
        fire = wants[rs.GREATER_FIRE_PROTECTION]
        self.assertEqual(fire["Grug"], 4)
        self.assertEqual(fire["Aylysae"], 2)
        mana = wants[rs.MAJOR_MANA]
        self.assertEqual(mana["Aylysae"], 5)
        self.assertEqual(mana["Alindy"], 3)
        # A hunter spends mana; a rogue and a warrior do not.
        self.assertEqual(mana["Arran"], rs.MANA_FOR_PHYSICAL)
        self.assertNotIn("Atherene", mana)
        self.assertNotIn("Grug", mana)
        self.assertEqual(wants[13510], {"Grug": 1, "Anneve": 1})  # Flask of the Titans
        self.assertEqual(wants[13512], {"Alindy": 1})  # Flask of Supreme Power
        self.assertIn("Atherene", wants[13452])  # Elixir of the Mongoose
        self.assertNotIn("Alindy", wants[13452])

    def test_fire_resistance_targets_put_the_ragnaros_tank_first(self):
        lines = rs.fire_lines(RAIDERS)
        self.assertEqual([f.raider.name for f in lines], ["Grug", "Anneve", "Aylysae"])
        self.assertEqual([f.target for f in lines], [200, 120, 60])
        self.assertEqual(lines[0].short, 190)

    def test_the_first_tank_the_lineup_placed_is_the_main_tank(self):
        lineup = {
            "groups": [
                {
                    "members": [
                        {"name": "Grug", "role": "tank"},
                        {"name": "Aylysae", "role": "healer"},
                    ]
                },
                {
                    "members": [
                        {"name": "Anneve", "role": "tank"},
                        {"name": "Alindy", "role": "dps"},
                    ]
                },
            ]
        }
        worn = [
            {"name": "Grug", "slot": 6, "fire_res": 7},
            {"name": "Grug", "slot": 14, "fire_res": 3},
        ]
        out = rs.raiders_from_lineup(
            lineup, {"Grug": 1, "Aylysae": 5, "Anneve": 1, "Alindy": 8}, worn, ["Grug"]
        )
        by = {r.name: r for r in out}
        self.assertTrue(by["Grug"].main_tank)
        self.assertFalse(by["Anneve"].main_tank)
        self.assertEqual(by["Grug"].fire, 10)
        self.assertEqual(by["Grug"].slot_fire(6), 7)
        self.assertEqual(by["Alindy"].role, rs.CASTER)
        self.assertTrue(by["Grug"].family)


class HowEachSupplyCloses(unittest.TestCase):
    def test_a_recipe_nobody_knows_and_no_vendor_sells_is_bought(self):
        lines = {line.entry: line for line in rs.supply_lines(RAIDERS, {}, {})}
        self.assertEqual(lines[rs.FIRE_PROTECTION].route, rs.BUY)
        self.assertIn("Nandar Branson", lines[rs.FIRE_PROTECTION].said)
        # Juju Power is a quest's reward (#778), never the auction house's.
        self.assertEqual(lines[12451].route, rs.QUEST)

    def test_a_known_recipe_is_made_and_a_vendor_recipe_is_bought_first(self):
        lines = {
            line.entry: line
            for line in rs.supply_lines(
                RAIDERS, {}, {HEALING_SPELL: ["Oden"]}, vendor_recipes={MANA_RECIPE}
            )
        }
        self.assertEqual(lines[rs.MAJOR_HEALING].route, rs.MAKE)
        self.assertEqual(lines[rs.MAJOR_MANA].route, rs.VENDOR_RECIPE)

    def test_stock_counts_against_the_want(self):
        want = sum(rs.night_wants(RAIDERS)[rs.MAJOR_HEALING].values())
        lines = {
            line.entry: line
            for line in rs.supply_lines(RAIDERS, {rs.MAJOR_HEALING: want}, {})
        }
        self.assertEqual(lines[rs.MAJOR_HEALING].short, 0)
        self.assertEqual(lines[rs.MAJOR_HEALING].said, "stocked for the night")


class TheCorpsSteps(unittest.TestCase):
    def plan(self, members, busy=None, recent=None, focus="", **over):
        busy = set() if busy is None else busy
        return rs.plan_guild(facts(members, **over), recent or {}, busy, focus=focus)

    def test_an_alchemist_with_the_herbs_and_vials_crafts_major_healing(self):
        oden = alchemist(
            carried=(held(1, 13464, 6), held(2, 13465, 3), held(3, VIAL, 3))
        )
        plan = self.plan([oden, *raider_members()])
        step = next(s for s in plan.steps if s.holder == "Oden")
        self.assertEqual(step.action, "craft")
        self.assertEqual(step.rows[0].command, str(HEALING_SPELL))
        self.assertEqual(step.rows[0].source, "raidsupply:craft:17556")
        self.assertEqual(step.repeat, 3)

    def test_a_finished_stack_goes_to_the_main_tank_first(self):
        oden = alchemist(carried=(held(9, rs.MAJOR_HEALING, 4),))
        plan = self.plan([oden, *raider_members()])
        step = next(s for s in plan.steps if s.holder == "Oden")
        self.assertEqual(step.action, "post")
        self.assertEqual(step.rows[0].target_arg, "Grug")
        self.assertTrue(step.rows[0].command.startswith("send item:9 "))
        self.assertTrue(step.walk.command.startswith("walk-to-mailbox"))

    def test_herbs_come_by_post_from_guildmates_off_the_family(self):
        oden = alchemist()
        herbalist = member("Hebus", carried=(held(20, 13464, 9),))
        family_herbs = member(
            "Ugga", family=True, maintenance=False, carried=(held(21, 13464, 20),)
        )
        plan = self.plan([oden, herbalist, family_herbs, *raider_members()])
        letters = [s for s in plan.steps if s.action == "supply"]
        self.assertEqual([s.holder for s in letters], ["Hebus"])
        self.assertEqual(letters[0].rows[0].target_arg, "Oden")
        self.assertEqual(letters[0].rows[0].source, "raidsupply:supply:13464")

    def test_with_the_herbs_in_hand_it_buys_vials_at_a_vendor(self):
        oden = alchemist(carried=(held(1, 13464, 4), held(2, 13465, 2)))
        plan = self.plan(
            [oden, *raider_members()], vendors={KALIMDOR: frozenset({VIAL})}
        )
        step = next(s for s in plan.steps if s.holder == "Oden")
        self.assertEqual(step.action, "buy")
        self.assertTrue(step.rows[0].command.startswith("entry:8925 count:2 "))
        self.assertTrue(step.walk.command.startswith("walk-to-vendor item:8925"))

    def test_a_carried_recipe_is_learned_before_anything_is_bought(self):
        oden = alchemist(known=frozenset(), carried=(held(5, FIRE_RECIPE, 1),))
        plan = self.plan([oden, *raider_members()])
        step = next(s for s in plan.steps if s.holder == "Oden")
        self.assertEqual(step.action, "learn")
        self.assertEqual(step.rows[0].command, "use guid:5")

    def test_a_vendor_sold_recipe_is_bought(self):
        oden = alchemist(known=frozenset())
        plan = self.plan(
            [oden, *raider_members()], vendors={KALIMDOR: frozenset({MANA_RECIPE})}
        )
        step = next(s for s in plan.steps if s.holder == "Oden")
        self.assertEqual(step.action, "buy")
        self.assertTrue(
            step.rows[0].command.startswith("entry:13501 count:1 max:37500")
        )

    def test_a_busy_or_cooling_alchemist_takes_no_step(self):
        oden = alchemist(
            carried=(held(1, 13464, 6), held(2, 13465, 3), held(3, VIAL, 3))
        )
        busy = {"Oden"}
        plan = self.plan([oden, *raider_members()], busy=busy)
        self.assertFalse([s for s in plan.steps if s.holder == "Oden"])
        recent = {("Oden", "craft", HEALING_SPELL): 1}
        plan = self.plan([oden, *raider_members()], recent=recent)
        self.assertFalse([s for s in plan.steps if s.holder == "Oden"])

    def test_the_plan_marks_whoever_it_sends_as_busy(self):
        oden = alchemist(
            carried=(held(1, 13464, 6), held(2, 13465, 3), held(3, VIAL, 3))
        )
        busy = set()
        self.plan([oden, *raider_members()], busy=busy)
        self.assertIn("Oden", busy)

    def test_only_the_corps_alchemist_crafts(self):
        stranger = member(
            "Hebus",
            known=frozenset({HEALING_SPELL}),
            carried=(held(1, 13464, 6), held(2, 13465, 3), held(3, VIAL, 3)),
        )
        plan = self.plan([stranger, *raider_members()])
        self.assertFalse(
            [s for s in plan.steps if s.holder == "Hebus" and s.action == "craft"]
        )

    def test_the_focus_goes_first(self):
        oden = alchemist(
            known=frozenset({HEALING_SPELL, MANA_SPELL}),
            carried=(
                held(1, 13464, 6),
                held(2, 13465, 3),
                held(3, VIAL, 6),
                held(4, 13463, 9),
                held(5, 13467, 6),
            ),
        )
        plan = self.plan([oden, *raider_members()], focus="make:%d" % rs.MAJOR_MANA)
        step = next(s for s in plan.steps if s.holder == "Oden")
        self.assertEqual(step.rows[0].command, str(MANA_SPELL))


class StockIsRoutedBeforeMoreIsMade(unittest.TestCase):
    def test_a_member_off_the_raid_posts_the_potions_it_carries(self):
        keeper = member("Behodiir", carried=(held(55, rs.MAJOR_HEALING, 2),))
        plan = rs.plan_guild(facts([keeper, *raider_members()]), {}, set())
        step = next(s for s in plan.steps if s.holder == "Behodiir")
        self.assertEqual(step.action, "post")
        self.assertEqual(step.rows[0].target_arg, "Grug")

    def test_a_family_member_or_a_raider_keeps_what_it_carries(self):
        people = raider_members()
        people[1] = member(
            "Anneve",
            maintenance=False,
            class_id=rs.WARRIOR,
            carried=(held(56, rs.MAJOR_HEALING, 9),),
        )
        ugga = member(
            "Ugga",
            family=True,
            maintenance=False,
            carried=(held(57, rs.MAJOR_HEALING, 9),),
        )
        plan = rs.plan_guild(facts([*people, ugga]), {}, set())
        self.assertFalse([s for s in plan.steps if s.action == "post"])

    def test_a_stocked_guild_still_posts_a_raiders_surplus_stack(self):
        # Six seats want 20 Major Healing. Anneve, a tank, wants 5 and carries
        # 23 in two stacks. The guild is stocked, and mailing the stack of 20
        # would leave her 3. The stack of 3 leaves 20, so that one goes to the
        # main tank, who holds none.
        people = raider_members()
        people[1] = member(
            "Anneve",
            maintenance=False,
            class_id=rs.WARRIOR,
            carried=(held(1, rs.MAJOR_HEALING, 20), held(2, rs.MAJOR_HEALING, 3)),
        )
        plan = rs.plan_guild(facts(people), {}, set())
        healing = next(line for line in plan.lines if line.entry == rs.MAJOR_HEALING)
        self.assertEqual(0, healing.short)
        posts = [s for s in plan.steps if s.action == "post"]
        self.assertEqual(
            [("Anneve", "Grug", "send item:2 subject:Major Healing Potion")],
            [(s.holder, s.rows[0].target_arg, s.rows[0].command) for s in posts],
        )

    def test_a_greater_fire_stack_covers_the_stand_in_and_the_spare_is_posted(self):
        # The night wants the stand-in while nobody knows the Greater recipe.
        # Grug's 4 Greater potions already fill his 4, so he is not short.
        # Anneve's 6 fill her 4; the stack of 4 has to stay and the stack of
        # 2 goes to the first seat that is still short, the healer.
        people = raider_members()
        people[0] = member(
            "Grug",
            maintenance=False,
            family=True,
            class_id=rs.WARRIOR,
            carried=(held(10, rs.GREATER_FIRE_PROTECTION, 4),),
        )
        people[1] = member(
            "Anneve",
            maintenance=False,
            class_id=rs.WARRIOR,
            carried=(
                held(1, rs.GREATER_FIRE_PROTECTION, 4),
                held(2, rs.GREATER_FIRE_PROTECTION, 2),
            ),
        )
        plan = rs.plan_guild(facts(people), {}, set())
        posts = [s for s in plan.steps if s.action == "post"]
        self.assertEqual(
            [
                (
                    "Anneve",
                    "Aylysae",
                    "send item:2 subject:Greater Fire Protection Potion",
                )
            ],
            [(s.holder, s.rows[0].target_arg, s.rows[0].command) for s in posts],
        )

    def test_the_note_names_the_missing_reagent(self):
        tailor = member("Baldam", known=frozenset({18421}))
        post = gc.Post("Baldam", "tailor", gc.TAILORING, 300, 300)
        plan = rs.plan_guild(
            facts([tailor, *raider_members()], posts=(post,)), {}, set()
        )
        self.assertIn(
            "Baldam knows Wizardweave Leggings, but nobody in the guild holds Bolt of Runecloth or Dream Dust",
            plan.notes,
        )


class TheRaidersSteps(unittest.TestCase):
    def test_a_raider_off_the_family_collects_the_corps_letters(self):
        letter = gc.Letter(77, 88, rs.MAJOR_HEALING, 4, True)
        people = [
            member("Anneve", maintenance=False, class_id=rs.WARRIOR, mail=(letter,))
        ]
        plan = rs.plan_guild(facts(people), {}, set())
        step = plan.steps[0]
        self.assertEqual(step.action, "collect")
        self.assertEqual(step.rows[0].command, "take-item mail:77 item:88")

    def test_a_family_raider_is_left_to_the_family_mail_pass(self):
        letter = gc.Letter(77, 88, rs.MAJOR_HEALING, 4, True)
        people = [
            member(
                "Grug",
                family=True,
                maintenance=False,
                class_id=rs.WARRIOR,
                mail=(letter,),
            )
        ]
        plan = rs.plan_guild(facts(people), {}, set())
        self.assertFalse(plan.steps)

    def test_a_cloth_healer_puts_on_the_fire_leggings_it_carries(self):
        people = [
            member(
                "Aylysae",
                maintenance=False,
                class_id=rs.PRIEST,
                carried=(held(40, 14132, 1),),
            )
        ]
        plan = rs.plan_guild(facts(people), {}, set())
        step = plan.steps[0]
        self.assertEqual(step.action, "equip")
        self.assertEqual(step.rows[0].kind, "bot")
        self.assertEqual(step.rows[0].command, "e Hitem:14132:0")

    def test_a_warrior_is_not_put_in_cloth(self):
        people = [
            member(
                "Anneve",
                maintenance=False,
                class_id=rs.WARRIOR,
                carried=(held(40, 14132, 1),),
            )
        ]
        plan = rs.plan_guild(facts(people), {}, set())
        self.assertFalse([s for s in plan.steps if s.action == "equip"])


class TheBudget(unittest.TestCase):
    def test_a_tenth_of_the_bank_capped_at_a_hundred_gold(self):
        self.assertEqual(rs.daily_budget(8_046_728), 804_672)
        self.assertEqual(rs.daily_budget(50_000_000), rs.BUDGET_CAP_COPPER)
        self.assertEqual(rs.daily_budget(0), 0)

    def test_the_ledger_reads_only_the_masters_rows(self):
        rows = [
            {
                "target_name": "Grug",
                "command": "bank withdraw 50000",
                "source": rs.WITHDRAW_SOURCE,
                "status": "applied",
            },
            {
                "target_name": "Grug",
                "command": "bank withdraw 50000",
                "source": rs.WITHDRAW_SOURCE,
                "status": "error",
            },
            {
                "target_name": "Ugga",
                "command": "bank withdraw 90000",
                "source": rs.WITHDRAW_SOURCE,
                "status": "applied",
            },
            {
                "target_name": "Grug",
                "command": "buy 5",
                "source": rs.ah_source(13457, 12000),
                "status": "pending",
            },
            {
                "target_name": "Grug",
                "command": "buy 6",
                "source": rs.ah_source(13457, 30000),
                "status": "error",
            },
        ]
        self.assertEqual(rs.ledger(rows, "Grug"), (50_000, 12_000))
        self.assertEqual(rs.reserve(50_000, 12_000), 38_000)

    def test_a_withdrawal_is_what_the_listings_cost_within_the_budget(self):
        copper, why = rs.withdrawal(8_046_728, 0, 0, 120_000)
        self.assertEqual(copper, 120_000)
        copper, _ = rs.withdrawal(8_046_728, 800_000, 0, 120_000)
        self.assertEqual(copper, 0)  # only 4,672 of today's budget is left
        copper, why = rs.withdrawal(8_046_728, 0, 0, 0)
        self.assertEqual(copper, 0)
        self.assertIn("nothing the raid needs is listed", why)
        copper, why = rs.withdrawal(8_046_728, 200_000, 50_000, 120_000)
        self.assertEqual(copper, 0)
        self.assertIn("still carries", why)
        copper, _ = rs.withdrawal(0, 0, 0, 120_000)
        self.assertEqual(copper, 0)  # Bonkers' bank is empty

    def test_the_guild_bank_pass_leaves_the_raid_gold_in_the_masters_purse(self):
        rows = [
            {
                "target_name": "Grug",
                "command": "bank withdraw 50000",
                "source": rs.WITHDRAW_SOURCE,
                "status": "applied",
            }
        ]
        out = rs.hold_back(
            [{"name": "Grug", "money": 80_000}, {"name": "Ugga", "money": 80_000}], rows
        )
        self.assertEqual([r["money"] for r in out], [30_000, 80_000])

    def test_the_master_buys_cheapest_first_and_never_past_the_reserve(self):
        plan = rs.plan_guild(facts([*raider_members()]), {}, set())
        needs = rs.market_needs(plan, "Grug")
        entries = [n.entry for n in needs]
        self.assertEqual(entries[:2], [rs.FIRE_PROTECTION, rs.FIRE_PROTECTION_RECIPE])
        self.assertTrue(all(n.shopper == "Grug" for n in needs))
        listings = [
            auction.Listing(1, rs.FIRE_PROTECTION, "FPP", 5, 25_000, 2),
            auction.Listing(2, rs.FIRE_PROTECTION, "FPP", 5, 20_000, 2),
            auction.Listing(3, 12451, "Juju Power", 1, 90_000, 2),
        ]
        # The Juju Power listing is not bought: it is a quest reward (#778).
        self.assertNotIn(12451, entries)
        self.assertEqual(rs.market_cost(needs, listings, 2), 45_000)
        buys, _ = rs.plan_market(needs, listings, 2, "Grug", 500_000, 30_000, 0, 10)
        self.assertEqual([b.auction_id for b in buys], [2])
        buys, notes = rs.plan_market(needs, listings, 2, "Grug", 500_000, 0, 0, 10)
        self.assertFalse(buys)
        self.assertIn("no unspent raid budget", notes[0])

    def test_nothing_the_corps_can_make_goes_to_the_auction_house(self):
        oden = alchemist()
        plan = rs.plan_guild(facts([oden, *raider_members()]), {}, set())
        self.assertNotIn(
            rs.MAJOR_HEALING, [n.entry for n in rs.market_needs(plan, "Grug")]
        )


COOK_SPELL = 18243  # Nightfin Soup, read from the worldserver's Spell.dbc
NIGHTFIN_RECIPE = 13945
NIGHTFIN_SOUP = 13931


def cook(value, **over):
    over.setdefault("known", frozenset())
    over.setdefault("skills", {gc.COOKING: (value, 300)})
    return member("Cookie", **over)


COOK_POST = gc.Post("Cookie", "cook", gc.COOKING, 250, 300)


class TheJujusAndTheSoupHaveNaturalRoads(unittest.TestCase):
    """#778, read on the dev realm 2026-10-10: the auction house held 0 rows,
    none of the 1,000 random bots had ever bought a lot, and raid supply still
    sent Juju Power, Juju Might and Nightfin Soup there. The world database
    gives each a natural source."""

    def lines(self, **kw):
        return {line.entry: line for line in rs.supply_lines(RAIDERS, {}, {}, **kw)}

    def test_juju_power_is_the_reward_for_quest_4802(self):
        line = self.lines()[12451]
        self.assertEqual(line.route, rs.QUEST)
        self.assertIn("quest 4802", line.said)
        self.assertIn("Winterfall E'ko", line.said)
        self.assertIn("Witch Doctor Mau'ari", line.said)

    def test_juju_might_is_the_reward_for_quest_4806(self):
        line = self.lines()[12460]
        self.assertEqual(line.route, rs.QUEST)
        self.assertIn("quest 4806", line.said)
        self.assertIn("Frostmaul E'ko", line.said)

    def test_the_quests_are_named_as_the_world_database_has_them(self):
        power = rs.SUPPLY_BY_ENTRY[12451].quest
        might = rs.SUPPLY_BY_ENTRY[12460].quest
        self.assertEqual(
            (4802, ((12431, 3),), 3, 55),
            (power.quest, power.turn_in, power.reward, power.min_level),
        )
        self.assertEqual(
            (4806, ((12436, 3),), 3, 55),
            (might.quest, might.turn_in, might.reward, might.min_level),
        )

    def test_nightfin_soup_is_cooked_from_a_vendor_recipe(self):
        make = rs.SUPPLY_BY_ENTRY[NIGHTFIN_SOUP].make
        self.assertEqual(COOK_SPELL, make.spell)
        self.assertEqual(gc.COOKING, make.skill)
        self.assertEqual(((13759, 1),), make.reagents)  # Raw Nightfin Snapper
        self.assertEqual(((159, 1, 25),), make.vendor)  # Refreshing Spring Water
        self.assertEqual(
            (NIGHTFIN_RECIPE, 20_000, 250),
            (make.recipe_item, make.recipe_price, make.recipe_skill),
        )
        line = self.lines(vendor_recipes={NIGHTFIN_RECIPE})[NIGHTFIN_SOUP]
        self.assertEqual(rs.VENDOR_RECIPE, line.route)

    def test_no_quest_reward_and_no_vendor_recipe_goes_to_the_auction_house(self):
        plan = rs.plan_guild(
            facts(
                [*raider_members()], vendors={KALIMDOR: frozenset({NIGHTFIN_RECIPE})}
            ),
            {},
            set(),
        )
        needs = {n.entry for n in rs.market_needs(plan, "Grug")}
        self.assertFalse(needs & {12451, 12460, NIGHTFIN_SOUP, NIGHTFIN_RECIPE}, needs)

    def test_the_options_say_a_quest_earns_it(self):
        plan = rs.plan_guild(facts([*raider_members()]), {}, set())
        opts = dict(rs.options(plan.lines, plan.fire, rs.FIRE_GEAR))
        self.assertIn("quest:12451", opts)
        self.assertTrue(
            opts["quest:12451"].startswith("earn by quest 4802"), opts["quest:12451"]
        )

    def test_the_log_line_names_the_quests(self):
        plan = rs.plan_guild(facts([*raider_members()]), {}, set())
        self.assertTrue(
            rs.summary(plan).endswith(
                "; by quest: Juju Power (quest 4802), Juju Might (quest 4806)"
            ),
            rs.summary(plan),
        )

    def test_a_cook_at_250_buys_the_recipe_at_the_vendor(self):
        plan = rs.plan_guild(
            facts(
                [cook(250), *raider_members()],
                posts=(COOK_POST,),
                vendors={KALIMDOR: frozenset({NIGHTFIN_RECIPE})},
            ),
            {},
            set(),
        )
        step = next(s for s in plan.steps if s.holder == "Cookie")
        self.assertEqual("buy", step.action)
        self.assertTrue(
            step.rows[0].command.startswith("entry:13945 count:1 max:25000")
        )

    def test_a_cook_under_250_buys_no_recipe_it_cannot_learn(self):
        plan = rs.plan_guild(
            facts(
                [cook(180), *raider_members()],
                posts=(COOK_POST,),
                vendors={KALIMDOR: frozenset({NIGHTFIN_RECIPE})},
            ),
            {},
            set(),
        )
        self.assertFalse([s for s in plan.steps if s.holder == "Cookie"])
        self.assertIn(
            "Cookie has cooking 180 of the 250 the Nightfin Soup recipe asks",
            plan.notes,
        )

    def test_a_cook_whose_trade_was_never_read_buys_nothing(self):
        # Member.skill answers (0, 0) for a trade it holds no row for, so the
        # gate reads 0 and refuses rather than raising.
        plan = rs.plan_guild(
            facts(
                [cook(0, skills={}), *raider_members()],
                posts=(COOK_POST,),
                vendors={KALIMDOR: frozenset({NIGHTFIN_RECIPE})},
            ),
            {},
            set(),
        )
        self.assertFalse([s for s in plan.steps if s.holder == "Cookie"])
        self.assertIn(
            "Cookie has cooking 0 of the 250 the Nightfin Soup recipe asks", plan.notes
        )

    def test_a_cook_who_knows_it_buys_spring_water_by_its_name(self):
        plan = rs.plan_guild(
            facts(
                [
                    cook(
                        260, known=frozenset({COOK_SPELL}), carried=(held(7, 13759, 4),)
                    ),
                    *raider_members(),
                ],
                posts=(COOK_POST,),
                vendors={KALIMDOR: frozenset({159})},
            ),
            {},
            set(),
        )
        step = next(s for s in plan.steps if s.holder == "Cookie")
        self.assertEqual("buy", step.action)
        self.assertTrue(step.rows[0].command.startswith("entry:159 count:4 "))
        self.assertIn("spring water", step.said)


GREATER_FIRE_SPELL = 17574
HUMAN, ORC = 1, 2


def test_fire_protection_potion_fills_the_want_until_the_greater_recipe_is_known():
    """#892: neither guild is near the Greater recipe's drop, so the vendor
    recipe's Fire Protection Potion takes the night's fire protection want
    until a guild crafter knows Greater Fire Protection."""
    fire_want = sum(rs.night_wants(RAIDERS)[rs.GREATER_FIRE_PROTECTION].values())
    unknown = {line.entry: line for line in rs.supply_lines(RAIDERS, {}, {})}
    assert rs.GREATER_FIRE_PROTECTION not in unknown
    assert unknown[rs.FIRE_PROTECTION].want == fire_want
    known = {
        line.entry: line
        for line in rs.supply_lines(RAIDERS, {}, {GREATER_FIRE_SPELL: ["Oden"]})
    }
    assert rs.FIRE_PROTECTION not in known
    assert known[rs.GREATER_FIRE_PROTECTION].want == fire_want
    assert known[rs.GREATER_FIRE_PROTECTION].route == rs.MAKE


class TheFireProtectionPotionStandsIn(unittest.TestCase):
    """#892: Recipe 6055 is sold by Nandar Branson to the Alliance and by
    Jeeda to the Horde, and asks Alchemy 165."""

    def plan(self, value, race, map_id, vendors):
        oden = alchemist(
            skills={gc.ALCHEMY: (value, 225)},
            race=race,
            map_id=map_id,
            known=frozenset(),
        )
        return rs.plan_guild(
            facts([oden, *raider_members()], vendors=vendors), {}, set()
        )

    def test_fire_protection_potion_fills_the_want_until_the_greater_recipe_is_known(
        self,
    ):
        test_fire_protection_potion_fills_the_want_until_the_greater_recipe_is_known()

    def test_the_potion_is_made_from_the_vendor_recipe(self):
        make = rs.SUPPLY_BY_ENTRY[rs.FIRE_PROTECTION].make
        self.assertEqual(7257, make.spell)
        self.assertEqual(gc.ALCHEMY, make.skill)
        self.assertEqual(((4402, 1), (3818, 1)), make.reagents)  # flame sac, Fadeleaf
        self.assertEqual(((3372, 1, 200),), make.vendor)  # Leaded Vial
        self.assertEqual(
            (6055, 1500, 165),
            (make.recipe_item, make.recipe_price, make.recipe_skill),
        )
        line = {
            line.entry: line
            for line in rs.supply_lines(RAIDERS, {}, {}, vendor_recipes={6055})
        }[rs.FIRE_PROTECTION]
        self.assertEqual(rs.VENDOR_RECIPE, line.route)

    def test_a_carried_greater_recipe_ends_the_stand_in(self):
        lines = {
            line.entry: line
            for line in rs.supply_lines(RAIDERS, {}, {}, {FIRE_RECIPE: ["Oden"]})
        }
        self.assertNotIn(rs.FIRE_PROTECTION, lines)
        self.assertEqual(rs.LEARN, lines[rs.GREATER_FIRE_PROTECTION].route)

    def test_an_alliance_alchemist_buys_it_from_nandar_branson(self):
        plan = self.plan(165, HUMAN, 0, {0: frozenset({6055})})
        step = next(s for s in plan.steps if s.holder == "Oden")
        self.assertEqual("buy", step.action)
        self.assertTrue(step.rows[0].command.startswith("entry:6055 count:1 max:1875"))
        self.assertEqual(
            "walk-to-vendor item:6055", step.walk.command.split(" cap:")[0]
        )
        self.assertTrue(
            step.said.startswith(
                "raid supply: Cave: Oden buys Recipe: Fire Protection Potion "
                "from Nandar Branson"
            ),
            step.said,
        )

    def test_a_horde_alchemist_buys_it_from_jeeda(self):
        plan = self.plan(200, ORC, 1, {1: frozenset({6055})})
        step = next(s for s in plan.steps if s.holder == "Oden")
        self.assertIn("from Jeeda", step.said)

    def test_the_other_sides_vendor_is_never_named(self):
        plan = self.plan(200, HUMAN, 1, {1: frozenset({6055})})
        self.assertFalse([s for s in plan.steps if s.holder == "Oden"])
        self.assertIn(
            "Oden buys the Fire Protection Potion recipe from Nandar Branson in "
            "Hillsbrad, on another continent",
            plan.notes,
        )

    def test_an_unread_side_buys_nothing(self):
        plan = self.plan(200, 0, 0, {0: frozenset({6055})})
        self.assertFalse([s for s in plan.steps if s.holder == "Oden"])

    def test_below_165_it_buys_no_recipe(self):
        plan = self.plan(164, HUMAN, 0, {0: frozenset({6055})})
        self.assertFalse([s for s in plan.steps if s.holder == "Oden"])
        self.assertIn(
            "Oden has alchemy 164 of the 165 the Fire Protection Potion recipe asks",
            plan.notes,
        )

    def test_the_fire_gear_still_follows_the_fire_potion(self):
        plan = rs.plan_guild(facts([*raider_members()]), {}, set())
        opts = [o for o, _ in rs.options(plan.lines, plan.fire, rs.FIRE_GEAR)]
        self.assertEqual(opts.index("fire:14132"), opts.index("buy:6049") + 1)

    def test_either_fire_potion_fills_the_raiders_one_want(self):
        grug = RAIDERS[0]
        _, wanted = raidready._supplies(grug, {})
        mixed = {"Greater Fire Protection Potion": 3, "Fire Protection Potion": 3}
        self.assertEqual((4, wanted), raidready._supplies(grug, mixed))
        lesser = {"Fire Protection Potion": 4}
        self.assertEqual((4, wanted), raidready._supplies(grug, lesser))

    def test_the_corps_reads_each_members_race(self):
        self.assertIn("c.race", BRIDGE.split("_CORPS_MEMBERS_SQL = (", 1)[1][:200])
        row = {"guild_name": "Cave", "guid": 1, "name": "Oden", "race": ORC}
        self.assertEqual(
            ORC, gc.members_from_rows([row], (), (), (), (), (), (), ())[0].race
        )

    def test_major_mana_potion_recipe_requires_295_alchemy(self):
        plan = self.plan(294, HUMAN, 0, {0: frozenset({13501})})
        steps = [
            s
            for s in plan.steps
            if s.holder == "Oden" and "13501" in " ".join(r.command for r in s.rows)
        ]
        self.assertFalse(steps)
        supply = next(s for s in rs.SUPPLIES if s.entry == rs.MAJOR_MANA)
        self.assertEqual(295, supply.make.recipe_skill)

    def test_corps_members_reads_money_and_recipe_buy_keeps_purse_floor(self):
        row = {
            "guild_name": "Cave",
            "guid": 1,
            "name": "Oden",
            "race": HUMAN,
            "level": 60,
            "money": 40000,
        }
        m = gc.members_from_rows([row], (), (), (), (), (), (), ())[0]
        self.assertEqual(40000, m.money)
        self.assertIsNone(
            gc.members_from_rows(
                [{"guild_name": "Cave", "guid": 2, "name": "B"}],
                (),
                (),
                (),
                (),
                (),
                (),
                (),
            )[0].money
        )
        # Level 60 purse floor is 36_000c; Fire Protection Potion recipe 6055 is 1500c -> needs 37_500c.
        poor = member(
            "Oden", skills={gc.ALCHEMY: (165, 225)}, race=HUMAN, map_id=0, money=37499
        )
        plan_poor = rs.plan_guild(
            facts([poor, *raider_members()], vendors={0: frozenset({6055})}),
            {},
            set(),
        )
        self.assertFalse([s for s in plan_poor.steps if s.holder == "Oden"])
        self.assertIn(
            "Oden is short of gold for the Fire Protection Potion recipe",
            plan_poor.notes,
        )
        enough = member(
            "Oden", skills={gc.ALCHEMY: (165, 225)}, race=HUMAN, map_id=0, money=37500
        )
        plan_ok = rs.plan_guild(
            facts([enough, *raider_members()], vendors={0: frozenset({6055})}),
            {},
            set(),
        )
        self.assertTrue([s for s in plan_ok.steps if s.holder == "Oden"])


class FakeClient:
    def __init__(self, choice, confidence):
        self.choice, self.confidence = choice, confidence
        self.asked = []

    async def ask(self, kind, state, questions):
        self.asked.append((kind, state, questions))
        if self.choice is None:
            return jev.Outcome(jev.TIMEOUT, 3000)
        options = list(questions["next"]["criteria"])
        probs = {o: (self.confidence if o == self.choice else 0.0) for o in options}
        answer = jev.Choice(self.choice, probs, self.confidence)
        return jev.Outcome(jev.ANSWERED, 40, answers={"next": answer}, model="jev-test")


class JevPicksWhatComesNext(unittest.TestCase):
    def setUp(self):
        self.plan = rs.plan_guild(facts([alchemist(), *raider_members()]), {}, set())
        self.opts = rs.options(self.plan.lines, self.plan.fire, rs.FIRE_GEAR)

    def run_ask(self, client, environ=None):
        rule = rs.policy(environ or {})
        return asyncio.run(
            rs.ask(client, "Cave", self.plan.lines, self.plan.fire, self.opts, 0, rule)
        )

    def test_the_heuristic_puts_the_fire_potion_first(self):
        self.assertEqual(rs.heuristic_focus(self.opts), "buy:%d" % rs.FIRE_PROTECTION)
        self.assertIn("fire:14132", [o for o, _ in self.opts])

    def test_act_is_the_default_and_a_sure_answer_acts(self):
        self.assertEqual(rs.policy({}).mode, jev.ACT)
        client = FakeClient("make:%d" % rs.MAJOR_HEALING, 0.8)
        judgment = self.run_ask(client)
        self.assertEqual(client.asked[0][0], "raid_supply")
        self.assertEqual(judgment.acted, jev.JEV)
        self.assertEqual(rs.focus_of(judgment, self.opts), "make:%d" % rs.MAJOR_HEALING)
        self.assertIn("raid supply: guild=Cave", judgment.line())

    def test_the_record_changes_only_when_the_answer_does(self):
        first = self.run_ask(FakeClient("make:%d" % rs.MAJOR_HEALING, 0.8))
        again = self.run_ask(FakeClient("make:%d" % rs.MAJOR_HEALING, 0.8))
        other = self.run_ask(FakeClient("make:%d" % rs.MAJOR_MANA, 0.8))
        self.assertEqual(first.signature, again.signature)
        self.assertNotEqual(first.signature, other.signature)

    def test_the_guilds_facts_are_the_raid_tabs_lineup(self):
        crew = [
            member("Grug", family=True, maintenance=False, class_id=rs.WARRIOR),
            member("Aylysae", maintenance=False, class_id=rs.PRIEST),
            member(
                "Zug",
                guild="Bonkers",
                family=True,
                maintenance=False,
                class_id=rs.WARRIOR,
            ),
        ]
        worn = [
            {"name": "Grug", "slot": 6, "fire_res": 10},
            {"name": "Zug", "slot": 6, "fire_res": 5},
        ]
        out = rs.guild_facts("Cave", crew, worn, (ALCHEMIST,), {})
        self.assertEqual({m.name for m in out.members}, {"Grug", "Aylysae"})
        by = {r.name: r for r in out.raiders}
        self.assertTrue(by["Grug"].main_tank)
        self.assertEqual(by["Grug"].fire, 10)

    def test_an_unsure_answer_or_none_keeps_the_heuristic(self):
        judgment = self.run_ask(FakeClient("make:%d" % rs.MAJOR_HEALING, 0.3))
        self.assertEqual(
            rs.focus_of(judgment, self.opts), rs.heuristic_focus(self.opts)
        )
        judgment = self.run_ask(FakeClient(None, 0))
        self.assertEqual(judgment.status, jev.TIMEOUT)
        self.assertEqual(
            rs.focus_of(judgment, self.opts), rs.heuristic_focus(self.opts)
        )
        self.assertEqual(rs.focus_of(None, self.opts), rs.heuristic_focus(self.opts))

    def test_off_asks_nothing(self):
        client = FakeClient("make:%d" % rs.MAJOR_HEALING, 0.9)
        self.assertIsNone(self.run_ask(client, {"JEV_MODE_RAID_SUPPLY": "off"}))
        self.assertFalse(client.asked)


class TheCorpsHasAlchemistsAndACook(unittest.TestCase):
    def test_alchemists_and_a_cook_are_posted_after_the_tailors(self):
        crew = [
            member("Derred", skills={gc.TAILORING: (300, 300), gc.ALCHEMY: (300, 300)}),
            member("Oden", skills={gc.ALCHEMY: (300, 375)}),
            member("Fitozz", skills={gc.ALCHEMY: (300, 300), gc.COOKING: (300, 300)}),
            member("Beerix", skills={gc.COOKING: (300, 300)}),
        ]
        roles = {p.name: p.role for p in gc.plan_corps(crew)["Cave"]}
        self.assertEqual(roles["Derred"], "tailor")
        self.assertEqual(roles["Oden"], "alchemist")
        self.assertEqual(roles["Fitozz"], "alchemist")
        self.assertEqual(roles["Beerix"], "cook")

    def test_the_cooldowns_read_the_raid_supplys_own_rows(self):
        rows = [
            {"source": "raidsupply:craft:17556", "target_name": "Oden", "age": 3},
            {"source": "guildcorps:craft:18405", "target_name": "Derred", "age": 3},
            {
                "source": "raidsupply:supply:13464",
                "target_name": "Hebus",
                "target_arg": "Oden",
                "age": 9,
            },
        ]
        recent = gc.recent_from_rows(rows, prefix=rs.SOURCE)
        self.assertEqual(recent[("Oden", "craft", 17556)], 3)
        self.assertEqual(recent[("to:Oden", "supply", 13464)], 9)
        self.assertNotIn(("Derred", "craft", 18405), recent)


class TheRaidTab(unittest.TestCase):
    def test_the_card_counts_the_night_against_the_guilds_stock(self):
        card = rs.card(
            RAIDERS, {rs.MAJOR_HEALING: 25}, {HEALING_SPELL: ["Oden"]}, None, 8_046_728
        )
        rows = {row["entry"]: row for row in card["supplies"]}
        self.assertEqual(rows[rs.MAJOR_HEALING]["cells"][2], "25")
        self.assertEqual(rows[rs.MAJOR_HEALING]["route"], rs.MAKE)
        self.assertEqual(rows[rs.FIRE_PROTECTION]["route"], rs.BUY)
        self.assertEqual(card["fire"][0]["cells"][:3], ["Grug", "main tank", "200"])
        self.assertIn("804 gold", card["budget_line"])
        self.assertIn("80 gold a day", card["budget_line"])

    def test_the_supply_section_names_the_field_repair_bot_as_unobtainable(self):
        # #774: Schematic 18235 has no trainer, vendor, loot or quest source.
        group = {"guild": "Cave", "family": "Grug", "family_names": ["Grug"]}
        group["rows"] = [{"name": "Grug", "level": 60, "class_id": 1}]
        chars = [{"name": "Grug", "level": 60, "class": 1}]
        supply = {"have": {}, "knowers": {}, "bank": 0}
        card = raidready.build_guild(group, chars, [], [], 55, {}, supply=supply)
        lines = card["supply"]["unobtainable"]
        self.assertTrue(
            any(
                "Field Repair Bot 74A is unobtainable on this realm" in line
                and "Schematic 18235" in line
                for line in lines
            ),
            lines,
        )

    def test_the_supply_section_names_onyxia_scale_cloak_as_unobtainable(self):
        group = {"guild": "Cave", "family": "Grug", "family_names": ["Grug"]}
        group["rows"] = [{"name": "Grug", "level": 60, "class_id": 1}]
        chars = [{"name": "Grug", "level": 60, "class": 1}]
        supply = {"have": {}, "knowers": {}, "bank": 0}
        card = raidready.build_guild(group, chars, [], [], 55, {}, supply=supply)
        lines = card["supply"]["unobtainable"]
        self.assertTrue(
            any(
                "Onyxia Scale Cloak is unobtainable on this realm" in line
                and "not needed for Molten Core" in line
                and "only relevant to Blackwing Lair" in line
                and "craft spell 19093" in line
                and "2026-11-13 realm database read" in line
                and "no trainer, vendor, loot or quest source" in line
                for line in lines
            ),
            lines,
        )
        blockers = [row["text"] for row in card["blockers"]]
        self.assertFalse(
            any("Onyxia Scale Cloak" in blocker for blocker in blockers), blockers
        )

    def test_the_page_draws_the_unobtainable_lines(self):
        raid = (HERE / "app" / "views" / "raid.js").read_text(encoding="utf-8")
        self.assertIn("s.unobtainable", raid)

    def test_mc_facts_document_excludes_onyxia_scale_cloak(self):
        facts = " ".join(
            (HERE / "docs" / "MC-SPELL-FACTS.md").read_text(encoding="utf-8").split()
        )
        self.assertIn("Onyxia Scale Cloak is unobtainable on this realm", facts)
        self.assertIn("not needed for Molten Core", facts)
        self.assertIn("Nefarian's Shadow Flame in Blackwing Lair", facts)

    def test_the_readiness_card_carries_the_supply_section(self):
        group = {
            "guild": "Cave",
            "family": "Grug",
            "family_names": ["Grug"],
            "rows": [
                {"name": "Grug", "level": 60, "class_id": 1},
                {"name": "Aylysae", "level": 60, "class_id": 5},
            ],
        }
        chars = [
            {"name": "Grug", "level": 60, "class": 1},
            {"name": "Aylysae", "level": 60, "class": 5},
        ]
        card = raidready.build_guild(
            group,
            chars,
            [{"name": "Grug", "slot": 6, "fire_res": 10}],
            [],
            55,
            {},
            supply={"have": {}, "knowers": {}, "bank": 0},
        )
        self.assertIn("supply", card)
        fire = {row["cells"][0]: row["cells"] for row in card["supply"]["fire"]}
        self.assertEqual(fire["Grug"][3], "10")


class TheBridgePass(unittest.TestCase):
    def body(self, name):
        start = BRIDGE.index("    async def %s(" % name)
        end = BRIDGE.index("\n    async def ", start + 10)
        return BRIDGE[start:end]

    def test_the_withdrawal_is_the_masters_only_and_only_at_a_vault(self):
        market = self.body("_raid_supply_market")
        self.assertIn('"bank withdraw %d" % copper', market)
        self.assertIn("raidsupply.WITHDRAW_SOURCE", market)
        self.assertLess(
            market.index("travel.spawn_in_reach"), market.index('"bank withdraw %d"')
        )
        self.assertEqual(BRIDGE.count('"bank withdraw'), 1)
        # The master is the guild's leader, read from the guild row itself.
        self.assertIn(
            "c.guid = g.leaderguid", BRIDGE[BRIDGE.index("_RAID_SUPPLY_BANK_SQL = (") :]
        )

    def test_purchases_carry_their_copper_in_the_source(self):
        market = self.body("_raid_supply_market")
        self.assertIn("raidsupply.ah_source(buy.entry, buy.spend)", market)
        self.assertIn("_fetch_auctioneer, master", market)

    def test_the_corps_pass_runs_the_raid_supply_with_its_busy_members(self):
        corps = self.body("_guild_corps_once")
        self.assertIn("busy |= {step.holder for step in plan.steps}", corps)
        self.assertIn("self._raid_supply_once(facts, plan.corps, busy, cap)", corps)
        supply = self.body("_raid_supply_once")
        self.assertIn('log.info("raid supply: started %d step(s)", started)', supply)
        self.assertIn(
            "self._run_corps_step(step, cap)", self.body("_raid_supply_guild")
        )
        focus = self.body("_raid_supply_focus")
        self.assertIn("raidsupply.ask(", focus)
        self.assertIn("judgment.signature", focus)

    def test_the_guild_bank_pass_holds_the_raid_gold_back(self):
        start = BRIDGE.index("def _fetch_guild_money(")
        self.assertIn(
            "raidsupply.hold_back(rows, ledger)", BRIDGE[start : start + 3000]
        )


_BRIDGE_TREE = ast.parse(BRIDGE)
_BRIDGE_FUNCTIONS = tuple(
    node
    for node in ast.walk(_BRIDGE_TREE)
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
)


def _bridge_tree():
    """The one parsed bridge.py tree; _functions selects from it."""
    return _BRIDGE_TREE


def _functions(names):
    found = [node for node in _BRIDGE_FUNCTIONS if node.name in names]
    return ast.Module(body=found, type_ignores=[])


class _Log:
    def __init__(self):
        self.lines = []

    def info(self, msg, *a, **k):
        self.lines.append(msg % a if a else msg)

    warning = exception = debug = info


def _thread(fn, *a, **k):
    async def run():
        return fn(*a, **k)

    return run()


class _Task:
    def add_done_callback(self, cb):
        return None


class TheBridgePassRuns(unittest.TestCase):
    """The pass's own code, loaded out of bridge.py and run against fakes: a
    Cave with an alchemist holding the herbs, a guild master standing at the
    vault and at a counter, and Jev answering."""

    PASS = (
        "_raid_supply_once",
        "_raid_supply_guild",
        "_raid_supply_focus",
        "_raid_supply_market",
        "_farm_assign_guild",
    )

    def run_pass(
        self,
        at_vault=True,
        at_counter=True,
        listings=(),
        farm=None,
        extra_over=None,
        night=None,
    ):
        """`farm` adds to the Cave: "members" and "posts" beside the
        alchemist, "recent" farmassign rows, "tasks" standing from a pass."""
        farm = farm or {}
        world = {"rows": [], "auction": [], "judgments": [], "steps": [], "orders": []}
        log = _Log()
        oden = alchemist(
            carried=(held(1, 13464, 6), held(2, 13465, 3), held(3, VIAL, 3))
        )
        members = [oden, *raider_members(), *farm.get("members", ())]
        extra = {
            "worn": [],
            "letters": [],
            "bank": {"Cave": 8_046_728},
            "masters": {"Cave": "Grug"},
            "purses": {"Grug": 400_000},
            "ledger": [],
            "recent": [],
            "farm_recent": list(farm.get("recent", ())),
        }
        if extra_over:
            extra.update(extra_over)

        def create_task(coro):
            # The step is never run; its own coroutine names the step it holds.
            step = coro.cr_frame.f_locals.get("step")
            if step is not None:
                world["steps"].append(step)
            coro.close()
            return _Task()

        ns = {
            "asyncio": types.SimpleNamespace(
                to_thread=_thread, create_task=create_task
            ),
            "log": log,
            "time": types.SimpleNamespace(monotonic=lambda: 100.0),
            "jev": jev,
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=Exception)
            ),
            "raidsupply": rs,
            "farmassign": fa,
            "guildcorps": gc,
            "auction": auction,
            "travel": types.SimpleNamespace(
                spawn_in_reach=lambda spawn, where, yards: at_vault
            ),
            "TOWN_COUNTER_YARDS": 8,
            "_log_capped": lambda prefix, notes: [
                log.info("%s: %s", prefix, n) for n in notes
            ],
            "_fetch_raid_supply_facts": lambda m: extra,
            "_request_fire_potion_order": lambda lines: world["orders"].append(
                tuple(lines)
            ),
            "_insert_jev_judgment": lambda j: world["judgments"].append(j),
            "_fetch_teams": lambda names: {n: "alliance" for n in names},
            "_fetch_auction_listings": lambda entries, house: list(listings),
            "_nearest_vault": lambda name: {"x": 0},
            "_fetch_positions": lambda names: {n: {"map_id": 0} for n in names},
            "_insert_guild": lambda who, command, source: (
                world["rows"].append((who, command, source)) or 7
            ),
            "_fetch_auctioneer": lambda name: {"faction": 12} if at_counter else None,
            "_fetch_free_slots": lambda names: {n: 10 for n in names},
            "_insert_auction": lambda who, command, source: (
                world["auction"].append((who, command, source)) or 9
            ),
        }
        exec(compile(_functions(self.PASS), "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source

        class Self:
            _corps_steps = {}
            _raid_supply_said = {}
            _raid_supply_night = dict(night or {})
            _farm_tasks = dict(farm.get("tasks") or {})
            _mail_walk_tasks = set()
            _jev = types.SimpleNamespace(
                ready=lambda kind: True,
                ask=FakeClient("make:%d" % rs.MAJOR_HEALING, 0.9).ask,
            )

            def _mail_walk_task_done(self, task):
                return None

            async def _run_corps_step(self, step, cap):
                return None

            async def _run_farm_errand(self, guild, task, at, cap):
                return None

        me = Self()
        for name in self.PASS:
            setattr(me, name, types.MethodType(ns[name], me))
        facts = {"members": members, "vendors": {}}
        posts = {"Cave": (ALCHEMIST, *farm.get("posts", ()))}
        asyncio.run(me._raid_supply_once(facts, posts, set(), 600.0))
        return world, log, me

    def test_the_pass_starts_the_alchemists_craft_and_records_jevs_focus(self):
        _, log, me = self.run_pass()
        self.assertIn("Oden", me._corps_steps)
        self.assertTrue(
            any(
                line.startswith("raid supply: guild=Cave focus=make:13446")
                for line in log.lines
            )
        )
        self.assertIn("raid supply: started 1 step(s)", log.lines)
        self.assertIn("Cave", me._raid_supply_said)

    def test_the_fire_potion_order_carries_the_other_guilds_last_shortfall(self):
        other = types.SimpleNamespace(name="kept from the other family's pass")
        old = types.SimpleNamespace(name="this guild's line of the pass before")
        world, _, me = self.run_pass(night={"Bonkers": (other,), "Cave": (old,)})
        self.assertEqual(len(world["orders"]), 1)
        self.assertIn(other, world["orders"][0])
        self.assertNotIn(old, world["orders"][0])
        self.assertEqual(world["orders"][0], (other, *me._raid_supply_night["Cave"]))
        self.assertTrue(me._raid_supply_night["Cave"])

    def test_the_bridge_pass_logs_short_reagent_and_drink_seats_from_seat_facts(self):
        _, default_log, _ = self.run_pass()
        self.assertTrue(
            any(
                "reagents short nothing, drink short nothing" in line
                for line in default_log.lines
            )
        )
        _, log, _ = self.run_pass(
            extra_over={
                "seat_reagents": {r.name: {} for r in RAIDERS},
                "seat_drink": {r.name: 0 for r in RAIDERS},
                "known_spells": {},
                "bank_reagents": {},
                "bank_drink": 0,
            }
        )
        supply_lines = [
            line for line in log.lines if line.startswith("raid supply: Cave:")
        ]
        self.assertTrue(supply_lines)
        line = supply_lines[0]
        self.assertIn("reagents short Aylysae 0/", line)
        self.assertIn("drink short Aylysae 0/", line)

    def test_the_master_withdraws_at_the_vault_and_buys_at_the_counter(self):
        listings = [auction.Listing(11, rs.FIRE_PROTECTION, "FPP", 5, 20_000, 2)]
        world, log, _ = self.run_pass(listings=listings)
        self.assertEqual(
            world["rows"], [("Grug", "bank withdraw 20000", rs.WITHDRAW_SOURCE)]
        )
        # Nothing withdrawn is on the ledger yet, so nothing is bought this pass.
        self.assertFalse(world["auction"])
        self.assertTrue(any("no unspent raid budget" in line for line in log.lines))

    def test_away_from_the_vault_nothing_is_withdrawn(self):
        listings = [auction.Listing(11, rs.FIRE_PROTECTION, "FPP", 5, 20_000, 2)]
        world, log, _ = self.run_pass(at_vault=False, listings=listings)
        self.assertFalse(world["rows"])
        self.assertTrue(any("is not at a vault" in line for line in log.lines))

    def farm_steps(self, world):
        return [
            s
            for s in world["steps"]
            if s.walk and s.walk.source.startswith("farmassign:")
        ]

    def test_a_pass_mails_only_what_the_assigned_gatherer_collected(self):
        # Hebus is the herbalist; Anneve already carries Dreamfoil, stock
        # that was in the guild before anyone farmed.
        hebus = member("Hebus", skills={gc.HERBALISM: (300, 300)}, maintenance=True)
        anneve = member("Anneve", maintenance=False, carried=(held(30, 13463, 4),))
        herbalist = gc.Post("Hebus", "herbalist", gc.HERBALISM, 300, 300)
        farm = {"members": [hebus], "posts": [herbalist]}
        world, log, me = self.run_pass(farm={**farm, "members": [hebus, anneve]})
        # The task stands and its gather errand is started (#1833); the
        # assignment line waits for that errand's row (tests/test_farmassign.py).
        self.assertEqual(
            [task.bot for task, _ in me._farm_tasks["Cave"].values()], ["Hebus"]
        )
        self.assertEqual(self.farm_steps(world), [])
        ((task, _),) = me._farm_tasks["Cave"].values()
        # Next pass Hebus carries a stack it gathered for its task.
        gathered = member(
            "Hebus",
            skills={gc.HERBALISM: (250, 300)},
            carried=(held(50, task.material, 7),),
        )
        farm = {**farm, "members": [gathered, anneve], "tasks": me._farm_tasks}
        world, log, _ = self.run_pass(farm=farm)
        steps = self.farm_steps(world)
        self.assertEqual([s.holder for s in steps], ["Hebus"])
        self.assertEqual(steps[0].rows[0].command.split()[:2], ["send", "item:50"])
        self.assertFalse(
            any(line.startswith("farmassign: assigned") for line in log.lines)
        )

    def test_a_held_farm_task_posts_its_stack_and_stops(self):
        task = fa.Task("Hebus", 13463, "Dreamfoil", "Eastern Plaguelands", 0, 60)
        gatherer = member(
            "Hebus",
            skills={gc.HERBALISM: (250, 300)},
            carried=(held(50, 13463, 7),),
        )
        farm = {
            "members": [gatherer],
            "posts": [gc.Post("Hebus", "herbalist", gc.HERBALISM, 300, 300)],
            "tasks": {"Cave": {13463: (task, 100.0)}},
        }
        holds = {"farm_held": {"Hebus": (0, 139)}}
        world, _, bridge = self.run_pass(farm=farm, extra_over=holds)
        (step,) = self.farm_steps(world)
        self.assertEqual(step.rows[0].command.split()[:2], ["send", "item:50"])
        self.assertNotIn(13463, bridge._farm_tasks["Cave"])

        world, _, _ = self.run_pass(
            farm={**farm, "tasks": bridge._farm_tasks}, extra_over=holds
        )
        self.assertEqual(self.farm_steps(world), [])

    def test_the_farm_task_update_cannot_interleave_with_another_pass(self):
        # `_farm_tasks` is read, merged and written back in one method; with
        # no await inside it a second pass on the event loop cannot run in
        # between and clobber the first pass's tasks.
        (fn,) = _functions(("_farm_assign_guild",)).body
        self.assertIsInstance(fn, ast.FunctionDef)
        self.assertFalse(any(isinstance(n, ast.Await) for n in ast.walk(fn)))

    def test_a_second_pass_inside_the_cooldown_queues_no_mail(self):
        task = fa.Task("Hebus", 13463, "Dreamfoil", "Eastern Plaguelands", 0, 60)
        hebus = member(
            "Hebus",
            skills={gc.HERBALISM: (250, 300)},
            carried=(held(50, 13463, 7),),
        )
        herbalist = gc.Post("Hebus", "herbalist", gc.HERBALISM, 300, 300)
        farm = {
            "members": [hebus],
            "posts": [herbalist],
            "tasks": {"Cave": {13463: (task, 100.0)}},
        }
        first, _, _ = self.run_pass(farm=farm)
        self.assertEqual(len(self.farm_steps(first)), 1)
        rows = [
            {"source": fa.source_for("post", 13463), "target_name": "Hebus", "age": 5}
        ]
        second, _, _ = self.run_pass(farm={**farm, "recent": rows})
        self.assertEqual(self.farm_steps(second), [])


DAY = 86400
# 2026-10-05 00:00 UTC.
WEEK_AGO = 1791158400


def snapshot(epoch, alchemy, name="Ugga", projected=None):
    return {
        "snapshot_epoch": epoch,
        "xp_projection": {"projected_at": projected},
        "crafters": {
            "Cave": [
                {
                    "crafter": rs.crafter_key(name),
                    "skills": {"alchemy": alchemy, "herbalism": 70},
                }
            ]
        },
    }


class TheAlchemistsPace(unittest.TestCase):
    def test_alchemist_pace_projects_raid_rank_dates(self):
        snaps = [
            snapshot(WEEK_AGO, 30),
            snapshot(WEEK_AGO + 3 * DAY, 33),
            snapshot(WEEK_AGO + 7 * DAY, 37, projected="2027-02-10T06:00:00Z"),
        ]
        card = rs.card([], {}, {}, crafters=["Ugga", "Grug"], snapshots=snaps)
        self.assertEqual(len(card["pace"]), 1)
        pace = card["pace"][0]
        self.assertEqual(pace["skill"], 37)
        self.assertEqual(pace["per_day"], 1.0)
        self.assertEqual(
            [(r["rank"], r["at"]) for r in pace["ranks"]],
            [
                (165, "2027-02-17"),
                (275, "2027-06-07"),
                (290, "2027-06-22"),
                (300, "2027-07-02"),
            ],
        )
        self.assertIn("up 1.0 points a day over the last 7 days", pace["line"])
        self.assertIn(
            "290 (Greater Fire Protection Potion) around 2027-06-22", pace["line"]
        )
        self.assertIn("around 2027-02-10", card["level_60_line"])

    def test_the_pace_reads_only_the_last_week(self):
        snaps = [
            snapshot(WEEK_AGO - 30 * DAY, 1),
            snapshot(WEEK_AGO, 30),
            snapshot(WEEK_AGO + 7 * DAY, 37),
        ]
        self.assertEqual(rs.alchemist_pace("Ugga", snaps)["per_day"], 1.0)

    def test_a_reached_rank_says_reached(self):
        snaps = [snapshot(WEEK_AGO, 160), snapshot(WEEK_AGO + DAY, 170)]
        pace = rs.alchemist_pace("Ugga", snaps)
        self.assertIsNone(pace["ranks"][0]["at"])
        self.assertIn("165 (Fire Protection Potion) reached", pace["line"])

    def test_no_gain_in_a_week_is_never_a_date(self):
        snaps = [snapshot(WEEK_AGO, 39), snapshot(WEEK_AGO + 7 * DAY, 39)]
        pace = rs.alchemist_pace("Ugga", snaps)
        self.assertIn("no gain in 7 days", pace["line"])
        self.assertIsNone(pace["per_day"])
        self.assertEqual(pace["ranks"], [])
        self.assertNotIn("202", pace["line"])

    def test_one_snapshot_is_not_yet_a_pace(self):
        pace = rs.alchemist_pace("Ugga", [snapshot(WEEK_AGO, 39)])
        self.assertIn("not yet measured", pace["line"])
        self.assertEqual(pace["ranks"], [])

    def test_a_failed_training_read_says_so_rather_than_no_alchemist(self):
        failed = {
            "snapshot_epoch": WEEK_AGO + DAY,
            "crafters": {"Cave": []},
            "crafter_read_failures": {"Cave": [rs.crafter_key("Ugga")]},
        }
        card = rs.card([], {}, {}, crafters=["Ugga"], snapshots=[failed])
        self.assertEqual(len(card["pace"]), 1)
        self.assertIn("training read failed", card["pace"][0]["line"])
        self.assertIsNone(rs.alchemist_pace("Grug", [failed]))

    def test_no_snapshot_says_the_pace_is_not_yet_measured(self):
        card = rs.card([], {}, {}, crafters=["Ugga"], snapshots=[])
        self.assertEqual(len(card["pace"]), 1)
        self.assertIn("not yet measured", card["pace"][0]["line"])
        self.assertIn("no level 60 date", card["level_60_line"])

    def test_the_readiness_card_passes_the_snapshots_through(self):
        group = {
            "guild": "Cave",
            "family": "Ugga",
            "family_names": ["Ugga"],
            "rows": [{"name": "Ugga", "level": 30, "class_id": 5}],
        }
        snaps = [snapshot(WEEK_AGO, 30), snapshot(WEEK_AGO + 7 * DAY, 37)]
        card = raidready.build_guild(
            group,
            [{"name": "Ugga", "level": 30, "class": 5}],
            [],
            [],
            55,
            {},
            supply={"have": {}, "knowers": {}, "bank": 0, "snapshots": snaps},
        )
        self.assertEqual(card["supply"]["pace"][0]["name"], "Ugga")

    def test_the_server_hands_the_snapshots_to_each_guild(self):
        handler = SERVER[SERVER.index("def _raidgoals") : SERVER.index("def _loot")]
        self.assertIn("snapshots = _metric_snapshots()", handler)
        self.assertIn("snapshots=snapshots", handler)

    def test_the_page_draws_the_pace_lines(self):
        raid = (HERE / "app" / "views" / "raid.js").read_text(encoding="utf-8")
        self.assertIn("s.pace", raid)
        self.assertIn("s.level_60_line", raid)


class StockpileTargetsAndHerbs(unittest.TestCase):
    @staticmethod
    def _mc_night_raiders(hunter_count: int = 0) -> list:
        raiders = []
        for i in range(8):
            raiders.append(
                rs.Raider("Tank%d" % i, rs.TANK, 1, main_tank=(i == 0), family=(i == 0))
            )
        for i in range(11):
            raiders.append(rs.Raider("Heal%d" % i, rs.HEALER, 5, False, False))
        for i in range(12):
            cls = 3 if i < hunter_count else 4
            raiders.append(rs.Raider("Phys%d" % i, rs.PHYSICAL, cls, False, False))
        for i in range(9):
            raiders.append(rs.Raider("Cast%d" % i, rs.CASTER, 8, False, False))
        return raiders

    def test_new_mc_consumables_in_supplies_with_sources(self):
        by_entry = rs.SUPPLY_BY_ENTRY
        arcane = by_entry[13454]
        self.assertEqual(arcane.name, "Greater Arcane Elixir")
        self.assertEqual(arcane.per_role, (0, 0, 0, 1))
        self.assertIsNotNone(arcane.make)
        self.assertEqual(arcane.make.spell, 17573)
        self.assertEqual(
            arcane.make.reagents, ((rs.DREAMFOIL, 3), (rs.MOUNTAIN_SILVERSAGE, 1))
        )
        self.assertIn("285", arcane.source)

        giants = by_entry[9206]
        self.assertEqual(giants.name, "Elixir of Giants")
        self.assertEqual(giants.per_role, (0, 0, 1, 0))
        self.assertEqual(giants.make.spell, 11472)
        self.assertEqual(giants.make.reagents, ((rs.SUNGRASS, 1), (rs.GROMSBLOOD, 1)))
        self.assertEqual(giants.make.recipe_item, 9298)
        self.assertIn("9298", giants.source)

        stone = by_entry[13455]
        self.assertEqual(stone.name, "Greater Stoneshield Potion")
        self.assertEqual(stone.per_role, (1, 0, 0, 0))
        self.assertEqual(stone.make.spell, 17570)
        self.assertEqual(
            stone.make.reagents, ((rs.STONESCALE_OIL, 2), (rs.THORIUM_ORE, 1))
        )
        self.assertEqual(stone.make.recipe_item, 13490)
        self.assertIn("13490", stone.source)

    def test_reagent_names_cover_every_crafted_supply_reagent(self):
        for supply in rs.SUPPLIES:
            if supply.make is None:
                continue
            for entry, _ in supply.make.reagents:
                self.assertIn(entry, rs.REAGENT_NAMES, supply.name)

    def test_per_guild_per_night_target_table_matches_2425(self):
        raiders = self._mc_night_raiders()
        wants = {
            entry: sum(by_raider.values())
            for entry, by_raider in rs.night_wants(raiders).items()
        }
        self.assertEqual(wants[rs.GREATER_FIRE_PROTECTION], 96)
        self.assertEqual(wants[rs.MAJOR_HEALING], 116)
        self.assertEqual(wants[rs.MAJOR_MANA], 82)
        self.assertEqual(wants[13510], 8)
        self.assertEqual(wants[13511], 11)
        self.assertEqual(wants[13512], 9)
        self.assertEqual(wants[13452], 20)
        self.assertEqual(wants[rs.GREATER_ARCANE_ELIXIR], 9)
        self.assertEqual(wants[rs.ELIXIR_OF_GIANTS], 12)
        self.assertEqual(wants[rs.GREATER_STONESHIELD_POTION], 8)
        self.assertEqual(wants[20452], 40)
        self.assertEqual(wants[13931], 40)

        with_hunters = rs.night_wants(self._mc_night_raiders(hunter_count=2))
        self.assertEqual(sum(with_hunters[rs.MAJOR_MANA].values()), 86)

        hs = rs.herb_shortfall(raiders, {}, guild="Cave")
        self.assertEqual(hs["guild"], "Cave")
        self.assertIn("Cave:", hs["line"])
        self.assertIn("Black Lotus", hs["lotus_note"])
        self.assertIn("flasks", hs["lotus_note"])
        by_entry = {row["entry"]: row for row in hs["herbs"]}
        expected_need = {
            rs.DREAMFOIL: 509,
            rs.GOLDEN_SANSAM: 232,
            rs.MOUNTAIN_SILVERSAGE: 192,
            rs.ICECAP: 197,
            rs.GROMSBLOOD: 68,
            rs.PLAGUEBLOOM: 40,
            rs.ELEMENTAL_FIRE: 96,
            rs.BLACK_LOTUS: 28,
            rs.STONESCALE_OIL: 40,
            rs.SUNGRASS: 12,
            rs.THORIUM_ORE: 8,
            rs.SANDWORM_MEAT: 40,
            rs.RAW_NIGHTFIN_SNAPPER: 40,
        }
        self.assertEqual(set(by_entry), set(expected_need))
        for entry, need in expected_need.items():
            row = by_entry[entry]
            self.assertEqual(row["need"], need, row["name"])
            self.assertEqual(row["held"], 0, row["name"])
            self.assertEqual(row["short"], need, row["name"])
            self.assertIn("%d needed, 0 held, %d short" % (need, need), row["line"])

    def test_held_consumables_and_reagents_reduce_per_guild_shortfall(self):
        raiders = self._mc_night_raiders()
        hs = rs.herb_shortfall(
            raiders,
            {
                rs.GREATER_ARCANE_ELIXIR: 5,
                rs.DREAMFOIL: 100,
                rs.BLACK_LOTUS: 10,
            },
            guild="Cave",
        )
        by_entry = {row["entry"]: row for row in hs["herbs"]}
        self.assertEqual(by_entry[rs.DREAMFOIL]["need"], 494)
        self.assertEqual(by_entry[rs.DREAMFOIL]["held"], 100)
        self.assertEqual(by_entry[rs.DREAMFOIL]["short"], 394)
        self.assertEqual(by_entry[rs.MOUNTAIN_SILVERSAGE]["need"], 187)
        self.assertEqual(by_entry[rs.BLACK_LOTUS]["need"], 28)
        self.assertEqual(by_entry[rs.BLACK_LOTUS]["held"], 10)
        self.assertEqual(by_entry[rs.BLACK_LOTUS]["short"], 18)

    def test_each_guild_card_carries_its_own_herb_shortfall_and_page_renders_it(self):
        cave_group = {
            "guild": "Cave",
            "family": "Grug",
            "family_names": ["Grug"],
            "rows": [
                {"name": "Grug", "level": 60, "class_id": 1},
                {"name": "Ugga", "level": 60, "class_id": 8},
            ],
        }
        cave_chars = [
            {"name": "Grug", "level": 60, "class": 1, "race": 1},
            {"name": "Ugga", "level": 60, "class": 8, "race": 3},
        ]
        bonkers_group = {
            "guild": "Bonkers",
            "family": "Zug",
            "family_names": ["Zug"],
            "rows": [
                {"name": "Zug", "level": 60, "class_id": 1},
            ],
        }
        bonkers_chars = [
            {"name": "Zug", "level": 60, "class": 1, "race": 2},
        ]
        cave_card = raidready.build_guild(
            cave_group,
            cave_chars,
            [],
            [],
            55,
            {},
            supply={"have": {rs.DREAMFOIL: 3}, "knowers": {}, "bank": 0},
        )
        bonkers_card = raidready.build_guild(
            bonkers_group,
            bonkers_chars,
            [],
            [],
            55,
            {},
            supply={"have": {rs.ELEMENTAL_FIRE: 2}, "knowers": {}, "bank": 0},
        )
        self.assertEqual(cave_card["faction"], "Alliance")
        self.assertEqual(bonkers_card["faction"], "Horde")
        for guild_card in (cave_card, bonkers_card):
            fire = {row["entry"]: row for row in guild_card["supply"]["supplies"]}[
                rs.FIRE_PROTECTION
            ]
            self.assertEqual(fire["route"], rs.VENDOR_RECIPE)
            self.assertEqual(fire["cells"][2], "0")
            self.assertEqual(fire["cells"][3], fire["cells"][1])
            self.assertIn("at a vendor first", fire["cells"][4])
            self.assertNotIn("auction house", fire["cells"][4])
        cave_hs = cave_card["supply"]["herb_shortfall"]
        bonkers_hs = bonkers_card["supply"]["herb_shortfall"]
        self.assertEqual(cave_hs["guild"], "Cave")
        self.assertEqual(bonkers_hs["guild"], "Bonkers")
        cave_herbs = {r["entry"]: r for r in cave_hs["herbs"]}
        bonkers_herbs = {r["entry"]: r for r in bonkers_hs["herbs"]}
        self.assertEqual(cave_herbs[rs.DREAMFOIL]["held"], 3)
        self.assertNotIn(rs.SUNGRASS, bonkers_herbs)
        self.assertEqual(bonkers_herbs[rs.ELEMENTAL_FIRE]["need"], 4)
        self.assertEqual(bonkers_herbs[rs.ELEMENTAL_FIRE]["held"], 2)
        self.assertEqual(bonkers_herbs[rs.ELEMENTAL_FIRE]["short"], 2)
        self.assertGreater(
            cave_herbs[rs.DREAMFOIL]["need"], bonkers_herbs[rs.DREAMFOIL]["need"]
        )

        raid_js = (HERE / "app" / "views" / "raid.js").read_text(encoding="utf-8")
        self.assertIn("herbShortfall(s.herb_shortfall)", raid_js)
        self.assertNotIn("gl.herb_shortfall", raid_js)


class TopRecipesTracking(unittest.TestCase):
    def test_card_tracks_top_recipes_as_acquired_or_not_per_family(self):
        card = rs.card(
            [],
            {},
            {17574: ["Ugga"]},
            carriers={13519: ["Grug"]},
        )
        top = {r["entry"]: r for r in card["top_recipes"]}
        self.assertEqual(set(top), {13494, 13519, 13521, 13520})
        self.assertTrue(top[13494]["acquired"])
        self.assertIn("Ugga", top[13494]["line"])
        self.assertTrue(top[13519]["acquired"])
        self.assertIn("Grug", top[13519]["line"])
        self.assertFalse(top[13521]["acquired"])
        self.assertIn("not acquired", top[13521]["line"])
        self.assertFalse(top[13520]["acquired"])

    def test_the_page_draws_top_recipes(self):
        raid = (HERE / "app" / "views" / "raid.js").read_text(encoding="utf-8")
        self.assertIn("s.top_recipes", raid)


class BufferReagentsAndDrink(unittest.TestCase):
    def test_buffer_spell_reagents_come_from_spell_dbc_and_fail_on_unknown_id(self):
        resolved = rs.resolve_buffer_spells(rs.ALL_BUFFER_SPELL_IDS)
        self.assertEqual(set(resolved), set(rs.ALL_BUFFER_SPELL_IDS))
        for spell_id, pairs in resolved.items():
            self.assertTrue(pairs, spell_id)
            for entry, per_cast in pairs:
                self.assertGreater(entry, 0)
                self.assertGreater(per_cast, 0)
        self.assertEqual(resolved[25916], ((21177, 1),))
        self.assertEqual(resolved[25918], ((21177, 1),))
        with self.assertRaises(KeyError):
            rs.resolve_buffer_spells([25895])
        with self.assertRaises(KeyError):
            rs.resolve_buffer_spells([9999999])

    def test_plan_guild_without_seat_supply_does_not_report_false_shorts(self):
        lineup = (
            raider("Grug", rs.TANK, rs.WARRIOR, main_tank=True),
            raider("Aylysae", rs.HEALER, rs.PRIEST),
            raider("Alindy", rs.CASTER, rs.MAGE),
            raider("Zork", rs.HEALER, rs.DRUID),
        )
        members = [
            member(r.name, maintenance=False, class_id=r.class_id, carried=())
            for r in lineup
        ]
        plan = rs.plan_guild(facts(members, raiders=lineup), {}, set())
        self.assertEqual(plan.reagents, ())
        self.assertEqual(plan.drink, ())
        self.assertIn("reagents short nothing, drink short nothing", rs.summary(plan))

    def test_priest_mage_druid_zero_reagents_and_healer_zero_drink_are_short(self):
        lineup = (
            raider("Grug", rs.TANK, rs.WARRIOR, main_tank=True),
            raider("Aylysae", rs.HEALER, rs.PRIEST),
            raider("Alindy", rs.CASTER, rs.MAGE),
            raider("Zork", rs.HEALER, rs.DRUID),
        )
        members = [
            member(r.name, maintenance=False, class_id=r.class_id) for r in lineup
        ]
        plan = rs.plan_guild(
            facts(
                members,
                raiders=lineup,
                seat_reagents={r.name: {} for r in lineup},
                seat_drink={r.name: 0 for r in lineup},
            ),
            {},
            set(),
        )
        line = rs.summary(plan)
        reagent_by_name = {r.name: r for r in plan.reagents}
        drink_by_name = {d.name: d for d in plan.drink}
        for name in ("Aylysae", "Alindy", "Zork"):
            self.assertEqual(reagent_by_name[name].have, 0)
            self.assertGreater(reagent_by_name[name].want, 0)
            self.assertGreater(reagent_by_name[name].short, 0)
            self.assertEqual(reagent_by_name[name].route, rs.ROUTE_VENDOR)
            self.assertIn(
                "%s 0/%d" % (name, reagent_by_name[name].want),
                line,
            )
        for name in ("Aylysae", "Alindy", "Zork"):
            self.assertEqual(drink_by_name[name].have, 0)
            self.assertGreater(drink_by_name[name].want, 0)
            self.assertGreater(drink_by_name[name].short, 0)
            self.assertEqual(drink_by_name[name].route, rs.ROUTE_MAGE_CONJURE)
            self.assertIn(
                "%s 0/%d" % (name, drink_by_name[name].want),
                line,
            )
        self.assertNotIn("Grug", reagent_by_name)
        self.assertNotIn("Grug", drink_by_name)
        self.assertIn("reagents short ", line)
        self.assertIn(", drink short ", line)

    def test_summary_exact_shape_for_single_short_priest(self):
        priest_only = (raider("Aylysae", rs.HEALER, rs.PRIEST),)
        members = [member("Aylysae", maintenance=False, class_id=rs.PRIEST)]
        plan = rs.plan_guild(
            facts(
                members,
                raiders=priest_only,
                seat_reagents={"Aylysae": {}},
                seat_drink={"Aylysae": 0},
            ),
            {},
            set(),
        )
        line = rs.summary(plan)
        reagent_want = plan.reagents[0].want
        drink_want = plan.drink[0].want
        self.assertEqual(plan.drink[0].route, rs.ROUTE_VENDOR)
        self.assertIn(
            "raid supply: Cave: reagents short Aylysae 0/%d, drink short Aylysae 0/%d"
            % (reagent_want, drink_want),
            line,
        )

    def test_routes_cover_vendor_mage_conjure_and_guild_bank(self):
        no_mage = (raider("Aylysae", rs.HEALER, rs.PRIEST),)
        vendor_drink = rs.seat_drink_lines(no_mage, {"Aylysae": 0}, guild_bank_drink=0)
        self.assertEqual(vendor_drink[0].route, rs.ROUTE_VENDOR)

        with_mage = (
            raider("Aylysae", rs.HEALER, rs.PRIEST),
            raider("Alindy", rs.CASTER, rs.MAGE),
        )
        conjure_drink = rs.seat_drink_lines(
            with_mage, {"Aylysae": 0, "Alindy": 0}, guild_bank_drink=0
        )
        self.assertEqual(conjure_drink[0].route, rs.ROUTE_MAGE_CONJURE)

        bank_drink = rs.seat_drink_lines(
            with_mage, {"Aylysae": 0, "Alindy": 0}, guild_bank_drink=40
        )
        self.assertEqual(bank_drink[0].route, rs.ROUTE_GUILD_BANK)

        resolved = rs.resolve_buffer_spells(rs.ALL_BUFFER_SPELL_IDS)
        sacred_candle = resolved[21564][0][0]
        bank_reagents = rs.seat_reagent_lines(
            no_mage,
            {"Aylysae": {}},
            guild_bank_reagents={sacred_candle: 10},
        )
        self.assertEqual(bank_reagents[0].route, rs.ROUTE_GUILD_BANK)

    def test_raid_page_blockers_and_supply_card_name_the_same_short_seats(self):
        group = {
            "guild": "Bonkers",
            "family": "Zug",
            "family_names": ["Zug"],
            "rows": [
                {"name": "Zug", "level": 60, "class_id": 1},
                {"name": "Uzza", "level": 60, "class_id": 5},
                {"name": "Oz", "level": 60, "class_id": 8},
                {"name": "Zork", "level": 60, "class_id": 11},
            ],
        }
        chars = [
            {"name": "Zug", "level": 60, "class": 1},
            {"name": "Uzza", "level": 60, "class": 5},
            {"name": "Oz", "level": 60, "class": 8},
            {"name": "Zork", "level": 60, "class": 11},
        ]
        card = raidready.build_guild(
            group,
            chars,
            [],
            [],
            55,
            {},
            supply={
                "have": {},
                "knowers": {},
                "bank": 0,
                "seat_reagents": {
                    "Uzza": {},
                    "Oz": {},
                    "Zork": {},
                },
                "seat_drink": {
                    "Uzza": 0,
                    "Oz": 0,
                    "Zork": 0,
                },
                "known_spells": {},
                "bank_reagents": {},
                "bank_drink": 0,
            },
        )
        blocker_text = "\n".join(b["text"] for b in card["blockers"])
        supply_section = card["supply"]
        self.assertEqual(
            {r["name"] for r in supply_section["seat_reagents"] if r["short"]},
            {"Uzza", "Oz", "Zork"},
        )
        self.assertEqual(
            {d["name"] for d in supply_section["seat_drink"] if d["short"]},
            {"Uzza", "Oz", "Zork"},
        )
        for name in ("Uzza", "Oz", "Zork"):
            self.assertIn(name, blocker_text)
        self.assertIn(rs.ROUTE_VENDOR, blocker_text)
        self.assertIn(rs.ROUTE_MAGE_CONJURE, blocker_text)

    def test_fetch_raid_supply_reads_seat_reagents_and_drink(self):
        import map_server
        import realmread

        map_server._RAID_SPELL_REAGENTS = None
        resolved = rs.resolve_buffer_spells(rs.ALL_BUFFER_SPELL_IDS)
        powder = resolved[23028][0][0]
        rd = realmread.Memory(
            {
                map_server._RAID_SUPPLY_SPELL_DBC: [],
                map_server._RAID_SUPPLY_HAVE: [],
                map_server._RAID_SUPPLY_GBANK: [],
                map_server._RAID_SUPPLY_KNOWN: [
                    {"guildid": 24, "name": "Oz", "spell": 23028},
                ],
                map_server._RAID_SUPPLY_MONEY: [{"guildid": 24, "bank": 50000}],
                map_server._RAID_SUPPLY_SEAT_REAGENTS: [
                    {"guildid": 24, "name": "Oz", "entry": powder, "count": 7},
                ],
                map_server._RAID_SUPPLY_SEAT_DRINK: [
                    {"guildid": 24, "name": "Uzza", "units": 12},
                ],
                map_server._RAID_SUPPLY_GBANK_DRINK: [],
            }
        )
        got = map_server._fetch_raid_supply(rd, [24])[24]
        self.assertEqual(got["seat_reagents"]["Oz"][powder], 7)
        self.assertEqual(got["seat_drink"]["Uzza"], 12)
        self.assertEqual(got["known_spells"]["Oz"], {23028})


class TheBridgeIsParsedOnce(unittest.TestCase):
    """The bridge source is parsed once, not again on each helper call."""

    def test_functions_select_without_reparsing_bridge(self):
        with mock.patch.object(
            ast, "parse", side_effect=AssertionError("bridge re-parsed")
        ):
            first = _functions(("_raid_supply_market",))
            second = _functions(("_raid_supply_market",))
        self.assertEqual("_raid_supply_market", first.body[0].name)
        self.assertIsNot(first, second)


if __name__ == "__main__":
    unittest.main()
