"""The Lineup tab's gear table, and the game frames it opens for a guildmate.

The operator could not see how the guild's members were geared: the Armory
draws one character at a time and its guild sections are a list of names.
guildgear.py turns one read of every family-guild member's worn items into a
row each; the page draws them as one sortable table, and a row opens the same
frames (bags, bank, guild bank, character, social, quest log) a Watch tile
does. The frames' endpoints now answer for a member of a family guild, and
still for nobody else.
"""

import logging
import pathlib
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import armory
    import guildgear
    import map_server
    from tests.test_vclient import get, realm_of

map_server.log.propagate = False
map_server.log.addHandler(logging.NullHandler())

HERE = pathlib.Path(__file__).resolve().parent.parent


def worn(name, slot, ilvl, item="", **kw):
    row = {
        "guild_name": "Cave",
        "name": name,
        "level": 35,
        "class_id": 8,
        "money": 99342,
        "online": True,
        "life": "alive",
        "talent_spells": None,
        "slot": slot,
        "item_level": ilvl,
        "item_name": item or "piece",
        "item_entry": 1000 + (slot or 0),
    }
    row.update(kw)
    return row


class TheRows(unittest.TestCase):
    def test_a_mage_with_no_main_hand_is_flagged_and_sorted_first(self):
        rows = [worn("Mage", s, 20 + s) for s in (3, 4, 7, 9, 10, 11, 14, 16)]
        rows += [worn("Warrior", s, 30, class_id=1) for s in range(19)]
        out = guildgear.members_from_rows(rows)
        self.assertEqual([m["name"] for m in out], ["Mage", "Warrior"])
        mage = out[0]
        # The shirt (slot 3) is cosmetic: 7 of 17 worn, 10 empty.
        self.assertEqual((mage["worn"], mage["of"], mage["empty"]), (7, 17, 10))
        self.assertFalse(mage["weapon"])
        self.assertEqual(mage["flags"], ["no weapon", "10 empty"])
        self.assertIn("main hand", mage["empty_slots"])
        self.assertEqual(mage["weakest"]["slot"], "chest")
        # The entry rides along, so the page's tooltip can read the item.
        self.assertEqual(mage["weakest"]["entry"], 1004)
        self.assertEqual(
            mage["avg_item_level"],
            round(sum(20 + s for s in (4, 7, 9, 10, 11, 14, 16)) / 7, 1),
        )
        self.assertEqual(mage["gold"]["text"], "9g 93s 42c")
        self.assertEqual(mage["class"], "Mage")
        warrior = out[1]
        self.assertTrue(warrior["weapon"])
        self.assertEqual(
            (warrior["worn"], warrior["empty"], warrior["flags"]), (17, 0, [])
        )

    def test_a_flagged_level_thirty_five_sorts_above_a_bare_level_four(self):
        rows = [worn("Low", 15, 2, level=4)]
        rows += [worn("Og", s, 20) for s in (4, 7, 9, 10, 11, 14, 16)]
        out = guildgear.members_from_rows(rows)
        self.assertEqual([m["name"] for m in out], ["Og", "Low"])

    def test_empty_slots_are_flagged_only_from_level_twenty(self):
        low = [worn("Low", 15, 5, level=12)]
        (m,) = guildgear.members_from_rows(low)
        self.assertEqual((m["empty"], m["flags"]), (16, []))

    def test_a_member_wearing_nothing_still_has_a_row_and_death_shows(self):
        rows = [worn("Naked", None, None, life="dead")]
        (m,) = guildgear.members_from_rows(rows)
        self.assertEqual((m["worn"], m["empty"], m["presence"]), (0, 17, "dead"))
        self.assertIsNone(m["weakest"])
        self.assertEqual(m["avg_item_level"], 0.0)

    def test_the_weakest_verdict_is_the_armorys_one_threshold(self):
        # #3372: the Members card reads the same flagged verdict the member
        # page does (armory.weakest_payload), not a second gap of its own.
        rows = [worn("Tank", s, 58, class_id=1, level=60) for s in range(19)]
        rows = [r for r in rows if r["slot"] != 15] + [
            worn("Tank", 15, 30, class_id=1, level=60)
        ]
        (m,) = guildgear.members_from_rows(rows)
        verdict = m["weakest_verdict"]
        self.assertTrue(verdict["flagged"])
        self.assertEqual((verdict["slot"], verdict["item_level"]), ("main hand", 30))
        self.assertGreaterEqual(verdict["shortfall"], armory.WEAKEST_FLAG)

    def test_a_slot_a_little_behind_is_not_flagged(self):
        rows = [worn("Even", s, 55, class_id=1, level=60) for s in range(19)]
        (m,) = guildgear.members_from_rows(rows)
        self.assertFalse(m["weakest_verdict"]["flagged"])
        # Nothing behind its level at all: no verdict, so no badge.
        level = [worn("Ahead", s, 50, class_id=1) for s in range(19)]
        (m,) = guildgear.members_from_rows(level)
        self.assertIsNone(m["weakest_verdict"])

    def test_no_class_read_has_no_verdict(self):
        (m,) = guildgear.members_from_rows([worn("Nobody", 4, 10, class_id=None)])
        self.assertIsNone(m["weakest_verdict"])

    def test_both_guilds_come_back_in_name_order(self):
        rows = [worn("A", 15, 10), worn("B", 15, 10, guild_name="Bonkers")]
        p = guildgear.build(rows)
        self.assertEqual([g["name"] for g in p["guilds"]], ["Bonkers", "Cave"])
        self.assertEqual(p["slots"], 17)


class TheEndpoints(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(
            map_server, "FAMILIES", realm_of(guildmates=["Guildie"])
        )
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_gear_table_endpoint(self):
        rows = [worn("Og", 4, 16)]
        with mock.patch.object(map_server, "_fetch_guild_gear", return_value=rows):
            h = get("/api/guildgear")
        self.assertEqual(h.code, 200)
        self.assertEqual(h.payload["guilds"][0]["members"][0]["name"], "Og")

    def test_a_guildmate_gets_every_frame(self):
        inv = {"rows": [], "money": 100}
        gb = {"guild": None, "tab_rows": [], "item_rows": []}
        with (
            mock.patch.object(map_server, "_fetch_client_inventory", return_value=inv),
            mock.patch.object(map_server, "_fetch_client_guild_bank", return_value=gb),
            mock.patch.object(map_server, "_fetch_questlog", return_value={}),
            mock.patch.object(
                map_server.questlog,
                "build_questlog",
                return_value={"members": [{"name": "Guildie"}]},
            ),
        ):
            for frame in ("bags", "bank", "guildbank", "quests"):
                h = get("/api/client/%s?name=Guildie" % frame)
                self.assertEqual(h.code, 200, frame)
                self.assertEqual(h.payload["name"], "Guildie")
                self.assertEqual(h.payload["family_key"], "")
            self.assertEqual(
                get("/api/client/quests?name=Guildie").payload["member"],
                {"name": "Guildie"},
            )

    def test_a_stranger_still_gets_nothing(self):
        with mock.patch.object(map_server, "_fetch_client_inventory") as inv:
            for frame in ("bags", "quests"):
                self.assertEqual(get("/api/client/%s?name=Stranger" % frame).code, 404)
            inv.assert_not_called()


class ThePage(unittest.TestCase):
    def test_the_read_carries_each_worn_items_entry(self):
        self.assertIn("it.entry AS item_entry", map_server._GUILD_GEAR)


if __name__ == "__main__":
    unittest.main()
