"""A raid's muster counts no shaman as a healer whose totems are not in its bags
(#4874): the bot engine lays them again and again, ahead of every heal.
Names here are invented.
"""

import dataclasses
import sqlite3
import unittest

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import raidmuster

    from test_raidmuster import Realm, bridge, mock, roster, seat, standing

EARTH, FIRE, WATER, AIR = 8071, 3599, 5394, 10595
DOOR = {"map": 0, "x": -7500.0, "y": -1000.0}


class WhoLacksTotems(unittest.TestCase):
    def lacks(self, knows, carries):
        return "Sha" in raidmuster.totemless({"Sha": set(knows)}, {"Sha": carries})

    def test_two_missing_keep_it_from_healing(self):
        self.assertTrue(self.lacks((EARTH, AIR), set()))
        self.assertTrue(self.lacks((EARTH, FIRE, AIR), {4}))

    def test_one_missing_does_not(self):
        self.assertFalse(self.lacks((EARTH, FIRE, WATER, AIR), {2, 4, 3}))
        self.assertFalse(self.lacks((AIR,), set()))

    def test_each_spell_asks_for_its_own_totem(self):
        for spell, category in ((EARTH, 2), (FIRE, 4), (WATER, 5), (AIR, 3)):
            with self.subTest(spell):
                other = AIR if spell != AIR else EARTH
                self.assertFalse(self.lacks((spell, other), {category}))
                wrong = {2, 3, 4, 5} - {
                    category,
                    raidmuster.TOTEM_SPELLS[other],
                }
                self.assertTrue(self.lacks((spell, other), wrong))

    def test_one_relic_stands_for_all_four(self):
        self.assertFalse(self.lacks((EARTH, FIRE, WATER, AIR), {21}))

    def test_who_carries_nothing_at_all_has_no_row(self):
        self.assertEqual(raidmuster.totemless({"Sha": {EARTH, AIR}}, {}), {"Sha"})
        self.assertEqual(raidmuster.totemless({}, {}), frozenset())


class TheMusterCountsWhoHeals(unittest.TestCase):
    def judge(self, **facts):
        sha = seat("Sha", "healer")
        sha = dataclasses.replace(sha, **facts)
        # While one is in a run the full raid is waited for, nine healers.
        away = seat("Gone", "dps", map_id=429, in_run=True)
        seats = [*roster(here_healers=8), sha, away]
        return raidmuster.evaluate("Zed", "moltencore", seats, DOOR, 0.0)

    def test_the_ninth_healer_must_be_one(self):
        self.assertTrue(self.judge().ready)
        self.assertNotIn("totems", self.judge().log_line)
        held = self.judge(no_totems=True)
        self.assertFalse(held.ready)
        self.assertIn("H 8/9", held.why)
        # It is still a seat of the raid, and the log says whom it means.
        self.assertIn("34/34 ready", held.why)
        self.assertTrue(held.log_line.endswith("no healer without totems: Sha"))

    def test_an_unread_one_is_not_said_to_lack_them(self):
        held = self.judge(totems_unread=True)
        self.assertFalse(held.ready)
        self.assertIn("H 8/9", held.why)
        self.assertTrue(held.log_line.endswith("; totems not read: Sha"))
        self.assertNotIn("without totems", held.log_line)


class _Bags(Realm):
    """A realm whose shamans and bags answer the two totem statements."""

    def __init__(self, names, *, bags=(), spells=(EARTH, AIR), shaman=True):
        cls = 7 if shaman else 5
        super().__init__({n: standing(**{"class": cls}) for n in names})
        db = self.db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute("ATTACH ':memory:' AS acore_world")
        db.executescript(
            "CREATE TABLE characters (guid, name, class);"
            "CREATE TABLE character_spell (guid, spell);"
            "CREATE TABLE character_inventory (guid, bag, slot, item);"
            "CREATE TABLE item_instance (guid, itemEntry);"
            "CREATE TABLE acore_world.item_template (entry, TotemCategory);"
            "INSERT INTO acore_world.item_template VALUES"
            " (5175, 2), (5178, 3), (5176, 4), (46978, 21), (1, 0);"
        )
        for guid, name in enumerate(names, 1):
            db.execute(
                "INSERT INTO characters VALUES (?, ?, ?)",
                (guid, name, cls),
            )
            db.executemany(
                "INSERT INTO character_spell VALUES (?, ?)", [(guid, s) for s in spells]
            )
            for n, (bag, slot, entry) in enumerate(bags, 100 * guid):
                item = {"worn bag": guid * 1000, "bank bag": guid * 1000 + 1}
                db.execute(
                    "INSERT INTO character_inventory VALUES (?, ?, ?, ?)",
                    (guid, item.get(bag, 0), slot, n),
                )
                db.execute("INSERT INTO item_instance VALUES (?, ?)", (n, entry))
            for slot, item in ((19, guid * 1000), (67, guid * 1000 + 1)):
                db.execute(
                    "INSERT INTO character_inventory VALUES (?, 0, ?, ?)",
                    (guid, slot, item),
                )

    def _answer(self, sql, args):
        if "c.class = 7" in sql:
            self.asked = sql
            found = self.db.execute(sql.replace("%s", "?"), args).fetchall()
            return [dict(row) for row in found]
        return super()._answer(sql, args)


class TheBridgeReadsTheBags(unittest.TestCase):
    def totems(self, role="healer", **facts):
        realm = _Bags(["Sha"], **facts)
        with mock.patch.object(bridge, "_connect", realm):
            (one,) = bridge._raid_muster_seats([(0, 0, "Sha", 0, role)], [])
        return not one.no_totems

    def test_what_is_worn_or_in_a_bag_counts(self):
        for where in ((0, 23), (0, 38), ("worn bag", 5)):
            with self.subTest(where):
                self.assertTrue(self.totems(bags=[(*where, 5175)]))
        self.assertTrue(self.totems(bags=[(0, 17, 46978)]))

    def test_what_lies_in_the_bank_does_not(self):
        for where in ((0, 39), (0, 66), ("bank bag", 5)):
            with self.subTest(where):
                lies = [(*where, 5175), (*where, 5178)]
                self.assertFalse(self.totems(bags=lies))

    def test_another_class_and_another_role_are_not_asked_for_totems(self):
        self.assertTrue(self.totems(shaman=False))
        self.assertTrue(self.totems(role="dps"))

    def test_a_shaman_who_could_not_be_read_is_no_healer_and_said_so(self):
        people = {"Sha": 7, "Pip": 5, "Dee": 7}
        realm = Realm({n: standing(**{"class": c}) for n, c in people.items()})
        realm.fails = ("character_spell cs",)
        roles = {"Sha": "healer", "Pip": "healer", "Dee": "dps"}
        rows = [(0, 0, name, 0, role) for name, role in roles.items()]
        with (
            mock.patch.object(bridge, "_connect", realm),
            self.assertLogs(bridge.log, "WARNING") as said,
        ):
            read = {s.name: s for s in bridge._raid_muster_seats(rows, [])}
        # Only the healing shaman is unread: a healer of another class counts.
        self.assertEqual([n for n, s in read.items() if s.totems_unread], ["Sha"])
        self.assertEqual([n for n, s in read.items() if s.no_totems], [])
        self.assertEqual([n for n, s in read.items() if s.heals], ["Pip"])
        self.assertIn("counts none of Sha", said.output[0])


if __name__ == "__main__":
    unittest.main()
