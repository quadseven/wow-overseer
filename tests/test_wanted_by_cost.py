"""Asking the guilds who wants one piece values one slot, once (#4473).

`wanted_by` runs `choose` with one carried piece for every guild member. It
valued each member's whole outfit for that, and a piece asked again over the
same five-minute read of the guilds was judged from the start.
"""

from __future__ import annotations

import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import equipscore  # noqa: E402
from test_gear_score_memo import BOOK, family, piece  # noqa: E402
from test_epic_kept import import_bridge  # noqa: E402

RING, HEAD, CHEST, ONE_HAND, SHIELD = 11, 1, 5, 13, 14


def valued(call):
    """(the answer, the inventory types that were valued for it)."""
    seen = []
    real = equipscore.value

    def value(row, *args, **kwargs):
        if row is not None:
            seen.append(row["inventory_type"])
        return real(row, *args, **kwargs)

    with mock.patch.object(equipscore, "value", value):
        return call(), seen


class OnlyOfferedSlots(unittest.TestCase):
    def setUp(self):
        self.members, gear = family()
        self.wearer = equipscore.wearer_from_row(self.members[0])
        name = self.wearer.name
        self.worn = [
            r for r in gear if r["holder"] == name and r["equipment_slot"] is not None
        ]
        self.worn += [
            piece(name, 901, RING, slot=10),
            piece(name, 902, RING, slot=11),
            dict(piece(name, 903, ONE_HAND, slot=15), item_class=2, item_subclass=7),
            dict(piece(name, 904, SHIELD, slot=16), item_subclass=6),
        ]

    def choose(self, *carried):
        return valued(lambda: equipscore.choose(self.wearer, self.worn, carried, BOOK))

    def test_a_helm_is_weighed_against_the_helm_alone(self):
        helm = piece(self.wearer.name, 950, HEAD, extra=90)
        picks, seen = self.choose(helm)
        self.assertEqual([e.guid for e in picks], [950])
        self.assertEqual(set(seen), {HEAD})

    def test_a_ring_is_weighed_against_the_rings_alone(self):
        ring = piece(self.wearer.name, 951, RING, extra=90)
        picks, seen = self.choose(ring)
        self.assertEqual([e.guid for e in picks], [951])
        self.assertEqual(set(seen), {RING})

    def test_a_shield_is_weighed_against_both_hands(self):
        shield = dict(piece(self.wearer.name, 952, SHIELD, extra=90), item_subclass=6)
        picks, seen = self.choose(shield)
        self.assertEqual([e.guid for e in picks], [952])
        self.assertEqual(set(seen), {ONE_HAND, SHIELD})

    def test_a_piece_the_member_cannot_wear_values_nothing(self):
        for inv in (HEAD, RING):
            high = dict(piece(self.wearer.name, 953, inv), required_level=61)
            self.assertEqual(self.choose(high), ((), []))

    def test_nothing_carried_values_nothing(self):
        self.assertEqual(self.choose(), ((), []))


class KeptAnswers(unittest.TestCase):
    def setUp(self):
        self.members, gear = family()
        self.worn = [r for r in gear if r["equipment_slot"] is not None]
        self.piece = piece("Ana", 960, CHEST, extra=90)

    def ask(self, kept, row=None, worn=None):
        return equipscore.wanted_by(
            row or self.piece, self.members, worn or self.worn, BOOK, kept=kept
        )

    def test_the_same_question_is_judged_once(self):
        kept = equipscore.Kept()
        with mock.patch.object(
            equipscore, "choose", side_effect=equipscore.choose
        ) as choose:
            first = self.ask(kept)
            self.assertEqual(choose.call_count, len(self.members))
            self.assertEqual(self.ask(kept, dict(self.piece)), first)
            self.assertEqual(choose.call_count, len(self.members))
        self.assertTrue(first)
        self.assertEqual(first, self.ask(None))

    def test_another_enchant_on_the_piece_is_another_question(self):
        kept = equipscore.Kept()
        self.assertTrue(self.ask(kept))
        poor = dict(self.piece, stat_value1=0, stat_value2=0, stat_value3=0, armor=1)
        self.assertEqual(self.ask(kept, poor), ())

    def test_a_new_read_is_judged_anew(self):
        self.assertTrue(self.ask(equipscore.Kept()))
        dressed = [
            dict(r, stat_value1=500) if r["inventory_type"] == CHEST else r
            for r in self.worn
        ]
        self.assertEqual(self.ask(equipscore.Kept(), worn=dressed), ())


class TheBridgeKeepsThemForOneRead(unittest.TestCase):
    def setUp(self):
        self.bridge = import_bridge()
        self.members, gear = family()
        self.worn = [r for r in gear if r["equipment_slot"] is not None]
        self.piece = piece("Ana", 960, CHEST, extra=90)
        self.now = [1000.0]
        guild = [{"name": m["name"], "guild": "Cave"} for m in self.members]
        for name, value in (
            ("_fetch_guild_members", lambda: guild),
            ("_fetch_wearers", lambda _names: self.members),
            ("_fetch_enabled_roster_names", lambda: []),
            ("_jev_item_book", lambda: BOOK),
            ("_fetch_scored_gear", lambda _names: [*self.worn, self.piece]),
        ):
            self.patch(mock.patch.object(self.bridge, name, value))
        self.patch(mock.patch.dict(self.bridge._RARE_WEARERS_READ, clear=True))
        self.patch(
            mock.patch.object(self.bridge.time, "monotonic", lambda: self.now[0])
        )
        self.choose = self.patch(
            mock.patch.object(equipscore, "choose", side_effect=equipscore.choose)
        )

    def patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_one_read_answers_once_and_the_next_read_asks_again(self):
        first = self.bridge._rare_wanted_by("Ana", self.piece)
        self.assertTrue(first)
        asked = self.choose.call_count
        self.assertEqual(self.bridge._rare_wanted_by("Ana", self.piece), first)
        self.assertEqual(self.choose.call_count, asked)
        self.worn = [
            dict(r, stat_value1=500) if r["inventory_type"] == CHEST else r
            for r in self.worn
        ]
        self.now[0] += self.bridge._EPIC_CLASSES_SECONDS
        self.assertEqual(self.bridge._rare_wanted_by("Ana", self.piece), ())


if __name__ == "__main__":
    unittest.main()
