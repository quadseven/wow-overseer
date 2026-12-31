"""A piece goes to a guildmate only when that member's bot would wear it (#3731).

The hand-over passes asked the item level or the spec's gear score, the bot asks
its own scorer when the piece is to be put on. Where the two disagreed the piece
was handed over, declined, and lay in the receiver's bags for good.
"""

from __future__ import annotations

import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import boundgear  # noqa: E402
import equipscore  # noqa: E402
import gearrouting  # noqa: E402
import guildroute  # noqa: E402
from gear import Route as ROUTE  # noqa: E402
from test_epic_kept import import_bridge  # noqa: E402
from test_gearrouting import (  # noqa: E402
    AGI,
    ROGUE,
    ROGUE_SKILLS,
    member,
    old_breastplate,
    piece,
    symbolic_breastplate,
    tank,
)


def nimble_breastplate(holder, **kw):
    """The spec score's favourite, and thinner than what the tank wears."""
    return piece(
        "Nimble Breastplate",
        5,
        4,
        3,
        level=43,
        req=38,
        stats=((AGI, 40),),
        armor=120,
        holder=holder,
        **kw,
    )


ROWS = [tank("Oog"), member("Mub", ROGUE, 43, skills=ROGUE_SKILLS)]


class TheFixtureIsTheCase(unittest.TestCase):
    def test_the_spec_wants_the_nimble_piece_and_the_bot_does_not(self):
        oog = equipscore.wearer_from_row(ROWS[0])
        worn, new = [old_breastplate("Oog")], nimble_breastplate("Mub")
        self.assertEqual(len(equipscore.choose(oog, worn, [new])), 1)
        self.assertEqual(
            equipscore.drive_verdict(new, oog, worn)[0], equipscore.DRIVE_KEEP
        )


class TheRoutingAsksTheReceiversBot(unittest.TestCase):
    def routes(self, *carried):
        report = gearrouting.plan(ROWS, [old_breastplate("Oog"), *carried])
        return [(r.item, r.holder, r.wearer) for r in report.routes]

    def test_a_piece_the_receiver_would_not_wear_stays(self):
        self.assertEqual(self.routes(nimble_breastplate("Mub")), [])

    def test_it_does_not_stand_in_front_of_one_the_receiver_would_wear(self):
        self.assertEqual(
            self.routes(nimble_breastplate("Mub"), symbolic_breastplate("Mub")),
            [("Symbolic Breastplate", "Mub", "Oog")],
        )

    def test_nor_does_one_in_the_receivers_own_bags(self):
        self.assertEqual(
            self.routes(nimble_breastplate("Oog"), symbolic_breastplate("Mub")),
            [("Symbolic Breastplate", "Mub", "Oog")],
        )


class TheBotIsAskedOncePerPiece(unittest.TestCase):
    def test_one_pass_asks_once_for_a_member_and_a_piece(self):
        asked, real = [], equipscore.bot_wears

        def ask(row, wearer, *rest):
            asked.append((wearer.name, row["item_guid"]))
            return real(row, wearer, *rest)

        gear = [old_breastplate("Oog"), nimble_breastplate("Oog")]
        gear += [nimble_breastplate("Mub"), symbolic_breastplate("Mub")]
        with mock.patch.object(equipscore, "bot_wears", ask):
            gearrouting.plan(ROWS, gear)
        self.assertTrue(asked)
        self.assertEqual(len(asked), len(set(asked)))


class TheWishThatKeepsAPiece(unittest.TestCase):
    def wanted(self, row, **kw):
        return equipscore.wanted_by(row, ROWS, [old_breastplate("Oog")], **kw)

    def test_a_settled_no_is_no_wish(self):
        row = nimble_breastplate("Mub")
        self.assertEqual(self.wanted(row), ("Oog",))
        self.assertEqual(self.wanted(row, settled=True), ())
        self.assertEqual(
            self.wanted(symbolic_breastplate("Mub"), settled=True), ("Oog",)
        )

    def test_an_undecided_bot_still_counts(self):
        with mock.patch.object(
            equipscore, "drive_verdict", return_value=(equipscore.DRIVE_UNDECIDED, "")
        ):
            self.assertEqual(
                self.wanted(nimble_breastplate("Mub"), settled=True), ("Oog",)
            )

    def test_the_holders_own_wish_is_left_to_the_caller(self):
        self.assertEqual(self.wanted(nimble_breastplate("Oog"), settled=True), ("Oog",))

    def test_both_questions_are_kept_apart_over_one_read(self):
        kept, row = equipscore.Kept(), nimble_breastplate("Mub")
        self.assertEqual(self.wanted(row, kept=kept), ("Oog",))
        self.assertEqual(self.wanted(row, kept=kept, settled=True), ())

    def test_fire_gear_set_pieces_and_unread_facts_are_special(self):
        plain = dict(nimble_breastplate("Mub"), fire_res=0, itemset=0)
        self.assertFalse(boundgear.special(plain))
        for change in ({"fire_res": 9}, {"itemset": 7}, {"fire_res": None}):
            with self.subTest(change):
                self.assertTrue(boundgear.special(dict(plain, **change)))


def route(name, taker, guid=5, alternates=()):
    return ROUTE(
        holder="Mub",
        taker=taker,
        guid=guid,
        entry=1,
        name=name,
        gain=9,
        family=False,
        fills_weakest=False,
        reason="",
        alternates=alternates,
    )


class TheItemLevelPassAsksToo(unittest.TestCase):
    def test_the_next_ranked_member_takes_what_the_first_would_not_wear(self):
        first = route("Band", "Oog", alternates=(route("Band", "Ruk"),))
        kept, notes = guildroute.settled([first], lambda name, guid: name == "Ruk")
        self.assertEqual([(r.taker, r.alternates) for r in kept], [("Ruk", ())])
        self.assertEqual(notes, ())

    def test_a_piece_nobody_would_wear_stays_and_is_named(self):
        kept, notes = guildroute.settled([route("Band", "Oog")], lambda *_: False)
        self.assertEqual(kept, ())
        self.assertEqual(notes, ("Band stays with Mub: Oog would not put it on",))


class TheBridgeReadsTheReceiver(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = import_bridge()

    def test_the_answer_is_the_receivers_bots_and_no_when_unread(self):
        thin, good = nimble_breastplate("Mub"), symbolic_breastplate("Mub")
        asked = []

        def gear(names):
            asked.append(list(names))
            return [old_breastplate("Oog"), thin, good]

        with (
            mock.patch.object(self.bridge, "_fetch_scored_gear", gear),
            mock.patch.object(self.bridge, "_fetch_wearers", return_value=ROWS[:1]),
            mock.patch.object(self.bridge, "_jev_item_book", return_value=None),
        ):
            wears = self.bridge._route_wearers(
                [route("x", "Oog", alternates=(route("x", "Ruk"),))]
            )
        self.assertEqual(asked, [["Mub", "Oog", "Ruk"]])
        self.assertTrue(wears("Oog", good["item_guid"]))
        self.assertFalse(wears("Oog", thin["item_guid"]))
        self.assertFalse(wears("Oog", 424242))
        self.assertFalse(wears("Ruk", good["item_guid"]))


if __name__ == "__main__":
    unittest.main()
