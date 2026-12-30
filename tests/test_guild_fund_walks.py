"""Master walks to vault and mailbox when guild fund gold waits (#2622 Slice 2).

Acceptance criteria covered:
- `townslot.GUILD_FUND_CLAIMANT` ("guild fund") sits on its own low rung:
  - yields to any higher-rung waiter on a free column even if it waited longer,
  - never runs while a campaign or raid owns the traveller (not in STOP_CLAIMANTS),
  - yields to urgent higher-rung passes,
  - takes a free column when idle and no campaign or higher-rung pass wants it.
- `_guild_fund_once` walks the master to the nearest own-side mailbox when
  carried fund gold waits to be posted, and to the nearest own-side vault when
  a withdrawal waits, only while not mid-run and never into an enemy town.
"""

from __future__ import annotations

import ast
import asyncio
import itertools
from pathlib import Path
import unittest
from unittest import mock

import guildbank
import guildfund
import townslot
import travel

G = guildfund.COPPER_PER_GOLD
REPO = Path(__file__).resolve().parent.parent


def _function_source(path: Path, name: str) -> str:
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name
        ):
            return ast.get_source_segment(text, node) or ""
    raise AssertionError(f"function {name} not found in {path}")


class TestTownSlotGuildFundLowRung(unittest.TestCase):
    def test_claimant_constants_and_not_a_campaign_stop(self):
        self.assertEqual("guild fund", townslot.GUILD_FUND_CLAIMANT)
        self.assertIn(townslot.GUILD_FUND_CLAIMANT, townslot.LOW_RUNG_CLAIMANTS)
        self.assertNotIn(townslot.GUILD_FUND_CLAIMANT, townslot.STOP_CLAIMANTS)
        self.assertIn(townslot.GUILD_FUND_CLAIMANT, townslot.YIELDS_TO_BAG_ROOM)

    def test_campaign_or_raid_always_blocks_guild_fund_even_nearby(self):
        slot = townslot.Slot()
        slot.yield_to_campaign("raid:ubrs on Grug")
        decision = slot.want(
            claimant=townslot.GUILD_FUND_CLAIMANT,
            character="Grug",
            aim="at:0:-8902.2,621.3,100.9",
            leader="Grug",
            column="",
            retaskable=(),
            now=100.0,
            distance=15.0,
        )
        self.assertEqual(townslot.SLOT_WAIT, decision.verdict)

    def test_higher_rung_waiter_beats_older_guild_fund_waiter(self):
        slot = townslot.Slot()
        # Holder occupies column at t=0.
        slot.want(
            claimant="economy",
            character="Grug",
            aim="vendor",
            leader="Grug",
            column="",
            retaskable=(),
            now=0.0,
        )
        # Guild fund starts waiting at t=10; mail starts waiting later at t=50.
        slot.want(
            claimant=townslot.GUILD_FUND_CLAIMANT,
            character="Grug",
            aim="at:0:-8815.2,652.9,94.9",
            leader="Grug",
            column="vendor",
            retaskable=(),
            now=10.0,
        )
        slot.want(
            claimant="mail",
            character="Grug",
            aim="at:0:-8815.2,652.9,94.9",
            leader="Grug",
            column="vendor",
            retaskable=(),
            now=50.0,
        )
        # Column clears at t=60: guild fund must yield to mail even though it waited longer.
        fund_decision = slot.want(
            claimant=townslot.GUILD_FUND_CLAIMANT,
            character="Grug",
            aim="at:0:-8815.2,652.9,94.9",
            leader="Grug",
            column="",
            retaskable=(),
            now=60.0,
        )
        self.assertEqual(townslot.SLOT_WAIT, fund_decision.verdict)
        mail_decision = slot.want(
            claimant="mail",
            character="Grug",
            aim="at:0:-8815.2,652.9,94.9",
            leader="Grug",
            column="",
            retaskable=(),
            now=61.0,
        )
        self.assertEqual(townslot.SLOT_TAKE, mail_decision.verdict)

    def test_guild_fund_takes_free_column_when_idle(self):
        slot = townslot.Slot()
        decision = slot.want(
            claimant=townslot.GUILD_FUND_CLAIMANT,
            character="Zug",
            aim="at:1:1600.0,-4400.0,10.0",
            leader="Zug",
            column="",
            retaskable=(),
            now=100.0,
        )
        self.assertEqual(townslot.SLOT_TAKE, decision.verdict)

    def test_urgent_named_pass_preempts_guild_fund(self):
        holder = townslot.Holder(
            claimant=townslot.GUILD_FUND_CLAIMANT,
            aim="at:0:-8902.2,621.3,100.9",
            character="Grug",
            since=10.0,
        )
        self.assertTrue(townslot.urgency_cuts("mail", holder, reserved=False))
        other = townslot.Holder(
            claimant="mail",
            aim="at:0:-8815.2,652.9,94.9",
            character="Grug",
            since=10.0,
        )
        self.assertFalse(
            townslot.urgency_cuts(townslot.GUILD_FUND_CLAIMANT, other, reserved=False)
        )

    def test_low_rung_promotes_after_six_hours_against_ordinary_passes_only(self):
        self.assertEqual(6 * 3600.0, townslot.LOW_RUNG_PROMOTE_SECONDS)
        slot = townslot.Slot()
        # Economy holds column at t=0.
        slot.want(
            claimant="economy",
            character="Grug",
            aim="vendor",
            leader="Grug",
            column="",
            retaskable=(),
            now=0.0,
        )
        # Guild fund starts waiting at t=10.
        slot.want(
            claimant=townslot.GUILD_FUND_CLAIMANT,
            character="Grug",
            aim="at:0:-8815.2,652.9,94.9",
            leader="Grug",
            column="vendor",
            retaskable=(),
            now=10.0,
        )
        # Six hours later (t=21610), mail starts waiting at t=21600.
        t_promote = 10.0 + townslot.LOW_RUNG_PROMOTE_SECONDS
        slot.want(
            claimant="mail",
            character="Grug",
            aim="at:0:-8815.2,652.9,94.9",
            leader="Grug",
            column="vendor",
            retaskable=(),
            now=t_promote - 10.0,
        )
        # Column clears at t_promote: promoted guild fund beats newer ordinary mail.
        fund_decision = slot.want(
            claimant=townslot.GUILD_FUND_CLAIMANT,
            character="Grug",
            aim="at:0:-8815.2,652.9,94.9",
            leader="Grug",
            column="",
            retaskable=(),
            now=t_promote,
        )
        self.assertEqual(townslot.SLOT_TAKE, fund_decision.verdict)

    def test_promoted_low_rung_still_yields_to_campaign_and_urgent_bag_room(self):
        slot = townslot.Slot()
        slot.want(
            claimant="mail",
            character="Grug",
            aim="at:0:-8815.2,652.9,94.9",
            leader="Grug",
            column="",
            retaskable=(),
            now=0.0,
        )
        slot.want(
            claimant=townslot.GUILD_FUND_CLAIMANT,
            character="Grug",
            aim="at:0:-8902.2,621.3,100.9",
            leader="Grug",
            column="at:0:-8815.2,652.9,94.9",
            retaskable=(),
            now=10.0,
        )
        t_promote = 10.0 + townslot.LOW_RUNG_PROMOTE_SECONDS
        # Even after 6h, a campaign or raid still blocks guild fund.
        slot.yield_to_campaign("raid:ubrs on Grug")
        camp_decision = slot.want(
            claimant=townslot.GUILD_FUND_CLAIMANT,
            character="Grug",
            aim="at:0:-8902.2,621.3,100.9",
            leader="Grug",
            column="",
            retaskable=(),
            now=t_promote + 100.0,
            distance=15.0,
        )
        self.assertEqual(townslot.SLOT_WAIT, camp_decision.verdict)
        # An urgent bag-room pass still cuts a holding guild fund walk.
        holder = townslot.Holder(
            claimant=townslot.GUILD_FUND_CLAIMANT,
            aim="at:0:-8902.2,621.3,100.9",
            character="Grug",
            since=t_promote,
        )
        self.assertTrue(townslot.urgency_cuts("economy", holder, reserved=False))

    def test_no_standstill_exactly_one_takes_free_column_across_waits_and_served(self):
        # Lead test requirement: for every pair (guild fund with each ordinary
        # and bag-room claimant), for waits from 0 to 8 hours and all served
        # states, EXACTLY ONE of the two takes a free column (never 0, never 2).
        ordinary = (
            "mail",
            "guild bank",
            "gather",
            "flight",
            "level",
            "attunement",
            "weapon master",
        )
        bag_room = tuple(sorted(townslot.BAG_ROOM_CLAIMANTS))
        now = 10 * 3600.0
        fund_waits = (0, 3600, 3 * 3600, 5 * 3600, 6 * 3600, 7 * 3600, 8 * 3600)
        other_wait = 300
        served_combos = (
            {},
            {"other": now - 900},
            {"fund": now - 900},
            {"fund": now - 1800, "other": now - 900},
            {"fund": now - 900, "other": now - 1800},
        )
        for other in ordinary + bag_room:
            for fund_wait in fund_waits:
                wants = [
                    townslot.Want(
                        townslot.GUILD_FUND_CLAIMANT,
                        waiting_since=now - fund_wait,
                        last_asked=now,
                    ),
                    townslot.Want(
                        other,
                        waiting_since=now - other_wait,
                        last_asked=now,
                    ),
                ]
                for combo in served_combos:
                    last_served = {}
                    if "fund" in combo:
                        last_served[townslot.GUILD_FUND_CLAIMANT] = combo["fund"]
                    if "other" in combo:
                        last_served[other] = combo["other"]
                    d_fund = townslot.decide(
                        claimant=townslot.GUILD_FUND_CLAIMANT,
                        character="Grug",
                        aim="at:0:-8902.2,621.3,100.9",
                        leader="Grug",
                        column="",
                        retaskable=(),
                        holder=None,
                        wants=wants,
                        last_served=last_served,
                        now=now,
                    )
                    d_other = townslot.decide(
                        claimant=other,
                        character="Grug",
                        aim="at:0:-8815.2,652.9,94.9",
                        leader="Grug",
                        column="",
                        retaskable=(),
                        holder=None,
                        wants=wants,
                        last_served=last_served,
                        now=now,
                    )
                    winners = [
                        name
                        for name, dec in (
                            (townslot.GUILD_FUND_CLAIMANT, d_fund),
                            (other, d_other),
                        )
                        if dec.verdict == townslot.SLOT_TAKE
                    ]
                    self.assertEqual(
                        1,
                        len(winners),
                        f"standstill or tie for ({other}, fund_wait={fund_wait}s, "
                        f"served={last_served}): fund={d_fund.verdict}, other={d_other.verdict}",
                    )
                    if fund_wait < townslot.LOW_RUNG_PROMOTE_SECONDS:
                        self.assertEqual([other], winners)
                    else:
                        self.assertEqual([townslot.GUILD_FUND_CLAIMANT], winners)

    def test_no_three_waiter_standstill_across_all_trios(self):
        # Three-waiter liveness check (lead script): removing any non-transitive
        # bag-room exception guarantees 0 stuck cases across all 20,160 permutations
        # of waits and served times for every trio.
        now = 1e6
        waits = (0, 300, 1800, 3000, 4000, 3 * 3600, 7 * 3600)
        served_opts = (600, 2000, 5000, None)
        trios = (
            ("guild fund", "mail", "auction"),
            ("guild fund", "guild bank", "auction"),
            ("guild fund", "guild bank", "mail"),
            ("guild bank", "mail", "auction"),
        )
        for trio in trios:
            for ws in itertools.permutations(waits, 3):
                for sv in itertools.permutations(served_opts, 3):
                    wants = [
                        townslot.Want(c, now - w, now)
                        for c, w in zip(trio, ws, strict=True)
                    ]
                    ls = {
                        c: now - s
                        for c, s in zip(trio, sv, strict=True)
                        if s is not None
                    }
                    winners = [
                        c
                        for c in trio
                        if townslot._free_column(
                            claimant=c,
                            character="X",
                            aim="at:0:1,1,1",
                            wants=wants,
                            last_served=ls,
                            now=now,
                            want_fresh=1800,
                        ).verdict
                        == townslot.SLOT_TAKE
                    ]
                    self.assertTrue(
                        winners,
                        f"three-waiter standstill for {trio} ws={ws} sv={sv}",
                    )


class TestBridgeGuildFundWalks(unittest.TestCase):
    def test_guild_fund_once_calls_fund_walk_master(self):
        src = _function_source(REPO / "bridge.py", "_guild_fund_once")
        self.assertIn("_fund_walk_master", src)

    def test_fund_walk_master_uses_own_side_readers_and_low_rung_claimant(self):
        src = _function_source(REPO / "bridge.py", "_fund_walk_master")
        self.assertIn("_mid_run", src)
        self.assertIn("_nearest_mailbox", src)
        self.assertIn("_nearest_vault", src)
        self.assertIn("GUILD_FUND_CLAIMANT", src)

    def test_fund_walk_master_behavior_mailbox_vault_and_mid_run(self):
        from test_class_reagents import _load_bridge

        bridge = _load_bridge()
        bot = bridge.Bridge.__new__(bridge.Bridge)
        slot = townslot.Slot()
        bot._cohort_town_slot = lambda _c=None: slot
        bot._town_pass_alone = mock.AsyncMock(return_value=False)
        bot._claim_town_slot = mock.AsyncMock(return_value=True)
        bot._mid_run = mock.AsyncMock(return_value=False)

        letter = guildfund.Letter("Zug", "Dairymoo", 50 * G, guildfund.TRAIN, key="777")
        plan = guildfund.Plan(letters=(letter,), withdraw=50 * G)
        positions = {"Zug": {"map_id": 1, "x": 1500.0, "y": -4300.0, "z": 10.0}}
        box_spawn = {"map_id": 1, "x": 1600.0, "y": -4400.0, "z": 10.0, "d2": 20000.0}
        vault_spawn = {"map_id": 1, "x": 1620.0, "y": -4420.0, "z": 10.0, "d2": 28800.0}

        # 1. Carried gold waits to be posted -> walks to own-side mailbox.
        with mock.patch.object(bridge, "_nearest_mailbox", return_value=box_spawn):
            asyncio.run(
                bot._fund_walk_master(
                    "Zug",
                    ["Zug"],
                    plan,
                    carried=50 * G,
                    withdraw_open=False,
                    positions=positions,
                    cohort="Zug",
                    withdrew=False,
                    posted=False,
                )
            )
        bot._claim_town_slot.assert_awaited_once()
        args, kwargs = bot._claim_town_slot.call_args
        self.assertEqual(townslot.GUILD_FUND_CLAIMANT, args[0])
        self.assertEqual("Zug", args[1])
        self.assertEqual(travel.mailbox_aim(box_spawn, 1).aim, args[2])
        self.assertFalse(kwargs.get("urgent", False))

        # 2. No carried gold, withdrawal waits -> walks to own-side vault.
        bot._claim_town_slot.reset_mock()
        with mock.patch.object(bridge, "_nearest_vault", return_value=vault_spawn):
            asyncio.run(
                bot._fund_walk_master(
                    "Zug",
                    ["Zug"],
                    plan,
                    carried=0,
                    withdraw_open=False,
                    positions=positions,
                    cohort="Zug",
                    withdrew=False,
                    posted=False,
                )
            )
        bot._claim_town_slot.assert_awaited_once()
        args, kwargs = bot._claim_town_slot.call_args
        self.assertEqual(townslot.GUILD_FUND_CLAIMANT, args[0])
        self.assertEqual(travel.vault_aim(vault_spawn, 1).aim, args[2])

        # 3. Mid-run -> never walks.
        bot._claim_town_slot.reset_mock()
        bot._mid_run = mock.AsyncMock(return_value=True)
        with mock.patch.object(bridge, "_nearest_vault", return_value=vault_spawn):
            asyncio.run(
                bot._fund_walk_master(
                    "Zug",
                    ["Zug"],
                    plan,
                    carried=0,
                    withdraw_open=False,
                    positions=positions,
                    cohort="Zug",
                    withdrew=False,
                    posted=False,
                )
            )
        bot._claim_town_slot.assert_not_awaited()

        # 4. No friendly mailbox (hostile mailboxes skipped -> None) -> never walks.
        bot._claim_town_slot.reset_mock()
        bot._mid_run = mock.AsyncMock(return_value=False)
        with mock.patch.object(bridge, "_nearest_mailbox", return_value=None):
            asyncio.run(
                bot._fund_walk_master(
                    "Grug",
                    ["Grug"],
                    plan,
                    carried=50 * G,
                    withdraw_open=False,
                    positions=positions,
                    cohort=None,
                    withdrew=False,
                    posted=False,
                )
            )
        bot._claim_town_slot.assert_not_awaited()

        # 5. Carried 500g waiting to buy tab 2 (withdraw=0, buy_tab=2) -> walks to vault.
        bot._claim_town_slot.reset_mock()
        tab_plan = guildfund.Plan(letters=(), withdraw=0, buy_tab=2, tab_copper=500 * G)
        with mock.patch.object(bridge, "_nearest_vault", return_value=vault_spawn):
            asyncio.run(
                bot._fund_walk_master(
                    "Zug",
                    ["Zug"],
                    tab_plan,
                    carried=500 * G,
                    withdraw_open=False,
                    positions=positions,
                    cohort="Zug",
                    withdrew=False,
                    posted=False,
                )
            )
        bot._claim_town_slot.assert_awaited_once()
        args, _kwargs = bot._claim_town_slot.call_args
        self.assertEqual(townslot.GUILD_FUND_CLAIMANT, args[0])
        self.assertEqual(travel.vault_aim(vault_spawn, 1).aim, args[2])


class TestRaidSuppliesTabFunding(unittest.TestCase):
    def test_tab_constants_match_guildbank(self):
        self.assertEqual(2, guildfund.RAID_SUPPLIES_TAB)
        self.assertEqual(guildbank.tab_cost(2), guildfund.RAID_SUPPLIES_TAB_COST)
        self.assertEqual("guildfund:buy-tab", guildfund.TAB_SOURCE)
        self.assertEqual("bank buy-tab tab:2", guildfund.buy_tab_command(2))

    def test_bonkers_funds_raid_supplies_tab_and_plans_letters_from_rest(self):
        # Bonkers: 2624g bank, 2 tabs owned (missing tab 2 Raid Supplies = 500g),
        # raid seat Dairymoo needs 100g cast spells. Tab 500g is set aside first,
        # Dairymoo's 100g letter is still planned from the remaining 2124g,
        # withdraw = 500g + 100g = 600g, and postable() only spends above 500g.
        members = [
            guildfund.Member(
                "Dairymoo",
                "Bonkers",
                60,
                4 * G,
                training=104 * G,
                guid=777,
                cast_training=104 * G,
                reagents=1 * G,
            ),
        ]
        plan = guildfund.plan(
            "Zug",
            members,
            bank=2624 * G,
            book=guildfund.Ledger(),
            paid={},
            raid_seats={"Dairymoo"},
            purchased_tabs=2,
        )
        self.assertEqual(2, plan.buy_tab)
        self.assertEqual(500 * G, plan.tab_copper)
        self.assertEqual(1, len(plan.letters))
        self.assertEqual(100 * G, plan.letters[0].copper)
        self.assertEqual(600 * G, plan.withdraw)
        # Carried 500g belongs to the tab: 0 letters postable.
        self.assertEqual((), guildfund.postable(plan, 500 * G))
        # Carried 600g: 100g above the 500g tab reserve is postable.
        self.assertEqual(1, len(guildfund.postable(plan, 600 * G)))
        self.assertEqual(100 * G, guildfund.postable(plan, 600 * G)[0].copper)

    def test_tab_comes_first_when_bank_barely_covers_tab_and_reserve(self):
        # Bank = 620g: 500g tab + 100g reserve leaves 20g above reserve ->
        # daily share 10g for raid seat letters; tab 500g is always protected first.
        members = [
            guildfund.Member(
                "Dairymoo",
                "Bonkers",
                60,
                0,
                training=100 * G,
                guid=777,
                cast_training=100 * G,
            ),
        ]
        plan = guildfund.plan(
            "Zug",
            members,
            bank=620 * G,
            book=guildfund.Ledger(),
            paid={},
            raid_seats={"Dairymoo"},
            purchased_tabs=2,
        )
        self.assertEqual(2, plan.buy_tab)
        self.assertEqual(500 * G, plan.tab_copper)
        self.assertEqual(1, len(plan.letters))
        self.assertEqual(10 * G, plan.letters[0].copper)
        self.assertEqual(510 * G, plan.withdraw)

    def test_carried_tab_gold_is_held_and_cleared_once_tab_buy_applies(self):
        withdraw_row = {
            "target_name": "Zug",
            "target_arg": "",
            "command": "bank withdraw 5000000",
            "source": "guildfund:withdraw",
            "status": "applied",
            "age": 5,
        }
        book = guildfund.ledger([withdraw_row], "Zug")
        self.assertEqual(500 * G, book.carried)
        members = [
            guildfund.Member(
                "Dairymoo",
                "Bonkers",
                60,
                4 * G,
                training=104 * G,
                guid=777,
                cast_training=104 * G,
            ),
        ]
        # While tab 2 is still unbought, 500g is already carried for the tab;
        # Dairymoo's 100g letter is planned, withdraw=100g, and postable(500g)=().
        plan = guildfund.plan(
            "Zug",
            members,
            bank=2124 * G,
            book=book,
            paid={},
            raid_seats={"Dairymoo"},
            purchased_tabs=2,
        )
        self.assertEqual(2, plan.buy_tab)
        self.assertEqual(100 * G, plan.withdraw)
        self.assertEqual(1, len(plan.letters))
        self.assertEqual((), guildfund.postable(plan, book.carried))

        buy_row = {
            "target_name": "Zug",
            "target_arg": "",
            "command": "bank buy-tab tab:2",
            "source": "guildfund:buy-tab",
            "status": "applied",
            "age": 1,
        }
        book_after = guildfund.ledger([withdraw_row, buy_row], "Zug")
        self.assertEqual(0, book_after.carried)
        plan_after = guildfund.plan(
            "Zug",
            members,
            bank=2124 * G,
            book=book_after,
            paid={},
            raid_seats={"Dairymoo"},
            purchased_tabs=3,
        )
        self.assertIsNone(plan_after.buy_tab)
        self.assertEqual(1, len(plan_after.letters))
        self.assertEqual(100 * G, plan_after.letters[0].copper)

    def test_tab_funding_respects_raid_roster_and_100g_reserve_guards(self):
        members = [
            guildfund.Member("Dairymoo", "Bonkers", 60, 0, training=10 * G, guid=777)
        ]
        no_raid = guildfund.plan(
            "Jug",
            members,
            bank=2549 * G,
            book=guildfund.Ledger(),
            paid={},
            raid_seats=frozenset(),
            purchased_tabs=2,
        )
        self.assertIsNone(no_raid.buy_tab)
        low_bank = guildfund.plan(
            "Zug",
            members,
            bank=550 * G,
            book=guildfund.Ledger(),
            paid={},
            raid_seats={"Dairymoo"},
            purchased_tabs=2,
        )
        self.assertIsNone(low_bank.buy_tab)
        owned = guildfund.plan(
            "Grug",
            members,
            bank=3692 * G,
            book=guildfund.Ledger(),
            paid={},
            raid_seats={"Dairymoo"},
            purchased_tabs=3,
        )
        self.assertIsNone(owned.buy_tab)

    def test_tab_open_detects_in_flight_buy_tab_row(self):
        self.assertTrue(
            guildfund.tab_open([{"source": "guildfund:buy-tab", "status": "pending"}])
        )
        self.assertFalse(
            guildfund.tab_open([{"source": "guildfund:buy-tab", "status": "applied"}])
        )

    def test_bridge_wires_purchased_tabs_and_same_visit_tab_buy(self):
        fund_facts = _function_source(REPO / "bridge.py", "_fetch_fund_facts")
        self.assertIn("purchased_tabs", fund_facts)
        self.assertIn("tab_open", fund_facts)
        fund_once = _function_source(REPO / "bridge.py", "_guild_fund_once")
        self.assertIn("_fund_buy_tab", fund_once)
        self.assertIn("purchased_tabs=", fund_once)


if __name__ == "__main__":
    unittest.main()
