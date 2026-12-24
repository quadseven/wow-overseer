"""A roster that could not be read is not a short guild (#4583).

MySQL 1054 and 1146 used to become an empty name set, then the protected
family, then a warrior-only class set kept for five minutes. Priest cloth
then looked unwearable and was disenchanted. An unread roster is not that
set. Outside a plan the failure is not remembered, so the next request reads
again. Inside one plan the failure stays in that plan's box only. A list
that was read, including a successful empty one, is kept as it is today.
"""

from __future__ import annotations

import pathlib
import sys
import traceback
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import lootpolicy  # noqa: E402

PRIEST = 5
WARRIOR = 1
HOLDER = "Og"
GUID = 7001
LINE = "roster unread: holder=%s guid=%d verdict=%s"


def import_bridge():
    discord = types.ModuleType("discord")
    discord.Client = object
    return fresh_import("bridge", discord=discord, pymysql=PYMYSQL)


def priest_cloth():
    """Unbound green cloth legs only a priest may wear.

    Vendor price 500 copper and no auction quote: the estimate is four
    times the vendor price, under the trash ceiling. A qualified enchanter
    then disenchants it when the guild is read as warriors only.
    """
    return {
        "item_guid": GUID,
        "entry": 7001,
        "name": "Test Pants",
        "quality": 2,
        "item_class": 4,
        "subclass": 1,
        "inventory_type": 7,
        "required_level": 30,
        "item_level": 30,
        "allowable_class": 1 << (PRIEST - 1),
        "bonding": 2,
        "instance_flags": 0,
        "holder_class": PRIEST,
        "holder_level": 60,
        "disenchant_id": 7,
        "disenchant_skill": 1,
        "sell_price": 500,
        "quest_needed": 0,
        "holder": HOLDER,
    }


class Cursor:
    def __init__(self, case):
        self.case = case
        self.sql = ""
        self.params = ()

    def execute(self, sql, params=()):
        self.sql = sql
        self.params = params or ()
        self.case.sql.append(sql)
        roster = "SELECT name FROM overseer_roster WHERE family" in sql
        classes = "AS class_id" in sql
        if roster and self.case.broken is not None:
            self._fail(self.case.broken)
        if classes and self.case.class_broken is not None:
            self._fail(self.case.class_broken)

    def _fail(self, broken):
        raise self.case.bridge.pymysql.err.ProgrammingError(broken, "unread roster")

    def fetchall(self):
        if "SELECT name FROM overseer_roster WHERE family" in self.sql:
            return list(self.case.roster)
        if "AS class_id" in self.sql:
            asked = {str(p) for p in self.params}
            return [row for row in self.case.classes if str(row["name"]) in asked]
        if "s.skill = 333" in self.sql:
            return [{"name": "Ana", "skill": 300}]
        if "SellPrice" in self.sql and "item_guid" in self.sql:
            return [dict(self.case.piece)]
        return []

    def fetchone(self):
        rows = self.fetchall()
        return rows[0] if rows else None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Conn:
    def __init__(self, case):
        self.case = case

    def cursor(self):
        return Cursor(self.case)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TheUnreadRoster(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = import_bridge()

    def setUp(self):
        self.bridge._EPIC_CLASSES_READ.clear()
        self.bridge._RARE_WEARERS_READ.clear()
        self.bridge._CARRIED_COPIES_READ.clear()
        self.sql = []
        self.broken = None
        self.class_broken = None
        self.piece = priest_cloth()
        self.roster = [{"name": "Priest"}]
        self.classes = [
            {"name": "Priest", "class_id": PRIEST, "guild": 1},
            {"name": "Tug", "class_id": WARRIOR, "guild": 1},
        ]
        self.protected_calls = 0
        self.clock = [1000.0]
        self._patches = [
            mock.patch.object(self.bridge, "_connect", side_effect=lambda: Conn(self)),
            mock.patch.object(
                self.bridge,
                "_protected_guids",
                side_effect=self._protected,
            ),
            mock.patch.object(
                self.bridge.time,
                "monotonic",
                side_effect=lambda: self.clock[0],
            ),
        ]
        for patch in self._patches:
            patch.start()
            self.addCleanup(patch.stop)

    def _protected(self):
        self.protected_calls += 1
        return {1: "Tug"}

    def roster_queries(self):
        needle = "SELECT name FROM overseer_roster WHERE family"
        return [sql for sql in self.sql if needle in sql]

    def gate(self, kind):
        return self.bridge._loot_policy_blocks(HOLDER, "guid:%d" % GUID, kind)

    def unread_logs(self, info):
        return [
            call for call in info.call_args_list if call.args and call.args[0] == LINE
        ]

    def test_a_missing_column_holds_and_the_gate_refuses(self):
        self.broken = 1054
        with mock.patch.object(self.bridge.log, "info") as info:
            blocked = [self.gate(kind) for kind in ("sell", "disenchant", "destroy")]
        for verdict in blocked:
            self.assertIsNotNone(verdict)
            self.assertEqual(verdict.route, lootpolicy.HOLD)
            self.assertIn("could not be read", verdict.why)
        self.assertEqual(
            self.unread_logs(info),
            [mock.call(LINE, HOLDER, GUID, lootpolicy.HOLD)] * 3,
        )
        self.assertNotIn("at", self.bridge._EPIC_CLASSES_READ)
        self.assertNotIn("unread_at", self.bridge._EPIC_CLASSES_READ)
        self.assertFalse(hasattr(self.bridge, "_EPIC_CLASSES_UNREAD_SECONDS"))
        self.assertEqual(self.protected_calls, 0)
        self.assertEqual(len(self.roster_queries()), 3)
        self.bridge._guild_classes()
        self.assertEqual(len(self.roster_queries()), 4)

    def test_a_missing_table_holds_the_same_way(self):
        self.broken = 1146
        with mock.patch.object(self.bridge.log, "info") as info:
            for kind in ("sell", "disenchant", "destroy"):
                verdict = self.gate(kind)
                self.assertIsNotNone(verdict)
                self.assertEqual(verdict.route, lootpolicy.HOLD)
        self.assertEqual(len(self.unread_logs(info)), 3)
        self.assertNotIn("at", self.bridge._EPIC_CLASSES_READ)
        self.assertEqual(self.protected_calls, 0)
        seen = len(self.roster_queries())
        self.bridge._guild_classes()
        self.assertEqual(len(self.roster_queries()), seen + 1)

    def test_a_failed_class_query_is_not_remembered(self):
        self.class_broken = 1054
        verdict = self.gate("disenchant")
        self.assertIsNotNone(verdict)
        self.assertEqual(verdict.route, lootpolicy.HOLD)
        self.assertNotIn("at", self.bridge._EPIC_CLASSES_READ)
        seen = len(self.sql)
        self.bridge._guild_classes()
        self.assertGreater(len(self.sql), seen)

    def test_an_expired_cache_holds_and_is_not_refreshed(self):
        self.bridge._EPIC_CLASSES_READ.update(
            at=self.clock[0] - 300, classes=frozenset({WARRIOR})
        )
        self.broken = 1054
        verdict = self.gate("disenchant")
        self.assertIsNotNone(verdict)
        self.assertEqual(verdict.route, lootpolicy.HOLD)
        self.assertEqual(self.bridge._EPIC_CLASSES_READ.get("at"), self.clock[0] - 300)
        self.assertNotIn("unread_at", self.bridge._EPIC_CLASSES_READ)
        seen = len(self.roster_queries())
        self.bridge._guild_classes()
        self.assertEqual(len(self.roster_queries()), seen + 1)

    def test_a_good_read_one_second_later_is_an_upgrade(self):
        self.broken = 1054
        held = self.gate("disenchant")
        self.assertEqual(held.route, lootpolicy.HOLD)
        self.clock[0] += 1
        self.broken = None
        with mock.patch.object(
            self.bridge, "_rare_wanted_by", return_value=("Priest",)
        ):
            for kind in ("sell", "disenchant", "destroy"):
                verdict = self.gate(kind)
                self.assertIsNotNone(verdict)
                self.assertEqual(verdict.route, lootpolicy.UPGRADE)

    def test_a_complete_roster_twice_inside_five_minutes_queries_once(self):
        classes = self.bridge._guild_classes()
        self.assertEqual(classes, frozenset({WARRIOR, PRIEST}))
        self.assertFalse(getattr(classes, "unread", False))
        seen = len(self.roster_queries())
        self.assertEqual(seen, 1)
        self.clock[0] += 299
        self.assertEqual(self.bridge._guild_classes(), classes)
        self.assertEqual(len(self.roster_queries()), seen)

    def test_five_hundred_asks_in_one_plan_query_once(self):
        self.broken = 1054
        with self.bridge._PlanReads():
            for _ in range(500):
                classes = self.bridge._guild_classes()
                self.assertTrue(getattr(classes, "unread", False))
                self.assertEqual(classes, frozenset())
        self.assertEqual(len(self.roster_queries()), 1)
        self.assertEqual(self.protected_calls, 0)
        self.assertNotIn("at", self.bridge._EPIC_CLASSES_READ)
        self.bridge._guild_classes()
        self.assertEqual(len(self.roster_queries()), 2)

    def test_the_log_line_is_once_per_piece_inside_one_plan(self):
        self.broken = 1054
        with self.bridge._PlanReads():
            with mock.patch.object(self.bridge.log, "info") as info:
                for kind in ("sell", "disenchant", "destroy"):
                    verdict = self.gate(kind)
                    self.assertEqual(verdict.route, lootpolicy.HOLD)
        self.assertEqual(
            self.unread_logs(info),
            [mock.call(LINE, HOLDER, GUID, lootpolicy.HOLD)],
        )
        self.assertEqual(len(self.roster_queries()), 1)

    def test_a_failed_wearer_read_stores_nothing(self):
        self.broken = 1054
        with self.assertRaises(self.bridge.pymysql.err.ProgrammingError):
            self.bridge._guild_wearers()
        self.assertEqual(self.bridge._RARE_WEARERS_READ, {})

    def test_a_guild_that_was_read_and_is_empty_is_not_unread(self):
        self.roster = []
        self.bridge._protected_guids.side_effect = lambda: {}
        classes = self.bridge._guild_classes()
        self.assertEqual(classes, frozenset())
        self.assertFalse(getattr(classes, "unread", False))
        self.assertIn("at", self.bridge._EPIC_CLASSES_READ)
        seen = len(self.roster_queries())
        self.clock[0] += 10
        with mock.patch.object(self.bridge.log, "info") as info:
            verdict = self.bridge._policy_verdict(HOLDER, self.piece, classes)
        self.assertEqual(len(self.roster_queries()), seen)
        self.assertEqual(self.unread_logs(info), [])
        self.assertEqual(verdict.route, lootpolicy.HOLD)

    def test_a_bound_piece_does_not_log_roster_unread(self):
        self.broken = 1054
        classes = self.bridge._guild_classes()
        self.assertTrue(getattr(classes, "unread", False))
        row = dict(self.piece, instance_flags=1)
        with mock.patch.object(self.bridge.log, "info") as info:
            self.bridge._policy_verdict(HOLDER, row, classes)
        self.assertEqual(self.unread_logs(info), [])

    def test_gray_unbound_equipment_does_not_log_roster_unread(self):
        """Junk is decided before the classes are asked. Gray unbound
        equipment stays VENDOR, and an unread roster writes no line."""
        self.broken = 1054
        row = dict(self.piece, quality=0)
        classes = self.bridge._guild_classes()
        self.assertTrue(getattr(classes, "unread", False))
        self.assertTrue(lootpolicy.is_junk(row))
        self.assertFalse(lootpolicy.is_bound(row))
        with mock.patch.object(self.bridge.log, "info") as info:
            verdict = self.bridge._policy_verdict(HOLDER, row, classes)
            refusal = self.bridge._policy_refusal(HOLDER, row, classes, "sell")
        self.assertEqual(verdict.route, lootpolicy.VENDOR)
        self.assertEqual(verdict.why, "gray or junk")
        self.assertIsNone(refusal)
        self.assertEqual(self.unread_logs(info), [])

    def test_failed_wearer_traceback_stops_growing_after_second_piece(self):
        """Replaying the same error must drop the previous piece's frames."""
        self.broken = 1054
        pieces = [
            dict(self.piece, item_guid=GUID + n, instance_flags=1) for n in range(500)
        ]
        with (
            self.bridge._PlanReads(),
            mock.patch.object(self.bridge.log, "exception") as logged,
            mock.patch.object(self.bridge, "_fetch_scored_gear", return_value=pieces),
        ):
            cache = self.bridge._plan_cache()
            for count, piece in enumerate(pieces, start=1):
                self.assertIsNone(self.bridge._rare_wanted_by(HOLDER, piece))
                if count == 2:
                    error = cache["wearers_failed"]
                    second_depth = len(traceback.extract_tb(error.__traceback__))
            self.assertIs(cache["wearers_failed"], error)
            self.assertLessEqual(
                len(traceback.extract_tb(error.__traceback__)), second_depth
            )
            logged.assert_called_once()

    def test_five_hundred_bound_pieces_ask_the_wearers_once(self):
        """One plan remembers a failed wearer read. Five hundred bound
        wearable pieces ask the roster twice, once for the classes and
        once for the wearers. Each stays HOLD. The exception is logged
        once. Outside the plan the next request reads again."""
        self.broken = 1054
        self.piece["instance_flags"] = 1
        facts = {n: dict(self.piece, item_guid=n) for n in range(GUID, GUID + 500)}

        def gear(names):
            if HOLDER in names:
                return list(facts.values())
            return []

        with mock.patch.object(self.bridge, "_fetch_scored_gear", side_effect=gear):
            with self.bridge._PlanReads():
                cache = self.bridge._plan_cache()
                cache["facts"] = facts
                cache["facts_asked"] = set(facts)
                with mock.patch.object(self.bridge.log, "exception") as logged:
                    routes = {self.bridge._loot_route(HOLDER, n) for n in facts}
            self.assertEqual(routes, {lootpolicy.HOLD})
            self.assertEqual(len(self.roster_queries()), 2)
            self.assertEqual(self.bridge._RARE_WEARERS_READ, {})
            rare = [
                call
                for call in logged.call_args_list
                if call.args and str(call.args[0]).startswith("rare keep:")
            ]
            self.assertEqual(len(rare), 1)
            with self.assertRaises(self.bridge.pymysql.err.ProgrammingError):
                self.bridge._guild_wearers()
            self.assertEqual(len(self.roster_queries()), 3)


if __name__ == "__main__":
    unittest.main()
