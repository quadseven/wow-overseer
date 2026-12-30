"""Tests for guild bank and carried libram caps (#2261, Option C).

Covers every bound from the 2026-12-30 design:
  1. Per-guild caps in dungeonquests.LIBRAM_CAPS:
     Resilience 4, Focus 3, Rapidity 3, Constitution 2, Protection 2,
     Voracity 2, Tenacity 0, Rumination 0.
  2. Live-shape replay on Bonkers (33 -> 15 kept, 18 surplus) and
     Cave (29 -> 13 kept, 16 surplus) = 34 vault slots freed.
  3. Auction-only: surplus librams go to SELL (auction house) when priced,
     KEEP when unpriced, NEVER VENDOR and NEVER DESTROY.
  4. Carried librams past the guild cap go to AUCTION in itemplan (never
     GUILD_BANK, never SELL_VENDOR, never DESTROY, never KEEP_CARRY);
     under the cap up to `cap - vault` go to GUILD_BANK and the rest to AUCTION.
"""

from __future__ import annotations

import unittest

import bankforecast
import dungeonquests
import itemplan
from test_itemplan import member, stack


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


def _history_for(entries, price: int = 250000):
    return [
        {
            "item_entry": e,
            "house": 2,
            "price_paid": price,
            "item_count": 1,
            "outcome": "sold",
        }
        for e in entries
    ]


class LibramCapsTable(unittest.TestCase):
    """dungeonquests.LIBRAM_CAPS holds the exact per-guild keep counts."""

    def test_exact_caps_match_specification(self):
        # Source: wow-overseer lead 2026-12-30 10:38:28Z.
        expected = {
            11736: 4,  # Libram of Resilience (Molten Core fire resistance)
            18333: 3,  # Libram of Focus
            18332: 3,  # Libram of Rapidity
            11733: 2,  # Libram of Constitution
            18334: 2,  # Libram of Protection
            11737: 2,  # Libram of Voracity
            11734: 0,  # Libram of Tenacity
            11732: 0,  # Libram of Rumination
        }
        self.assertEqual(dungeonquests.LIBRAM_CAPS, expected)
        self.assertEqual(
            frozenset(dungeonquests.LIBRAM_CAPS), dungeonquests.LIBRAM_ITEMS
        )


class VaultLibramForecast(unittest.TestCase):
    """bankforecast.plan caps vault librams and routes excess to SELL only."""

    def _run_guild(self, counts: dict, *, priced: bool = True):
        items = {e: _libram_item(e) for e in counts}
        stacks = []
        guid = 100
        for entry, qty in counts.items():
            for _ in range(qty):
                guid += 1
                stacks.append(
                    bankforecast.Stack(guid=guid, entry=entry, count=1, tab=1)
                )
        history = _history_for(counts.keys()) if priced else []
        members = [bankforecast.Member("Zug", 60, {}, family=True)]
        return bankforecast.plan(
            stacks, items, members, held={}, history=history, house=2
        )

    def test_bonkers_33_live_replay_frees_18_to_auction_and_keeps_15(self):
        # Source: lead live counts 2026-12-30 10:38:28Z (Bonkers 33 total).
        bonkers = {
            18333: 7,  # Focus: 7 -> 3 (4 surplus)
            18334: 6,  # Protection: 6 -> 2 (4 surplus)
            11734: 5,  # Tenacity: 5 -> 0 (5 surplus)
            18332: 5,  # Rapidity: 5 -> 3 (2 surplus)
            11733: 3,  # Constitution: 3 -> 2 (1 surplus)
            11736: 3,  # Resilience: 3 -> 4 (0 surplus)
            11737: 3,  # Voracity: 3 -> 2 (1 surplus)
            11732: 1,  # Rumination: 1 -> 0 (1 surplus)
        }
        fc = self._run_guild(bonkers, priced=True)
        by_action = {}
        for d in fc.decisions():
            by_action[d.action] = by_action.get(d.action, 0) + 1
        self.assertEqual(by_action.get(bankforecast.SELL, 0), 18)
        self.assertEqual(by_action.get(bankforecast.KEEP, 0), 15)
        self.assertEqual(by_action.get(bankforecast.VENDOR, 0), 0)

    def test_cave_29_live_replay_frees_16_to_auction_and_keeps_13(self):
        # Source: lead live counts 2026-12-30 10:38:28Z (Cave 29 total).
        cave = {
            18332: 11,  # Rapidity: 11 -> 3 (8 surplus)
            11733: 8,  # Constitution: 8 -> 2 (6 surplus)
            18333: 4,  # Focus: 4 -> 3 (1 surplus)
            11736: 3,  # Resilience: 3 -> 4 (0 surplus)
            18334: 2,  # Protection: 2 -> 2 (0 surplus)
            11734: 1,  # Tenacity: 1 -> 0 (1 surplus)
        }
        fc = self._run_guild(cave, priced=True)
        by_action = {}
        for d in fc.decisions():
            by_action[d.action] = by_action.get(d.action, 0) + 1
        self.assertEqual(by_action.get(bankforecast.SELL, 0), 16)
        self.assertEqual(by_action.get(bankforecast.KEEP, 0), 13)
        self.assertEqual(by_action.get(bankforecast.VENDOR, 0), 0)

    def test_unpriced_surplus_libram_is_never_vendored(self):
        # Even if sell_price > 0, librams are auction-only, never VENDOR.
        item = _libram_item(11734, sell_price=500)
        stacks = [bankforecast.Stack(guid=501, entry=11734, count=1, tab=1)]
        members = [bankforecast.Member("Zug", 60, {}, family=True)]
        fc = bankforecast.plan(
            stacks, {11734: item}, members, held={}, history=[], house=2
        )
        d = fc.decisions()[0]
        self.assertEqual(d.action, bankforecast.KEEP)
        self.assertFalse(bankforecast._may_vendor(d))


class CarriedLibramItemplan(unittest.TestCase):
    """itemplan routes carried librams past the guild cap to AUCTION only."""

    def _libram_stack(self, entry: int, index: int = 0, *, tradable: bool = True):
        return stack(
            holder="Grug",
            entry=entry,
            name=LIBRAM_NAMES[entry],
            item_class=itemplan.C_RECIPE,
            subclass=0,
            quality=2,
            sell=0,
            bind=itemplan.BIND_NONE if tradable else itemplan.BIND_PICKUP,
            soulbound=not tradable,
            required_skill=0,
            required_skill_rank=0,
            index=index,
        )

    def test_zero_cap_libram_always_goes_to_auction_never_bank_or_vendor(self):
        # Tenacity (11734) and Rumination (11732) have cap 0 -> AUCTION even when vault unread.
        for entry in (11734, 11732):
            s = self._libram_stack(entry)
            ctx = itemplan.Context(
                guild_free={("Cave", itemplan.GUILD_TAB_RAID): 20},
                guild_vault_counts=None,
            )
            p = itemplan.plan([s], [member("Grug", family="Cave")], ctx=ctx)
            self.assertEqual(p.decisions[0].route, itemplan.AUCTION, "entry=%d" % entry)

    def test_carried_libram_at_or_past_vault_cap_goes_to_auction(self):
        # Focus cap is 3; vault already holds 7 -> carried copy goes to AUCTION.
        s = self._libram_stack(18333)
        ctx = itemplan.Context(
            guild_free={("Bonkers", itemplan.GUILD_TAB_RAID): 20},
            guild_vault_counts={18333: 7},
        )
        p = itemplan.plan([s], [member("Grug", family="Bonkers")], ctx=ctx)
        self.assertEqual(p.decisions[0].route, itemplan.AUCTION)

    def test_carried_libram_under_cap_fills_cap_then_overflows_to_auction(self):
        # Resilience cap is 4; vault holds 3 -> room for 1 in GUILD_BANK, 2nd goes to AUCTION.
        s1 = self._libram_stack(11736, index=0)
        s2 = self._libram_stack(11736, index=1)
        ctx = itemplan.Context(
            guild_free={("Bonkers", itemplan.GUILD_TAB_RAID): 20},
            guild_vault_counts={11736: 3},
        )
        p = itemplan.plan([s1, s2], [member("Grug", family="Bonkers")], ctx=ctx)
        routes = [d.route for d in p.decisions]
        self.assertEqual(routes, [itemplan.GUILD_BANK, itemplan.AUCTION])

    def test_unread_vault_counts_keep_nonzero_cap_libram_in_guild_bank(self):
        # Conservative fallback when vault counts are unread for cap > 0.
        s = self._libram_stack(18334)
        ctx = itemplan.Context(
            guild_free={("Cave", itemplan.GUILD_TAB_RAID): 20},
            guild_vault_counts=None,
        )
        p = itemplan.plan([s], [member("Grug", family="Cave")], ctx=ctx)
        self.assertEqual(p.decisions[0].route, itemplan.GUILD_BANK)


if __name__ == "__main__":
    unittest.main()
