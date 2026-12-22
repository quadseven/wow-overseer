"""The give read and the refused mail read find their rows by index (#4473).

Both asked the command log by `created_at`, which no index on their kind
carries, so each looked up every row of its kind that was ever written. They
now also bound `updated_at`, the last column of idx_kind_status_updated.

The bridge's own reads run here over SQLite, on a table with that index. The
expected answers come from the rules the reads state: a day of gives whatever
their status, a pending one too, and the letters refused since their holder's
last logout (#2402). Times are Unix seconds.
"""

import re
import sqlite3
import unittest
from unittest import mock

import modsource
from test_guildsocial_bridge import bridge

HOUR = 3600
DAY = 24 * HOUR
NOW = 1_000 * DAY
REFUSED = '{"reason":"no mail with that id"}'


def as_sqlite(sql):
    """The bridge's MySQL in SQLite's words."""
    sql = sql.replace("INTERVAL %s HOUR", "%s * 3600")
    sql = sql.replace("INTERVAL 30 DAY", str(30 * DAY))
    return sql.replace("%s", "?")


class Cursor:
    """A cursor that takes the driver's placeholders and keeps each plan."""

    def __init__(self, db):
        self.db = db
        self.plans = []

    def execute(self, sql, args=()):
        sql, args = as_sqlite(sql), tuple(args)
        plan = self.db.execute("EXPLAIN QUERY PLAN " + sql, args).fetchall()
        self.plans.append(" | ".join(row["detail"] for row in plan))
        self.rows = self.db.execute(sql, args).fetchall()

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Connection:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class LogCase(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.create_function("NOW", 0, lambda: NOW)
        self.db.create_function("UNIX_TIMESTAMP", 1, lambda at: at)
        self.db.create_function("FROM_UNIXTIME", 1, lambda at: at)
        self.db.executescript(
            "CREATE TABLE overseer_command (id INTEGER PRIMARY KEY, target_name, "
            "target_arg DEFAULT '', command DEFAULT '', kind, status, "
            "detail DEFAULT '', result, created_at INTEGER, updated_at INTEGER);"
            "CREATE INDEX idx_kind_status_updated "
            "ON overseer_command (kind, status, updated_at);"
            "CREATE TABLE characters (name PRIMARY KEY, logout_time INTEGER);"
        )
        self.cursor = Cursor(self.db)

    def add(self, kind, holder, status, created, updated=None, **columns):
        row = dict(
            kind=kind,
            target_name=holder,
            status=status,
            created_at=created,
            updated_at=created if updated is None else updated,
            **columns,
        )
        self.db.execute(
            f"INSERT INTO overseer_command ({', '.join(row)}) "  # noqa: S608 - column names from this file
            f"VALUES ({', '.join('?' * len(row))})",
            tuple(row.values()),
        )


def command_statuses():
    """Every value of overseer_command.status, from the module's own SQL."""
    found = set()
    for path in modsource.glob(modsource.SQL_DIR, "*.sql"):
        for values in re.findall(
            r"ALTER TABLE `overseer_command`\s+MODIFY COLUMN `status`\s+ENUM\(([^)]*)\)",
            modsource.read(path),
        ):
            found |= set(re.findall(r"'(\w+)'", values))
    return found


class TheGiveRead(LogCase):
    def attempts(self, hours=24):
        with mock.patch.object(bridge, "_connect", lambda: Connection(self.cursor)):
            return bridge._give_attempts(hours)

    def test_a_give_of_every_status_the_column_can_hold_is_read(self):
        statuses = command_statuses()
        # The two the first migration of the command outcome is named for.
        self.assertLessEqual({"applied", "unchanged"}, statuses)
        for status in statuses:
            self.add("give", "Uzza", status, NOW - HOUR, target_arg="Zork")
        self.assertEqual({a.status for a in self.attempts()}, statuses)

    def test_the_window_is_the_time_of_asking_not_of_answering(self):
        self.add("give", "Uzza", "error", NOW - 23 * HOUR, detail="inside")
        self.add("give", "Uzza", "error", NOW - 25 * HOUR, detail="outside")
        self.add("give", "Uzza", "error", NOW - 25 * HOUR, NOW - HOUR, detail="late")
        self.assertEqual([a.detail for a in self.attempts()], ["inside"])

    def test_another_kind_is_not_read(self):
        self.add("mail", "Uzza", "error", NOW - HOUR)
        self.assertEqual(self.attempts(), [])

    def test_the_window_is_found_in_the_index(self):
        self.attempts()
        (plan,) = self.cursor.plans
        self.assertIn(
            "idx_kind_status_updated (kind=? AND status=? AND updated_at>?)", plan
        )


class TheRefusedMailRead(LogCase):
    def logout(self, name, at):
        self.db.execute("INSERT INTO characters VALUES (?, ?)", (name, at))

    def refuse(self, holder, mail_id, created, updated=None, result=REFUSED):
        self.add(
            "mail",
            holder,
            "error",
            created,
            updated,
            command=f"take-item mail:{mail_id} item:1",
            result=result,
        )

    def unloaded(self, *names):
        marks = ",".join(["%s"] * len(names))
        return bridge._unloaded_mail(self.cursor, list(names), marks)

    def test_only_a_refusal_since_the_last_logout_counts(self):
        self.logout("Uzza", NOW - 5 * HOUR)
        self.refuse("Uzza", 1, NOW - 6 * HOUR)
        self.refuse("Uzza", 2, NOW - 5 * HOUR)
        self.refuse("Uzza", 3, NOW - 4 * HOUR, NOW - 3 * HOUR)
        self.refuse("Uzza", 4, NOW - 4 * HOUR, result='{"reason":"bags are full"}')
        self.assertEqual(self.unloaded("Uzza"), {("Uzza", 2), ("Uzza", 3)})

    def test_each_holder_is_judged_by_its_own_logout(self):
        """The holder with the older logout keeps its older refusal, whichever
        order the names come in; the other's of the same age is dropped."""
        self.logout("Uzza", NOW - 9 * HOUR)
        self.logout("Zork", NOW - HOUR)
        self.refuse("Uzza", 1, NOW - 8 * HOUR)
        self.refuse("Zork", 2, NOW - 8 * HOUR)
        for names in (("Uzza", "Zork"), ("Zork", "Uzza")):
            with self.subTest(names=names):
                self.assertEqual(self.unloaded(*names), {("Uzza", 1)})

    def test_a_holder_with_no_logout_widens_the_read_to_a_letters_life(self):
        """`logout_time` is 0 until the first logout. That name is read for the
        whole 30 days, also beside one that logged out an hour ago."""
        self.logout("Uzza", 0)
        self.logout("Zork", NOW - HOUR)
        self.refuse("Uzza", 1, NOW - 29 * DAY)
        self.refuse("Uzza", 2, NOW - 31 * DAY)
        for names in (("Uzza",), ("Uzza", "Zork"), ("Zork", "Uzza")):
            with self.subTest(names=names):
                self.assertEqual(self.unloaded(*names), {("Uzza", 1)})

    def test_a_name_with_no_character_leaves_out_nothing(self):
        self.refuse("Uzza", 1, NOW - HOUR)
        self.assertEqual(self.unloaded("Uzza"), frozenset())

    def test_the_rows_are_found_in_the_index(self):
        self.logout("Uzza", NOW - 5 * HOUR)
        self.unloaded("Uzza")
        (plan,) = self.cursor.plans
        self.assertIn(
            "idx_kind_status_updated (kind=? AND status=? AND updated_at>?)", plan
        )


if __name__ == "__main__":
    unittest.main()
