"""A family's head group sells the Darkmoon cards its guild can spare (#3731).

The heads carry the raid's keys and lead four others each, and their own plan
kept every card or listed it at an auction house they seldom reach. The rule is
the raid seats' (`cardsale`), with one fence more: a family that holds an ace
keeps its cards of that suit.
"""

from __future__ import annotations

import types
import unittest
from dataclasses import replace
from unittest import mock

import itemplan
import itemplan_shadow
from _stub_modules import PYMYSQL, fresh_import
from test_guild_seat_bags import extras_for, row
from test_seat_card_sale import COMMON, held, lets_go, stock

HEAD, KIN = "Grug", "Og"


def card(guid, name, holder=HEAD):
    facts = row(guid, 7000 + guid, name, quality=3, sell=12500, item_class=12)
    return dict(facts, holder=holder)


def sold(rows, free=2, route=None):
    names = [HEAD, KIN]
    extras = replace(
        extras_for(rows),
        open_quest_items={n: frozenset() for n in names},
        bank_free={n: 20 for n in names},
        loot_route=route or lets_go(*(r["item_guid"] for r in rows)),
    )
    report = itemplan_shadow.shadow(
        names, HEAD, rows, {HEAD: free, KIN: free}, extras=extras
    )
    vendor = [d for d in report.plan.decisions if d.route == itemplan.SELL_VENDOR]
    return sorted(d.name for d in vendor)


class WhatTheFamilysPlanSays(unittest.TestCase):
    def test_a_head_under_the_floor_sells_a_spare_card(self):
        self.assertEqual(sold([card(1, COMMON)]), [COMMON])

    def test_a_head_with_room_or_without_the_policys_word_keeps_it(self):
        self.assertEqual(sold([card(1, COMMON)], free=itemplan.BAG_FLOOR), [])
        self.assertEqual(sold([card(1, COMMON)], route=lets_go()), [])

    def test_an_ace_in_the_family_keeps_its_suit_and_no_other(self):
        rows = [
            card(1, COMMON),
            card(2, "Ace of Beasts", KIN),
            card(3, "Two of Portals"),
        ]
        self.assertEqual(sold(rows), ["Two of Portals"])


class WhoTheBridgeNames(unittest.TestCase):
    def setUp(self):
        discord = types.ModuleType("discord")
        discord.Client = object
        self.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def judge(self, holder, free=3):
        b = self.bridge
        with (
            mock.patch.object(b, "_ALL_HEAD_NAMES", frozenset({HEAD})),
            mock.patch.object(b, "_ALL_SEAT_NAMES", frozenset({"Mukwa"})),
            mock.patch.object(
                b, "_fetch_enabled_roster_names", return_value=[HEAD, "Mukwa"]
            ),
            mock.patch.object(b, "_fetch_free_slots", return_value={holder: free}),
            mock.patch.object(
                b, "_guild_card_stock", return_value=stock(held(COMMON, 1))
            ),
        ):
            return b._is_seat_card_sell(holder, {"name": COMMON})

    def test_a_head_on_the_roster_sells(self):
        self.assertTrue(self.judge(HEAD))
        self.assertFalse(self.judge(HEAD, free=itemplan.BAG_FLOOR))

    def test_another_member_of_the_roster_does_not(self):
        self.assertFalse(self.judge("Mukwa"))
        self.assertFalse(self.judge("Mudfoot"))


if __name__ == "__main__":
    unittest.main()
