"""The item plan (#1967): where every stack should be, and why.

Pure: rows in, a plan out. These tests build Stack and Member rows by hand and
one block from rows of the 2026-11-07 dump (a level 54 druid's blue items).
"""

from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import itemplan  # noqa: E402
from itemplan import (  # noqa: E402
    AUCTION,
    BANK_PERSONAL,
    DESTROY,
    GIVE,
    GUILD_BANK,
    KEEP_CARRY,
    SELL_VENDOR,
    Context,
    Member,
    Stack,
)

TAILORING, FIRST_AID, LEATHERWORKING = 197, 129, 165
MAGE, DRUID, PALADIN = 8, 11, 2

_counter = [0]


def stack(holder="Ana", loc="carried_bag", entry=1, name="Thing", **kw):
    _counter[0] += 1
    base = dict(
        item_class=15,
        subclass=0,
        quality=1,
        count=1,
        sell=0,
        bind=0,
        soulbound=False,
        req_level=0,
        item_level=1,
        stackable=1,
        index=_counter[0],
    )
    base.update(kw)
    return Stack(holder, loc, entry, name, **base)


def member(name="Ana", level=54, cls=MAGE, skills=(), **kw):
    base = dict(family="Fam", carried_slots=72, bank_slots=88)
    base.update(kw)
    return Member(name, base.pop("family"), level, cls, tuple(skills), **base)


def decide(stacks, members, ctx=None):
    plan = itemplan.plan(stacks, members, ctx or Context(fire_gear=frozenset()))
    return {d.key: d for d in plan.decisions}, plan


def one(stacks, members, target, ctx=None):
    by_key, _plan = decide(stacks, members, ctx)
    return by_key[target.key]


class QuestItems(unittest.TestCase):
    def test_open_quest_item_is_kept_carried(self):
        q = stack(entry=5, name="Rune", item_class=12, sell=300, bind=1)
        ctx = Context(open_quest_items={"Ana": frozenset({5})})
        d = one([q], [member()], q, ctx)
        self.assertEqual((d.route, d.goal), (KEEP_CARRY, itemplan.QUEST))

    def test_unread_quest_log_never_sells_or_destroys(self):
        priced = stack(entry=6, item_class=12, sell=625, bind=0)
        free = stack(entry=7, item_class=12, sell=0, bind=4)
        by_key, _ = decide([priced, free], [member(carried_slots=13)])
        for s in (priced, free):
            self.assertNotIn(by_key[s.key].route, itemplan.IRREVERSIBLE)


class TradeStock(unittest.TestCase):
    TAILOR = (TAILORING, 145, 225)

    def test_needed_reagent_kept_and_surplus_routed(self):
        dye = [
            stack(
                entry=6260,
                name="Blue Dye",
                item_class=7,
                subclass=11,
                sell=12,
                count=20,
            )
            for _ in range(3)
        ]
        tailor = member(skills=[self.TAILOR])
        ctx = Context(guild_free={("Fam", itemplan.GUILD_TAB_MATERIALS): 5})
        by_key, _ = decide(dye, [tailor], ctx)
        routes = [by_key[s.key].route for s in dye]
        # Azure Silk Hood: 2 dye a cast, 12 casts = 24 units: two whole stacks.
        self.assertEqual(routes.count(KEEP_CARRY), 2)
        self.assertEqual(routes.count(GUILD_BANK), 1)
        surplus = [by_key[s.key] for s in dye if by_key[s.key].route == GUILD_BANK][0]
        self.assertEqual(surplus.tab, itemplan.GUILD_TAB_MATERIALS)

    def test_surplus_goes_to_the_family_member_who_works_the_trade(self):
        cloth = stack(
            holder="Bo",
            entry=4306,
            name="Silk Cloth",
            item_class=7,
            subclass=5,
            sell=60,
            count=20,
        )
        bo = member("Bo", cls=DRUID)
        tailor = member("Ana", skills=[self.TAILOR])
        d = one([cloth], [bo, tailor], cloth)
        self.assertEqual((d.route, d.target), (GIVE, "Ana"))

    def test_grey_recipe_asks_for_nothing(self):
        # Bolt of Linen is grey at skill 145: raw Linen Cloth is surplus.
        linen = stack(
            entry=2589, name="Linen Cloth", item_class=7, subclass=5, sell=13, count=20
        )
        d = one([linen], [member(skills=[(TAILORING, 145, 225)])], linen)
        self.assertEqual(d.route, SELL_VENDOR)


class EnchantingStock(unittest.TestCase):
    """A rung's dust and essences are stock of the enchanter, not surplus."""

    ENCHANTING = 333

    def dust(self, entry=10940, name="Strange Dust", count=6):
        return stack(
            entry=entry,
            name=name,
            item_class=7,
            subclass=12,
            sell=0,
            count=count,
        )

    def route(self, dust, value, ceiling):
        ctx = Context(guild_free={("Fam", itemplan.GUILD_TAB_MATERIALS): 5})
        enchanter = member(skills=[(self.ENCHANTING, value, ceiling)])
        return one([dust], [enchanter], dust, ctx).route

    def test_the_dust_of_the_enchanters_rung_stays_with_the_enchanter(self):
        # Spell 7418 consumes one dust per cast; six fit its 12-cast stock.
        self.assertEqual(self.route(self.dust(), 23, 75), KEEP_CARRY)

    def test_every_disenchanted_reagent_of_a_rung_is_a_need(self):
        # DISENCHANT_FED specifies the ingredients of each craft.RECIPES rung.
        for rung in itemplan.craft.RECIPES[self.ENCHANTING]:
            needs = itemplan.trade_needs(
                member(skills=[(self.ENCHANTING, rung.min_skill, 300)])
            )
            for reagent in itemplan.craft_rhythm.DISENCHANT_FED[rung.spell_id]:
                with self.subTest(rung=rung.name, reagent=reagent.label):
                    self.assertGreaterEqual(
                        needs[reagent.entry]["now"], reagent.per_cast
                    )

    def test_dust_above_the_stock_still_goes_to_the_vault(self):
        # The 80 units exceed the stock for spell 7418 at skill 23.
        dust = [self.dust(count=20) for _ in range(4)]
        ctx = Context(guild_free={("Fam", itemplan.GUILD_TAB_MATERIALS): 5})
        by_key, _ = decide(dust, [member(skills=[(self.ENCHANTING, 23, 75)])], ctx)
        routes = [by_key[s.key].route for s in dust]
        self.assertIn(GUILD_BANK, routes)

    def test_dust_no_rung_eats_any_more_is_surplus(self):
        # The last Strange Dust rung (7857) ends at skill 154 in craft.RECIPES.
        self.assertEqual(self.route(self.dust(), 160, 225), GUILD_BANK)


class SkippedReasons(unittest.TestCase):
    def test_a_decision_records_why_its_earlier_options_failed(self):
        food = [
            stack(
                entry=100 + n,
                name="Moist Cornbread %d" % n,
                item_class=0,
                subclass=5,
                sell=25,
                count=10 + n,
            )
            for n in range(5)
        ]
        by_key, _ = decide(food, [member()])
        sold = [d for d in by_key.values() if d.route == SELL_VENDOR]
        self.assertEqual(len(sold), 2)
        for d in sold:
            self.assertEqual(d.options[0], KEEP_CARRY)
            self.assertEqual(len(d.skipped), 1)
            self.assertIn("its share of food is full", d.skipped[0])
        kept = [d for d in by_key.values() if d.route == KEEP_CARRY]
        self.assertTrue(all(d.skipped == () for d in kept))


class VaultAdmission(unittest.TestCase):
    """The vault takes a surplus material only when a crafter can use it.

    Measured on the dev realm: both guild vaults sat at 98 of 98 with about
    three quarters of the slots holding materials, recipes and gems that no
    crafter in the guild could ever use, so the plan's first choice for the
    next surplus stack was always a full tab and its sale was held for good.
    """

    VAULT = {("Fam", itemplan.GUILD_TAB_MATERIALS): 5}

    def test_a_material_no_crafter_uses_goes_to_the_vendor_not_the_vault(self):
        # Flask of Mojo: a trade good no recipe in the tables eats and no
        # trade in guildshare.FEEDS names.
        mojo = stack(
            entry=8956,
            name="Flask of Mojo",
            item_class=7,
            subclass=11,
            sell=12,
            count=20,
        )
        d = one([mojo], [member(cls=PALADIN)], mojo, Context(guild_free=self.VAULT))
        self.assertEqual(d.route, SELL_VENDOR)
        self.assertNotIn(GUILD_BANK, d.options)

    def test_a_material_a_crafter_could_use_may_still_take_a_vault_slot(self):
        # Surplus Silk Cloth with only a guildmate tailor in reach: the gift
        # comes first, and the vault stays a choice behind it.
        cloth = stack(
            holder="Bo",
            entry=4306,
            name="Silk Cloth",
            item_class=7,
            subclass=5,
            sell=60,
            count=20,
        )
        ctx = Context(guild_free=self.VAULT, guild_crafters=(("Cy", "tailoring", 150),))
        d = one([cloth], [member("Bo", cls=DRUID)], cloth, ctx)
        self.assertEqual((d.route, d.target), (GIVE, "Cy"))
        self.assertIn(GUILD_BANK, d.options)

    def test_a_trade_worked_in_the_family_keeps_the_vault_option(self):
        # A third stack of dye past a working tailor's need: the dye feeds a
        # recipe the tailor casts, so the vault is a sensible place for it.
        dye = [
            stack(
                entry=6260,
                name="Blue Dye",
                item_class=7,
                subclass=11,
                sell=12,
                count=20,
            )
            for _ in range(3)
        ]
        tailor = member(skills=[(TAILORING, 145, 225)])
        by_key, _ = decide(dye, [tailor], Context(guild_free=self.VAULT))
        self.assertIn(GUILD_BANK, {d.route for d in by_key.values()})

    def test_a_gem_nobody_cuts_does_not_take_a_vault_slot(self):
        gem = stack(
            entry=1705,
            name="Lesser Moonstone",
            item_class=itemplan.C_GEM,
            subclass=7,
            quality=2,
            sell=600,
            count=1,
        )
        d = one([gem], [member(cls=PALADIN)], gem, Context(guild_free=self.VAULT))
        self.assertNotIn(GUILD_BANK, d.options)


class Capacity(unittest.TestCase):
    def test_full_bag_evicts_lowest_value_per_slot_first(self):
        thread = stack(
            entry=2321, name="Fine Thread", item_class=7, subclass=5, sell=25, count=20
        )
        dye = stack(
            entry=6260, name="Blue Dye", item_class=7, subclass=11, sell=12, count=10
        )
        bolt = stack(
            entry=4305,
            name="Bolt of Silk Cloth",
            item_class=7,
            subclass=5,
            sell=500,
            count=5,
        )
        silk = stack(
            entry=4306, name="Silk Cloth", item_class=7, subclass=5, sell=60, count=8
        )
        # 13 slots, 4 held: 9 free is under the trigger, so the carry budget is 1.
        tailor = member(skills=[(TAILORING, 145, 225)], carried_slots=13)
        by_key, _ = decide([thread, dye, bolt, silk], [tailor])
        self.assertEqual(by_key[bolt.key].route, KEEP_CARRY)
        self.assertEqual(by_key[thread.key].route, BANK_PERSONAL)
        self.assertEqual(by_key[dye.key].route, BANK_PERSONAL)
        self.assertEqual(by_key[silk.key].route, BANK_PERSONAL)

    def test_no_eviction_above_the_trigger(self):
        thread = stack(entry=2321, item_class=7, subclass=5, sell=25, count=20)
        dye = stack(entry=6260, item_class=7, subclass=11, sell=12, count=10)
        tailor = member(skills=[(TAILORING, 145, 225)], carried_slots=20)
        by_key, _ = decide([thread, dye], [tailor])
        self.assertEqual(by_key[thread.key].route, KEEP_CARRY)
        self.assertEqual(by_key[dye.key].route, KEEP_CARRY)

    def test_second_tab_costs_what_the_guild_bank_says(self):
        cost, per_slot = itemplan.tab_slot_cost(1)
        self.assertEqual(cost, 2_500_000)
        self.assertEqual(per_slot, cost // 98)


class Gear(unittest.TestCase):
    def test_gear_with_unread_fire_resistance_is_kept(self):
        unknown = stack(
            entry=76,
            item_class=4,
            quality=1,
            sell=100,
            bind=0,
            fire_res=None,
        )
        plan = itemplan.plan([unknown], [member()], Context(fire_gear=None))
        decision = plan.decisions[0]
        self.assertEqual(decision.route, KEEP_CARRY)
        self.assertIn("fire resistance was not read", decision.reason)

    def test_soulbound_upgrade_for_the_holder_is_kept_not_sold(self):
        robe = stack(
            entry=77,
            name="Robe",
            item_class=4,
            subclass=1,
            quality=3,
            sell=11000,
            bind=1,
            req_level=48,
            item_level=54,
        )
        d = one([robe], [member()], robe)
        self.assertIn(d.route, (KEEP_CARRY, BANK_PERSONAL))
        self.assertNotIn(d.route, itemplan.IRREVERSIBLE)

    def test_soulbound_piece_is_never_given_to_a_sibling(self):
        plate = stack(
            holder="Bo",
            entry=78,
            item_class=4,
            subclass=4,
            quality=3,
            sell=9000,
            bind=1,
            req_level=52,
            item_level=56,
        )
        pal = member("Pal", cls=PALADIN, level=54)
        bo = member("Bo", cls=MAGE)
        d = one([plate], [bo, pal], plate)
        self.assertNotEqual(d.route, GIVE)

    def test_bind_on_equip_upgrade_goes_to_the_sibling(self):
        plate = stack(
            holder="Bo",
            entry=79,
            item_class=4,
            subclass=4,
            quality=3,
            sell=9000,
            bind=2,
            req_level=50,
            item_level=55,
        )
        pal = member("Pal", cls=PALADIN, level=54)
        bo = member("Bo", cls=MAGE)
        d = one([plate], [bo, pal], plate)
        self.assertEqual((d.route, d.target), (GIVE, "Pal"))

    def test_outgrown_green_is_banked_never_vendored(self):
        ring = stack(
            entry=80,
            item_class=4,
            subclass=0,
            quality=2,
            sell=900,
            bind=2,
            req_level=20,
            item_level=25,
        )
        d = one([ring], [member()], ring)
        # The guild loot policy: a green is banked or listed, never vendored.
        self.assertNotEqual(d.route, SELL_VENDOR)
        self.assertIn(d.route, (GUILD_BANK, BANK_PERSONAL, AUCTION))

    def test_epic_is_never_sold(self):
        epic = stack(
            entry=81,
            item_class=4,
            subclass=0,
            quality=4,
            sell=90000,
            bind=2,
            req_level=10,
            item_level=60,
        )
        d = one([epic], [member()], epic)
        self.assertNotIn(d.route, itemplan.IRREVERSIBLE)

    def test_a_blue_is_never_vendored(self):
        blue = stack(
            entry=82,
            item_class=4,
            subclass=0,
            quality=3,
            sell=6000,
            bind=1,
            req_level=20,
            item_level=25,
        )
        d = one([blue], [member()], blue)
        self.assertNotEqual(d.route, SELL_VENDOR)
        self.assertEqual(d.route, BANK_PERSONAL)


class Destroy(unittest.TestCase):
    def test_only_the_item_with_no_price_and_no_use_is_destroyed(self):
        junk = stack(entry=90, name="Used Scrap", item_class=15, sell=0)
        priced = stack(entry=91, name="Vendor Trinket", item_class=15, sell=40)
        blue = stack(
            entry=92,
            item_class=4,
            subclass=0,
            quality=3,
            sell=0,
            bind=1,
            req_level=5,
            item_level=9,
        )
        quest = stack(entry=93, item_class=12, sell=0, bind=4)
        tight = member(bank_slots=itemplan.BANK_RESERVE)  # no bank room at all
        by_key, _ = decide([junk, priced, blue, quest], [tight])
        destroyed = [d.name for d in by_key.values() if d.route == DESTROY]
        self.assertEqual(destroyed, ["Used Scrap"])

    def test_bank_is_preferred_to_destroy_when_it_has_room(self):
        junk = stack(entry=90, name="Used Scrap", item_class=15, sell=0)
        d = one([junk], [member()], junk)
        self.assertEqual(d.route, BANK_PERSONAL)


class Auction(unittest.TestCase):
    def test_vendor_is_the_floor_without_a_price(self):
        s = stack(entry=95, item_class=15, sell=1000, count=1)
        d = one([s], [member()], s)
        self.assertEqual(d.route, SELL_VENDOR)

    def test_a_price_over_the_margin_lists_it_and_holds_down_to_three(self):
        s = stack(entry=95, item_class=15, sell=1000, count=3)
        ctx = Context(market={95: (4400, 5)})
        self.assertEqual(one([s], [member()], s, ctx).route, AUCTION)
        weak = Context(market={95: (3400, 5)})
        self.assertEqual(one([s], [member()], s, weak).route, SELL_VENDOR)
        held = Context(market={95: (3400, 5)}, previous={("Ana", 95): AUCTION})
        self.assertEqual(one([s], [member()], s, held).route, AUCTION)


class Raid(unittest.TestCase):
    def test_raid_reagent_goes_to_the_raid_tab(self):
        dreamfoil = stack(
            entry=13463, name="Dreamfoil", item_class=7, subclass=9, sell=300, count=10
        )
        ctx = Context(guild_free={("Fam", itemplan.GUILD_TAB_RAID): 3})
        d = one([dreamfoil], [member()], dreamfoil, ctx)
        self.assertEqual((d.route, d.tab), (GUILD_BANK, itemplan.GUILD_TAB_RAID))

    def test_full_raid_tab_banks_rather_than_sells(self):
        dreamfoil = stack(
            entry=13463, name="Dreamfoil", item_class=7, subclass=9, sell=300, count=10
        )
        d = one([dreamfoil], [member()], dreamfoil)
        self.assertEqual(d.route, BANK_PERSONAL)


class Stability(unittest.TestCase):
    def rows(self):
        return [
            stack(
                entry=2321,
                name="Fine Thread",
                item_class=7,
                subclass=5,
                sell=25,
                count=20,
            ),
            stack(
                entry=6260,
                name="Blue Dye",
                item_class=7,
                subclass=11,
                sell=12,
                count=10,
            ),
            stack(
                entry=4305,
                name="Bolt of Silk Cloth",
                item_class=7,
                subclass=5,
                sell=500,
                count=5,
            ),
            stack(
                entry=80,
                item_class=4,
                subclass=0,
                quality=2,
                sell=900,
                bind=2,
                req_level=20,
                item_level=25,
            ),
            stack(entry=90, name="Used Scrap", item_class=15, sell=0),
        ]

    def test_same_input_same_plan(self):
        m = [member(skills=[(TAILORING, 145, 225)], carried_slots=13)]
        rows = self.rows()
        a = itemplan.plan(rows, m)
        b = itemplan.plan(list(reversed(rows)), m)
        self.assertEqual(a.decisions, b.decisions)

    def test_no_flip_flop_when_a_slot_frees_up(self):
        m = [member(skills=[(TAILORING, 145, 225)], carried_slots=13)]
        rows = self.rows()
        first = itemplan.plan(rows, m)
        ctx = Context(previous=first.routes())
        # The executor left one row behind and the bag gained a slot: free slots
        # cross the trigger, and no stack's route changes.
        roomy = [member(skills=[(TAILORING, 145, 225)], carried_slots=15)]
        second = itemplan.plan(rows, roomy, ctx)
        self.assertEqual(first.routes(), second.routes())

    def test_planned_sale_is_not_undone_by_a_discretionary_goal(self):
        food = stack(
            entry=1487,
            name="Conjured Pumpernickel",
            item_class=0,
            subclass=5,
            sell=50,
            count=18,
        )
        ctx = Context(previous={("Ana", 1487): SELL_VENDOR})
        self.assertEqual(one([food], [member()], food, ctx).route, SELL_VENDOR)
        self.assertEqual(one([food], [member()], food).route, KEEP_CARRY)

    def test_planned_sale_yields_to_a_real_need(self):
        thread = stack(entry=2321, item_class=7, subclass=5, sell=25, count=20)
        m = [member(skills=[(TAILORING, 145, 225)])]
        ctx = Context(previous={("Ana", 2321): SELL_VENDOR})
        self.assertEqual(one([thread], m, thread, ctx).route, KEEP_CARRY)


# Zork's blue stacks in the 2026-11-07 dump: (entry, name, class, subclass,
# loc, count, sell, bind, required level, item level). A level 54 druid.
ZORK_BLUES = [
    (3230, "Black Wolf Bracers", 4, 2, "bank", 1, 922, 1, 20, 26),
    (6319, "Girdle of the Blindwatcher", 4, 2, "bank", 1, 964, 1, 19, 26),
    (12979, "Firebane Cloak", 4, 1, "bank", 1, 617, 2, 16, 21),
    (6314, "Wolfmaster Cape", 4, 1, "bank", 1, 1217, 1, 20, 27),
    (6318, "Odo's Ley Staff", 2, 10, "bank", 1, 4803, 1, 21, 26),
    (14148, "Crystalline Cuffs", 4, 1, "bank", 1, 250, 1, 13, 18),
    (9389, "Revelosh's Spaulders", 4, 2, "bank_bag", 1, 5198, 1, 36, 41),
    (17740, "Soothsayer's Headdress", 4, 2, "carried_bag", 1, 11401, 1, 46, 52),
    (17737, "Cloud Stone", 4, 0, "carried_bag", 1, 10163, 1, 48, 53),
    (17740, "Soothsayer's Headdress", 4, 2, "carried_bag", 1, 11401, 1, 46, 52),
    (17707, "Gemshard Heart", 4, 0, "carried_bag", 1, 11631, 1, 48, 54),
    (10776, "Silky Spider Cape", 4, 1, "bank_bag", 1, 4800, 1, 35, 42),
    (9449, "Manual Crowd Pummeler", 2, 5, "bank_bag", 1, 9564, 1, 28, 34),
    (13045, "Viscous Hammer", 2, 5, "bank_bag", 1, 10809, 2, 30, 35),
    (9390, "Revelosh's Gloves", 4, 1, "bank_bag", 1, 2576, 1, 35, 40),
    (9398, "Worn Running Boots", 4, 2, "bank_bag", 1, 1493, 1, 35, 40),
    (17750, "Chloromesh Girdle", 4, 1, "carried_bag", 1, 6115, 1, 46, 51),
    (13093, "Blush Ember Ring", 4, 0, "carried_bag", 1, 3381, 2, 32, 37),
    (18082, "Zum'rah's Vexing Cane", 2, 10, "carried_bag", 1, 28161, 1, 42, 47),
    (13084, "Kaleidoscope Chain", 4, 0, "carried_bag", 1, 6614, 2, 30, 35),
    (9479, "Embrace of the Lycan", 4, 2, "carried_bag", 1, 10858, 1, 45, 50),
    (18083, "Jumanza Grips", 4, 1, "carried_bag", 1, 4522, 1, 42, 47),
    (11310, "Flameseer Mantle", 4, 1, "bank_bag", 1, 6598, 1, 40, 47),
    (9479, "Embrace of the Lycan", 4, 2, "bank_bag", 1, 10858, 1, 45, 50),
]


class ZorkBlues(unittest.TestCase):
    def setUp(self):
        self.rows = [
            Stack(
                "Zork",
                loc,
                e,
                n,
                c,
                sub,
                3,
                cnt,
                sell,
                bind,
                rl,
                il,
                1,
                i,
                soulbound=False,
            )
            for i, (e, n, c, sub, loc, cnt, sell, bind, rl, il) in enumerate(ZORK_BLUES)
        ]
        self.zork = Member("Zork", "Zug", 54, DRUID, ((LEATHERWORKING, 1, 75),), 64, 78)
        self.plan = itemplan.plan(
            self.rows, [self.zork], Context(fire_gear=frozenset())
        )
        self.by_name = {}
        for d in self.plan.decisions:
            self.by_name.setdefault(d.name, []).append(d)

    def test_nothing_is_destroyed(self):
        self.assertFalse([d for d in self.plan.decisions if d.route == DESTROY])

    def test_no_blue_is_vendored(self):
        self.assertFalse([d for d in self.plan.decisions if d.route == SELL_VENDOR])

    def test_the_levelled_leather_set_is_banked_not_sold(self):
        for name in ("Embrace of the Lycan", "Soothsayer's Headdress"):
            for d in self.by_name[name]:
                self.assertEqual(d.route, BANK_PERSONAL, name)

    def test_the_outgrown_staff_and_cloth_are_kept_not_vendored(self):
        # Level 42 staff and cloth the druid cannot wear at its level.
        for name in ("Zum'rah's Vexing Cane", "Chloromesh Girdle"):
            self.assertNotEqual(self.by_name[name][0].route, SELL_VENDOR)

    def test_the_spare_set_is_capped(self):
        banked = [
            d
            for d in self.plan.decisions
            if d.rule == "R4" and d.route == BANK_PERSONAL
        ]
        self.assertLessEqual(len(banked), itemplan.SPARE_SET_MAX)


class Shapes(unittest.TestCase):
    def test_every_decision_has_a_reason_goal_and_rule(self):
        rows = Stability().rows()
        plan = itemplan.plan(rows, [member(skills=[(TAILORING, 145, 225)])])
        self.assertEqual(len(plan.decisions), len(rows))
        for d in plan.decisions:
            self.assertTrue(d.reason and d.goal in itemplan.TIER and d.rule)
            self.assertIn(d.route, itemplan.ROUTES)

    def test_worn_bags_and_keys_stay(self):
        bag = stack(loc="equipped_or_other", item_class=1, entry=14046, item_level=52)
        d = one([bag], [member()], bag)
        self.assertEqual(d.route, KEEP_CARRY)

    def test_capacities_split_carried_and_bank_bags(self):
        worn = [
            stack(
                loc="equipped_or_other",
                item_class=1,
                entry=14046,
                item_level=52,
                container_slots=14,
            )
            for _ in range(4)
        ] + [
            stack(
                loc="equipped_or_other",
                item_class=1,
                entry=4499,
                item_level=35,
                container_slots=12,
            )
        ]
        carried, bank, empty, _ = itemplan.capacities(worn, 2)
        self.assertEqual((carried, bank, empty), (16 + 4 * 14, 28 + 12, 1))


class ClassNineTriage(unittest.TestCase):
    def test_own_trade_recipe_above_reach_stays_with_holder_never_sold(self):
        # Ugga has Alchemy 150 and holds a 250 Alchemy recipe (beyond 225 reach).
        rec = stack(
            holder="Ugga",
            entry=13492,
            name="Recipe: Greater Arcane Elixir",
            item_class=itemplan.C_RECIPE,
            subclass=6,
            quality=2,
            sell=5000,
            required_skill_rank=250,
            required_skill=171,
        )
        ugga = member("Ugga", skills=[(171, 150, 225)])
        ctx = itemplan.Context(
            market={13492: (50_000, 1)},
            guild_free={
                ("Fam", itemplan.GUILD_TAB_RAID): 10,
                ("Fam", itemplan.GUILD_TAB_MATERIALS): 10,
            },
        )
        d = one([rec], [ugga], rec, ctx)
        self.assertIn(d.route, (KEEP_CARRY, BANK_PERSONAL))

    def test_other_trade_recipe_goes_to_guild_crafter_or_auction_never_vendor(self):
        # Plans held by Uzza routed to Grug (guild blacksmith, even if skill < rank).
        plans = stack(
            holder="Uzza",
            entry=17059,
            name="Plans: Dark Iron Plate",
            item_class=itemplan.C_RECIPE,
            subclass=4,
            quality=3,
            sell=5000,
            required_skill_rank=300,
            required_skill=164,
        )
        uzza = member("Uzza", skills=[(197, 150, 225)])
        grug = member("Grug", skills=[(164, 200, 300)])
        d = one([plans], [uzza, grug], plans)
        self.assertEqual(d.route, GIVE)
        self.assertEqual(d.target, "Grug")

        # Design for Jewelcrafting (nobody works it): auction if priced, else bank, never vendor.
        design = stack(
            holder="Uzza",
            entry=20854,
            name="Design: Amulet of the Moon",
            item_class=itemplan.C_RECIPE,
            subclass=10,
            quality=2,
            sell=2000,
            required_skill_rank=200,
            required_skill=755,
        )
        d_no_ah = one([design], [uzza], design)
        self.assertNotEqual(d_no_ah.route, SELL_VENDOR)
        ctx_ah = itemplan.Context(market={20854: (40_000, 1)})
        d_ah = one([design], [uzza], design, ctx_ah)
        self.assertEqual(d_ah.route, AUCTION)

    def test_class_book_routes_to_matching_class_and_libram_to_raid_bank(self):
        # Druid bit = 1 << (11 - 1) = 1024
        book = stack(
            holder="Grug",
            entry=17682,
            name="Book: Gift of the Wild",
            item_class=itemplan.C_RECIPE,
            subclass=0,
            quality=2,
            sell=2500,
            req_level=50,
            required_skill_rank=0,
            required_skill=0,
            allowable_class=1024,
        )
        grug = member("Grug", cls=itemplan.WARRIOR, level=60)
        bork = member("Bork", cls=itemplan.DRUID, level=60)
        d_give = one([book], [grug, bork], book)
        self.assertEqual(d_give.route, GIVE)
        self.assertEqual(d_give.target, "Bork")

        book_held = stack(
            holder="Bork",
            entry=17682,
            name="Book: Gift of the Wild",
            item_class=itemplan.C_RECIPE,
            subclass=0,
            quality=2,
            sell=2500,
            req_level=50,
            required_skill_rank=0,
            required_skill=0,
            allowable_class=1024,
        )
        d_keep = one([book_held], [bork], book_held)
        self.assertEqual(d_keep.route, KEEP_CARRY)

        libram = stack(
            holder="Grug",
            entry=18334,
            name="Libram of Protection",
            item_class=itemplan.C_RECIPE,
            subclass=0,
            quality=3,
            sell=5000,
            required_skill_rank=0,
            required_skill=0,
        )
        ctx = itemplan.Context(guild_free={("Fam", itemplan.GUILD_TAB_RAID): 10})
        d_lib = one([libram], [grug], libram, ctx)
        self.assertEqual(d_lib.route, GUILD_BANK)

    def test_class_book_routes_to_guildmate_when_known_or_absent_in_family(self):
        # Druid bit = 1024; Glob is an outside guildmate Druid lvl 53.
        book = stack(
            holder="Grug",
            entry=17682,
            name="Book: Gift of the Wild",
            item_class=itemplan.C_RECIPE,
            subclass=0,
            quality=2,
            sell=2500,
            req_level=50,
            required_skill_rank=0,
            required_skill=0,
            allowable_class=1024,
            spell_id=21849,
        )
        grug = member("Grug", cls=itemplan.WARRIOR, level=60)
        bork = member("Bork", cls=itemplan.DRUID, level=60)
        # Holder/sibling already knows spell_id 21849 -> goes to outside guildmate Glob.
        ctx = itemplan.Context(
            guild_class_members=(("Glob", itemplan.DRUID, 53, False),),
            known_spells={
                "Bork": frozenset({21849}),
                "Glob": frozenset(),
            },
        )
        d_guild = one([book], [grug, bork], book, ctx)
        self.assertEqual(d_guild.route, GIVE)
        self.assertEqual(d_guild.target, "Glob")

        # Matching holder who already knows the book gives it to an unknown guildmate.
        held = stack(
            holder="Bork",
            entry=17682,
            name="Book: Gift of the Wild",
            item_class=itemplan.C_RECIPE,
            subclass=0,
            quality=2,
            sell=2500,
            req_level=50,
            required_skill_rank=0,
            required_skill=0,
            allowable_class=1024,
            spell_id=21849,
        )
        d_self_known = one([held], [bork], held, ctx)
        self.assertEqual(d_self_known.route, GIVE)
        self.assertEqual(d_self_known.target, "Glob")

        # When every matching family/guild member already knows it, sell/auction surplus.
        ctx_all = itemplan.Context(
            guild_class_members=(("Glob", itemplan.DRUID, 53, False),),
            known_spells={
                "Bork": frozenset({21849}),
                "Glob": frozenset({21849}),
            },
        )
        d_surplus = one([held], [bork], held, ctx_all)
        self.assertEqual(d_surplus.route, AUCTION)

    def test_unread_guild_roster_banks_class_book_instead_of_selling(self):
        held = stack(
            holder="Bork",
            entry=17682,
            name="Book: Gift of the Wild",
            item_class=itemplan.C_RECIPE,
            subclass=0,
            quality=2,
            sell=2500,
            req_level=50,
            required_skill_rank=0,
            required_skill=0,
            allowable_class=1024,
            spell_id=21849,
        )
        bork = member("Bork", cls=itemplan.DRUID, level=60)
        ctx_unread = itemplan.Context(
            guild_class_members=None,
            known_spells={"Bork": frozenset({21849})},
            market={17682: (40_000, 1)},
        )
        d = one([held], [bork], held, ctx_unread)
        self.assertEqual(d.route, BANK_PERSONAL)

    def test_already_known_trade_recipe_skips_holder_and_known_learners(self):
        recipe = stack(
            holder="Oz",
            entry=16245,
            name="Formula: Enchant Boots - Greater Agility",
            item_class=itemplan.C_RECIPE,
            subclass=8,
            quality=2,
            sell=500,
            required_skill_rank=295,
            required_skill=333,
            spell_id=20023,
        )
        ench = itemplan.guildshare.SKILL_LINES["enchanting"]
        oz = member("Oz", skills=((ench, 300, 300),))
        ugga = member("Ugga", skills=((ench, 300, 300),))
        ctx = itemplan.Context(
            known_spells={"Oz": frozenset({20023}), "Ugga": frozenset({20023})},
            guild_crafters=(("Gnar", "enchanting", 300),),
        )
        d = one([recipe], [oz, ugga], recipe, ctx)
        self.assertEqual(d.route, GIVE)
        self.assertEqual(d.target, "Gnar")


if __name__ == "__main__":
    unittest.main()
