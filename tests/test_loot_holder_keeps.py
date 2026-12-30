"""The loot policy and the module's gear drive agree on the holder (#2381).

The policy kept a carried piece as "an upgrade for" its holder by the guild's
own judge, while the module's gear drive had settled that the holder keeps what
it wears. Nobody puts such a piece on and nothing lets it go. The rows are the
fixture rows of test_drive_verdict: the Seal scores under both worn rings.
"""

from __future__ import annotations

import types
import unittest
from unittest import mock

import equipscore
from _stub_modules import PYMYSQL, fresh_import
from test_drive_verdict import ARCHAEDIC, BOOK, NAGLERING, SEAL
from test_drive_verdict import GRUG as MEMBER

GRUG = dict(MEMBER, roster=True)
SEAL = dict(SEAL, fire_res=0, itemset=0)
BETTER = dict(SEAL, item_guid=7, item_level=80, stat_value1=60)


class TheHolderIsJudgedByTheDrive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = type("Client", (), {"__init__": lambda self, *a, **k: None})
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def wanted(self, piece, named, wearers=(GRUG,), holder="Grug"):
        """`_rare_wanted_by` with the guild's judge answering `named`."""
        rows = [ARCHAEDIC, NAGLERING, piece]
        with (
            mock.patch.object(self.bridge, "_fetch_scored_gear", return_value=rows),
            mock.patch.object(
                self.bridge, "_guild_wearers", return_value=(list(wearers), rows[:2])
            ),
            mock.patch.object(self.bridge, "_jev_item_book", return_value=BOOK),
            mock.patch.object(
                self.bridge.equipscore, "wanted_by", return_value=tuple(named)
            ),
        ):
            return self.bridge._rare_wanted_by(holder, piece)

    def test_a_piece_the_drive_declines_is_no_upgrade_for_its_holder(self):
        self.assertEqual(self.wanted(SEAL, ["Grug"]), ())

    def test_a_guildmate_it_upgrades_still_counts(self):
        self.assertEqual(self.wanted(SEAL, ["Grug", "Zug"]), ("Zug",))

    def test_a_piece_the_drive_puts_on_is_kept(self):
        self.assertEqual(self.wanted(BETTER, ["Grug"]), ("Grug",))

    def test_only_a_settled_no_lets_go(self):
        for verdict in (equipscore.DRIVE_UNDECIDED, equipscore.DRIVE_REFUSED):
            with (
                self.subTest(verdict),
                mock.patch.object(
                    self.bridge.equipscore, "drive_verdict", return_value=(verdict, "")
                ),
            ):
                self.assertEqual(self.wanted(SEAL, ["Grug"]), ("Grug",))

    def test_a_piece_with_fire_resistance_stays_for_the_fire_set(self):
        self.assertEqual(self.wanted(dict(SEAL, fire_res=10), ["Grug"]), ("Grug",))

    def test_a_piece_with_an_unread_fact_stays(self):
        self.assertEqual(self.wanted(dict(SEAL, itemset=None), ["Grug"]), ("Grug",))

    def test_a_piece_of_an_item_set_stays(self):
        self.assertEqual(self.wanted(dict(SEAL, itemset=189), ["Grug"]), ("Grug",))

    def test_the_best_piece_for_another_role_stays(self):
        """Settled against for the tank, but the same warrior's damage spec
        would put it on."""
        strong = dict(SEAL, item_guid=8, random_property_id=0, item_level=1)
        strong.update(stat_type1=4, stat_value1=40)
        with mock.patch.object(
            self.bridge.equipscore,
            "drive_verdict",
            return_value=(equipscore.DRIVE_KEEP, ""),
        ):
            self.assertEqual(self.wanted(strong, ["Grug"]), ("Grug",))
            weak = dict(strong, stat_type1=6, stat_value1=1)
            self.assertEqual(self.wanted(weak, ["Grug"]), ())

    def test_a_holder_the_drive_cannot_judge_is_kept(self):
        self.assertEqual(
            self.wanted(SEAL, ["Grug"], wearers=[dict(GRUG, name="Zug")]), ("Grug",)
        )

    def test_a_holder_the_drive_does_not_dress_is_kept(self):
        """The drive dresses the enabled roster alone. The equip pass dresses
        every other guild member by the guild's judge, whose word stands."""
        for wearer in (dict(GRUG, roster=False), MEMBER):
            with self.subTest(roster=wearer.get("roster")):
                self.assertEqual(self.wanted(SEAL, ["Grug"], [wearer]), ("Grug",))

    def test_the_guild_read_marks_the_enabled_roster(self):
        rows = [dict(MEMBER), dict(MEMBER, name="Zug")]
        with (
            mock.patch.object(
                self.bridge,
                "_fetch_guild_members",
                return_value=[{"name": r["name"], "guild": "Cave"} for r in rows],
            ),
            mock.patch.object(self.bridge, "_fetch_scored_gear", return_value=[]),
            mock.patch.object(self.bridge, "_fetch_wearers", return_value=rows),
            mock.patch.object(
                self.bridge, "_fetch_enabled_roster_names", return_value=["Grug"]
            ),
            mock.patch.dict(self.bridge._RARE_WEARERS_READ, clear=True),
        ):
            wearers, _worn = self.bridge._guild_wearers()
        self.assertEqual(
            {w["name"]: w["roster"] for w in wearers}, {"Grug": True, "Zug": False}
        )


if __name__ == "__main__":
    unittest.main()
