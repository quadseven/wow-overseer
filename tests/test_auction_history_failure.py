"""An unread auction history stops only a destroy (#4582).

Live listings stay in the market. A failed history does not throw them away,
and it does not use a strict read. Destroy is the only route that changes:
a stack with no price is not destroyed, and the plan logs that stack once,
with whether this plan still had a bank slot for it.
"""

from __future__ import annotations

import logging
import pathlib
import sys
import unittest
from dataclasses import replace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import guildjobs  # noqa: E402
import itemplan  # noqa: E402
import itemplan_reads as reads  # noqa: E402
import itemplan_shadow as shadow  # noqa: E402
import seatbags  # noqa: E402

ENTRY = 4242
GUID = 9
HOLDER = "Ana"
LOG = "wow-overseer.itemplan"
LINE = "item plan: history unread holder=%s guid=%d sell=%d bank_full=%d route=%s"


class Cursor:
    def __init__(self, history, live=None, listings="ok"):
        self.history = history
        self.live = live
        self.listings = listings
        self.sql = ""

    def execute(self, sql, params=()):
        self.sql = sql
        self.params = params
        if sql.startswith("SELECT a.id AS auction_id") and self.listings == "raise":
            raise RuntimeError("listings unavailable")
        if sql.startswith("SELECT house, item_entry") and self.history == "raise":
            raise RuntimeError("history unavailable")

    def fetchall(self):
        if self.sql.startswith("SELECT it.entry AS entry"):
            return [
                {
                    "entry": entry,
                    "item_class": 15,
                    "subclass": 0,
                    "bonding": 0,
                    "inventory_type": 0,
                    "item_level": 1,
                    "req_level": 0,
                    "required_skill_rank": 0,
                    "container_slots": 0,
                    "fire_res": 0,
                    "armor": 0,
                    "block": 0,
                }
                for entry in (ENTRY, ENTRY + 1)
            ]
        if self.sql.startswith("SELECT ii.guid AS item_guid"):
            # Only the guids this read asked for. An extra row fails the
            # soulbound read, and the plan then keeps every stack.
            asked = {int(g) for g in self.params}
            return [
                {"item_guid": guid, "instance_flags": 0}
                for guid in (GUID, GUID + 1)
                if guid in asked
            ]
        if self.sql.startswith("SELECT race FROM characters"):
            return [{"race": 1}]
        if self.sql.startswith("SELECT house, item_entry") and self.history == "quote":
            return [
                {
                    "house": 2,
                    "item_entry": ENTRY,
                    "item_count": 1,
                    "bid": 0,
                    "buyout": 8000,
                    "price_paid": 8000,
                    "outcome": "sold",
                }
            ]
        if self.sql.startswith("SELECT a.id AS auction_id") and self.live:
            return [
                {
                    "auction_id": 1,
                    "house": 2,
                    "entry": ENTRY,
                    "count": 1,
                    "buyout": self.live,
                    "label": "Green",
                }
            ]
        return []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Conn:
    def __init__(self, cur):
        self.cur = cur

    def cursor(self):
        return self.cur

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def carried(*, sell, quality=0, count=1, guid=GUID, entry=ENTRY):
    return {
        "holder": HOLDER,
        "item_guid": guid,
        "entry": entry,
        "name": "Loose Scrap",
        "quality": quality,
        "count": count,
        "sell_price": sell,
        "item_class": 15,
        "bag_family": 0,
        "quest_item": False,
    }


def read_of(history, rows, bank_free, live=None, listings="ok"):
    extras = reads.read(
        [HOLDER],
        "Fam",
        rows,
        (),
        [{"name": HOLDER, "class_id": 8, "level": 10}],
        connect=lambda: Conn(Cursor(history, live, listings)),
        bank_rows=lambda _names: [],
        guild_setup=lambda _names: None,
        roster=lambda _names: [],
    )
    return extras.__class__(
        **{
            **extras.__dict__,
            "bank_free": {HOLDER: bank_free},
        }
    )


def plan_of(history, rows, bank_free, bag_free, live=None, listings="ok"):
    extras = read_of(history, rows, bank_free, live, listings)
    report = shadow.shadow(
        [HOLDER],
        "Fam",
        rows,
        {HOLDER: bag_free},
        worn_rows=[{"name": HOLDER, "class_id": 8, "level": 10}],
        extras=extras,
    )
    return extras, report.plan


def messages(caught):
    return [r.getMessage() for r in caught.records]


class HistoryFailure(unittest.TestCase):
    def test_reusing_context_logs_each_plans_stacks_once(self):
        first = itemplan.Stack(
            HOLDER,
            itemplan.CARRIED_BAG,
            ENTRY,
            "Loose Scrap",
            item_class=15,
            subclass=0,
            quality=0,
            count=3,
            sell=0,
            bind=itemplan.BIND_NONE,
            soulbound=False,
            guid=GUID,
        )
        other = replace(first, entry=ENTRY + 1, guid=GUID + 1)
        members = [itemplan.Member(HOLDER, "Fam", 10, 8, bank_slots=0)]
        ctx = itemplan.Context(history_unread=True)

        for stack in (first, first, other):
            with self.assertLogs(LOG, level=logging.INFO) as caught:
                itemplan.plan([stack], members, ctx)
            # The ticket specifies one keep log for each zero-price stack.
            self.assertEqual(
                messages(caught),
                [LINE % (HOLDER, stack.guid, 0, 1, itemplan.KEEP_CARRY)],
            )
            self.assertEqual(ctx.history_holds, set())

    def test_a_live_buyout_of_8000_still_lists_when_history_fails(self):
        # Vendor price 40, live buyout 8,000, history unread. Main lists it.
        row = carried(sell=40, quality=2, count=1)
        extras, plan = plan_of("raise", [row], bank_free=0, bag_free=0, live=8000)
        decision = next(d for d in plan.decisions if d.entry == ENTRY)
        self.assertTrue(extras.history_unread)
        self.assertEqual(extras.market[ENTRY][0], 8000)
        self.assertEqual(decision.route, itemplan.AUCTION)

    def test_a_history_quote_of_8000_copper_prevents_the_destroy(self):
        row = carried(sell=0, quality=0, count=3)
        extras, plan = plan_of("quote", [row], bank_free=0, bag_free=0, live=None)
        decision = next(d for d in plan.decisions if d.entry == ENTRY)
        who = guildjobs.Member(name=HOLDER, guild="Cave", role=guildjobs.RAIDER)
        seat_plan = seatbags.plan_for([HOLDER], "Fam", [row], {HOLDER: 0}, extras)
        (attached,) = seatbags.attach([who], seat_plan, [], 500)

        # The ticket's successful history quote rules out destroy at both entry points.
        self.assertFalse(extras.history_unread)
        self.assertEqual(extras.market[ENTRY][0], 8000)
        self.assertNotEqual(decision.route, itemplan.DESTROY)
        self.assertEqual(attached.plan_destroy, ())

    def test_the_tickets_full_bank_leaves_plan_destroy_empty(self):
        # count 3, quality 0, class 15, sell 0, bank full: the live case.
        row = carried(sell=0, quality=0, count=3)
        extras = read_of("raise", [row], bank_free=0)
        who = guildjobs.Member(name=HOLDER, guild="Cave", role=guildjobs.RAIDER)
        with self.assertLogs(LOG, level=logging.INFO) as caught:
            got = seatbags.plan_for([HOLDER], "Fam", [row], {HOLDER: 0}, extras)
            (attached,) = seatbags.attach([who], got, [], 500)
        self.assertEqual(attached.plan_destroy, ())
        self.assertEqual(got.destroys, {})
        self.assertIn(
            LINE % (HOLDER, GUID, 0, 1, itemplan.KEEP_CARRY),
            messages(caught),
        )

    def test_a_bank_with_room_takes_the_stack_and_logs_bank_full_0(self):
        row = carried(sell=0, quality=0, count=3)
        with self.assertLogs(LOG, level=logging.INFO) as caught:
            extras, plan = plan_of("raise", [row], bank_free=10, bag_free=4)
        decision = next(d for d in plan.decisions if d.entry == ENTRY)
        self.assertTrue(extras.history_unread)
        self.assertEqual(decision.route, itemplan.BANK_PERSONAL)
        self.assertIn(
            LINE % (HOLDER, GUID, 0, 0, itemplan.BANK_PERSONAL),
            messages(caught),
        )

    def test_two_stacks_and_room_for_one_logs_the_second_bank_full(self):
        # bank_slots 9, reserve 2, cap 7. Junk will not take the last 6, so
        # this plan has one bank slot. The second stack logs bank_full 1.
        rows = [
            carried(sell=0, quality=0, guid=GUID, entry=ENTRY),
            carried(sell=0, quality=0, guid=GUID + 1, entry=ENTRY + 1),
        ]
        with self.assertLogs(LOG, level=logging.INFO) as caught:
            _extras, plan = plan_of("raise", rows, bank_free=9, bag_free=4)
        by_guid = {d.key: d for d in plan.decisions}
        first = next(d for d in plan.decisions if d.entry == ENTRY)
        second = next(d for d in plan.decisions if d.entry == ENTRY + 1)
        self.assertEqual(first.route, itemplan.BANK_PERSONAL)
        self.assertNotEqual(second.route, itemplan.DESTROY)
        found = messages(caught)
        self.assertIn(
            LINE % (HOLDER, GUID, 0, 0, itemplan.BANK_PERSONAL),
            found,
        )
        self.assertIn(
            LINE % (HOLDER, GUID + 1, 0, 1, second.route),
            found,
        )
        self.assertEqual(len(found), 2)
        self.assertEqual(len(by_guid), 2)

    def test_a_common_stack_with_a_vendor_price_is_still_sold(self):
        row = carried(sell=40, quality=1, count=1)
        with self.assertNoLogs(LOG, level=logging.INFO):
            extras, plan = plan_of("raise", [row], bank_free=0, bag_free=0)
        decision = next(d for d in plan.decisions if d.entry == ENTRY)
        self.assertTrue(extras.history_unread)
        self.assertEqual(decision.route, itemplan.SELL_VENDOR)

    def test_an_empty_history_that_was_read_destroys_as_today(self):
        row = carried(sell=0, quality=0, count=3)
        with self.assertNoLogs(LOG, level=logging.INFO):
            extras, plan = plan_of("empty", [row], bank_free=0, bag_free=0)
        decision = next(d for d in plan.decisions if d.entry == ENTRY)
        self.assertFalse(extras.history_unread)
        self.assertNotIn(ENTRY, extras.market or {})
        self.assertEqual(decision.route, itemplan.DESTROY)

    def test_an_unreadable_live_listing_is_not_destroyed(self):
        row = carried(sell=0, quality=0, count=3)
        extras, plan = plan_of(
            "empty", [row], bank_free=0, bag_free=0, listings="raise"
        )
        decision = next(d for d in plan.decisions if d.entry == ENTRY)
        self.assertIsNone(extras.market)
        self.assertTrue(extras.history_unread)
        self.assertNotEqual(decision.route, itemplan.DESTROY)


if __name__ == "__main__":
    unittest.main()
