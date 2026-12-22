"""One rule says who a piece can reach, and both loot judges ask it (#2215).

The loot policy kept a piece "for" any member of any family guild, while the
gear routing pass, which would carry it, works inside one guild. A piece
wanted only on the other side, where no letter goes, was therefore kept for
good. The expected values here come from the ticket: a member of the other side
is never a reason to keep a piece, and an unread fact never lets one go.
"""

from __future__ import annotations

import pathlib
import sys
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import gearrouting as gr  # noqa: E402
import guildreach  # noqa: E402
import lootpolicy  # noqa: E402
from test_gearrouting import (  # noqa: E402
    ROGUE,
    ROGUE_SKILLS,
    member,
    old_breastplate,
    piece,
    symbolic_breastplate,
    tank,
)

HUMAN, ORC = 1, 2
EVERY_CLASS = frozenset({1, 2, 3, 4, 5, 6, 7, 8, 9, 11})


def packer(guild="Cave", race=HUMAN, name="Packer"):
    row = member(name, ROGUE, 43, skills=ROGUE_SKILLS, guild=guild)
    return dict(row, race=race)


def breastplate_routes(wearer, holder, **kw):
    gear = [
        old_breastplate(wearer["name"]),
        symbolic_breastplate(holder["name"], guid=77),
    ]
    return [(r.holder, r.wearer) for r in gr.plan([wearer, holder], gear, **kw).routes]


class TheRuleTest(unittest.TestCase):
    def reach(self, holder, taker, across):
        return guildreach.reaches(
            guildreach.Member(*holder), guildreach.Member(*taker), across
        )

    def test_the_own_guild_is_always_reached(self):
        self.assertTrue(self.reach(("Cave", "alliance"), ("Cave", "alliance"), False))

    def test_a_sister_guild_is_reached_only_with_the_switch(self):
        pair = ("Cave", "alliance"), ("Hollow", "alliance")
        self.assertFalse(self.reach(*pair, False))
        self.assertTrue(self.reach(*pair, True))

    def test_the_other_side_is_never_reached(self):
        self.assertFalse(self.reach(("Cave", "alliance"), ("Rumble", "horde"), True))

    def test_two_unread_sides_are_not_the_same_side(self):
        self.assertFalse(self.reach(("Cave", ""), ("Hollow", ""), True))

    def test_the_switch_stands_at_the_own_guild(self):
        self.assertFalse(guildreach.ACROSS_GUILDS)


class NamesALetterReachesTest(unittest.TestCase):
    ROWS = (
        {"name": "Packer", "race": HUMAN},
        {"name": "Sister", "race": HUMAN},
        {"name": "Foe", "race": ORC},
        {"name": "Unread", "race": 0},
    )

    def test_the_other_side_is_dropped_and_the_rest_stay(self):
        wanted = ("Foe", "Packer", "Sister")
        self.assertEqual(
            guildreach.mailable(wanted, "Packer", self.ROWS), ("Packer", "Sister")
        )

    def test_an_unread_side_drops_nobody(self):
        self.assertEqual(
            guildreach.mailable(("Foe", "Unread"), "Packer", self.ROWS), ("Unread",)
        )
        self.assertEqual(guildreach.mailable(("Foe",), "Unread", self.ROWS), ("Foe",))
        self.assertEqual(guildreach.mailable(("Foe",), "Absent", self.ROWS), ("Foe",))


class RoutingAsksTheRuleTest(unittest.TestCase):
    def test_a_sister_guild_gets_nothing_while_the_switch_is_off(self):
        holder = packer(guild="Hollow")
        self.assertEqual(breastplate_routes(tank("Grug"), holder), [])

    def test_with_the_switch_on_a_sister_guild_is_served(self):
        holder = packer(guild="Hollow")
        self.assertEqual(
            breastplate_routes(tank("Grug"), holder, across=True),
            [("Packer", "Grug")],
        )

    def test_with_the_switch_on_the_other_side_still_is_not(self):
        holder = packer(guild="Rumble", race=ORC)
        self.assertEqual(breastplate_routes(tank("Grug"), holder, across=True), [])

    def test_the_own_guild_is_served_before_a_sister_guild(self):
        """Aaa comes first in name order and is in the sister guild; the one
        piece still goes to the member of the holder's own guild."""
        rows = [tank("Aaa", guild="Hollow"), tank("Zrog"), packer()]
        gear = [
            old_breastplate("Aaa"),
            old_breastplate("Zrog"),
            symbolic_breastplate("Packer"),
        ]
        report = gr.plan(rows, gear, across=True)
        self.assertEqual([r.wearer for r in report.routes], ["Zrog"])

    def test_a_slot_promised_in_the_own_guild_is_not_promised_again(self):
        rows = [
            tank("Grug"),
            packer(),
            packer(guild="Hollow", name="Sister"),
        ]
        better = dict(symbolic_breastplate("Sister"), armor=900)
        gear = [old_breastplate("Grug"), symbolic_breastplate("Packer"), better]
        report = gr.plan(rows, gear, across=True)
        self.assertEqual([r.holder for r in report.routes], ["Packer"])

    def test_the_guild_bank_never_serves_a_sister_guild(self):
        bank = [symbolic_breastplate(gr.BANK_HOLDER, guild="Hollow")]
        report = gr.plan(
            [tank("Grug")], [old_breastplate("Grug")], bank_rows=bank, across=True
        )
        self.assertEqual(report.routes, ())


class WhatStaysWithItsHolderTest(unittest.TestCase):
    """The pool the routing takes from, with an upgrade for Grug in it."""

    def weapon_routes(self, **kw):
        row = piece(
            "Fine Blade",
            21,
            2,
            7,
            level=43,
            req=38,
            holder="Packer",
            dmg_min1=60,
            dmg_max1=110,
            delay=2600,
            **kw,
        )
        no_swords = dict(packer(), skills="173,414,415")
        return gr.plan([tank("Grug"), no_swords], [row]).routes

    def test_the_same_weapon_that_is_no_tool_is_routed(self):
        self.assertEqual(len(self.weapon_routes()), 1)

    def test_a_profession_tool_that_is_a_weapon_stays(self):
        for entry in (2901, 5956, 6219, 7005):  # pick, hammer, spanner, knife
            self.assertEqual(self.weapon_routes(entry=entry), (), entry)

    def test_a_fishing_pole_stays(self):
        """The item plan holds a pole as a tool (its rule R5)."""
        self.assertFalse(gr.held_as_tool({"item_class": 2, "item_subclass": 7}))
        self.assertTrue(gr.held_as_tool({"item_class": 2, "item_subclass": 20}))
        self.assertFalse(gr.held_as_tool({"item_class": 4, "item_subclass": 20}))

    def test_a_piece_the_item_plan_has_its_holder_wear_stays(self):
        """Rule R4 of the plan keeps it: the holder's own upgrade."""
        rows = [tank("Grug"), tank("Zrog")]
        gear = [
            old_breastplate("Grug"),
            old_breastplate("Zrog"),
            symbolic_breastplate("Zrog"),
        ]
        self.assertEqual(gr.plan(rows, gear).routes, ())

    def test_an_owner_kept_piece_stays(self):
        gear = [old_breastplate("Grug"), symbolic_breastplate("Packer")]
        report = gr.plan(
            [tank("Grug"), packer()], gear, keep_names=("Symbolic Breastplate",)
        )
        self.assertEqual(report.routes, ())

    def test_a_piece_that_came_by_a_hand_over_is_not_sent_on(self):
        rows = (tank("Grug"), packer())
        self.assertEqual(breastplate_routes(*rows), [("Packer", "Grug")])
        self.assertEqual(breastplate_routes(*rows, handed=frozenset({77})), [])


def import_bridge():
    discord = types.ModuleType("discord")
    discord.Client = object
    return fresh_import("bridge", discord=discord, pymysql=PYMYSQL)


class ThePolicyAsksTheRuleTest(unittest.TestCase):
    """The bridge's own judge, over wearers of both sides."""

    def verdict(self, *wearers):
        bridge = import_bridge()
        carried = symbolic_breastplate("Packer", guid=77)
        rows = [packer(), *wearers]
        worn = [old_breastplate(w["name"]) for w in wearers]
        facts = dict(
            carried,
            subclass=3,
            quest_needed=0,
            holder_class=ROGUE,
            holder_level=43,
            disenchant_id=0,
            disenchant_skill=0,
            sell_price=2000,
        )
        with (
            mock.patch.object(bridge, "_fetch_scored_gear", return_value=[carried]),
            mock.patch.object(bridge, "_guild_wearers", return_value=(rows, worn)),
            mock.patch.object(bridge, "_jev_item_book", return_value=None),
            mock.patch.object(bridge, "_carried_copies", return_value=None),
            mock.patch.object(bridge, "_expected_auction_copper", return_value=None),
            mock.patch.object(bridge, "_family_enchanters", return_value={}),
        ):
            return bridge._policy_verdict("Packer", facts, EVERY_CLASS)

    def foe(self):
        return dict(tank("Foe", guild="Rumble"), race=ORC)

    def test_a_piece_only_the_other_side_wants_falls_to_the_next_rule(self):
        self.assertEqual(self.verdict(self.foe()).route, lootpolicy.BANK_OR_AUCTION)

    def test_a_piece_an_own_guild_member_wants_is_kept_for_that_member(self):
        verdict = self.verdict(self.foe(), tank("Zrog"))
        self.assertEqual(verdict.route, lootpolicy.UPGRADE)
        self.assertEqual(verdict.wanted_by, ("Zrog",))

    def test_a_sister_guild_on_the_same_side_still_keeps_it(self):
        """Whether it may be served is the switch's question, not this one's."""
        verdict = self.verdict(tank("Sister", guild="Hollow"))
        self.assertEqual(verdict.route, lootpolicy.UPGRADE)


class HandedOverGuidsTest(unittest.TestCase):
    def test_gives_trades_and_letters_count_and_a_collected_letter_does_not(self):
        bridge = import_bridge()
        cursor = mock.MagicMock()
        cursor.fetchall.return_value = [
            {"command": "guid:501"},
            {"command": "guid:502 count:1"},
            {"command": "send item:503 subject:Fine Blade"},
            {"command": "take-item mail:9 item:504"},
            {"command": "walk-to-mailbox"},
        ]
        connection = mock.MagicMock()
        connection.__enter__.return_value.cursor.return_value.__enter__.return_value = (
            cursor
        )
        with mock.patch.object(bridge, "_connect", return_value=connection):
            self.assertEqual(bridge._handed_over_guids(168), frozenset({501, 502, 503}))


if __name__ == "__main__":
    unittest.main()
