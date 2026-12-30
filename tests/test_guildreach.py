"""One rule says who a piece can reach, and both loot judges ask it (#2215).

The loot policy kept a piece "for" any member of any family guild, while the
gear routing pass, which would carry it, works inside one guild. A piece
wanted only in another guild was therefore kept for good. The expected values
here come from the ticket: a member of another guild is no reason to keep a
piece, an unread guild never lets one go, and the vendor gets nothing new.
"""

from __future__ import annotations

import itertools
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

EVERY_CLASS = frozenset({1, 2, 3, 4, 5, 6, 7, 8, 9, 11})


def packer(guild="Cave"):
    return member("Packer", ROGUE, 43, skills=ROGUE_SKILLS, guild=guild)


def breastplate_routes(wearer, holder, **kw):
    gear = [
        old_breastplate(wearer["name"]),
        symbolic_breastplate(holder["name"], guid=77),
    ]
    return [(r.holder, r.wearer) for r in gr.plan([wearer, holder], gear, **kw).routes]


class TheRuleTest(unittest.TestCase):
    ROWS = (
        {"name": "Packer", "guild": 23},
        {"name": "Near", "guild": 23},
        {"name": "Far", "guild": 24},
        {"name": "Unread", "guild": None},
    )

    def test_only_the_own_guild_is_reached(self):
        self.assertTrue(guildreach.reaches("Cave", "Cave"))
        self.assertFalse(guildreach.reaches("Cave", "Hollow"))

    def test_two_unread_guilds_are_not_one_guild(self):
        self.assertFalse(guildreach.reaches("", ""))

    def test_the_policy_drops_only_known_outsiders(self):
        self.assertEqual(
            guildreach.within_reach(("Far", "Near", "Unread"), "Packer", self.ROWS),
            ("Near", "Unread"),
        )

    def test_a_holder_with_no_guild_read_drops_nobody(self):
        for holder in ("Unread", "Absent"):
            self.assertEqual(
                guildreach.within_reach(("Far",), holder, self.ROWS), ("Far",)
            )


class RoutingAsksTheRuleTest(unittest.TestCase):
    def test_a_sister_guild_gets_nothing(self):
        holder = packer(guild="Hollow")
        self.assertEqual(breastplate_routes(tank("Grug"), holder), [])

    def test_the_own_guild_is_served(self):
        self.assertEqual(
            breastplate_routes(tank("Grug"), packer()), [("Packer", "Grug")]
        )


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
    """The bridge's own judge, over wearers of two guilds."""

    def verdict(self, *wearers, copies=None, **over):
        bridge = import_bridge()
        carried = dict(symbolic_breastplate("Packer", guid=77), **over)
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
        guilds = [
            {"name": r["name"], "class_id": r["class_id"], "guild": r["guild"]}
            for r in rows
        ]
        facts_only = [{k: v for k, v in r.items() if k != "guild"} for r in rows]
        with (
            mock.patch.object(bridge, "_fetch_guild_members", return_value=guilds),
            mock.patch.object(bridge, "_fetch_wearers", return_value=facts_only),
            mock.patch.object(bridge, "_fetch_enabled_roster_names", return_value=[]),
            mock.patch.object(
                bridge,
                "_fetch_scored_gear",
                side_effect=lambda names: [carried] if names == ["Packer"] else worn,
            ),
            mock.patch.object(bridge, "_jev_item_book", return_value=None),
            mock.patch.object(bridge, "_carried_copies", return_value=copies),
            mock.patch.object(bridge, "_expected_auction_copper", return_value=None),
            mock.patch.object(bridge, "_family_enchanters", return_value={}),
        ):
            return bridge._policy_verdict("Packer", facts, EVERY_CLASS)

    def test_a_piece_only_another_guild_wants_falls_to_the_next_rule(self):
        verdict = self.verdict(tank("Far", guild="Hollow"))
        self.assertEqual(verdict.route, lootpolicy.BANK_OR_AUCTION)
        self.assertTrue(verdict.out_of_reach)

    def test_a_piece_the_own_guild_wants_is_kept_for_that_member_only(self):
        verdict = self.verdict(tank("Far", guild="Hollow"), tank("Zrog"))
        self.assertEqual(verdict.route, lootpolicy.UPGRADE)
        self.assertEqual(verdict.wanted_by, ("Zrog",))

    def test_a_common_piece_only_another_guild_wants_is_not_sold_for_it(self):
        """Rule 3 sells a common piece nobody wants; this one was kept."""
        verdict = self.verdict(tank("Far", guild="Hollow"), quality=1)
        self.assertEqual(verdict.route, lootpolicy.BANK_OR_AUCTION)
        for kind in ("sell", "destroy"):
            self.assertFalse(lootpolicy.allowed(verdict, kind))


def policy(row, wanted, reached, copies=None, **judges):
    return lootpolicy.decide(
        row,
        EVERY_CLASS,
        upgrade=lambda item: wanted,
        copies=lambda item: copies,
        reach=None if reached is None else lambda names: reached,
        **judges,
    )


class NothingNewReachesTheVendorTest(unittest.TestCase):
    """Every sale the policy lets go now, it let go before the reach (#2215)."""

    def row(self, guid=1, **over):
        base = dict(
            symbolic_breastplate("Packer", guid=guid),
            holder="Packer",
            subclass=3,
            quest_needed=0,
            holder_class=ROGUE,
            holder_level=43,
            disenchant_id=0,
            disenchant_skill=0,
            sell_price=2000,
        )
        return dict(base, **over)

    def sold(self, verdict, row, free, waited):
        return lootpolicy.allowed(verdict, "sell") or lootpolicy.floor_relief_allows(
            verdict, row, "Packer", free_slots=free, waited_seconds=waited
        )

    def test_across_qualities_bindings_copies_names_and_bag_room(self):
        checked = 0
        for quality, bonding, flags, copies_n, wanted in itertools.product(
            (0, 1, 2, 3, 4),
            (0, 1, 2),
            (0, 1),
            (1, 2, 3),
            (("Far",), ("Far", "Near"), ("Far", "Packer"), ("Far", "Near", "Packer")),
        ):
            facts = dict(quality=quality, bonding=bonding, instance_flags=flags)
            copies = [self.row(guid, **facts) for guid in range(1, copies_n + 1)]
            near = tuple(name for name in wanted if name != "Far")
            for row in copies:
                before = policy(row, wanted, None, copies)
                after = policy(row, wanted, near, copies)
                for free, waited in itertools.product((0, 1, 3, 4), (0.0, 3600.0)):
                    if self.sold(after, row, free, waited):
                        checked += 1
                        self.assertTrue(
                            self.sold(before, row, free, waited),
                            (facts, copies_n, wanted, free, waited, after),
                        )
        self.assertGreater(checked, 0)

    def test_no_freed_piece_is_newly_disenchanted(self):
        """Worth 50 silver, under the policy's one gold, with an enchanter who
        can break it down: rule 2 would disenchant it if nobody wanted it."""
        judges = dict(
            auction_value=lambda item: 5_000, enchanters=lambda: {"Dustmaker": 300}
        )
        for quality in (2, 3, 4):
            facts = dict(quality=quality, disenchant_id=1, disenchant_skill=1)
            copies = [self.row(guid, **facts) for guid in (1, 2)]
            with self.subTest(quality=quality):
                unwanted = policy(copies[0], (), None, copies, **judges)
                self.assertEqual(unwanted.route, lootpolicy.DISENCHANT)
                for row, near in itertools.product(copies, ((), ("Near",))):
                    wanted = ("Far", *near)
                    before = policy(row, wanted, None, copies, **judges)
                    after = policy(row, wanted, near, copies, **judges)
                    if lootpolicy.allowed(after, "disenchant"):
                        self.assertTrue(lootpolicy.allowed(before, "disenchant"))
                freed = policy(copies[0], ("Far",), (), copies, **judges)
                self.assertEqual(freed.route, lootpolicy.BANK_OR_AUCTION)
                self.assertTrue(freed.out_of_reach)

    def test_a_freed_piece_waits_at_the_floor_as_the_upgrade_did(self):
        row = self.row()
        verdict = policy(row, ("Far",), ())
        self.assertFalse(self.sold(verdict, row, 2, 0.0))
        self.assertTrue(self.sold(verdict, row, 2, 1800.0))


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
