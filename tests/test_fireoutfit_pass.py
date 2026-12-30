"""The bridge's fire outfit pass, driven over SQLite with its own reads (#4750).

The gear reads need the world's item tables and are stood in for; the seats,
the raid's phase, the holds, the earlier orders and the writing are the
bridge's own. What is expected comes from the ticket: one order per seat and
evening, and nothing at all on a world without the module's table.
"""

import sqlite3
import unittest
from unittest import mock

import equipscore
import keep
from test_command_log_reads import Connection, as_sqlite
from test_fireoutfit import piece
from test_guildsocial_bridge import bridge

NOW = 1_000_000
HOUR = 3600


class Cursor:
    lastrowid = rowcount = 0

    def __init__(self, db):
        self.db = db

    def execute(self, sql, args=None):
        sql = as_sqlite(sql).replace(
            "TIMESTAMPDIFF(SECOND, e.created_at, NOW())", "NOW() - e.created_at"
        )
        sql = sql.replace(
            "TIMESTAMPDIFF(SECOND, created_at, NOW())", "NOW() - created_at"
        )
        if args is not None:  # the driver formats only a statement with values
            sql = sql.replace("%%", "%")
        try:
            done = self.db.execute(sql, tuple(args or ()))
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc):
                raise bridge.pymysql.err.MySQLError(1146, str(exc)) from exc
            raise
        self.lastrowid, self.rowcount = done.lastrowid, done.rowcount
        self.rows = [dict(row) for row in done.fetchall()]

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class OutfitCase(unittest.TestCase):
    """A world with one tank, Testbear, in a Molten Core raid that gathers."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.create_function("NOW", 0, lambda: NOW)
        self.db.executescript(
            "CREATE TABLE overseer_command (id INTEGER PRIMARY KEY, target_name, "
            "target_arg DEFAULT '', command, kind DEFAULT 'bot', source, "
            "status DEFAULT 'pending', detail DEFAULT '', created_at DEFAULT 1000000);"
            "CREATE TABLE characters (guid, name);"
            "CREATE TABLE character_inventory (guid, bag, slot, item);"
            "CREATE TABLE overseer_raid_seat (family, keyword, name, role, duty);"
            "CREATE TABLE overseer_dungeon_run_event "
            "(id INTEGER PRIMARY KEY, family, portal, kind, phase, created_at);"
            "CREATE TABLE overseer_keep (character_name, item_entry, item_guid);"
            "CREATE TABLE item_instance (guid, owner_guid, itemEntry);"
            "CREATE TABLE overseer_outfit_hold (owner_guid, name, family, pieces, "
            "former, hold_until, returning_gear DEFAULT 0);"
            "INSERT INTO characters VALUES (1, 'Testbear'), (2, 'Mendy');"
            "INSERT INTO character_inventory VALUES (1, 0, 0, 91), (1, 0, 23, 11);"
            "INSERT INTO overseer_raid_seat VALUES "
            "('Alpha', 'moltencore', 'Testbear', 'tank', 'main tank'),"
            "('Alpha', 'moltencore', 'Zappy', 'dps', 'caster'),"
            "('Alpha', 'ubrs', 'Mendy', 'healer', 'healer');"
        )
        self.phase("ASSEMBLE")
        self.queue = [
            {
                "id": 1,
                "family": "Alpha",
                "position": 1,
                "keyword": "moltencore",
                "status": "active",
                "active_seconds": 2 * HOUR,
            }
        ]
        self.gear = [piece(11, 1, 10), piece(91, 1, 0, equipment_slot=0)]
        self.patch(
            _connect=lambda: Connection(Cursor(self.db)),
            _fetch_queue_rows=lambda: self.queue,
            _fetch_shield_tanks=lambda names: set(),
            _fetch_wearers=lambda names: [{"name": n} for n in names],
            _fetch_scored_gear=lambda names, banked=False: [] if banked else self.gear,
            _KEEP=keep.Keep(bridge._fetch_keep, clock=lambda: 0.0),
            _OUTFIT_KEEP=keep.Keep(bridge._fetch_outfit_keep, clock=lambda: 0.0),
        )
        wearer = mock.patch.object(
            bridge.equipscore,
            "wearer_from_row",
            lambda row, tanks=(): equipscore.Wearer(row["name"], 11, 60),
        )
        wearer.start()
        self.addCleanup(wearer.stop)

    def patch(self, **values):
        for name, value in values.items():
            patcher = mock.patch.object(bridge, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def phase(self, phase, age=60):
        self.db.execute(
            "INSERT INTO overseer_dungeon_run_event "
            "(family, portal, kind, phase, created_at) VALUES (?, ?, ?, ?, ?)",
            ("Alpha", "moltencore", "phase", phase, NOW - age),
        )

    def hold(self, pieces="0:11", former="0:91"):
        self.db.execute(
            "INSERT INTO overseer_outfit_hold (owner_guid, name, pieces, former) "
            "VALUES (1, 'Testbear', ?, ?)",
            (pieces, former),
        )

    def answer(self, status, detail="", age=0):
        self.db.execute(
            "UPDATE overseer_command SET status = ?, detail = ?, created_at = ?",
            (status, detail, NOW - age),
        )

    def orders(self):
        return [
            tuple(row)
            for row in self.db.execute(
                "SELECT target_name, command, kind, source FROM overseer_command"
            )
        ]


ORDER = ("Testbear", "wear-outfit 0:11 for Alpha", "bot", "fire-outfit")


class ThePass(OutfitCase):
    def test_the_seat_is_told_once(self):
        self.assertEqual(1, bridge._fire_outfit_once())
        self.assertEqual([ORDER], self.orders())
        self.assertEqual(0, bridge._fire_outfit_once())
        self.answer("delivered")
        self.hold()
        self.assertEqual(0, bridge._fire_outfit_once())
        self.assertEqual([ORDER], self.orders())

    def test_a_refusal_in_combat_is_asked_again_later(self):
        bridge._fire_outfit_once()
        self.answer("error", "the character is in combat", age=30)
        self.assertEqual(0, bridge._fire_outfit_once())
        self.answer("error", "the character is in combat", age=HOUR)
        self.assertEqual(1, bridge._fire_outfit_once())
        self.assertEqual([ORDER, ORDER], self.orders())

    def test_the_latest_phase_decides(self):
        self.phase("RESTAGE", age=5)
        self.assertEqual(0, bridge._fire_outfit_once())
        self.assertEqual([], self.orders())

    def test_no_order_without_a_standing_molten_core_raid(self):
        for change in ({"status": "queued"}, {"keyword": "ubrs"}):
            with self.subTest(change=change):
                self.queue[0] = {**self.queue[0], **change}
                self.assertEqual(0, bridge._fire_outfit_once())
        self.assertEqual([], self.orders())

    def test_a_world_without_the_table_is_told_nothing(self):
        self.db.execute("DROP TABLE overseer_outfit_hold")
        self.patch(_log_changed=mock.Mock())
        self.assertEqual(0, bridge._fire_outfit_once())
        self.assertEqual([], self.orders())
        self.assertEqual(1, bridge._log_changed.call_count)
        # And the sale lists still answer, with nothing held.
        self.assertFalse(bridge._KEEP.blocks("Testbear", "guid:91"))
        self.assertFalse(bridge._KEEP.unread)

    def test_any_other_database_fault_is_not_hidden(self):
        self.db.execute("DROP TABLE overseer_raid_seat")
        with self.assertRaises(bridge.pymysql.err.MySQLError):
            bridge._fire_outfit_once()


if __name__ == "__main__":
    unittest.main()
