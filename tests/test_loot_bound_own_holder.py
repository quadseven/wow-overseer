"""A bound piece is held only for its own holder (#4204).

A bound piece can never be traded, mailed or banked to the guild, so "a guild
member could use it later" can never come true for anyone but its holder. Live
on the dev realm the family leader carried six bound pieces held that way
(a cloak, two ranged weapons, bracers, gauntlets, a fist weapon), and the
vendor pass could write no row for any of them, so the bags never emptied.

The rule: hold a bound piece only when its holder can wear it, as an upgrade
now or at a level it has not reached. Otherwise a family enchanter who can
breaks it down, and when none can it is sold. An epic is never sold.
"""

from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import lootpolicy  # noqa: E402
from lootpolicy import DISENCHANT, HOLD, UPGRADE, VENDOR  # noqa: E402

import test_epic_kept as base  # noqa: E402
from test_loot_policy import piece, yes  # noqa: E402

EVERY_CLASS = base.EVERY_CLASS
UNWEARABLE = dict(required_level=80)


def bound(**kw):
    """A soulbound rare mail chest held by a level 60 warrior."""
    fields = dict(
        instance_flags=1,
        bonding=1,
        holder="Lead",
        holder_class=1,
        holder_level=60,
        disenchant_skill=200,
    )
    fields.update(kw)
    return piece(**fields)


def enchanters(**skills):
    return lambda: dict(skills)


def decide(row, wanted=(), who=None):
    return lootpolicy.decide(
        row,
        EVERY_CLASS,
        yes(wanted),
        auction_value=lambda item: 800,
        enchanters=who,
    )


class SomebodyElseCouldUseIt(unittest.TestCase):
    """Acceptance 1: only another guild member could use it."""

    def test_it_is_never_held(self):
        for who in (enchanters(Og=300), enchanters(), enchanters(Og=10)):
            with self.subTest(enchanters=who()):
                v = decide(bound(), wanted=("Zrog",), who=who)
                self.assertNotEqual(v.route, HOLD, v.why)
                self.assertIn(v.route, (DISENCHANT, VENDOR))

    def test_a_holder_who_can_breaks_it_down(self):
        v = decide(bound(), wanted=("Zrog",), who=enchanters(Lead=300, Og=300))
        self.assertEqual(v.route, DISENCHANT)
        self.assertIn("Lead", v.why)

    def test_another_enchanter_can_never_receive_it_so_it_is_sold(self):
        v = decide(bound(), wanted=("Zrog",), who=enchanters(Og=300))
        self.assertEqual(v.route, VENDOR)

    def test_with_no_enchanter_able_it_is_sold(self):
        v = decide(bound(), wanted=("Zrog",), who=enchanters(Og=10))
        self.assertEqual(v.route, VENDOR)

    def test_nobody_upgraded_is_not_a_hold_either(self):
        v = decide(bound(), wanted=(), who=enchanters())
        self.assertEqual(v.route, VENDOR)


class ItsOwnHolderCanWearIt(unittest.TestCase):
    """Acceptance 2: an upgrade for its own holder is still kept."""

    def test_an_upgrade_for_its_holder_is_kept(self):
        v = decide(bound(), wanted=("Lead", "Zrog"), who=enchanters(Og=300))
        self.assertEqual((v.route, v.wanted_by), (UPGRADE, ("Lead",)))

    def test_a_piece_its_holder_grows_into_is_held(self):
        row = bound(holder_level=50, required_level=55)
        v = decide(row, wanted=(), who=enchanters(Og=300))
        self.assertEqual(v.route, HOLD)
        self.assertTrue(v.stays)

    def test_an_unread_holder_level_holds_it(self):
        row = bound()
        row.pop("holder_level")
        self.assertEqual(decide(row, who=enchanters()).route, HOLD)


class NobodyCanUseItOrBreakItDown(unittest.TestCase):
    """Acceptance 3: bound, cannot be disenchanted, nobody can use it."""

    def test_it_is_sold(self):
        row = bound(disenchant_id=0, **UNWEARABLE)
        for who in (None, enchanters(), enchanters(Og=300)):
            with self.subTest(enchanters=who):
                self.assertEqual(decide(row, who=who).route, VENDOR)

    def test_a_bound_misc_item_nobody_uses_is_sold(self):
        row = bound(item_class=15, subclass=2, inventory_type=0, quality=2)
        self.assertEqual(decide(row, who=enchanters()).route, VENDOR)

    def test_an_epic_is_still_never_sold(self):
        row = bound(quality=4, disenchant_id=0, **UNWEARABLE)
        self.assertNotEqual(decide(row, who=enchanters()).route, VENDOR)


class UnknownEnchantersSellNothing(unittest.TestCase):
    def test_an_unread_enchanter_list_disenchants_rather_than_sells(self):
        row = bound(**UNWEARABLE)
        self.assertEqual(decide(row, who=lambda: None).route, DISENCHANT)
        self.assertEqual(decide(row, who=None).route, DISENCHANT)


if __name__ == "__main__":
    unittest.main()
