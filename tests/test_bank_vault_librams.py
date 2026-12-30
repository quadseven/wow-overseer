"""Tests for moving carried and vaulted librams to Raid Supplies tab 2 (#2261).

Covers every bound of the Raid Supplies libram routing design:
  1. No AUCTION, no VENDOR, and no DESTROY route for any libram in
     bankforecast or itemplan (and no LIBRAM_CAPS left behind).
  2. Carried librams go to Raid Supplies tab (guildbank.TABS[2], tab 2)
     in bank.plan when the guild owns tab 2, and fall back to the existing
     Materials/overflow tabs when the guild does not own tab 2.
  3. Vault librams in tabs other than tab 2 move to tab 2 via withdraw
     (RELOCATE_SOURCE = 'guildbank-relocate', excluded from WITHDRAWN_SQL)
     then deposit, a few per visit, stopping once tab 2 would drop below
     LIBRAM_RAID_TAB_RESERVE (40) free slots (counting in-flight carried
     librams), respecting depositor rights, busy state, rank daily allowance,
     and WITHDRAW_KEEP_FREE (8).
"""

from __future__ import annotations

from pathlib import Path
import unittest

import bank
import bankforecast
import bankpolicy
import dungeonquests
import guildbank
import itemplan
from test_itemplan import member, stack

HERE = Path(__file__).resolve().parent.parent

LIBRAM_NAMES = {
    18332: "Libram of Rapidity",
    18333: "Libram of Focus",
    18334: "Libram of Protection",
    11732: "Libram of Rumination",
    11733: "Libram of Constitution",
    11734: "Libram of Tenacity",
    11736: "Libram of Resilience",
    11737: "Libram of Voracity",
}


def _libram_item(entry: int, *, sell_price: int = 0) -> bankforecast.Item:
    return bankforecast.Item(
        entry=entry,
        name=LIBRAM_NAMES[entry],
        item_class=bankforecast.ITEM_CLASS_RECIPE,
        subclass=0,
        quality=2,
        max_stack=1,
        sell_price=sell_price,
        required_skill=0,
        required_rank=0,
    )


def _carried_holding(entry: int, *, guid: int = 9001, holder: str = "Thorg"):
    row = {
        "holder": holder,
        "item_guid": guid,
        "entry": entry,
        "count": 1,
        "instance_flags": 0,
        "name": LIBRAM_NAMES[entry],
        "item_class": bankforecast.ITEM_CLASS_RECIPE,
        "subclass": 0,
        "quality": 2,
        "sell_price": 0,
        "bonding": 0,
        "bag_family": 0,
        "required_skill": 0,
        "required_rank": 0,
        "start_quest": 0,
        "container_slots": 0,
        "bag": 0,
        "slot": 23,
        "level": 60,
    }
    return bank.members_from_rows([row], [holder])[0]


def _taker(
    name: str,
    *,
    rank: int = 0,
    free_slots: int = 16,
    allowance: dict | None = None,
) -> bankforecast.Withdrawer:
    return bankforecast.Withdrawer(
        name=name,
        rank=rank,
        free_slots=free_slots,
        allowance=dict(allowance or {}),
    )


def _vault_forecast(stacks_by_tab: list[tuple[int, int, int]]) -> bankforecast.Forecast:
    """Build a forecast from (guid, entry, tab) tuples with priced auction history."""
    items = {e: _libram_item(e) for _g, e, _t in stacks_by_tab}
    stacks = [
        bankforecast.Stack(guid=g, entry=e, count=1, tab=t) for g, e, t in stacks_by_tab
    ]
    history = [
        {
            "item_entry": e,
            "house": 2,
            "price_paid": 250000,
            "item_count": 1,
            "outcome": "sold",
        }
        for e in items
    ]
    members = [bankforecast.Member("Thorg", 60, {}, family=True)]
    return bankforecast.plan(stacks, items, members, held={}, history=history, house=2)


class NoAuctionOrDestroyForLibrams(unittest.TestCase):
    """Librams are never routed to AUCTION, VENDOR, or DESTROY."""

    def test_no_libram_caps_table_remains(self):
        # Source: design requirement — keep LIBRAM_CAPS only if something reads it.
        self.assertFalse(hasattr(dungeonquests, "LIBRAM_CAPS"))

    def test_bankforecast_keeps_all_librams_never_sell_or_vendor(self):
        # Even with high auction history and nonzero sell_price, librams stay KEEP.
        items = {e: _libram_item(e, sell_price=500) for e in LIBRAM_NAMES}
        stacks = [
            bankforecast.Stack(guid=100 + i, entry=e, count=1, tab=1)
            for i, e in enumerate(sorted(LIBRAM_NAMES))
        ]
        history = [
            {
                "item_entry": e,
                "house": 2,
                "price_paid": 500000,
                "item_count": 1,
                "outcome": "sold",
            }
            for e in LIBRAM_NAMES
        ]
        members = [bankforecast.Member("Thorg", 60, {}, family=True)]
        fc = bankforecast.plan(
            stacks, items, members, held={}, history=history, house=2
        )
        for d in fc.decisions():
            self.assertEqual(d.action, bankforecast.KEEP, d.item)
            self.assertFalse(bankforecast._may_vendor(d), d.item)
        self.assertEqual(fc.over_target, {})

    def test_itemplan_never_routes_any_libram_to_auction_vendor_or_destroy(self):
        # Source: design requirements (1)-(3) — tab 2 when owned, personal bank else.
        for entry in sorted(LIBRAM_NAMES):
            s = stack(
                holder="Thorg",
                entry=entry,
                name=LIBRAM_NAMES[entry],
                item_class=itemplan.C_RECIPE,
                subclass=0,
                quality=2,
                sell=0,
                bind=itemplan.BIND_NONE,
                soulbound=False,
                required_skill=0,
                required_skill_rank=0,
            )
            owned_ctx = itemplan.Context(
                guild_free={("GuildA", itemplan.GUILD_TAB_RAID): 40},
            )
            p_owned = itemplan.plan(
                [s], [member("Thorg", family="GuildA")], ctx=owned_ctx
            )
            self.assertEqual(p_owned.decisions[0].route, itemplan.GUILD_BANK)
            self.assertEqual(p_owned.decisions[0].tab, guildbank.TABS[2].tab_id)

            unbought_ctx = itemplan.Context(
                guild_free={("GuildB", 0): 5, ("GuildB", 1): 20},
            )
            p_unbought = itemplan.plan(
                [s], [member("Thorg", family="GuildB")], ctx=unbought_ctx
            )
            self.assertNotIn(
                p_unbought.decisions[0].route,
                (itemplan.AUCTION, itemplan.SELL_VENDOR, itemplan.DESTROY),
            )


class CarriedLibramGoesToRaidTab(unittest.TestCase):
    """bank.plan sends carried librams to tab 2 when owned, else existing tabs."""

    def _storage_with_tabs(self, tab_items: dict, purchased_tabs: int):
        guild = {
            "purchased_tabs": purchased_tabs,
            "deposit_rank_ids": (0, 1),
            "member_ranks": {"Thorg": 0},
            "tab_items": tab_items,
        }
        return bank.storage_from({}, guild=guild)

    def test_carried_libram_goes_to_tab_2_when_guild_owns_raid_tab(self):
        # Source: design requirement (3) — guild owns tab 2 (89 free), tab 1 full.
        m = _carried_holding(18332, guid=9001, holder="Thorg")
        storage = self._storage_with_tabs({0: 96, 1: 98, 2: 9}, purchased_tabs=3)
        planned = bank.plan([m], bank.family_from_skills({}), storage=storage)
        self.assertEqual(len(planned.guild), 1)
        self.assertEqual(planned.guild[0].tab, bankpolicy.RAID_TAB)
        self.assertEqual(
            bank.command(planned.guild[0]), "bank deposit-item guid:9001 tab:2"
        )

    def test_carried_libram_falls_back_when_guild_does_not_own_tab_2(self):
        # Source: design requirement (3) — 2 tabs owned (tab 2 unbought), goes to tab 0/1.
        m = _carried_holding(18333, guid=9002, holder="Thorg")
        storage = self._storage_with_tabs({0: 93, 1: 71}, purchased_tabs=2)
        planned = bank.plan([m], bank.family_from_skills({}), storage=storage)
        self.assertEqual(len(planned.guild), 1)
        self.assertIn(planned.guild[0].tab, (0, 1))
        self.assertNotEqual(planned.guild[0].tab, bankpolicy.RAID_TAB)


class VaultLibramRelocation(unittest.TestCase):
    """Vault librams in tabs 0/1 move to tab 2, leaving at least 40 free slots."""

    def test_full_guild_replay_moves_26_librams_from_tabs_0_and_1_to_tab_2(self):
        # Source: 26 misplaced librams (3 in tab 0, 23 in tab 1) + 3 in tab 2,
        # tab 2 starts with 89 free slots -> all 26 move, leaving 63 free (>= 40).
        rows = []
        guid = 1000
        for e in (11733, 11736, 11734):  # 3 in tab 0
            guid += 1
            rows.append((guid, e, 0))
        for e, n in ((18332, 9), (11733, 7), (18333, 3), (18334, 2), (11736, 2)):
            for _ in range(n):
                guid += 1
                rows.append((guid, e, 1))
        for e, n in ((18332, 2), (18333, 1)):  # 3 already in tab 2
            for _ in range(n):
                guid += 1
                rows.append((guid, e, 2))

        tab_free = {0: 2, 1: 0, 2: 89}
        takers = (_taker("Thorg", rank=0, free_slots=16),)
        moved_guids = []
        visits = 0
        while True:
            fc = _vault_forecast(rows)
            batch = bankforecast.plan_libram_relocations(
                fc,
                takers,
                tab_free=tab_free,
                depositors=frozenset({"Thorg"}),
            )
            if not batch:
                break
            visits += 1
            self.assertLessEqual(len(batch), bankforecast.LIBRAM_RELOCATE_VISIT_STACKS)
            if visits == 1:
                # Fullest tab (tab 1, 0 free) is drained before tab 0 (2 free).
                self.assertTrue(all(w.stack.tab == 1 for w in batch))
            for w in batch:
                self.assertEqual(w.source, bankforecast.RELOCATE_SOURCE)
                self.assertEqual(w.price, 0)
                self.assertIn("Raid Supplies tab 2", w.line)
                moved_guids.append(w.stack.guid)
                tab_free[w.stack.tab] += 1
                tab_free[2] -= 1
            moved_set = {w.stack.guid for w in batch}
            rows = [(g, e, 2 if g in moved_set else t) for g, e, t in rows]
        self.assertEqual(len(moved_guids), 26)
        self.assertEqual(tab_free, {0: 5, 1: 23, 2: 63})

    def test_reserve_floor_of_40_free_slots_and_in_flight_librams_respected(self):
        # Source: design requirement (4) — leave at least 40 places free in tab 2.
        rows = [(2000 + i, 18332, 1) for i in range(6)]
        fc = _vault_forecast(rows)
        takers = (_taker("Thorg", rank=0, free_slots=16),)

        # At 40 free -> 0 moved.
        self.assertEqual(
            bankforecast.plan_libram_relocations(
                fc, takers, tab_free={0: 2, 1: 0, 2: 40}, depositors={"Thorg"}
            ),
            (),
        )
        # At 42 free, 0 in flight -> at most 2 moved (leaves 40 free).
        batch = bankforecast.plan_libram_relocations(
            fc, takers, tab_free={0: 2, 1: 0, 2: 42}, depositors={"Thorg"}
        )
        self.assertEqual(len(batch), 2)
        # At 43 free, 2 carried librams already in flight -> at most 1 moved.
        batch_flight = bankforecast.plan_libram_relocations(
            fc,
            takers,
            tab_free={0: 2, 1: 0, 2: 43},
            depositors={"Thorg"},
            in_flight=2,
        )
        self.assertEqual(len(batch_flight), 1)

    def test_unbought_tab_2_moves_nothing(self):
        # Guild with only tabs 0 and 1 (tab 2 not bought) plans zero moves.
        rows = [(3001, 18333, 1), (3002, 18334, 1)]
        fc = _vault_forecast(rows)
        takers = (_taker("Thorg", rank=0, free_slots=16),)
        self.assertEqual(
            bankforecast.plan_libram_relocations(
                fc, takers, tab_free={0: 5, 1: 27}, depositors={"Thorg"}
            ),
            (),
        )

    def test_guards_depositors_busy_free_slots_and_daily_allowance(self):
        rows = [(4001, 18332, 1), (4002, 18333, 1), (4003, 18334, 1)]
        fc = _vault_forecast(rows)
        tab_free = {0: 2, 1: 0, 2: 89}

        # Member without deposit right on every tab cannot relocate.
        t_nodep = (_taker("Moka", rank=1, free_slots=16, allowance={1: 5}),)
        self.assertEqual(
            bankforecast.plan_libram_relocations(
                fc, t_nodep, tab_free=tab_free, depositors=frozenset()
            ),
            (),
        )
        # Busy (raid-called / in-instance) member cannot relocate.
        t_busy = (_taker("Thorg", rank=0, free_slots=16),)
        self.assertEqual(
            bankforecast.plan_libram_relocations(
                fc,
                t_busy,
                tab_free=tab_free,
                depositors={"Thorg"},
                busy={"Thorg"},
            ),
            (),
        )
        # Member at WITHDRAW_KEEP_FREE (8) free slots takes 0; at 9 takes 1.
        t_tight = (_taker("Thorg", rank=0, free_slots=8),)
        self.assertEqual(
            bankforecast.plan_libram_relocations(
                fc, t_tight, tab_free=tab_free, depositors={"Thorg"}
            ),
            (),
        )
        t_one = (_taker("Thorg", rank=0, free_slots=9),)
        self.assertEqual(
            len(
                bankforecast.plan_libram_relocations(
                    fc, t_one, tab_free=tab_free, depositors={"Thorg"}
                )
            ),
            1,
        )
        # Non-master rank allowance on source tab bounds withdrawals.
        t_cap = (_taker("Moka", rank=1, free_slots=16, allowance={1: 1}),)
        self.assertEqual(
            len(
                bankforecast.plan_libram_relocations(
                    fc, t_cap, tab_free=tab_free, depositors={"Moka"}
                )
            ),
            1,
        )

    def test_relocate_source_excluded_from_withdrawn_for_sale_sql_and_wired_in_bridge(
        self,
    ):
        bf_src = (HERE / "bankforecast.py").read_text(encoding="utf-8")
        sql = bf_src[
            bf_src.index("WITHDRAWN_SQL = (") : bf_src.index("def read_withdrawers")
        ]
        self.assertIn("'guildbank-relocate'", sql)

        bridge_src = (HERE / "bridge.py").read_text(encoding="utf-8")
        body = bridge_src[
            bridge_src.index("def _plan_guild_withdrawals(") : bridge_src.index(
                "def _clearance_sales("
            )
        ]
        self.assertIn("bankforecast.plan_libram_relocations(", body)
        self.assertIn("bankforecast.has_libram_relocations(", body)

    def test_read_carried_librams_sums_bound_query_and_handles_empty(self):
        class _Cur:
            def __init__(self, rows):
                self._rows = rows
                self.calls = []

            def execute(self, sql, params):
                self.calls.append((sql, list(params)))

            def fetchall(self):
                return self._rows

        cur = _Cur(
            [
                {"name": "Thorg", "entry": 18332, "cnt": 2},
                {"name": "Moka", "entry": 11733, "cnt": 1},
            ]
        )
        self.assertEqual(bankforecast.read_carried_librams(cur, ["Thorg", "Moka"]), 3)
        self.assertEqual(len(cur.calls), 1)
        self.assertEqual(cur.calls[0][1][:2], ["Thorg", "Moka"])
        self.assertEqual(bankforecast.read_carried_librams(cur, []), 0)

    def test_has_libram_relocations_checks_headroom_and_misplaced_tabs(self):
        only_tab2 = _vault_forecast([(5001, 18332, 2)])
        self.assertFalse(
            bankforecast.has_libram_relocations(only_tab2, {0: 2, 1: 0, 2: 89})
        )
        misplaced = _vault_forecast([(5002, 18332, 1)])
        self.assertTrue(
            bankforecast.has_libram_relocations(misplaced, {0: 2, 1: 0, 2: 41})
        )
        self.assertFalse(
            bankforecast.has_libram_relocations(
                misplaced, {0: 2, 1: 0, 2: 41}, in_flight=1
            )
        )
        self.assertFalse(bankforecast.has_libram_relocations(misplaced, {0: 2, 1: 0}))


if __name__ == "__main__":
    unittest.main()
