"""A raid seat short of room sells the Darkmoon cards its guild can spare (#3731).

Drives the real seams: `cardsale` for what is spare, `lootpolicy.decide` for the
verdict the row writer asks, `seatbags.plan_for` for the seat's plan, and the
bridge's judge that joins them.
"""

from __future__ import annotations

import types
import unittest
from dataclasses import replace
from unittest import mock

import cardsale
import itemplan
import lootpolicy
import seatbags
from _stub_modules import PYMYSQL, fresh_import
from test_guild_seat_bags import SEAT, extras_for, row

COMMON = "Two of Beasts"
HIGH = "Seven of Beasts"


def held(card, units, holder="Mudfoot", in_hand=1):
    return {"holder": holder, "card": card, "units": units, "in_hand": in_hand}


def stock(*rows, seats=(SEAT,)):
    return cardsale.stock_from_rows(rows, frozenset(seats))


class WhatIsSpare(unittest.TestCase):
    def test_a_common_card_others_hold_is_spare_without_an_ace(self):
        self.assertTrue(cardsale.spare(COMMON, stock(held(COMMON, 1))))

    def test_nothing_is_spare_that_only_seats_hold(self):
        self.assertFalse(cardsale.spare(COMMON, stock(held(COMMON, 9, holder=SEAT))))
        self.assertFalse(cardsale.spare(COMMON, stock()))

    def test_the_others_must_hold_one_copy_for_each_ace(self):
        aces = held("Ace of Beasts", 3, holder=SEAT)
        self.assertFalse(cardsale.spare(COMMON, stock(aces, held(COMMON, 2))))
        self.assertTrue(cardsale.spare(COMMON, stock(aces, held(COMMON, 3))))

    def test_an_ace_of_another_suit_does_not_count(self):
        aces = held("Ace of Portals", 3)
        self.assertTrue(cardsale.spare(COMMON, stock(aces, held(COMMON, 1))))

    def test_two_copies_of_a_high_rank_stay_with_the_others(self):
        self.assertFalse(cardsale.spare(HIGH, stock(held(HIGH, 1))))
        self.assertTrue(cardsale.spare(HIGH, stock(held(HIGH, 2))))

    def test_an_ace_in_the_mail_counts_and_a_copy_there_does_not(self):
        away = held("Ace of Beasts", 2, in_hand=0)
        self.assertFalse(cardsale.spare(COMMON, stock(away, held(COMMON, 1))))
        self.assertFalse(cardsale.spare(COMMON, stock(held(COMMON, 5, in_hand=0))))

    def test_the_guild_vault_counts_as_the_others(self):
        self.assertTrue(cardsale.spare(COMMON, stock(held(COMMON, 1, holder=""))))

    def test_an_ace_a_deck_and_an_unread_guild_are_never_spare(self):
        full = stock(held("Ace of Beasts", 9), held(COMMON, 9))
        self.assertFalse(cardsale.spare("Ace of Beasts", full))
        self.assertFalse(cardsale.spare("Beasts Deck", full))
        self.assertFalse(cardsale.spare(COMMON, None))


CARD_FACTS = {
    "item_guid": 7,
    "entry": 7001,
    "name": COMMON,
    "item_class": itemplan.C_QUEST,
    "subclass": 0,
    "quality": 3,
    "sell_price": 12500,
    "bonding": 0,
    "instance_flags": 0,
    "start_quest": 0,
    "quest_needed": False,
}


class WhatThePolicySays(unittest.TestCase):
    def decide(self, judge=lambda _r: True, **over):
        return lootpolicy.decide(
            dict(CARD_FACTS, **over), frozenset({1, 2}), seat_card_sell=judge
        ).route

    def test_a_spare_card_goes_to_the_vendor(self):
        self.assertEqual(self.decide(), lootpolicy.VENDOR)

    def test_every_other_card_keeps_its_place(self):
        self.assertNotEqual(self.decide(judge=None), lootpolicy.VENDOR)
        self.assertNotEqual(self.decide(judge=lambda _r: False), lootpolicy.VENDOR)
        for bad in (
            dict(name="Beasts Deck"),
            dict(name="Mudfoot's Ledger"),
            dict(quality=4),
            dict(sell_price=0),
            dict(start_quest=5),
            dict(start_quest=None),
            dict(quest_needed=True),
            dict(quest_needed=None),
        ):
            self.assertNotEqual(self.decide(**bad), lootpolicy.VENDOR, bad)


def lets_go(*guids):
    def route(_holder, guid):
        return lootpolicy.VENDOR if guid in guids else lootpolicy.HOLD

    return route


class WhatTheSeatsPlanSays(unittest.TestCase):
    """Four ranks of one suit: the set the plan used to keep whole."""

    def setUp(self):
        self.rows = [
            row(
                i, 7000 + i, "%s of Beasts" % rank, quality=3, sell=12500, item_class=12
            )
            for i, rank in enumerate(("Two", "Three", "Four", "Five", "Six"), 1)
        ]

    def plan(self, route, free=2, **over):
        extras = replace(extras_for(self.rows), loot_route=route, **over)
        return seatbags.plan_for([SEAT], "Cave", self.rows, {SEAT: free}, extras)

    def sold(self, *args, **kw):
        return sorted(c.guid for c in self.plan(*args, **kw).sales.get(SEAT, ()))

    def test_a_seat_under_the_floor_sells_what_the_policy_lets_go(self):
        self.assertEqual(self.sold(lets_go(1, 2)), [1, 2])

    def test_an_ace_is_never_sold_whatever_the_policy_says(self):
        self.rows.append(
            row(9, 7009, "Ace of Beasts", quality=3, sell=12500, item_class=12)
        )
        self.assertEqual(self.sold(lets_go(1, 9)), [1])

    def test_a_seat_at_the_floor_sells_none(self):
        self.assertEqual(self.sold(lets_go(1, 2), free=itemplan.BAG_FLOOR), [])

    def test_no_policy_and_no_quest_log_sell_none(self):
        self.assertEqual(self.sold(None), [])
        self.assertEqual(self.sold(lets_go(1, 2), open_quest_items=None), [])


class TheBridgeJoinsThem(unittest.TestCase):
    def setUp(self):
        discord = types.ModuleType("discord")
        discord.Client = object
        self.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def judge(self, holder=SEAT, free=3, roster=(), cards=None):
        rows = [held(COMMON, 1)] if cards is None else cards
        cur = mock.MagicMock()
        cur.fetchall.return_value = rows
        conn = mock.MagicMock()
        conn.__enter__.return_value = conn
        conn.cursor.return_value.__enter__.return_value = cur
        b = self.bridge
        with (
            mock.patch.object(b, "_ALL_SEAT_NAMES", frozenset({SEAT})),
            mock.patch.object(b, "_fetch_enabled_roster_names", return_value=roster),
            mock.patch.object(b, "_fetch_free_slots", return_value={SEAT: free}),
            mock.patch.object(b, "_guild_id_for_holder", return_value=4),
            mock.patch.object(b, "_connect", return_value=conn),
        ):
            answer = b._is_seat_card_sell(holder, CARD_FACTS)
        self.cur = cur
        return answer

    def test_a_seat_under_the_floor_sells_a_spare_card(self):
        self.assertTrue(self.judge())
        sql, params = self.cur.execute.call_args.args
        self.assertEqual(sql.count("%s"), len(params))

    def test_everybody_else_keeps_it(self):
        self.assertFalse(self.judge(holder="Mudfoot"))
        self.assertFalse(self.judge(roster=[SEAT]))
        self.assertFalse(self.judge(free=itemplan.BAG_FLOOR))
        self.assertFalse(self.judge(cards=[]))

    def test_a_failed_read_sells_nothing(self):
        b = self.bridge
        with (
            mock.patch.object(b, "_guild_id_for_holder", return_value=4),
            mock.patch.object(b, "_connect", side_effect=OSError("down")),
        ):
            self.assertIsNone(b._guild_card_stock(SEAT, None))

    def test_the_policy_call_carries_the_judge(self):
        b = self.bridge
        with mock.patch.object(b, "_is_seat_card_sell", return_value=True) as judge:
            verdict = b._policy_verdict(SEAT, CARD_FACTS, frozenset({1, 2}))
        self.assertEqual(verdict.route, lootpolicy.VENDOR)
        judge.assert_called_once()


if __name__ == "__main__":
    unittest.main()
