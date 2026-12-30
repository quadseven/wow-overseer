"""Tests for unified dead auction house rule across auction, housedemand, itemplan, lootpolicy, bankforecast and bridge (#2605)."""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path
import types
import unittest

import auction
import bankforecast
import guildshare
import housedemand
import itemplan
import lootpolicy
import raidsupply

BRIDGE_PATH = Path(__file__).resolve().parent.parent / "bridge.py"
BRIDGE_SRC = BRIDGE_PATH.read_text(encoding="utf-8")


class SingleRuleInAuctionTests(unittest.TestCase):
    def test_one_constant_and_window_shared_with_housedemand(self):
        # Source: #2605 unified rule -- 30 finished lots in 30 days, 1 probe/day.
        self.assertEqual(30, auction.HOUSE_CLOSED_MIN_OUTCOMES)
        self.assertEqual(30, auction.HOUSE_CLOSED_WINDOW_DAYS)
        self.assertEqual(24 * 3600, auction.HOUSE_PROBE_INTERVAL_SECONDS)
        self.assertEqual(auction.HOUSE_CLOSED_MIN_OUTCOMES, housedemand.RECENT)

    def test_fewer_than_thirty_outcomes_stays_open(self):
        state = auction.house_state(["expired"] * 29)
        self.assertFalse(state.closed)
        self.assertTrue(auction.house_accepts_listings(state))
        self.assertFalse(auction.house_allows_probe(state))

    def test_thirty_expired_with_no_sale_closes_house_and_gates_daily_probe(self):
        state_no_probe = auction.house_state(
            ["expired"] * 30, last_probe_age_seconds=None
        )
        self.assertTrue(state_no_probe.closed)
        self.assertEqual(0, state_no_probe.sold)
        self.assertEqual(30, state_no_probe.total)
        self.assertFalse(auction.house_accepts_listings(state_no_probe))
        self.assertTrue(auction.house_allows_probe(state_no_probe))

        # Recent probe (< 24h) suppresses further probes.
        state_recent = auction.house_state(
            ["expired"] * 30, last_probe_age_seconds=24 * 3600 - 1
        )
        self.assertTrue(state_recent.closed)
        self.assertFalse(auction.house_allows_probe(state_recent))

        # Probe >= 24h ago allows one fresh daily probe.
        state_due = auction.house_state(
            ["expired"] * 30, last_probe_age_seconds=24 * 3600
        )
        self.assertTrue(state_due.closed)
        self.assertTrue(auction.house_allows_probe(state_due))

        # One sale inside the last 30 reopens the house.
        state_open = auction.house_state(["expired"] * 29 + ["sold"])
        self.assertFalse(state_open.closed)
        self.assertTrue(auction.house_accepts_listings(state_open))

    def test_pick_probe_sale_chooses_item_with_best_history(self):
        # Source: #2605 daily probe picks the single candidate with best market price.
        low = auction.Sale(
            candidate=auction.SaleCandidate(
                holder="Seller",
                item_guid=10,
                entry=1001,
                count=1,
                label="Cheap Pattern",
                sell_price=500,
                market_price=2000,
            ),
            bid=1800,
            buyout=2000,
            hours=12,
        )
        best = auction.Sale(
            candidate=auction.SaleCandidate(
                holder="Seller",
                item_guid=11,
                entry=1002,
                count=1,
                label="Valuable Formula",
                sell_price=6000,
                market_price=50000,
            ),
            bid=45000,
            buyout=50000,
            hours=12,
        )
        picked = auction.pick_probe_sale([low, best], market={1001: 2000, 1002: 50000})
        self.assertEqual((best,), picked)
        self.assertEqual((), auction.pick_probe_sale([], market={}))


class ItemplanDeadHouseTests(unittest.TestCase):
    def _member(self, name="Seller", skills=()):
        return itemplan.Member(
            name=name,
            family=name,
            level=60,
            class_id=1,
            carried_slots=64,
            bank_slots=96,
            skills=skills,
        )

    def _recipe(
        self,
        *,
        holder="Seller",
        entry=21547,
        name="Recipe: Greater Elixir",
        subclass=6,
        quality=2,
        sell=2500,
        req_skill=171,
        req_rank=250,
    ):
        return itemplan.Stack(
            holder=holder,
            loc=itemplan.BACKPACK,
            entry=entry,
            name=name,
            item_class=itemplan.C_RECIPE,
            subclass=subclass,
            quality=quality,
            count=1,
            sell=sell,
            bind=0,
            soulbound=False,
            required_skill=req_skill,
            required_skill_rank=req_rank,
            guid=900 + entry,
        )

    def test_uncommon_unreachable_recipe_goes_to_vendor_without_failed_listings(self):
        # Source: #2605 -- closed house vendors unreachable recipes with 0 failed listings.
        stack = self._recipe(quality=2, sell=2500)
        p_open = itemplan.plan(
            [stack],
            [self._member()],
            itemplan.Context(
                guild_crafters=(), market={21547: (50000, 1)}, house_closed=False
            ),
        )
        self.assertEqual(itemplan.AUCTION, p_open.decisions[0].route)

        p_closed = itemplan.plan(
            [stack],
            [self._member()],
            itemplan.Context(
                guild_crafters=(), market={21547: (50000, 1)}, house_closed=True
            ),
        )
        self.assertEqual(itemplan.SELL_VENDOR, p_closed.decisions[0].route)

    def test_recipe_a_guild_crafter_can_learn_still_gives_first(self):
        stack = self._recipe(quality=2, sell=2500)
        p_closed = itemplan.plan(
            [stack],
            [self._member()],
            itemplan.Context(
                guild_crafters=(("Alchemist", "alchemy", 300),),
                known_spells={"Alchemist": frozenset()},
                market={21547: (50000, 1)},
                house_closed=True,
            ),
        )
        self.assertEqual(itemplan.GIVE, p_closed.decisions[0].route)
        self.assertEqual("Alchemist", p_closed.decisions[0].target)

    def test_protected_items_never_vendor_when_house_closed(self):
        # Source: #2605 -- never sell rare+, unpriced, Darkmoon cards, librams, or raid recipes.
        rare_recipe = self._recipe(
            entry=21548, name="Schematic: Rare Scope", quality=3, sell=5000
        )
        unpriced = self._recipe(entry=21549, name="Recipe: No Price", quality=2, sell=0)
        libram = self._recipe(
            entry=18334,
            name="Libram of Protection",
            subclass=0,
            quality=2,
            sell=500,
            req_skill=0,
            req_rank=0,
        )
        darkmoon = itemplan.Stack(
            holder="Seller",
            loc=itemplan.BACKPACK,
            entry=19260,
            name="Three of Warlords",
            item_class=itemplan.C_QUEST,
            subclass=0,
            quality=3,
            count=1,
            sell=12500,
            bind=0,
            soulbound=False,
            guid=19260,
        )
        raid_entry = next(iter(sorted(raidsupply.DROP_RECIPES)))
        raid_recipe = self._recipe(
            entry=raid_entry, name="Recipe: Raid Drop", quality=2, sell=5000
        )
        p_closed = itemplan.plan(
            [rare_recipe, unpriced, libram, darkmoon, raid_recipe],
            [self._member()],
            itemplan.Context(
                guild_crafters=(),
                market={
                    21548: (90000, 1),
                    21549: (50000, 1),
                    19260: (80000, 1),
                    raid_entry: (90000, 1),
                },
                house_closed=True,
            ),
        )
        by_entry = {d.entry: d for d in p_closed.decisions}
        for entry in (21548, 21549, 18334, 19260, raid_entry):
            self.assertNotEqual(itemplan.SELL_VENDOR, by_entry[entry].route)
            self.assertNotEqual(itemplan.AUCTION, by_entry[entry].route)

    def test_bag_replay_of_full_crafter_and_enchanter_bags(self):
        # Source: #2605 bag replay -- 14 LW patterns on Leatherworker and 5 formulas + 1 pattern on Enchanter.
        lw_entries = (
            (8385, 1, 875, 205),
            (15732, 2, 3500, 270),
            (15774, 2, 10000, 300),
            (15731, 2, 3500, 270),
            (15737, 2, 4000, 275),
            (15765, 2, 7500, 300),
            (8387, 2, 1000, 220),
            (15749, 2, 5000, 285),
            (15748, 2, 5000, 285),
            (15745, 2, 5000, 280),
            (15746, 2, 5000, 280),
            (5974, 2, 350, 185),
            (15775, 2, 10000, 300),
            (7450, 2, 500, 175),
        )
        ench_entries = (
            (16251, 8, 2, 7500, 333, 300),
            (16245, 8, 2, 6000, 333, 295),
            (16250, 8, 2, 7500, 333, 300),
            (16244, 8, 2, 6000, 333, 295),
            (16218, 8, 2, 3500, 333, 270),
            (14466, 2, 2, 3000, 197, 255),
        )
        lw_stacks = [
            self._recipe(
                holder="CrafterA",
                entry=e,
                name="Pattern %d" % e,
                subclass=1,
                quality=q,
                sell=sell,
                req_skill=165,
                req_rank=rr,
            )
            for e, q, sell, rr in lw_entries
        ]
        ench_stacks = [
            self._recipe(
                holder="EnchanterB",
                entry=e,
                name="Formula %d" % e,
                subclass=sub,
                quality=q,
                sell=sell,
                req_skill=rs,
                req_rank=rr,
            )
            for e, sub, q, sell, rs, rr in ench_entries
        ]
        p_lw = itemplan.plan(
            lw_stacks,
            [self._member("CrafterA")],
            itemplan.Context(guild_crafters=(), house_closed=True),
        )
        p_ench = itemplan.plan(
            ench_stacks,
            [self._member("EnchanterB", skills=((333, 21, 75),))],
            itemplan.Context(guild_crafters=(), house_closed=True),
        )
        self.assertEqual(
            14, sum(1 for d in p_lw.decisions if d.route == itemplan.SELL_VENDOR)
        )
        self.assertEqual(
            6, sum(1 for d in p_ench.decisions if d.route == itemplan.SELL_VENDOR)
        )


class LootpolicyDeadHouseTests(unittest.TestCase):
    def _recipe_row(
        self,
        *,
        entry=15749,
        name="Pattern: Volcanic Breastplate",
        quality=2,
        sell=5000,
        req_skill=165,
    ):
        return {
            "item_guid": 5000 + entry,
            "entry": entry,
            "name": name,
            "item_class": 9,
            "subclass": 1,
            "quality": quality,
            "sell_price": sell,
            "bonding": 0,
            "instance_flags": 0,
            "required_skill": req_skill,
            "spell_id": 19000,
        }

    def test_recipe_vendors_without_failed_listings_when_house_closed_and_unlearnable(
        self,
    ):
        row = self._recipe_row()
        v_open = lootpolicy.decide(
            row,
            frozenset({1, 8}),
            failed_listings=lambda _r: 0,
            house_closed=False,
            recipe_learnable=lambda _r: False,
        )
        self.assertEqual(lootpolicy.BANK_OR_AUCTION, v_open.route)

        # Closed house + guildmate can learn now -> NOT sold (shelved/kept).
        v_learnable = lootpolicy.decide(
            row,
            frozenset({1, 8}),
            failed_listings=lambda _r: 0,
            house_closed=True,
            recipe_learnable=lambda _r: True,
        )
        self.assertEqual(lootpolicy.BANK_OR_AUCTION, v_learnable.route)

        # Closed house + unread guildmate check -> fail closed (NOT sold).
        v_unread = lootpolicy.decide(
            row,
            frozenset({1, 8}),
            failed_listings=lambda _r: 0,
            house_closed=True,
            recipe_learnable=lambda _r: None,
        )
        self.assertEqual(lootpolicy.BANK_OR_AUCTION, v_unread.route)

        # Closed house + no guildmate can learn -> VENDOR with 0 failed listings.
        v_closed = lootpolicy.decide(
            row,
            frozenset({1, 8}),
            failed_listings=lambda _r: 0,
            house_closed=True,
            recipe_learnable=lambda _r: False,
        )
        self.assertEqual(lootpolicy.VENDOR, v_closed.route)

    def test_uncommon_green_uses_shared_bankforecast_predicate(self):
        # Source: #2605 + #2261 -- reuse bankforecast.is_uncommon_surplus_gear_row.
        green = {
            "item_guid": 7001,
            "entry": 10172,
            "name": "Mystical Mantle",
            "item_class": 4,
            "subclass": 1,
            "inventory_type": 3,
            "required_level": 50,
            "allowable_class": -1,
            "quality": 2,
            "sell_price": 9603,
            "bonding": 2,
            "instance_flags": 0,
            "fire_res": 0,
            "start_quest": 0,
            "required_reputation": 0,
            "random_property_id": 0,
            "disenchant_id": 1,
            "disenchant_skill": 200,
        }
        v = lootpolicy.decide(
            green,
            frozenset({1, 8}),
            upgrade=lambda _r: (),
            auction_value=lambda _r: 38412,
            enchanters=lambda: {"Enchanter": 21},
            surplus_green_gear=lambda r: bankforecast.is_uncommon_surplus_gear_row(
                r, book=None
            ),
            house_closed=True,
        )
        self.assertEqual(lootpolicy.VENDOR, v.route)

    def test_rare_class_book_libram_and_raid_recipe_never_vendor_when_closed(self):
        rare = self._recipe_row(
            entry=14497, name="Pattern: Mooncloth Leggings", quality=3
        )
        libram = self._recipe_row(
            entry=18334, name="Libram of Protection", quality=2, sell=500, req_skill=0
        )
        book = self._recipe_row(
            entry=18360, name="Harnessing Shadows", quality=2, sell=500, req_skill=0
        )
        book["allowable_class"] = 256
        raid_entry = next(iter(sorted(raidsupply.DROP_RECIPES)))
        raid = self._recipe_row(entry=raid_entry, name="Recipe: Raid Drop", quality=2)
        for row in (rare, libram, book, raid):
            verdict = lootpolicy.decide(
                row,
                frozenset({1, 8}),
                failed_listings=lambda _r: 0,
                house_closed=True,
                recipe_learnable=lambda _r: False,
            )
            self.assertNotEqual(lootpolicy.VENDOR, verdict.route)


class BankforecastDeadHouseTests(unittest.TestCase):
    def test_dead_house_routes_uncommon_surplus_to_vendor_and_keeps_protected(self):
        stack_u = bankforecast.Stack(guid=1, entry=3001, count=1, tab=0)
        item_u = bankforecast.Item(
            entry=3001, name="Uncommon Recipe", item_class=9, quality=2, sell_price=2500
        )
        stack_r = bankforecast.Stack(guid=2, entry=3002, count=1, tab=0)
        item_r = bankforecast.Item(
            entry=3002, name="Rare Recipe", item_class=9, quality=3, sell_price=5000
        )
        stack_dm = bankforecast.Stack(guid=3, entry=19260, count=1, tab=0)
        item_dm = bankforecast.Item(
            entry=19260,
            name="Three of Warlords",
            item_class=12,
            quality=2,
            sell_price=12500,
        )

        # Open house: high market price routes uncommon to SELL.
        d_u_open = bankforecast._sell_or_vendor(
            stack_u,
            item_u,
            50000,
            "history",
            bankforecast.SURPLUS,
            "surplus",
            house_closed=False,
        )
        self.assertEqual(bankforecast.SELL, d_u_open.action)

        # Closed house: uncommon -> VENDOR, rare and Darkmoon -> KEEP (never VENDOR).
        d_u_closed = bankforecast._sell_or_vendor(
            stack_u,
            item_u,
            50000,
            "history",
            bankforecast.SURPLUS,
            "surplus",
            house_closed=True,
        )
        d_r_closed = bankforecast._sell_or_vendor(
            stack_r,
            item_r,
            90000,
            "history",
            bankforecast.SURPLUS,
            "surplus",
            house_closed=True,
        )
        d_dm_closed = bankforecast._sell_or_vendor(
            stack_dm,
            item_dm,
            90000,
            "history",
            bankforecast.SURPLUS,
            "surplus",
            house_closed=True,
        )
        self.assertEqual(bankforecast.VENDOR, d_u_closed.action)
        self.assertEqual(bankforecast.KEEP, d_r_closed.action)
        self.assertEqual(bankforecast.KEEP, d_dm_closed.action)


class BridgeDeadHouseProbeTests(unittest.TestCase):
    def test_closed_house_walks_nobody_and_allows_only_one_probe_at_counter(self):
        tree = ast.parse(BRIDGE_SRC)
        want = {"_itemplan_auction_walk", "_auction_sell_house"}
        nodes = [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.AsyncFunctionDef) and n.name in want
        ]
        walked = []
        inserted = []

        async def _to_thread(fn, *a, **k):
            return fn(*a, **k)

        closed_probe = auction.HouseState(
            closed=True, sold=0, total=30, probe_allowed=True
        )
        closed_done = auction.HouseState(
            closed=True, sold=0, total=30, probe_allowed=False
        )

        ns = {
            "asyncio": types.SimpleNamespace(to_thread=_to_thread),
            "auction": auction,
            "log": types.SimpleNamespace(info=lambda *a, **k: None),
            "_family_label": lambda _c: "",
            "_fetch_auction_listings": lambda entries, house: [
                auction.Listing(
                    auction_id=1, entry=1001, count=1, buyout=2000, house=house
                ),
                auction.Listing(
                    auction_id=2, entry=1002, count=1, buyout=50000, house=house
                ),
            ],
            "_insert_auction": lambda holder, cmd: inserted.append((holder, cmd)) or 1,
            "_house_state_for_family": lambda _names: closed_probe,
        }
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "bridge.py", "exec"), ns)

        me = types.SimpleNamespace(
            _auction_list_walk=lambda *a, **k: asyncio.sleep(
                0, result=walked.append(a)
            ),
            _house_state=lambda _house: asyncio.sleep(0, result=closed_probe),
        )
        candidates = [
            {
                "holder": "Seller",
                "item_guid": 1,
                "entry": 1001,
                "count": 1,
                "label": "A",
                "quality": 2,
                "sell_price": 400,
            },
            {
                "holder": "Seller",
                "item_guid": 2,
                "entry": 1002,
                "count": 1,
                "label": "B",
                "quality": 2,
                "sell_price": 5000,
            },
        ]

        # Closed house walks NOBODY even when daily probe is due.
        asyncio.run(
            ns["_itemplan_auction_walk"](me, candidates, {}, ["Seller"], "Seller", None)
        )
        self.assertEqual([], walked)

        # At counter, posts exactly ONE probe (the best-history item).
        queued = asyncio.run(ns["_auction_sell_house"](me, 7, candidates, set(), None))
        self.assertEqual(1, queued)
        self.assertEqual(1, len(inserted))
        self.assertIn("guid:2", inserted[0][1])

        # Once daily probe is already spent, queues 0.
        inserted.clear()
        me._house_state = lambda _house: asyncio.sleep(0, result=closed_done)
        queued_after = asyncio.run(
            ns["_auction_sell_house"](me, 7, candidates, set(), None)
        )
        self.assertEqual(0, queued_after)
        self.assertEqual([], inserted)

    def test_fetch_house_outcomes_falls_back_to_all_houses_when_faction_empty(self):
        # Source: #2605 single-pool house-7 fallback when faction house has 0 rows.
        tree = ast.parse(BRIDGE_SRC)
        node = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef) and n.name == "_fetch_house_outcomes"
        )
        executed = []

        class _Cur:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params):
                executed.append((sql, params))

            def fetchall(self):
                if len(executed) == 1:
                    return []
                return [{"outcome": "expired"}] * 30

        class _Conn:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def cursor(self):
                return _Cur()

        ns = {
            "auction": auction,
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=RuntimeError)
            ),
            "_connect": _Conn,
        }
        exec(compile(ast.Module(body=[node], type_ignores=[]), "bridge.py", "exec"), ns)
        outcomes = ns["_fetch_house_outcomes"](2, 30, 30)
        self.assertEqual(30, len(outcomes))
        self.assertEqual(2, len(executed))
        self.assertIn("WHERE house = %s", executed[0][0])
        self.assertIn("INTERVAL %s DAY", executed[1][0])

    def test_is_recipe_learnable_uses_itemplan_next_skill_range(self):
        # Source: #2605 live shape -- real guildshare.Member (skills keyed by int
        # skill_id); trade at 1 & recipe at 285 -> vendor; trade at 285 or in next
        # range -> keep; skills unread -> keep; DB error in _members_knowing_spell -> keep.
        tree = ast.parse(BRIDGE_SRC)
        nodes = [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef)
            and n.name in {"_is_recipe_learnable", "_members_knowing_spell"}
        ]
        roster_state = {"roster": None}
        ns = {
            "lootpolicy": lootpolicy,
            "itemplan": itemplan,
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=RuntimeError)
            ),
            "log": types.SimpleNamespace(exception=lambda *a, **k: None),
            "_connect": lambda: (_ for _ in ()).throw(OSError("db down")),
            "_guild_recipe_trades": lambda _h: roster_state["roster"],
        }
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "bridge.py", "exec"), ns)
        # Prove _members_knowing_spell catches _connect() OSError and returns None.
        self.assertIsNone(ns["_members_knowing_spell"](["Master"], 19091))

        ns["_members_knowing_spell"] = lambda names, _sid: set()
        fn = ns["_is_recipe_learnable"]
        row_285 = {
            "item_guid": 1,
            "entry": 15749,
            "name": "Pattern: Volcanic Breastplate",
            "item_class": 9,
            "subclass": 1,
            "quality": 2,
            "sell_price": 5000,
            "bonding": 0,
            "instance_flags": 0,
            "required_skill": 165,
            "required_skill_rank": 285,
            "spell_id": 19091,
        }

        # Skills unread -> None -> lootpolicy keeps (BANK_OR_AUCTION, never VENDOR).
        roster_state["roster"] = None
        self.assertIsNone(fn("Crafter", row_285))
        self.assertEqual(
            lootpolicy.BANK_OR_AUCTION,
            lootpolicy.decide(
                row_285,
                frozenset({1, 8}),
                failed_listings=lambda _r: 0,
                house_closed=True,
                recipe_learnable=lambda r: fn("Crafter", r),
            ).route,
        )

        # Trade at skill 1, recipe needs 285 (beyond next range 150) -> False -> VENDOR.
        roster_state["roster"] = [guildshare.Member(name="Novice", skills={165: 1})]
        self.assertFalse(fn("Crafter", row_285))
        self.assertEqual(
            lootpolicy.VENDOR,
            lootpolicy.decide(
                row_285,
                frozenset({1, 8}),
                failed_listings=lambda _r: 0,
                house_closed=True,
                recipe_learnable=lambda r: fn("Crafter", r),
            ).route,
        )

        # Trade at 285 (can learn now) -> True -> keep.
        roster_state["roster"] = [guildshare.Member(name="Master", skills={165: 285})]
        self.assertTrue(fn("Crafter", row_285))
        self.assertEqual(
            lootpolicy.BANK_OR_AUCTION,
            lootpolicy.decide(
                row_285,
                frozenset({1, 8}),
                failed_listings=lambda _r: 0,
                house_closed=True,
                recipe_learnable=lambda r: fn("Crafter", r),
            ).route,
        )

        # Trade in next range (225 -> range_top 225 + 75 = 300 >= 285) -> True -> keep.
        roster_state["roster"] = [guildshare.Member(name="Artisan", skills={165: 225})]
        self.assertTrue(fn("Crafter", row_285))
        self.assertEqual(
            lootpolicy.BANK_OR_AUCTION,
            lootpolicy.decide(
                row_285,
                frozenset({1, 8}),
                failed_listings=lambda _r: 0,
                house_closed=True,
                recipe_learnable=lambda r: fn("Crafter", r),
            ).route,
        )


if __name__ == "__main__":
    unittest.main()
