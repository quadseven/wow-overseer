"""A carried piece the gear drive would put on is never let go (#2381).

The guild's own judge weighs whole picks and may call a piece no upgrade that
the module's gear drive puts on over the worn one. While the drive has not put
it on yet, the loot policy shelved such a piece, and the relief at the bag
floor could sell it to a vendor. The case: a level 60 damage warrior wears a
leather breastplate and carries a plate one with a rolled bonus.
"""

from __future__ import annotations

import types
import unittest
from unittest import mock

import equipscore
import lootpolicy
from _stub_modules import PYMYSQL, fresh_import
from test_drive_verdict import BOOK, GRUG, enchants, ring

ARMS = "12294,12328,12330,12658,12664,12677,12697,12712,12785,12867,12963,16494"
FIGHTER = dict(GRUG, talent_spells=ARMS, target_tree="Arms", roster=True)


def chest(name, entry, guid, subclass, **kw):
    facts = dict(inventory_type=5, item_subclass=subclass, item_flags=0)
    facts.update(fire_res=0, itemset=0, bonding=2, instance_flags=0)
    facts.update(holder_class=1, disenchant_id=0, quest_needed=False, **kw)
    return ring(name, entry, guid, **facts)


LEATHER = chest(
    "Tombstone Breastplate", 13944, 11, 2,
    slot=4, level=62, req=57, armor=174, stats=((4, 10), (7, 10)),
    spellid_1=7598, spelltrigger_1=1,
)  # fmt: skip
PLATE = chest(
    "Lofty Breastplate", 14924, 12, 4,
    level=57, req=52, armor=543, quality=2,
    random_property_id=342, enchantments=enchants((1078,)),
)  # fmt: skip
WORSE = chest("Plain Vest", 99001, 13, 2, level=20, req=15, armor=40, quality=2)


class TheHolderWearsWhatTheDrivePutsOn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = type("Client", (), {"__init__": lambda self, *a, **k: None})
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def wanted(self, piece, wearers=(FIGHTER,)):
        with (
            mock.patch.object(
                self.bridge, "_fetch_scored_gear", return_value=[LEATHER, piece]
            ),
            mock.patch.object(
                self.bridge, "_guild_wearers", return_value=(list(wearers), [LEATHER])
            ),
            mock.patch.object(self.bridge, "_jev_item_book", return_value=BOOK),
        ):
            return self.bridge._rare_wanted_by("Grug", piece)

    def relief(self, piece, wanted):
        verdict = lootpolicy.decide(piece, frozenset({1}), upgrade=lambda _r: wanted)
        return lootpolicy.floor_relief_allows(
            verdict, piece, "Grug", free_slots=0, waited_seconds=1e6
        )

    def test_the_case_is_one_the_two_judges_differ_on(self):
        drive = equipscore.drive_verdicts([FIGHTER], [LEATHER, PLATE], ["Grug"], BOOK)
        self.assertEqual(drive["Grug"][14924], equipscore.DRIVE_WEAR)
        self.assertEqual(equipscore.wanted_by(PLATE, [FIGHTER], [LEATHER], BOOK), ())

    def test_the_plate_piece_stays_for_its_holder(self):
        self.assertEqual(self.wanted(PLATE), ("Grug",))

    def test_a_member_the_drive_does_not_dress_goes_by_the_guilds_judge(self):
        self.assertEqual(self.wanted(PLATE, [dict(FIGHTER, roster=False)]), ())

    def test_full_bags_do_not_sell_it(self):
        self.assertFalse(self.relief(PLATE, self.wanted(PLATE)))

    def test_a_piece_the_drive_leaves_is_still_let_go(self):
        self.assertEqual(self.wanted(WORSE), ())
        self.assertTrue(self.relief(WORSE, self.wanted(WORSE)))

    def test_the_holder_is_named_once(self):
        with mock.patch.object(
            self.bridge.equipscore, "wanted_by", return_value=("Grug", "Zug")
        ):
            self.assertEqual(self.wanted(PLATE), ("Grug", "Zug"))

    def test_names_stay_in_order_beside_a_guildmate(self):
        with mock.patch.object(
            self.bridge.equipscore, "wanted_by", return_value=("Bork", "Zug")
        ):
            self.assertEqual(self.wanted(PLATE), ("Bork", "Grug", "Zug"))


if __name__ == "__main__":
    unittest.main()
